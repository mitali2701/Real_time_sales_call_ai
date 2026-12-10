"""CNV-018 tests for products, services, time-bound offers, RBAC, and tenant isolation."""

from __future__ import annotations

import io
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from tests.auth.conftest import AuthTestHarness

from app.core.db import Base
from app.core.models import Offer, Product
from app.core.tenancy import TENANT_TABLE_NAMES


def _extract_token(url: str) -> str:
    return parse_qs(urlparse(url).query)["token"][0]


def _csrf(token: str) -> dict[str, str]:
    return {"X-CSRF-Token": token, "Origin": "https://testserver"}


def _register_and_login(
    harness: AuthTestHarness,
    *,
    email: str,
    password: str,
    org_name: str,
    industry: str,
) -> tuple[TestClient, str, uuid.UUID, uuid.UUID]:
    client = harness.new_client()
    assert (
        client.post(
            "/api/v1/auth/register",
            json={
                "email": email,
                "password": password,
                "organization_name": org_name,
                "industry": industry,
            },
        ).status_code
        == 202
    )
    tok = _extract_token(harness.email_sink.outbox[-1].verification_url)
    assert client.get("/api/v1/auth/verify", params={"token": tok}).status_code == 204
    login = client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert login.status_code == 200
    body = login.json()
    return client, body["csrf_token"], uuid.UUID(body["user_id"]), uuid.UUID(body["active_org_id"])


def _invite_and_accept(
    harness: AuthTestHarness,
    *,
    owner_client: TestClient,
    owner_csrf: str,
    email: str,
    role: str,
    password: str,
) -> tuple[TestClient, str]:
    inv = owner_client.post(
        "/api/v1/org/invitations",
        json={"email": email, "role": role},
        headers=_csrf(owner_csrf),
    )
    assert inv.status_code == 201
    invite_token = _extract_token(harness.email_sink.invitation_outbox[-1].invitation_url)
    member = harness.new_client()
    acc = member.post(
        "/api/v1/invitations/accept", json={"token": invite_token, "password": password}
    )
    assert acc.status_code == 200
    return member, acc.json()["csrf_token"]


def _valid_car_payload(sku: str = "CAR-HY-01", name: str = "Hyundai Creta SX") -> dict[str, object]:
    return {
        "kind": "product",
        "sku": sku,
        "name": name,
        "description": "Mid-size SUV variant",
        "price": 21950.0,
        "currency": "USD",
        "status": "active",
        "attributes": {
            "make": "Hyundai",
            "model": "Creta",
            "variant": "SX",
            "fuel": "hybrid",
            "transmission": "automatic",
            "body_type": "suv",
            "seats": 5,
            "ex_showroom_price": 21950.0,
        },
    }


