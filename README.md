# Twitter Agent for Memory/AI Agent Pain-Point Prospecting

This project finds the **25 most relevant recent X/Twitter posts** where users discuss memory issues in workflows or AI agents, then drafts **unique tailored replies** that suggest `usecortex.ai` when appropriate.

## No-token mode (recommended)
Default mode is now **browser mode**, which does **not** require a Twitter API token.
It opens a real browser, lets you log into X, searches for relevant posts, collects candidates, and drafts replies.

## Sources
- `browser` (default): no token, uses your logged-in browser session via Playwright.
- `scrape`: no token, tries snscrape/Nitter (less reliable due frequent X anti-bot changes).
- `api`: official X API mode (requires `TWITTER_BEARER_TOKEN`).

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
python -m playwright install chromium
```

Optional env vars:

```bash
export OPENAI_API_KEY='...'
export TWITTER_BEARER_TOKEN='...'   # only for --source api
```

`OPENAI_API_KEY` is optional. If omitted, template-based replies are generated.

## Run

No-token browser mode:

```bash
python3 twitter_agent.py --source browser --target-count 25 --scrape-per-query 70 --out-dir ./output
```

When prompted, log into X in the opened browser and press Enter in terminal.

Optional API mode:

```bash
python3 twitter_agent.py --source api --target-count 25 --pages 4 --max-results-per-page 100 --out-dir ./output
```

## Output
- `output/relevant_tweets_with_replies.json`
- `output/relevant_tweets_with_replies.csv`

Each row includes:
- post URL
- author
- original post text
- tailored reply draft

## Notes
- Review replies before posting.
- Browser/scrape methods can break if X changes UI behavior.
- Tune search terms in `SEARCH_QUERIES` inside `twitter_agent.py`.
