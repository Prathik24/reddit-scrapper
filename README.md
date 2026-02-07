# Reddit Subreddit Scraper for Lyzr

A FastAPI backend + OpenAPI schema for scraping Reddit subreddits, designed to plug into Lyzr's Agent API as a tool.

## What's Included

| File | Purpose |
|---|---|
| `main.py` | FastAPI server with 3 endpoints |
| `openapi_schema.json` | Auto-generated OpenAPI 3.1.0 schema for Lyzr |
| `lyzr_integration.py` | Example: register tool + create agent in Lyzr |
| `requirements.txt` | Python dependencies |

## API Endpoints

- **`GET /scrape-subreddit`** — Fetch posts (hot/new/top/rising) from any subreddit
- **`GET /scrape-post-comments`** — Fetch top-level comments on a specific post
- **`GET /search-subreddit`** — Search for posts within a subreddit

No Reddit API key needed — uses Reddit's public `.json` endpoints.

## Quick Start

### 1. Run locally
```bash
pip install -r requirements.txt
uvicorn main:app --reload --port 8000
```
Test at: `http://localhost:8000/scrape-subreddit?subreddit=machinelearning&limit=5`

Docs at: `http://localhost:8000/docs`

### 2. Deploy (pick one)

**Railway:**
```bash
railway init && railway up
```

**Render:** Push to GitHub → connect repo → set start command to `uvicorn main:app --host 0.0.0.0 --port $PORT`

**Fly.io:**
```bash
fly launch && fly deploy
```

### 3. Register with Lyzr

1. Update `SERVER_URL` in `lyzr_integration.py` with your deployed URL
2. Update `openapi_schema.json` servers URL (or the script does it for you)
3. Run:
```bash
pip install lyzr-agent-api
python lyzr_integration.py
```

Or paste `openapi_schema.json` directly into Lyzr's tool creation UI.

## Rate Limits

Reddit's public JSON API has unofficial rate limits (~60 requests/minute per IP). For heavy usage, consider using Reddit's official API with OAuth credentials.
