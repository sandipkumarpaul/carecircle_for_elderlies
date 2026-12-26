"""CC-19 business rules: create, edit, claim, release, complete and cancel family tasks (Sandip).

Every change runs under the patient row lock that the controller takes first, so two people claiming
the same task are handled one after the other and the second one sees that it is already taken.
Callers own the transaction: this module flushes but never commits.
"""
from datetime import timedelta
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import case, func, select, update

from app.models import Alert, AlertRecipient, Delivery, FamilyTask, User
from app.schemas.contracts import RaiseAlertCommand, Scope
from app.services.access import permissions
from app.services.alerts import AlertService
from app.services.circle import audit
from app.services.schedules import local_time_to_utc

ACTIVE = ('open', 'claimed')
FILTERS = {'active': ACTIVE, 'open': ('open',), 'claimed': ('claimed',), 'done': ('done',), 'cancelled': ('cancelled',)}


def due_instant(patient, due_local, now):
    """Convert the patient's local wall-clock time to UTC and refuse a time that has already passed."""
    if due_local is None:
        return None
    due_at = local_time_to_utc(due_local.date(), due_local.time(), ZoneInfo(patient.timezone))
    if due_at <= now - timedelta(minutes=1):
        raise HTTPException(422, 'The due time has already passed')
    return due_at


def get_locked(session, patient, task_id):
    """Load one task of this patient as it is now, not as an earlier read saw it."""
    task = session.scalar(select(FamilyTask).where(FamilyTask.id == str(task_id), FamilyTask.patient_id == patient.id)
                          .with_for_update().execution_options(populate_existing=True))
    if not task:
        raise HTTPException(404, 'Task not found')
    return task


def list_tasks(session, patient_id, status, offset, limit):
    """Tasks for one patient: soonest due first, tasks without a due time last."""
    base = select(FamilyTask).where(FamilyTask.patient_id == str(patient_id))
    if status:
        base = base.where(FamilyTask.status.in_(FILTERS[status]))
    total = session.scalar(select(func.count()).select_from(base.subquery()))
    rows = session.scalars(base.order_by(case((FamilyTask.status.in_(ACTIVE), 0), else_=1),
                                         FamilyTask.due_at.is_(None), FamilyTask.due_at,
                                         FamilyTask.created_at, FamilyTask.id).offset(offset).limit(limit)).all()
    return list(rows), total


def views(session, patient, tasks, actor, scopes, now):
    """API representation, including what this person may do with each task."""
    ids = {t.created_by for t in tasks} | {t.assignee_id for t in tasks if t.assignee_id}
    names = dict(session.execute(select(User.id, User.display_name).where(User.id.in_(ids))).all()) if ids else {}
    can_write, manager = Scope.TASKS_WRITE.value in scopes, Scope.CIRCLE_MANAGE.value in scopes
    result = []
    for t in tasks:
        active = t.status in ACTIVE
        owns_claim = t.status == 'claimed' and (t.assignee_id == actor.id or manager)
        edits = active and (t.created_by == actor.id or manager)
        local = t.due_at.astimezone(ZoneInfo(patient.timezone)) if t.due_at else None
        result.append(dict(
            id=t.id, title=t.title, notes=t.notes, status=t.status, due_at=t.due_at,
            due_local=local.strftime('%Y-%m-%dT%H:%M') if local else None, timezone=patient.timezone,
            overdue=bool(active and t.due_at and t.due_at <= now),
            created_by_name=names.get(t.created_by), assignee_name=names.get(t.assignee_id),
            assigned_to_me=t.assignee_id == actor.id, created_at=t.created_at, claimed_at=t.claimed_at,
            completed_at=t.completed_at, cancelled_at=t.cancelled_at,
            can_claim=can_write and t.status == 'open', can_release=can_write and owns_claim,
            can_complete=can_write and owns_claim, can_edit=can_write and edits, can_cancel=can_write and edits))
    return result


def _is_manager(session, actor, patient):
    return Scope.CIRCLE_MANAGE.value in permissions.context(session, actor.id, patient.id)[2]


def _require_creator(session, actor, patient, task):
    if task.created_by != actor.id and not _is_manager(session, actor, patient):
        raise HTTPException(403, 'Only the person who created this task or a circle manager can change it')


def _require_assignee(session, actor, patient, task):
    if task.status != 'claimed':
        raise HTTPException(409, 'Claim this task first' if task.status == 'open' else 'This task is already closed')
    if task.assignee_id != actor.id and not _is_manager(session, actor, patient):
        raise HTTPException(403, 'Only the person who claimed this task or a circle manager can do this')


