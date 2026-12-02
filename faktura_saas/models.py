"""All persistent entities. Every business row carries workspace_id; queries must filter by it."""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import (Boolean, DateTime, ForeignKey, Index, Integer, Numeric, String, Text, UniqueConstraint)
from sqlalchemy.orm import Mapped, mapped_column

from .db import Base, JSONType


def new_id() -> str:
    return uuid.uuid4().hex


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _id():
    return mapped_column(String(32), primary_key=True, default=new_id)


def _ws():
    return mapped_column(String(32), ForeignKey("workspaces.id", ondelete="CASCADE"), index=True, nullable=False)


def _ts():
    return mapped_column(DateTime(timezone=True), default=utcnow, nullable=False)


# --------------------------------------------------------------------------- identity
class User(Base):
    __tablename__ = "users"
    id: Mapped[str] = _id()
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str] = mapped_column(String(255))
    email_verified_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    theme: Mapped[str] = mapped_column(String(10), default="system")        # light | night | system
    tour_mode: Mapped[str] = mapped_column(String(10), default="first")     # first | always | never
    tour_completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    notify_email: Mapped[bool] = mapped_column(Boolean, default=True)
    notify_inapp: Mapped[bool] = mapped_column(Boolean, default=True)
    ai_data_consent: Mapped[bool] = mapped_column(Boolean, default=False)
    active_workspace_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    last_login_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _ts()


class Workspace(Base):
    __tablename__ = "workspaces"
    id: Mapped[str] = _id()
    name: Mapped[str] = mapped_column(String(120))
    owner_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id"))
    plan: Mapped[str] = mapped_column(String(10), default="free")
    setup_completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    setup_skipped: Mapped[bool] = mapped_column(Boolean, default=False)
    setup_step: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = _ts()


class Membership(Base):
    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("workspace_id", "user_id"),)
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(16), default="owner")  # owner | admin | accountant | viewer
    created_at: Mapped[datetime] = _ts()


class Invitation(Base):
    __tablename__ = "invitations"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    email: Mapped[str] = mapped_column(String(254))
    role: Mapped[str] = mapped_column(String(16))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    invited_by: Mapped[str] = mapped_column(String(32))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    accepted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _ts()


class AuthSession(Base):
    __tablename__ = "auth_sessions"
    id: Mapped[str] = mapped_column(String(64), primary_key=True)  # sha256 of the cookie token
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    csrf_token: Mapped[str] = mapped_column(String(64))
    ip: Mapped[str] = mapped_column(String(64), default="")
    user_agent: Mapped[str] = mapped_column(String(255), default="")
    created_at: Mapped[datetime] = _ts()
    last_seen_at: Mapped[datetime] = _ts()
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class AuthToken(Base):
    __tablename__ = "auth_tokens"
    id: Mapped[str] = _id()
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    purpose: Mapped[str] = mapped_column(String(20))  # verify_email | reset_password
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _ts()


class LoginAttempt(Base):
    __tablename__ = "login_attempts"
    id: Mapped[str] = _id()
    key: Mapped[str] = mapped_column(String(300), index=True)
    created_at: Mapped[datetime] = _ts()


# --------------------------------------------------------------------------- company & master data
class Company(Base):
    __tablename__ = "companies"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = mapped_column(String(32), ForeignKey("workspaces.id", ondelete="CASCADE"), unique=True)
    name: Mapped[str] = mapped_column(String(200), default="")
    legal_name: Mapped[str] = mapped_column(String(250), default="")
    tax_id: Mapped[str] = mapped_column(String(32), default="")
    address: Mapped[str] = mapped_column(String(400), default="")
    phone: Mapped[str] = mapped_column(String(60), default="")
    email: Mapped[str] = mapped_column(String(254), default="")
    website: Mapped[str] = mapped_column(String(200), default="")
    logo_path: Mapped[str] = mapped_column(String(300), default="")
    currency: Mapped[str] = mapped_column(String(3), default="")
    invoice_prefix: Mapped[str] = mapped_column(String(20), default="INV-")
    next_number: Mapped[int] = mapped_column(Integer, default=1)
    payment_terms: Mapped[str] = mapped_column(String(300), default="")
    bank_name: Mapped[str] = mapped_column(String(200), default="")
    bank_account: Mapped[str] = mapped_column(String(64), default="")
    bank_swift: Mapped[str] = mapped_column(String(20), default="")
    bank_code: Mapped[str] = mapped_column(String(20), default="")
    default_template: Mapped[str] = mapped_column(String(20), default="classic")
    notes: Mapped[str] = mapped_column(Text, default="")
    updated_at: Mapped[datetime] = _ts()


