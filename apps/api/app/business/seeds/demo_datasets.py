"""Synthetic per-industry demo packs & schema-validated fixtures (CNV-038, Section 10)."""

from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any

from app.business.products import CatalogRepository, DuplicateSkuError
from app.business.templates.catalogue import CANONICAL_TEMPLATES_BY_SLUG
from app.business.templates.repository import TemplateRepository
from app.config import Settings
from app.crm.repository import CrmRepository, DuplicateCustomerError
from app.knowledge.chunker import ChunkDraft
from app.knowledge.repository import KnowledgeRepository
from app.knowledge.retrieval import RetrievalRepository, build_embedding_adapter
from app.orgs.setup import DuplicateBranchError, SetupRepository


@dataclass(frozen=True, slots=True)
class SeedProductSpec:
    kind: str
    sku: str
    name: str
    description: str
    price: str
    currency: str
    attributes: dict[str, Any]


@dataclass(frozen=True, slots=True)
class SeedOfferSpec:
    sku: str
    title: str
    discount_type: str
    discount_value: str


@dataclass(frozen=True, slots=True)
class SeedKbSpec:
    title: str
    kind: str
    section: str
    content: str


@dataclass(frozen=True, slots=True)
class IndustryDemoPack:
    slug: str
    branch_name: str
    branch_city: str
    customer_name: str
    customer_email: str
    products: tuple[SeedProductSpec, ...]
    offer: SeedOfferSpec | None
    kb_docs: tuple[SeedKbSpec, ...]


