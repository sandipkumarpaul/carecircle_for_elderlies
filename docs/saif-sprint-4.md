# Saif Sprint 4: CC-09 adherence risk and CC-15 doctor summary

Migration `0014_saif` (after `0013_sandip`) adds `risk_predictions`, `summary_snapshots`, `share_links` and `share_access_logs`.

## CC-09 adherence risk (experimental)

* **Model.** A small logistic regression in `backend/app/ml/` (plain Python, no new dependency). Five features: adherence over 7 days, adherence at the same hour over 14 days, current miss streak, share of late doses over 7 days, evening dose. Label: the dose was *not taken on time* (missed, skipped or late), the same on-time rule as CC-10.
* **Past-only.** `features.compute` is the single function used for training and for prediction. It counts a past dose only after its grace window ended (`grace_until <= cutoff`) and counts an answer only if it was recorded at or before the cutoff. Fewer than 5 matured doses in 14 days gives no prediction at all.
* **Synthetic and labelled.** Training data comes from `app/ml/synthetic.py` (invented people, seed 470). The saved file `backend/app/ml/artifacts/risk-v1.json` says `"synthetic": true`, and the screen and API repeat it. No real patient data is used or committed.
* **Reproducible.** `python -m app.ml.train` rewrites the file in about 4 seconds; the same seed gives the same weights and metrics (a test re-trains and compares). Time split: the model learns from the earlier part of the timeline and is scored on the later part. Held-out result: AUC 0.652, Brier 0.2301 against 0.2476 for always guessing the base rate. This is a weak but real signal on invented data, not a clinical claim.
* **Scores.** `risk_predictions` holds one row per dose and model version (UNIQUE), score 0 to 1 (database CHECK), `predicted_at`, `inputs_cutoff_at` and the exact inputs. `GET /patients/{id}/risk` only reads stored rows; it never trains or predicts. With no model file it answers `available: false` and a message, and normal reminders are unchanged.
* **Worker.** `python -m app.dispatch_risk [--watch]` scores doses due in the next hour (the same 60-minute lead used in training) and, for a score of 0.70 or more, raises one `adherence_risk` alert (Sandip's `AlertService`, dedupe key `adherence-risk:<dose>`) between 15 minutes before the dose and the dose time. It is a separate alert from the normal due-dose reminder, so nothing is sent twice. A run after the due time raises nothing.

## CC-15 doctor summary and share link

* `POST /patients/{id}/summaries` (needs `summary:create`) builds a PDF of the domains the creator may read (medicines, adherence, vitals, symptoms) for patient-local days `[start, end)` (default last 30 days, at most 92). The domains are recorded in the snapshot, and the PDF names any domain left out. Adherence numbers come from `analytics.summary`, the same denominator as the dashboard and the weekly digest.
* The PDF is stored inside the `summary_snapshots` row (not as a loose file), so erasure removes it with everything else. It never changes after creation. `storage_key` is `database`.
* `POST .../summaries/{id}/shares` makes a link (default 24 hours, 1 to 168). The token is 256 random bits (`secrets.token_urlsafe(32)`), only its SHA-256 is stored, and the raw token is returned once. `POST .../shares/{share}/revoke` withdraws it.
* Public `GET /api/v1/shares/{token}` needs no sign-in, is read-only and returns the frozen PDF with `Cache-Control: no-store`. Expired, revoked or no-longer-permitted links answer 410 with no data; unknown tokens answer 404. Every use of a known link is written to `share_access_logs` (no token) and a served view also writes an audit event.
* On every access the link maker must still be a current member holding `summary:read` and every domain in the snapshot, so removing them from the circle or narrowing their scopes cuts the link off at once. A share can never contain more than its maker may read.
* Routes are nested under `/patients/{id}/` like every other feature so the CC-20 access audit applies; only `/shares/{token}` is public.

## Integration

* `main.py`: two routers added to the CC-20 audit list, one public router added. `services/privacy.py`: `doctor_summaries` and `adherence_risk_scores` added to the export (PDF bytes and hashes excluded); erasure works through `owned_rows` with no extra code.
* Limits: ReportLab's built-in fonts draw Latin text only, so a name in another script prints as blanks. The risk model is a teaching experiment and must not be shown as medical advice.
* Operator commands: `python -m app.dispatch_risk --watch` next to `dispatch_digest`.

## Fixes after merge

* A share link now also stops working if its maker was removed and invited back. Accepting a new invitation resets `accepted_at` on the same membership row, and a link is only valid while the maker's membership started before the link was made.
* "Current medicines" in the PDF now uses the same rule as the medicines screen (`medicines.active_items`), so medicines whose end date has passed are no longer listed.
* When a period has more than 60 symptom entries the PDF keeps the newest 60 (still printed oldest first) and says "Showing the latest 60 of N entries".
