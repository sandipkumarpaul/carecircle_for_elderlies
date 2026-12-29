# CareCircle for Elderlies

A web application for coordinating medication adherence and family caregiving.

**BRAC University · CSE470 · Fall 2026 · Group 7 · Section 10**

## Team members

| Name | Student ID |
|---|---|
| A K M Moinuddin Tasin | 22201256 |
| Tanjila Afsari Rubina | 24241310 |
| Sandip Kumar Paul | 24241311 |
| Md Shahriar Saif | 22299360 |

## Current implementation

This folder includes **Tanjila Sprint 4: integration and testing** (see [Tanjila Sprint 4](docs/tanjila-sprint-4.md)), **Sandip Sprint 4: CC-19 family tasks and CC-20 privacy controls** (see [Sandip Sprint 4](docs/sandip-sprint-4.md)), **Sandip Sprint 3: CC-16 SOS and health card** (see [Sandip Sprint 3](docs/sandip-sprint-3.md)), **Tanjila Sprint 3: CC-13 symptom diary** (see [Tanjila Sprint 3](docs/tanjila-sprint-3.md)) and **Tanjila Sprint 2: CC-02 printed prescription OCR and CC-05 prescription revisions/history**, in addition to whole-team Sprint 1 and Sandip's CC-18. Follow [Tanjila Sprint 2 setup and demonstration](docs/tanjila-sprint-2.md). OCR requires a separately installed Tesseract 5 executable with English language data; Pillow is included in the Python lock file. `backend/data/prescription-demo.png` is a synthetic demonstration image.


This folder adds **Sandip Sprint 2 — CC-18 Health alert centre** to the verified whole-team Sprint 1. See [Sandip Sprint 2 guide](docs/sandip-sprint-2.md) for the demonstration, permissions and delivery boundaries. The alert centre supports scoped feeds, severity/time ordering, read/acknowledge/resolve, pending-delivery cancellation and personal email quiet hours. SOS and weekly digest emails are sent by operator commands; other alerts are shown in the app only.


Whole-team Sprint 1 includes Sandip **CC-01 care circles and consent**, Tanjila **CC-03 medicine reference / CC-04 interaction warnings**, Tasin **CC-06 dose schedules**, and Saif **CC-12 vitals logging and trend alerts**. Login/logout supports these five features and is not counted separately.

Caregiver permissions, warning acknowledgement and patient isolation remain enforced. Confirming a medicine record now creates its future dose events in the same transaction. The Upcoming doses view shows quantities and local times; Manage medicines permits horizon refresh. As-needed medicines have no automatic events. Vitals include per-patient thresholds and deterministic trend alerts.

Migrations form one additive chain: `0001_sandip` → `0002_tanjila` → `0003_saif` → `0004_tasin` → `0005_sandip` → `0006_tanjila` → `0007_saif_appointments` → `0008_tanjila` → `0009_sandip` → `0010_tasin` → `0011_saif` → `0012_tasin` → `0013_sandip` → `0014_saif` → `0015_tasin` → `0016_tasin`. Existing medicine records are preserved; use **Refresh dose schedule** to generate their future doses without replaying past ones.

The medicine data is fictional teaching data. Due-dose reminders appear in the app with taken, skipped and snoozed answers. The adherence risk score is experimental and trained on synthetic data. Medicine stock (CC-11) and daily check-in (CC-17) are backend only, with no screens yet. Push or SMS reminders and production deployment are not included. OCR produces reviewed drafts; confirmed revisions/stops preserve version history and update only future pending doses. See [current status](docs/status.md), [dose scheduling guide](docs/tasin-sprint-1.md) and [validation](VALIDATION.md).

## Start here after cloning

1. Follow the setup below and run the existing application before changing it.
2. Read [Tasin's scheduling guide](docs/tasin-sprint-1.md), [Saif's vitals guide](docs/saif-sprint-1.md), [Tanjila's implementation and demonstration](docs/tanjila-sprint-1.md) and [Sandip's implementation and handoff](docs/sandip-sprint-1.md) for request flows, limits and the demonstration procedure.
3. Find your ownership and next tasks in [team responsibilities](docs/team.md) and [sprint plan](docs/sprints.md).
4. Read [architecture](docs/architecture.md), [database design](docs/data-model.md) and [shared contracts](docs/contracts.md).
5. Follow [CONTRIBUTING.md](CONTRIBUTING.md), including migration coordination and required checks.

