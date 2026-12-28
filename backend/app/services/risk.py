"""CC-09 adherence risk: score upcoming doses from past-only features and raise one earlier flag for high scores"""
from datetime import datetime, timedelta
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import and_, select

from app.ml import features, model as ml
from app.models import AdherenceRecord, DoseEvent, Patient, RiskPrediction
from app.models.medicines import Medicine, PrescriptionItem
from app.schemas.contracts import RaiseAlertCommand
from app.services.alerts import AlertService

LOOKAHEAD = timedelta(minutes=60)
FLAG_BEFORE = timedelta(minutes=15)
alert_service = AlertService()


def status(artifact=None) -> dict:
    """What the screen shows about the model"""
    artifact = artifact if artifact is not None else ml.load()
    if not artifact:
        return dict(available=False, message='Risk prediction is unavailable: no trained model is installed. '
                                            'Normal dose reminders are not affected.')
    test = artifact['evaluation']['test']
    return dict(available=True, version=artifact['version'], synthetic=artifact['synthetic'],
                trained_on=artifact['trained_on'], disclaimer=artifact['disclaimer'], threshold=artifact['threshold'],
                label=artifact['label'], seed=artifact['config']['seed'],
                evaluation=dict(split='time-based: trained on earlier doses, scored on later ones',
                                test_examples=test['examples'], auc=test['auc'], brier=test['brier'],
                                baseline_brier=test['baseline_brier']))


def past_doses(session, patient_id: str, cutoff: datetime) -> list[features.PastDose]:
    """Matured fixed-time doses of the last window, each with the 'taken' answer only if recorded by the cutoff"""
    start = cutoff - timedelta(days=features.WINDOW_DAYS)
    rows = session.execute(
        select(DoseEvent.scheduled_at, DoseEvent.grace_until, AdherenceRecord.occurred_at)
        .join(PrescriptionItem, PrescriptionItem.id == DoseEvent.prescription_item_id)
        .outerjoin(AdherenceRecord, and_(AdherenceRecord.dose_event_id == DoseEvent.id, AdherenceRecord.action == 'taken',
                                         AdherenceRecord.occurred_at <= cutoff))
        .where(DoseEvent.patient_id == patient_id, DoseEvent.status != 'cancelled',
               PrescriptionItem.schedule_kind == 'fixed_times', DoseEvent.scheduled_at >= start,
               DoseEvent.grace_until <= cutoff)).all()
    best: dict = {}
    for scheduled_at, grace_until, answered in rows:
        key = (scheduled_at, grace_until)
        if key not in best or (answered is not None and (best[key] is None or answered < best[key])):
            best[key] = answered
    return [features.PastDose(s, g, a) for (s, g), a in best.items()]


def upcoming(session, patient_id: str, now: datetime):
    return session.scalars(
        select(DoseEvent).join(PrescriptionItem, PrescriptionItem.id == DoseEvent.prescription_item_id)
        .where(DoseEvent.patient_id == patient_id, DoseEvent.status == 'pending', PrescriptionItem.schedule_kind == 'fixed_times',
               DoseEvent.scheduled_at > now, DoseEvent.scheduled_at <= now + LOOKAHEAD)
        .order_by(DoseEvent.scheduled_at, DoseEvent.id)).all()


def patients_with_upcoming(session, now: datetime):
    return session.scalars(select(DoseEvent.patient_id).distinct().where(
        DoseEvent.status == 'pending', DoseEvent.scheduled_at > now, DoseEvent.scheduled_at <= now + LOOKAHEAD)
        .order_by(DoseEvent.patient_id)).all()


def run_for_patient(session, patient: Patient, now: datetime, artifact=None) -> dict:
    """Score upcoming doses that have no score yet, then raise the earlier flag where it is time"""
    artifact = artifact if artifact is not None else ml.load()
    if not artifact:
        return dict(predicted=0, flagged=0, available=False)
    zone, predicted, flagged = ZoneInfo(patient.timezone), 0, 0
    past = None
    for dose in upcoming(session, patient.id, now):
        row = session.scalar(select(RiskPrediction).where(RiskPrediction.dose_event_id == dose.id,
                                                          RiskPrediction.model_version == artifact['version']))
        if row is None:
            past = past if past is not None else past_doses(session, patient.id, now)
            values = features.compute(past, dose.scheduled_at, zone, now)
            if values is None:
                continue
            row = RiskPrediction(patient_id=patient.id, dose_event_id=dose.id, model_version=artifact['version'],
                                 score=Decimal(str(ml.score(artifact, values))), predicted_at=now, inputs_cutoff_at=now,
                                 inputs={k: round(v, 4) for k, v in values.items()})
            session.add(row)
            session.flush()
            predicted += 1
        if (row.flagged_at is None and row.score >= Decimal(str(artifact['threshold']))
                and dose.scheduled_at - FLAG_BEFORE <= now < dose.scheduled_at):
            alert_service.raise_alert(session, RaiseAlertCommand(
                patient_id=UUID(patient.id), type='adherence_risk', severity='info', source_type='risk_prediction',
                source_id=UUID(row.id), dedupe_key=f'adherence-risk:{dose.id}'), now)
            row.flagged_at = now
            flagged += 1
    session.flush()
    return dict(predicted=predicted, flagged=flagged, available=True)


def upcoming_view(session, patient: Patient, now: datetime, with_medicines: bool) -> list[dict]:
    """Stored scores for doses that are still pending (due soon or inside the grace window)"""
    rows = session.execute(
        select(RiskPrediction, DoseEvent, Medicine)
        .join(DoseEvent, DoseEvent.id == RiskPrediction.dose_event_id)
        .join(PrescriptionItem, PrescriptionItem.id == DoseEvent.prescription_item_id)
        .join(Medicine, Medicine.id == PrescriptionItem.medicine_id)
        .where(RiskPrediction.patient_id == patient.id, DoseEvent.status == 'pending', DoseEvent.grace_until > now)
        .order_by(DoseEvent.scheduled_at, DoseEvent.id).limit(50)).all()
    return [dict(dose_event_id=d.id, scheduled_at=d.scheduled_at, medicine_name=m.brand_name if with_medicines else None,
                 score=str(p.score), model_version=p.model_version, predicted_at=p.predicted_at,
                 inputs_cutoff_at=p.inputs_cutoff_at, high_risk=p.flagged_at is not None or float(p.score) >= ml.THRESHOLD,
                 flagged_at=p.flagged_at) for p, d, m in rows]
