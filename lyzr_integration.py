"""
Lyzr Agent API Integration - Reddit Subreddit Scraper
=====================================================

Prerequisites:
  pip install lyzr-agent-api

Steps:
  1. Deploy main.py (FastAPI) to a public URL (Railway, Render, Fly.io, etc.)
  2. Update SERVER_URL below with your deployed URL
  3. Run this script to register the tool + create the agent
"""

import json
from lyzr_agent_api.client import AgentAPI
from lyzr_agent_api.models.tools import OpenAPISchema
from lyzr_agent_api.models.environment import EnvironmentConfig, FeatureConfig
from lyzr_agent_api.models.agents import AgentConfig
from lyzr_agent_api.models.chat import ChatRequest

# ── Configuration ────────────────────────────────────────────────
LYZR_API_KEY = "YOUR_LYZR_API_KEY"
LYZR_API_URL = "https://agent.api.lyzr.app"  # or your Lyzr server URL
OPENAI_API_KEY = "YOUR_OPENAI_API_KEY"
SERVER_URL = "https://YOUR-DEPLOYED-URL.com"  # ← Your FastAPI deployment URL
USER_ID = "your-user-id"

client = AgentAPI(api_key=LYZR_API_KEY, url=LYZR_API_URL)

# ── Step 1: Load OpenAPI Schema & Register Tool ──────────────────
with open("openapi_schema.json", "r") as f:
    schema = json.load(f)

# Update the server URL in the schema
schema["servers"] = [{"url": SERVER_URL, "description": "Production server"}]

response = client.create_tools_endpoint(
    user_id=USER_ID,
    json_body=OpenAPISchema(openapi_json=json.dumps(schema)),
)

tool_names = [tool["name"] for tool in response["tool_ids"]]
print("Registered tools:", tool_names)
# Expected: ['scrape_subreddit', 'scrape_post_comments', 'search_subreddit']

# ── Step 2: Create Environment ───────────────────────────────────
environment_config = EnvironmentConfig(
    name="Reddit Scraper Environment",
    features=[
        FeatureConfig(
            type="TOOL_CALLING",
            config={"max_tries": 3},
            priority=0,
        )
    ],
    tools=tool_names,
    llm_config={
        "provider": "openai",
        "model": "gpt-4o-mini",
        "config": {"temperature": 0.3, "top_p": 0.9},
        "env": {"OPENAI_API_KEY": OPENAI_API_KEY},
    },
)

env_response = client.create_environment(
    user_id=USER_ID,
    config=environment_config,
)
env_id = env_response["env_id"]
print(f"Environment created: {env_id}")

# ── Step 3: Create Agent ─────────────────────────────────────────
agent_config = AgentConfig(
    env_id=env_id,
    system_prompt="""You are a Reddit research assistant. You can:
1. Scrape subreddit posts (hot/new/top/rising) using scrape_subreddit
2. Fetch comments on specific posts using scrape_post_comments  
3. Search within subreddits using search_subreddit

When the user asks about a subreddit:
- Use scrape_subreddit to fetch posts
- Summarize the key themes, popular posts, and community sentiment
- If they want deeper analysis, use search_subreddit for specific topics
- Provide post links (permalinks) when referencing specific posts

Always provide clear, structured summaries of what you find.""",
    name="Reddit Scraper Agent",
    description="Scrapes and analyzes Reddit subreddit content",
)

agent_response = client.create_agent(
    user_id=USER_ID,
    config=agent_config,
)
agent_id = agent_response["agent_id"]
print(f"Agent created: {agent_id}")

# ── Step 4: Chat with Agent ──────────────────────────────────────
chat_response = client.chat(
    user_id=USER_ID,
    agent_id=agent_id,
    message=ChatRequest(
        message="Scrape the top 5 hot posts from r/machinelearning and summarize the key topics",
    ),
)

print("\n--- Agent Response ---")
print(chat_response["response"])