def _saved(session, actor, patient, task, action):
    session.flush()
    audit(session, actor, patient, action, task)
    session.flush()
    return task


def create(session, actor, patient, data, now):
    task = FamilyTask(patient_id=patient.id, title=data.title, notes=data.notes or None,
                      due_at=due_instant(patient, data.due_local, now), status='open', created_by=actor.id)
    session.add(task)
    return _saved(session, actor, patient, task, 'task.created')


def edit(session, actor, patient, task, data, now):
    _require_creator(session, actor, patient, task)
    if task.status not in ACTIVE:
        raise HTTPException(409, 'This task is already closed')
    if 'title' in data.model_fields_set:
        task.title = data.title
    if 'notes' in data.model_fields_set:
        task.notes = data.notes or None
    if 'due_local' in data.model_fields_set:
        current = task.due_at.astimezone(ZoneInfo(patient.timezone)).replace(tzinfo=None) if task.due_at else None
        if data.due_local != current:  # an unchanged overdue time may be kept while fixing the title
            task.due_at = due_instant(patient, data.due_local, now)
            close_due_alerts(session, actor, task, now)
    return _saved(session, actor, patient, task, 'task.updated')


def claim(session, actor, patient, task, now):
    """The first claim wins; every later one gets 409, including a repeat by the same person."""
    if task.status != 'open':
        raise HTTPException(409, 'Someone has already claimed this task' if task.status == 'claimed'
                            else 'This task is already closed')
    task.status, task.assignee_id, task.claimed_at = 'claimed', actor.id, now
    return _saved(session, actor, patient, task, 'task.claimed')


def release(session, actor, patient, task, now):
    _require_assignee(session, actor, patient, task)
    task.status, task.assignee_id, task.claimed_at = 'open', None, None
    return _saved(session, actor, patient, task, 'task.released')


def complete(session, actor, patient, task, now):
    _require_assignee(session, actor, patient, task)
    task.status, task.completed_at = 'done', now
    close_due_alerts(session, actor, task, now)
    return _saved(session, actor, patient, task, 'task.completed')


def cancel(session, actor, patient, task, now):
    _require_creator(session, actor, patient, task)
    if task.status not in ACTIVE:
        raise HTTPException(409, 'This task is already closed')
    task.status, task.assignee_id, task.claimed_at, task.cancelled_at = 'cancelled', None, None, now
    close_due_alerts(session, actor, task, now)
    return _saved(session, actor, patient, task, 'task.cancelled')


# ---------------------------------------------------------------- due alerts (CC-18 integration)

def close_due_alerts(session, actor, task, now):
    """The task is finished or rescheduled, so its earlier "task due" alert no longer needs anyone."""
    alerts = session.scalars(select(Alert).where(Alert.patient_id == task.patient_id, Alert.type == 'task_due',
                                                 Alert.source_id == task.id, Alert.status != 'resolved')).all()
    for alert in alerts:
        alert.status, alert.resolved_by, alert.resolved_at = 'resolved', actor.id, now
        session.execute(update(Delivery).where(Delivery.status == 'pending', Delivery.alert_recipient_id.in_(
            select(AlertRecipient.id).where(AlertRecipient.alert_id == alert.id))).values(status='cancelled'))


def patients_with_due_tasks(session, now):
    return list(session.scalars(select(FamilyTask.patient_id).distinct().where(
        FamilyTask.status.in_(ACTIVE), FamilyTask.due_at <= now).order_by(FamilyTask.patient_id)))


def raise_due_alerts(session, patient, now):
    """Raise one alert per task and due time. Caller holds the patient lock. Returns how many are new."""
    created = 0
    for task in session.scalars(select(FamilyTask).where(FamilyTask.patient_id == patient.id,
            FamilyTask.status.in_(ACTIVE), FamilyTask.due_at <= now)).all():
        key = f'task_due:{task.id}:{int(task.due_at.timestamp())}'
        if session.scalar(select(Alert.id).where(Alert.patient_id == patient.id, Alert.dedupe_key == key)):
            continue
        AlertService().raise_alert(session, RaiseAlertCommand(
            patient_id=UUID(patient.id), type='task_due', severity='warning', source_type='task',
            source_id=UUID(task.id), dedupe_key=key), now)
        created += 1
    return created