Reuse the implemented accounts, patients, sessions and permission service. Extend the migration chain from `0016_tasin`; do not create another initial schema. The full-project database document includes planned tables, so check the current models/migrations before assuming a feature exists.

## Technology stack

| Layer | Technology |
|---|---|
| Frontend | React 19, TypeScript, Vite 7, MUI 7 |
| Backend | FastAPI, Pydantic, synchronous SQLAlchemy 2, PyMySQL |
| Database / migrations | MySQL 8.4, Alembic |
| Authentication | PyJWT, Argon2, HttpOnly cookies, server-side session records |
| Development runtimes | Python 3.12, Node.js 24 |
| Tests | pytest, real MySQL integration tests, Playwright |

Exact package versions are recorded in `backend/requirements.lock.txt` and `frontend/package-lock.json`. The OCR and risk modules run inside the FastAPI backend. See the [dependency inventory](docs/dependencies.md). The team reports faculty approval for FastAPI as the full backend; retain the exception evidence in the course submission records.

## Repository structure

```text
backend/
  app/controllers/     HTTP requests, authentication dependencies and transaction boundaries
  app/core/            Configuration, database connection and security primitives
  app/models/          SQLAlchemy persistence models
  app/schemas/         Validated input types and shared contracts
  app/services/        Access rules, consent/invitation workflows and alert persistence
  migrations/          Versioned database schema changes
  tests/               Contract, HTTP, MySQL and browser-server support tests
frontend/
  src/views/           Screens for each feature area
  src/components/      Shared UI components
  src/lib/             API client and frontend types
  tests/               Browser workflow tests
docs/                  Architecture, contracts, ownership, scope and handoff
scripts/               Local startup/shutdown and documentation checks
.github/               CI workflow and pull-request template
```

## Class diagram

The main model classes and how they link. A filled diamond means the part belongs to the whole, and an arrow points to the class being referenced. See the [full class diagram](docs/class-diagram.md) for all 42 classes with their fields, plus the controllers and services.

```mermaid
classDiagram
  direction LR
  User "0..1" <-- "0..1" Patient : own profile
  Patient "1" *-- "0..*" Membership
  User "1" <-- "0..*" Membership
  Patient "1" *-- "0..*" Prescription
  Prescription "1" *-- "1..*" PrescriptionVersion
  PrescriptionVersion "1" *-- "1..*" PrescriptionItem
  Medicine "1" <-- "0..*" PrescriptionItem
  PrescriptionItem "1" *-- "0..*" DoseEvent
  DoseEvent "1" *-- "0..*" AdherenceRecord
  PrescriptionItem "1" *-- "0..1" MedicineStock
  Patient "1" *-- "0..*" Vital
  Patient "1" *-- "0..*" Symptom
  Patient "1" *-- "0..*" Appointment
  Patient "1" *-- "0..*" Alert
  Alert "1" *-- "0..*" AlertRecipient
  Patient "1" *-- "0..*" SosEvent
  Patient "1" *-- "0..*" DailyCheckin
  Patient "1" *-- "0..*" FamilyTask
  Patient "1" *-- "0..*" SummarySnapshot
```

## Local setup

Install Python 3.12, Node.js 24 and MySQL 8.4. Using your database administrator account, create a `carecircle` database with `utf8mb4` and a dedicated application account with privileges only on that database. The application must not connect as root. Database binaries and user data are not bundled with this repository.

From the repository root in PowerShell:

```powershell
py -3.12 -m venv backend/.venv
backend/.venv/Scripts/python.exe -m pip install -r backend/requirements.lock.txt
Copy-Item backend/.env.example backend/.env
```

Edit `backend/.env`: set `DATABASE_URL` with your account/password/host/port, keep `APP_ORIGIN=http://localhost:5173`, and replace `JWT_SECRET` with a random value of at least 32 characters. Generate one locally using:

```powershell
backend/.venv/Scripts/python.exe -c "import secrets; print(secrets.token_urlsafe(48))"
```

Keep that value private. Do not commit `.env`. `COOKIE_SECURE=false` is for local HTTP development only; non-development configuration requires HTTPS and secure cookies.