class _Party:
    id: Mapped[str] = _id()
    code: Mapped[str] = mapped_column(String(64), default="")
    name: Mapped[str] = mapped_column(String(250))
    tax_id: Mapped[str] = mapped_column(String(32), default="", index=True)
    address: Mapped[str] = mapped_column(String(400), default="")
    email: Mapped[str] = mapped_column(String(254), default="")
    phone: Mapped[str] = mapped_column(String(60), default="")
    bank_account: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = _ts()


class Customer(_Party, Base):
    __tablename__ = "customers"
    workspace_id: Mapped[str] = _ws()


class Supplier(_Party, Base):
    __tablename__ = "suppliers"
    workspace_id: Mapped[str] = _ws()


class Product(Base):
    __tablename__ = "products"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    code: Mapped[str] = mapped_column(String(64), default="", index=True)
    name: Mapped[str] = mapped_column(String(300))
    unit: Mapped[str] = mapped_column(String(32), default="")
    unit_price: Mapped[str] = mapped_column(String(40), default="")   # decimal string, exact
    tax_code: Mapped[str] = mapped_column(String(32), default="")
    currency: Mapped[str] = mapped_column(String(3), default="")
    created_at: Mapped[datetime] = _ts()


class UnitOfMeasure(Base):
    __tablename__ = "units"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    code: Mapped[str] = mapped_column(String(32))
    name: Mapped[str] = mapped_column(String(100), default="")


class TaxCode(Base):
    """Tax rates are only ever user-supplied. Source/version/effective date document their legal basis."""
    __tablename__ = "tax_codes"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    code: Mapped[str] = mapped_column(String(32))
    rate: Mapped[str] = mapped_column(String(16))  # "0.18" style fraction
    description: Mapped[str] = mapped_column(String(300), default="")
    source: Mapped[str] = mapped_column(String(500), default="")
    source_version: Mapped[str] = mapped_column(String(100), default="")
    effective_from: Mapped[str] = mapped_column(String(10), default="")  # ISO date
    effective_to: Mapped[str] = mapped_column(String(10), default="")


class BankAccount(Base):
    __tablename__ = "bank_accounts"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    bank_name: Mapped[str] = mapped_column(String(200), default="")
    iban: Mapped[str] = mapped_column(String(64))
    swift: Mapped[str] = mapped_column(String(20), default="")
    currency: Mapped[str] = mapped_column(String(3), default="")


class LedgerAccount(Base):
    __tablename__ = "ledger_accounts"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    code: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(250), default="")


class ErpCodeMapping(Base):
    __tablename__ = "erp_code_mappings"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    entity: Mapped[str] = mapped_column(String(30), default="product")  # product | customer | tax | account
    internal_code: Mapped[str] = mapped_column(String(64))
    erp_system: Mapped[str] = mapped_column(String(20), default="")
    erp_code: Mapped[str] = mapped_column(String(64))


class PurchaseOrder(Base):
    __tablename__ = "purchase_orders"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    po_number: Mapped[str] = mapped_column(String(80), index=True)
    supplier_tax_id: Mapped[str] = mapped_column(String(32), default="")
    data: Mapped[dict] = mapped_column(JSONType)   # purchase-order.schema.json document
    created_at: Mapped[datetime] = _ts()


class MasterDataImport(Base):
    __tablename__ = "master_data_imports"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    kind: Mapped[str] = mapped_column(String(30))
    filename: Mapped[str] = mapped_column(String(255))
    storage_path: Mapped[str] = mapped_column(String(400))
    status: Mapped[str] = mapped_column(String(20), default="mapping")  # mapping | committed | cancelled
    columns: Mapped[list] = mapped_column(JSONType, default=list)
    mapping: Mapped[dict] = mapped_column(JSONType, default=dict)
    stats: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_by: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = _ts()
    committed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