CLASS_A_DEMO_PACKS: dict[str, IndustryDemoPack] = {
    "car_showroom": IndustryDemoPack(
        slug="car_showroom",
        branch_name="Apex Motors Downtown Showroom",
        branch_city="Bengaluru",
        customer_name="Rohan Deshmukh (Demo)",
        customer_email="rohan.showroom@demo.convora.invalid",
        products=(
            SeedProductSpec(
                kind="product",
                sku="CAR-SUV-X5AT",
                name="Atlas X5 Petrol Automatic SUV",
                description="5-seat petrol automatic SUV with panoramic sunroof and ADAS.",
                price="1390000.00",
                currency="INR",
                attributes={
                    "make": "Atlas",
                    "model": "X5",
                    "variant": "ZX Petrol AT",
                    "fuel": "petrol",
                    "transmission": "automatic",
                    "body_type": "suv",
                    "seats": 5,
                    "ex_showroom_price": 1390000,
                    "colors": ["Pearl White", "Graphite Grey"],
                },
            ),
            SeedProductSpec(
                kind="product",
                sku="CAR-SED-HYB2",
                name="Cityline Hybrid VX Sedan",
                description="Executive hybrid automatic sedan with ventilated seats.",
                price="1650000.00",
                currency="INR",
                attributes={
                    "make": "Cityline",
                    "model": "VX",
                    "variant": "Hybrid e-CVT",
                    "fuel": "hybrid",
                    "transmission": "cvt",
                    "body_type": "sedan",
                    "seats": 5,
                    "ex_showroom_price": 1650000,
                    "colors": ["Silver", "Obsidian Black"],
                },
            ),
        ),
        offer=SeedOfferSpec(
            sku="CAR-SUV-X5AT",
            title="Showroom Loyalty & Exchange Bonus",
            discount_type="fixed",
            discount_value="25000.00",
        ),
        kb_docs=(
            SeedKbSpec(
                title="Atlas X5 Brochure & Spec Sheet",
                kind="catalog",
                section="Powertrain & Seating",
                content=(
                    "Atlas X5 ZX Petrol Automatic is a 5-seat SUV listed at ex-showroom "
                    "INR 1390000.00 with 6 airbags, 410L boot space, and doorstep test drives."
                ),
            ),
            SeedKbSpec(
                title="Showroom Warranty & Finance Policy",
                kind="policy",
                section="Standard Warranty",
                content=(
                    "Standard vehicle warranty covers 3 years or 100,000 km. Custom loan EMI "
                    "and trade-in quotes are finalized by a showroom advisor after inspection."
                ),
            ),
        ),
    ),
    "mobile_retail": IndustryDemoPack(
        slug="mobile_retail",
        branch_name="VoltHub Flagship Electronics Store",
        branch_city="Pune",
        customer_name="Meera Iyer (Demo)",
        customer_email="meera.mobile@demo.convora.invalid",
        products=(
            SeedProductSpec(
                kind="product",
                sku="MOB-VOLT-X1",
                name="Volt X1 5G Battery Edition",
                description="Long-endurance 5G smartphone with 6000mAh battery and 50MP OIS.",
                price="21999.00",
                currency="INR",
                attributes={
                    "brand": "Volt",
                    "model": "X1 5G",
                    "ram_gb": 8,
                    "storage_gb": 128,
                    "display_inches": 6.7,
                    "battery_mah": 6000,
                    "camera_mp": "50MP + 8MP",
                    "price": 21999,
                    "warranty_months": 12,
                    "stock_flag": True,
                },
            ),
            SeedProductSpec(
                kind="product",
                sku="MOB-NOVA-PRO",
                name="Nova Ultra 5G Flagship",
                description="Pro camera flagship with 12GB RAM and 256GB UFS storage.",
                price="54999.00",
                currency="INR",
                attributes={
                    "brand": "Nova",
                    "model": "Ultra 5G",
                    "ram_gb": 12,
                    "storage_gb": 256,
                    "display_inches": 6.8,
                    "battery_mah": 5000,
                    "camera_mp": "200MP Triple",
                    "price": 54999,
                    "warranty_months": 12,
                    "stock_flag": True,
                },
            ),
        ),
        offer=SeedOfferSpec(
            sku="MOB-VOLT-X1",
            title="Store Pickup Accessory Bundle",
            discount_type="percent",
            discount_value="5.00",
        ),
        kb_docs=(
            SeedKbSpec(
                title="Smartphone Spec Comparison Sheet",
                kind="catalog",
                section="Battery & Storage",
                content=(
                    "Volt X1 5G features a 6000mAh battery, 8GB RAM, 128GB storage, 6.7-inch "
                    "AMOLED screen, and 12-month manufacturer warranty at INR 21999.00."
                ),
            ),
            SeedKbSpec(
                title="Mobile Warranty & 7-Day DOA Exchange Policy",
                kind="policy",
                section="Warranty & Returns",
                content=(
                    "Dead-on-arrival hardware defects are eligible for 7-day in-store "
                    "replacement with original box and invoice; 12-month brand warranty applies."
                ),
            ),
        ),
    ),
    "general": IndustryDemoPack(
        slug="general",
        branch_name="Headquarters Sales Desk",
        branch_city="Mumbai",
        customer_name="Arjun Verma (Demo)",
        customer_email="arjun.general@demo.convora.invalid",
        products=(
            SeedProductSpec(
                kind="service",
                sku="GEN-PRO-SUITE",
                name="CONVORA Growth Advisory Suite",
                description="Monthly team onboarding and AI playbook package.",
                price="499.00",
                currency="USD",
                attributes={
                    "category": "SaaS Advisory",
                    "summary": "Monthly onboarding and sales intelligence enablement.",
                    "availability": "immediate",
                },
            ),
        ),
        offer=None,
        kb_docs=(
            SeedKbSpec(
                title="General Service & Cancellation FAQ",
                kind="policy",
                section="Terms",
                content=(
                    "Growth Advisory plans renew monthly with 14-day advance cancellation notice."
                ),
            ),
        ),
    ),
}

