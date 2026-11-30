import redis

import html
import os
import sys
import time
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

# Model lineup. PRIMARY_MODEL's report is the one sent to Telegram.
MODELS = [
    "anthropic/claude-haiku-5.5",
    "deepseek/deepseek-v4.1-flash",
    "qwen/qwen3.8-flash",
    "google/gemma-4-31b-it",
]
PRIMARY_MODEL = "anthropic/claude-haiku-5.5"

# Per-call limits. An explicit max_tokens matters beyond cost control: OpenRouter
# reserves max_tokens x price up front, and an unset value made Sonnet fail with
# 402 once the balance dipped below that reservation.
REQUEST_TIMEOUT_S = 180
_REASONING_CAP = {"reasoning": {"max_tokens": 2000}}
MODEL_CONFIG: dict[str, dict] = {
    # Haiku ignores reasoning.max_tokens (spends ~2-4k regardless), so no cap is set; max_tokens is raised to leave room for the content.
    "anthropic/claude-haiku-5.5": {"max_tokens": 8000},
    # Providers ignore reasoning.max_tokens for DeepSeek (one spent all 6000 tokens thinking -> empty content), so reasoning is off.
    "deepseek/deepseek-v4.1-flash": {
        "max_tokens": 6000,
        "extra_body": {"reasoning": {"enabled": False}},
    },
    "qwen/qwen3.8-flash": {
        "max_tokens": 6000,
        "extra_body": {
            **_REASONING_CAP,
            "provider": {"order": ["alibaba"], "allow_fallbacks": True},
        },
    },
    "google/gemma-4-31b-it": {"max_tokens": 6000},
}
DEFAULT_MODEL_CONFIG = {"max_tokens": 6000}
ERROR_TRUNCATE_CHARS = 150
SECRET_SHAPED_RE = re.compile(
    r"(sk-[A-Za-z0-9_\-]{8,}|bot\d+:[A-Za-z0-9_\-]{10,}|Bearer\s+\S+|redis[s]?://\S+)"
)
ANSI_ESCAPE_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")


