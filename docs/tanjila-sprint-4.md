# Tanjila Sprint 4 — integration and testing

Built on main at f214eca (after Sandip's CC-19 and CC-20). The [sprint plan](sprints.md) gives Tanjila integration and testing in Sprint 4, not a new feature; all five of her assessed features (CC-02, CC-03, CC-04, CC-05, CC-13) were finished in Sprints 1–3. There is no new migration, table, route or package. Sprint 4 deadline: 28 December 2026.

Updated on 29 December 2026 at main 67653bb, after Saif's CC-09 and CC-15 with their fixes and Tasin's CC-17 and CC-11 were merged. The doctor summary, share-link, daily check-in and stock checks are now included.

## What was added

- `backend/tests/test_tanjila_s4_integration_mysql.py`: 22 tests on real MySQL that follow one patient's data through several features.
- `frontend/tests/integration.spec.ts`: one browser test with a patient and a caregiver, from confirming a medicine to a missed dose, a late answer, analytics and revocation. `backend/tests/browser_integration.py` is its test-only helper.
- Fixes for three faults these tests found, listed below.

## Required integration scenarios

The seven scenarios come from [features](features.md).

| Scenario | Result | How it is tested |
|---|---|---|
| 1. Patient isolation on every route | Passed | The test reads the list of patient routes from the running app, so later routes are included automatically. An outsider, a revoked caregiver and an anonymous user try every one. A second patient also tries the first patient's record IDs under their own profile. |
| 2. Prescription, future doses, taken, stock and analytics agree | Passed | Doses are answered on time, late, skipped and not at all, then compared with the dashboard and the stock balance. A retry or two people answering at once use stock once, empty stock does not block a taken answer, and erasure removes stock. See the open items for stock after a revision. |
| 3. Revise or stop a prescription | Passed | Only future pending doses are cancelled; history and adherence figures stay the same. The symptom diary, health card and alert centre all show the change. |
| 4. Missed dose, one alert, escalation, acknowledgement | Passed after fixes | Repeated runs create one alert. Acknowledging cancels everything still waiting. |
| 5. Restart, retry and concurrent requests | Passed after fixes | Two missed-dose jobs at once, a job during a confirmation, and repeated SOS presses with two email senders. |
| 6. Revoked membership or share link fails at once | Passed after fixes | Access, waiting notifications, later escalations and claimed tasks all end. A doctor share link stops when its maker is revoked, when their access is narrowed, when the patient withdraws it and when the profile is erased. |
| 7. Summary uses the same period and denominator as the dashboard, in scope | Passed | Dashboard, weekly digest, digest email, privacy export and doctor summary PDF use the same counts, without medicine names for people who may not see them. The PDF also shows a late answer, a revised dose and a flagged symptom correctly. |

## Faults found and fixed

All three are where Tasin's missed-dose job (CC-08) meets other features. The CC-08 unit tests use mock objects, so they could not show them. Those tests are unchanged and still pass.

| Fault | Effect | Fix |
|---|---|---|
| A dose could not be answered once the job had marked it missed. It left the due list and the API returned 409. | A patient who took a dose late could not record it, and the adherence figure stayed too low. The [contract](contracts.md) says a missed dose accepts a late taken or skipped answer. | `services/adherence.py`: a missed dose stays in the due list for 24 hours and accepts taken or skipped. The missed record is kept, and the dose counts as taken but not on time. Its missed-dose alert is resolved, so the family is not alerted about it again. |
| The job locked the dose and then the patient. Requests lock the patient and then the dose. | MySQL reported a deadlock, so either the job or the person's request failed. | `scripts/run_missed_dose_jobs.py` now handles one patient per transaction and locks the patient first. An error for one patient also no longer undoes the patients already handled. |
| Escalation created new notifications for a caregiver whose access had been revoked. | A waiting notification existed for someone outside the circle. The delivery check would still have refused to send it. | `services/escalations.py` now includes only current members and the patient. |

## MVC structure

- **Service (domain rules):** `backend/app/services/adherence.py`, `missed_doses.py` and `escalations.py`. They flush but never commit.
- **Operator command:** `backend/scripts/run_missed_dose_jobs.py` owns the lock and the transaction, like `app/run_care_jobs.py`.
- **Model, controller and view:** unchanged. The existing due-dose screen already showed the message for a late answer.

## Demonstration

1. From `backend`, run the integration tests: `.venv/Scripts/python.exe -m pytest tests/test_tanjila_s4_integration_mysql.py -v`. The test names follow the seven scenarios.
2. In the app, sign in as the patient, invite a caregiver with **View dose history** and **Respond to alerts**, and confirm a medicine with a dose time a few minutes from now.
3. When the dose is more than 30 minutes late, run `python -m scripts.run_missed_dose_jobs` from `backend`. The caregiver refreshes the alert centre and sees **Missed medicine dose**.
4. As the patient, press **Taken** on the overdue dose. The alert becomes resolved, and adherence analytics counts the dose as taken but not on time.
5. To show this without waiting, run the browser test from `frontend`: `npx playwright test integration.spec.ts --headed`.

## Limits and open items

Found on 29 December in features that belong to other members. They were reported to their owners and not changed here. Saif fixed the three CC-15 findings (old links after a new invitation, ended medicines, newest symptoms) on 29 December; they were checked again and passed.

| Feature | Finding |
|---|---|
| CC-11 (Tasin) | There is no stock screen, so refills, balance and run-out date are only reachable through the API. |
| CC-11 (Tasin) | Stock belongs to one version of a prescription item. After a dose is revised, the old balance stays frozen and taken doses no longer reduce any stock until a new refill is recorded. |
| CC-11 (Tasin) | A stopped or ended medicine still shows a run-out date. |
| CC-11 (Tasin) | A refill leaves the low-stock alert open, and while stock stays low a new alert can be raised each day. |
| CC-11 (Tasin) | A refill below 0.001 or above the column limit causes a server error instead of a validation message. Stock is missing from the privacy export. |
| CC-17 (Tasin) | The check-in, its permissions, the single alert and erasure work. It has no screen and no reminder to the patient before the caregiver alert. A check-in of only spaces is accepted, a late check-in leaves the alert open, a day is skipped if the job does not run between 21:00 and midnight, and check-ins are missing from the privacy export. |

Other limits:

- The contract describes staged escalation: remind the patient at the 30-minute deadline, alert the primary caregiver 10 minutes later and secondary caregivers after 10 more. CC-08 alerts everyone permitted at once and repeats every hour. This was left for Tasin to decide.
- The missed-dose job runs once per command. It has no `--watch` option and nothing starts it automatically.
- Tests use synthetic accounts and medicines only. They do not measure load, clinical accuracy or real email delivery.

Results are in [validation](../VALIDATION.md).
