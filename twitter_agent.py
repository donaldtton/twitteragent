#!/usr/bin/env python3
import argparse
import csv
import json
import os
import random
import re
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any, Dict, Iterable, List, Optional, Tuple
from urllib.parse import quote_plus

import requests


TWITTER_SEARCH_URL = "https://api.twitter.com/2/tweets/search/recent"
OPENAI_RESPONSES_URL = "https://api.openai.com/v1/responses"

SEARCH_QUERIES = [
    '"ai agent" forgets context',
    '"agent workflow" memory issue',
    '"context window" limitation agent',
    '"persistent memory" ai problem',
    '"RAG" memory drift',
    '"long-term memory" llm',
    '"ai assistant" losing context',
    '"agent" "state" "problem"',
]

NITTER_INSTANCES = [
    "https://nitter.net",
    "https://nitter.poast.org",
    "https://nitter.privacydev.net",
]


@dataclass
class Tweet:
    id: str
    text: str
    author_id: str
    created_at: str
    username: str
    name: str
    metrics: Dict[str, Any]


def env_required(name: str) -> str:
    value = os.getenv(name)
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


def normalize_text(text: str) -> str:
    text = re.sub(r"https?://\S+", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def build_api_query() -> str:
    return (
        '("ai agent" OR "AI agents" OR "agent workflow" OR "memory leak" '
        'OR "context window" OR "long-term memory" OR "RAG" OR "forgets" OR "losing context") '
        '(memory OR context OR workflow OR agent) '
        '-is:retweet -is:reply lang:en'
    )


def build_scrape_query(base_query: str) -> str:
    # snscrape query syntax for filtering retweets/replies and enforcing English text.
    return f"{base_query} lang:en -filter:retweets -filter:replies"


def strip_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", " ", text or "")
    return normalize_text(text)


def parse_tweet_link(link: str) -> Tuple[str, str]:
    m = re.search(r"/([^/]+)/status/(\d+)", link)
    if not m:
        return "unknown", ""
    return m.group(1), m.group(2)


def twitter_headers(token: str) -> Dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def fetch_recent_tweets_api(
    bearer_token: str,
    max_results_per_page: int = 100,
    pages: int = 4,
    sleep_seconds: float = 1.0,
) -> List[Tweet]:
    query = build_api_query()
    all_tweets: List[Tweet] = []
    next_token: Optional[str] = None

    for _ in range(pages):
        params = {
            "query": query,
            "tweet.fields": "created_at,author_id,public_metrics,lang",
            "expansions": "author_id",
            "user.fields": "username,name",
            "max_results": max_results_per_page,
        }
        if next_token:
            params["next_token"] = next_token

        resp = requests.get(
            TWITTER_SEARCH_URL,
            headers=twitter_headers(bearer_token),
            params=params,
            timeout=30,
        )

        if resp.status_code >= 400:
            raise RuntimeError(f"Twitter API error {resp.status_code}: {resp.text}")

        payload = resp.json()
        users_by_id = {
            u["id"]: u
            for u in payload.get("includes", {}).get("users", [])
            if "id" in u
        }

        for t in payload.get("data", []):
            author_id = t.get("author_id", "")
            user = users_by_id.get(author_id, {})
            text = normalize_text(t.get("text", ""))
            if not text:
                continue
            all_tweets.append(
                Tweet(
                    id=t.get("id", ""),
                    text=text,
                    author_id=author_id,
                    created_at=t.get("created_at", ""),
                    username=user.get("username", "unknown"),
                    name=user.get("name", "unknown"),
                    metrics=t.get("public_metrics", {}),
                )
            )

        next_token = payload.get("meta", {}).get("next_token")
        if not next_token:
            break
        time.sleep(sleep_seconds)

    return all_tweets


def fetch_recent_tweets_scrape(
    queries: Iterable[str],
    per_query_limit: int,
) -> List[Tweet]:
    all_tweets: List[Tweet] = []
    scrape_errors: List[str] = []

    try:
        import snscrape.modules.twitter as sntwitter

        for q in queries:
            full_query = build_scrape_query(q)
            count = 0
            try:
                for t in sntwitter.TwitterSearchScraper(full_query).get_items():
                    if count >= per_query_limit:
                        break

                    text = normalize_text(getattr(t, "rawContent", ""))
                    if not text:
                        continue

                    user = getattr(t, "user", None)
                    username = getattr(user, "username", "unknown") if user else "unknown"
                    display_name = getattr(user, "displayname", "unknown") if user else "unknown"
                    author_id = str(getattr(user, "id", "")) if user else ""

                    metrics = {
                        "like_count": int(getattr(t, "likeCount", 0) or 0),
                        "reply_count": int(getattr(t, "replyCount", 0) or 0),
                        "retweet_count": int(getattr(t, "retweetCount", 0) or 0),
                    }

                    created_at = ""
                    date_val = getattr(t, "date", None)
                    if date_val is not None:
                        try:
                            created_at = date_val.isoformat()
                        except Exception:
                            created_at = str(date_val)

                    all_tweets.append(
                        Tweet(
                            id=str(getattr(t, "id", "")),
                            text=text,
                            author_id=author_id,
                            created_at=created_at,
                            username=username,
                            name=display_name,
                            metrics=metrics,
                        )
                    )
                    count += 1
            except Exception as exc:
                scrape_errors.append(f"snscrape query failed for {q!r}: {exc}")
    except ImportError as exc:
        scrape_errors.append(f"snscrape unavailable: {exc}")

    if len(all_tweets) >= 10:
        return all_tweets

    # Fallback path when snscrape is blocked by X endpoint changes.
    for q in queries:
        per_query_count = 0
        for instance in NITTER_INSTANCES:
            url = f"{instance}/search/rss?f=tweets&q={quote_plus(q)}"
            try:
                resp = requests.get(
                    url,
                    headers={"User-Agent": "memory-lead-agent/1.0 (+https://usecortex.ai)"},
                    timeout=30,
                )
                if resp.status_code >= 400:
                    continue

                root = ET.fromstring(resp.text)
                items = root.findall(".//item")
                for item in items:
                    if per_query_count >= per_query_limit:
                        break

                    link = (item.findtext("link") or "").strip()
                    title = (item.findtext("title") or "").strip()
                    description = strip_html(item.findtext("description") or "")
                    pub_date = (item.findtext("pubDate") or "").strip()

                    username, tweet_id = parse_tweet_link(link)
                    if not tweet_id:
                        continue

                    text = title
                    if ":" in title:
                        text = title.split(":", 1)[1].strip()
                    if not text:
                        text = description
                    text = normalize_text(text)
                    if not text:
                        continue

                    all_tweets.append(
                        Tweet(
                            id=tweet_id,
                            text=text,
                            author_id="",
                            created_at=pub_date,
                            username=username,
                            name=username,
                            metrics={"like_count": 0, "reply_count": 0, "retweet_count": 0},
                        )
                    )
                    per_query_count += 1

                if per_query_count > 0:
                    break
            except Exception:
                continue

    if not all_tweets and scrape_errors:
        joined = " | ".join(scrape_errors)
        raise RuntimeError(f"No scrape results returned. Details: {joined}")
    return all_tweets


def fetch_recent_tweets_browser(
    queries: Iterable[str],
    per_query_limit: int,
    headless: bool = False,
    max_scrolls: int = 30,
) -> List[Tweet]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError(
            "playwright is required for --source browser. Install dependencies with: pip install -r requirements.txt"
        ) from exc

    all_tweets: List[Tweet] = []
    seen_status_links = set()

    with sync_playwright() as p:
        browser = p.chromium.launch(headless=headless)
        context = browser.new_context()
        page = context.new_page()

        page.goto("https://x.com/home", wait_until="domcontentloaded")
        print("Browser opened for X login. Log in if needed, then press Enter here to continue.")
        try:
            input()
        except EOFError:
            pass

        for query in queries:
            collected = 0
            encoded = quote_plus(query)
            search_url = f"https://x.com/search?q={encoded}&src=typed_query&f=live"
            page.goto(search_url, wait_until="domcontentloaded")
            time.sleep(2)

            scrolls = 0
            while collected < per_query_limit and scrolls < max_scrolls:
                articles = page.query_selector_all("article")
                for article in articles:
                    link_el = article.query_selector('a[href*="/status/"]')
                    if not link_el:
                        continue

                    href = link_el.get_attribute("href") or ""
                    if not href.startswith("http"):
                        href = f"https://x.com{href}"
                    if "/status/" not in href:
                        continue
                    if href in seen_status_links:
                        continue

                    username, tweet_id = parse_tweet_link(href)
                    if not tweet_id:
                        continue

                    text = normalize_text(article.inner_text() or "")
                    if not text:
                        continue

                    time_el = article.query_selector("time")
                    created_at = ""
                    if time_el:
                        created_at = time_el.get_attribute("datetime") or ""

                    all_tweets.append(
                        Tweet(
                            id=tweet_id,
                            text=text,
                            author_id="",
                            created_at=created_at,
                            username=username,
                            name=username,
                            metrics={"like_count": 0, "reply_count": 0, "retweet_count": 0},
                        )
                    )
                    seen_status_links.add(href)
                    collected += 1
                    if collected >= per_query_limit:
                        break

                page.mouse.wheel(0, 3000)
                time.sleep(1.5)
                scrolls += 1

        browser.close()

    return all_tweets


def relevance_score(text: str, metrics: Dict[str, Any]) -> float:
    lower = text.lower()
    score = 0.0

    strong_signals = [
        "memory",
        "context window",
        "forgets",
        "forgot",
        "losing context",
        "rag",
        "agent",
        "workflow",
        "ai",
        "hallucinat",
        "state",
        "long-term",
    ]

    issue_signals = [
        "issue",
        "problem",
        "stuck",
        "broken",
        "fails",
        "failing",
        "pain",
        "frustrating",
        "struggling",
        "bug",
        "degrades",
        "drift",
    ]

    for s in strong_signals:
        if s in lower:
            score += 2.0

    for s in issue_signals:
        if s in lower:
            score += 1.5

    if "?" in text:
        score += 0.5

    likes = int(metrics.get("like_count", 0))
    replies = int(metrics.get("reply_count", 0))
    reposts = int(metrics.get("retweet_count", 0) or metrics.get("repost_count", 0))

    score += min(likes, 100) * 0.03
    score += min(replies, 50) * 0.08
    score += min(reposts, 40) * 0.05

    if len(text) < 20:
        score -= 1.0

    return score


def dedupe_tweets(tweets: List[Tweet]) -> List[Tweet]:
    seen = set()
    out = []
    for t in tweets:
        key = normalize_text(t.text.lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(t)
    return out


def build_tweet_url(tweet: Tweet) -> str:
    return f"https://x.com/{tweet.username}/status/{tweet.id}"


def truncate(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."


def openai_generate_reply(
    api_key: str,
    model: str,
    tweet: Tweet,
    prior_replies: List[str],
) -> str:
    system = (
        "You write concise, human, non-spammy X/Twitter replies for B2B AI builders. "
        "Goal: suggest usecortex.ai when truly relevant for memory/context/workflow pain. "
        "Rules: 1) Keep under 260 chars. 2) Avoid hype, aggressive sales, and claims you cannot verify. "
        "3) Mention usecortex.ai naturally. 4) Be empathetic and specific to the tweet. "
        "5) Do not use hashtags unless the tweet already has them. 6) Output only the reply text."
    )

    user = {
        "tweet_text": tweet.text,
        "tweet_author": tweet.username,
        "prior_reply_samples": prior_replies[-8:],
    }

    payload = {
        "model": model,
        "input": [
            {"role": "system", "content": [{"type": "text", "text": system}]},
            {"role": "user", "content": [{"type": "text", "text": json.dumps(user)}]},
        ],
        "temperature": 0.7,
    }

    resp = requests.post(
        OPENAI_RESPONSES_URL,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        json=payload,
        timeout=45,
    )

    if resp.status_code >= 400:
        raise RuntimeError(f"OpenAI API error {resp.status_code}: {resp.text}")

    data = resp.json()
    text = ""

    if "output_text" in data and data["output_text"]:
        text = data["output_text"].strip()
    else:
        for item in data.get("output", []):
            for c in item.get("content", []):
                if c.get("type") == "output_text":
                    text += c.get("text", "")

    text = text.strip().strip('"')
    return truncate(text, 260)


def template_generate_reply(tweet: Tweet, seed: int) -> str:
    random.seed(seed)

    intros = [
        "This sounds painfully familiar.",
        "Seen this exact failure mode before.",
        "Totally get this pain point.",
        "Yep, this is a common agent-memory issue.",
        "You're not alone on this one.",
    ]

    pivots = [
        "When context keeps dropping between steps,",
        "If the agent keeps forgetting prior state,",
        "For workflow memory drift like this,",
        "When long tasks lose continuity,",
        "If retrieval + state handoff is inconsistent,",
    ]

    closers = [
        "usecortex.ai can help by giving agents durable memory across runs.",
        "usecortex.ai is built to keep memory persistent and queryable.",
        "usecortex.ai may fit here for persistent context and cleaner recall.",
        "usecortex.ai could be worth trying to stabilize memory in your workflow.",
        "usecortex.ai helps teams keep agent context consistent over longer workflows.",
    ]

    ask = [
        "Happy to share a concrete setup if helpful.",
        "Can share a lightweight architecture if useful.",
        "If helpful, I can outline how teams wire this in.",
        "I can share an implementation pattern if you want.",
        "Can sketch a practical integration path if useful.",
    ]

    text = " ".join(
        [
            random.choice(intros),
            random.choice(pivots),
            random.choice(closers),
            random.choice(ask),
        ]
    )

    return truncate(text, 260)


def generate_replies(
    tweets: List[Tweet],
    openai_api_key: Optional[str],
    model: str,
) -> List[Dict[str, Any]]:
    results: List[Dict[str, Any]] = []
    prior_replies: List[str] = []

    for idx, tweet in enumerate(tweets, start=1):
        if openai_api_key:
            try:
                reply = openai_generate_reply(openai_api_key, model, tweet, prior_replies)
            except Exception:
                reply = template_generate_reply(tweet, seed=idx)
        else:
            reply = template_generate_reply(tweet, seed=idx)

        prior_replies.append(reply)
        results.append(
            {
                "rank": idx,
                "tweet_id": tweet.id,
                "tweet_url": build_tweet_url(tweet),
                "author_username": tweet.username,
                "author_name": tweet.name,
                "created_at": tweet.created_at,
                "tweet_text": tweet.text,
                "reply": reply,
                "public_metrics": tweet.metrics,
            }
        )

    return results


def write_outputs(results: List[Dict[str, Any]], out_dir: str) -> Tuple[str, str]:
    os.makedirs(out_dir, exist_ok=True)
    json_path = os.path.join(out_dir, "relevant_tweets_with_replies.json")
    csv_path = os.path.join(out_dir, "relevant_tweets_with_replies.csv")

    with open(json_path, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=2, ensure_ascii=False)

    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(
            f,
            fieldnames=[
                "rank",
                "tweet_url",
                "author_username",
                "created_at",
                "tweet_text",
                "reply",
            ],
        )
        writer.writeheader()
        for row in results:
            writer.writerow(
                {
                    "rank": row["rank"],
                    "tweet_url": row["tweet_url"],
                    "author_username": row["author_username"],
                    "created_at": row["created_at"],
                    "tweet_text": row["tweet_text"],
                    "reply": row["reply"],
                }
            )

    return json_path, csv_path


def main() -> None:
    parser = argparse.ArgumentParser(
        description=(
            "Find relevant X posts about memory/agent workflow issues and draft tailored replies. "
            "Default source is scrape mode (no Twitter API token required)."
        )
    )
    parser.add_argument("--source", choices=["browser", "scrape", "api"], default="browser")
    parser.add_argument("--target-count", type=int, default=25)
    parser.add_argument("--pages", type=int, default=4)
    parser.add_argument("--max-results-per-page", type=int, default=100)
    parser.add_argument("--scrape-per-query", type=int, default=70)
    parser.add_argument("--browser-headless", action="store_true")
    parser.add_argument("--browser-max-scrolls", type=int, default=30)
    parser.add_argument("--out-dir", default="./output")
    parser.add_argument("--openai-model", default="gpt-5-mini")
    args = parser.parse_args()

    openai_api_key = os.getenv("OPENAI_API_KEY")

    if args.source == "api":
        twitter_bearer = env_required("TWITTER_BEARER_TOKEN")
        tweets = fetch_recent_tweets_api(
            bearer_token=twitter_bearer,
            max_results_per_page=args.max_results_per_page,
            pages=args.pages,
        )
    elif args.source == "browser":
        tweets = fetch_recent_tweets_browser(
            queries=SEARCH_QUERIES,
            per_query_limit=args.scrape_per_query,
            headless=args.browser_headless,
            max_scrolls=args.browser_max_scrolls,
        )
    else:
        tweets = fetch_recent_tweets_scrape(
            queries=SEARCH_QUERIES,
            per_query_limit=args.scrape_per_query,
        )

    if not tweets:
        raise RuntimeError("No tweets found. Adjust query/search source settings.")

    unique = dedupe_tweets(tweets)
    scored = sorted(
        unique,
        key=lambda t: relevance_score(t.text, t.metrics),
        reverse=True,
    )
    selected = scored[: args.target_count]

    if len(selected) < args.target_count:
        print(
            f"Warning: only found {len(selected)} unique relevant tweets; requested {args.target_count}."
        )

    results = generate_replies(selected, openai_api_key=openai_api_key, model=args.openai_model)
    json_path, csv_path = write_outputs(results, args.out_dir)

    print(f"Source: {args.source}")
    print(f"Collected {len(results)} tweets and generated reply drafts.")
    print(f"JSON: {json_path}")
    print(f"CSV:  {csv_path}")


if __name__ == "__main__":
    main()