Start the API:

```powershell
Set-Location backend
.venv/Scripts/python.exe -m alembic upgrade head
.venv/Scripts/python.exe -m uvicorn app.main:app --reload --host 127.0.0.1 --port 8000
```

In another terminal, from the repository root:

```powershell
Set-Location frontend
npm ci
npm run dev
```

Open [CareCircle](http://localhost:5173) and [API documentation](http://127.0.0.1:8000/api/docs). Use `localhost:5173`, matching the configured origin. Create accounts through the UI; there are no default credentials. On macOS/Linux use `python3.12` and `.venv/bin/python` instead of the Windows executable paths.

After dependencies and database configuration are ready, Windows users may run `./scripts/start-local.ps1` from the repository root to apply migrations and launch both servers. Stop those servers with `./scripts/stop-local.ps1`. The script optionally supports an existing workspace-only MySQL runtime; it does not download a database or replace the setup above.

## Verification

From `backend`, run `.venv/Scripts/python.exe -m pytest`. For integration tests, first create a separate disposable MySQL 8.4 database named `carecircle_test` and configure its dedicated credentials in `.env.test`, using `.env.test.example`. Tests delete application rows only in the guarded test database. Without `TEST_DATABASE_URL`, database tests are explicitly skipped.

From `frontend`, run `npm run build`. From the repository root, run `python scripts/check_foundation.py` to validate documentation links and feature ownership.

For browser tests, stop development servers, run the backend MySQL tests once to apply test migrations, then from `frontend`:

```powershell
npx playwright install chromium
npx playwright test
```

Alternatively, on Windows with Edge installed, set `$env:E2E_BROWSER='msedge'` and run `npx playwright test`. Browser tests start temporary servers against the test database. Do not run browser and backend database tests simultaneously. Latest combined validation is recorded in VALIDATION.md. Details and limitations are in [VALIDATION.md](VALIDATION.md); the hosted CI run must be checked after pushing.

## Team and delivery

Sprint 1 is due **8 November 2026**, with five assessed features across the team: Sandip CC-01; Tanjila CC-03/04; Tasin CC-06; Saif CC-12. Later deadlines and all twenty feature assignments are documented in [the sprint plan](docs/sprints.md) and [acceptance criteria](docs/features.md).

Significant packages and data sources must be recorded in [dependencies](docs/dependencies.md). Each member remains responsible for reviewing, testing and understanding their contribution.

## Medicine demonstration setup

Use the normal account registration flow, then grant reference administration through the local operator command described in [Tanjila’s handoff](docs/tanjila-sprint-1.md). Import `backend/data/medicines-demo.csv` through the UI and add the documented fictional interaction rule. There are no seeded credentials or automatic clinical approvals. All patient workflows reuse the existing medicine read/write scopes.

## Daily schedule extension

Run `python -m app.refresh_schedules` from `backend` with the configured Python environment, or schedule this command daily in your operating system. It extends each confirmed record through today plus 13 days. No background scheduler is installed automatically. The UI Refresh dose schedule button also extends the selected patient’s horizon. No reminder messages are sent.

SOS emails (CC-16) are sent by `python -m app.dispatch_sos` from `backend` (add `--watch` to repeat every 30 seconds). By default they are written as `.eml` files to `backend/outbox/`; set `EMAIL_BACKEND=smtp` and the `SMTP_*` values in backend/.env to send real email. See [Sandip Sprint 3](docs/sandip-sprint-3.md).

Due-task alerts (CC-19) and deletion of expired privacy exports (CC-20) are run by `python -m app.run_care_jobs` from `backend` (add `--watch` to repeat every 30 seconds). See [Sandip Sprint 4](docs/sandip-sprint-4.md).

Missed doses and their repeat alerts (CC-08) are processed by `python -m scripts.run_missed_dose_jobs` from `backend`. Each command runs once.

## Tanjila Sprint 2 local prerequisite

Install Tesseract 5 with English data and set `TESSERACT_CMD` in backend/.env if its executable is not on PATH. See [installation instructions](docs/tanjila-sprint-2.md). Tests include real image recognition and require the engine; missing OCR still leaves manual medicine entry available in the app. GitHub Actions installs the Linux OCR engine before testing.
