import redis

import os
import sys
import json
import requests
from pathlib import Path
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo
from openai import OpenAI

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass  # dotenv not needed on Lambda — env vars are set directly

BRAVE_API_KEY = os.environ["BRAVE_API_KEY"]
OPENROUTER_API_KEY = os.environ["OPENROUTER_API_KEY"]

# Directory this file lives in — so prompt file loads correctly
# regardless of the working directory (Lambda runs from elsewhere).
BASE_DIR = Path(__file__).parent

# How many run timestamps to keep in runs:index. Older entries beyond this
# cap are trimmed after each new run is saved.
MAX_RUNS_IN_INDEX = 50


def build_search_queries() -> list[str]:
    """Build queries covering near-term fixtures across active competitions."""
    today = datetime.now(ZoneInfo("America/New_York")).date()
    week_end = today + timedelta(days=7)
    date_range = f"{today.strftime('%B %-d')} to {week_end.strftime('%B %-d %Y')}"
    month_year = today.strftime("%B %Y")
    return [
        # === WORLD CUP 2026 (active tournament — primary focus) ===
        f"FIFA World Cup 2026 fixtures today tomorrow {date_range} kickoff times",
        f"World Cup 2026 results scores yesterday {month_year}",
        f"World Cup 2026 group standings tables qualification {month_year}",
        f"World Cup 2026 knockout round bracket schedule {month_year}",
        f"World Cup 2026 top performers goals standout players {month_year}",
        f"World Cup 2026 injuries suspensions team news {date_range}",
        f"World Cup 2026 biggest matches upsets storylines this week {date_range}",
        # === Transfers + manager news (Serie A, La Liga, major clubs) ===
        f"Serie A news transfers results Napoli Milan Inter Juventus {month_year}",
        f"La Liga news transfers Real Madrid Barcelona Atletico {month_year}",
        f"biggest manager sacked appointed coaching change major clubs {month_year}",
        # === PARKED until World Cup ends — uncomment to restore ===
        # f"Serie A fixtures {date_range} schedule kickoff times",
        # f"Serie A current matchday fixtures all games Saturday Sunday {month_year}",
        # f"Serie A standings {month_year} points relegation Champions League qualification",
        # f"Serie A results past weekend {month_year}",
        # f"football manager changes news {month_year}",
        # f"Champions League fixtures {date_range}",
        # f"Champions League final 2026 schedule preview",
        # f"FIFA World Cup 2026 schedule fixtures United States Mexico Canada",
        # f"World Cup 2026 group draw teams matches",
        # f"biggest soccer matches this week {date_range}",
    ]


def _brave_request(query: str, count: int = 10) -> dict:
    """Call Brave Search API, return the full parsed JSON response."""
    resp = requests.get(
        "https://api.search.brave.com/res/v1/web/search",
        headers={"X-Subscription-Token": BRAVE_API_KEY, "Accept": "application/json"},
        params={"q": query, "count": count, "freshness": "pw"},
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()


def brave_search(query: str, count: int = 10) -> str:
    """Call Brave Search API, return concatenated snippets."""
    results = _brave_request(query, count).get("web", {}).get("results", [])
    return "\n".join(
        f"- {r.get('title', '')}: {r.get('description', '')}" for r in results
    )


def debug_search() -> None:
    """Run every search query and print the full raw Brave JSON. No LLM/Redis/Telegram."""
    queries = build_search_queries()
    for i, query in enumerate(queries, 1):
        print(f"\n{'=' * 80}\n[{i}/{len(queries)}] QUERY: {query}\n{'=' * 80}")
        try:
            print(json.dumps(_brave_request(query), indent=2, ensure_ascii=False))
        except Exception as e:
            print(f"FAILED: {e}")


def gather_context() -> str:
    """Run all searches, return combined context string."""
    sections = []
    for query in build_search_queries():
        result = brave_search(query)
        sections.append(f"## Search: {query}\n{result}")
    return "\n\n".join(sections)


def load_system_prompt() -> str:
    return (BASE_DIR / "prompts" / "futbol_skill.md").read_text()


def generate_report(system_prompt: str, context: str, model: str) -> str:
    client = OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=OPENROUTER_API_KEY,
    )
    now_et = datetime.now(ZoneInfo("America/New_York")).strftime("%A, %b %d at %-I:%M %p ET")
    user_message = (
        f"Current time: {now_et}\n\n"
        f"Web search results:\n\n{context}\n\n"
        f"Generate the soccer digest now."
    )
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
    )
    return response.choices[0].message.content