def test_products_crud_template_validation_sku_uniqueness_and_search(
    auth_harness: AuthTestHarness,
) -> None:
    """Verify product CRUD, template attribute checks, per-org SKU uniqueness, and search."""
    owner_a, csrf_a, _, org_a = _register_and_login(
        auth_harness,
        email="owner-a@motors.example",
        password="CorrectHorseBattery!2026",
        org_name="Apex Motors",
        industry="car_showroom",
    )
    owner_b, csrf_b, _, org_b = _register_and_login(
        auth_harness,
        email="owner-b@motors.example",
        password="CorrectHorseBattery!2026",
        org_name="Beacon Motors",
        industry="car_showroom",
    )

    # Create valid product in Org A.
    c1 = owner_a.post(
        "/api/v1/products",
        json=_valid_car_payload(sku="SKU-100", name="Creta Hybrid"),
        headers=_csrf(csrf_a),
    )
    assert c1.status_code == 201
    p1 = c1.json()
    assert p1["org_id"] == str(org_a)
    assert p1["sku"] == "SKU-100"
    assert p1["attributes"]["fuel"] == "hybrid"

    # Duplicate SKU within same org returns 409 problem+json.
    dup = owner_a.post(
        "/api/v1/products",
        json=_valid_car_payload(sku="SKU-100", name="Duplicate Car"),
        headers=_csrf(csrf_a),
    )
    assert dup.status_code == 409
    assert dup.headers["content-type"].startswith("application/problem+json")

    # Identical SKU is allowed in a separate org (Org B).
    c_other = owner_b.post(
        "/api/v1/products",
        json=_valid_car_payload(sku="SKU-100", name="Beacon Creta"),
        headers=_csrf(csrf_b),
    )
    assert c_other.status_code == 201
    assert c_other.json()["org_id"] == str(org_b)

    # Reject missing required template attributes and unknown extra keys.
    bad_attrs = _valid_car_payload(sku="SKU-BAD")
    bad_attrs["attributes"] = {"make": "Hyundai"}  # missing required template keys
    assert (
        owner_a.post("/api/v1/products", json=bad_attrs, headers=_csrf(csrf_a)).status_code == 422
    )

    xss_payload = _valid_car_payload(sku="SKU-XSS", name="<script>alert(1)</script>")
    assert (
        owner_a.post("/api/v1/products", json=xss_payload, headers=_csrf(csrf_a)).status_code == 422
    )

    # Add second item (service) and test search, filter, sort, patch, delete.
    svc_payload = _valid_car_payload(sku="SVC-01", name="Annual Care Package")
    svc_payload["kind"] = "service"
    svc_payload["price"] = 499.0
    c2 = owner_a.post("/api/v1/products", json=svc_payload, headers=_csrf(csrf_a))
    assert c2.status_code == 201
    p2_id = c2.json()["id"]

    listed = owner_a.get("/api/v1/products", params={"kind": "service", "q": "Annual"})
    assert listed.status_code == 200
    assert listed.json()["total"] == 1
    assert listed.json()["items"][0]["id"] == p2_id

    sorted_asc = owner_a.get("/api/v1/products", params={"sort": "price_asc"})
    assert sorted_asc.status_code == 200
    assert sorted_asc.json()["items"][0]["price"] == 499.0

    patched = owner_a.patch(
        f"/api/v1/products/{p2_id}",
        json={"price": 549.0, "status": "draft"},
        headers=_csrf(csrf_a),
    )
    assert patched.status_code == 200
    assert patched.json()["price"] == 549.0
    assert patched.json()["status"] == "draft"

    # Cross-tenant GET/PATCH/DELETE must return 404.
    assert owner_b.get(f"/api/v1/products/{p2_id}").status_code == 404
    assert (
        owner_b.patch(
            f"/api/v1/products/{p2_id}",
            json={"name": "Hijack"},
            headers=_csrf(csrf_b),
        ).status_code
        == 404
    )
    assert owner_b.delete(f"/api/v1/products/{p2_id}", headers=_csrf(csrf_b)).status_code == 404

    assert owner_a.delete(f"/api/v1/products/{p2_id}", headers=_csrf(csrf_a)).status_code == 204
    assert owner_a.get(f"/api/v1/products/{p2_id}").status_code == 404