# Smoke-test synthetic product payloads matching all 7 seeded Class B schemas in catalogue.py.
CLASS_B_SMOKE_FIXTURES: dict[str, SeedProductSpec] = {
    "ecommerce": SeedProductSpec(
        kind="product",
        sku="ECOM-MUG-01",
        name="Insulated Ceramic Travel Mug",
        description="Double-walled spill-resistant mug.",
        price="29.00",
        currency="USD",
        attributes={
            "category": "Drinkware",
            "shipping_tier": "express",
            "return_days": 14,
            "in_stock": True,
        },
    ),
    "education": SeedProductSpec(
        kind="service",
        sku="EDU-DS-CERT",
        name="Applied Data Analytics Certificate",
        description="12-week instructor-led cohort.",
        price="1200.00",
        currency="USD",
        attributes={
            "level": "certificate",
            "duration_months": 3,
            "mode": "hybrid",
            "tuition_fee": 1200,
        },
    ),
    "real_estate": SeedProductSpec(
        kind="product",
        sku="RE-SKY-2BHK",
        name="Skyline Gardens 2BHK Unit",
        description="East-facing residential apartment.",
        price="5800000.00",
        currency="INR",
        attributes={
            "property_type": "apartment",
            "locality": "Whitefield",
            "area_sqft": 1180,
            "listing_price": 5800000,
        },
    ),
    "healthcare_admin": SeedProductSpec(
        kind="service",
        sku="HLTH-DERM-SLOT",
        name="Dermatology Outpatient Consultation Slot",
        description="Published administrative clinic booking window.",
        price="800.00",
        currency="INR",
        attributes={
            "department": "Dermatology",
            "slot_window": "Mon-Fri 10:00-13:00",
            "consultation_fee": 800,
        },
    ),
    "travel_hospitality": SeedProductSpec(
        kind="service",
        sku="TRV-GOA-4D",
        name="Coastal Retreat 4-Day Package",
        description="Breakfast included; availability confirmed by staff.",
        price="38000.00",
        currency="INR",
        attributes={
            "destination": "Goa",
            "duration_days": 4,
            "season": "shoulder",
            "package_price": 38000,
        },
    ),
    "banking_support": SeedProductSpec(
        kind="service",
        sku="BNK-TARIFF-STD",
        name="Standard Savings Account Tariff Summary",
        description="Published fee guide reference only.",
        price="0.00",
        currency="INR",
        attributes={
            "product_category": "savings",
            "fee_schedule_ref": "TARIFF-SAV-2026",
            "published_rate": "3.5% p.a. per published notice",
        },
    ),
    "b2b_services": SeedProductSpec(
        kind="service",
        sku="B2B-CLOUD-AUDIT",
        name="Cloud Architecture Readiness Review",
        description="Fixed-scope multi-week technical assessment.",
        price="4500.00",
        currency="USD",
        attributes={
            "service_line": "Cloud Engineering",
            "pricing_model": "fixed_scope",
            "min_weeks": 4,
        },
    ),
}


@dataclass(frozen=True, slots=True)
class SeedSummary:
    org_id: uuid.UUID
    template_slug: str
    products_created: int
    offers_created: int
    kb_documents_created: int
    branches_created: int
    customers_created: int