def build_search_queries() -> list[str]:
    """Build queries covering near-term fixtures across active competitions."""
    today = datetime.now(ZoneInfo("America/New_York")).date()
    week_end = today + timedelta(days=7)
    date_range = f"{today.strftime('%B %-d')} to {week_end.strftime('%B %-d %Y')}"
    month_year = today.strftime("%B %Y")
    return [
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
        f"Champions League current matchday fixtures kickoff times {date_range}",
        f"biggest soccer matches this week {date_range}",
        # === Transfer window ===
        f"January transfer window {today.year + (1 if today.month > 6 else 0)} biggest rumors targets deals {month_year}",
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


FIXTURE_COMPETITIONS = [
    ("PL", "Premier League"),
    ("SA", "Serie A"),
    ("CL", "Champions League"),
]
_FINISHED = {"FINISHED", "AWARDED"}
_LIVE = {"IN_PLAY", "PAUSED"}
_OFF = {"POSTPONED", "SUSPENDED", "CANCELLED"}
_LEAGUE_STAGES = {"REGULAR_SEASON", "LEAGUE_STAGE"}
ET = ZoneInfo("America/New_York")


def _team_name(team: dict | None) -> str:
    team = team or {}
    return team.get("shortName") or team.get("name") or "TBD"


def _match_label(m: dict) -> str:
    """'Matchday 13' for league play, else the prettified stage ('Last 16')."""
    stage = m.get("stage") or ""
    if stage in _LEAGUE_STAGES or not stage:
        return f"Matchday {m['matchday']}" if m.get("matchday") else ""
    return stage.replace("_", " ").title()


def format_fixture_row(m: dict) -> tuple[datetime, str]:
    """One match -> (kickoff in ET, markdown bullet)."""
    dt = datetime.fromisoformat(m["utcDate"].replace("Z", "+00:00")).astimezone(ET)
    home, away = _team_name(m.get("homeTeam")), _team_name(m.get("awayTeam"))
    label = _match_label(m)
    suffix = f" ({label})" if label else ""
    status = m.get("status")
    ft = (m.get("score") or {}).get("fullTime") or {}
    score = f"{ft.get('home', '?')}–{ft.get('away', '?')}"
    if status in _FINISHED:
        line = f"- {home} {score} {away} — FT{suffix}"
    elif status in _LIVE:
        tag = "HT" if status == "PAUSED" else "LIVE"
        line = f"- {tag}: {home} {score} {away}{suffix}"
    elif status in _OFF:
        line = f"- {home} vs {away} — {status}{suffix}"
    else:  # SCHEDULED / TIMED
        line = f"- {dt.strftime('%-I:%M %p')} ET — {home} vs {away}{suffix}"
    return dt, line


def format_fixtures_block(
    matches_by_comp: dict[str, list[dict]], start, end
) -> tuple[str, int]:
    """Group matches by competition, then ET date. Window is inclusive ET dates.

    Returns (markdown block, match count); block is "" when there are no matches.
    """
    out, count = [], 0
    for _code, name in FIXTURE_COMPETITIONS:
        rows = []
        for m in matches_by_comp.get(_code, []):
            dt, line = format_fixture_row(m)
            if start <= dt.date() <= end:
                rows.append((dt, line))
        if not rows:
            continue
        rows.sort(key=lambda r: r[0])
        out.append(f"## {name}")
        cur = None
        for dt, line in rows:
            d = dt.strftime("%a, %b %-d")
            if d != cur:
                out.append(f"### {d}")
                cur = d
            out.append(line)
        out.append("")
        count += len(rows)
    return "\n".join(out).strip(), count


def fixture_alert_notes(errors: dict[str, str]) -> list[str]:
    """Alert lines for fixture-API problems (empty list when all competitions worked)."""
    if not errors:
        return []
    detail = "; ".join(f"{c}: {sanitize_error(e, 60)}" for c, e in errors.items())
    if len(errors) >= len(FIXTURE_COMPETITIONS):
        return [f"Fixtures unavailable — all competition calls failed ({detail}). Reports are search-only."]
    return [f"Fixtures partial — failed: {detail}"]


def fetch_fixtures(days: int = 7) -> tuple[str, dict[str, str]]:
    """Fetch PL/SA/CL fixtures (yesterday .. +days, ET) from football-data.org.

    Returns (block, errors). block is "" if nothing usable; errors maps competition
    code -> error text for every call that failed (never raises).
    """
    key = os.environ.get("FOOTBALL_DATA_API_KEY")
    if not key:
        print("FOOTBALL_DATA_API_KEY not set; skipping fixtures (search-only)")
        return "", {c: "FOOTBALL_DATA_API_KEY not set" for c, _ in FIXTURE_COMPETITIONS}

    today = datetime.now(ET).date()
    start, end = today - timedelta(days=1), today + timedelta(days=days)
    matches_by_comp: dict[str, list[dict]] = {}
    errors: dict[str, str] = {}
    for code, _name in FIXTURE_COMPETITIONS:
        try:
            resp = requests.get(
                f"https://api.football-data.org/v4/competitions/{code}/matches",
                headers={"X-Auth-Token": key},
                # UTC dates; one extra day at the end so late-evening ET kickoffs
                # (next UTC day) are included. Exact ET filtering happens below.
                params={
                    "dateFrom": start.isoformat(),
                    "dateTo": (end + timedelta(days=1)).isoformat(),
                },
                timeout=15,
            )
            resp.raise_for_status()
            matches_by_comp[code] = resp.json().get("matches", [])
        except Exception as e:
            errors[code] = sanitize_error(e)
            print(f"Fixture API failed for {code}: {errors[code]}")

    block, count = format_fixtures_block(matches_by_comp, start, end)
    if not block:
        print("Fixture API returned no matches in window; search-only")
        return "", errors
    print(f"Fixtures: {count} matches {start}..{end} ({len(block)} chars)")
    return block, errors


def load_system_prompt() -> str:
    return (BASE_DIR / "prompts" / "futbol_skill.md").read_text()


def extract_content(response) -> str:
    """Pull non-empty text out of a chat completion, or raise ValueError.

    Reasoning models can spend the whole token budget thinking and return
    content=None/"" — that must be a failure, not a blank report.
    """
    choices = getattr(response, "choices", None) or []
    if not choices:
        raise ValueError("response had no choices")
    choice = choices[0]
    content = getattr(choice.message, "content", None)
    text = _clean_model_output(content) if content else ""
    if not text or not text.strip():
        finish = getattr(choice, "finish_reason", None)
        raise ValueError(f"empty content (finish_reason={finish})")
    return text


def _collect_stats(response, latency_s: float) -> dict:
    usage = getattr(response, "usage", None)
    extra = getattr(usage, "model_extra", None) or {}
    details = getattr(usage, "completion_tokens_details", None)
    return {
        "latency_s": round(latency_s, 1),
        "prompt_tokens": getattr(usage, "prompt_tokens", None),
        "completion_tokens": getattr(usage, "completion_tokens", None),
        "reasoning_tokens": getattr(details, "reasoning_tokens", None),
        "cost": extra.get("cost"),
    }


def generate_report(
    system_prompt: str, context: str, model: str, stats: dict | None = None
) -> str:
    # max_retries=0 keeps the worst case bounded: 4 models x 180s = 720s < the
    # Lambda's 900s timeout. A failed model is reported, not retried.
    client = OpenAI(
        base_url="https://openrouter.ai/api/v1",
        api_key=OPENROUTER_API_KEY,
        max_retries=0,
    )
    now_et = datetime.now(ZoneInfo("America/New_York")).strftime(
        "%A, %b %d at %-I:%M %p ET"
    )
    user_message = (
        f"Current time: {now_et}\n\n"
        f"Web search results:\n\n{context}\n\n"
        f"Generate the soccer digest now."
    )
    config = MODEL_CONFIG.get(model, DEFAULT_MODEL_CONFIG)
    started = time.monotonic()
    raw = client.chat.completions.with_raw_response.create(
        model=model,
        messages=[
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_message},
        ],
        timeout=REQUEST_TIMEOUT_S,
        **config,
    )
    try:
        response = raw.parse()
    except Exception:
        dump_path = _dump_raw_failure(model, raw)
        print(f"Raw response dump written to {dump_path}")
        raise
    text = extract_content(response)
    if stats is not None:
        stats.update(_collect_stats(response, time.monotonic() - started))
    return text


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


