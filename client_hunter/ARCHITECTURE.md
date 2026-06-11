# ORION Client Hunter

An intelligent sales-research and relationship-building system built into ORION.
Say **"find clients for this project"** and ORION analyses the project you're
working on, builds an Ideal Customer Profile, finds people *publicly* discussing
the pains it solves, ranks them by buying intent, drafts personalised outreach,
and tracks every conversation in a local CRM.

```
python -m client_hunter.ui.launch             # premium desktop UI (PyQt6) — recommended
python -m client_hunter.launch                # CLI: analyse active workspace, approve interactively
python -m client_hunter.launch --path ~/p     # analyse a specific project
python -m client_hunter.launch --ui           # open the desktop UI from the CLI
python -m client_hunter.launch --report       # weekly analytics report
```

Voice: *"ORION, find clients for this project"* (opens the desktop UI when a
display is available) · *"send top 5"* · *"send follow ups"*.

---

## 0. The one decision that shapes everything: this is not a spam bot

The brief's own **Safety Rules** forbid scraping private data, circumventing
platform protections, mass-spamming, and auto-sending. Those rules are
load-bearing, so the system is built around them rather than against them:

* **Discovery uses only legitimate public APIs** — Hacker News (Algolia),
  Reddit (public JSON), GitHub (public search), and DuckDuckGo web search for
  Product Hunt / Indie Hackers / X / forums / job posts. No authenticated
  scraping, no private data, no ToS circumvention.
* **"Sending" is human-in-the-loop.** On approval, ORION *logs the outreach to
  the CRM and presents the ready-to-send message plus the prospect's public
  URL* for you to post. It never automates DMs.
* **Nothing leaves the machine without an explicit command** parsed by the
  approval gate, and a prospect is **never messaged twice** (a `(platform,
  handle)` uniqueness gate enforces it).

This is the only design that satisfies the success metric — *meaningful
conversations and revenue, not message volume* — without torching your
reputation or breaking platform rules.

---

## 1. Architecture

Clean, strictly layered; each layer depends only on those beneath it. Every
layer is free of network/LLM *requirements* — both are optional and degrade
gracefully — so the whole pipeline runs and is testable offline and upgrades
automatically when `GROQ_API_KEY` + network are present.

```
┌───────────────────────────────────────────────────────────────┐
│  ORCHESTRATOR  ClientHunter — find_clients / approve / followups│
└───────────────┬───────────────────────────────┬───────────────┘
        ┌───────▼────────┐              ┌─────────▼──────────┐
        │ ANALYTICS +     │             │ APPROVAL GATE      │
        │ LEARNING        │             │ (human-in-the-loop)│
        └───────┬────────┘              └─────────┬──────────┘
        ┌───────▼────────┐              ┌─────────▼──────────┐
        │ FOLLOW-UP ENGINE│             │ OUTREACH ENGINE    │
        │ cadence-gated   │             │ 4 channels, no-spam│
        └───────┬────────┘              └─────────┬──────────┘
        ┌───────▼─────────────────────────────────▼──────────┐
        │ DOSSIER  ·  SCORING (+decision-maker)               │
        └───────┬─────────────────────────────────────────────┘
        ┌───────▼────────┐   ┌──────────────────┐
        │ DISCOVERY       │   │ ANALYSIS         │
        │ public sources  │   │ report + pains   │
        └───────┬────────┘   └─────────┬─────────┘
        ┌───────▼────────┐   ┌─────────▼─────────┐   ┌──────────────┐
        │ WORKSPACE       │   │ LLM (optional)    │   │ CRM (SQLite) │
        │ detect + corpus │   └───────────────────┘   └──────────────┘
        └─────────────────┘
```

---

## 2. Folder structure

