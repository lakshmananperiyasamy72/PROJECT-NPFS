"""Generic Admin-configurable workflow & audit models for all NPFS modules."""
from __future__ import annotations

from datetime import datetime
from typing import Optional, TYPE_CHECKING
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base

if TYPE_CHECKING:
    from app.models.budget import ProcurementManager, PurchaseCategory, SourceOfFund
    from app.models.user import Department, RoleManager, User


class ModuleWorkflowStep(Base):
    """Admin-configurable workflow steps for non-AA/PR modules (Supporting Approvals, Bill Passing, GRN, Assets, Post-Tender, etc.)."""
    __tablename__ = "module_workflow_steps"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    module_key: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    sub_type: Mapped[Optional[str]] = mapped_column(String(80), nullable=True, index=True)
    procurement_id: Mapped[Optional[int]] = mapped_column(ForeignKey("procurement_managers.id", ondelete="CASCADE"), nullable=True)
    category_id: Mapped[Optional[int]] = mapped_column(ForeignKey("purchase_categories.id", ondelete="CASCADE"), nullable=True)
    source_of_fund_id: Mapped[Optional[int]] = mapped_column(ForeignKey("source_of_funds.id", ondelete="SET NULL"), nullable=True)
    department_id: Mapped[Optional[int]] = mapped_column(ForeignKey("departments.id", ondelete="SET NULL"), nullable=True)

    step_order: Mapped[int] = mapped_column(Integer, nullable=False)
    role_id: Mapped[Optional[int]] = mapped_column(ForeignKey("role_managers.id"), nullable=True)
    user_group: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    skip_condition: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    is_published: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    action_config: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=func.now(), onupdate=func.now())

    role: Mapped[Optional["RoleManager"]] = relationship("RoleManager")
    user: Mapped[Optional["User"]] = relationship("User")
    source_of_fund: Mapped[Optional["SourceOfFund"]] = relationship("SourceOfFund")
    department: Mapped[Optional["Department"]] = relationship("Department")


class WorkflowConfigAudit(Base):
    """Versioned audit log of every Admin workflow & fund ownership configuration change."""
    __tablename__ = "workflow_config_audits"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    workflow_type: Mapped[str] = mapped_column(String(50), nullable=False, index=True)
    module_key: Mapped[Optional[str]] = mapped_column(String(80), nullable=True)
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    changed_by_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    details: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    version: Mapped[int] = mapped_column(Integer, default=1, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=func.now())

    changed_by: Mapped[Optional["User"]] = relationship("User")