# --------------------------------------------------------------------------- invoices
class Invoice(Base):
    __tablename__ = "invoices"
    __table_args__ = (Index("ix_invoices_ws_status", "workspace_id", "status"),)
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    kind: Mapped[str] = mapped_column(String(10))  # created | verified
    number: Mapped[str] = mapped_column(String(80), default="")
    status: Mapped[str] = mapped_column(String(20), default="draft")
    # draft | needs_input | validated | needs_review | approved | exported | processing | failed
    counterparty: Mapped[str] = mapped_column(String(250), default="")
    currency: Mapped[str] = mapped_column(String(3), default="")
    grand_total: Mapped[str] = mapped_column(String(40), default="")
    issue_date: Mapped[str] = mapped_column(String(10), default="")
    template: Mapped[str] = mapped_column(String(20), default="classic")
    export_targets: Mapped[list] = mapped_column(JSONType, default=list)
    erp_options: Mapped[dict] = mapped_column(JSONType, default=dict)
    current_version: Mapped[int] = mapped_column(Integer, default=0)
    issues_count: Mapped[int] = mapped_column(Integer, default=0)
    source_filename: Mapped[str] = mapped_column(String(255), default="")
    source_path: Mapped[str] = mapped_column(String(400), default="")
    source_sha256: Mapped[str] = mapped_column(String(64), default="", index=True)
    batch_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)
    created_by: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = _ts()
    updated_at: Mapped[datetime] = _ts()


class InvoiceVersion(Base):
    __tablename__ = "invoice_versions"
    __table_args__ = (UniqueConstraint("invoice_id", "version_no"),)
    id: Mapped[str] = _id()
    invoice_id: Mapped[str] = mapped_column(String(32), ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    workspace_id: Mapped[str] = _ws()
    version_no: Mapped[int] = mapped_column(Integer)
    data: Mapped[dict] = mapped_column(JSONType)       # canonical document (header, lines, totals)
    doc_hash: Mapped[str] = mapped_column(String(64))
    change_note: Mapped[str] = mapped_column(String(600), default="")
    created_by: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = _ts()


class InvoiceLine(Base):
    __tablename__ = "invoice_lines"
    id: Mapped[str] = _id()
    version_id: Mapped[str] = mapped_column(String(32), ForeignKey("invoice_versions.id", ondelete="CASCADE"), index=True)
    workspace_id: Mapped[str] = _ws()
    line_no: Mapped[int] = mapped_column(Integer)
    code: Mapped[str] = mapped_column(String(64), default="")
    name: Mapped[str] = mapped_column(String(300), default="")
    quantity: Mapped[str] = mapped_column(String(40), default="")
    unit: Mapped[str] = mapped_column(String(32), default="")
    unit_price: Mapped[str] = mapped_column(String(40), default="")
    discount: Mapped[str] = mapped_column(String(40), default="")
    tax_code: Mapped[str] = mapped_column(String(32), default="")
    tax_rate: Mapped[str] = mapped_column(String(16), default="")
    net: Mapped[str] = mapped_column(String(40), default="")
    vat: Mapped[str] = mapped_column(String(40), default="")
    total: Mapped[str] = mapped_column(String(40), default="")


class InvoiceValidation(Base):
    __tablename__ = "invoice_validations"
    id: Mapped[str] = _id()
    invoice_id: Mapped[str] = mapped_column(String(32), ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    workspace_id: Mapped[str] = _ws()
    version_no: Mapped[int] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(20))  # ok | needs_input | issues | needs_review
    findings: Mapped[list] = mapped_column(JSONType, default=list)
    questions: Mapped[list] = mapped_column(JSONType, default=list)
    engine: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = _ts()


class Approval(Base):
    __tablename__ = "approvals"
    id: Mapped[str] = _id()
    invoice_id: Mapped[str] = mapped_column(String(32), ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    workspace_id: Mapped[str] = _ws()
    version_no: Mapped[int] = mapped_column(Integer)
    doc_hash: Mapped[str] = mapped_column(String(64))
    approved_by: Mapped[str] = mapped_column(String(32))
    reason: Mapped[str] = mapped_column(String(600), default="")
    approved_at: Mapped[datetime] = _ts()
    revoked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_reason: Mapped[str] = mapped_column(String(300), default="")


# --------------------------------------------------------------------------- agents & jobs
class VerificationBatch(Base):
    __tablename__ = "verification_batches"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    total: Mapped[int] = mapped_column(Integer, default=0)
    created_by: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = _ts()


class AgentJob(Base):
    __tablename__ = "agent_jobs"
    __table_args__ = (Index("ix_agent_jobs_status", "status", "created_at"),)
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    kind: Mapped[str] = mapped_column(String(20))  # verify_pdf
    status: Mapped[str] = mapped_column(String(12), default="queued")  # queued | running | done | failed
    stage: Mapped[str] = mapped_column(String(30), default="queued")
    invoice_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)
    batch_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True, index=True)
    filename: Mapped[str] = mapped_column(String(255), default="")
    storage_path: Mapped[str] = mapped_column(String(400), default="")
    sha256: Mapped[str] = mapped_column(String(64), default="")
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    error: Mapped[str] = mapped_column(String(600), default="")
    created_by: Mapped[str] = mapped_column(String(32), default="")
    created_at: Mapped[datetime] = _ts()
    started_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class AgentEvent(Base):
    __tablename__ = "agent_events"
    __table_args__ = (Index("ix_agent_events_ws_agent", "workspace_id", "agent", "created_at"),)
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    agent: Mapped[str] = mapped_column(String(40))
    status: Mapped[str] = mapped_column(String(12))  # started | completed | failed | skipped
    job_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    invoice_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    message: Mapped[str] = mapped_column(String(500), default="")
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    output: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = _ts()