```
client_hunter/
├── launch.py                 # CLI + interactive approval REPL
├── llm.py                    # Groq wrapper + JSON parsing + offline fallback
├── orchestrator.py           # ClientHunter facade (voice/CLI entry)
├── workspace/
│   ├── detector.py           # active VS Code/Cursor workspace detection
│   └── analyzer.py           # corpus reader (README/manifests/UI; .env KEYS only)
├── analysis/
│   ├── models.py             # ProjectReport, ICP, PainPoint, BuyerPersona, ValueProp
│   ├── project_agent.py      # ProjectAnalysisAgent → PROJECT_REPORT (LLM/heuristic)
│   └── pain_engine.py        # PainDetectionEngine → PAIN_DATABASE
├── discovery/
│   ├── models.py             # Signal, Prospect, Intent
│   ├── engine.py             # IntentDiscoveryEngine (search→relevance→intent→aggregate)
│   └── sources/              # hackernews · reddit · github · web(DuckDuckGo)
├── scoring/
│   ├── decision_maker.py     # founder/owner/CTO/… detection
│   ├── deal_value.py         # DealValueEstimator → tier + $ band + assumptions
│   └── scorer.py             # 6-dim 0–100 + Buyer%/Reply% headline probabilities
├── dossier/builder.py        # per-prospect ResearchDossier (+ economics, why-selected)
├── outreach/composer.py      # LinkedIn/Email/Reddit/X drafts + spam lint
├── approval/gate.py          # parses "send #4 / send top 5 / skip #2"
├── followup/engine.py        # status classify + 4 follow-up types, cadence-gated
├── analytics/
│   ├── dashboard.py          # metrics + weekly report
│   └── learning.py           # what-converts feedback loop
├── crm/
│   ├── models.py             # Status/Channel enums, MessageRecord
│   └── database.py           # SQLite (memory/client_hunter.db) + dedupe gate
└── ui/                       # premium PyQt6 desktop app (Linear/Notion dark theme)
    ├── launch.py             # python -m client_hunter.ui.launch
    ├── main_window.py        # ClientHunterWindow + QThread analyze/discovery workers
    ├── sidebar.py · theme.py · components.py
    └── pages/                # project · search · shortlist · dossier_drawer ·
                              #   outreach · followups · analytics · settings
```

Mirrors ORION conventions (`practice_area/`, `singing_coach/`): top-level
package, snake_case modules, SQLite in `memory/`, `launch.py` entry.

---

## 3. The flow ("find clients for this project")

1. **Workspace detection** — reads VS Code/Cursor `state.vscdb` /
   `storage.json` recent-folders history; falls back to the project root.
   (Verified: detected the live Cursor workspace.)
2. **Project analysis** — `analyzer` builds a size-budgeted corpus (README,
   docs, manifests, sampled source, extracted UI strings; **`.env` key names
   only, never values**). `ProjectAnalysisAgent` → `PROJECT_REPORT`
   (one-sentence summary, description, features, benefits, ICP, industry,
   competitors, buyer personas, pain points, value props, pricing signals).
3. **Pain detection** — `PAIN_DATABASE`: each pain carries keywords + the
   natural-language search queries people use when frustrated.
4. **Discovery** — runs those queries across public sources, scores each
   signal's relevance, classifies intent **LOW/MEDIUM/HIGH/URGENT** from demand
   language, dedupes, and aggregates signals per author into prospects.
5. **Scoring + economics** — six explainable dimensions (pain-match, authority,
   activity, urgency, likelihood-to-buy, response-probability) → **0–100**, with a
   decision-maker multiplier. From these we surface the three headline numbers the
   brief asks for: **Buyer Probability %**, **Reply Probability %**, and a
   **Deal-Value** estimate (LOW/MEDIUM/HIGH/ENTERPRISE + $ band + assumptions).
   Learned per-platform reply priors feed back in.
6. **Dossiers + outreach** — per prospect: profile summary, why-matched, why-
   selected, pain indicators, buying signals, recommended approach, risk factors
   (incl. a negative-ICP "possible non-buyer" flag); plus four channel drafts.
7. **Shortlist** — top 20 ranked by **expected revenue** (`buyer% × reply% × deal
   midpoint`), *not* raw intent, each with the reason it was selected, persisted to
   the CRM as `SHORTLISTED`.
8. **Approval gate** → **send** (logged + staged) or **skip**. Then follow-ups,
   analytics, and learning.

The orchestrator splits the flow into `analyze_only()` (workspace → report →
pains) and `run_discovery()` (discover → score → economics → rank → dossiers →
outreach) so the desktop UI can let the user **edit the project report before
searching**; `find_clients()` chains both for the CLI/voice path.

