# Saif Sprint 3 — CC-10 Adherence analytics and weekly digest

This increment adds CC-10 on top of `main` after Tasin's adherence records (migration `0010_tasin`). It introduces migration `0011_saif` and changes no earlier table. Sprint 3 deadline: 9 December 2026 (see [sprint plan](sprints.md)).

## Acceptance criteria

From [features](features.md): *same canonical denominator across charts/digests; test zero eligible, cancellation, skipped, late taken; weekly digest per authorized recipient once per period with retry tracking.*

| Criterion | How it is met |
|---|---|
| Same canonical denominator across charts and digests | One module, `services/analytics.py`, decides which doses count. The dashboard (`summary`) and the digest (`totals`) both read doses through the single `eligible_rows` query, so they cannot disagree. A test creates a digest and compares every number with the dashboard for the same week. |
| Zero eligible | Nothing eligible gives `null` (shown as **No doses due**), never 0%. A week with nothing due is recorded as `no_doses` and nobody is emailed. |
| Cancellation | Cancelled doses (a revised or stopped prescription) are excluded from the denominator. |
| Skipped | Skipped doses stay in the denominator and count against adherence. |
| Late taken | A dose taken after its confirmation window counts as taken, but not as *on time*. On-time adherence uses the same denominator and counts only doses whose `taken` action happened at or before `grace_until`. |
| Weekly digest once per period | `UNIQUE(patient_id, week_start)` on `digest_runs` and `UNIQUE(digest_run_id, recipient_user_id)` on `digest_deliveries`. Generating a week twice returns the first run. Tests run four workers at once and still get one run and one email. |
| Per authorized recipient | Recipients are the owner and accepted, non-revoked members with `adherence:read`. Access is checked again immediately before each send: a revoked or disabled person gets nothing and the row is marked `cancelled`. |
| Retry tracking | Each recipient has a durable row with `attempts`, `due_at`, `last_error` and `status`. A failed send is retried after 1, 5 and 15 minutes, then marked `failed` and shown as failed in the app. |

## The canonical denominator

Taken from [contracts](contracts.md) section 4. For a period `[start, end)` on `scheduled_at`:

- **Eligible** = fixed-time doses that are not cancelled, scheduled inside the period, whose `grace_until <= as_of`. Doses not yet due, doses whose window is still open, cancelled doses and as-needed items are excluded.
- **Adherence** = eligible doses currently `taken` / eligible doses. Skipped, missed and unconfirmed doses stay in the denominator. *Unconfirmed* means still `pending` after the window: the missed-dose handling has not marked it yet.
- **On time** = eligible doses taken at or before `grace_until` / eligible doses.
- Percentages have one decimal (half up). The API sends them as strings, like the vitals decimals.
- Late confirmations change the *dashboard* because adherence reads the current state. A *digest* is a snapshot: its counts are frozen when it is made.

Days in the daily chart follow the patient's time zone (not UTC). `as_of` is always the server clock; the browser cannot choose it.

## Weekly digest rules

- A digest covers one finished patient-local week, Monday 00:00 to the next Monday 00:00, and is made after Monday 09:00 patient time (default from the contracts). The length of a week follows daylight saving.
- `python -m app.dispatch_digest` (or `--watch`) creates the latest due digest for every patient that has a schedule and sends every due email. After downtime it creates only the latest week, not a backlog.
- Circle managers can press **Create digest for last week** instead. It is the same code, so it never duplicates the scheduled one.
- Email carries totals only (doses due, taken, on time, skipped, missed or not confirmed, change from the previous week). No medicine names or readings are sent by email, and the subject has no health data.
- Quiet hours from CC-18 apply: a recipient inside their quiet window gets the email when the window ends.
- Email is at-least-once, like the SOS emails: a crash after the mail server accepts a message but before the database commit can send it again. `EMAIL_BACKEND=file` (default) writes `.eml` files to `backend/outbox/`; `EMAIL_BACKEND=smtp` uses the `SMTP_*` settings. No new dependency was added.

## MVC structure

