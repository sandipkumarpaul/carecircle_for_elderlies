# Sandip Sprint 3 — CC-16 SOS and health card

This increment adds CC-16 on top of main after Tanjila's CC-13 (migration `0008_tanjila`). It introduces migration `0009_sandip` and changes no earlier table. Sprint 3 deadline: 9 December 2026 (see [sprint plan](sprints.md)).

## Acceptance criteria

From [features](features.md): *one action records SOS and minimal health snapshot; optional consented location; critical alert bypasses quiet hours; unacknowledged event reaches configured email contact; no invented emergency-dispatch capability.*

| Criterion | How it is met |
|---|---|
| One action records SOS and minimal health snapshot | A single **Send SOS** press calls `POST /sos`. In one transaction the backend stores an `sos_events` row with a frozen health snapshot (name, timezone, blood group, conditions, reported allergies, current medicines with dose and times, latest reading of each vital), raises one alert and schedules the emails below. The browser sends a random `client_key` with each press, so a retried request returns the first event instead of creating a second SOS. |
| Optional consented location | Location is off by default. It is stored only when the person ticks **Share my current location with this SOS**, the browser's own location permission succeeds, and the request says `share_location: true`. Coordinates sent without that consent are rejected (422). Only members with `location:read` see the coordinates; others see that a location was shared. If the browser cannot read a position, the SOS is still sent without it. |
| Critical alert bypasses quiet hours | The SOS uses the shared CC-18 alert service with type `sos` and severity `critical`. Every authorized circle member gets an in-app alert and an email delivery. The CC-18 delivery gate already lets critical email through quiet hours, and the dispatcher calls that gate immediately before each send. A test sets a caregiver's quiet hours around the current time and proves the SOS email is still sent. |
| Unacknowledged event reaches configured email contact | A circle manager saves up to three emergency contacts (name, email, relationship, and confirmation that the person agreed to receive SOS emails). Each SOS creates one durable `sos_contact_emails` row per contact, due after the patient's escalation delay (default 5 minutes, 1–60). When it is due, the dispatcher rechecks the alert: if anyone has acknowledged or resolved it, or the contact was removed, the email is cancelled; otherwise it is sent. Acknowledging or resolving the SOS in the app also cancels pending contact emails at once. A failed send is retried after 1, 5 and 15 minutes and then marked failed. |
| No invented emergency-dispatch capability | The screen, the API response and every email say that CareCircle does not contact an ambulance, the police or any emergency service, and to call 999 in immediate danger. Nothing in the code calls an outside service other than the configured email channel. |

## How email reaches the emergency contact

The project had no email sending yet, and the shared notification worker belongs to Tasin's features. To meet CC-16 without taking over his work, this increment adds a small, SOS-only sender:

- `python -m app.dispatch_sos` sends every due SOS email once; `--watch` repeats every 30 seconds. Each patient is processed in its own transaction under the patient row lock, so an acknowledgement and a send cannot interleave.
- `EMAIL_BACKEND=file` (default) writes each message as a standard `.eml` file in `backend/outbox/`. This needs no mail account, so the demo works offline and the faculty can open the email that would have been sent. `EMAIL_BACKEND=smtp` sends through `SMTP_HOST`/`SMTP_PORT` (optional `SMTP_STARTTLS`, username and password) using Python's built-in `smtplib`. No new dependency was added.
- Email subjects never contain health data. Contact emails include the health card only if the patient gave explicit consent (**Include the health card in emails to emergency contacts**). Circle-member emails only say an SOS was raised and ask them to sign in.
- Email is at-least-once: if the process stops after the mail server accepts a message but before the database commit, that message can be sent again.

When Tasin builds the general notification worker, it can take over the circle-member email rows (they use the shared `notification_deliveries` table and gate) and this command can be reduced to the emergency-contact rows.

## MVC structure

- **Model:** `backend/app/models/emergency.py` (`EmergencyProfile`, `EmergencyContact`, `SosEvent`, `SosContactEmail`) and migration `backend/migrations/versions/0009_sandip_sos_health_card.py`.
- **Controller:** `backend/app/controllers/emergency.py` handles sessions, scopes, the patient row lock for writes and the transaction commit. Input contracts are in `backend/app/schemas/emergency.py`. `backend/app/dispatch_sos.py` is the operator entry point for sending.
- **Service (domain rules):** `backend/app/services/emergency.py` builds the health card, filters it by the viewer's scopes, manages contacts, records the SOS, schedules and cancels escalation, and composes and dispatches emails. It flushes but never commits. `backend/app/services/email.py` holds the file and SMTP senders.
- **View:** `frontend/src/views/emergency/EmergencyPanel.tsx`, mounted in `App.tsx` directly below the care circle so the SOS button is near the top of the page. The alert centre links SOS alerts to this panel.