def sanitize_error(err: object, limit: int = ERROR_TRUNCATE_CHARS) -> str:
    """One-line, secret-scrubbed, truncated error text for alerts."""
    text = " ".join(str(err).split())
    text = SECRET_SHAPED_RE.sub("<redacted>", text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def select_telegram_report(
    reports: dict[str, str], primary: str = PRIMARY_MODEL
) -> tuple[str, str, bool] | None:
    """Pick the report to send: (model, report, is_fallback), or None if empty.

    Primary wins; otherwise the first successful report in MODELS order.
    """
    if not reports:
        return None
    if primary in reports:
        return primary, reports[primary], False
    for model in MODELS:
        if model in reports:
            return model, reports[model], True
    model = next(iter(reports))  # a model outside MODELS; still better than silence
    return model, reports[model], True


def format_failure_alert(
    failures: dict[str, str], total: int, notes: list[str] | None = None
) -> str:
    """Short alert text: failed models (errors truncated/scrubbed) + extra notes."""
    lines = []
    if failures:
        lines.append(f"⚠️ Futbol Report: {len(failures)}/{total} models failed")
        for model, err in failures.items():
            lines.append(f"• {model}: {sanitize_error(err)}")
        if len(failures) >= total:
            lines.append("All models failed — no report was saved.")
    else:
        lines.append("⚠️ Futbol Report alert")
    for note in notes or []:
        lines.append(f"• {note}")
    return "\n".join(lines)


def build_telegram_message(
    timestamp: str, report: str, model: str | None = None, is_fallback: bool = False
) -> str:
    """Header + (budget-truncated) body, within Telegram's 4096 UTF-16 unit limit."""
    site_url = f"https://samiryuja.dev/projects/futbol-report?run={timestamp}"
    header = f"⚽ New Futbol Report\nSide-by-side model comparison: {site_url}\n"
    if is_fallback and model:
        header += f"(Primary model failed — this report is from {model})\n"
    header += "\n"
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
    return header + body


def _post_telegram(text: str) -> bool:
    """POST one message to Telegram. Never raises; returns True on success."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("Telegram not configured (missing token or chat_id); skipping")
        return False
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, "text": text, "disable_web_page_preview": True},
            timeout=10,
        )
        resp.raise_for_status()
        return True
    except Exception as e:
        # requests errors can embed the URL (and so the bot token) — scrub it.
        print(f"Telegram send failed: {sanitize_error(e)}".replace(token, "<token>"))
        return False


def send_to_telegram(
    timestamp: str, report: str, model: str | None = None, is_fallback: bool = False
) -> None:
    """Send the chosen report to Telegram. Redis is the source of truth."""
    if _post_telegram(build_telegram_message(timestamp, report, model, is_fallback)):
        print("Sent report to Telegram")


def send_failure_alert(
    failures: dict[str, str], total: int, notes: list[str] | None = None
) -> None:
    if _post_telegram(format_failure_alert(failures, total, notes)):
        print("Sent failure alert to Telegram")


def _print_dry_run(
    timestamp: str, reports: dict, failures: dict, stats: dict, total: int,
    notes: list[str],
) -> None:
    print("\n" + "=" * 70 + "\nDRY RUN — no Redis save, no Telegram\n" + "=" * 70)
    for model in MODELS:
        if model in stats:
            st = stats[model]
            print(
                f"[{model}] latency={st.get('latency_s')}s "
                f"in={st.get('prompt_tokens')} out={st.get('completion_tokens')} "
                f"reasoning={st.get('reasoning_tokens')} cost=${st.get('cost')}"
            )
        if model in failures:
            print(f"[{model}] FAILED: {sanitize_error(failures[model])}")
        if model in reports:
            print("  --- first 15 lines ---")
            for line in reports[model].splitlines()[:15]:
                print(f"  | {line}")
    if failures or notes:
        print("\nWould send alert:\n" + format_failure_alert(failures, total, notes))
    if picked := select_telegram_report(reports):
        model, report, is_fb = picked
        msg = build_telegram_message(timestamp, report, model, is_fb)
        print(f"\nWould send to Telegram ({model}, fallback={is_fb}, "
              f"{_utf16_len(msg)} UTF-16 units):\n" + msg[:600] + "\n…")


def run_pipeline(dry_run: bool = False) -> str:
    """The actual work: search, generate, save. Returns the run timestamp."""
    timestamp = datetime.now(ZoneInfo("America/New_York")).strftime("%Y%m%d_%H%M%S")

    print("Gathering web context...")
    context = gather_context()
    schedule, fixture_errors = fetch_fixtures()
    alert_notes = fixture_alert_notes(fixture_errors)
    combined = (
        (
            "# OFFICIAL FIXTURE SCHEDULE — Premier League, Serie A, Champions League "
            "(authoritative — exact ET dates/times/matchups)\n"
            f"{schedule}\n\n"
            "# WEB SEARCH CONTEXT (news/color only — NOT for fixture dates/times)\n"
            f"{context}"
        )
        if schedule
        else context
    )
    system_prompt = load_system_prompt()

    reports: dict[str, str] = {}
    failures: dict[str, str] = {}
    stats: dict[str, dict] = {}
    for model in MODELS:
        print(f"Generating report with {model}...")
        stats[model] = {}
        try:
            reports[model] = generate_report(
                system_prompt, combined, model, stats[model]
            )
        except Exception as e:
            failures[model] = sanitize_error(e, limit=500)
            print(f"FAILED for {model}: {sanitize_error(e, limit=500)}")

    if dry_run:
        _print_dry_run(timestamp, reports, failures, stats, len(MODELS), alert_notes)
        if not reports:
            raise RuntimeError("All models failed (dry run)")
        return timestamp

    if failures or alert_notes:
        send_failure_alert(failures, len(MODELS), alert_notes)
    if not reports:
        raise RuntimeError(
            f"All {len(MODELS)} models failed: "
            + "; ".join(f"{m}: {sanitize_error(e, 80)}" for m, e in failures.items())
        )

    save_run_to_redis(timestamp, reports)
    model, report, is_fallback = select_telegram_report(reports)
    send_to_telegram(timestamp, report, model, is_fallback)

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
    run_pipeline(dry_run="--dry-run" in sys.argv)


if __name__ == "__main__":
    main()
