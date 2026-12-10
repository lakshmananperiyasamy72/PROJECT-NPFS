"""Budget service: locks, unlocks, and deducts department budget allocations atomically."""
from collections import defaultdict
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, func

from app.models.budget import BudgetMaster
from app.models.purchase_request import PurchaseRequest, PurchaseRequestItem


class BudgetService:
    def __init__(self, db: AsyncSession):
        """Initialize BudgetService with database session."""
        self.db = db

    async def lock_amount(self, pr: PurchaseRequest) -> None:
        """Lock budget allocation for purchase request items. Avoids N+1 queries and applies atomic increments."""
        result = await self.db.execute(
            select(PurchaseRequestItem).where(
                PurchaseRequestItem.purchase_request_id == pr.id
            )
        )
        items = result.scalars().all()
        if not items:
            return

        # Aggregate estimated totals by budget master file ID.
        # Budget files are sanctioned with amounts covering all taxes; use pre-GST estimated_total directly.
        deltas = defaultdict(float)
        for item in items:
            if item.budget_file_id is not None:
                deltas[item.budget_file_id] += item.estimated_total

        # Apply atomic updates to master balances to prevent concurrent lost updates
        for budget_file_id, delta in deltas.items():
            await self.db.execute(
                update(BudgetMaster)
                .where(BudgetMaster.id == budget_file_id)
                .values(committed_amount=BudgetMaster.committed_amount + delta)
                .execution_options(synchronize_session=False)
            )
        await self.db.flush()

    async def unlock_amount(self, pr: PurchaseRequest) -> None:
        """Unlock budget allocation if purchase request is rejected or cancelled. Deletion-safe, atomic decrement."""
        result = await self.db.execute(
            select(PurchaseRequestItem).where(
                PurchaseRequestItem.purchase_request_id == pr.id
            )
        )
        items = result.scalars().all()
        if not items:
            return

        deltas = defaultdict(float)
        for item in items:
            if item.budget_file_id is not None:
                deltas[item.budget_file_id] += item.estimated_total

        # Apply atomic decrement bounded to never fall below 0
        for budget_file_id, delta in deltas.items():
            await self.db.execute(
                update(BudgetMaster)
                .where(BudgetMaster.id == budget_file_id)
                .values(committed_amount=func.greatest(0.0, BudgetMaster.committed_amount - delta))
                .execution_options(synchronize_session=False)
            )
        await self.db.flush()

    async def reverse_deducted_amount(self, pr: PurchaseRequest) -> None:
        """Reverse a PO deduction exactly once after an approved cancellation.

        The caller must perform the immutable cancellation-event guard. This
        method only changes utilized balance and never releases more than the
        recorded utilized amount.
        """
        result = await self.db.execute(
            select(PurchaseRequestItem).where(PurchaseRequestItem.purchase_request_id == pr.id)
        )
        items = result.scalars().all()
        deltas = defaultdict(float)
        for item in items:
            if item.budget_file_id is not None:
                deltas[item.budget_file_id] += item.estimated_total
        for budget_file_id, delta in deltas.items():
            await self.db.execute(
                update(BudgetMaster)
                .where(BudgetMaster.id == budget_file_id)
                .values(utilized_amount=func.greatest(0.0, BudgetMaster.utilized_amount - delta))
                .execution_options(synchronize_session=False)
            )
        await self.db.flush()

    async def deduct_amount(self, pr: PurchaseRequest) -> None:
        """Deduct budget on purchase order issuance. Atomic transfer from locked to deducted balance."""
        result = await self.db.execute(
            select(PurchaseRequestItem).where(
                PurchaseRequestItem.purchase_request_id == pr.id
            )
        )
        items = result.scalars().all()
        if not items:
            return

        deltas = defaultdict(float)
        for item in items:
            if item.budget_file_id is not None:
                deltas[item.budget_file_id] += item.estimated_total

        # Atomically transfer locked allocation into final deducted expenditure balance
        for budget_file_id, delta in deltas.items():
            await self.db.execute(
                update(BudgetMaster)
                .where(BudgetMaster.id == budget_file_id)
                .values(
                    committed_amount=func.greatest(0.0, BudgetMaster.committed_amount - delta),
                    utilized_amount=BudgetMaster.utilized_amount + delta
                )
                .execution_options(synchronize_session=False)
            )
        await self.db.flush()

    async def get_available(self, department_id: int, financial_year_id: int) -> list:
        """Retrieve all active budget entries for a department and financial year."""
        result = await self.db.execute(
            select(BudgetMaster).where(
                BudgetMaster.department_id == department_id,
                BudgetMaster.financial_year_id == financial_year_id,
            )
        )
        entries = result.scalars().all()
        return [
            {
                "id": bm.id,
                "item_name": bm.item_name,
                "total_allocation": bm.total_allocation,
                "committed_amount": bm.committed_amount,
                "utilized_amount": bm.utilized_amount,
                "available_balance": bm.available_balance,
            }
            for bm in entries
        ]