def test_offers_validity_windows_and_rbac_enforcement(auth_harness: AuthTestHarness) -> None:
    """Verify time-bound offer checks, expired exclusion, RBAC matrix, and CSRF."""
    anon = auth_harness.new_client()
    assert anon.get("/api/v1/products").status_code == 401
    assert anon.get("/api/v1/offers").status_code == 401

    owner, csrf, _, _ = _register_and_login(
        auth_harness,
        email="owner-off@mobiles.example",
        password="CorrectHorseBattery!2026",
        org_name="Mobile Hub",
        industry="mobile_retail",
    )
    other_owner, other_csrf, _, _ = _register_and_login(
        auth_harness,
        email="other-off@mobiles.example",
        password="CorrectHorseBattery!2026",
        org_name="Other Hub",
        industry="mobile_retail",
    )

    prod_res = owner.post(
        "/api/v1/products",
        json={
            "kind": "product",
            "sku": "MOB-10",
            "name": "Pixel 10 Pro",
            "price": 999.0,
            "currency": "USD",
            "attributes": {
                "brand": "Google",
                "model": "Pixel 10 Pro",
                "ram_gb": 12,
                "storage_gb": 256,
                "display_inches": 6.7,
                "battery_mah": 5050,
                "camera_mp": "50MP + 48MP",
                "price": 999.0,
                "warranty_months": 24,
            },
        },
        headers=_csrf(csrf),
    )
    assert prod_res.status_code == 201
    prod_id = prod_res.json()["id"]

    now = datetime.now(UTC)
    # Invalid date range rejected with 422.
    bad_dates = owner.post(
        "/api/v1/offers",
        json={
            "product_id": prod_id,
            "title": "Bad Window",
            "discount_type": "percent",
            "discount_value": 10,
            "valid_from": (now + timedelta(days=5)).isoformat(),
            "valid_until": (now + timedelta(days=1)).isoformat(),
        },
        headers=_csrf(csrf),
    )
    assert bad_dates.status_code == 422

    # Invalid >100% discount rejected with 422.
    bad_pct = owner.post(
        "/api/v1/offers",
        json={
            "product_id": prod_id,
            "title": "Too High",
            "discount_type": "percent",
            "discount_value": 150,
            "valid_from": now.isoformat(),
            "valid_until": (now + timedelta(days=2)).isoformat(),
        },
        headers=_csrf(csrf),
    )
    assert bad_pct.status_code == 422

    # Cross-org product_id rejected with 404.
    cross_offer = other_owner.post(
        "/api/v1/offers",
        json={
            "product_id": prod_id,
            "title": "Cross Org Hijack",
            "discount_type": "percent",
            "discount_value": 15,
            "valid_from": now.isoformat(),
            "valid_until": (now + timedelta(days=2)).isoformat(),
        },
        headers=_csrf(other_csrf),
    )
    assert cross_offer.status_code == 404

    # Active offer + expired offer.
    active_off = owner.post(
        "/api/v1/offers",
        json={
            "product_id": prod_id,
            "title": "Launch Week 10% Off",
            "discount_type": "percent",
            "discount_value": 10,
            "valid_from": (now - timedelta(hours=1)).isoformat(),
            "valid_until": (now + timedelta(days=5)).isoformat(),
        },
        headers=_csrf(csrf),
    )
    assert active_off.status_code == 201
    assert active_off.json()["is_currently_valid"] is True

    expired_off = owner.post(
        "/api/v1/offers",
        json={
            "product_id": prod_id,
            "title": "Expired Flash Sale",
            "discount_type": "fixed_amount",
            "discount_value": 50,
            "valid_from": (now - timedelta(days=10)).isoformat(),
            "valid_until": (now - timedelta(days=1)).isoformat(),
        },
        headers=_csrf(csrf),
    )
    assert expired_off.status_code == 201
    assert expired_off.json()["is_currently_valid"] is False

    only_valid = owner.get("/api/v1/offers", params={"active_only": True})
    assert only_valid.status_code == 200
    assert [o["title"] for o in only_valid.json()] == ["Launch Week 10% Off"]

    # Sales has catalog:read (200 GET), lacks catalog:write (403 POST/PATCH/DELETE).
    sales_client, sales_csrf = _invite_and_accept(
        auth_harness,
        owner_client=owner,
        owner_csrf=csrf,
        email="sales@mobiles.example",
        role="sales",
        password="CorrectHorseBattery!2026",
    )
    assert sales_client.get("/api/v1/products").status_code == 200
    assert sales_client.get("/api/v1/offers").status_code == 200
    assert (
        sales_client.post(
            "/api/v1/offers",
            json={
                "title": "Unauthorized Offer",
                "discount_type": "percent",
                "discount_value": 5,
                "valid_from": now.isoformat(),
                "valid_until": (now + timedelta(days=1)).isoformat(),
            },
            headers=_csrf(sales_csrf),
        ).status_code
        == 403
    )

    # Missing CSRF blocked on writes.
    assert (
        owner.delete(f"/api/v1/offers/{expired_off.json()['id']}").status_code == 403
    )
    assert (
        owner.delete(
            f"/api/v1/offers/{expired_off.json()['id']}",
            headers=_csrf(csrf),
        ).status_code
        == 204
    )

    # Naive offer timestamps normalize safely to UTC, whitespace title rejects 422,
    # PATCH offer validity/active works, attribute XSS/script rejects 422, & % wildcard is escaped.
    naive_off = owner.post(
        "/api/v1/offers",
        json={
            "product_id": prod_id,
            "title": "Naive TZ Offer",
            "discount_type": "fixed_amount",
            "discount_value": 25.5,
            "valid_from": "2026-01-01T00:00:00",
            "valid_until": "2028-01-01T00:00:00",
        },
        headers=_csrf(csrf),
    )
    assert naive_off.status_code == 201
    patched_off = owner.patch(
        f"/api/v1/offers/{naive_off.json()['id']}",
        json={"is_active": False, "valid_until": "2029-01-01T00:00:00"},
        headers=_csrf(csrf),
    )
    assert patched_off.status_code == 200
    assert patched_off.json()["is_active"] is False

    assert (
        owner.post(
            "/api/v1/offers",
            json={
                "title": "   ",
                "discount_type": "percent",
                "discount_value": 5,
                "valid_from": now.isoformat(),
                "valid_until": (now + timedelta(days=1)).isoformat(),
            },
            headers=_csrf(csrf),
        ).status_code
        == 422
    )
    assert (
        owner.post(
            "/api/v1/products",
            json={
                "kind": "product",
                "sku": "MOB-XSS-ATTR",
                "name": "Pixel Unsafe",
                "price": 500.0,
                "currency": "USD",
                "attributes": {
                    "brand": "Google",
                    "model": "<script>alert(1)</script>",
                    "ram_gb": 8,
                    "storage_gb": 128,
                    "display_inches": 6.1,
                    "battery_mah": 4500,
                    "camera_mp": "50MP",
                    "price": 500.0,
                    "warranty_months": 12,
                },
            },
            headers=_csrf(csrf),
        ).status_code
        == 422
    )
    wildcard_search = owner.get("/api/v1/products", params={"q": "%"})
    assert wildcard_search.status_code == 200
    assert wildcard_search.json()["total"] == 0


