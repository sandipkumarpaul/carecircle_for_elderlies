# Current implementation status

Whole-team Sprint 1, Sandip and Tanjila Sprint 2, Saif's CC-14, and Tanjila and Sandip Sprint 3, 17 December 2026. See [validation](../VALIDATION.md) for local checks. This prepared folder has not been pushed to GitHub.

| Feature | Status |
|---|---|
| Sandip CC-01 | Care circles, consent, invitations, access changes and revocation; supporting authentication |
| Tanjila CC-03 | Medicine reference import, search, filters and generic alternatives |
| Tanjila CC-04 | Interaction/duplicate/reported-allergy warning review and immutable initial medicine confirmation |
| Tasin CC-06 | Transactional dose generation, UTC/local-time handling, rolling horizon refresh, permitted upcoming-dose view |
| Saif CC-12 | Vitals logging, thresholds and deterministic trend alerts |
| Sandip CC-18 | Scoped alert feed, read/acknowledge/resolve, pending-delivery cancellation, personal quiet-hour preferences and delivery gate |
| Tanjila CC-02 | Printed-English image recognition, editable persisted drafts and reviewed catalogue suggestions; explicit manual dose entry |
| Tanjila CC-05 | Immutable revision/stop history, atomic future-dose regeneration and authorized in-app change alerts |
| Tanjila CC-13 | Symptom diary with timestamped severity history, configurable temporal association to medicine starts/dose revisions, explicit possible-side-effect flag (not a diagnosis) and scoped access |
| Sandip CC-16 | One-press SOS with frozen health snapshot, optional consented location, critical alert that bypasses quiet hours, emergency contacts emailed if unacknowledged, and no emergency-dispatch claim |
| Sandip CC-19 | Family tasks with due times, one-winner claims, release on lost access and due alerts |
| Sandip CC-20 | View/change audit without raw data, private expiring export, and verified erasure with a receipt |
| Tasin CC-07 | Due-dose reminder list with taken/skipped/snoozed answers; a late answer is kept, also after the dose was marked missed |
| Tasin CC-08 | Missed-dose job, one alert per dose and hourly repeats until acknowledged; run with `python -m scripts.run_missed_dose_jobs` |
| Saif CC-14 | Appointments with checklist, completion prompt and cancellation |
| Saif CC-10 | Adherence analytics and weekly digest with one shared denominator |
| Tanjila Sprint 4 | Cross-feature integration tests for the required scenarios, and the faults they found fixed |
| Schema | One additive chain ending at 0016_tasin |
| Existing medicine records | Preserved; manual or daily refresh generates future doses without replaying elapsed times |
| Saif CC-09 | Experimental adherence risk score trained on synthetic data, with an earlier flag for high scores; run with `python -m app.dispatch_risk` |
| Saif CC-15 | Doctor summary PDF with expiring, revocable share links |
| Tasin CC-17 | Partial: daily check-in API and missed check-in alert (`python -m app.dispatch_checkins`); no screen or patient reminder yet |
| Tasin CC-11 | Partial: refill, stock balance, run-out date, history and low-stock alert API; no screen yet, and stock does not follow a revised prescription |

Daily extension requires an operator to schedule `python -m app.refresh_schedules`; the UI also supports manual refresh. No reminder delivery or automatic scheduler installation is included. Medicine fixtures are fictional teaching data. Course records, SRS and individual contribution confirmation remain the team's responsibility.

See [Sandip Sprint 2](sandip-sprint-2.md). Quiet hours defer future noncritical email delivery, but this increment does not implement SMTP or escalation workers.

See [Tanjila Sprint 2](tanjila-sprint-2.md). Handwriting, Bengali OCR, clinical accuracy and email delivery are not claimed.

See [Tanjila Sprint 3](tanjila-sprint-3.md). Symptom associations are temporal prompts for discussion with a clinician, not diagnoses.

See [Sandip Sprint 3](sandip-sprint-3.md). SOS emails are sent by the operator command `python -m app.dispatch_sos` (file outbox by default, SMTP optional). CareCircle does not contact ambulance or emergency services.

See [Sandip Sprint 4](sandip-sprint-4.md) for CC-19 and CC-20, added 25 December 2026 on top of Tasin's CC-08. Due-task alerts and export cleanup run through `python -m app.run_care_jobs`.

See [Tanjila Sprint 4](tanjila-sprint-4.md) for the integration results and open findings, updated 29 December 2026.
