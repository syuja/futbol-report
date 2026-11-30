# Job Search Progress Tracker

> Last updated: May 31, 2026 (~11:30 PM ET)
> Maintained as a working doc — update at the end of each session.
> Scope: covers both `futbol-report` (Python/Lambda) and `samiryuja.dev` (Next.js/Vercel).

---

## TL;DR — read this first if you're picking up fresh

**Project 0 is essentially done.** A live, scheduled, serverless multi-model LLM comparison is running at https://samiryuja.dev/projects/futbol-report. It's backed by a Python pipeline on AWS Lambda (triggered by EventBridge every 3 days), persists to Redis on Vercel, renders side-by-side on a Next.js site, has live voting with localStorage dedup, sends a Telegram notification when a new run lands, and has CI security scanning on both repos. The blog post is published. Both GitHub repos are public.

**What's left for Project 0:** ~30 minutes of cleanup + distribution. List in "What Remains."

**Next big thing after that:** Project 1 from the strategy doc (Hospitable Agent Phase 1 / Airbnb work).

---

## Status Summary

| Milestone | Status |
|---|---|
| Personal site live with custom domain | ✅ Done |
| Real About page (bio + photo) | ✅ Done |
| Vercel Analytics enabled | ✅ Done |
| Newsletter form hidden (no real backend) | ✅ Done |
| Soccer bot mapped & documented | ✅ Done |
| Futbol-report repo + Python prototype running | ✅ Done |
| Multi-model pipeline (4 models via OpenRouter) | ✅ Done |
| First real eval run with comparative findings | ✅ Done |
| Persistence layer (Redis on Vercel, TTL + index hygiene) | ✅ Done |
| Comparison view on `samiryuja.dev` | ✅ Done |
| Run history selector | ✅ Done |
| Visitor voting with localStorage dedup | ✅ Done |
| Project linked in site Projects list | ✅ Done |
| Migration to Lambda + EventBridge | ✅ Done |
| First scheduled auto-run confirmed (May 28, 7:10 AM ET) | ✅ Done |
| Telegram delivery from Lambda | ✅ Done |
| Project writeup page (intro + how-it-works + diagram + repo links) | ✅ Done |
| Blog post published on samiryuja.dev | ✅ Done |
| Harlie decommissioned | ✅ Done |
| CI security scanning on `futbol-report` (gitleaks + osv-scanner + Dependabot) | ✅ Done |
| CI security scanning on `samiryuja.dev` (warn-only on osv) | ✅ Done |
| Dependency upgrade on `samiryuja.dev` (Next 16, TS 6, Redis 6) | ✅ Done |
| GitHub Pages workflow removed | ✅ Done |
| Smoke test the upgraded site | ⏳ Tomorrow |
| Manual visual check of upgraded site | ⏳ Tomorrow |
| Projects-page placeholder copy swap | ⏳ Tomorrow (30 sec) |
| Distribution: LinkedIn, Show HN, dev.to | ⏳ Tomorrow |
| Hospitable Agent Phase 1 | ⏳ Project 1 (next) |
| Airbnb coverage problem | ⏳ Project 1 (next) |

---

## What Got Done (full history)

### Personal Site — `samiryuja.dev` (May 20, 26, 28-31)