def _prune_stale_index_entries(r: redis.Redis) -> None:
    """Remove any timestamps from runs:index whose run:* key no longer exists."""
    timestamps = [
        ts.decode() if isinstance(ts, bytes) else ts
        for ts in r.lrange("runs:index", 0, -1)
    ]
    if not timestamps:
        return

    # Batch all EXISTS checks into one round-trip
    pipe = r.pipeline()
    for ts in timestamps:
        pipe.exists(f"run:{ts}")
    exists_flags = pipe.execute()

    # Remove the ones that came back missing
    for ts, exists in zip(timestamps, exists_flags):
        if not exists:
            r.lrem("runs:index", 0, ts)
            print(f"Pruned stale index entry: {ts}")


def save_run_to_redis(timestamp: str, reports: dict[str, str]) -> None:
    """Store one run's reports in Redis and update the run index."""
    r = redis.from_url(os.environ["REDIS_URL"])
    generated_at = datetime.now(ZoneInfo("America/New_York")).isoformat()

    run_data = {
        "timestamp": timestamp,
        "generated_at": generated_at,
        "reports": reports,
    }
    r.set(f"run:{timestamp}", json.dumps(run_data))
    r.lpush("runs:index", timestamp)
    _prune_stale_index_entries(r)
    r.ltrim("runs:index", 0, MAX_RUNS_IN_INDEX - 1)
    print(f"Saved run {timestamp} to Redis")
    
def send_to_telegram(timestamp: str, report: str) -> None:
    """Send the primary report to Telegram with a link to the site.

    Fails silently — Redis is the source of truth; Telegram is just notification.
    """
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("Telegram not configured (missing token or chat_id); skipping")
        return

    site_url = f"https://samiryuja.dev/projects/futbol-report?run={timestamp}"
    header = f"⚽ New Futbol Report\nCompare all four models: {site_url}\n\n"

    # Telegram's per-message limit is 4096 characters.
    # Reserve room for the header and a truncation footer.
    max_body = 4096 - len(header) - 80
    body = report
    if len(body) > max_body:
        body = body[:max_body].rstrip() + f"\n\n…(truncated — full report: {site_url})"

    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={
                "chat_id": chat_id,
                "text": header + body,
                "disable_web_page_preview": True,
            },
            timeout=10,
        )
        resp.raise_for_status()
        print("Sent report to Telegram")
    except Exception as e:
        print(f"Telegram send failed: {e}")

def run_pipeline() -> str:
    """The actual work: search, generate, save. Returns the run timestamp."""
    timestamp = datetime.now(ZoneInfo("America/New_York")).strftime("%Y%m%d_%H%M%S")
    models = [
        "anthropic/claude-sonnet-4.6",
        "moonshotai/kimi-k2.6",
        "qwen/qwen3.6-flash",
        "google/gemma-4-31b-it",
    ]

    print("Gathering web context...")
    context = gather_context()
    system_prompt = load_system_prompt()

    reports = {}
    for model in models:
        print(f"Generating report with {model}...")
        try:
            report = generate_report(system_prompt, context, model)
            reports[model] = report
        except Exception as e:
            print(f"FAILED for {model}: {e}")
            continue

    if reports:
            save_run_to_redis(timestamp, reports)
            primary_model = "anthropic/claude-sonnet-4.6"
            if primary_model in reports:
                send_to_telegram(timestamp, reports[primary_model])

    print(f"All done. Reports for timestamp {timestamp}")
    return timestamp


def handler(event, context):
    """Lambda entry point. EventBridge triggers this."""
    timestamp = run_pipeline()
    return {"statusCode": 200, "timestamp": timestamp}


def main():
    """Local entry point — for `uv run main.py` on your laptop."""
    if "--debug-search" in sys.argv:
        debug_search()
        return
    run_pipeline()


if __name__ == "__main__":
    main()