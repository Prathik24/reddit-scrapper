"""
Reddit Subreddit Scraper API
FastAPI backend for scraping subreddit posts via Reddit's public JSON API.
Designed for integration with Lyzr Agent API via OpenAPI schema.

v2 — Added: in-memory cache, rate limiting, retry with backoff
"""

from fastapi import FastAPI, Query, HTTPException
from pydantic import BaseModel, Field
from typing import Optional
import httpx
import time
import hashlib
import json
import threading
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("reddit_scraper")

app = FastAPI(
    title="Reddit Subreddit Scraper",
    description="API for scraping posts and comments from Reddit subreddits using Reddit's public JSON endpoints.",
    version="2.0.0",
)

HEADERS = {
    "User-Agent": "SubredditScraper/2.0 (Lyzr Integration; research use)"
}


# ── Cache + Rate Limiter ─────────────────────────────────────────

class SimpleCache:
    """In-memory cache with TTL. Prevents duplicate Reddit calls."""

    def __init__(self, ttl_seconds: int = 300):
        self.ttl = ttl_seconds
        self.store: dict[str, tuple[float, any]] = {}
        self.lock = threading.Lock()

    def _make_key(self, url: str, params: dict) -> str:
        raw = f"{url}|{json.dumps(params, sort_keys=True)}"
        return hashlib.md5(raw.encode()).hexdigest()

    def get(self, url: str, params: dict):
        key = self._make_key(url, params)
        with self.lock:
            if key in self.store:
                ts, data = self.store[key]
                if time.time() - ts < self.ttl:
                    logger.info(f"Cache HIT for {url}")
                    return data
                del self.store[key]
        return None

    def set(self, url: str, params: dict, data):
        key = self._make_key(url, params)
        with self.lock:
            self.store[key] = (time.time(), data)

    def clear_expired(self):
        with self.lock:
            now = time.time()
            expired = [k for k, (ts, _) in self.store.items() if now - ts >= self.ttl]
            for k in expired:
                del self.store[k]


class RateLimiter:
    """Enforces minimum delay between Reddit requests."""

    def __init__(self, min_interval: float = 2.0):
        self.min_interval = min_interval
        self.last_request = 0.0
        self.lock = threading.Lock()

    def wait(self):
        with self.lock:
            elapsed = time.time() - self.last_request
            if elapsed < self.min_interval:
                sleep_time = self.min_interval - elapsed
                logger.info(f"Rate limit: sleeping {sleep_time:.1f}s")
                time.sleep(sleep_time)
            self.last_request = time.time()


cache = SimpleCache(ttl_seconds=300)  # 5 minute cache
rate_limiter = RateLimiter(min_interval=1.0)  # 1s between requests


def fetch_reddit(url: str, params: dict, max_retries: int = 2) -> dict:
    """
    Fetch from Reddit with caching, rate limiting, and retry on 429.
    Total worst-case time: ~8s (fits within Lyzr's timeout).
    """
    # Check cache first
    cached = cache.get(url, params)
    if cached is not None:
        return cached

    last_error = None
    for attempt in range(max_retries):
        rate_limiter.wait()

        try:
            with httpx.Client(headers=HEADERS, timeout=8, follow_redirects=True) as client:
                resp = client.get(url, params=params)

                if resp.status_code == 429:
                    # Short backoff: 1s, 3s
                    backoff = 1 * (2 ** attempt) + 1
                    logger.warning(f"429 rate limited (attempt {attempt + 1}/{max_retries}), backing off {backoff}s")
                    time.sleep(backoff)
                    continue

                resp.raise_for_status()
                data = resp.json()

                # Cache successful response
                cache.set(url, params, data)
                logger.info(f"Fetched and cached: {url}")
                return data

        except httpx.HTTPStatusError as e:
            last_error = e
            if e.response.status_code == 429:
                backoff = 1 * (2 ** attempt) + 1
                logger.warning(f"429 (exception path), backing off {backoff}s")
                time.sleep(backoff)
                continue
            raise HTTPException(
                status_code=e.response.status_code,
                detail=f"Reddit returned {e.response.status_code}",
            )
        except httpx.RequestError as e:
            raise HTTPException(status_code=502, detail=f"Failed to reach Reddit: {str(e)}")

    # All retries exhausted
    raise HTTPException(
        status_code=429,
        detail="Reddit rate limit — retries exhausted. Try again in 30 seconds.",
    )


# ── Response Models ──────────────────────────────────────────────

class PostData(BaseModel):
    title: str = Field(description="Post title")
    author: str = Field(description="Post author username")
    score: int = Field(description="Net upvotes")
    num_comments: int = Field(description="Number of comments")
    url: str = Field(description="Post URL or linked content URL")
    permalink: str = Field(description="Reddit permalink to the post")
    selftext: str = Field(description="Self-post body text (empty for link posts)")
    created_utc: float = Field(description="Unix timestamp of post creation")
    subreddit: str = Field(description="Subreddit name")
    flair: Optional[str] = Field(default=None, description="Post flair text")


class ScrapeResponse(BaseModel):
    subreddit: str = Field(description="Subreddit that was scraped")
    sort: str = Field(description="Sort order used")
    count: int = Field(description="Number of posts returned")
    posts: list[PostData] = Field(description="List of scraped posts")
    cached: bool = Field(default=False, description="Whether this response came from cache")


class CommentData(BaseModel):
    author: str = Field(description="Comment author")
    body: str = Field(description="Comment text")
    score: int = Field(description="Net upvotes")
    created_utc: float = Field(description="Unix timestamp")


