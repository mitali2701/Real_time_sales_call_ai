"""Authoritative products, services, and time-bound offers catalogue (CNV-018)."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, Literal, Protocol

from fastapi import APIRouter, Depends, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.csrf import verify_csrf_and_origin
from app.auth.repository import AuditEventInput, SqlAuthRepository
from app.auth.router import _resolved_ip
from app.auth.security import hash_metadata
from app.auth.service import AuthenticatedSession
from app.business.templates.repository import TemplateRepository
from app.business.templates.router import get_template_repository
from app.business.templates.schema import (
    assert_safe_template_content,
    validate_attributes_against_product_schema,
)
from app.business.templates.service import TemplateService
from app.config import Settings
from app.core.audit import AuditService, RepositoryAuditAdapter
from app.core.models import Offer, Product
from app.core.permissions import require_permission
from app.core.tenancy import TenantScopedRepository
from app.deps import get_app_settings, get_db_session, get_request_id
from app.errors import ProblemError

ProductKind = Literal["product", "service"]
ProductStatus = Literal["active", "draft", "archived"]
DiscountType = Literal["percent", "fixed_amount", "bundle"]
ProductSort = Literal["newest", "name_asc", "price_asc", "price_desc"]


@dataclass(frozen=True, slots=True)
class ProductRecord:
    """Domain projection of a tenant-scoped product or service."""

    id: uuid.UUID
    org_id: uuid.UUID
    kind: str
    sku: str
    name: str
    description: str
    attributes: dict[str, Any]
    price: Decimal
    currency: str
    status: str
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class OfferRecord:
    """Domain projection of a tenant-scoped time-bound offer."""

    id: uuid.UUID
    org_id: uuid.UUID
    product_id: uuid.UUID | None
    title: str
    description: str
    discount_type: str
    discount_value: Decimal
    valid_from: datetime
    valid_until: datetime
    conditions: dict[str, Any]
    is_active: bool
    created_at: datetime
    updated_at: datetime


class DuplicateSkuError(ProblemError):
    """Raised on duplicate (org_id, sku)."""

    def __init__(self, sku: str) -> None:
        super().__init__(
            status=409,
            title="Duplicate SKU",
            detail=f"A catalogue item with SKU '{sku}' already exists in this organization.",
            problem_type="duplicate-sku",
        )


def _to_product_record(row: Product) -> ProductRecord:
    return ProductRecord(
        id=row.id,
        org_id=row.org_id,
        kind=row.kind,
        sku=row.sku,
        name=row.name,
        description=row.description,
        attributes=dict(row.attributes),
        price=Decimal(row.price),
        currency=row.currency,
        status=row.status,
        created_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_offer_record(row: Offer) -> OfferRecord:
    return OfferRecord(
        id=row.id,
        org_id=row.org_id,
        product_id=row.product_id,
        title=row.title,
        description=row.description,
        discount_type=row.discount_type,
        discount_value=Decimal(row.discount_value),
        valid_from=row.valid_from,
        valid_until=row.valid_until,
        conditions=dict(row.conditions),
        is_active=row.is_active,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class CatalogRepository(Protocol):
    """Repository protocol enforcing tenant-scoped catalogue and offer operations."""

    async def list_products(
        self,
        *,
        org_id: uuid.UUID,
        q: str | None,
        kind: str | None,
        status_filter: str | None,
        sort: ProductSort,
        limit: int,
        offset: int,
    ) -> tuple[list[ProductRecord], int]:
        """List paginated products within org_id."""

    async def get_product(self, org_id: uuid.UUID, product_id: uuid.UUID) -> ProductRecord | None:
        """Fetch product scoped strictly to org_id."""

    async def get_product_by_sku(self, org_id: uuid.UUID, sku: str) -> ProductRecord | None:
        """Lookup product by normalized SKU within org_id."""

    async def create_product(
        self,
        *,
        org_id: uuid.UUID,
        kind: str,
        sku: str,
        name: str,
        description: str,
        attributes: dict[str, Any],
        price: Decimal,
        currency: str,
        product_status: str,
        created_by: uuid.UUID,
        now: datetime,
    ) -> ProductRecord:
        """Persist a new product within org_id."""

    async def update_product(
        self,
        *,
        org_id: uuid.UUID,
        product_id: uuid.UUID,
        fields: dict[str, Any],
        now: datetime,
    ) -> ProductRecord | None:
        """Update an existing product scoped to org_id."""

    async def delete_product(self, org_id: uuid.UUID, product_id: uuid.UUID) -> bool:
        """Delete product scoped to org_id."""

    async def list_offers(
        self,
        *,
        org_id: uuid.UUID,
        product_id: uuid.UUID | None,
        active_only: bool,
        now: datetime,
    ) -> list[OfferRecord]:
        """List offers scoped to org_id."""

    async def get_offer(self, org_id: uuid.UUID, offer_id: uuid.UUID) -> OfferRecord | None:
        """Fetch offer scoped to org_id."""

    async def create_offer(
        self,
        *,
        org_id: uuid.UUID,
        product_id: uuid.UUID | None,
        title: str,
        description: str,
        discount_type: str,
        discount_value: Decimal,
        valid_from: datetime,
        valid_until: datetime,
        conditions: dict[str, Any],
        is_active: bool,
        now: datetime,
    ) -> OfferRecord:
        """Persist a new offer within org_id."""

    async def update_offer(
        self,
        *,
        org_id: uuid.UUID,
        offer_id: uuid.UUID,
        fields: dict[str, Any],
        now: datetime,
    ) -> OfferRecord | None:
        """Update offer fields scoped to org_id."""

    async def delete_offer(self, org_id: uuid.UUID, offer_id: uuid.UUID) -> bool:
        """Delete offer scoped to org_id."""

    async def record_audit_event(self, event: AuditEventInput) -> None:
        """Persist append-only audit event."""

    async def commit(self) -> None:
        """Commit active transaction."""


class SqlCatalogRepository:
    """PostgreSQL + RLS implementation for tenant-scoped products and offers."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._auth_audit = SqlAuthRepository(session)

    def _products_repo(self, org_id: uuid.UUID) -> TenantScopedRepository[Product]:
        return TenantScopedRepository[Product](self._session, org_id)

    def _offers_repo(self, org_id: uuid.UUID) -> TenantScopedRepository[Offer]:
        return TenantScopedRepository[Offer](self._session, org_id)

    async def list_products(
        self,
        *,
        org_id: uuid.UUID,
        q: str | None,
        kind: str | None,
        status_filter: str | None,
        sort: ProductSort,
        limit: int,
        offset: int,
    ) -> tuple[list[ProductRecord], int]:
        scoped = self._products_repo(org_id)
        await scoped.ensure_rls_context()
        stmt = scoped.scope_query(Product, select(Product))
        count_stmt = scoped.scope_query(Product, select(func.count(Product.id)))

        if q and q.strip():
            escaped_q = (
                q.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            )
            term = f"%{escaped_q}%"
            pred = or_(
                Product.name.ilike(term, escape="\\"),
                Product.sku.ilike(term, escape="\\"),
                Product.description.ilike(term, escape="\\"),
            )
            stmt = stmt.where(pred)
            count_stmt = count_stmt.where(pred)
        if kind is not None:
            stmt = stmt.where(Product.kind == kind)
            count_stmt = count_stmt.where(Product.kind == kind)
        if status_filter is not None:
            stmt = stmt.where(Product.status == status_filter)
            count_stmt = count_stmt.where(Product.status == status_filter)

        order_clause = {
            "newest": desc(Product.created_at),
            "name_asc": asc(Product.name),
            "price_asc": asc(Product.price),
            "price_desc": desc(Product.price),
        }[sort]
        stmt = stmt.order_by(order_clause, desc(Product.id)).limit(limit).offset(offset)

        total = int((await self._session.execute(count_stmt)).scalar_one())
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_product_record(r) for r in rows], total

    async def get_product(self, org_id: uuid.UUID, product_id: uuid.UUID) -> ProductRecord | None:
        scoped = self._products_repo(org_id)
        row = await scoped.get_scoped_by_id(Product, product_id)
        return _to_product_record(row) if row is not None else None

    async def get_product_by_sku(self, org_id: uuid.UUID, sku: str) -> ProductRecord | None:
        scoped = self._products_repo(org_id)
        await scoped.ensure_rls_context()
        stmt = scoped.scope_query(Product, select(Product).where(Product.sku == sku))
        row = (await self._session.execute(stmt)).scalar_one_or_none()
        return _to_product_record(row) if row is not None else None

    async def create_product(
        self,
        *,
        org_id: uuid.UUID,
        kind: str,
        sku: str,
        name: str,
        description: str,
        attributes: dict[str, Any],
        price: Decimal,
        currency: str,
        product_status: str,
        created_by: uuid.UUID,
        now: datetime,
    ) -> ProductRecord:
        scoped = self._products_repo(org_id)
        row = Product(
            org_id=org_id,
            kind=kind,
            sku=sku,
            name=name,
            description=description,
            attributes=attributes,
            price=price,
            currency=currency,
            status=product_status,
            created_by=created_by,
            created_at=now,
            updated_at=now,
        )
        try:
            async with self._session.begin_nested():
                await scoped.add_scoped(row)
        except IntegrityError as exc:
            raise DuplicateSkuError(sku) from exc
        return _to_product_record(row)

    async def update_product(
        self,
        *,
        org_id: uuid.UUID,
        product_id: uuid.UUID,
        fields: dict[str, Any],
        now: datetime,
    ) -> ProductRecord | None:
        scoped = self._products_repo(org_id)
        row = await scoped.get_scoped_by_id(Product, product_id)
        if row is None:
            return None
        for key, value in fields.items():
            setattr(row, key, value)
        row.updated_at = now
        try:
            async with self._session.begin_nested():
                await self._session.flush()
        except IntegrityError as exc:
            sku_val = str(fields.get("sku", row.sku))
            raise DuplicateSkuError(sku_val) from exc
        return _to_product_record(row)

    async def delete_product(self, org_id: uuid.UUID, product_id: uuid.UUID) -> bool:
        scoped = self._products_repo(org_id)
        row = await scoped.get_scoped_by_id(Product, product_id)
        if row is None:
            return False
        await self._session.delete(row)
        await self._session.flush()
        return True

    async def list_offers(
        self,
        *,
        org_id: uuid.UUID,
        product_id: uuid.UUID | None,
        active_only: bool,
        now: datetime,
    ) -> list[OfferRecord]:
        scoped = self._offers_repo(org_id)
        await scoped.ensure_rls_context()
        stmt = scoped.scope_query(Offer, select(Offer))
        if product_id is not None:
            stmt = stmt.where(Offer.product_id == product_id)
        if active_only:
            stmt = stmt.where(
                Offer.is_active.is_(True),
                Offer.valid_from <= now,
                Offer.valid_until > now,
            )
        stmt = stmt.order_by(desc(Offer.valid_until), desc(Offer.created_at))
        rows = (await self._session.execute(stmt)).scalars().all()
        return [_to_offer_record(r) for r in rows]

    async def get_offer(self, org_id: uuid.UUID, offer_id: uuid.UUID) -> OfferRecord | None:
        scoped = self._offers_repo(org_id)
        row = await scoped.get_scoped_by_id(Offer, offer_id)
        return _to_offer_record(row) if row is not None else None

    async def create_offer(
        self,
        *,
        org_id: uuid.UUID,
        product_id: uuid.UUID | None,
        title: str,
        description: str,
        discount_type: str,
        discount_value: Decimal,
        valid_from: datetime,
        valid_until: datetime,
        conditions: dict[str, Any],
        is_active: bool,
        now: datetime,
    ) -> OfferRecord:
        scoped = self._offers_repo(org_id)
        row = Offer(
            org_id=org_id,
            product_id=product_id,
            title=title,
            description=description,
            discount_type=discount_type,
            discount_value=discount_value,
            valid_from=valid_from,
            valid_until=valid_until,
            conditions=conditions,
            is_active=is_active,
            created_at=now,
            updated_at=now,
        )
        await scoped.add_scoped(row)
        return _to_offer_record(row)

    async def update_offer(
        self,
        *,
        org_id: uuid.UUID,
        offer_id: uuid.UUID,
        fields: dict[str, Any],
        now: datetime,
    ) -> OfferRecord | None:
        scoped = self._offers_repo(org_id)
        row = await scoped.get_scoped_by_id(Offer, offer_id)
        if row is None:
            return None
        for key, value in fields.items():
            setattr(row, key, value)
        row.updated_at = now
        await self._session.flush()
        return _to_offer_record(row)

    async def delete_offer(self, org_id: uuid.UUID, offer_id: uuid.UUID) -> bool:
        scoped = self._offers_repo(org_id)
        row = await scoped.get_scoped_by_id(Offer, offer_id)
        if row is None:
            return False
        await self._session.delete(row)
        await self._session.flush()
        return True

    async def record_audit_event(self, event: AuditEventInput) -> None:
        await self._auth_audit.record_audit_event(event)

    async def commit(self) -> None:
        await self._session.commit()


