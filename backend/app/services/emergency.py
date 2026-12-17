"""CC-16 business rules: health card, emergency contacts, SOS and contact escalation (Sandip).

An SOS records a minimal health snapshot, raises one critical alert for the care circle and
schedules an email to each consented emergency contact for when the escalation delay ends.
Acknowledging or resolving the alert cancels the contact emails. CareCircle never contacts
ambulance or emergency services. Callers own the transaction: this module flushes, never commits.
"""
from datetime import timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, select, update

from app.models import Alert, AlertRecipient, Delivery, User
from app.models.emergency import EmergencyContact, EmergencyProfile, SosContactEmail, SosEvent
from app.models.vitals import Vital
from app.schemas.contracts import RaiseAlertCommand
from app.schemas.emergency import DEFAULT_ESCALATION_MINUTES, MAX_CONTACTS
from app.services.alerts import AlertService
from app.services.circle import audit
from app.services.medicines import active_items

NO_DISPATCH = ('CareCircle alerts the care circle and emails emergency contacts only. It does not '
               'contact an ambulance, the police or any emergency service. In immediate danger, call 999.')
RETRY_MINUTES = (1, 5, 15)  # contract: retries after 1/5/15 minutes, then visibly failed


# ---------------------------------------------------------------- emergency profile and contacts

def profile(session, patient_id):
    return session.scalar(select(EmergencyProfile).where(EmergencyProfile.patient_id == str(patient_id)))


def profile_view(row):
    return dict(blood_group=row.blood_group if row else None, conditions=row.conditions if row else None,
                share_card_with_contacts=row.share_card_with_contacts if row else False,
                escalation_minutes=row.escalation_minutes if row else DEFAULT_ESCALATION_MINUTES)


def save_profile(session, actor, patient, data):
    row = profile(session, patient.id)
    if row is None:
        row = EmergencyProfile(patient_id=patient.id, updated_by=actor.id)
        session.add(row)
    for key, value in data.model_dump().items():
        setattr(row, key, value)
    row.updated_by = actor.id
    session.flush()
    audit(session, actor, patient, 'emergency_profile.saved', row)
    session.flush()
    return profile_view(row)


def active_contacts(session, patient_id):
    return list(session.scalars(select(EmergencyContact).where(
        EmergencyContact.patient_id == str(patient_id), EmergencyContact.removed_at.is_(None))
        .order_by(EmergencyContact.created_at, EmergencyContact.id)))


def contact_view(row, show_email):
    return dict(id=row.id, name=row.name, relationship=row.relationship,
                email=row.email if show_email else None, consent_confirmed_at=row.consent_confirmed_at)


def add_contact(session, actor, patient, data, now):
    contacts = active_contacts(session, patient.id)
    email = str(data.email).lower()
    if any(c.email == email for c in contacts):
        raise HTTPException(409, 'This emergency contact is already saved')
    if len(contacts) >= MAX_CONTACTS:
        raise HTTPException(409, f'Remove a contact first; at most {MAX_CONTACTS} emergency contacts are allowed')
    row = EmergencyContact(patient_id=patient.id, name=data.name, email=email, relationship=data.relationship,
                           consent_confirmed_at=now, added_by=actor.id)
    session.add(row)
    session.flush()
    audit(session, actor, patient, 'emergency_contact.added', row)
    session.flush()
    return row


def remove_contact(session, actor, patient, contact_id, now):
    row = session.scalar(select(EmergencyContact).where(EmergencyContact.id == str(contact_id),
        EmergencyContact.patient_id == patient.id, EmergencyContact.removed_at.is_(None)))
    if not row:
        raise HTTPException(404, 'Emergency contact not found')
    row.removed_at = now
    # A removed contact must not receive an email that was already scheduled.
    session.execute(update(SosContactEmail).where(SosContactEmail.contact_id == row.id,
        SosContactEmail.status == 'pending').values(status='cancelled'))
    audit(session, actor, patient, 'emergency_contact.removed', row)
    session.flush()


# ---------------------------------------------------------------- health card

