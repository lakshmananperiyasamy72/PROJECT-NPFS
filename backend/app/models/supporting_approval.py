from datetime import datetime
from typing import Optional
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, JSON, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.core.database import Base


class SupportingApproval(Base):
    """Digital supporting approval & specifications forms (LPC, PAC, Nomination, GTE, Specifications)."""
    __tablename__ = "supporting_approvals"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    aa_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("administrative_approvals.id", ondelete="SET NULL"),
        nullable=True,
        index=True,
    )
    budget_file_id: Mapped[int] = mapped_column(
        ForeignKey("budget_master.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    initiator_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    financial_year: Mapped[str] = mapped_column(String(20), nullable=False, default="2026-27")
    procurement_mode: Mapped[str] = mapped_column(String(100), nullable=False)
    form_type: Mapped[str] = mapped_column(String(50), nullable=False)  # lpc, pac, nomination, gte, specifications
    status: Mapped[str] = mapped_column(String(30), nullable=False, default="draft", index=True)
    pending_with: Mapped[Optional[str]] = mapped_column(String(50), nullable=True)
    assigned_authority_id: Mapped[Optional[int]] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    current_step_order: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    is_frozen: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    form_data: Mapped[dict] = mapped_column(JSON, nullable=False, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=datetime.utcnow, onupdate=datetime.utcnow, nullable=False
    )

    initiator = relationship("User", foreign_keys=[initiator_id])
    assigned_authority = relationship("User", foreign_keys=[assigned_authority_id])
    budget_file = relationship("BudgetMaster", foreign_keys=[budget_file_id])
    history = relationship(
        "SupportingApprovalHistory",
        back_populates="supporting_approval",
        cascade="all, delete-orphan",
        order_by="SupportingApprovalHistory.acted_at.asc()",
    )
    referrals = relationship(
        "SupportingApprovalReferral",
        back_populates="supporting_approval",
        cascade="all, delete-orphan",
        order_by="SupportingApprovalReferral.created_at.asc()",
    )


class SupportingApprovalHistory(Base):
    """Immutable audit trail for supporting approval actions and signatures."""
    __tablename__ = "supporting_approval_history"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    supporting_approval_id: Mapped[int] = mapped_column(
        ForeignKey("supporting_approvals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_id: Mapped[Optional[int]] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    action: Mapped[str] = mapped_column(String(50), nullable=False)
    remarks: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    frozen_actor_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    frozen_designation: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    frozen_department: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    frozen_signature_path: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    acted_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)

    supporting_approval = relationship("SupportingApproval", back_populates="history")
    actor = relationship("User", foreign_keys=[actor_id])


class SupportingApprovalReferral(Base):
    """Consultation / Seek Opinion records for supporting approvals."""
    __tablename__ = "supporting_approval_referrals"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    supporting_approval_id: Mapped[int] = mapped_column(
        ForeignKey("supporting_approvals.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    referred_by_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    referred_to_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    query: Mapped[str] = mapped_column(Text, nullable=False)
    response: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="pending")
    referral_type: Mapped[str] = mapped_column(String(30), nullable=False, default="consultation")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow, nullable=False)
    responded_at: Mapped[Optional[datetime]] = mapped_column(DateTime, nullable=True)

    supporting_approval = relationship("SupportingApproval", back_populates="referrals")
    referred_by = relationship("User", foreign_keys=[referred_by_id])
    referred_to = relationship("User", foreign_keys=[referred_to_id])
