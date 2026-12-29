# Class diagram

CareCircle for Elderlies, CSE470, Group 7, Section 10. Drawn from the SQLAlchemy models and services on `main` at commit 2711d66 (29 December 2026). If a model changes, update this page in the same change.

## How to read it

- `<<Entity>>` classes inherit `id : UUID` (primary key), `created_at` and `updated_at` from `Entity`, so those three are not repeated in each box.
- `?` after a type means the value is optional. `PK` is a primary key and `FK X` is a foreign key to class X.
- A filled diamond is composition: the part belongs to the whole. An arrow is an association and points to the class being referenced.
- To keep lines readable, links to `User` are drawn only in sections 1 and 6. Elsewhere they appear as `FK User`. A class that already belongs to a closer parent, such as `DoseEvent`, keeps `patient_id` for access checks without a second line to `Patient`.
- Models hold data only. Business rules are in services and HTTP handling is in controllers (section 8), which keeps the MVC layers separate.
- `MedicineStock` (CC-11) holds no balance. The balance is worked out from its `StockTransaction` rows: refills minus doses taken.
- Each diagram is an image, because GitHub stops drawing live diagrams when a page has many. To change one, edit its Mermaid source, export a new image from [mermaid.live](https://mermaid.live) and replace the file in `docs/images`.

## Overview

The main classes and links. The sections below hold every class and field.

<img src="images/class-diagram-overview.png" alt="Class diagram: Overview" width="1118">

<details>
<summary>Mermaid source</summary>

```text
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

</details>

## 1. Accounts and care circle (CC-01)

<img src="images/class-diagram-1-accounts-circle.png" alt="Class diagram: 1. Accounts and care circle (CC-01)" width="1117">

<details>
<summary>Mermaid source</summary>

```text
classDiagram
  direction LR
  class User {
    <<Entity>>
    +String email_normalized UNIQUE
    +String password_hash
    +String display_name
    +String timezone
    +Boolean is_admin
    +DateTime? disabled_at
  }
  class AuthSession {
    <<Entity>>
    +UUID user_id FK User
    +String token_id_hash UNIQUE
    +String csrf_token_hash
    +DateTime expires_at
    +DateTime? revoked_at
  }
  class Patient {
    <<Entity>>
    +UUID? user_id FK User UNIQUE
    +String display_name
    +String timezone
    +DateTime consent_recorded_at
    +UUID consent_recorded_by FK User
    +String consent_basis
    +JSON allergies
  }
  class Membership {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID user_id FK User
    +String role
    +JSON scopes
    +DateTime? accepted_at
    +DateTime? revoked_at
  }
  class Invite {
    <<Entity>>
    +UUID patient_id FK Patient
    +String email_normalized
    +String token_hash UNIQUE
    +String role
    +JSON scopes
    +DateTime expires_at
    +DateTime? accepted_at
    +DateTime? revoked_at
    +UUID invited_by FK User
  }
  class AuditEvent {
    <<Entity>>
    +UUID? patient_id FK Patient
    +UUID? actor_user_id FK User
    +String action
    +String resource_type
    +UUID resource_id
    +DateTime occurred_at
  }
  User "1" *-- "0..*" AuthSession : user_id
  User "0..1" <-- "0..1" Patient : user_id
  User "1" <-- "0..*" Patient : consent_recorded_by
  Patient "1" *-- "0..*" Membership
  User "1" <-- "0..*" Membership : user_id
  Patient "1" *-- "0..*" Invite
  User "1" <-- "0..*" Invite : invited_by
  Patient "0..1" <-- "0..*" AuditEvent
  User "0..1" <-- "0..*" AuditEvent : actor_user_id
```

</details>

## 2a. Medicines and prescriptions (CC-03, CC-05)

<img src="images/class-diagram-2a-medicines.png" alt="Class diagram: 2a. Medicines and prescriptions (CC-03, CC-05)" width="1121">

<details>
<summary>Mermaid source</summary>

```text
classDiagram
  direction LR
  class Medicine {
    <<Entity>>
    +String generic_name
    +String brand_name
    +String strength
    +String form
    +String normalized_key UNIQUE
    +String source_name
    +String source_license
  }
  class InteractionRule {
    <<Entity>>
    +UUID medicine_a_id FK Medicine
    +UUID medicine_b_id FK Medicine
    +String severity
    +String explanation
    +String source
  }
  class Prescription {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID created_by FK User
  }
  class PrescriptionVersion {
    <<Entity>>
    +UUID prescription_id FK Prescription
    +UUID patient_id FK Patient
    +Integer version_number
    +String status
    +DateTime effective_from
    +DateTime? effective_until
    +UUID confirmed_by FK User
    +DateTime confirmed_at
    +String schedule_status
    +UUID? previous_version_id FK PrescriptionVersion
    +String? change_reason
    +UUID? ocr_draft_id FK OcrDraft
  }
  class PrescriptionItem {
    <<Entity>>
    +UUID prescription_version_id FK PrescriptionVersion
    +UUID patient_id FK Patient
    +UUID medicine_id FK Medicine
    +Decimal quantity_per_dose
    +String unit
    +Date start_date
    +Date? end_date
    +String schedule_kind
    +JSON times_local
    +String timezone
    +String meal_relation
    +String? instructions
  }
  class Patient
  class OcrDraft
  Medicine "1" <-- "0..*" InteractionRule : medicine_a_id
  Medicine "1" <-- "0..*" InteractionRule : medicine_b_id
  Patient "1" *-- "0..*" Prescription
  Prescription "1" *-- "1..*" PrescriptionVersion : prescription_id
  PrescriptionVersion "0..1" <-- "0..*" PrescriptionVersion : previous_version_id
  OcrDraft "0..1" <-- "0..*" PrescriptionVersion : ocr_draft_id
  PrescriptionVersion "1" *-- "1..*" PrescriptionItem : prescription_version_id
  Medicine "1" <-- "0..*" PrescriptionItem : medicine_id
```

</details>

## 2b. Prescription scan and safety check (CC-02, CC-04)

<img src="images/class-diagram-2b-scan-safety-check.png" alt="Class diagram: 2b. Prescription scan and safety check (CC-02, CC-04)" width="1116">

<details>
<summary>Mermaid source</summary>

```text
classDiagram
  direction LR
  class OcrDraft {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID uploaded_by FK User
    +String raw_text
    +String reviewed_text
    +String recognition_status
    +Decimal? confidence
    +DateTime? reviewed_at
    +UUID? reviewed_by FK User
    +Integer edit_revision
  }
  class WarningCheck {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID actor_user_id FK User
    +JSON proposed_items
    +JSON warnings
    +String state_hash
    +DateTime expires_at
    +DateTime? acknowledged_at
    +UUID? confirmed_version_id FK PrescriptionVersion UNIQUE
    +UUID? replaces_version_id FK PrescriptionVersion
    +String? change_reason
    +UUID? ocr_draft_id FK OcrDraft
  }
  class Patient
  class PrescriptionVersion
  Patient "1" *-- "0..*" OcrDraft
  Patient "1" *-- "0..*" WarningCheck
  PrescriptionVersion "0..1" <-- "0..1" WarningCheck : confirmed_version_id
  PrescriptionVersion "0..1" <-- "0..*" WarningCheck : replaces_version_id
  OcrDraft "0..1" <-- "0..*" WarningCheck : ocr_draft_id
```

</details>

## 3. Doses, adherence, risk and stock (CC-06, CC-07, CC-09 to CC-11)

<img src="images/class-diagram-3-doses-stock.png" alt="Class diagram: 3. Doses, adherence, risk and stock (CC-06, CC-07, CC-09 to CC-11)" width="1121">

<details>
<summary>Mermaid source</summary>

```text
classDiagram
  class DoseEvent {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID prescription_item_id FK PrescriptionItem
    +DateTime scheduled_at
    +Decimal quantity
    +String unit
    +String status
    +DateTime grace_until
    +DateTime? snoozed_until
    +Integer snooze_count
  }
  class AdherenceRecord {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID dose_event_id FK DoseEvent
    +UUID? actor_user_id FK User
    +String action
    +DateTime occurred_at
    +UUID idempotency_key UNIQUE
  }
  class RiskPrediction {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID dose_event_id FK DoseEvent
    +String model_version
    +Decimal score
    +DateTime predicted_at
    +DateTime inputs_cutoff_at
    +JSON inputs
    +DateTime? flagged_at
  }
  class DigestRun {
    <<Entity>>
    +UUID patient_id FK Patient
    +Date week_start
    +String timezone
    +DateTime period_start
    +DateTime period_end
    +DateTime as_of
    +String status
    +Integer eligible
    +Integer taken
    +Integer on_time
    +Integer skipped
    +Integer missed
    +Integer unconfirmed
    +Integer previous_eligible
    +Integer previous_taken
    +UUID? requested_by FK User
    +DateTime generated_at
  }
  class DigestDelivery {
    <<Entity>>
    +UUID digest_run_id FK DigestRun
    +UUID patient_id FK Patient
    +UUID recipient_user_id FK User
    +DateTime due_at
    +String status
    +Integer attempts
    +DateTime? sent_at
    +String? last_error
  }
  class MedicineStock {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID prescription_item_id FK PrescriptionItem UNIQUE
    +Decimal low_stock_threshold
  }
  class StockTransaction {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID stock_id FK MedicineStock
    +String transaction_type
    +Decimal quantity
    +UUID? dose_event_id FK DoseEvent UNIQUE
    +UUID? actor_user_id FK User
    +UUID? idempotency_key UNIQUE
    +DateTime recorded_at
    +String? note
  }
  class PrescriptionItem
  class Patient
  PrescriptionItem "1" *-- "0..*" DoseEvent : prescription_item_id
  DoseEvent "1" *-- "0..*" AdherenceRecord : dose_event_id
  DoseEvent "1" *-- "0..*" RiskPrediction : dose_event_id
  Patient "1" *-- "0..*" DigestRun
  DigestRun "1" *-- "0..*" DigestDelivery : digest_run_id
  PrescriptionItem "1" *-- "0..1" MedicineStock : prescription_item_id
  MedicineStock "1" *-- "0..*" StockTransaction : stock_id
  DoseEvent "0..1" <-- "0..1" StockTransaction : dose_event_id
```

</details>

## 4. Vitals, symptoms, appointments and doctor summary (CC-12 to CC-15)

<img src="images/class-diagram-4-health-records.png" alt="Class diagram: 4. Vitals, symptoms, appointments and doctor summary (CC-12 to CC-15)" width="1123">

<details>
<summary>Mermaid source</summary>

```text
classDiagram
  class Vital {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID recorded_by FK User
    +String kind
    +Decimal value
    +Decimal? secondary_value
    +String unit
    +DateTime observed_at
  }
  class VitalThreshold {
    <<Entity>>
    +UUID patient_id FK Patient
    +String kind
    +String unit
    +Decimal? lower
    +Decimal? upper
    +Decimal? secondary_lower
    +Decimal? secondary_upper
    +JSON? trend_rule
    +UUID updated_by FK User
  }
  class Symptom {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID recorded_by FK User
    +DateTime occurred_at
    +String description
    +String severity
    +String? notes
    +UUID? related_item_id FK PrescriptionItem
    +Boolean possible_side_effect
    +UUID? association_flagged_by FK User
    +DateTime? association_flagged_at
  }
  class SymptomSettings {
    <<Entity>>
    +UUID patient_id FK Patient UNIQUE
    +Integer association_window_days
    +UUID updated_by FK User
  }
  class Appointment {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID created_by FK User
    +String clinician_label
    +String? location
    +String? notes
    +DateTime scheduled_at
    +String timezone
    +String status
    +JSON? checklist
    +DateTime? completed_at
    +DateTime? cancelled_at
    +String? cancelled_reason
    +DateTime? post_visit_prompt_at
    +DateTime? post_visit_dismissed_at
  }
  class SummarySnapshot {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID created_by FK User
    +DateTime period_start
    +DateTime period_end
    +String timezone
    +JSON sections
    +String storage_key
    +Bytes content
    +Integer size_bytes
    +String sha256
    +DateTime generated_at
  }
  class ShareLink {
    <<Entity>>
    +UUID snapshot_id FK SummarySnapshot
    +String token_hash UNIQUE
    +DateTime expires_at
    +DateTime? revoked_at
    +UUID created_by FK User
  }
  class ShareAccessLog {
    <<Entity>>
    +UUID share_link_id FK ShareLink
    +DateTime accessed_at
    +String outcome
  }
  class Patient
  class PrescriptionItem
  Patient "1" *-- "0..*" Vital
  Patient "1" *-- "0..*" VitalThreshold
  Patient "1" *-- "0..*" Symptom
  PrescriptionItem "0..1" <-- "0..*" Symptom : related_item_id
  Patient "1" *-- "0..1" SymptomSettings
  Patient "1" *-- "0..*" Appointment
  Patient "1" *-- "0..*" SummarySnapshot
  SummarySnapshot "1" *-- "0..*" ShareLink : snapshot_id
  ShareLink "1" *-- "0..*" ShareAccessLog : share_link_id
```

</details>

## 5. Alerts, SOS and check-in (CC-08, CC-16 to CC-18)

<img src="images/class-diagram-5-alerts-sos.png" alt="Class diagram: 5. Alerts, SOS and check-in (CC-08, CC-16 to CC-18)" width="1120">

<details>
<summary>Mermaid source</summary>

```text
classDiagram
  class Alert {
    <<Entity>>
    +UUID patient_id FK Patient
    +String type
    +String severity
    +String source_type
    +UUID source_id
    +String dedupe_key
    +String status
    +UUID? acknowledged_by FK User
    +DateTime? acknowledged_at
    +UUID? resolved_by FK User
    +DateTime? resolved_at
    +Integer escalation_count
    +DateTime? next_escalation_at
  }
  class AlertRecipient {
    <<Entity>>
    +UUID alert_id FK Alert
    +UUID user_id FK User
    +DateTime? read_at
  }
  class Delivery {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID alert_recipient_id FK AlertRecipient
    +UUID recipient_user_id FK User
    +String channel
    +String template_key
    +String dedupe_key UNIQUE
    +DateTime due_at
    +String status
  }
  class AlertPreference {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID user_id FK User
    +String timezone
    +String? quiet_start
    +String? quiet_end
  }
  class SosEvent {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID triggered_by FK User
    +DateTime triggered_at
    +UUID client_key
    +JSON health_snapshot
    +Boolean location_consent
    +Decimal? latitude
    +Decimal? longitude
    +Integer? accuracy_m
    +UUID? alert_id FK Alert
  }
  class EmergencyProfile {
    <<Entity>>
    +UUID patient_id FK Patient UNIQUE
    +String? blood_group
    +String? conditions
    +Boolean share_card_with_contacts
    +Integer escalation_minutes
    +UUID updated_by FK User
  }
  class EmergencyContact {
    <<Entity>>
    +UUID patient_id FK Patient
    +String name
    +String email
    +String relationship
    +DateTime consent_confirmed_at
    +UUID added_by FK User
    +DateTime? removed_at
  }
  class SosContactEmail {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID sos_event_id FK SosEvent
    +UUID contact_id FK EmergencyContact
    +String email
    +DateTime due_at
    +String status
    +Integer attempts
    +DateTime? sent_at
    +String? last_error
  }
  class DailyCheckin {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID submitted_by FK User
    +Date local_date
    +String timezone
    +String response
    +DateTime submitted_at
  }
  class Patient
  Patient "1" *-- "0..*" Alert
  Alert "1" *-- "0..*" AlertRecipient : alert_id
  AlertRecipient "1" *-- "0..*" Delivery : alert_recipient_id
  Patient "1" *-- "0..*" AlertPreference
  Patient "1" *-- "0..*" SosEvent
  Alert "0..1" <-- "0..*" SosEvent : alert_id
  Patient "1" *-- "0..1" EmergencyProfile
  Patient "1" *-- "0..*" EmergencyContact
  SosEvent "1" *-- "0..*" SosContactEmail : sos_event_id
  EmergencyContact "1" <-- "0..*" SosContactEmail : contact_id
  Patient "1" *-- "0..*" DailyCheckin
```

</details>

## 6. Family tasks and privacy (CC-19, CC-20)

`ErasureReceipt` has no link to `Patient` on purpose: it must remain after the patient is deleted.

<img src="images/class-diagram-6-tasks-privacy.png" alt="Class diagram: 6. Family tasks and privacy (CC-19, CC-20)" width="551">

<details>
<summary>Mermaid source</summary>

```text
classDiagram
  direction LR
  class FamilyTask {
    <<Entity>>
    +UUID patient_id FK Patient
    +String title
    +String? notes
    +DateTime? due_at
    +String status
    +UUID created_by FK User
    +UUID? assignee_id FK User
    +DateTime? claimed_at
    +DateTime? completed_at
    +DateTime? cancelled_at
  }
  class PrivacyExport {
    <<Entity>>
    +UUID patient_id FK Patient
    +UUID requested_by FK User
    +JSON scopes
    +DateTime expires_at
    +String? content
    +Integer size_bytes
    +DateTime? withdrawn_at
  }
  class ErasureReceipt {
    <<Entity>>
    +UUID patient_ref UNIQUE
    +UUID requested_by FK User
    +DateTime completed_at
    +JSON removed_counts
  }
  class Patient
  class User
  Patient "1" *-- "0..*" FamilyTask
  User "1" <-- "0..*" FamilyTask : created_by
  User "0..1" <-- "0..*" FamilyTask : assignee_id
  Patient "1" *-- "0..*" PrivacyExport
  User "1" <-- "0..*" PrivacyExport : requested_by
  User "1" <-- "0..*" ErasureReceipt : requested_by
```

</details>

## 7. Support classes with no links

`RateBucket` counts sign-in attempts. `ReferenceRevision` is a single row that tracks changes to the medicine reference data.

<img src="images/class-diagram-7-support.png" alt="Class diagram: 7. Support classes with no links" width="255">

<details>
<summary>Mermaid source</summary>

```text
classDiagram
  direction LR
  class RateBucket {
    +String key PK
    +Integer hits
    +DateTime expires_at
  }
  class ReferenceRevision {
    +Integer id PK
    +Integer revision
  }
```

</details>

## 8. Controllers and services

Services are Python modules of functions, except `AlertService`, `AdherenceService`, `PermissionService`, `ScheduleService` and `StockService`, which are classes. The boxes list the main operations only. Database session and time arguments are left out. Two things are not drawn: patient data also passes through the permission checks in `access` (`PermissionService.require`), and the `auth` controller works directly with `core/security.py` and the `User`, `AuthSession` and `RateBucket` models.

Request flow: React view, then controller, then service, then model.

<img src="images/class-diagram-8-controllers-services.png" alt="Class diagram: 8. Controllers and services" width="880">

<details>
<summary>Mermaid source</summary>

```text
classDiagram
  direction LR
  class circle_service {
    <<service>>
    +create_patient(actor, data)
    +create_invite(actor, patient_id, data)
    +accept_invite(actor, token)
    +change_member(actor, patient_id, member_id, grant)
  }
  class ocr_service {
    <<service>>
    +extract(content)
    +suggestions(text)
  }
  class medicines_service {
    <<service>>
    +import_csv(text, actor)
    +search(query, strength, form, offset, limit, generic)
    +evaluate(patient, items, revision, replaces_version_id)
    +check(patient, actor, data, revision)
    +confirm(patient, actor, data, revision)
    +stop(patient, actor, root_id, data)
  }
  class adherence_service {
    <<service>>
    +due_doses(patient_id)
    +record(command)
    +close_missed_alert(event, actor_user_id)
  }
  class analytics_service {
    <<service>>
    +totals(patient_id, start, end, as_of)
    +summary(patient, start, end, as_of, with_medicines)
  }
  class digests_service {
    <<service>>
    +generate(patient, week_start, requested_by)
    +dispatch_patient(patient_id, sender)
  }
  class risk_service {
    <<service>>
    +run_for_patient(patient, artifact)
    +upcoming_view(patient, with_medicines)
  }
  class vitals_service {
    <<service>>
    +record(actor, patient, data)
    +save_threshold(actor, patient, kind, data)
    +trend_check(values, kind, rule)
  }
  class symptoms_service {
    <<service>>
    +record(actor, patient, data)
    +associations(occurred_at, changes, days)
    +set_association(actor, patient, symptom, data)
  }
  class appointments_service {
    <<service>>
    +create(actor, patient, data)
    +update(actor, patient, appt, data)
    +complete(actor, patient, appt, data)
    +cancel(actor, patient, appt, data)
    +raise_reminder(appt, patient, alerts)
  }
  class summaries_service {
    <<service>>
    +create_snapshot(actor, patient, start, end)
    +create_share(actor, patient, snapshot, hours)
    +revoke_share(actor, patient, link)
    +open_share(token)
  }
  class alert_center_service {
    <<service>>
    +feed(user, patient, status, severity, unread, offset, limit)
    +change(user, patient, alert_id, action)
    +save_preference(user, patient, data)
  }
  class emergency_service {
    <<service>>
    +save_profile(actor, patient, data)
    +add_contact(actor, patient, data)
    +health_card(patient)
    +trigger(actor, patient, data)
    +dispatch_patient(patient_id, sender)
  }
  class checkins_service {
    <<service>>
    +submit_checkin(patient, actor_user_id, response)
    +raise_missed_checkin_alert(patient)
  }
  class tasks_service {
    <<service>>
    +create(actor, patient, data)
    +claim(actor, patient, task)
    +release(actor, patient, task)
    +complete(actor, patient, task)
    +cancel(actor, patient, task)
  }
  class privacy_service {
    <<service>>
    +audit_log(patient_id, kind, offset, limit)
    +create_export(actor, patient, data)
    +erase(actor, patient, data)
  }
  class schedules_service {
    <<service>>
    +regenerate(command)
  }
  class stock_service {
    <<service>>
    +record_refill(patient_id, prescription_item_id, actor_user_id, command)
    +record_consumption(event)
    +balance(stock_id)
    +check_low_stock(stock)
    +estimate_runout(stock)
  }
  class alerts_service {
    <<service>>
    +raise_alert(command)
    +delivery_allowed(delivery)
    +acknowledge(patient_id, alert_id, actor_id)
  }
  class adherence_controller {
    <<controller>>
  }
  adherence_controller ..> adherence_service
  class alerts_controller {
    <<controller>>
  }
  alerts_controller ..> alert_center_service
  class analytics_controller {
    <<controller>>
  }
  analytics_controller ..> analytics_service
  analytics_controller ..> digests_service
  class appointments_controller {
    <<controller>>
  }
  appointments_controller ..> alerts_service
  appointments_controller ..> appointments_service
  class checkins_controller {
    <<controller>>
  }
  checkins_controller ..> checkins_service
  class circle_controller {
    <<controller>>
  }
  circle_controller ..> circle_service
  class doses_controller {
    <<controller>>
  }
  doses_controller ..> schedules_service
  class emergency_controller {
    <<controller>>
  }
  emergency_controller ..> emergency_service
  class medicines_controller {
    <<controller>>
  }
  medicines_controller ..> medicines_service
  class ocr_controller {
    <<controller>>
  }
  ocr_controller ..> ocr_service
  class privacy_controller {
    <<controller>>
  }
  privacy_controller ..> privacy_service
  class risk_controller {
    <<controller>>
  }
  risk_controller ..> risk_service
  class stock_controller {
    <<controller>>
  }
  stock_controller ..> stock_service
  class summaries_controller {
    <<controller>>
  }
  summaries_controller ..> analytics_service
  summaries_controller ..> summaries_service
  class symptoms_controller {
    <<controller>>
  }
  symptoms_controller ..> symptoms_service
  class tasks_controller {
    <<controller>>
  }
  tasks_controller ..> tasks_service
  class vitals_controller {
    <<controller>>
  }
  vitals_controller ..> vitals_service
```

</details>
