"""API endpoints for medicine refill and stock tracking."""

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.controllers.dependencies import Actor, current_actor
from app.core.database import get_db
from app.models.identity import utcnow
from app.models.medicines import Medicine, PrescriptionItem
from app.models.stock import MedicineStock, StockTransaction
from app.schemas.contracts import Scope
from app.schemas.stock import RefillInput
from app.services.access import permissions
from app.services.circle import locked_patient
from app.services.stock import stock_service


router = APIRouter(prefix="/api/v1", tags=["stock"])


def patient_access(db, actor, patient_id, write=False):
    """Check whether the current user can access this patient's stock."""

    patient = locked_patient(db, str(patient_id))

    required_scope = (
        Scope.MEDICINES_WRITE if write else Scope.MEDICINES_READ
    )

    permissions.require(
        db,
        actor.user.id,
        patient.id,
        required_scope,
    )

    return patient


@router.get("/patients/{patient_id}/stock")
def list_stock(
    patient_id: UUID,
    actor: Actor = Depends(current_actor),
    db: Session = Depends(get_db),
):
    """Return stock balances for a patient's prescribed medicines."""

    patient = patient_access(db, actor, patient_id)
    now = utcnow()

    rows = db.execute(
        select(MedicineStock, PrescriptionItem, Medicine)
        .join(
            PrescriptionItem,
            PrescriptionItem.id == MedicineStock.prescription_item_id,
        )
        .join(
            Medicine,
            Medicine.id == PrescriptionItem.medicine_id,
        )
        .where(MedicineStock.patient_id == patient.id)
        .order_by(Medicine.brand_name, MedicineStock.id)
    ).all()

    items = []

    for stock, prescription_item, medicine in rows:
        balance = stock_service.balance(db, stock.id)
        runout_date = stock_service.estimate_runout(
            db,
            stock,
            now,
        )

        items.append({
            "stock_id": stock.id,
            "prescription_item_id": prescription_item.id,
            "medicine": {
                "brand_name": medicine.brand_name,
                "generic_name": medicine.generic_name,
                "strength": medicine.strength,
            },
            "quantity_per_dose": str(
                prescription_item.quantity_per_dose
            ),
            "unit": prescription_item.unit,
            "available_quantity": str(balance),
            "low_stock_threshold": str(
                stock.low_stock_threshold
            ),
            "is_low_stock": (
                balance <= stock.low_stock_threshold
            ),
            "estimated_runout_date": (
                runout_date.isoformat() if runout_date else None
            ),
            "schedule_kind": prescription_item.schedule_kind,
        })

    return {"items": items}


@router.post(
    "/patients/{patient_id}/stock/{prescription_item_id}/refills"
)
def record_refill(
    patient_id: UUID,
    prescription_item_id: UUID,
    data: RefillInput,
    actor: Actor = Depends(current_actor),
    db: Session = Depends(get_db),
):
    """Record a new medicine refill."""

    patient = patient_access(
        db,
        actor,
        patient_id,
        write=True,
    )

    transaction_id = stock_service.record_refill(
        db,
        str(patient.id),
        str(prescription_item_id),
        str(actor.user.id),
        data,
        utcnow(),
    )

    db.commit()

    return {
        "transaction_id": str(transaction_id),
        "prescription_item_id": str(prescription_item_id),
        "quantity_added": str(data.quantity),
        "message": "Medicine refill recorded successfully",
    }


@router.get(
    "/patients/{patient_id}/stock/{prescription_item_id}/transactions"
)
def stock_history(
    patient_id: UUID,
    prescription_item_id: UUID,
    actor: Actor = Depends(current_actor),
    db: Session = Depends(get_db),
):
    """Return the refill and consumption history of a medicine."""

    patient = patient_access(db, actor, patient_id)

    stock = db.scalar(
        select(MedicineStock).where(
            MedicineStock.patient_id == patient.id,
            MedicineStock.prescription_item_id
            == str(prescription_item_id),
        )
    )

    if not stock:
        raise HTTPException(
            status_code=404,
            detail="Stock record not found",
        )

    transactions = db.scalars(
        select(StockTransaction)
        .where(StockTransaction.stock_id == stock.id)
        .order_by(
            StockTransaction.recorded_at.desc(),
            StockTransaction.id,
        )
    ).all()

    return {
        "items": [
            {
                "id": transaction.id,
                "transaction_type": transaction.transaction_type,
                "quantity": str(transaction.quantity),
                "dose_event_id": transaction.dose_event_id,
                "recorded_at": transaction.recorded_at.isoformat(),
                "note": transaction.note,
            }
            for transaction in transactions
        ]
    }