- **Model:** `backend/app/models/digests.py` (`DigestRun`, `DigestDelivery`) and migration `backend/migrations/versions/0011_saif_adherence_digests.py`.
- **Service (domain rules):** `services/analytics.py` (the denominator, per-day and per-medicine breakdown) and `services/digests.py` (week boundaries, recipients, message text, quiet hours, send and retry). Services flush but never commit.
- **Controller:** `controllers/analytics.py` authorizes (`permissions.require`), takes the patient lock for writes and commits. Input contract is `schemas/analytics.py`. `app/dispatch_digest.py` is the operator entry point.
- **View:** `frontend/src/views/analytics/AdherenceView.tsx` (tiles, daily bars, medicine table), `DigestHistory.tsx` and `analyticsTypes.ts`. The view holds no adherence rules; it shows numbers the server calculated. Mounted in `App.tsx` after the appointments section.

Shared code changed (one line each): `models/__init__.py` exports the two models, `main.py` registers the router, `App.tsx` mounts the view. No teammate's file was edited otherwise.

## API

All paths begin `/api/v1/patients/{patient_id}`.

| Method/path | Access | Behaviour |
|---|---|---|
| GET /analytics/adherence?start=&end= | `adherence:read` | Patient-local dates, `end` exclusive. Both or neither; default is the last 7 days including today. At most 92 days; `end` no later than tomorrow. Returns totals, `by_day` and `by_medicine`. `by_medicine` is `null` unless the viewer also has `medicines:read`. |
| GET /digests?offset=&limit= | `adherence:read` | Newest week first. Everyone sees their own delivery status and counts per status; only holders of `circle:manage` see who was emailed, attempts and last error. |
| POST /digests | `circle:manage` + `adherence:read` | Body `{week_start?}` (a Monday; omitted = last completed week). 201 for a new digest, 200 if the week already has one, 409 if the week has not finished, 422 if the date is not a Monday. |

Audit event: `digest.generated` (action and resource ID only).

## Faculty walkthrough

1. Run `alembic upgrade head` (it should reach `0011_saif`), start the app, sign in and confirm a prescription so doses exist.
2. Open **Adherence analytics and weekly digest**. With no matured doses it shows **No doses due**, not 0%.
3. Confirm some doses (taken, skipped) and let others pass their window. The tiles, the daily bars and the medicine table change together, and **Skipped · missed** counts unconfirmed doses.
4. Press **Create digest for last week**. The card shows *You: Waiting to be emailed*. Press it again: still one digest.
5. In a terminal in `backend` run `python -m app.dispatch_digest`. The email appears in `backend/outbox/`; the card now shows *You: Emailed*. Run it again: nothing new is sent.

## Verification (run on 22 December 2026)

- `pytest tests/test_saif_s3_mysql.py`: 50 tests, all pass. They cover the rounding and zero rules, week and daylight-saving boundaries, every denominator case, scopes, once-per-week creation, concurrency, retries at 1/5/15 minutes, revoked recipients and quiet hours. Deliberately breaking five rules (strict grace comparison, counting cancelled doses, zero shown as 0%, a missing retry, no access recheck) made the tests fail each time.
- Full backend suite `pytest`: 306 passed, on MySQL 8.0 locally. The project's CI uses MySQL 8.4; the GitHub run is the authority.
- `alembic heads`: one head, `0011_saif`.
- `npm run build` passes (the existing chunk-size advisory only).
- Playwright `adherence.spec.ts` passes (dashboard numbers, 7 and 30 day bars, medicine table, mobile width, digest created once, emailed once, status after reload).

## Known limitations

- Weeks are fixed at Monday to Sunday in the patient's time zone; the digest time is the 09:00 default and is not yet configurable per patient.
- A week with nothing due creates a `no_doses` record and sends no email. Change `generate` in `services/digests.py` if the faculty want an email anyway.
- Doses that are pending after their window count as *unconfirmed* until the missed-dose handling (CC-08) marks them missed; both count against adherence.
- The digest sender is an operator command. When Tasin's general notification worker exists, `digest_deliveries` can be moved onto it.
- Charts are plain accessible bars; no charting package was added (see [dependencies](dependencies.md)).
- Adherence history can be changed by late confirmations; digests are not rewritten when that happens.
