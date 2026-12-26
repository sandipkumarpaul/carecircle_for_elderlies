"""CC-19 routes: create, list, edit, claim, release, complete and cancel family tasks (Sandip)."""
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.controllers.dependencies import Actor, current_actor
from app.core.database import get_db
from app.models.identity import utcnow
from app.schemas.contracts import Scope
from app.schemas.tasks import TaskCreate, TaskUpdate
from app.services import tasks as service
from app.services.access import permissions
from app.services.circle import locked_patient

router = APIRouter(prefix='/api/v1/patients/{patient_id}/tasks', tags=['family tasks'])
ACTIONS = {'claim': service.claim, 'release': service.release,
           'complete': service.complete, 'cancel': service.cancel}


def locked(db, actor, patient_id):
    # Lock the patient row first, then authorize: a concurrent revocation cannot slip in between.
    patient = locked_patient(db, patient_id)
    permissions.require(db, actor.user.id, patient.id, Scope.TASKS_WRITE)
    return patient


def view(db, actor, patient, tasks):
    scopes = permissions.context(db, actor.user.id, patient.id)[2]
    return service.views(db, patient, tasks, actor.user, scopes, utcnow())


def saved(db, actor, patient, task):
    result = view(db, actor, patient, [task])[0]
    db.commit()
    return result


@router.get('')
def list_tasks(patient_id: UUID, status: Literal['active', 'open', 'claimed', 'done', 'cancelled'] | None = None,
               offset: int = Query(0, ge=0), limit: int = Query(20, ge=1, le=100),
               actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    permissions.require(db, actor.user.id, patient_id, Scope.TASKS_READ)
    patient = permissions.context(db, actor.user.id, patient_id)[0]
    rows, total = service.list_tasks(db, patient.id, status, offset, limit)
    return dict(items=view(db, actor, patient, rows), total=total, offset=offset, limit=limit)


@router.post('', status_code=201)
def create_task(patient_id: UUID, data: TaskCreate,
                actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    patient = locked(db, actor, patient_id)
    return saved(db, actor, patient, service.create(db, actor.user, patient, data, utcnow()))


@router.patch('/{task_id}')
def edit_task(patient_id: UUID, task_id: UUID, data: TaskUpdate,
              actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    patient = locked(db, actor, patient_id)
    task = service.get_locked(db, patient, task_id)
    return saved(db, actor, patient, service.edit(db, actor.user, patient, task, data, utcnow()))


@router.post('/{task_id}/{action}')
def change_task(patient_id: UUID, task_id: UUID, action: Literal['claim', 'release', 'complete', 'cancel'],
                actor: Actor = Depends(current_actor), db: Session = Depends(get_db)):
    patient = locked(db, actor, patient_id)
    task = service.get_locked(db, patient, task_id)
    return saved(db, actor, patient, ACTIONS[action](db, actor.user, patient, task, utcnow()))
