import redis

import html
import os
import sys
import time
import unicodedata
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
    # Haiku ignores reasoning.max_tokens, so no cap is set.
    # Dec 1: reasoning exceeded 8k (typical 2.2–4.3k); 16k headroom.
    "anthropic/claude-haiku-5.5": {"max_tokens": 16000},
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
    """Build news queries (fixtures and standings come from football-data.org)."""
    today = datetime.now(ZoneInfo("America/New_York")).date()
    month_year = today.strftime("%B %Y")
    return [
        # === Followed teams (combined per league) ===
        f"Manchester City Liverpool Arsenal news injuries team news {month_year}",
        f"Roma Como Napoli Lazio news injuries team news {month_year}",
        f"Real Madrid Atletico Madrid Barcelona news injuries team news {month_year}",
        # === Other clubs / league storylines ===
        f"Inter Milan form results news {month_year}",
        f"La Liga news storylines results transfers {month_year}",
        f"Serie A news storylines Milan Juventus results {month_year}",
        f"Premier League news storylines results {month_year}",
        f"Champions League news storylines {month_year}",
        # === Transfer window + managers ===
        f"January transfer window {today.year + (1 if today.month > 6 else 0)} biggest rumors targets deals {month_year}",
        f"biggest manager sacked appointed coaching change major clubs {month_year}",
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


# football-data.org competitions we pull fixtures for (display order).
FIXTURE_COMPETITIONS = [
    ("PL", "Premier League"),
    ("SA", "Serie A"),
    ("PD", "La Liga"),
    ("CL", "Champions League"),
]
COMP_NAMES = dict(FIXTURE_COMPETITIONS)
STANDINGS_COMPETITIONS = ["PL", "SA"]

# Followed teams, by football-data.org team ID (names in comments).
FOLLOWED_TEAMS: dict[str, list[int]] = {
    "PL": [
        65,  # Manchester City
        64,  # Liverpool
        57,  # Arsenal
    ],
    "SA": [  # priority order
        100,  # Roma
        7397,  # Como
        113,  # Napoli
        110,  # Lazio
    ],
    "PD": [
        86,  # Real Madrid
        78,  # Atlético Madrid
        81,  # Barcelona
    ],
}
ALL_FOLLOWED_IDS = {tid for ids in FOLLOWED_TEAMS.values() for tid in ids}
TOP_N_CLASH = 4  # "both teams currently top 4" for the Top-4 clash tag
STANDINGS_TOP_N = 5

TAG_YOURS, TAG_TOP4, TAG_KO = "Your team", "Top-4 clash", "Knockout"

_FINISHED = {"FINISHED", "AWARDED"}
_LIVE = {"IN_PLAY", "PAUSED"}
_OFF = {"POSTPONED", "SUSPENDED", "CANCELLED"}
_LEAGUE_STAGES = {"REGULAR_SEASON", "LEAGUE_STAGE"}
ET = ZoneInfo("America/New_York")


def _team_name(team: dict | None) -> str:
    team = team or {}
    return team.get("shortName") or team.get("name") or "TBD"


def _team_id(team: dict | None) -> int | None:
    return (team or {}).get("id")


def _match_label(m: dict) -> str:
    """'Matchday 13' for league play, else the prettified stage ('Last 16')."""
    stage = m.get("stage") or ""
    if stage in _LEAGUE_STAGES or not stage:
        return f"Matchday {m['matchday']}" if m.get("matchday") else ""
    return stage.replace("_", " ").title()


# --- standings -------------------------------------------------------------
def standings_rows(standings_json: dict) -> list[dict]:
    """The TOTAL table from a /competitions/{code}/standings response."""
    for st in standings_json.get("standings", []):
        if st.get("type") == "TOTAL":
            return st.get("table", [])
    return []


def top_n_ids(rows: list[dict], n: int = TOP_N_CLASH) -> set[int]:
    return {r["team"]["id"] for r in rows if r.get("position", 99) <= n}


def format_standings_block(rows_by_comp: dict[str, list[dict]]) -> str:
    """Top 5 per competition, plus followed teams outside the top 5 (with position)."""
    out = []
    for code in STANDINGS_COMPETITIONS:
        rows = rows_by_comp.get(code)
        if not rows:
            continue
        rows = sorted(rows, key=lambda r: r["position"])
        followed = set(FOLLOWED_TEAMS.get(code, []))

        def line(r):
            mark = " ⭐" if r["team"]["id"] in followed else ""
            # Bullets, not "N." — Markdown renderers renumber ordered lists,
            # which turned "8. Napoli" into "6." after a gap.
            return (
                f"- {r['position']} · {_team_name(r['team'])} — {r['points']} pts "
                f"({r['playedGames']} played){mark}"
            )

        out.append(f"## {COMP_NAMES[code]}")
        out.extend(line(r) for r in rows[:STANDINGS_TOP_N])
        out.extend(
            line(r) for r in rows[STANDINGS_TOP_N:] if r["team"]["id"] in followed
        )
        out.append("")
    return "\n".join(out).strip()


# --- fixtures: inclusion rules + formatting -----------------------------------
def classify_match(m: dict, comp: str, top4: set[int] | None = None) -> list[str]:
    """Reason tags for including a match; an empty list means "leave it out".

    PL/SA: involves a followed team, or both teams currently top 4.
    PD:    both teams followed (big clashes only).
    CL:    knockout stages -> all; league stage -> involves any followed team.
    """
    home, away = _team_id(m.get("homeTeam")), _team_id(m.get("awayTeam"))
    teams = [t for t in (home, away) if t is not None]
    if comp in ("PL", "SA"):
        followed = set(FOLLOWED_TEAMS[comp])
        if any(t in followed for t in teams):
            return [TAG_YOURS]
        if top4 and home in top4 and away in top4:
            return [TAG_TOP4]
        return []
    if comp == "PD":
        followed = set(FOLLOWED_TEAMS["PD"])
        return [TAG_YOURS] if len(teams) == 2 and all(t in followed for t in teams) else []
    if comp == "CL":
        tags = []
        if (m.get("stage") or "") != "LEAGUE_STAGE":
            tags.append(TAG_KO)
        if any(t in ALL_FOLLOWED_IDS for t in teams):
            tags.insert(0, TAG_YOURS)
        return tags
    return []


MUST_WATCH = "🔥 MUST WATCH"
_NOT_UPCOMING = _FINISHED | _OFF


def is_must_watch(m: dict, comp: str, top4: set[int] | None = None) -> bool:
    """Display marker for an already-included match (inclusion rules unchanged).

    Only upcoming/live matches qualify. PL/SA: both teams currently top 4.
    PD: always (every included PD match is a both-followed clash).
    CL: knockout stages.
    """
    if m.get("status") in _NOT_UPCOMING:
        return False
    if comp in ("PL", "SA"):
        home, away = _team_id(m.get("homeTeam")), _team_id(m.get("awayTeam"))
        return bool(top4) and home in top4 and away in top4
    if comp == "PD":
        return True
    if comp == "CL":
        return (m.get("stage") or "") != "LEAGUE_STAGE"
    return False


def format_fixture_row(m: dict, must_watch: bool = False) -> tuple[datetime, str]:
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
    if must_watch:
        line += f" {MUST_WATCH}"
    return dt, line


def format_fixtures_block(
    matches: list[dict], top4_by_comp: dict[str, set[int]], start, end
) -> tuple[str, int]:
    """Filter by inclusion rules + ET window, group by competition then ET date.

    Returns (markdown block, match count); block is "" when nothing qualifies.
    """
    rows_by_comp: dict[str, list] = {}
    for m in matches:
        comp = (m.get("competition") or {}).get("code")
        if comp not in COMP_NAMES:
            continue
        tags = classify_match(m, comp, top4_by_comp.get(comp))
        if not tags:
            continue
        dt, line = format_fixture_row(m, is_must_watch(m, comp, top4_by_comp.get(comp)))
        if start <= dt.date() <= end:
            rows_by_comp.setdefault(comp, []).append((dt, _team_name(m.get("homeTeam")), line))

    out, count = [], 0
    for code, name in FIXTURE_COMPETITIONS:
        rows = rows_by_comp.get(code)
        if not rows:
            continue
        rows.sort(key=lambda r: (r[0], r[1]))  # kickoff, then home team
        out.append(f"## {name}")
        cur = None
        for dt, _home, line in rows:
            d = dt.strftime("%a, %b %-d")
            if d != cur:
                out.append(f"### {d}")
                cur = d
            out.append(line)
        out.append("")
        count += len(rows)
    return "\n".join(out).strip(), count


def fixture_alert_notes(errors: dict[str, str]) -> list[str]:
    """Alert lines for football-data.org problems (empty when every call worked).

    Error keys: "matches", "standings:PL", "standings:SA".
    """
    notes = []
    if "matches" in errors:
        notes.append(
            f"Fixtures unavailable — matches call failed ({sanitize_error(errors['matches'], 80)}). "
            "Reports are search-only."
        )
    bad = {k.split(":", 1)[1]: v for k, v in errors.items() if k.startswith("standings:")}
    if bad:
        detail = "; ".join(f"{c}: {sanitize_error(e, 60)}" for c, e in bad.items())
        kind = "unavailable" if len(bad) >= len(STANDINGS_COMPETITIONS) else "partial"
        notes.append(f"Standings {kind} — failed: {detail}")
    return notes


def _fd_get(key: str, path: str, params: dict | None = None) -> dict:
    resp = requests.get(
        f"https://api.football-data.org/v4/{path}",
        headers={"X-Auth-Token": key},
        params=params,
        timeout=15,
    )
    resp.raise_for_status()
    return resp.json()


def fetch_football_data(days: int = 7) -> tuple[str, str, dict[str, str]]:
    """Fetch fixtures + standings from football-data.org (3 calls per run).

    1 x /matches?competitions=PL,SA,PD,CL for yesterday..+days (ET), and
    2 x /competitions/{PL,SA}/standings. Returns (fixtures_block,
    standings_block, errors); errors maps a call name to its error text.
    Never raises — callers degrade to search-only and alert on errors.
    """
    key = os.environ.get("FOOTBALL_DATA_API_KEY")
    if not key:
        print("FOOTBALL_DATA_API_KEY not set; skipping fixtures (search-only)")
        return "", "", {"matches": "FOOTBALL_DATA_API_KEY not set"}

    today = datetime.now(ET).date()
    start, end = today - timedelta(days=1), today + timedelta(days=days)
    errors: dict[str, str] = {}

    # Standings first: the top-4 sets drive the "Top-4 clash" inclusion rule.
    rows_by_comp: dict[str, list[dict]] = {}
    for code in STANDINGS_COMPETITIONS:
        try:
            rows_by_comp[code] = standings_rows(_fd_get(key, f"competitions/{code}/standings"))
        except Exception as e:
            errors[f"standings:{code}"] = sanitize_error(e)
            print(f"Standings API failed for {code}: {errors[f'standings:{code}']}")
    top4 = {c: top_n_ids(r) for c, r in rows_by_comp.items()}

    matches: list[dict] = []
    try:
        matches = _fd_get(
            key,
            "matches",
            {
                "competitions": ",".join(c for c, _ in FIXTURE_COMPETITIONS),
                # UTC dates; one extra day at the end so late-evening ET kickoffs
                # (next UTC day) are included. Exact ET filtering happens later.
                "dateFrom": start.isoformat(),
                "dateTo": (end + timedelta(days=1)).isoformat(),
            },
        ).get("matches", [])
    except Exception as e:
        errors["matches"] = sanitize_error(e)
        print(f"Fixture API failed: {errors['matches']}")

    fixtures, count = format_fixtures_block(matches, top4, start, end)
    standings = format_standings_block(rows_by_comp)
    if not fixtures and "matches" not in errors:
        print("Fixture API returned no qualifying matches in window")
    print(f"Fixtures: {count} matches {start}..{end} ({len(fixtures)} chars); "
          f"standings: {len(standings)} chars")
    return fixtures, standings, errors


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


def _usage_line(
    model: str, outcome: str, latency_s: float, response=None, error=None
) -> str:
    """One log line per model call. Metadata only: never prompts, content or keys."""
    usage = getattr(response, "usage", None)
    details = getattr(usage, "completion_tokens_details", None)
    choices = getattr(response, "choices", None) or []
    fields = {
        "model": model,
        "outcome": outcome,
        "finish": getattr(choices[0], "finish_reason", None) if choices else None,
        "prompt": getattr(usage, "prompt_tokens", None),
        "completion": getattr(usage, "completion_tokens", None),
        "reasoning": getattr(details, "reasoning_tokens", None),
        "provider": getattr(response, "provider", None),
        "gen_id": getattr(response, "id", None),
        "latency_s": round(latency_s, 1),
    }
    if error is not None:
        # Type and HTTP status only: error messages can echo request details.
        fields["error"] = type(error).__name__
        fields["status"] = getattr(error, "status_code", None)
    return "usage " + " ".join(
        f"{k}={'n/a' if v is None or v == '' else ' '.join(str(v).split())}"
        for k, v in fields.items()
    )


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

    def log_usage(outcome: str, response=None, error=None) -> None:
        elapsed = time.monotonic() - started
        print(_usage_line(model, outcome, elapsed, response, error))

    try:
        raw = client.chat.completions.with_raw_response.create(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            timeout=REQUEST_TIMEOUT_S,
            **config,
        )
    except Exception as e:
        log_usage("error", error=e)
        raise
    try:
        response = raw.parse()
    except Exception as e:
        log_usage("error", error=e)
        dump_path = _dump_raw_failure(model, raw)
        print(f"Raw response dump written to {dump_path}")
        raise
    try:
        text = extract_content(response)
    except ValueError as e:
        log_usage("empty", response)
        choices = getattr(response, "choices", None) or []
        if choices and getattr(choices[0], "finish_reason", None) == "length":
            usage = getattr(response, "usage", None)
            details = getattr(usage, "completion_tokens_details", None)
            completion = getattr(usage, "completion_tokens", None)
            reasoning = getattr(details, "reasoning_tokens", None)
            # Carried in the message so the Telegram alert line shows the counts.
            raise ValueError(
                f"{e} (completion={'n/a' if completion is None else completion}, "
                f"reasoning={'n/a' if reasoning is None else reasoning})"
            ) from e
        raise
    log_usage("ok", response)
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


# --- Telegram HTML rendering ---------------------------------------------------
_HEADING_RE = re.compile(r"^\s*#{1,6}\s*(\S.*)$")
_RULE_RE = re.compile(r"^\s*([-*_])(\s*\1){2,}\s*$")
_BULLET_RE = re.compile(r"^(\s*)[-*]\s+")
_LINK_RE = re.compile(r"\[([^\]\n]+)\]\((https?://[^)\s]+)\)")
_BOLD_RE = re.compile(r"\*\*(.+?)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*(?!\*)([^*\n]+?)(?<!\*)\*(?!\*)")
_TAG_RE = re.compile(r"<[^>]+>")
_SECTION_EMOJI = {"fixtures": "🏟️", "standings": "📊", "news": "📰"}


def _starts_with_emoji(text: str) -> bool:
    return bool(text) and unicodedata.category(text[0]) in ("So", "Sk")


def _tags_balanced(html_line: str) -> bool:
    stack = []
    for m in re.finditer(r"<(/?)(\w+)[^>]*>", html_line):
        closing, name = m.group(1), m.group(2).lower()
        if not closing:
            stack.append(name)
        elif not stack or stack.pop() != name:
            return False
    return not stack


def _inline_to_html(text: str) -> str:
    """Escape, then convert links/bold/italic; strip stray * markers. Underscores untouched."""
    text = html.escape(text, quote=False)  # & < >
    links: list[str] = []

    def stash(m: re.Match) -> str:
        url = m.group(2).replace('"', "%22")
        links.append(f'<a href="{url}">{m.group(1)}</a>')
        return f"\x00{len(links) - 1}\x00"

    text = _LINK_RE.sub(stash, text)
    text = _BOLD_RE.sub(r"<b>\1</b>", text)
    text = _ITALIC_RE.sub(r"<i>\1</i>", text)
    text = text.replace("*", "")  # unmatched leftovers
    return re.sub(r"\x00(\d+)\x00", lambda m: links[int(m.group(1))], text)


def _plain_inline(text: str) -> str:
    """Markdown-ish text -> plain text (used when a line's HTML would be malformed)."""
    text = _LINK_RE.sub(r"\1 (\2)", text)
    return html.escape(text.replace("*", ""), quote=False)


def markdown_line_to_html(line: str) -> str | None:
    """Convert one report line to Telegram-HTML. None means "drop this line".

    Always returns balanced tags; a line whose markup would nest badly is
    degraded to escaped plain text rather than risk a Telegram 400.
    """
    if _RULE_RE.match(line):
        return None
    line = line.rstrip()
    m = _HEADING_RE.match(line)
    if m:
        title = m.group(1).replace("*", "").strip()
        sec = re.match(r"(fixtures|standings|news)\b", title, re.I)
        if sec and not _starts_with_emoji(title):
            title = f"{_SECTION_EMOJI[sec.group(1).lower()]} {title}"
        out = f"<b>{html.escape(title, quote=False)}</b>"
        return out
    bullet = _BULLET_RE.match(line)
    prefix = ""
    if bullet:
        prefix = f"{bullet.group(1)}• "
        line = line[bullet.end():]
    out = prefix + _inline_to_html(line)
    if not _tags_balanced(out):
        out = prefix + _plain_inline(line)
    return out


def report_to_html_lines(report: str) -> list[str]:
    lines = []
    for raw in report.splitlines():
        conv = markdown_line_to_html(raw)
        if conv is None:
            continue
        if not conv.strip() and lines and not lines[-1].strip():
            continue  # collapse repeated blank lines
        lines.append(conv)
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    return lines


def html_to_plain(text: str) -> str:
    """Tags removed (links become 'text (url)'), entities unescaped."""
    text = re.sub(r'<a href="([^"]*)">(.*?)</a>', r"\2 (\1)", text)
    return html.unescape(_TAG_RE.sub("", text))


def visible_len(html_text: str) -> int:
    """UTF-16 length of what Telegram shows for an HTML message (tags stripped)."""
    return _utf16_len(html.unescape(_TAG_RE.sub("", html_text)))


def build_telegram_payloads(
    timestamp: str,
    report: str,
    model: str | None = None,
    is_fallback: bool = False,
    title_prefix: str = "",
) -> tuple[str, str]:
    """(html_message, plain_message), each within Telegram's 4096 UTF-16 unit limit.

    Report lines are added one at a time while visible text + footer + 20 slack
    fits; truncation happens on a line boundary and ends with "…". The header
    and footer are always included.
    """
    run_url = f"https://samiryuja.dev/projects/futbol-report?run={timestamp}"
    title = f"{title_prefix}⚽ Futbol Report"
    label = (
        f"(Primary model failed — this report is from {model})"
        if is_fallback and model
        else None
    )
    footer_text = f"Compare all {len(MODELS)} models →"
    body_html = report_to_html_lines(report)

    def assemble(lines: list[str], *, plain: bool, ellipsis: bool) -> str:
        if plain:
            head = [title] + ([label] if label else [])
            foot = f"{footer_text} {run_url}"
            body = [html_to_plain(l) for l in lines]
        else:
            head = [f"<b>{html.escape(title, quote=False)}</b>"] + (
                [html.escape(label, quote=False)] if label else []
            )
            foot = f'<a href="{run_url}">{footer_text}</a>'
            body = lines
        parts = head + [""] + body + (["…"] if ellipsis else []) + ["", foot]
        return "\n".join(parts)

    def measure(text: str, plain: bool) -> int:
        return _utf16_len(text) if plain else visible_len(text)

    out = []
    for plain in (False, True):
        limit = 4096 - 20
        if measure(assemble(body_html, plain=plain, ellipsis=False), plain) <= limit:
            out.append(assemble(body_html, plain=plain, ellipsis=False))
            continue
        kept: list[str] = []
        for line in body_html:
            if measure(assemble(kept + [line], plain=plain, ellipsis=True), plain) > limit:
                break
            kept.append(line)
        while kept and not kept[-1].strip():
            kept.pop()
        out.append(assemble(kept, plain=plain, ellipsis=True))
    return out[0], out[1]


def build_telegram_message(
    timestamp: str,
    report: str,
    model: str | None = None,
    is_fallback: bool = False,
    title_prefix: str = "",
) -> str:
    """The HTML message (see build_telegram_payloads)."""
    return build_telegram_payloads(timestamp, report, model, is_fallback, title_prefix)[0]


def _telegram_post(payload: dict) -> tuple[bool, int | None]:
    """POST sendMessage. Never raises; returns (ok, http_status_or_None)."""
    token = os.environ.get("TELEGRAM_BOT_TOKEN")
    chat_id = os.environ.get("TELEGRAM_CHAT_ID")
    if not token or not chat_id:
        print("Telegram not configured (missing token or chat_id); skipping")
        return False, None
    try:
        resp = requests.post(
            f"https://api.telegram.org/bot{token}/sendMessage",
            json={"chat_id": chat_id, **payload},
            timeout=10,
        )
        resp.raise_for_status()
        return True, resp.status_code
    except Exception as e:
        # requests errors can embed the URL (and so the bot token) — scrub it.
        print(f"Telegram send failed: {sanitize_error(e)}".replace(token, "<token>"))
        return False, getattr(getattr(e, "response", None), "status_code", None)


def _post_telegram(text: str) -> bool:
    """Plain-text message (alerts). Never raises; returns True on success."""
    return _telegram_post({"text": text, "disable_web_page_preview": True})[0]


def send_report_message(html_text: str, plain_text: str) -> bool:
    """HTML first; on a 400 (bad markup) resend once as plain text."""
    ok, status = _telegram_post(
        {
            "text": html_text,
            "parse_mode": "HTML",
            "link_preview_options": {"is_disabled": True},
        }
    )
    if ok or status != 400:
        return ok
    print("Telegram rejected the HTML message (400); resending as plain text")
    return _telegram_post(
        {"text": plain_text, "link_preview_options": {"is_disabled": True}}
    )[0]


def send_to_telegram(
    timestamp: str,
    report: str,
    model: str | None = None,
    is_fallback: bool = False,
    title_prefix: str = "",
) -> bool:
    """Send the chosen report to Telegram. Redis is the source of truth."""
    html_text, plain_text = build_telegram_payloads(
        timestamp, report, model, is_fallback, title_prefix
    )
    ok = send_report_message(html_text, plain_text)
    if ok:
        print("Sent report to Telegram")
    return ok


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
              f"{visible_len(msg)} visible UTF-16 units, HTML):\n" + msg[:600] + "\n…")


def run_pipeline(dry_run: bool = False) -> str:
    """The actual work: search, generate, save. Returns the run timestamp."""
    timestamp = datetime.now(ZoneInfo("America/New_York")).strftime("%Y%m%d_%H%M%S")

    print("Gathering web context...")
    context = gather_context()
    schedule, standings, fixture_errors = fetch_football_data()
    alert_notes = fixture_alert_notes(fixture_errors)
    parts = []
    if schedule:
        parts.append(
            "# OFFICIAL FIXTURE SCHEDULE — followed teams and big matches only "
            "(authoritative — exact ET dates/times/matchups; rows ending in "
            f"{MUST_WATCH} are the must-watch games)\n" + schedule
        )
    if standings:
        parts.append(
            "# OFFICIAL STANDINGS (authoritative — use positions and points verbatim)\n"
            + standings
        )
    parts.append(
        "# WEB SEARCH CONTEXT (news/color only — NOT for fixture dates/times or "
        f"standings)\n{context}" if parts else context
    )
    combined = "\n\n".join(parts)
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
