# Tanjila symptom diary time fix on main — 29 December 2026

Prepared on main at 67653bb, together with the stock check below. No GitHub upload was performed. The start time in the symptom form (CC-13) used to stay at the moment the page opened, so a medicine confirmed after that was not shown as a possible association. The time now follows the clock until the person changes it. This changes one view, one browser test file and one document.

| Check | Result |
|---|---|
| Full browser suite, Chromium | **14 passed**; 13 on main plus 1 new case, which fails without the fix |
| TypeScript / Vite production build | Passed |
| Full backend suite, MySQL 8.4 | 410 passed on main before this fix; no backend application code changed |
| Documentation links / feature ownership | Passed |

These checks ran on Linux with Python 3.12 and Node 22. The browser suite was run in two parts. The hosted GitHub Actions result must be checked after Tanjila pushes.

---

# Tanjila Sprint 4 stock check on main — 29 December 2026

Prepared on main at 67653bb (after Saif's CC-15 fixes and Tasin's CC-11). No GitHub upload was performed. This follow-up adds 4 integration cases for stock and adds the refill route to the patient-isolation test. It changes tests and documents only.

| Check | Result |
|---|---|
| Full backend suite, MySQL 8.4 | **414 passed**, no skips; 410 on main plus 4 new cases |
| Full browser suite and production build | Not rerun here; [GitHub Actions on 67653bb](https://github.com/sandipkumarpaul/carecircle_for_elderlies/actions/runs/52555850426) passed 13 browser tests and the build, and no application code changed |
| Alembic model/schema comparison | No differences; single head 0016_tasin |
| Documentation links / feature ownership | Passed |

CC-11 and CC-17 work through the API but have no screen. Open findings are listed in [Tanjila Sprint 4](docs/tanjila-sprint-4.md). The hosted GitHub Actions result must be checked after Tanjila pushes.

---

# Tanjila Sprint 4 follow-up on main — 29 December 2026

Prepared on main at 58f71bb (after Saif's CC-09 and CC-15 and Tasin's CC-17). No GitHub upload was performed. This follow-up adds 6 integration cases for the doctor summary, share links and daily check-in and extends the patient-isolation tests. It changes tests and documents only.

| Check | Result |
|---|---|
| Full backend suite, MySQL 8.4 | **394 passed**, no skips; 388 on main plus 6 new cases. Run as parts against separate test databases |
| Full browser suite, Chromium | **13 passed** |
| TypeScript / Vite production build | Passed |
| Alembic model/schema comparison | No differences; single head 0015_tasin |
| Documentation links / feature ownership | Passed |

These checks ran on Linux with Python 3.12 and Node 22. Stock (CC-11) is not in the repository. Open findings are listed in [Tanjila Sprint 4](docs/tanjila-sprint-4.md). The hosted GitHub Actions result must be checked after Tanjila pushes.

---

# Tanjila Sprint 4 on main — 27 December 2026

Prepared on main at f214eca (after Sandip's CC-19 and CC-20). No GitHub upload was performed. This increment adds cross-feature integration tests and fixes three faults in the missed-dose flow. It has no migration.

| Check | Result |
|---|---|
| Full backend suite, MySQL 8.4 | **349 passed**, no skips; the 337 earlier cases plus 12 integration cases. Run as four parts against separate test databases |
| Full browser suite, Chromium | **12 passed**, including the new missed-dose journey with two people |
| TypeScript / Vite production build | Passed |
| Alembic model/schema comparison | No differences; single head 0013_sandip |
| Documentation links / feature ownership | Passed |

Before the fixes, the integration tests failed on the late answer, the lock order and the revoked caregiver; see [Tanjila Sprint 4](docs/tanjila-sprint-4.md). These checks ran on Linux with Python 3.12 and Node 22, not on a Windows computer. Stock (CC-11), share links and the doctor summary (CC-15) are not in main, so their part of the scenarios is untested. Existing non-failing TestClient/httpx deprecation and Vite bundle-size advisories remain. The hosted GitHub Actions result must be checked after Tanjila pushes.

---

# Sandip Sprint 4 on main — 25 December 2026

Prepared on main at aaa950b (after Tasin's CC-08). No GitHub upload was performed. This increment adds CC-19 family tasks, CC-20 privacy controls and migration 0013_sandip; earlier features remain included.

| Check | Result |
|---|---|
| Full backend suite, MySQL 8.4.13 | **337 passed**, no skips; includes 25 Sandip Sprint 4 cases. Run as two halves against separate test databases |
| Full browser suite, Chromium | **11 passed**, including the new two-person tasks and privacy workflow |
| TypeScript / Vite production build | Passed |
| 0013_sandip downgrade to 0012_tasin and re-upgrade | Passed |
| Alembic model/schema comparison | No differences; single head 0013_sandip |
| `python -m app.run_care_jobs` against the test database | Ran and exited cleanly |
| Documentation links / feature ownership | Passed |

These checks ran on Linux with Python 3.12 and Node 22, not on Sandip's Windows computer. Tests used only disposable databases ending in _test. Existing non-failing TestClient/httpx deprecation and Vite bundle-size advisories remain. The hosted GitHub Actions result must be checked after Sandip pushes.

---

# Sandip Sprint 3 on main — 17 December 2026

Prepared on main at 98546ad (after Tanjila's CC-13). No GitHub upload was performed. This increment adds CC-16 SOS and health card and migration 0009_sandip; earlier features remain included.

| Check | Result |
|---|---|
| Full backend suite, MySQL 8.4.13 | **237 passed**, no skips; includes 31 Sandip Sprint 3 cases |
| Full browser suite, Microsoft Edge | **9 passed**, including the new SOS workflow with a browser location |
| TypeScript / Vite production build | Passed |
| 0009_sandip downgrade to 0008_tanjila and re-upgrade | Passed; SOS and emergency tables removed and recreated |
| Alembic model/schema comparison | No differences; single head 0009_sandip |
| `python -m app.dispatch_sos` against the test database | Ran and exited cleanly |
| Documentation links / feature ownership | Passed |

Tests used only the guarded carecircle_test database. OCR tests used a local Tesseract runtime through `TESSERACT_CMD`. Email tests use a capturing sender and a temporary file outbox; no real email was sent. During the first browser runs, Tanjila's symptom test failed intermittently because two entries saved in the same minute had no stable newest-first order; history now breaks that tie by the time each entry was recorded (`services/symptoms.py`, one line), and the test then passed in every run. Existing non-failing TestClient/httpx deprecation and Vite bundle-size advisories remain. The hosted GitHub Actions result must be checked after Sandip pushes.

---

# Tanjila Sprint 3 on main — 17 December 2026

Prepared on main at 198407b (after Saif's CC-14). No GitHub upload was performed. This increment adds CC-13 symptom diary and migration 0008_tanjila; earlier features remain included.

| Check | Result |
|---|---|
| Full backend suite, MySQL 8.4.13 | **206 passed**, no skips; includes 21 Tanjila Sprint 3 cases |
| Full browser suite, Microsoft Edge | **8 passed**, including the new symptom diary workflow |
| TypeScript / Vite production build | Passed |
| 0008_tanjila downgrade to 0007_saif_appointments and re-upgrade | Passed; symptom tables removed and recreated |
| Alembic model/schema comparison | No differences; single head 0008_tanjila |
| Documentation links / feature ownership | Passed |

Tests used only the guarded carecircle_test database. OCR tests used a local Tesseract runtime through `TESSERACT_CMD`. Existing non-failing TestClient/httpx deprecation and Vite bundle-size advisories remain. The hosted GitHub Actions result must be checked after Tanjila pushes.

---

# Tanjila Sprint 2 on the combined team project — 10 November 2026

Prepared from the verified 20b80a3 Sandip Sprint 2 source copy. No GitHub upload was performed. This increment adds CC-02 and CC-05; earlier features remain included.

| Check | Result |
|---|---|
| Full backend suite, MySQL 8.4 | **155 passed**, no skips; 141 predecessor cases plus 14 Tanjila Sprint 2 cases |
| Full browser suite, Microsoft Edge | **6 passed**, including all five predecessor workflows and real OCR → review → confirmation → revision → stop → dose/alert/history persistence |
| Final TypeScript / Vite production build | Passed |
| Populated 0005_sandip → 0006_tanjila migration | Passed; predecessor identity, medicine/version/item, dose, vitals, warning-review and alert/delivery rows preserved |
| Alembic model/schema comparison | Passed; no additional operations detected; single head 0006_tanjila |
| Documentation links / feature ownership | Passed |
| Mobile history layout | 390px width with no horizontal overflow; history screenshot inspected |

Real OCR was exercised using Tesseract 5.5.3.20260724, English traineddata and Pillow 13.0.0, with the bundled fictional printed image and a blank image. This demonstrates the workflow, not a general recognition or clinical-accuracy benchmark. OCR failure/timeout, invalid or oversized upload, stale review, cross-patient access, read-only access and permission revocation during recognition are covered. Confirmed OCR source drafts reject subsequent edits.

Revision coverage proves that the replaced version is excluded from self-duplicate warnings while other prescription roots still participate; warnings remain mandatory; old item values and completed/elapsed dose history survive; only future pending doses are cancelled. Concurrent/stale revisions cannot overwrite a newer version. Revision and stop failures roll back the full transaction. Stop retries are idempotent. Authorized caregivers receive one in-app prescription-change alert per change through CC-18.

Tests used only the guarded carecircle_test database. Migration validation temporarily removed/reapplied the new migration only in that disposable database and compared predecessor columns. Production/local-preview data and the original whole_team_S1_Sandip_S2 folder were not reset or modified. Private test configuration, caches, dependency links, build outputs and screenshots are excluded from the upload package.

An initial test attempt encountered a stopped local MySQL runtime; the database was restarted and the final full run above passed. Existing non-failing TestClient/httpx deprecation and Vite bundle-size advisories remain. The updated GitHub workflow installs Tesseract; its hosted result must be checked after Tanjila pushes. Other teammates must install/configure the OCR engine locally to run OCR and its integration tests. Manual medicine entry remains available when OCR is unavailable.

---

## Historical predecessor validation

The following records describe earlier increments, not missing functionality in this update.

# Sandip Sprint 2 on whole-team Sprint 1 — 9 November 2026

This package copies the verified Whole_Team_Sprint1 increment and adds CC-18. No GitHub upload has been performed.

| Check | Result |
|---|---|
| Backend, real MySQL 8.4 test database | **141 passed**, no skips: 126 previous cases plus 15 CC-18 cases |
| Browser workflows, Edge | **All five passed**: existing four workflows passed in the combined run; the new alert-centre test passed after correcting an ambiguous test selector |
| Frontend TypeScript / Vite build | Passed after final UI changes |
| 0004_tasin → 0005_sandip populated migration | Passed; all predecessor identity, medicine, dose, vitals, alert/recipient and delivery rows preserved |
| Alembic schema comparison and heads | No new operations detected; single head 0005_sandip |
| Documentation/feature-ownership check | Passed |
| Mobile layout | 390px width, no horizontal overflow; alert-centre screenshot inspected |

CC-18 coverage includes severity/time ordering, status/severity/unread filtering, pagination bounds, personal read isolation, recipient membership, source scope removal, revocation, cross-patient access, CSRF, concurrent acknowledgement, idempotent timestamps/audits, direct resolution, cancellation of current and later escalation deliveries, personal settings, invalid quiet-hour input, overnight/daytime boundaries, DST gaps/overlaps and critical/in-app bypass. Browser verification creates a genuine alert through Saif's vitals feature, then reads, acknowledges, resolves and reloads it, including quiet-hour persistence.

All database checks use the dedicated disposable carecircle_test database. Existing preview data was not reset. The migration check temporarily downgrades/re-upgrades only the test database, comparing predecessor columns. Original Whole_Team_Sprint1 remains separate and unchanged. Private .env.test, dependency links, caches, build outputs and browser artifacts are excluded from this upload folder.

Known limits: SMTP sending and escalation workers are future integrations; quiet-hour behaviour is verified at the shared delivery gate, not by sending email. The feed refreshes on opening or manually. TestClient/httpx deprecation and Vite bundle-size advisories remain non-failing. Hosted Actions must be checked after manual upload.

---

## Historical whole-team Sprint 1 validation

The following records describe the predecessor increment.

# Whole-team Sprint 1 validation — 9 November 2026

Source: GitHub main 6527df4 (Tasin), including Saif 5dafa52 and Sandip/Tanjila a94f364. This folder contains local integration corrections; no remote push was made.

| Check | Result |
|---|---|
| Backend suite, real MySQL 8.4 test database | **126 passed**; no skips |
| Browser suite, Microsoft Edge | **4 passed**: care-circle permissions/revocation, responsive login, medicine warning/confirmation plus dose display/refresh/persistence, vitals workflow |
| Frontend TypeScript and Vite build | Passed |
| Populated 0003_saif → 0004_tasin migration | Passed; every existing user, patient, membership, prescription/version/item, vital and threshold row unchanged |
| Alembic model/schema comparison | Passed; no new operations detected; single head 0004_tasin |

New regression checks exercise atomic rollback on schedule failure, confirmation retries, duplicate-free concurrent refresh, legacy unscheduled records, rolling-horizon extension, inclusive end dates, local-to-UTC conversion, as-needed exclusions, read-only and unrelated-user denial, CSRF and revocation. Tasin's original six tests now run from backend/tests instead of being omitted at repository root.

Tests use only the separate guarded carecircle_test database; original preview data was not reset. Migration validation deliberately removed/recreated the new dose table in that disposable database, while comparing all predecessor records before/after. Local dependency links, private test configuration, build outputs and browser artifacts are excluded from this upload folder.

Known advisories: existing TestClient/httpx deprecation and Vite bundle-size warning; neither fails validation. Daily schedule extension must be invoked by an operator or configured operating-system scheduler. Reminders, medication-taking actions and full revision/stop workflows are not part of this integration. Hosted CI must be checked after upload; local success does not claim a new hosted run.

---

## Historical validation before whole-team integration

The following records describe the earlier Sandip/Tanjila snapshot, not the current implementation status.

# Local validation — combined Sprint 1, 5 November 2026

Environment: Windows, Python 3.12.14, Node 24.15.0, MySQL Community 8.4.13 and Microsoft Edge. Tests use synthetic accounts and the separate guarded `carecircle_test` database. Development data was not reset.

| Check | Result |
|---|---|
| Backend `python -m pytest -q` | **46 passed**: all 36 Sandip baseline tests plus 10 Tanjila MySQL cases (including parametrized stale-state cases) |
| Frontend `npm run build` | **Passed**: TypeScript and Vite production build |
| Browser `npx playwright test` with E2E_BROWSER=msedge | **3 passed**: existing circle lifecycle, login layout, and medicine import/allergy acknowledgement/persistence workflow |
| Mobile browser checks | No horizontal overflow at 390px; warning-review screenshot visually inspected |
| Upgrade from 0001_sandip to 0002_tanjila | Passed with synthetic existing patients; identity rows preserved and allergies backfilled |
| Fresh MySQL schema upgrade | Passed through both revisions; `alembic check` reports no model/schema differences |
| `alembic heads` | Single head: 0002_tanjila |
| `python scripts/check_foundation.py` | Passed: documentation links and 20 unique feature assignments |

New backend coverage includes atomic CSV row rejection, deduplication, fuzzy and exact-generic lookup, filters/pagination bounds, admin authorization, CSRF, unauthenticated and cross-patient access, read-only/revoked caregivers, interaction/allergy/duplicate warnings, acknowledgement persistence, stale/expired reviews, unknown medicines/invalid doses and concurrent retry producing one version.

The migration was exercised locally against both populated predecessor and empty test schemas. Its downgrade drops the added clinical/reference tables and allergy column, destroying their data; use only with a backup and deliberate rollback decision. The original 0001_sandip migration was preserved. No production database or deployment was tested.

Two issues found during verification were corrected: the new migration's generated downgrade attempted to drop foreign-key-supporting indexes before their tables (MySQL rejects that), and the browser test initially expected trailing decimal zeroes instead of checking the numeric quantity. Fresh/upgrade/schema checks and the final browser run passed after correction. The API now explicitly serializes quantities as decimal strings.

Known existing advisories: Starlette TestClient emits an httpx deprecation warning; Vite reports the main JavaScript bundle above 500 kB (about 518 kB uncompressed). Neither fails the checks. No dependency upgrades were made to hide these warnings.

The local sources were based on GitHub main `91b54a2ba4a840fbf7d8be583e89d19ac968b2b6`, fetched on 5 November. These results do not claim hosted CI has run for this combined update. After manual upload, check the repository's Actions run.

Not implemented: real clinical reference coverage, prescription OCR/revisions/stopping, schedule regeneration/dose reminders, SMTP, remaining assessed features, or production deployment. The medicine demonstration data/rule are fictional. Student review and individual viva preparation remain necessary.