- Domain `samiryuja.dev` registered ($12.98/yr on Cloudflare; renewal annual)
- GitHub repo `syuja/samiryuja.dev` forked from `tailwind-nextjs-starter-blog` (Timothy Lin's template)
- Updated `data/siteMetadata.js` — name, title, description, GitHub, LinkedIn
- Deployed to Vercel with auto-deploy from `main`, custom domain + SSL
- Cleared template example content; replaced template author placeholder ("Tails Azimuth") with real bio + photo on `/about`
- Husky pre-commit hook (`lint-staged` + Prettier) confirmed working — auto-formats before commit
- Vercel Analytics enabled (page views, top routes, referrers visible in Vercel dashboard)
- Newsletter signup form hidden (template had Buttondown placeholder; no real subscriber backend)
- Site live at https://samiryuja.dev ✅

### Futbol Report — generator (May 20–21)

- Mapped existing harlie setup (cron → tmux → Claude Code → skill → Telegram MCP)
- Created `futbol-report` repo with `uv` (Python 3.12)
- Dependencies: `openai`, `requests`, `python-dotenv`, `redis`
- API keys in `.env` (gitignored): Brave Search, OpenRouter, Redis URL
- Ported skill markdown to `prompts/futbol_skill.md`; cleaned out dead Claude Code frontmatter; added anti-hallucination clause and off-season transfer/manager line
- Built `main.py` (deliberately kept as one flat file — works fine in Lambda): Brave Search with `freshness=pw`, 13 dated queries covering Serie A / Champions League / World Cup 2026 / transfers / manager changes / generic catch-all; multi-model loop over 4 model slugs via OpenRouter; writes runs to Redis

### Futbol Report — website (May 25–26)

- Provisioned Redis on Vercel (30 MB hobby tier, named `futbol-reports`)
- `lib/redis.ts` — `withRedis` helper + `getLatestRun`, `getRun`, `getAllTimestamps`, `getVotes`, `recordVote`
- `app/projects/futbol-report/page.tsx` — server-rendered comparison page, 2x2 grid, reads `?run=` param
- `RunSelector.tsx` (history dropdown), `VoteButton.tsx`, `app/api/vote/route.ts`
- Added `@/lib/*` path alias to `tsconfig.json`; linked project in `data/projectsData.ts`
- Live at https://samiryuja.dev/projects/futbol-report ✅

### Futbol Report — Lambda + EventBridge migration (May 27–28)

The generator now runs in the cloud on a schedule, not just on the laptop.

- `main.py` made Lambda-ready: added `run_pipeline()`, `handler(event, context)`, removed local file logging (CloudWatch captures stdout), `BASE_DIR` for the prompt path, optional `dotenv` import via try/except so it works locally and on Lambda
- `build_lambda.sh` — packaging script. Builds a Linux-targeted zip with `python3 -m pip --platform manylinux2014_x86_64 --only-binary=:all:`, pinning `pydantic-core==2.46.4` for the correct Linux wheel
- Lambda function `futbol-report-generator` created: Python 3.12, x86_64, handler `main.handler`, timeout 900s, 512 MB; env vars set (Brave / OpenRouter / Redis / later Telegram)
- Deployed via AWS CLI (`aws lambda update-function-code`) after browser upload proved unreliable
- EventBridge Scheduler `futbol-report-schedule`: cron in `America/New_York`, every 3 days, target = Lambda Invoke, auto-created execution role
- **First scheduled auto-run confirmed** at 7:10 AM ET on May 28 — full CloudWatch log shows trigger → Brave → all 4 models → Redis write → site updated. End-to-end serverless pipeline running on its own.

### Hard-won lessons from the Lambda migration (interview-worthy war stories)

- **Runtime/binary mismatch:** Lambda was defaulted to Python 3.14 but the code was bundled for 3.12 — the `pydantic_core` C extension (a `cpython-312` `.so`) couldn't load. Fix: set the Lambda runtime to match the build target.
- **Mac vs. Linux binaries:** `uv`'s `--only-binary` didn't reliably fetch Linux wheels for `pydantic-core`; switching to `python3 -m pip` with explicit `--platform manylinux2014_x86_64` did. The newer tool I trusted was the problem; the older boring tool worked.
- **Optional dependency:** `python-dotenv` isn't bundled for Lambda (env vars come from AWS), so the import had to be wrapped in try/except.
- **Timeout tuning:** default 3s → the pipeline needs ~4 min (13 Brave calls + 4 sequential model calls). Set to 900s ceiling.
- **Browser upload unreliable:** the AWS console zip upload silently didn't refresh the deployed code (SHA-256 unchanged). AWS CLI was the reliable path.
- **Secrets discipline:** API keys leaked twice during deployment by pasting command output and console screenshots — rotated each time. The CI secret scanner is the systematic fix.

### Futbol Report — Redis index hygiene + TTLs (May 28)

- Switched Vercel Redis eviction policy to `volatile-lru` and added a 90-day TTL on `run:*` keys via `ex=7776000`. `votes:*` and `runs:index` have no TTL, so they're protected — only old reports can ever be evicted.
- `MAX_RUNS_IN_INDEX = 50` constant + `LTRIM` after every push to cap the index.
- `_prune_stale_index_entries` helper removes index entries whose `run:*` key is gone. Uses a pipelined `EXISTS` batch (one round-trip) instead of N sequential calls.

### Futbol Report — Telegram delivery from Lambda (May 31)

The original use case is restored — every 3 days, after the Lambda saves to Redis, it sends Claude's report to Telegram with a link to the comparison page on the site.

- Reused the existing "Jean Claude Van Bot" bot token from the harlie days (BotFather → `/mybots` → API Token)
- New env vars on Lambda: `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`
- `send_to_telegram(timestamp, report)` helper added to `main.py` — sends with Markdown parse mode for readable formatting, falls back to plain text if Telegram rejects the markdown, truncates at 4096 chars with a "full report at <url>" line
- Called at end of `run_pipeline()` after `save_run_to_redis()`. Wrapped in try/except — Telegram failure never crashes the pipeline.

### Futbol Report — project writeup live on /projects/futbol-report (May 30–31)

The comparison page is no longer just a grid — it has the full story:

- **Intro section** explaining what the comparison is, what visitors are looking at, with a stated finding ("Claude tends to follow the format most closely, Gemma compresses hardest") followed by an invitation to disagree via the live voting.
- **"How it works" section** with the three-step pipeline description.
- **Architecture diagram** rendered as Tailwind-styled boxes (works in light + dark mode): EventBridge → Lambda → Brave + OpenRouter → Redis → Next.js.
- **Repo links** at the bottom — generator and site, both public.

### Futbol Report — vote dedup with localStorage (May 31)

- `VoteButton.tsx` reads `localStorage` on mount (inside `useEffect` for SSR safety), persists vote state across page reloads.
- Storage key: `futbol-vote:<timestamp>:<model>`.
- All storage access wrapped in try/catch — handles browsers with storage disabled (incognito mode) gracefully.
- Honest soft signal: clearing storage or new browser still allows re-voting. That's documented in the blog post as a limitation.

### Blog post published (May 31)

- Title: "Futbol Report — building a multi-model LLM comparison on AWS Lambda"
- URL: https://samiryuja.dev/blog/futbol-report-multi-model-eval
- Sections: lead/motivation, what comparison shows, how pipeline works (with ASCII diagram), 6 findings, deployment war stories, what I'd do differently, future work, links, thanks
- ~1,600 words. Honest tone, includes the AWS debugging stories as their own section.
- Credits Ryan for letting me run the original bot on his Tailscale-connected machine and for the steady stream of articles and ideas.

### Harlie retired (May 31)

The old cron + tmux + Claude Code session on harlie is shut down. The cloud pipeline is the only running version. Telegram delivery resumed from Lambda.

### CI security scanning on both repos (May 31)

- **`futbol-report`**: `.github/workflows/security.yml` runs gitleaks (full git history scan) + osv-scanner (Google's reusable workflow, pinned to `v2.3.8`, against `uv.lock`). `.github/dependabot.yml` watches pip + github-actions ecosystems on a weekly cadence. Both jobs green.
- **`samiryuja.dev`**: same structure, ecosystem switched to npm, scanning `yarn.lock`. **osv-scanner set to `fail-on-vuln: false`** (warn-only) because the template's transitive dependency graph carries 26 deep-transitive CVEs that aren't directly fixable. CI is green; Dependabot opens PRs as upstream releases land.
- gitleaks confirmed no committed secrets in either repo's history. (Important — there were leaks during the Lambda migration, but they were caught and rotated before commit.)

### Dependency upgrade on `samiryuja.dev` (May 31)

- Originally CI flagged **57 CVEs across 22 packages** from a stale `yarn.lock`.
- `yarn up '*'` triggered a major-version cascade: Next.js 15 → 16, TypeScript 5 → 6, Redis client 5 → 6, ESLint 9 → 10 (later pinned back to 9), `body-scroll-lock` 3.x → 4.0.0-beta (reverted to stable 3.x).
- Required follow-on changes: `lib/redis.ts` updated for Redis v6's typed callbacks; `tsconfig.json` got `jsx: react-jsx` (modern default); `eslint.config.mjs` rewritten for flat-config style; `lint` script switched from `next lint` (removed in Next 16) to direct `eslint` invocation; added `eslint-plugin-jsx-a11y` package.
- `yarn dedupe` knocked out 3 more CVEs.
- Final state: **26 CVEs remain**, all deep transitive. Mostly Medium/High severity in packages like `protobufjs`, `tar`, `qs`, `picomatch`. Dependabot will close them gradually as upstream releases land.
- Removed inherited `.github/workflows/pages.yml` — the template's GitHub Pages workflow, which kept failing because Pages isn't enabled on the repo (we deploy via Vercel).

### Models in current lineup

| Model | Slug | Notes |
|---|---|---|
| Claude Sonnet 4.6 | `anthropic/claude-sonnet-4.6` | Baseline |
| Kimi K2.6 | `moonshotai/kimi-k2.6` | Chinese open-weight MoE |
| Qwen 3.6 Flash | `qwen/qwen3.6-flash` | Small, fast, cheap |
| Gemma 4 31B IT | `google/gemma-4-31b-it` | Google open-weight, dense; cheapest |

These slugs are reviewed quarterly. See "Model upgrade cadence" in backlog.

---

## Architecture (current state)

```
EventBridge Scheduler  (cron in America/New_York, every 3 days)
        │  invokes
        ▼
AWS Lambda  (futbol-report-generator, Python 3.12, 900s timeout, 512 MB)
  main.handler →
    1. Brave Search (~13 queries: fixtures, results, transfers, manager changes)
    2. OpenRouter (same context → 4 models, sequential)
    3. Redis save (TTL 90 days on run:*)
    4. Telegram message (Claude's report + link to comparison page)
        │
        ▼
   Redis (Vercel, volatile-lru, 30 MB hobby tier)        ← shared handoff point
   - run:<timestamp>      = JSON {timestamp, generated_at, reports}   (TTL: 90 days)
   - runs:index           = LIST of timestamps, newest first, capped at 50
   - votes:<ts>:<model>   = integer counter
        │
        ▼
samiryuja.dev/  (Next.js 16 on Vercel)
  /projects/futbol-report  → server-rendered 2x2 grid + history + voting + writeup
  /api/vote                → records votes
  /blog/futbol-report-multi-model-eval  → published blog post

(Local: `uv run main.py` still works for manual runs / testing.)
(Harlie: retired ✅.)
```

---

## Findings from Eval Runs

Real, observable, comparative findings — substance for the blog post and interview talking points.

1. **Search results aren't deterministic.** Running the same Brave query thirty minutes apart returns different result sets — live ranking. Implication: context must be held fixed *within* a run (one Brave call feeds all four models, so it is). Rerunning the same prompt later won't reproduce the result.
2. **A simple anti-hallucination clause worked across all four models.** *"Use ONLY facts present in the provided search results"* generalized across labs (Anthropic, Moonshot, Alibaba, Google). Prompt-level guardrails travel.
3. **Models filter context differently.** An out-of-scope Indian Super League match was filtered out by Claude/Qwen/Gemma but surfaced by Kimi. Same prompt, same data, different prioritization.
4. **Output length varies wildly with model size.** Claude and Kimi used most of the context; Gemma — by far the cheapest — collapsed everything into one-line summaries. Cost and level of detail are correlated.
5. **Format adherence varies too.** Claude > Qwen > Kimi > Gemma. Claude followed the prompt's structure most faithfully; Gemma dropped most of it.
6. **The pipeline survived the off-season without code changes.** When Serie A ended, fixture queries returned nothing. Added two new search categories (transfers, manager changes) and one prompt line — *"if fixtures are sparse, lead with transfer news"* — and reports stayed substantive (Allegri sacking, Guardiola leaving City, World Cup buildup).

---

## Decisions Made

- **Telegram delivery: kept.** Sent as the final step in `run_pipeline()`. Claude's report is the default. Future: vote-winning report.
- **Redis eviction: `volatile-lru` with TTLs on reports.** Reports auto-expire after 90 days; votes and index protected from eviction.
- **OpenRouter as the inference broker, not direct provider SDKs.** Defensible architecture decision — the project's value is the eval, not SDK plumbing.
- **No `main.py` module refactor.** Lambda works as one flat file. Not refactoring ahead of need.
- **Self-hosted blog on `samiryuja.dev`, not Medium/dev.to as primary.** Canonical URL stays on the portfolio.
- **CVE scanning: warn-only on `samiryuja.dev`.** 26 deep-transitive CVEs aren't directly fixable; Dependabot will close them over weeks. Blocking deploys on every CVE is the wrong default for a portfolio project.
- **Model slugs pinned, not floating aliases.** Reproducibility matters more than auto-updating for an eval. Review quarterly.

---

## Service Credits and Account Top-Ups

Set a recurring **monthly calendar reminder** to check these. Usage is currently low, but staying ahead of empty balances avoids silent pipeline failures.

- **OpenRouter** (https://openrouter.ai/settings/credits)
  - Started with $5 credit. Each run costs roughly $0.01-0.05 across 4 models.
  - At every-3-days cadence (~10 runs/month), $5 should last many months — but check.
  - Top up via the Credits page when balance drops below $2.
- **Brave Search API** (https://api.brave.com)
  - Free tier: 2,000 queries/month.
  - Each run = 13 queries → ~130 queries/month at current cadence. Well under the limit.
  - Confirm at the Brave Search API dashboard. No top-up needed unless usage grows.
- **Vercel** (https://vercel.com/dashboard → Storage → futbol-reports)
  - Hobby plan, free for personal use.
  - Redis storage: currently ~2 MB of 30 MB hobby cap. Won't fill.
  - Vercel Analytics: free tier, 10K events/month — plenty.
  - Nothing to top up; just monitor.
- **AWS Lambda + EventBridge** (https://console.aws.amazon.com/billing/)
  - Generous free tier: 1M Lambda requests/month, 400K GB-seconds compute. Pipeline uses ~10 invocations × ~4 min × 512 MB = ~120 GB-seconds/month.
  - Effectively free at this scale. Still: check Cost Explorer monthly so a runaway invocation doesn't surprise you.
- **GitHub** — free for public repos. No top-up needed.
- **Domain renewal** — `samiryuja.dev` ($12.98/year). Set a **calendar reminder for May 2027** before auto-renewal lapses.

If any of the API keys ever feel old: the secret scanner won't catch a *legitimately rotated* key. Rotating quarterly is good hygiene; not urgent.

---

## What Remains — finish Project 0 tomorrow

In priority order. The goal is to land the final cleanup so the next session opens on Project 1.

### Step 1: Smoke test the upgraded site (~3 minutes, automated)

Run the smoke test prompt at `/mnt/user-data/outputs/samiryuja-dev-upgrade-smoke-test.md`. It curl-checks every route, verifies the comparison page renders all four model labels, hits `/api/vote`, scans dev server logs for runtime errors. The Next 16 / Redis 6 upgrade passed `yarn build` and `yarn lint`, but runtime behavior on every page hasn't been verified yet.

### Step 2: Manual visual check (~5 minutes, you)

Open https://samiryuja.dev in a browser:
- Home page, About page, /blog index, the blog post, /projects index, **especially `/projects/futbol-report`**
- On the comparison page: switch runs in the dropdown, click a vote button, confirm it persists across refresh
- Toggle dark mode if your site supports it
- Open in incognito to confirm the pre-existing hydration warning is extension-driven (not your code)

If everything works, you're done with the upgrade.

### Step 3: Swap the projects-page placeholder copy (~30 seconds)

`~/git/samiryuja.dev/app/projects/page.tsx` — find `"Showcase your projects with a hero image (16 x 9)"` and replace with something honest. Suggestions: `"Things I've built."` / `"Side projects and experiments."` / `"Projects I've shipped."`

Commit and push:
```bash
git add app/projects/page.tsx
git commit -m "replace template placeholder with real projects page copy"
git push
```

### Step 4: Distribution (~30-45 minutes spread across the morning)

The blog is published but not promoted. Without distribution, the blog post sits at value 1×; with distribution, it goes 5-10×.

- **LinkedIn post** (any time, same-day reach to your network)
  - 2-3 sentence hook + link to the **blog post** (not the project — the blog has the story)
  - Hashtags at the bottom: `#LLM #AWS #Serverless`
- **Show HN** (post between **8:00-10:00 AM Pacific** for best front-page chance)
  - Title: `Show HN: Futbol Report – a live multi-model LLM comparison`
  - URL field: `https://samiryuja.dev/projects/futbol-report` (the live project, not the blog)
  - Leave the text field empty
  - Immediately add the first comment yourself: a short intro (2-3 paragraphs) explaining what it is, why you built it, and a link to the blog post
  - Be present in the comments for the first few hours — thoughtful replies, no defensiveness
- **dev.to** (this week, doesn't have to be tomorrow)
  - Copy the blog post markdown into dev.to's editor
  - **Critical:** set the `canonical_url` to `https://samiryuja.dev/blog/futbol-report-multi-model-eval` so Google credits your site
  - Add a top line: *"Originally posted at samiryuja.dev/blog/..."*
  - Tags: `#aws`, `#llm`, `#serverless`, `#showdev`

After distribution lands, **Project 0 is complete.** Move to Project 1.

---

## What Remains — after Project 0 (start Project 1)

### Hospitable Agent Phase 1

Per the strategy doc. New résumé surface area — agent work is in high demand right now and is genuinely different from Project 0's pipeline-and-storage shape.

### Airbnb coverage problem

Per the strategy doc. Connected to your real-world Airbnb business under SYK Capital Stays (not listed publicly to avoid recruiter confusion). The "real data, real problem" framing is interview gold.

When you start Project 1: re-read the strategy doc first. Use a fresh PROGRESS.md scoped to Project 1. Keep this one as the Project 0 record.

---

## Known Issues / Future Improvements (Backlog)

### Re-enable `react-hooks/set-state-in-effect` rule
Disabled globally during the ESLint config rewrite to allow one `setMounted(true)` hydration pattern. The correct fix is a per-line `// eslint-disable-next-line react-hooks/set-state-in-effect` at the actual call site, and re-enable the rule globally. Globally disabling a real anti-pattern detector loses safety on future code.

### Model upgrade cadence
Review the `MODELS` constant in `main.py` once a quarter. Frontier model versions ship every few months; pinned slugs go stale. When bumping a slug (e.g. Claude Sonnet 4.5 → 4.6), do it as one deliberate commit with a clear message. Document major bumps in this tracker so the comparison's reproducibility story stays intact.

### The two failing Dependabot PRs on `futbol-report`
Major-version bumps for `gitleaks/gitleaks-action` (v2 → v3) and `actions/checkout` (v4 → v6). They fail CI because each new major has breaking changes in inputs. Decide: address deliberately (read the changelog, update the workflow inputs) or close them. Not blocking.

### Voting integrity hardening
localStorage dedup is a soft signal — clearing storage or going incognito gets around it. Real fix needs server-side dedup (hashed IP + user-agent, or auth). Acceptable as v1.

### Secrets handling hardening
API keys are currently Lambda env vars — accepted at this scale. The more rigorous tier is AWS Secrets Manager (encrypted, rotatable, audited). Interview answer to "how would you harden it?"

### Report cell sizing / layout
Reports are different lengths, so the 2x2 grid reads as a 2-column stack. Cap cell height with internal scroll, or tabbed layout. Cosmetic, not urgent.

### `getVotes` uses Redis `KEYS`
Scans the whole keyspace. Fine at current scale. Switch to `SCAN` or per-run hash if it ever matters.

### Page revalidation (ISR)
Comparison page is `force-dynamic` — reads Redis every request. Works fine; ISR is an optimization, not a need.

### Slow Lambda runtime (~4 min)
Sequential Brave + sequential model calls. Could be parallelized with `asyncio` for ~75% cut. Not urgent at the 3-day cadence.

### Thin search runs
When Brave snippets are sparse, reports come out sparse. Fix: fetch full page content for top results (Firecrawl or readability extractor). Real improvement; not urgent.

### 26 deep-transitive CVEs on `samiryuja.dev`
Currently scanning in warn-only mode. Dependabot opens PRs as upstream releases land. Merge them as they appear over the coming weeks. By mid-June this count likely drops to single digits without proactive work.

### `main.py` still a flat file
Never needed refactoring. The Lambda migration worked without it. Don't refactor ahead of need.

---

## Parked Ideas (deliberately NOT doing)

Captured so they stop nagging. These are the tool-swap / scope-expansion pattern.

- **Build my own inference router (replace OpenRouter):** No. Weeks of work, no job-search payoff. The interesting story is the eval, not the plumbing.
- **vast.ai serverless / different compute layer:** No. Lambda works. Don't swap the compute layer.
- **Chase the remaining 26 CVEs aggressively:** No. They're deep-transitive — upstream releases close them, not your effort. Dependabot is configured to watch.
- **Re-enable strict osv-scanner blocking:** No. Warn-only is right for a portfolio project.

---

## Resume Material

### Truthfully claimable today

- Deployed a Next.js + Vercel portfolio with custom domain, automated CI/CD, SSL, web analytics, and a published technical blog post
- Built and deployed an **event-driven serverless system on AWS** (Lambda + EventBridge Scheduler) that runs a scheduled multi-model LLM evaluation pipeline every three days, integrating Brave Search and four frontier models (Anthropic Claude, Moonshot Kimi K2.6, Alibaba Qwen, Google Gemma) via OpenRouter, persisting results to Redis with TTL-based eviction and explicit index hygiene, rendering them on a public site with run history and per-browser voting, and notifying via Telegram
- Configured **CI security scanning** on both project repositories using gitleaks (secrets) and OSV-Scanner (CVE detection), with Dependabot for automated dependency upgrades; documented and triaged 26 deep-transitive CVEs with warn-only scanning so visibility is preserved without gating deploys
- Diagnosed and resolved real serverless deployment issues: Python runtime/native-binary mismatches, Linux wheel packaging for `pydantic-core`, optional-dependency handling, Lambda timeout tuning, and an unreliable browser upload path resolved via the AWS CLI
- Surfaced measurable differences across model families in format adherence, context filtering, and information density on a repeated task; identified upstream search-API non-determinism and designed around it
- Made and can defend concrete architecture decisions: server-rendered vs. client-fetched pages, key-value vs. object storage, inference broker vs. direct provider SDKs, env vars vs. Secrets Manager, eviction policy (`volatile-lru`) chosen to protect votes/index while allowing report eviction
- Performed a Next.js major version upgrade (15 → 16) including TypeScript 5 → 6 and Redis client 5 → 6, adapting the ESLint flat-config setup and `lib/redis.ts` typed callbacks; closed 31 of 57 CVEs in the process

### What to NOT say

- Do not undersell this. "I just call APIs" is the inversion of "I built and shipped a live, scheduled, serverless multi-model eval framework end to end — ingestion, multi-provider inference, persistence with explicit retention policy, a public web UI with voting, running automatically on AWS, with secret scanning and dependency CVE monitoring in CI, plus a published blog post — and debugged the real deployment failures along the way."

---

## When You Sit Back Down

If you're picking up tomorrow (fresh chat, fresh head):

1. **Open `samiryuja.dev` in a browser.** Click every page. Confirm everything works after the Next 16 upgrade. If anything's broken, fix it before doing anything else.
2. **Swap the projects-page placeholder text.** 30 seconds. That's the last code change for Project 0.
3. **Post on LinkedIn.** Quick win, immediate distribution.
4. **Submit Show HN between 8-10 AM Pacific.** This is the highest-leverage distribution move. Don't skip it.
5. **Cross-post to dev.to in the next few days.** Lower priority.
6. **Open the strategy doc.** Start Project 1.

If you're feeling stuck or low-energy: do step 2 (the placeholder swap) and call Project 0 done. Distribution can happen at your own pace. The infrastructure is done; the rest is communication.

---

## Anti-Distraction Reminders

From the strategy doc, Section 13:

1. One project at a time, shipped with public artifacts, beats eleven unfinished ones.
2. The AI familiarity gap is real but temporary — closes with project work, not study.
3. Underselling specific resume bullets and skills will cost interviews more than any missing technical skill.

Patterns observed across these sessions (worth re-reading before Project 1):

- **Tool-swap research is avoidance.** Tavily vs. Brave, Cloudflare vs. Namecheap, "build my own inference router," "vast.ai" — every one of these came up as a distraction at a moment when you were close to shipping something. The Parked Ideas section exists to hold them so they stop pulling focus. Decide, move.
- **Scope expansion mid-build is the same pattern.** "Let me also set up email," "let me pivot to World Cup queries now," "let me chase those 26 transitive CVEs harder." Park the idea, return to the current step.
- **Tidying / refactoring right after a milestone is the subtler version.** Pipelining `_prune_stale_index_entries` after I said it didn't need optimizing; chasing the upgrade cascade past where it needed to go. Both ended fine, but both took longer than the milestone deserved.
- **Aggressive bulk-upgrade tooling can blow up your evening.** `yarn up '*'` is more aggressive than its name suggests. It bumped Next major, TypeScript major, Redis major, all in one go, and the smoke test got buried under hours of ESLint config debugging. Lesson: for next time, targeted upgrades (`yarn up 'package@^current-major'`) are usually the right tool for "patch CVEs without breaking things."

Across these sessions you shipped a complete, live, automated, multi-part system, plus a published technical blog post, plus CI security scanning on both repos, plus a Telegram bot — and pushed through some genuinely frustrating deployment slogs. That persistence is the thing that matters. Project 0 is essentially done. Tomorrow: ship the cleanup, distribute, move on.
