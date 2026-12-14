"""CLI utility to idempotently seed synthetic industry demo packs (CNV-043)."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import uuid
from collections.abc import Sequence

from app.business.products import SqlCatalogRepository
from app.business.seeds.demo_datasets import (
    CLASS_A_DEMO_PACKS,
    CLASS_B_SMOKE_FIXTURES,
    SeedSummary,
    seed_organization_demo_pack,
)
from app.business.templates.repository import SqlTemplateRepository
from app.config import Settings, get_settings
from app.core.db import create_async_db_engine, create_session_factory
from app.core.tenancy import tenant_session_scope
from app.crm.repository import SqlCrmRepository
from app.knowledge.repository import SqlKnowledgeRepository
from app.knowledge.retrieval import SqlRetrievalRepository
from app.orgs.setup import SqlSetupRepository


async def run_seed_for_org(
    *,
    org_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    industry: str,
    settings: Settings,
) -> SeedSummary:
    """Execute idempotent synthetic demo seeding inside an org-scoped Postgres transaction."""
    dsn = (
        settings.database_url.get_secret_value().strip()
        or settings.database_url_migrations.get_secret_value().strip()
    )
    if not dsn:
        raise RuntimeError("DATABASE_URL (or DATABASE_URL_MIGRATIONS) must be configured.")

    engine = create_async_db_engine(dsn, app_env=settings.app_env, echo=False)
    factory = create_session_factory(engine)
    try:
        async with tenant_session_scope(factory, org_id=org_id) as session:
            summary = await seed_organization_demo_pack(
                org_id=org_id,
                actor_user_id=actor_user_id,
                slug=industry,
                settings=settings,
                template_repo=SqlTemplateRepository(session),
                setup_repo=SqlSetupRepository(session),
                catalog_repo=SqlCatalogRepository(session),
                knowledge_repo=SqlKnowledgeRepository(session),
                retrieval_repo=SqlRetrievalRepository(session),
                crm_repo=SqlCrmRepository(session),
            )
            await session.commit()
            return summary
    finally:
        await engine.dispose()


def build_parser() -> argparse.ArgumentParser:
    """Construct CLI parser for synthetic demo pack seeding."""
    parser = argparse.ArgumentParser(
        prog="python -m app.business.seeds",
        description="Seed synthetic Class A industry demo data for CONVORA AI.",
    )
    parser.add_argument(
        "--list-industries",
        action="store_true",
        help="List supported Class A demo packs and Class B fixture slugs.",
    )
    parser.add_argument("--org-id", type=uuid.UUID, help="Target organization UUID.")
    parser.add_argument("--actor-user-id", type=uuid.UUID, help="Actor/creator user UUID.")
    parser.add_argument(
        "--industry",
        default="car_showroom",
        help=f"Industry pack slug ({', '.join(sorted(CLASS_A_DEMO_PACKS))}).",
    )
    return parser


def main(argv: Sequence[str] | None = None, *, settings: Settings | None = None) -> int:
    """CLI entrypoint returning process exit status."""
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    if args.list_industries:
        payload = {
            "class_a_packs": sorted(CLASS_A_DEMO_PACKS.keys()),
            "class_b_fixtures": sorted(CLASS_B_SMOKE_FIXTURES.keys()),
        }
        print(json.dumps(payload, indent=2))
        return 0

    if args.org_id is None or args.actor_user_id is None:
        parser.error("--org-id and --actor-user-id are required unless --list-industries is set.")

    resolved = settings or get_settings()
    summary = asyncio.run(
        run_seed_for_org(
            org_id=args.org_id,
            actor_user_id=args.actor_user_id,
            industry=args.industry,
            settings=resolved,
        )
    )
    print(
        json.dumps(
            {
                "org_id": str(summary.org_id),
                "template_slug": summary.template_slug,
                "products_created": summary.products_created,
                "offers_created": summary.offers_created,
                "kb_documents_created": summary.kb_documents_created,
                "branches_created": summary.branches_created,
                "customers_created": summary.customers_created,
            },
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
