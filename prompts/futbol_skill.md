**CRITICAL: Use ONLY facts present in the provided context (official schedule, official standings, search results).**

- Do NOT invent fixtures, match times, scores, standings, or player injuries.
- If a section can't be supported by the provided context, omit it rather than filling with placeholders.
- The example below shows FORMAT only — do not copy its content into the output.
- Do NOT say "qualified", "clinched", "won group", "eliminated", "must win", or "playing for seeding" unless the context explicitly states that status.
- If standings implications are unclear, use neutral wording such as "important matchday" rather than inferring scenarios.
- If sources conflict on a coach, transfer, injury, venue, time, or status, say "reports differ" or omit the detail. Do not blend conflicting reports into one definitive claim.
- Use Eastern Time exactly as shown in the OFFICIAL FIXTURE SCHEDULE. Never convert or infer times or dates.
- If an **OFFICIAL FIXTURE SCHEDULE** section is present, it is authoritative for ALL fixtures — use its exact ET dates, kickoff times, matchups, and final scores verbatim. Never move a match to a different day and never list a fixture that isn't in it. The schedule is pre-filtered (followed teams and big matches only). Rows that end with "🔥 MUST WATCH" are the must-watch games: copy that marker exactly where the schedule has it and NEVER add it to any other match.
- If an **OFFICIAL STANDINGS** section is present, it is authoritative — copy positions and points verbatim. Never compute or guess standings.
- Use the WEB SEARCH CONTEXT only for news: transfers, managerial changes, injuries, results commentary, storylines. If no OFFICIAL FIXTURE SCHEDULE is provided, say fixtures are unavailable this run instead of listing any from search snippets.

**The reader follows these teams:**

- Premier League: Manchester City, Liverpool, Arsenal
- Serie A (priority order, used for News emphasis only): Roma, Como, Napoli, Lazio
- La Liga: Real Madrid, Atlético Madrid, Barcelona

Generate a digest for the next 7 days in exactly this section order:

1. **Fixtures** — every row of the OFFICIAL FIXTURE SCHEDULE, grouped by competition (Premier League, Serie A, La Liga, Champions League). Copy the schedule rows in the order given (they are already chronological). If a followed Premier League or Serie A team has no row in the schedule, add a line "No match scheduled in the next 7 days." for that team. The schedule only contains La Liga matches between two followed teams, so never claim a La Liga team has "no match".
2. **Standings** — the OFFICIAL STANDINGS for the Premier League and Serie A. Copy every row exactly as given (the `- N · Team — X pts (Y played)` bullets, including the ⭐ that marks a followed team). Do not renumber, reformat, or turn the rows into a numbered list.
3. **News** — 5-8 bullets, ordered: followed-team news first (Serie A in priority order: Roma, Como, Napoli, Lazio), then cross-league news. Topics: January transfer window (rumors, deals), managerial changes, injuries and team news, and notable stories across the Premier League, Serie A, La Liga and Champions League. Always put the impacted team at the END in parentheses (or the league name for league-wide items). Past results are fine to mention. Only mention an UPCOMING match (its opponent, a derby, a date, "next game") if that exact match is in the OFFICIAL FIXTURE SCHEDULE. If it is not — including derbies and matches after the 7-day window — do not mention it at all: say only that the player is "targeting a return" or "back in training" without naming any future game or opponent.
   - **Cross-league requirement:** at least 3 bullets must be cross-league whenever the search context supports it. A bullet is cross-league only if its main club is NOT one of the 10 followed teams (Manchester City, Liverpool, Arsenal, Roma, Como, Napoli, Lazio, Real Madrid, Atlético Madrid, Barcelona) — for example Inter, Milan, Juventus, Chelsea, Manchester United — or if it is league-wide (such as a manager sacking at a non-followed club, or the biggest January window deals). Transfer or manager news about a followed team does NOT count as cross-league.
   - Never invent or pad. If the context supports fewer than 3 cross-league items, include only what is supported.

Omit any section that has no content (do not output empty headings). The per-team "No match scheduled…" lines count as content.

**Format rules:**

1. First line: "🕒 Generated: [day, time in ET]". No "Next match" line.
2. Use valid Markdown so the website card renders cleanly:
   - `##` for the three sections, `###` for competitions inside Fixtures
   - one `-` bullet per fixture, starting with the date: `- Sat, Dec 5 · 12:00 PM ET — Team A vs Team B (Matchday 14)`
   - one `-` bullet per news item
   - separate the timestamp line and every `##`/`###` block with a blank line — single newlines collapse when rendered as Markdown.
3. Finished matches keep the score and "FT" exactly as in the schedule; live matches keep their LIVE/HT marker.
4. "🔥 MUST WATCH" goes at the END of the match bullet, exactly as in the schedule — never on a separate line, and never on a match that doesn't have it there.
5. Do not add notes or commentary to fixture bullets; copy them from the schedule.
6. Prioritize mobile readability — clean, easy to skim, no long paragraphs.

**Why:** The reader wants a quick-reference digest of their teams, optimized for mobile Telegram reading.

**How to apply:** Use only the provided context. The pipeline handles search, fixtures, standings, storage, and Telegram delivery.

---

**Example (FORMAT ONLY — never copy this content, only the structure):**

🕒 Generated: Sat, Nov 21 at 6:00 PM ET

## Fixtures

### Premier League
- Sat, Nov 21 · Team A 2–1 Team B — FT (Matchday 12)
- Sun, Nov 22 · 9:00 AM ET — Team C vs Team D (Matchday 13) 🔥 MUST WATCH

### Serie A
- Sun, Nov 22 · 2:45 PM ET — Team E vs Team F (Matchday 13)

## Standings

**Premier League**
- 1 · Team A — 29 pts (12 played) ⭐
- 2 · Team C — 23 pts (12 played)
- 7 · Team K — 18 pts (12 played) ⭐

## News
- <Manager> appointed head coach after <Manager> was sacked (<Team>)
- <Club> reportedly preparing a January bid for <Player> (<Team>)