class _StrictSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ProductCreateIn(_StrictSchema):
    """Create a product or service entry validated against active org template schema."""

    kind: ProductKind = "product"
    sku: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=2000)
    attributes: dict[str, Any] = Field(default_factory=dict)
    price: float = Field(ge=0, le=1_000_000_000)
    currency: str = Field(default="USD", min_length=3, max_length=3)
    status: ProductStatus = "active"

    @field_validator("sku")
    @classmethod
    def _clean_sku(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned or any(ch.isspace() for ch in cleaned):
            raise ValueError("SKU must be non-empty without whitespace.")
        return cleaned

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Name must be at least 2 characters.")
        return cleaned

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, value: str) -> str:
        cleaned = value.strip().upper()
        if len(cleaned) != 3 or not cleaned.isalpha():
            raise ValueError("Currency must be a 3-letter ISO code (e.g. USD, INR, EUR).")
        return cleaned


class ProductUpdateIn(_StrictSchema):
    """Partial update for a product or service entry."""

    kind: ProductKind | None = None
    sku: str | None = Field(default=None, min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    attributes: dict[str, Any] | None = None
    price: float | None = Field(default=None, ge=0, le=1_000_000_000)
    currency: str | None = Field(default=None, min_length=3, max_length=3)
    status: ProductStatus | None = None

    @field_validator("sku")
    @classmethod
    def _clean_sku(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned or any(ch.isspace() for ch in cleaned):
            raise ValueError("SKU must be non-empty without whitespace.")
        return cleaned

    @field_validator("currency")
    @classmethod
    def _upper_currency(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip().upper()
        if len(cleaned) != 3 or not cleaned.isalpha():
            raise ValueError("Currency must be a 3-letter ISO code.")
        return cleaned


class ProductOut(_StrictSchema):
    """Product or service API representation."""

    id: uuid.UUID
    org_id: uuid.UUID
    kind: str
    sku: str
    name: str
    description: str
    attributes: dict[str, Any]
    price: float
    currency: str
    status: str
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


class ProductPageOut(_StrictSchema):
    """Paginated product list."""

    items: list[ProductOut]
    total: int
    limit: int
    offset: int


def _ensure_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=UTC)
    return value.astimezone(UTC)


class OfferCreateIn(_StrictSchema):
    """Create a time-bound promotional offer."""

    product_id: uuid.UUID | None = None
    title: str = Field(min_length=2, max_length=200)
    description: str = Field(default="", max_length=1500)
    discount_type: DiscountType
    discount_value: float = Field(ge=0, le=1_000_000_000)
    valid_from: datetime
    valid_until: datetime
    conditions: dict[str, Any] = Field(default_factory=dict)
    is_active: bool = True

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Offer title must be at least 2 non-whitespace characters.")
        return cleaned

    @field_validator("valid_from", "valid_until")
    @classmethod
    def _normalize_dt(cls, value: datetime) -> datetime:
        return _ensure_utc(value)

    @model_validator(mode="after")
    def _validate_offer_rules(self) -> OfferCreateIn:
        if self.valid_until <= self.valid_from:
            raise ValueError("valid_until must be strictly after valid_from.")
        if self.discount_type == "percent" and self.discount_value > 100:
            raise ValueError("Percent discount_value cannot exceed 100.")
        return self


class OfferUpdateIn(_StrictSchema):
    """Partial update for a time-bound promotional offer."""

    title: str | None = Field(default=None, min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=1500)
    discount_type: DiscountType | None = None
    discount_value: float | None = Field(default=None, ge=0, le=1_000_000_000)
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    conditions: dict[str, Any] | None = None
    is_active: bool | None = None

    @field_validator("title")
    @classmethod
    def _clean_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Offer title must be at least 2 non-whitespace characters.")
        return cleaned

    @field_validator("valid_from", "valid_until")
    @classmethod
    def _normalize_dt(cls, value: datetime | None) -> datetime | None:
        return _ensure_utc(value) if value is not None else None


class OfferOut(_StrictSchema):
    """Time-bound offer API representation with live validity flag."""

    id: uuid.UUID
    org_id: uuid.UUID
    product_id: uuid.UUID | None
    title: str
    description: str
    discount_type: str
    discount_value: float
    valid_from: datetime
    valid_until: datetime
    conditions: dict[str, Any]
    is_active: bool
    is_currently_valid: bool
    created_at: datetime
    updated_at: datetime


def _require_org_id(auth: AuthenticatedSession) -> uuid.UUID:
    if auth.active_org_id is None:
        raise ProblemError(
            status=403,
            title="Active organization required",
            detail="An active organization context is required.",
            problem_type="auth/org-required",
        )
    return auth.active_org_id


def _product_to_out(rec: ProductRecord) -> ProductOut:
    return ProductOut(
        id=rec.id,
        org_id=rec.org_id,
        kind=rec.kind,
        sku=rec.sku,
        name=rec.name,
        description=rec.description,
        attributes=rec.attributes,
        price=float(rec.price),
        currency=rec.currency,
        status=rec.status,
        created_by=rec.created_by,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _offer_to_out(rec: OfferRecord, *, now: datetime) -> OfferOut:
    norm_now = _ensure_utc(now)
    v_from = _ensure_utc(rec.valid_from)
    v_until = _ensure_utc(rec.valid_until)
    currently_valid = rec.is_active and v_from <= norm_now < v_until
    return OfferOut(
        id=rec.id,
        org_id=rec.org_id,
        product_id=rec.product_id,
        title=rec.title,
        description=rec.description,
        discount_type=rec.discount_type,
        discount_value=float(rec.discount_value),
        valid_from=rec.valid_from,
        valid_until=rec.valid_until,
        conditions=rec.conditions,
        is_active=rec.is_active,
        is_currently_valid=currently_valid,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


class CatalogService:
    """Authoritative product/service & offer business logic with template schema checks."""

    def __init__(self, *, settings: Settings) -> None:
        self._settings = settings
        self._audit = AuditService(settings=settings)
        self._templates = TemplateService(settings=settings)

    async def _effective_product_schema(
        self, *, template_repo: TemplateRepository, org_id: uuid.UUID
    ) -> dict[str, Any]:
        _, _, product_schema, _, _ = await self._templates.get_org_template_state(
            repo=template_repo, org_id=org_id
        )
        return product_schema

    async def list_products(
        self,
        *,
        repo: CatalogRepository,
        org_id: uuid.UUID,
        q: str | None,
        kind: str | None,
        status_filter: str | None,
        sort: ProductSort,
        limit: int,
        offset: int,
    ) -> ProductPageOut:
        rows, total = await repo.list_products(
            org_id=org_id,
            q=q,
            kind=kind,
            status_filter=status_filter,
            sort=sort,
            limit=limit,
            offset=offset,
        )
        return ProductPageOut(
            items=[_product_to_out(r) for r in rows],
            total=total,
            limit=limit,
            offset=offset,
        )

    async def create_product(
        self,
        *,
        repo: CatalogRepository,
        template_repo: TemplateRepository,
        auth: AuthenticatedSession,
        payload: ProductCreateIn,
        request_id: str,
        client_ip: str | None,
    ) -> ProductOut:
        org_id = _require_org_id(auth)
        assert_safe_template_content(
            {
                "name": payload.name,
                "description": payload.description,
                "sku": payload.sku,
                "attributes": payload.attributes,
            },
            path="product",
        )
        product_schema = await self._effective_product_schema(
            template_repo=template_repo, org_id=org_id
        )
        validate_attributes_against_product_schema(product_schema, payload.attributes)

        existing_sku = await repo.get_product_by_sku(org_id, payload.sku)
        if existing_sku is not None:
            raise DuplicateSkuError(payload.sku)

        now = datetime.now(UTC)
        created = await repo.create_product(
            org_id=org_id,
            kind=payload.kind,
            sku=payload.sku,
            name=payload.name,
            description=payload.description.strip(),
            attributes=payload.attributes,
            price=Decimal(str(payload.price)).quantize(Decimal("0.01")),
            currency=payload.currency,
            product_status=payload.status,
            created_by=auth.user.id,
            now=now,
        )
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=org_id,
                actor_user_id=auth.user.id,
                action="catalog.product.created",
                target_type="product",
                target_id=str(created.id),
                result="success",
                request_id=request_id,
                ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                diff_summary={"sku": created.sku, "kind": created.kind, "status": created.status},
            ),
        )
        await repo.commit()
        return _product_to_out(created)

    async def get_product(
        self, *, repo: CatalogRepository, org_id: uuid.UUID, product_id: uuid.UUID
    ) -> ProductOut:
        rec = await repo.get_product(org_id, product_id)
        if rec is None:
            raise ProblemError(
                status=404,
                title="Product not found",
                detail="Product or service not found in active organization.",
                problem_type="not-found",
            )
        return _product_to_out(rec)

    async def update_product(
        self,
        *,
        repo: CatalogRepository,
        template_repo: TemplateRepository,
        auth: AuthenticatedSession,
        product_id: uuid.UUID,
        payload: ProductUpdateIn,
        request_id: str,
        client_ip: str | None,
    ) -> ProductOut:
        org_id = _require_org_id(auth)
        existing = await repo.get_product(org_id, product_id)
        if existing is None:
            raise ProblemError(
                status=404,
                title="Product not found",
                detail="Product or service not found in active organization.",
                problem_type="not-found",
            )

        fields: dict[str, Any] = {}
        if payload.kind is not None:
            fields["kind"] = payload.kind
        if payload.sku is not None and payload.sku != existing.sku:
            dup = await repo.get_product_by_sku(org_id, payload.sku)
            if dup is not None and dup.id != product_id:
                raise DuplicateSkuError(payload.sku)
            fields["sku"] = payload.sku
        if payload.name is not None:
            cleaned_name = payload.name.strip()
            if len(cleaned_name) < 2:
                raise ProblemError(
                    status=422,
                    title="Validation failed",
                    detail="Product name must be at least 2 characters.",
                    problem_type="validation",
                )
            fields["name"] = cleaned_name
        if payload.description is not None:
            fields["description"] = payload.description.strip()
        if payload.price is not None:
            fields["price"] = Decimal(str(payload.price)).quantize(Decimal("0.01"))
        if payload.currency is not None:
            fields["currency"] = payload.currency
        if payload.status is not None:
            fields["status"] = payload.status
        if payload.attributes is not None:
            product_schema = await self._effective_product_schema(
                template_repo=template_repo, org_id=org_id
            )
            validate_attributes_against_product_schema(product_schema, payload.attributes)
            fields["attributes"] = payload.attributes

        if fields:
            assert_safe_template_content(
                {
                    k: v
                    for k, v in fields.items()
                    if k in {"name", "description", "sku", "attributes"}
                },
                path="product_update",
            )

        now = datetime.now(UTC)
        updated = await repo.update_product(
            org_id=org_id, product_id=product_id, fields=fields, now=now
        )
        if updated is None:
            raise ProblemError(
                status=404,
                title="Product not found",
                detail="Product or service not found in active organization.",
                problem_type="not-found",
            )
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=org_id,
                actor_user_id=auth.user.id,
                action="catalog.product.updated",
                target_type="product",
                target_id=str(updated.id),
                result="success",
                request_id=request_id,
                ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                diff_summary={"updated_fields": sorted(fields.keys())},
            ),
        )
        await repo.commit()
        return _product_to_out(updated)

    async def delete_product(
        self,
        *,
        repo: CatalogRepository,
        auth: AuthenticatedSession,
        product_id: uuid.UUID,
        request_id: str,
        client_ip: str | None,
    ) -> None:
        org_id = _require_org_id(auth)
        deleted = await repo.delete_product(org_id, product_id)
        if not deleted:
            raise ProblemError(
                status=404,
                title="Product not found",
                detail="Product or service not found in active organization.",
                problem_type="not-found",
            )
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=org_id,
                actor_user_id=auth.user.id,
                action="catalog.product.deleted",
                target_type="product",
                target_id=str(product_id),
                result="success",
                request_id=request_id,
                ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                diff_summary={},
            ),
        )
        await repo.commit()

    async def list_offers(
        self,
        *,
        repo: CatalogRepository,
        org_id: uuid.UUID,
        product_id: uuid.UUID | None,
        active_only: bool,
    ) -> list[OfferOut]:
        now = datetime.now(UTC)
        rows = await repo.list_offers(
            org_id=org_id, product_id=product_id, active_only=active_only, now=now
        )
        return [_offer_to_out(r, now=now) for r in rows]

    async def create_offer(
        self,
        *,
        repo: CatalogRepository,
        auth: AuthenticatedSession,
        payload: OfferCreateIn,
        request_id: str,
        client_ip: str | None,
    ) -> OfferOut:
        org_id = _require_org_id(auth)
        assert_safe_template_content(
            {
                "title": payload.title,
                "description": payload.description,
                "conditions": payload.conditions,
            },
            path="offer",
        )
        if payload.product_id is not None:
            target_product = await repo.get_product(org_id, payload.product_id)
            if target_product is None:
                raise ProblemError(
                    status=404,
                    title="Target product not found",
                    detail="Referenced product does not exist in this organization.",
                    problem_type="not-found",
                )

        now = datetime.now(UTC)
        created = await repo.create_offer(
            org_id=org_id,
            product_id=payload.product_id,
            title=payload.title.strip(),
            description=payload.description.strip(),
            discount_type=payload.discount_type,
            discount_value=Decimal(str(round(payload.discount_value, 2))),
            valid_from=payload.valid_from,
            valid_until=payload.valid_until,
            conditions=payload.conditions,
            is_active=payload.is_active,
            now=now,
        )
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=org_id,
                actor_user_id=auth.user.id,
                action="catalog.offer.created",
                target_type="offer",
                target_id=str(created.id),
                result="success",
                request_id=request_id,
                ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                diff_summary={"discount_type": created.discount_type},
            ),
        )
        await repo.commit()
        return _offer_to_out(created, now=now)

    async def update_offer(
        self,
        *,
        repo: CatalogRepository,
        auth: AuthenticatedSession,
        offer_id: uuid.UUID,
        payload: OfferUpdateIn,
        request_id: str,
        client_ip: str | None,
    ) -> OfferOut:
        org_id = _require_org_id(auth)
        existing = await repo.get_offer(org_id, offer_id)
        if existing is None:
            raise ProblemError(
                status=404,
                title="Offer not found",
                detail="Offer not found in active organization.",
                problem_type="not-found",
            )

        effective_type = payload.discount_type or existing.discount_type
        effective_val = (
            payload.discount_value
            if payload.discount_value is not None
            else float(existing.discount_value)
        )
        effective_from = _ensure_utc(payload.valid_from or existing.valid_from)
        effective_until = _ensure_utc(payload.valid_until or existing.valid_until)
        if effective_until <= effective_from:
            raise ProblemError(
                status=422,
                title="Validation failed",
                detail="valid_until must be strictly after valid_from.",
                problem_type="validation",
            )
        if effective_type == "percent" and effective_val > 100:
            raise ProblemError(
                status=422,
                title="Validation failed",
                detail="Percent discount_value cannot exceed 100.",
                problem_type="validation",
            )

        fields: dict[str, Any] = {}
        if payload.title is not None:
            fields["title"] = payload.title.strip()
        if payload.description is not None:
            fields["description"] = payload.description.strip()
        if payload.discount_type is not None:
            fields["discount_type"] = payload.discount_type
        if payload.discount_value is not None:
            fields["discount_value"] = Decimal(str(round(payload.discount_value, 2)))
        if payload.valid_from is not None:
            fields["valid_from"] = payload.valid_from
        if payload.valid_until is not None:
            fields["valid_until"] = payload.valid_until
        if payload.conditions is not None:
            fields["conditions"] = payload.conditions
        if payload.is_active is not None:
            fields["is_active"] = payload.is_active

        if fields:
            assert_safe_template_content(fields, path="offer_update")

        now = datetime.now(UTC)
        updated = await repo.update_offer(
            org_id=org_id, offer_id=offer_id, fields=fields, now=now
        )
        if updated is None:
            raise ProblemError(
                status=404,
                title="Offer not found",
                detail="Offer not found in active organization.",
                problem_type="not-found",
            )
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=org_id,
                actor_user_id=auth.user.id,
                action="catalog.offer.updated",
                target_type="offer",
                target_id=str(updated.id),
                result="success",
                request_id=request_id,
                ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                diff_summary={"updated_fields": sorted(fields.keys())},
            ),
        )
        await repo.commit()
        return _offer_to_out(updated, now=now)

    async def delete_offer(
        self,
        *,
        repo: CatalogRepository,
        auth: AuthenticatedSession,
        offer_id: uuid.UUID,
        request_id: str,
        client_ip: str | None,
    ) -> None:
        org_id = _require_org_id(auth)
        deleted = await repo.delete_offer(org_id, offer_id)
        if not deleted:
            raise ProblemError(
                status=404,
                title="Offer not found",
                detail="Offer not found in active organization.",
                problem_type="not-found",
            )
        await self._audit.record(
            RepositoryAuditAdapter(repo),
            AuditEventInput(
                org_id=org_id,
                actor_user_id=auth.user.id,
                action="catalog.offer.deleted",
                target_type="offer",
                target_id=str(offer_id),
                result="success",
                request_id=request_id,
                ip_hash=hash_metadata(client_ip, self._settings.validated_secret_key),
                diff_summary={},
            ),
        )
        await repo.commit()