---

## 4. Scoring (0–100, explainable)

| Dimension | What it measures |
|---|---|
| pain_match | relevance of their posts + breadth of pains hit |
| authority | decision-maker confidence + platform credibility |
| activity | signal count + recency |
| urgency | LOW…URGENT demand language |
| likelihood_to_buy | urgency + budget/hiring cues + pain severity |
| response_probability | did they ask a question + reachability (learned prior) |

Weighted blend → ×1.15 for decision makers. Every component is stored in
`score_breakdown` so a human can see *why* someone ranked where they did. From the
same dimensions the scorer surfaces a calibrated **Buyer Probability %** and
**Reply Probability %**, and the `DealValueEstimator` adds a **Deal-Value** tier
(+$ band + assumptions) from company-size cues, authority, industry, and product
positioning. The shortlist is then ranked by **expected revenue**
(`buyer% × reply% × deal midpoint`) — quality and revenue over volume.

---

## 5. Outreach (no-spam, grounded in real signals)

Four channel styles — LinkedIn, Email, Reddit (value-first + transparent
disclosure), X — each referencing the prospect's actual public post. A lint
pass strips spam markers (no "act now", "10x", "revolutionary", fake urgency,
`!!`). LLM rewrites for naturalness when available; the deterministic template
is the floor.

---

## 6. Follow-ups (anti-spam is structural)

`send follow ups` reviews history, removes anyone who replied, and drafts the
*next* message only when the cadence allows:

| Seq | Type | After silence |
|---|---|---|
| 1 | gentle reminder | ~3 days |
| 2 | value-add | ~5 days |
| 3 | case-study | ~7 days |
| 4 | breakup | ~9 days → then marked `IGNORED` |

You can't over-message: the cadence gate and the 4-message cap are enforced in
code, and a reply removes the prospect from the queue entirely.

---

## 7. CRM, analytics, learning

* **CRM** (`memory/client_hunter.db`): projects, prospects, full message
  history, event log. `(platform, handle)` is UNIQUE and `was_contacted()` is
  the gate every send passes — *never message the same prospect twice*.
* **Analytics**: messages sent, replies, meetings, conversion, best
  platform/channel/intent, weekly report.
* **Learning**: Laplace-smoothed reply rates per platform/channel/hook →
  per-platform response priors fed back into scoring; best hooks surfaced to the
  user. A real feedback loop, no opaque model.

---

## 8. Safety (enforced, not aspirational)

Never fabricates credentials, impersonates, or invents titles a prospect didn't
state publicly · never mass-spams (cadence + caps) · never auto-sends (approval
gate) · never scrapes private data or circumvents platforms (public APIs only) ·
`.env` values are never read. Optimised for trust and long-term reputation.

---

## 9. What was verified

Offline deterministic + live tests passed: workspace detection (found the live
Cursor workspace); project/pain analysis on this repo; discovery against **real
Hacker News + Reddit APIs** (8 real prospects discovered, scored, ranked);
scoring + decision-maker detection (founder + budget → 96/100); 4-channel
outreach with spam lint; approval-gate command parsing incl. out-of-range
rejection and dedupe ("already contacted" block); follow-up drafting + cadence
gate; analytics + learning summary. Whole package compiles; voice intent wired.

---

## 10. Roadmap

* **Calibrated intent model** to replace the keyword classifier (train on logged
  reply outcomes already in the CRM).
* **Email send integration** (opt-in SMTP) so approved emails can actually send
  with one confirmation — still gated, still logged, still no DMs.
* **Reply ingestion** (IMAP / manual paste) to auto-detect replies and advance
  conversation status without manual marking.
* **Desktop panel** ✅ *shipped* — `client_hunter/ui/`: editable Project
  Intelligence, live search, shortlist table, dossier drawer, inline approve/skip
  outreach editor, follow-ups, and analytics, mirroring the singing-coach UI
  quality.
* **Account-based mode**: cluster prospects by company, find the decision maker,
  and craft a coordinated multi-thread approach.
* **A/B hooks**: let the learning system actively allocate outreach variants and
  converge on the best per-ICP messaging.