class PostDetailResponse(BaseModel):
    title: str
    author: str
    selftext: str
    score: int
    num_comments: int
    comments: list[CommentData] = Field(description="Top-level comments on the post")
    cached: bool = Field(default=False, description="Whether this response came from cache")


def parse_posts(children: list, subreddit: str) -> list[PostData]:
    """Shared parser for post data from Reddit's response."""
    posts = []
    for child in children:
        d = child.get("data", {})
        posts.append(
            PostData(
                title=d.get("title", ""),
                author=d.get("author", "[deleted]"),
                score=d.get("score", 0),
                num_comments=d.get("num_comments", 0),
                url=d.get("url", ""),
                permalink=f"https://www.reddit.com{d.get('permalink', '')}",
                selftext=d.get("selftext", ""),
                created_utc=d.get("created_utc", 0),
                subreddit=d.get("subreddit", subreddit),
                flair=d.get("link_flair_text"),
            )
        )
    return posts


# ── Endpoints ────────────────────────────────────────────────────

@app.get(
    "/scrape-subreddit",
    response_model=ScrapeResponse,
    summary="Scrape Subreddit Posts",
    description="Fetches recent posts from a given subreddit sorted by hot, new, top, or rising.",
    operation_id="scrape_subreddit",
)
def scrape_subreddit(
    subreddit: str = Query(
        ...,
        description="Name of the subreddit to scrape (without r/ prefix), e.g. 'machinelearning'",
    ),
    sort: str = Query(
        default="hot",
        description="Sort order for posts",
        enum=["hot", "new", "top", "rising"],
    ),
    limit: int = Query(
        default=10,
        ge=1,
        le=100,
        description="Number of posts to fetch (1-100)",
    ),
    time_filter: Optional[str] = Query(
        default=None,
        description="Time filter (only applies when sort=top). Options: hour, day, week, month, year, all",
        enum=["hour", "day", "week", "month", "year", "all"],
    ),
):
    url = f"https://www.reddit.com/r/{subreddit}/{sort}.json"
    params = {"limit": limit, "raw_json": 1}
    if sort == "top" and time_filter:
        params["t"] = time_filter

    was_cached = cache.get(url, params) is not None
    data = fetch_reddit(url, params)
    children = data.get("data", {}).get("children", [])

    return ScrapeResponse(
        subreddit=subreddit,
        sort=sort,
        count=len(parse_posts(children, subreddit)),
        posts=parse_posts(children, subreddit),
        cached=was_cached,
    )


@app.get(
    "/scrape-post-comments",
    response_model=PostDetailResponse,
    summary="Scrape Post Comments",
    description="Fetches top-level comments for a specific Reddit post given its subreddit and post ID.",
    operation_id="scrape_post_comments",
)
def scrape_post_comments(
    subreddit: str = Query(..., description="Subreddit name (without r/ prefix)"),
    post_id: str = Query(..., description="Reddit post ID (the alphanumeric string, e.g. '1a2b3c')"),
    limit: int = Query(default=20, ge=1, le=100, description="Max comments to return"),
):
    url = f"https://www.reddit.com/r/{subreddit}/comments/{post_id}.json"
    params = {"limit": limit, "raw_json": 1}

    was_cached = cache.get(url, params) is not None
    data = fetch_reddit(url, params)

    post_data = data[0]["data"]["children"][0]["data"]
    comment_children = data[1]["data"]["children"]

    comments = []
    for c in comment_children:
        if c.get("kind") != "t1":
            continue
        cd = c["data"]
        comments.append(
            CommentData(
                author=cd.get("author", "[deleted]"),
                body=cd.get("body", ""),
                score=cd.get("score", 0),
                created_utc=cd.get("created_utc", 0),
            )
        )

    return PostDetailResponse(
        title=post_data.get("title", ""),
        author=post_data.get("author", "[deleted]"),
        selftext=post_data.get("selftext", ""),
        score=post_data.get("score", 0),
        num_comments=post_data.get("num_comments", 0),
        comments=comments[:limit],
        cached=was_cached,
    )


@app.get(
    "/search-subreddit",
    response_model=ScrapeResponse,
    summary="Search Within Subreddit",
    description="Searches for posts matching a query within a specific subreddit.",
    operation_id="search_subreddit",
)
def search_subreddit(
    subreddit: str = Query(..., description="Subreddit name (without r/ prefix)"),
    query: str = Query(..., description="Search query string"),
    sort: str = Query(default="relevance", enum=["relevance", "hot", "top", "new", "comments"]),
    limit: int = Query(default=10, ge=1, le=100, description="Number of results"),
):
    url = f"https://www.reddit.com/r/{subreddit}/search.json"
    params = {
        "q": query,
        "restrict_sr": "on",
        "sort": sort,
        "limit": limit,
        "raw_json": 1,
    }

    was_cached = cache.get(url, params) is not None
    data = fetch_reddit(url, params)
    children = data.get("data", {}).get("children", [])

    return ScrapeResponse(
        subreddit=subreddit,
        sort=sort,
        count=len(parse_posts(children, subreddit)),
        posts=parse_posts(children, subreddit),
        cached=was_cached,
    )


# ── Health + Cache Management ────────────────────────────────────

@app.get("/health", summary="Health Check", operation_id="health_check")
def health():
    return {"status": "ok", "cache_entries": len(cache.store)}


@app.post("/clear-cache", summary="Clear Cache", operation_id="clear_cache")
def clear_cache():
    cache.store.clear()
    return {"status": "cache cleared"}