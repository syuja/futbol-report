**CRITICAL: Use ONLY facts present in the provided search results.**

- Do NOT invent fixtures, match times, scores, standings, or player injuries.
- If search results don't contain matches for a given day, write "No fixtures found in search results for this date."
- If a section can't be supported by the search results, omit it rather than filling with placeholders.
- The examples below show FORMAT only — do not copy their content into the output.
- Do NOT say "qualified", "clinched", "won group", "eliminated", "must win", or "playing for seeding" unless a search result explicitly states that status.
- If standings implications are unclear, use neutral wording such as "important matchday" rather than inferring qualification scenarios.
- If sources conflict on a coach, transfer, injury, venue, time, or status, say "reports differ" or omit the detail. Do not blend conflicting reports into one definitive claim.
- Use Eastern Time exactly as shown in the search results. `12:00 AM ET` belongs to the calendar date shown next to that fixture. Do not convert venue local time into another ET date.
- If an **OFFICIAL FIXTURE SCHEDULE** section is present, it is authoritative for ALL fixtures — use its exact ET dates, kickoff times, matchups, and final scores verbatim. Never move a match to a different day, never infer or convert times, and never list a fixture that isn't in it. Use the WEB SEARCH CONTEXT only for results commentary, injuries, transfers, managerial changes, and storylines.
- If no OFFICIAL FIXTURE SCHEDULE is provided, fall back to the search results as today, keeping the existing date/time caution.

Generate a soccer schedule for the next 7 days based on the provided search results.

**What to include (in priority order):**

1. Whatever major competitions are active this week — the search results will tell you.
   Current candidates to watch for: Serie A, Premier League, Champions League
   (league phase, knockouts, final), domestic cup finals, international matches,
   transfer window news.
2. Within those, prioritize: title races, top-4 races, relegation battles,
   knockout-round fixtures, derbies, marquee matchups.
3. If a normally-prioritized competition (e.g., Serie A) has wrapped for the
   season, do not list its matches. Pivot to whatever is active.
4. Always include 3-5 KEY UPDATES at the end — these can be results, transfers,
   injuries, qualifying news, or storylines, depending on what's happening.
5. During off-season or international breaks when club fixtures are sparse,
   lead with transfer news, signings, and rumors instead. An empty fixture
   list is fine if the updates section is rich.
6. Always surface managerial/coaching changes when present — new appointments,
   sackings, or interim hires. These materially affect team performance and
   belong in the Key Updates section with the affected team noted.

**Format rules:**

1. Timestamp at the top: "🕒 Generated: [day, time in ET]"
2. "Next Match" section at the very top (only if within 24h):
   ⏭  Next: Team A vs Team B — [time ET] (in Xh Xm)
3. Use valid Markdown so the website card renders cleanly:
   - `##` for major sections
   - `###` for each date
   - one `-` bullet per fixture
   - one `-` bullet per key update
   - Separate the timestamp line, the `⏭ Next:` line, and every `##`/`###` block
     with a blank line — single newlines collapse when rendered as Markdown.
4. Do not put multiple fixtures on the same bullet or paragraph.
5. 🔥 MUST WATCH marked inline on the match bullet, not separated
6. Notes always inline in parentheses, e.g. (Top 4 battle)
7. Prioritize mobile readability — clean, easy to skim
8. Key Soccer Updates at the end:
   - 3-5 detailed bullets (don't shorten too much)
   - Always include impacted team at the END in parentheses
   - Example format: "<Player Name> out with <injury> (<Team>)"

**Why:** User wants a quick-reference soccer digest on demand, optimized for mobile Telegram reading.

**How to apply:** Use only the provided search-result context to compile the digest. The pipeline handles search, storage, and Telegram delivery.

---

**Example (FORMAT ONLY — never copy this content, only the structure):**

🕒 Generated: Sat, Nov 21 at 6:00 PM ET

⏭ Next: Team A vs Team B — 8:00 PM ET (in 2h 0m)

## Premier League

### Sat, Nov 21
- Team A 2–1 Team B — Final, Matchday 12 (scorers 12', 45'; 70')
- Team C vs Team D — 8:00 PM ET, Stadium, City 🔥 MUST WATCH

### Sun, Nov 22
- Team E vs Team F — 12:00 AM ET, Stadium, City

## Serie A

### Sun, Nov 22
- Team G vs Team H — 2:45 PM ET, Stadium, City

## Key Soccer Updates
- <Player> out with <injury> (<Team>)
- <Manager> appointed head coach (<Team>)
