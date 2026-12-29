
"""Medicine refill, stock consumption, and run-out calculations."""

from datetime import timedelta, timezone
from decimal import Decimal, ROUND_CEILING
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.stock import MedicineStock, StockTransaction
from app.models.medicines import PrescriptionItem
from app.models.identity import AuditEvent
from app.schemas.contracts import RaiseAlertCommand
from app.schemas.stock import RefillInput
from app.services.alerts import AlertService


class StockService:

    def balance(self, session: Session, stock_id: str) -> Decimal:
        """Calculate refill quantity minus consumed quantity."""

        refill_total = session.scalar(
            select(
                func.coalesce(
                    func.sum(StockTransaction.quantity),
                    0,
                )
            ).where(
                StockTransaction.stock_id == stock_id,
                StockTransaction.transaction_type == "refill",
            )
        )

        consumed_total = session.scalar(
            select(
                func.coalesce(
                    func.sum(StockTransaction.quantity),
                    0,
                )
            ).where(
                StockTransaction.stock_id == stock_id,
                StockTransaction.transaction_type == "consumption",
            )
        )

        return (
            Decimal(str(refill_total))
            - Decimal(str(consumed_total))
        )

    def record_refill(
        self,
        session: Session,
        patient_id: str,
        prescription_item_id: str,
        actor_user_id: str,
        command: RefillInput,
        now,
    ) -> UUID:
        """Record a medicine refill without allowing duplicate requests."""

        now = now.astimezone(timezone.utc)

        item = session.scalar(
            select(PrescriptionItem).where(
                PrescriptionItem.id == str(prescription_item_id),
                PrescriptionItem.patient_id == str(patient_id),
            )
        )

        if not item:
            raise HTTPException(
                status_code=404,
                detail="Prescription item not found",
            )

        # Check whether this refill request was already processed.
        previous = session.scalar(
            select(StockTransaction).where(
                StockTransaction.idempotency_key
                == str(command.idempotency_key)
            )
        )

        if previous:
            previous_stock = session.get(
                MedicineStock,
                previous.stock_id,
            )

            if (
                previous.patient_id != str(patient_id)
                or previous.transaction_type != "refill"
                or previous.quantity != command.quantity
                or previous.actor_user_id != str(actor_user_id)
                or not previous_stock
                or previous_stock.prescription_item_id
                != str(prescription_item_id)
            ):
                raise HTTPException(
                    status_code=409,
                    detail="Idempotency key was used for another refill",
                )

            return UUID(previous.id)

        # Find existing stock record.
        stock = session.scalar(
            select(MedicineStock)
            .where(
                MedicineStock.prescription_item_id == item.id
            )
            .with_for_update()
        )

        # Create a stock record if this is the first refill.
        if not stock:
            stock = MedicineStock(
                patient_id=str(patient_id),
                prescription_item_id=item.id,
                low_stock_threshold=(
                    command.low_stock_threshold
                    if command.low_stock_threshold is not None
                    else Decimal("0")
                ),
            )

            session.add(stock)
            session.flush()

        elif command.low_stock_threshold is not None:
            stock.low_stock_threshold = (
                command.low_stock_threshold
            )

        # Record the refill transaction.
        transaction = StockTransaction(
            patient_id=str(patient_id),
            stock_id=stock.id,
            transaction_type="refill",
            quantity=command.quantity,
            dose_event_id=None,
            actor_user_id=str(actor_user_id),
            idempotency_key=str(command.idempotency_key),
            recorded_at=now,
            note=command.note,
        )

        session.add(transaction)

        # Record the refill in the audit history.
        session.add(
            AuditEvent(
                patient_id=str(patient_id),
                actor_user_id=str(actor_user_id),
                action="medicine.stock_refilled",
                resource_type="medicine_stocks",
                resource_id=stock.id,
                occurred_at=now,
            )
        )

        session.flush()

        # Check whether the remaining stock is low.
        self.check_low_stock(
            session,
            stock,
            now,
        )

        return UUID(transaction.id)

    def record_consumption(
        self,
        session: Session,
        event,
        now,
    ):
        """Record medicine consumption for a confirmed Taken dose."""

        stock = session.scalar(
            select(MedicineStock)
            .where(
                MedicineStock.prescription_item_id
                == event.prescription_item_id
            )
            .with_for_update()
        )

        # Do not deduct stock if tracking has not started.
        if not stock:
            return None

        # Ensure the stock record belongs to the same patient.
        if stock.patient_id != event.patient_id:
            raise HTTPException(
                status_code=409,
                detail="Stock record does not match dose patient",
            )

        # Prevent duplicate consumption for the same dose.
        previous = session.scalar(
            select(StockTransaction).where(
                StockTransaction.dose_event_id == event.id
            )
        )

        if previous:
            return UUID(previous.id)

        now = now.astimezone(timezone.utc)

        transaction = StockTransaction(
            patient_id=event.patient_id,
            stock_id=stock.id,
            transaction_type="consumption",
            quantity=event.quantity,
            dose_event_id=event.id,
            actor_user_id=None,
            idempotency_key=None,
            recorded_at=now,
            note="Automatic consumption from a confirmed dose",
        )

        session.add(transaction)

        # Record the consumption in the audit history.
        session.add(
            AuditEvent(
                patient_id=event.patient_id,
                actor_user_id=None,
                action="medicine.stock_consumed",
                resource_type="medicine_stocks",
                resource_id=stock.id,
                occurred_at=now,
            )
        )

        session.flush()

        # Check whether consumption caused low stock.
        self.check_low_stock(
            session,
            stock,
            now,
        )

        return UUID(transaction.id)

    def check_low_stock(
        self,
        session: Session,
        stock: MedicineStock,
        now,
    ):
        """Create an alert when available stock reaches its threshold."""

        current_balance = self.balance(
            session,
            stock.id,
        )

        if current_balance > stock.low_stock_threshold:
            return None

        alert_service = AlertService()

        return alert_service.raise_alert(
            session,
            RaiseAlertCommand(
                patient_id=UUID(stock.patient_id),
                type="low_stock",
                severity="warning",
                source_type="stock",
                source_id=UUID(stock.id),
                dedupe_key=(
                    f"low_stock:{stock.id}:"
                    f"{now.astimezone(timezone.utc).date().isoformat()}"
                ),
            ),
            now.astimezone(timezone.utc),
        )

    def estimate_runout(
        self,
        session: Session,
        stock: MedicineStock,
        now,
    ):
        """Estimate when scheduled medicine stock will run out."""

        item = session.get(
            PrescriptionItem,
            stock.prescription_item_id,
        )

        if not item:
            return None

        # PRN medicines do not have a predictable daily usage.
        if item.schedule_kind == "as_needed":
            return None

        doses_per_day = len(item.times_local)

        if doses_per_day == 0:
            return None

        daily_usage = (
            Decimal(str(item.quantity_per_dose))
            * doses_per_day
        )

        if daily_usage <= 0:
            return None

        current_balance = self.balance(
            session,
            stock.id,
        )

        local_today = now.astimezone(
            ZoneInfo(item.timezone)
        ).date()

        if current_balance <= 0:
            return local_today

        days_remaining = int(
            (current_balance / daily_usage).to_integral_value(
                rounding=ROUND_CEILING
            )
        )

        return local_today + timedelta(
            days=days_remaining
        )


stock_service = StockService()