# --------------------------------------------------------------------------- exports & ERP
class ExportTemplate(Base):
    __tablename__ = "export_templates"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    name: Mapped[str] = mapped_column(String(120))
    file_format: Mapped[str] = mapped_column(String(8))  # xlsx | csv | xml
    columns: Mapped[list] = mapped_column(JSONType, default=list)      # target columns (from uploaded template)
    mapping: Mapped[dict] = mapped_column(JSONType, default=dict)      # target column -> source field
    options: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_by: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = _ts()


class ERPConfiguration(Base):
    __tablename__ = "erp_configurations"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    system: Mapped[str] = mapped_column(String(10))  # sap | 1c
    name: Mapped[str] = mapped_column(String(120), default="")
    system_version: Mapped[str] = mapped_column(String(80), default="")
    configuration: Mapped[str] = mapped_column(String(200), default="")
    import_method: Mapped[str] = mapped_column(String(20), default="file")  # file | api
    file_format: Mapped[str] = mapped_column(String(8), default="csv")    # csv | xlsx | xml
    spec_reference: Mapped[str] = mapped_column(String(300), default="")  # official import spec document/version
    required_fields: Mapped[list] = mapped_column(JSONType, default=list)
    template_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    api_endpoint: Mapped[str] = mapped_column(String(300), default="")
    api_credentials_ref: Mapped[str] = mapped_column(String(120), default="")  # env var NAME, never the secret
    created_at: Mapped[datetime] = _ts()


class ExportJob(Base):
    __tablename__ = "export_jobs"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    invoice_id: Mapped[str] = mapped_column(String(32), ForeignKey("invoices.id", ondelete="CASCADE"), index=True)
    version_no: Mapped[int] = mapped_column(Integer)
    doc_hash: Mapped[str] = mapped_column(String(64), default="")
    target: Mapped[str] = mapped_column(String(20))  # database | pdf | xlsx | csv | xml | sap | 1c | custom
    status: Mapped[str] = mapped_column(String(16), default="pending")  # done | failed | pending_posting | blocked
    file_path: Mapped[str] = mapped_column(String(400), default="")
    filename: Mapped[str] = mapped_column(String(255), default="")
    error: Mapped[str] = mapped_column(String(600), default="")
    template_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    erp_config_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    created_by: Mapped[str] = mapped_column(String(32))
    created_at: Mapped[datetime] = _ts()