Shared code changed: `services/symptoms.py` (Tanjila's) now orders symptoms that share a start time by when they were recorded, which fixed an intermittent browser-test failure seen while validating this sprint. `services/alerts.py` now accepts the `sos` type with source `sos_event` (readable with `alerts:read`) instead of rejecting it, and `services/alert_center.py` cancels pending contact emails when an SOS alert is acknowledged or resolved.

Audit events are `sos.triggered`, `emergency_profile.saved`, `emergency_contact.added` and `emergency_contact.removed`. They record the action and resource ID only.

## API

All paths begin `/api/v1/patients/{patient_id}`.

| Method/path | Access | Behaviour |
|---|---|---|
| GET /health-card | `alerts:read` | Current card, emergency details, contacts (emails only for `circle:manage`), `can_manage`, `can_trigger` and the no-dispatch notice. Allergies and medicines need `medicines:read`; vitals need `vitals:read`. |
| PUT /emergency-profile | `circle:manage` | `blood_group` (A+ … O-, or null), `conditions` (≤500), `share_card_with_contacts`, `escalation_minutes` (1–60). |
| POST /emergency-contacts | `circle:manage` | `name`, `email`, `relationship`, `consent: true`. At most 3 active; a duplicate email gets 409. |
| DELETE /emergency-contacts/{id} | `circle:manage` | Removes the contact and cancels emails not yet sent to them. |
| POST /sos | `alerts:write` | Body: `client_key` (UUID), `share_location`, and `latitude`/`longitude`/`accuracy_m` only when sharing. 201 for a new SOS, 200 for a retry of the same key. |
| GET /sos | `alerts:read` | SOS history, newest first, paginated (default 20, maximum 100), with alert status, contact email status, the snapshot filtered by scope and the location only for `location:read`. |

Acknowledge and close an SOS with the existing CC-18 routes `POST /alerts/{alert_id}/acknowledge` and `/resolve`.

## Faculty walkthrough

1. Run `alembic upgrade head` (it should reach `0009_sandip`), start the app and sign in as the patient.
2. Under **SOS and health card**, add an emergency contact (tick that they agreed), choose a blood group, enter a condition, set **Email contacts after (minutes)** to 1 and save. The health card shows the details, plus allergies, current medicines and latest vitals from the other features.
3. Tick **Share my current location with this SOS** and press **Send SOS** once. SOS history shows the event as open with a **Shared location** link and *Emergency contact …: waiting*. The health alert centre shows a critical **Emergency SOS** alert.
4. In a terminal in `backend`, run `python -m app.dispatch_sos`. The care-circle email appears in `backend/outbox/`. Wait one minute and run it again: the emergency-contact email appears, and the panel shows *emailed* after **Refresh SOS**. Open the `.eml` file to show the no-ambulance wording and the location link.
5. Send a second SOS and press **Acknowledge SOS** within the minute. Run the command again: no contact email is sent, and the panel shows *not needed (acknowledged)*.
6. Set quiet hours in the alert centre that cover the current time and send another SOS: the circle email is still sent, because SOS is critical.
7. Invite a caregiver with View alerts only. They can see the card and history, but not medicines, allergies, vitals, contact emails or the location, and they cannot send an SOS. An outsider cannot open the patient at all.

## Tests

- `backend/tests/test_sandip_s3_mysql.py` (31 cases) covers input validation, the one-press snapshot and critical alert, idempotent retry, location consent and `location:read`, the quiet-hour bypass through the shared gate and the dispatcher, escalation timing, the card-sharing consent in emails, cancellation by acknowledge/resolve, the gate's recheck before sending, removed contacts, retry then visible failure, the file outbox, the contact limit and duplicates, scope-based hiding, read-only/outsider/revoked/cross-patient denial and CSRF.
- `frontend/tests/sos.spec.ts` adds a contact and emergency details, sends an SOS with a browser location, sees it in the alert centre, acknowledges it and checks the result after reload.

Local results on 17 December 2026: the full backend suite passed (237 tests on MySQL 8.4.13), all 9 browser tests passed in Microsoft Edge, the TypeScript/Vite build passed, and the `0009_sandip` downgrade/re-upgrade and model comparison were clean. See [validation](../VALIDATION.md).

## Limits

- CareCircle does not call or message emergency services, and there is no SMS or push channel.
- Email is sent only when someone runs `python -m app.dispatch_sos` (once, from a scheduled task, or with `--watch`). No background service is installed automatically.
- The browser decides how accurate a location is; the app stores what it is given.
- The general notification worker, delivery leases and non-SOS email remain Tasin's work.