def get_catalog_repository(
    session: AsyncSession = Depends(get_db_session),
) -> CatalogRepository:
    """Provide SQL-backed CatalogRepository scoped to the active DB session."""
    return SqlCatalogRepository(session)


def get_catalog_service(
    settings: Settings = Depends(get_app_settings),
) -> CatalogService:
    """Construct CatalogService configured with runtime settings."""
    return CatalogService(settings=settings)


products_router = APIRouter(prefix="/products", tags=["catalogue"])
offers_router = APIRouter(prefix="/offers", tags=["catalogue"])


@products_router.get(
    "",
    response_model=ProductPageOut,
    responses={401: {"description": "Authentication required"}},
)
async def list_products(
    q: str | None = None,
    kind: ProductKind | None = None,
    status_filter: ProductStatus | None = Query(default=None, alias="status"),
    sort: ProductSort = "newest",
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    auth: AuthenticatedSession = Depends(require_permission("catalog:read")),
    repo: CatalogRepository = Depends(get_catalog_repository),
    service: CatalogService = Depends(get_catalog_service),
) -> ProductPageOut:
    """List products and services for the active organization."""
    org_id = _require_org_id(auth)
    return await service.list_products(
        repo=repo,
        org_id=org_id,
        q=q,
        kind=kind,
        status_filter=status_filter,
        sort=sort,
        limit=limit,
        offset=offset,
    )