async def seed_organization_demo_pack(
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    slug: str,
    settings: Settings,
    template_repo: TemplateRepository,
    setup_repo: SetupRepository,
    catalog_repo: CatalogRepository,
    knowledge_repo: KnowledgeRepository,
    retrieval_repo: RetrievalRepository,
    crm_repo: CrmRepository,
) -> SeedSummary:
    """Apply template snapshot and idempotently seed synthetic industry data."""
    cleaned_slug = slug.strip().lower()
    pack = CLASS_A_DEMO_PACKS.get(cleaned_slug)
    if pack is None:
        raise ValueError(f"Unsupported demo seed slug '{slug}'.")
    if cleaned_slug not in CANONICAL_TEMPLATES_BY_SLUG:
        raise ValueError(f"Unknown template '{slug}'.")

    now = datetime.now(UTC)
    tpl_def = CANONICAL_TEMPLATES_BY_SLUG.get(cleaned_slug)
    if tpl_def is None:
        raise ValueError(f"Unknown template '{slug}'.")
    await template_repo.ensure_org_settings(
        org_id=org_id,
        default_industry=cleaned_slug,
        now=now,
    )
    await template_repo.update_org_template_snapshot(
        org_id=org_id,
        template_slug=tpl_def.slug,
        template_version=tpl_def.version,
        template_snapshot=tpl_def.model_dump(mode="json", by_alias=True),
        custom_overrides={},
        now=now,
    )

    branches_created = 0
    try:
        await setup_repo.create_branch(
            org_id=org_id,
            name=pack.branch_name,
            city=pack.branch_city,
            address=f"{pack.branch_city} Demo Campus",
            phone="",
            operating_hours={"mon_sat": "09:30-19:30"},
            is_active=True,
            now=now,
        )
        branches_created = 1
    except DuplicateBranchError:
        pass

    products_created = 0
    sku_to_id: dict[str, uuid.UUID] = {}
    existing_prods, _ = await catalog_repo.list_products(
        org_id=org_id,
        q=None,
        kind=None,
        status_filter=None,
        sort="newest",
        limit=100,
        offset=0,
    )
    for ep in existing_prods:
        sku_to_id[ep.sku] = ep.id

    for spec in pack.products:
        if spec.sku in sku_to_id:
            continue
        try:
            created_p = await catalog_repo.create_product(
                org_id=org_id,
                kind=spec.kind,
                sku=spec.sku,
                name=spec.name,
                description=spec.description,
                attributes=spec.attributes,
                price=Decimal(spec.price),
                currency=spec.currency,
                product_status="active",
                created_by=actor_user_id,
                now=now,
            )
            sku_to_id[spec.sku] = created_p.id
            products_created += 1
        except DuplicateSkuError:
            pass

    offers_created = 0
    if pack.offer is not None and pack.offer.sku in sku_to_id:
        existing_offers = await catalog_repo.list_offers(
            org_id=org_id,
            product_id=sku_to_id[pack.offer.sku],
            active_only=True,
            now=now,
        )
        if not existing_offers:
            await catalog_repo.create_offer(
                org_id=org_id,
                product_id=sku_to_id[pack.offer.sku],
                title=pack.offer.title,
                description=f"Promotional offer for {pack.offer.sku}",
                discount_type=pack.offer.discount_type,
                discount_value=Decimal(pack.offer.discount_value),
                conditions={},
                valid_from=now - timedelta(days=1),
                valid_until=now + timedelta(days=90),
                is_active=True,
                now=now,
            )
            offers_created = 1

    kb_created = 0
    existing_docs = await knowledge_repo.list_documents(org_id=org_id)
    existing_titles = {d.title for d in existing_docs}
    emb_adapter = build_embedding_adapter(settings)
    for kb in pack.kb_docs:
        if kb.title in existing_titles:
            continue
        sha = hashlib.sha256(kb.content.encode("utf-8")).hexdigest()
        _file, doc, ver = await knowledge_repo.create_file_and_document_version(
            org_id=org_id,
            document_id=None,
            title=kb.title,
            kind=kb.kind,
            language="en",
            branch_id=None,
            storage_key=f"org/{org_id}/seed/{sha[:12]}.txt",
            original_filename=f"{kb.kind}.txt",
            content_type="text/plain",
            size_bytes=len(kb.content.encode("utf-8")),
            sha256=sha,
            created_by=actor_user_id,
            now=now,
        )
        chunks = await knowledge_repo.activate_version_with_chunks(
            org_id=org_id,
            document_id=doc.id,
            version_id=ver.id,
            page_count=1,
            warning_flags=[],
            chunks=[
                ChunkDraft(
                    org_id=org_id,
                    document_id=doc.id,
                    version=1,
                    chunk_index=0,
                    kind=kb.kind,
                    section=kb.section,
                    page_number=1,
                    language="en",
                    branch_id=None,
                    valid_from=None,
                    valid_until=None,
                    content=kb.content,
                    token_count=len(kb.content.split()),
                    chunk_metadata={"synthetic_seed": True, "industry": cleaned_slug},
                )
            ],
            now=now,
        )
        vecs = await emb_adapter.embed_texts([kb.content])
        await retrieval_repo.store_chunk_embeddings(
            org_id=org_id,
            model_name=emb_adapter.model_name,
            chunk_embeddings={chunks[0].id: vecs[0]},
        )
        kb_created += 1

    customers_created = 0
    try:
        await crm_repo.create_customer(
            org_id=org_id,
            full_name=pack.customer_name,
            email=pack.customer_email,
            phone="",
            source="synthetic_seed",
            owner_user_id=actor_user_id,
            preferences={"industry": cleaned_slug},
        )
        customers_created = 1
    except DuplicateCustomerError:
        pass

    return SeedSummary(
        org_id=org_id,
        template_slug=cleaned_slug,
        products_created=products_created,
        offers_created=offers_created,
        kb_documents_created=kb_created,
        branches_created=branches_created,
        customers_created=customers_created,
    )
