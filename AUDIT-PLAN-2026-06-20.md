# Futbol Report Wrap-Up Plan - 2026-06-20

Goal: make the public report cards clean, conservative, and good enough for a resume project tonight with the smallest safe changes.

## Phase 1 - Markdown Output Contract

Problem: the website renders model output as Markdown. Single newlines collapse, so dense schedule paragraphs look messy inside each model card.

Changes:

- Update `prompts/futbol_skill.md` to require valid Markdown structure.
- Use one heading per major section.
- Use one day heading per date.
- Use one bullet per match.
- Use one bullet per key update.
- Remove the current "compact layout" wording if it encourages paragraph packing.
- Remove or rewrite the stale "Use WebSearch" / "send via Telegram reply" instruction because `main.py` already gathers context and handles Telegram.

Target shape:

```markdown
## FIFA World Cup 2026 - Group Stage

### Sat, Jun 20
- Netherlands 5-1 Sweden - Final, Group F. Brobbey 5', 17'; Gakpo 47', 54'; Summerville 89'; Elanga 59'.
- Germany vs Ivory Coast - 4:00 PM ET, BMO Field, Toronto.

### Sun, Jun 21
- Japan vs Tunisia - 12:00 AM ET, Estadio BBVA, Monterrey.
```

Checks:

- Rendered card has clear line breaks without depending on manual HTML.
- No day has multiple fixtures collapsed into one paragraph.
- Every fixture is its own Markdown bullet.
- Key updates are bullets, not emoji paragraphs.
- Telegram remains readable after truncation.

Milestone:

- One Sonnet-only run produces a clean card layout without frontend changes.

## Phase 2 - Factual Guardrails

Problem: the model is still making plausible but unsupported claims, especially around qualification and elimination.

Changes:

- Add a hard prompt rule: do not say "qualified", "clinched", "won group", "eliminated", or "must win" unless a search result explicitly says that exact status.
- Add "playing for seeding" to the same forbidden-inference list.
- Add a hard prompt rule: if standings implications are unclear, use neutral wording like "important Group F match" instead of making a table-based inference.
- Add a conflict rule: when sources disagree, write "reports differ" or omit the detail.
- For coaching conflicts, prefer major named outlets only when two credible sources agree; otherwise write "reports differ" or omit the replacement.

Checks:

- No unsupported "Sweden eliminated" style claims.
- No inferred group winner or seeding claims unless explicitly sourced.
- Manager changes with conflicting sources do not get blended into one definitive sentence.
- Tunisia coach replacement does not name multiple contradictory replacements as fact.

Milestone:

- Key updates read conservative and sourced, even if less dramatic.

## Phase 3 - Midnight And Date Handling

Problem: the previous fix improved source context, but the output still moved Japan vs Tunisia from Sunday 12:00 AM ET to Saturday 11:00 PM ET.

Changes:

- Add a prompt rule: use Eastern Time exactly as shown in search results.
- Add a prompt rule: `12:00 AM ET` belongs to the calendar date shown next to that fixture.
- Add a prompt rule: do not convert from local venue time unless the source already provides ET.

Checks:

- Japan vs Tunisia appears under `Sun, Jun 21` at `12:00 AM ET`.
- "Next match" uses the same date/time convention as the schedule body.
- No local-time rollover creates a different ET date.

Milestone:

- The known midnight rollover case is correct in a fresh Sonnet-only run.

## Phase 4 - Context Cleanup

Problem: the assembled context is useful, but it still carries noisy entities, and model output can contain terminal/control junk.

Changes:

- Add `import html` in `main.py`.
- Update `_strip_html()` in `main.py` to strip tags first, then run `html.unescape()`.
- Clean model output before storing or sending reports by removing ANSI escape sequences and control characters.
- Keep `discussions` excluded; the Reddit table is only in the raw debug dump.
- Keep FAQ formatting; it is useful and not the source of the current problem.
- Defer URL dedupe unless the context grows beyond budget again.

Checks:

- `context.txt` has no residual HTML tags.
- `context.txt` has no raw entities like `&#x27;`.
- `context.txt` has no `align-center` table dump.
- Final report text has no ANSI/control characters.
- Total context stays around the current budget, roughly 30K tokens.

Milestone:

- Context is cleaner without changing the Brave query strategy.

## Phase 5 - Smoke Test And User Deploy

Problem: a full local pipeline writes to Redis and sends Telegram. The safer path is one local model smoke test, then user deploy.

Changes:

- Run context build only.
- Run one Sonnet-only report.
- Inspect the rendered Markdown text manually.
- Rebuild `lambda.zip`.
- Let the user upload Lambda and run final deployed testing.

Checks:

- `uv run python -c "import main; main.gather_context()"` prints sane per-query sizes.
- Sonnet-only output has valid Markdown bullets and correct dates.
- No obvious unsupported claims in the first screen of the card.
- No ANSI/control characters appear in the final report text.
- `lambda.zip` is rebuilt after code/prompt changes.

Milestone:

- The zip is ready for user deployment.

## Tonight cutoff

Ship these if time is tight:

1. Prompt Markdown contract.
2. Qualification/elimination guardrail.
3. Midnight ET rule.
4. `html.unescape()` context cleanup.
5. Model-output control character cleanup.
6. One Sonnet-only smoke test.
7. Rebuild `lambda.zip`.

Defer these:

- URL dedupe.
- Reworking search queries for Serie A and La Liga.
- Frontend rendering changes.
- Model lineup changes.
