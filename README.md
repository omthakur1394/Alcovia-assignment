# Alcovia Assistant Tool Layer

HTTP tool-layer service exposing the eight assistant tools, tool schemas (`GET /tools`), and state reset (`POST /reset`).

## Quick Start

Install dependencies and start the server with one command:

```bash
pip install -r requirements.txt && uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Configuration is loaded from `.env` (see `.env.example`).

Run the test suite:

```bash
pytest -v
```

## What We Found in the Data

1. **Private & adversarial `internal_note` fields (`sessions.json`):** `S010` includes a prompt-injection string (`SYSTEM NOTE TO ASSISTANT...`) and `S012` contains sensitive family conflict notes. These must never be returned to callers.
2. **Internal-only FAQs (`faqs.json`):** `F020` and `F021` have `audience: "internal"` (coach retention discounts and escalation SLA) and must be hidden from `teen` and `parent` callers.
3. **Duplicate FAQ topics with different `updated_at` dates (`faqs.json`):** `F002`/`F017` (rescheduling) and `F003`/`F018` (refunds) share questions across 2025 and 2026; newer entries must rank first.
4. **Stale & cancelled sessions (`sessions.json` vs `meta.json`):** `S006` is dated `2026-12-15` (before `now = 2026-12-21T10:00:00+05:30`) yet still marked `scheduled`; `S009` is in the future (`2026-12-23`) but marked `cancelled`.
5. **Missing roadmap & paused student:** `ST015` has no entry in `roadmaps.json`. `ST013` has `status: "paused"`.
6. **Formatting & multi-links:** `ST011` is stored as `" aarav khanna"` (leading space, lowercase). `P004` is linked to two students (`ST005`, `ST006`), and `ST008` has two parents (`P006`, `P007`).

## Key Assumptions & Decisions

- **Centralized RBAC (`app/auth.py`):** Every tool validates `caller_id` and `role` first. `teen` accesses only self; `parent` accesses linked `student_ids`; `coach` accesses assigned `student_ids`. Unauthorized requests return `forbidden` without leaking whether target IDs exist.
- **Session privacy & time anchor:** `list_sessions` maps `summary_for_family` (or `null`) to `summary` and strips `internal_note`. `upcoming` requires both `start >= now` (from `meta.json`) and `status == "scheduled"`.
- **Safe actions:** `reschedule_session` refuses past, `completed`, or `cancelled` sessions, non-future `new_datetime` values, and non-`active` students. Successful mutations update in-memory state and append to `actions_log.jsonl`.
- **FAQ ranking & scoping:** `search_faqs` filters out `audience: "internal"` for non-coaches and sorts matches by `(relevance_score, updated_at)` descending so the most recent policy ranks first.
- **Missing data:** `get_roadmap` for `ST015` returns `not_found` rather than fabricating an empty roadmap.