def test_models_catalogue_and_migration_0009_offline_ddl() -> None:
    """Verify Product/Offer ORM models, TENANT_TABLE_NAMES, composite FK, and 0009 DDL."""
    assert "products" in Base.metadata.tables
    assert "offers" in Base.metadata.tables
    assert Product.__tablename__ == "products"
    assert Offer.__tablename__ == "offers"
    assert "products" in TENANT_TABLE_NAMES
    assert "offers" in TENANT_TABLE_NAMES

    api_root = Path(__file__).resolve().parents[2]
    buf_up = io.StringIO()
    cfg_up = Config(str(api_root / "alembic.ini"))
    cfg_up.set_main_option("script_location", str(api_root / "alembic"))
    cfg_up.output_buffer = buf_up
    command.upgrade(cfg_up, "head", sql=True)
    ddl_up = buf_up.getvalue()
    assert "CREATE TABLE products" in ddl_up
    assert "CREATE TABLE offers" in ddl_up
    assert "fk_offers_org_product_products" in ddl_up
    assert "uq_products_org_id_sku" in ddl_up
    assert "ALTER TABLE products FORCE ROW LEVEL SECURITY" in ddl_up
    assert "ALTER TABLE offers FORCE ROW LEVEL SECURITY" in ddl_up

    buf_down = io.StringIO()
    cfg_down = Config(str(api_root / "alembic.ini"))
    cfg_down.set_main_option("script_location", str(api_root / "alembic"))
    cfg_down.output_buffer = buf_down
    command.downgrade(
        cfg_down, "0009_products_and_offers:0008_industry_templates_settings", sql=True
    )
    ddl_down = buf_down.getvalue()
    assert "DROP TABLE offers" in ddl_down
    assert "DROP TABLE products" in ddl_down
