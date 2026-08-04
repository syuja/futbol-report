import redis

import html
import os
import sys
import re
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
ANSI_ESCAPE_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")


def build_search_queries() -> list[str]:
    """Build queries covering near-term fixtures across active competitions."""
    today = datetime.now(ZoneInfo("America/New_York")).date()
    week_end = today + timedelta(days=7)
    date_range = f"{today.strftime('%B %-d')} to {week_end.strftime('%B %-d %Y')}"
    month_year = today.strftime("%B %Y")
    return [
        # === WORLD CUP 2026 (concluded — parked) ===
        # f"FIFA World Cup 2026 fixtures today tomorrow {date_range} kickoff times",
        # f"World Cup 2026 results scores yesterday {month_year}",
        # f"World Cup 2026 group standings tables qualification {month_year}",
        # f"World Cup 2026 knockout round bracket schedule {month_year}",
        # f"World Cup 2026 top performers goals standout players {month_year}",
        # f"World Cup 2026 injuries suspensions team news {date_range}",
        # f"World Cup 2026 biggest matches upsets storylines this week {date_range}",
        # f"FIFA World Cup 2026 schedule fixtures United States Mexico Canada",
        # f"World Cup 2026 group draw teams matches",
        # === Transfers + manager news (Serie A, La Liga, major clubs) ===
        f"Serie A news transfers results Napoli Milan Inter Juventus {month_year}",
        f"La Liga news transfers Real Madrid Barcelona Atletico {month_year}",
        f"biggest manager sacked appointed coaching change major clubs {month_year}",
        # === Serie A / Champions League (restored post-WC) ===
        f"Serie A fixtures {date_range} schedule kickoff times",
        f"Serie A current matchday fixtures all games Saturday Sunday {month_year}",
        f"Serie A standings {month_year} points relegation Champions League qualification",
        f"Serie A results past weekend {month_year}",
        f"football manager changes news {month_year}",
        f"Champions League fixtures {date_range}",
        f"Champions League final 2026 schedule preview",
        f"biggest soccer matches this week {date_range}",
        # === Post-World Cup transfer window (breakout players + big names) ===
        f"World Cup 2026 breakout players summer transfers where moving {month_year}",
        f"biggest summer transfers completed rumors {month_year}",
        f"World Cup standout players transfer interest clubs chasing {month_year}",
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


def _strip_html(text: str) -> str:
    """Remove HTML tags/entities Brave embeds in descriptions and answers."""
    return html.unescape(re.sub(r"<[^>]+>", "", text or ""))


def _utf16_len(s: str) -> int:
    """Length in UTF-16 code units — what Telegram actually counts against 4096."""
    return len(s.encode("utf-16-le")) // 2


def _clean_model_output(text: str | None) -> str:
    """Remove terminal/control sequences before storing or sending reports."""
    without_ansi = ANSI_ESCAPE_RE.sub("", text or "")
    return CONTROL_CHAR_RE.sub("", without_ansi)


def _dump_raw_failure(model: str, raw) -> str:
    """Dump a raw OpenRouter response to logs/ for diagnosis. Returns the path."""
    out_dir = BASE_DIR / "logs" / "raw_failures"
    os.makedirs(out_dir, exist_ok=True)
    timestamp = datetime.now(ZoneInfo("America/New_York")).strftime("%Y%m%d_%H%M%S")
    safe_model = re.sub(r"[/.]", "_", model)
    path = out_dir / f"{safe_model}_{timestamp}.txt"

    # with_raw_response defers parsing, so the body text is still available even
    # when .parse() chokes on a truncated/invalid payload. Accessor names vary
    # across openai SDK versions — try the common ones.
    status = getattr(raw, "status_code", None)
    headers = dict(getattr(raw, "headers", {}) or {})
    body = ""
    for attr in ("text", "content"):
        try:
            val = getattr(raw, attr)
            body = val.decode("utf-8", "replace") if isinstance(val, bytes) else val
            if body:
                break
        except Exception:
            continue
    if not body:
        try:
            body = raw.http_response.text
        except Exception:
            body = "<could not read raw body>"

    with open(path, "w", encoding="utf-8") as f:
        f.write(f"model: {model}\nstatus: {status}\n")
        f.write(f"headers: {json.dumps(headers, default=str, indent=2)}\n\n")
        f.write("=== raw body ===\n")
        f.write(body)
    return str(path)


def _format_result(r: dict, snippet_cap: int | None = 3) -> str:
    """One web result -> a compact, source-attributed block.

    snippet_cap caps extra_snippets; pass None to keep them all (the dated
    fixtures schedule is exactly what gets clipped at 3).
    """
    age = r.get("age", "")
    when = f" ({age})" if age else ""
    block = f"- {_strip_html(r.get('title', ''))}{when}: {_strip_html(r.get('description', ''))}"
    snippets = r.get("extra_snippets", [])
    if snippet_cap is not None:
        snippets = snippets[:snippet_cap]
    for snip in snippets:
        block += f"\n    • {_strip_html(snip)}"
    if url := r.get("url"):
        block += f"\n    [source: {url}]"
    return block


def brave_search(query: str, count: int = 10, snippet_cap: int | None = 3) -> str:
    """Call Brave Search API, return concatenated, source-attributed context.

    Includes web results (with recency, source URL, and extra snippets) plus any
    FAQ-style Q&A Brave assembled. News/videos/etc. are intentionally skipped.
    """
    data = _brave_request(query, count)
    sections: list[str] = []

    if web := data.get("web", {}).get("results", []):
        sections.append(
            "WEB RESULTS:\n" + "\n".join(_format_result(r, snippet_cap) for r in web)
        )

    if faq := data.get("faq", {}).get("results", []):
        qa = "\n".join(
            f"- Q: {_strip_html(f.get('question', ''))}\n  A: {_strip_html(f.get('answer', ''))}"
            for f in faq
        )
        sections.append("FAQ:\n" + qa)

    return "\n\n".join(sections)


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
        # The fixtures/schedule query carries the dated rows that get clipped at
        # 3 snippets — let it through uncapped; cap the rest to control tokens.
        cap = None if "fixtures" in query.lower() else 3
        result = brave_search(query, snippet_cap=cap)
        section = f"## Search: {query}\n{result}"
        print(
            f"  context +{len(section):>6} chars  (~{len(section) // 4:>5} tok)  {query[:48]}"
        )
        sections.append(section)
    combined = "\n\n".join(sections)
    print(f"Total context: {len(combined)} chars (~{len(combined) // 4} tokens)")
    return combined


def _pretty_group(match: dict) -> str:
    """Human label for a match: 'Group E', else prettified stage ('Round Of 16')."""
    group = match.get("group")
    if group:
        return group.replace("_", " ").title()
    stage = match.get("stage") or ""
    return stage.replace("_", " ").title()


def fetch_fixtures(days: int = 7) -> str:
    """Fetch the authoritative WC fixture list (ET-formatted) from football-data.org.

    Returns a clearly-labeled dated block, or "" if unavailable (graceful fallback to
    search-only — non-breaking).
    """
    key = os.environ.get("FOOTBALL_DATA_API_KEY")
    if not key:
        print("FOOTBALL_DATA_API_KEY not set; skipping fixtures (search-only)")
        return ""

    et = ZoneInfo("America/New_York")
    today = datetime.now(et).date()
    try:
        resp = requests.get(
            "https://api.football-data.org/v4/competitions/WC/matches",
            headers={"X-Auth-Token": key},
            params={
                "dateFrom": (today - timedelta(days=1)).isoformat(),
                "dateTo": (today + timedelta(days=days)).isoformat(),
            },
            timeout=15,
        )
        resp.raise_for_status()
        matches = resp.json().get("matches", [])
    except Exception as e:
        print(f"Fixture API failed, falling back to search-only: {e}")
        return ""

    rows = []
    for m in matches:
        dt = datetime.fromisoformat(m["utcDate"].replace("Z", "+00:00")).astimezone(et)
        home = (m.get("homeTeam") or {}).get("name") or "TBD"
        away = (m.get("awayTeam") or {}).get("name") or "TBD"
        label = _pretty_group(m)
        if m.get("status") == "FINISHED":
            ft = (m.get("score") or {}).get("fullTime") or {}
            matchup = f"{home} {ft.get('home', '?')}–{ft.get('away', '?')} {away}"
            suffix = f" ({label}, FINAL)" if label else " (FINAL)"
        else:
            matchup = f"{home} vs {away}"
            suffix = f" ({label})" if label else ""
        rows.append((dt, f"- {dt.strftime('%-I:%M %p')} ET — {matchup}{suffix}"))

    if not rows:
        print("Fixture API returned no matches in window; search-only")
        return ""

    rows.sort(key=lambda r: r[0])
    lines, cur_date = [], None
    for dt, line in rows:
        d = dt.strftime("%a, %b %-d")
        if d != cur_date:
            lines.append(f"### {d}")
            cur_date = d
        lines.append(line)
    block = "\n".join(lines)
    print(f"Fixtures: {len(rows)} matches over {days + 1} days ({len(block)} chars)")
    return block


def load_system_prompt() -> str:
    return (BASE_DIR / "prompts" / "futbol_skill.md").read_text()


def generate_report(system_prompt: str, context: str, model: str) -> str:
    client = OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=OPENROUTER_API_KEY,
    )
    now_et = datetime.now(ZoneInfo("America/New_York")).strftime(
        "%A, %b %d at %-I:%M %p ET"
    )
    user_message = (
        f"Current time: {now_et}\n\n"
        f"Web search results:\n\n{context}\n\n"
        f"Generate the soccer digest now."
    )
    raw = client.chat.completions.with_raw_response.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
    )
    try:
        response = raw.parse()
    except Exception:
        dump_path = _dump_raw_failure(model, raw)
        print(f"Raw response dump written to {dump_path}")
        raise
    return _clean_model_output(response.choices[0].message.content)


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
    footer = f"\n\n…(truncated — full report: {site_url})"

    # Telegram's per-message limit is 4096 UTF-16 code units (emoji/em-dashes
    # count as 2). Budget header + footer in UTF-16 so a truncated message
    # can't overflow. 20 units of slack for safety.
    max_body = 4096 - _utf16_len(header) - _utf16_len(footer) - 20
    body = report
    if _utf16_len(body) > max_body:
        while _utf16_len(body) > max_body:
            body = body[:-30]
        body = body.rstrip() + footer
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
    schedule = fetch_fixtures()
    combined = (
        (
            "# OFFICIAL FIXTURE SCHEDULE (authoritative — exact ET dates/times/matchups)\n"
            f"{schedule}\n\n"
            "# WEB SEARCH CONTEXT (news/color only — NOT for fixture dates/times)\n"
            f"{context}"
        )
        if schedule
        else context
    )
    system_prompt = load_system_prompt()

    reports = {}
    for model in models:
        print(f"Generating report with {model}...")
        try:
            report = generate_report(system_prompt, combined, model)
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