def health_card(session, patient, now):
    """The minimal emergency health card, built from the patient's current records."""
    row = profile(session, patient.id)
    medicines = []
    for item, medicine, _ in sorted(active_items(session, patient.id, now),
                                    key=lambda r: (r[1].brand_name.lower(), r[0].id)):
        medicines.append(dict(name=f'{medicine.brand_name} ({medicine.generic_name}) {medicine.strength}',
                              dose=f'{item.quantity_per_dose.normalize():f} {item.unit}',
                              times=item.times_local if item.schedule_kind == 'fixed_times' else ['as needed']))
    latest = session.execute(select(Vital.kind, func.max(Vital.observed_at)).where(
        Vital.patient_id == patient.id).group_by(Vital.kind)).all()
    vitals = []
    for kind, observed in sorted(latest):
        vital = session.scalar(select(Vital).where(Vital.patient_id == patient.id, Vital.kind == kind,
                                                   Vital.observed_at == observed))
        vitals.append(dict(kind=kind, value=str(vital.value), unit=vital.unit, observed_at=vital.observed_at.isoformat(),
                           secondary_value=str(vital.secondary_value) if vital.secondary_value is not None else None))
    return dict(patient_name=patient.display_name, timezone=patient.timezone,
                allergies=list(patient.allergies or []), blood_group=row.blood_group if row else None,
                conditions=row.conditions if row else None, medicines=medicines, vitals=vitals,
                generated_at=now.isoformat())


def card_for_viewer(card, scopes):
    """Hide medicine/allergy and vital sections from members without those read scopes."""
    shown = dict(card)
    shown['allergies'] = card['allergies'] if 'medicines:read' in scopes else None
    shown['medicines'] = card['medicines'] if 'medicines:read' in scopes else None
    shown['vitals'] = card['vitals'] if 'vitals:read' in scopes else None
    return shown


# ---------------------------------------------------------------- SOS

def trigger(session, actor, patient, data, now):
    """Record one SOS. A retried press with the same client_key returns the first event."""
    existing = session.scalar(select(SosEvent).where(SosEvent.patient_id == patient.id,
                                                     SosEvent.client_key == str(data.client_key)))
    if existing:
        return existing, False
    event = SosEvent(patient_id=patient.id, triggered_by=actor.id, triggered_at=now, client_key=str(data.client_key),
                     health_snapshot=health_card(session, patient, now), location_consent=data.share_location,
                     latitude=data.latitude if data.share_location else None,
                     longitude=data.longitude if data.share_location else None,
                     accuracy_m=data.accuracy_m if data.share_location else None)
    session.add(event)
    session.flush()
    alert_id = AlertService().raise_alert(session, RaiseAlertCommand(
        patient_id=UUID(patient.id), type='sos', severity='critical', source_type='sos_event',
        source_id=UUID(event.id), dedupe_key=f'sos:{event.id}'), now)
    event.alert_id = str(alert_id)
    # Every circle recipient also gets an email delivery. It is critical, so quiet hours do not defer it.
    for recipient in session.scalars(select(AlertRecipient).where(AlertRecipient.alert_id == event.alert_id)):
        session.add(Delivery(patient_id=patient.id, alert_recipient_id=recipient.id, recipient_user_id=recipient.user_id,
                             channel='email', template_key='sos', due_at=now,
                             dedupe_key=f'{event.alert_id}:{recipient.user_id}:email'))
    delay = timedelta(minutes=(profile(session, patient.id) or EmergencyProfile(
        escalation_minutes=DEFAULT_ESCALATION_MINUTES)).escalation_minutes)
    for contact in active_contacts(session, patient.id):
        session.add(SosContactEmail(patient_id=patient.id, sos_event_id=event.id, contact_id=contact.id,
                                    email=contact.email, due_at=now + delay))
    session.flush()
    audit(session, actor, patient, 'sos.triggered', event)
    session.flush()
    return event, True


def cancel_contact_emails(session, alert):
    """Acknowledged or resolved SOS: stop every contact email that has not been sent yet."""
    session.execute(update(SosContactEmail).where(
        SosContactEmail.sos_event_id.in_(select(SosEvent.id).where(SosEvent.alert_id == alert.id)),
        SosContactEmail.status == 'pending').values(status='cancelled'))


def history(session, patient_id, offset, limit):
    base = select(SosEvent).where(SosEvent.patient_id == str(patient_id))
    total = session.scalar(select(func.count()).select_from(base.subquery()))
    rows = list(session.scalars(base.order_by(SosEvent.triggered_at.desc(), SosEvent.id).offset(offset).limit(limit)))
    return rows, total


def event_view(session, event, scopes):
    alert = session.get(Alert, event.alert_id) if event.alert_id else None
    by = session.get(User, event.triggered_by)
    emails = session.execute(select(SosContactEmail, EmergencyContact).join(
        EmergencyContact, EmergencyContact.id == SosContactEmail.contact_id).where(
        SosContactEmail.sos_event_id == event.id).order_by(EmergencyContact.created_at, EmergencyContact.id)).all()
    location = None
    if event.location_consent and 'location:read' in scopes:
        location = dict(latitude=float(event.latitude), longitude=float(event.longitude), accuracy_m=event.accuracy_m)
    return dict(id=event.id, triggered_at=event.triggered_at, triggered_by_name=by.display_name if by else None,
                alert_id=event.alert_id, status=alert.status if alert else 'open',
                acknowledged_at=alert.acknowledged_at if alert else None, resolved_at=alert.resolved_at if alert else None,
                location_shared=event.location_consent, location=location,
                health_snapshot=card_for_viewer(event.health_snapshot, scopes),
                contact_emails=[dict(contact_name=contact.name, status=row.status, due_at=row.due_at,
                                     sent_at=row.sent_at) for row, contact in emails],
                notice=NO_DISPATCH)


