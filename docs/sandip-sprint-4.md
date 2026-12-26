# Sandip Sprint 4 — CC-19 family tasks and CC-20 privacy controls

Built on main at aaa950b (after Tasin's CC-08, migration `0012_tasin`). It adds migration `0013_sandip` with three new tables and changes no existing table. Sprint 4 deadline: 28 December 2026 (see [sprint plan](sprints.md)).

## Acceptance criteria

From [features](features.md).

| CC-19 criterion | How it is met |
|---|---|
| Create/claim/complete/cancel with due dates | A task is `open`, then `claimed`, then `done`; it can also be `cancelled`, or released back to `open`. The due time is entered in the patient's timezone and stored in UTC. A time that has already passed is rejected. |
| Concurrent claim has one winner | Every change locks the patient row, then reads the task again. The first claim gets 200 and every other claim gets 409. A test sends four claims at the same moment, three times. |
| Assignee must retain circle access | When a member is revoked, or loses `tasks:write`, their claimed tasks return to `open` in the same transaction so someone else can take them. Finished tasks keep the name of the person who did them. |
| Revoke does not leak task data | Access is checked on every request, so a revoked member gets 404 at once. Due alerts go only to people with both `alerts:read` and `tasks:read`, and the CC-18 feed checks again when it is read. |

| CC-20 criterion | How it is met |
|---|---|
| Sensitive access/change audit excludes raw data | Views and changes of patient data are recorded as who, area or action, record ID and time. Request bodies, query strings and values are never stored. Repeated views of one area by one person within 10 minutes are one entry. A refused request is not recorded as access. |
| Authorized export with private expiry | A person with `privacy:manage` creates a JSON file containing only what they may already read. Only they can download it. It expires after 1–72 hours (default 24). Every download rechecks owner, expiry and current access. Changing or revoking their access withdraws the file. |
| Explicit erasure revokes shares and removes associated files/data | The person types the patient's name and ticks a confirmation. One transaction then deletes the profile, every record, caregiver access, invitations, exports and the activity log. |
| Unauthorized request denied | Someone who is their own patient is the only person who can erase that profile, even if a primary caregiver has `privacy:manage`. A dependent profile has no account, so its privacy manager can erase it. |
| Completion verified | Before committing, the service counts what is left in every patient table. If anything remains, the whole erasure is rolled back. A receipt then records the patient ID, who asked, when, and how many rows left each table, with no name or health data. |

## Design points for the viva

- **Where the export file lives.** It is stored in the `privacy_exports.content` column, not in a folder. That way expiry, withdrawal and erasure happen in the same transaction as everything else, and no forgotten file can remain on disk.
- **How erasure finds the data.** `owned_rows` in `services/privacy.py` reads the SQLAlchemy models: a table belongs to the patient if it has `patient_id`, or if it points at a table that does. New tables from other features are therefore included without editing a list. Foreign keys are the safety net, because MySQL refuses to delete a patient while any row still points at them.
- **How viewing is recorded.** `audit_access` in `controllers/dependencies.py` is attached to each patient-data router in `main.py`, so no feature's own controller had to change. If a feature already writes its own audit entry for a change, no second entry is added.

## MVC structure

- **Model:** `backend/app/models/tasks.py`, `backend/app/models/privacy.py`, migration `0013_sandip_tasks_privacy.py`.
- **Controller:** `backend/app/controllers/tasks.py`, `backend/app/controllers/privacy.py` (sessions, scopes, patient lock, commit). Input contracts are in `backend/app/schemas/tasks.py` and `schemas/privacy.py`.
- **Service (domain rules):** `backend/app/services/tasks.py`, `backend/app/services/privacy.py`. They flush but never commit.
- **View:** `frontend/src/views/tasks/TaskBoard.tsx`, `frontend/src/views/privacy/PrivacyView.tsx`, mounted in `App.tsx`.

Shared code changed: `services/circle.py` (an access change releases claimed tasks and withdraws exports), `controllers/dependencies.py` and `main.py` (access audit), `models/__init__.py`, and one link in `AlertCenter.tsx`.

## API

Paths begin `/api/v1/patients/{patient_id}` unless shown in full.

| Method/path | Access | Behaviour |
|---|---|---|
| GET /tasks | `tasks:read` | Filter by `status` (`active`, `open`, `claimed`, `done`, `cancelled`); paginated; soonest due first. `can_*` flags say what the viewer may do. |
| POST /tasks | `tasks:write` | `title`, optional `notes`, optional `due_local` such as `2026-12-28T17:00` in the patient's timezone. |
| PATCH /tasks/{id} | creator or `circle:manage` | Changes only the fields sent. |
| POST /tasks/{id}/claim | `tasks:write` | 409 if someone already has it. |
| POST /tasks/{id}/complete, /release | assignee or `circle:manage` | The task must be claimed. |
| POST /tasks/{id}/cancel | creator or `circle:manage` | The task must not be closed. |
| GET /audit | `privacy:manage` | `kind=view` or `kind=change`; paginated, newest first. |
| GET, POST /privacy/exports | `privacy:manage` | Lists your own exports, or creates one with `expires_in_hours`. A new export replaces your previous one. |
| GET /privacy/exports/{id}/download | the person who made it | 410 once expired or withdrawn. |
| POST /privacy/erasures | see the criteria above | `confirm_name` and `understood: true`. Returns the receipt. |
| GET /api/v1/privacy/erasures | signed in | Your own receipts. It is outside the patient path because the patient no longer exists. |

## Due alerts and export cleanup

From `backend`, run `python -m app.run_care_jobs` once, or with `--watch` to repeat every 30 seconds. It raises one CC-18 `task_due` alert per task and due time, and deletes the content of expired exports. Completing, cancelling or rescheduling a task closes its alert. An expired export can never be downloaded, even if this command has not run yet.

## Faculty walkthrough

1. Run `alembic upgrade head` (it should reach `0013_sandip`), start the app and sign in as the patient. Invite a caregiver with **Manage family tasks** and **View alerts**.
2. Under **Family tasks**, add a task due in two minutes. Open the caregiver in a second browser.
3. Press **Claim** as the caregiver, then as the patient without refreshing. The patient is told someone already claimed it and sees who.
4. After the due time, run `python -m app.run_care_jobs`, then refresh the alert centre: **Care task due** appears.
5. Revoke the caregiver. Refresh the tasks: the task is open again. The caregiver can no longer see the patient.
6. Under **Privacy controls**, show who viewed and changed the record. Create and download an export, and open the file.
7. Press **Erase all data**, type the name and confirm. The profile disappears and a receipt is listed. Use a throwaway profile for this step.

## Tests

- `backend/tests/test_sandip_s4_mysql.py` (25 cases) covers validation, timezones, the claim race, who may change a task, cross-patient access, revocation and narrowed access, due alerts, audit content, export scope, expiry and withdrawal, and erasure checked across every patient table while another patient's data stays unchanged.
- `frontend/tests/tasks-privacy.spec.ts` runs the whole flow with two people in two browsers.

Results are in [validation](../VALIDATION.md).

## Limits

- Erasure removes data from this database only. It cannot recall emails already sent, `.eml` demo files in `backend/outbox/`, database backups or an export someone has already downloaded.
- The person's sign-in account is not deleted, because it can belong to other care circles.
- Doctor share links (CC-15) do not exist yet. Their tables will be erased automatically, but if Saif stores PDFs on disk, erasure must also delete those files.
- A view is recorded after the response is prepared. If the database fails at that exact moment, the view can go unrecorded.
- Due alerts need `run_care_jobs` to be running. No background service is installed automatically.