@products_router.post(
    "",
    response_model=ProductOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Forbidden or CSRF failed"},
        409: {"description": "Duplicate SKU within organization"},
        422: {"description": "Template schema validation failed"},
    },
)
async def create_product(
    payload: ProductCreateIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("catalog:write")),
    repo: CatalogRepository = Depends(get_catalog_repository),
    template_repo: TemplateRepository = Depends(get_template_repository),
    service: CatalogService = Depends(get_catalog_service),
    settings: Settings = Depends(get_app_settings),
) -> ProductOut:
    """Create a product or service entry validated against active org product_schema."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    return await service.create_product(
        repo=repo,
        template_repo=template_repo,
        auth=auth,
        payload=payload,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )


@products_router.get(
    "/{product_id}",
    response_model=ProductOut,
    responses={401: {"description": "Authentication required"}, 404: {"description": "Not found"}},
)
async def get_product(
    product_id: uuid.UUID,
    auth: AuthenticatedSession = Depends(require_permission("catalog:read")),
    repo: CatalogRepository = Depends(get_catalog_repository),
    service: CatalogService = Depends(get_catalog_service),
) -> ProductOut:
    """Retrieve a single product or service by ID within active organization."""
    org_id = _require_org_id(auth)
    return await service.get_product(repo=repo, org_id=org_id, product_id=product_id)


@products_router.patch(
    "/{product_id}",
    response_model=ProductOut,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Forbidden or CSRF failed"},
        404: {"description": "Not found"},
        409: {"description": "Duplicate SKU"},
        422: {"description": "Validation failed"},
    },
)
async def update_product(
    product_id: uuid.UUID,
    payload: ProductUpdateIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("catalog:write")),
    repo: CatalogRepository = Depends(get_catalog_repository),
    template_repo: TemplateRepository = Depends(get_template_repository),
    service: CatalogService = Depends(get_catalog_service),
    settings: Settings = Depends(get_app_settings),
) -> ProductOut:
    """Partially update a product or service within the active organization."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    return await service.update_product(
        repo=repo,
        template_repo=template_repo,
        auth=auth,
        product_id=product_id,
        payload=payload,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )


@products_router.delete(
    "/{product_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={401: {"description": "Authentication required"}, 404: {"description": "Not found"}},
)
async def delete_product(
    product_id: uuid.UUID,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("catalog:write")),
    repo: CatalogRepository = Depends(get_catalog_repository),
    service: CatalogService = Depends(get_catalog_service),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    """Delete a product or service within the active organization."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    await service.delete_product(
        repo=repo,
        auth=auth,
        product_id=product_id,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@offers_router.get(
    "",
    response_model=list[OfferOut],
    responses={401: {"description": "Authentication required"}},
)
async def list_offers(
    product_id: uuid.UUID | None = None,
    active_only: bool = False,
    auth: AuthenticatedSession = Depends(require_permission("catalog:read")),
    repo: CatalogRepository = Depends(get_catalog_repository),
    service: CatalogService = Depends(get_catalog_service),
) -> list[OfferOut]:
    """List time-bound offers scoped to active organization."""
    org_id = _require_org_id(auth)
    return await service.list_offers(
        repo=repo,
        org_id=org_id,
        product_id=product_id,
        active_only=active_only,
    )


@offers_router.post(
    "",
    response_model=OfferOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Forbidden or CSRF failed"},
        404: {"description": "Referenced product not found"},
        422: {"description": "Invalid validity window or discount"},
    },
)
async def create_offer(
    payload: OfferCreateIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("catalog:write")),
    repo: CatalogRepository = Depends(get_catalog_repository),
    service: CatalogService = Depends(get_catalog_service),
    settings: Settings = Depends(get_app_settings),
) -> OfferOut:
    """Create a time-bound promotional offer within the active organization."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    return await service.create_offer(
        repo=repo,
        auth=auth,
        payload=payload,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )


@offers_router.patch(
    "/{offer_id}",
    response_model=OfferOut,
    responses={
        401: {"description": "Authentication required"},
        403: {"description": "Forbidden or CSRF failed"},
        404: {"description": "Not found"},
        422: {"description": "Validation failed"},
    },
)
async def update_offer(
    offer_id: uuid.UUID,
    payload: OfferUpdateIn,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("catalog:write")),
    repo: CatalogRepository = Depends(get_catalog_repository),
    service: CatalogService = Depends(get_catalog_service),
    settings: Settings = Depends(get_app_settings),
) -> OfferOut:
    """Update an existing offer within the active organization."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    return await service.update_offer(
        repo=repo,
        auth=auth,
        offer_id=offer_id,
        payload=payload,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )


@offers_router.delete(
    "/{offer_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={401: {"description": "Authentication required"}, 404: {"description": "Not found"}},
)
async def delete_offer(
    offer_id: uuid.UUID,
    request: Request,
    auth: AuthenticatedSession = Depends(require_permission("catalog:write")),
    repo: CatalogRepository = Depends(get_catalog_repository),
    service: CatalogService = Depends(get_catalog_service),
    settings: Settings = Depends(get_app_settings),
) -> Response:
    """Delete an offer within the active organization."""
    verify_csrf_and_origin(
        request,
        expected_csrf_hash=auth.session.csrf_token_hash,
        settings=settings,
    )
    await service.delete_offer(
        repo=repo,
        auth=auth,
        offer_id=offer_id,
        request_id=get_request_id(request),
        client_ip=_resolved_ip(request, settings),
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