# ---------------------------------------------------------------- dispatch (operator command)

def _local(moment, zone):
    return moment.astimezone(ZoneInfo(zone)).strftime('%d %b %Y %H:%M') + f' ({zone})'


def contact_message(session, row, now):
    event = session.get(SosEvent, row.sos_event_id)
    card = event.health_snapshot
    lines = [f'{card["patient_name"]} pressed the SOS button in CareCircle at {_local(event.triggered_at, card["timezone"])}.',
             'Nobody in their care circle has acknowledged it yet, so you are being contacted as their emergency contact.',
             'Please try to reach them directly now.', '', NO_DISPATCH]
    if event.location_consent:
        lines += ['', f'Shared location: https://www.openstreetmap.org/?mlat={event.latitude}&mlon={event.longitude}'
                      f'#map=17/{event.latitude}/{event.longitude}'
                      + (f' (accuracy about {event.accuracy_m} m)' if event.accuracy_m is not None else '')]
    shared = profile(session, event.patient_id)
    if shared and shared.share_card_with_contacts:
        lines += ['', 'Health card at the time of the SOS (shared with the patient\'s consent):',
                  f'Blood group: {card["blood_group"] or "not recorded"}',
                  f'Allergies: {", ".join(card["allergies"]) or "none recorded"}',
                  f'Conditions: {card["conditions"] or "none recorded"}']
        lines += [f'Medicine: {m["name"]}, {m["dose"]} at {", ".join(m["times"])}' for m in card['medicines']]
    return 'CareCircle emergency SOS', '\n'.join(lines)


def circle_message():
    return ('CareCircle emergency SOS alert',
            'An SOS was raised for a person in your care circle. Sign in to CareCircle to see the details '
            'and acknowledge it.\n\n' + NO_DISPATCH)


def dispatch_patient(session, patient_id, now, sender):
    """Send due SOS emails for one patient. Caller holds the patient lock and commits.

    Email is at-least-once: a crash after the mail server accepts a message can resend it.
    """
    sent = 0
    for delivery in session.scalars(select(Delivery).where(Delivery.patient_id == patient_id,
            Delivery.channel == 'email', Delivery.template_key == 'sos', Delivery.status == 'pending',
            Delivery.due_at <= now)).all():
        if AlertService().delivery_allowed(session, delivery, now):
            user = session.get(User, delivery.recipient_user_id)
            try:
                sender.send(user.email_normalized, *circle_message())
            except Exception:  # stays pending; the next pass tries again (in-app alert is unaffected)
                continue
            delivery.status = 'sent'
            sent += 1
    for row in session.scalars(select(SosContactEmail).where(SosContactEmail.patient_id == patient_id,
            SosContactEmail.status == 'pending', SosContactEmail.due_at <= now)).all():
        event = session.get(SosEvent, row.sos_event_id)
        alert = session.get(Alert, event.alert_id)
        session.refresh(alert)
        contact = session.get(EmergencyContact, row.contact_id)
        if alert.status != 'open' or contact.removed_at is not None:
            row.status = 'cancelled'
            continue
        try:
            sender.send(row.email, *contact_message(session, row, now))
        except Exception as exc:  # the mail server refused or was unreachable
            row.attempts += 1
            row.last_error = type(exc).__name__[:200]
            if row.attempts > len(RETRY_MINUTES):
                row.status = 'failed'
            else:
                row.due_at = now + timedelta(minutes=RETRY_MINUTES[row.attempts - 1])
            continue
        row.attempts += 1
        row.status, row.sent_at = 'sent', now
        sent += 1
    session.flush()
    return sent


def patients_with_due_work(session, now):
    contacts = select(SosContactEmail.patient_id).where(SosContactEmail.status == 'pending', SosContactEmail.due_at <= now)
    circle = select(Delivery.patient_id).where(Delivery.channel == 'email', Delivery.template_key == 'sos',
                                               Delivery.status == 'pending', Delivery.due_at <= now)
    return sorted(set(session.scalars(contacts)) | set(session.scalars(circle)))
