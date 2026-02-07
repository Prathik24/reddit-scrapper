"""
Reddit Subreddit Scraper API
FastAPI backend for scraping subreddit posts via Reddit's public JSON API.
Designed for integration with Lyzr Agent API via OpenAPI schema.
"""

from fastapi import FastAPI, Query, HTTPException
from pydantic import BaseModel, Field
from typing import Optional
import httpx
import time

app = FastAPI(
    title="Reddit Subreddit Scraper",
    description="API for scraping posts and comments from Reddit subreddits using Reddit's public JSON endpoints.",
    version="1.0.0",
)

HEADERS = {
    "User-Agent": "SubredditScraper/1.0 (Lyzr Integration)"
}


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

    try:
        with httpx.Client(headers=HEADERS, timeout=15, follow_redirects=True) as client:
            resp = client.get(url, params=params)
            resp.raise_for_status()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=f"Reddit returned {e.response.status_code}")
    except httpx.RequestError as e:
        raise HTTPException(status_code=502, detail=f"Failed to reach Reddit: {str(e)}")

    data = resp.json()
    children = data.get("data", {}).get("children", [])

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

    return ScrapeResponse(
        subreddit=subreddit,
        sort=sort,
        count=len(posts),
        posts=posts,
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

    try:
        with httpx.Client(headers=HEADERS, timeout=15, follow_redirects=True) as client:
            resp = client.get(url, params=params)
            resp.raise_for_status()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=f"Reddit returned {e.response.status_code}")
    except httpx.RequestError as e:
        raise HTTPException(status_code=502, detail=f"Failed to reach Reddit: {str(e)}")

    data = resp.json()

    # First listing = post data, second listing = comments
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

    try:
        with httpx.Client(headers=HEADERS, timeout=15, follow_redirects=True) as client:
            resp = client.get(url, params=params)
            resp.raise_for_status()
    except httpx.HTTPStatusError as e:
        raise HTTPException(status_code=e.response.status_code, detail=f"Reddit returned {e.response.status_code}")
    except httpx.RequestError as e:
        raise HTTPException(status_code=502, detail=f"Failed to reach Reddit: {str(e)}")

    data = resp.json()
    children = data.get("data", {}).get("children", [])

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

    return ScrapeResponse(
        subreddit=subreddit,
        sort=sort,
        count=len(posts),
        posts=posts,
    )