# --------------------------------------------------------------------------- billing & usage
class Subscription(Base):
    __tablename__ = "subscriptions"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = mapped_column(String(32), ForeignKey("workspaces.id", ondelete="CASCADE"), unique=True)
    provider: Mapped[str] = mapped_column(String(20), default="")
    plan: Mapped[str] = mapped_column(String(10), default="free")
    interval: Mapped[str] = mapped_column(String(10), default="")
    status: Mapped[str] = mapped_column(String(20), default="none")  # none | active | past_due | canceled | incomplete
    provider_customer_id: Mapped[str] = mapped_column(String(100), default="", index=True)
    provider_subscription_id: Mapped[str] = mapped_column(String(100), default="", index=True)
    current_period_end: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    cancel_at_period_end: Mapped[bool] = mapped_column(Boolean, default=False)
    updated_at: Mapped[datetime] = _ts()


class PaymentRecord(Base):
    __tablename__ = "payment_records"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    provider: Mapped[str] = mapped_column(String(20))
    provider_ref: Mapped[str] = mapped_column(String(120), unique=True)
    amount: Mapped[str] = mapped_column(String(40), default="")
    currency: Mapped[str] = mapped_column(String(3), default="")
    status: Mapped[str] = mapped_column(String(20))  # paid | failed
    description: Mapped[str] = mapped_column(String(300), default="")
    created_at: Mapped[datetime] = _ts()


class WebhookEvent(Base):
    __tablename__ = "webhook_events"
    id: Mapped[str] = mapped_column(String(120), primary_key=True)  # provider event id (idempotency)
    provider: Mapped[str] = mapped_column(String(20))
    type: Mapped[str] = mapped_column(String(80))
    received_at: Mapped[datetime] = _ts()


class UsageRecord(Base):
    __tablename__ = "usage_records"
    __table_args__ = (Index("ix_usage_ws_metric_period", "workspace_id", "metric", "period"),)
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    metric: Mapped[str] = mapped_column(String(30))  # invoice_ops | chat_messages
    period: Mapped[str] = mapped_column(String(7))   # YYYY-MM
    quantity: Mapped[int] = mapped_column(Integer, default=1)
    ref: Mapped[str] = mapped_column(String(64), default="")
    created_at: Mapped[datetime] = _ts()


# --------------------------------------------------------------------------- chat, notifications, audit
class ChatConversation(Base):
    __tablename__ = "chat_conversations"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    user_id: Mapped[str] = mapped_column(String(32), ForeignKey("users.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[datetime] = _ts()


class ChatMessage(Base):
    __tablename__ = "chat_messages"
    id: Mapped[str] = _id()
    conversation_id: Mapped[str] = mapped_column(String(32), ForeignKey("chat_conversations.id", ondelete="CASCADE"), index=True)
    workspace_id: Mapped[str] = _ws()
    role: Mapped[str] = mapped_column(String(12))  # user | assistant | tool
    content: Mapped[str] = mapped_column(Text, default="")
    meta: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = _ts()


class Notification(Base):
    __tablename__ = "notifications"
    id: Mapped[str] = _id()
    workspace_id: Mapped[str] = _ws()
    user_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    title: Mapped[str] = mapped_column(String(200))
    body: Mapped[str] = mapped_column(String(500), default="")
    link: Mapped[str] = mapped_column(String(200), default="")
    tone: Mapped[str] = mapped_column(String(10), default="info")
    read_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = _ts()


class AuditLog(Base):
    __tablename__ = "audit_logs"
    __table_args__ = (Index("ix_audit_ws_time", "workspace_id", "created_at"),)
    id: Mapped[str] = _id()
    workspace_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    user_id: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    action: Mapped[str] = mapped_column(String(60))
    target_type: Mapped[str] = mapped_column(String(40), default="")
    target_id: Mapped[str] = mapped_column(String(64), default="")
    ip: Mapped[str] = mapped_column(String(64), default="")
    data: Mapped[dict] = mapped_column(JSONType, default=dict)
    created_at: Mapped[datetime] = _ts()
