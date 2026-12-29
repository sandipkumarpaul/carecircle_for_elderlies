# Tanjila Sprint 3 — CC-13 symptom diary

This increment adds CC-13 on top of main after Saif's CC-14 (migration `0007_saif_appointments`). It introduces migration `0008_tanjila` and changes no earlier table. Sprint 3 deadline: 9 December 2026 (see [sprint plan](sprints.md)).

## Acceptance criteria

From [features](features.md): *timestamped severity and history; configurable temporal association to new medicine/revision; flag as possible association, not diagnosis; unauthorized entries denied.*

| Criterion | How it is met |
|---|---|
| Timestamped severity and history | Each entry stores when the symptom started (`occurred_at`, timezone-aware, stored in UTC), severity `mild`/`moderate`/`severe`, a description, optional notes, who recorded it and when. Entries are not rewritten. History is newest first, paginated (default 20, maximum 100) and filterable by severity and by a from/to period. Times in the future (beyond a 5-minute clock tolerance) are rejected. |
| Configurable temporal association to new medicine/revision | The backend derives medicine changes from the confirmed CC-04/CC-05 prescription versions. A **started** change is an item whose medicine was not in the previous version. A **revised** change is an item whose dose fields (quantity, unit, schedule kind, times, meal relation) differ from the previous version. Unchanged items are ignored. The change time is the later of the version's effective time and local midnight of the item's start date. A symptom is associated with every change at or before it and no more than *N* days earlier, nearest first. *N* is a per-patient setting from 1 to 90 days (default 14). |
| Flag as possible association, not diagnosis | Associations are computed suggestions. A person with Record symptoms and View medicines access can explicitly flag one listed candidate as a possible side effect, or clear the flag. Only a current candidate can be flagged. The API response and the screen both state that an association is not a diagnosis and should be discussed with a clinician. The app never stops or changes a medicine because of a flag. |
| Unauthorized entries denied | Reading needs `symptoms:read`. Recording, flagging and changing the window need `symptoms:write`. Flagging also needs `medicines:read`. Viewers without medicine access see symptom history, but medicine names and associations are withheld. Non-members, revoked members and the wrong patient's IDs get 404. Read-only members get 403 on writes. Unsafe requests need the session CSRF token. |

## MVC structure

- **Model:** `backend/app/models/symptoms.py` (`Symptom`, `SymptomSettings`) and migration `backend/migrations/versions/0008_tanjila_symptom_diary.py`.
- **Controller:** `backend/app/controllers/symptoms.py` handles sessions, scopes, the patient row lock for writes and the transaction commit. Input contracts are in `backend/app/schemas/symptoms.py`.
- **Service (domain rules):** `backend/app/services/symptoms.py` covers history queries, recording, deriving medicine changes, the pure association rule, flagging and the window setting. It flushes but never commits.
- **View:** `frontend/src/views/symptoms/SymptomDiary.tsx`, mounted in `App.tsx` below Appointments.

Audit events are `symptom.recorded`, `symptom.association_flagged`, `symptom.association_cleared` and `symptom_settings.saved`. They record the action and resource ID only, with no symptom text.

## API

All paths begin `/api/v1/patients/{patient_id}`.

| Method/path | Behaviour |
|---|---|
| GET /symptoms | History. Query: `severity`, `from`, `to` (ISO datetimes with offset), `offset`, `limit`. The response also includes `association_window_days`, `medicine_details_visible` and the disclaimer. |
| POST /symptoms | Body: `occurred_at`, `description` (1–500), `severity`, optional `notes` (≤1000). Returns the entry with its current possible associations. |
| GET /symptoms/{id} | One entry with its possible and flagged associations. |
| PUT /symptoms/{id}/association | Body: `related_item_id` (one listed candidate) or `null` to clear. Retrying the same flag changes nothing. |
| GET/PUT /symptom-settings | `association_window_days`, 1–90. |

## Faculty walkthrough

1. Run `alembic upgrade head` (it should reach `0008_tanjila`), start the app and sign in as the patient.
2. Under **Symptom diary**, record *Mild headache* (Mild). It appears in Symptom history with its start time and the patient's timezone.
3. Using the existing medicine workflow, confirm Demo Alpha starting today. Leave **When did it start?** alone (it follows the clock until you change it) and record *Dizziness after breakfast* as Severe. The severe-symptom guidance appears, and the entry shows **Possible association: Demo Alpha … started**.
4. Click **Flag as possible side effect**. The entry shows *Flagged: possible side effect* with the not-a-diagnosis wording. Click **Clear flag** to undo it.
5. Revise the Demo Alpha dose under Prescription version history and record another symptom. It is associated as **dose revised (version 2)**.
6. Set the association window to 1 day and save. Associations older than one day disappear. Filter history by severity and by dates, then reload to show persistence.
7. Invite a caregiver with View symptoms only. They can read the history but see no medicine associations and cannot record. An outsider cannot open the patient at all.

## Tests

- `backend/tests/test_tanjila_s3_mysql.py` covers input validation, the pure association rule (inclusive boundary, future changes excluded, nearest first), history ordering, filters and pagination, future-time rejection, start and revision associations, window configuration, flagging and clearing with idempotent retry, cross-patient isolation, scope combinations, outsider and revoked access, and CSRF/unauthenticated denial.
- `frontend/tests/symptoms.spec.ts` covers recording, severe guidance, the severity filter, saving the window and persistence after reload in the browser.

Local results on 17 December 2026: the full backend suite passed (206 tests on MySQL 8.4.13), all 8 browser tests passed in Microsoft Edge, and the migration downgrade/re-upgrade and model comparison were clean. See [validation](../VALIDATION.md).

## Limits

- Association is purely temporal. It does not use pharmacological knowledge and does not judge whether a medicine caused anything.
- Stopping a medicine is not treated as an association source.
- Entries cannot be edited or deleted in this increment. A correction is recorded as a new entry. Erasure belongs to CC-20 privacy controls.
- No alert is raised for severe symptoms. The UI tells the person to contact a clinician or emergency services.
