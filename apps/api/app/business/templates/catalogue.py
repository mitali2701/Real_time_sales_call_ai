"""Canonical seeded v1.0.0 industry templates aligned with Blueprint Section 10."""

from __future__ import annotations

from typing import Any

from app.business.templates.schema import IndustryTemplateDefinition

_CLASS_A_SPECS: list[dict[str, Any]] = [
    {
        "schema_version": "2026-01",
        "slug": "general",
        "version": "1.0.0",
        "name": "General Sales and Customer Support",
        "description": (
            "Default multi-industry sales and support template with flexible owner-defined "
            "offerings, baseline grounding rules, and standard lead/ticket lifecycle."
        ),
        "support_class": "class_a",
        "compliance_notice": None,
        "intents": [
            {
                "code": "product_enquiry",
                "label": "Product or Service Enquiry",
                "description": "Customer asks about available products, services, or pricing.",
                "category": "sales",
            },
            {
                "code": "qualification",
                "label": "Requirement Qualification",
                "description": "Customer shares requirements, budget, or timeline.",
                "category": "sales",
            },
            {
                "code": "support_issue",
                "label": "Customer Support Request",
                "description": "Customer requests help, troubleshooting, or policy clarification.",
                "category": "support",
            },
            {
                "code": "human_handoff",
                "label": "Human Escalation Request",
                "description": "Customer requests or triggers escalation to a human specialist.",
                "category": "general",
            },
        ],
        "product_schema": {
            "type": "object",
            "properties": {
                "category": {"type": "string", "title": "Category", "minLength": 2},
                "summary": {"type": "string", "title": "Summary", "minLength": 4},
                "pricing_note": {"type": "string", "title": "Pricing Note"},
                "availability": {"type": "string", "title": "Availability"},
            },
            "required": ["category", "summary"],
            "additionalProperties": True,
        },
        "entity_types": [
            {
                "name": "budget",
                "label": "Budget",
                "value_type": "currency",
                "description": "Stated customer budget or spend range.",
                "required_for_summary": True,
            },
            {
                "name": "requirement",
                "label": "Primary Need",
                "value_type": "string",
                "description": "Core business or customer requirement.",
                "required_for_summary": True,
            },
            {
                "name": "timeline",
                "label": "Target Timeline",
                "value_type": "date",
                "description": "Expected purchase or resolution timeframe.",
                "required_for_summary": False,
            },
        ],
        "pipeline_stages": [
            {"key": "new", "label": "New Enquiry", "order": 1, "terminal": False},
            {"key": "qualified", "label": "Qualified", "order": 2, "terminal": False},
            {"key": "follow_up", "label": "Follow-Up Scheduled", "order": 3, "terminal": False},
            {"key": "won", "label": "Converted", "order": 4, "terminal": True},
            {"key": "closed_lost", "label": "Closed", "order": 5, "terminal": True},
        ],
        "qualification_rules": {
            "required_fields": ["requirement"],
            "optional_fields": ["budget", "timeline"],
            "minimum_score": 50,
        },
        "kb_structure": [
            {
                "kind": "faq",
                "title": "General Offerings FAQ",
                "required": True,
                "description": "Approved answers for common customer enquiries.",
            },
            {
                "kind": "policy",
                "title": "Service and Support Policy",
                "required": True,
                "description": "Refund, escalation, and SLA terms.",
            },
        ],
        "prompt_fragments": {
            "tone": "Clear, helpful, and strictly grounded in verified organization records.",
            "terminology": ["offering", "policy", "support team", "follow-up"],
            "do_instructions": [
                "Answer product and pricing questions strictly from verified catalogue entries.",
                "Cite verified knowledge base sections for policy explanations.",
            ],
            "do_not_instructions": [
                "Never invent prices, discounts, warranties, or delivery commitments.",
                "Never answer outside verified knowledge or catalogue records.",
            ],
            "fallback_message": (
                "I could not find verified information on that in our knowledge base. "
                "Let me connect you with our team to assist further."
            ),
        },
        "escalation_rules": [
            {
                "code": "insufficient_grounding",
                "trigger": "Query falls below knowledge confidence threshold.",
                "priority": "medium",
                "handoff_message": "Connecting you with a specialist for an accurate answer.",
                "target_role": "support",
            },
            {
                "code": "explicit_human_request",
                "trigger": "Customer asks to speak to a human representative.",
                "priority": "high",
                "handoff_message": "Routing your request directly to an available team member.",
                "target_role": "sales",
            },
        ],
        "kpis": [
            {
                "key": "conversations_total",
                "label": "Total Conversations",
                "metric_id": "conversations_total",
                "aggregation": "count",
                "unit": "calls",
            },
            {
                "key": "qualified_leads",
                "label": "Qualified Leads",
                "metric_id": "qualified_leads_total",
                "aggregation": "count",
                "unit": "leads",
            },
            {
                "key": "resolution_rate",
                "label": "Support Resolution Rate",
                "metric_id": "resolution_rate",
                "aggregation": "rate",
                "unit": "%",
            },
        ],
        "disclaimers": [
            {
                "code": "pricing_subject_to_catalogue",
                "severity": "info",
                "text": "Quoted prices and terms are governed by active organization records.",
            }
        ],
        "sensitive_fields": [
            {
                "field": "phone",
                "classification": "pii",
                "redact_in_logs": True,
                "note": "Customer phone number.",
            },
            {
                "field": "email",
                "classification": "pii",
                "redact_in_logs": True,
                "note": "Customer email address.",
            },
        ],
        "workflow_presets": [
            {
                "key": "new_lead_follow_up",
                "name": "Lead Follow-Up Task (Class B)",
                "trigger": "lead.created",
                "action": "create_follow_up_task",
                "requires_approval": True,
                "scope_class": "class_b",
            }
        ],
    },
    {
        "schema_version": "2026-01",
        "slug": "car_showroom",
        "version": "1.0.0",
        "name": "Automotive and Car Showrooms",
        "description": (
            "Full Class A automotive retail template covering vehicle specifications, showroom "
            "branches, variant comparisons, warranty/offers knowledge, and test-drive enquiries."
        ),
        "support_class": "class_a",
        "compliance_notice": None,
        "intents": [
            {
                "code": "vehicle_enquiry",
                "label": "Vehicle Specification Enquiry",
                "description": "Customer asks about vehicle variants, fuel, seating, or features.",
                "category": "sales",
            },
            {
                "code": "variant_comparison",
                "label": "Variant Comparison",
                "description": "Customer compares models or trims against budget and usage.",
                "category": "sales",
            },
            {
                "code": "test_drive_request",
                "label": "Test Drive Request",
                "description": "Customer requests a showroom or doorstep test-drive booking.",
                "category": "booking",
            },
            {
                "code": "service_warranty",
                "label": "Warranty and Service Enquiry",
                "description": "Customer asks about service intervals, warranty, or roadside care.",
                "category": "support",
            },
            {
                "code": "finance_escalation",
                "label": "Finance and Trade-In Handoff",
                "description": "Customer requests custom financing or exchange evaluation.",
                "category": "sales",
            },
        ],
        "product_schema": {
            "type": "object",
            "properties": {
                "make": {"type": "string", "title": "Make", "minLength": 2},
                "model": {"type": "string", "title": "Model", "minLength": 1},
                "variant": {"type": "string", "title": "Variant", "minLength": 1},
                "fuel": {
                    "type": "string",
                    "title": "Fuel Type",
                    "enum": ["petrol", "diesel", "cng", "hybrid", "ev"],
                },
                "transmission": {
                    "type": "string",
                    "title": "Transmission",
                    "enum": ["manual", "automatic", "amt", "cvt", "dct"],
                },
                "body_type": {
                    "type": "string",
                    "title": "Body Type",
                    "enum": ["hatchback", "sedan", "suv", "mpv", "coupe", "pickup"],
                },
                "seats": {"type": "integer", "title": "Seats", "minimum": 2, "maximum": 12},
                "ex_showroom_price": {
                    "type": "number",
                    "title": "Ex-Showroom Price",
                    "minimum": 0,
                },
                "colors": {
                    "type": "array",
                    "title": "Available Colors",
                    "items_type": "string",
                },
            },
            "required": [
                "make",
                "model",
                "variant",
                "fuel",
                "transmission",
                "body_type",
                "seats",
                "ex_showroom_price",
            ],
            "additionalProperties": False,
        },
        "entity_types": [
            {
                "name": "budget",
                "label": "Vehicle Budget",
                "value_type": "currency",
                "description": "Target on-road or ex-showroom budget.",
                "required_for_summary": True,
            },
            {
                "name": "fuel_preference",
                "label": "Fuel Preference",
                "value_type": "enum",
                "description": "Preferred powertrain (petrol, diesel, hybrid, EV).",
                "required_for_summary": False,
            },
            {
                "name": "transmission_preference",
                "label": "Transmission Preference",
                "value_type": "enum",
                "description": "Manual or automatic preference.",
                "required_for_summary": False,
            },
            {
                "name": "showroom_branch",
                "label": "Preferred Showroom",
                "value_type": "location",
                "description": "City or branch location for test drive.",
                "required_for_summary": False,
            },
            {
                "name": "test_drive_date",
                "label": "Preferred Test Drive Date",
                "value_type": "date",
                "description": "Requested date/time window for test drive.",
                "required_for_summary": False,
            },
        ],
        "pipeline_stages": [
            {"key": "enquiry", "label": "Enquiry", "order": 1, "terminal": False},
            {"key": "shortlisted", "label": "Model Shortlisted", "order": 2, "terminal": False},
            {"key": "test_drive", "label": "Test Drive Scheduled", "order": 3, "terminal": False},
            {"key": "quotation", "label": "Quotation Shared", "order": 4, "terminal": False},
            {"key": "booked", "label": "Vehicle Booked", "order": 5, "terminal": True},
        ],
        "qualification_rules": {
            "required_fields": ["budget"],
            "optional_fields": [
                "fuel_preference",
                "transmission_preference",
                "showroom_branch",
                "test_drive_date",
            ],
            "minimum_score": 60,
        },
        "kb_structure": [
            {
                "kind": "catalog",
                "title": "Model Brochures and Variant Sheets",
                "required": True,
                "description": "Official brochures and trim comparisons.",
            },
            {
                "kind": "policy",
                "title": "Warranty, Service and Offer Terms",
                "required": True,
                "description": "Verified dealership service policies and active offers.",
            },
        ],
        "prompt_fragments": {
            "tone": "Consultative, knowledgeable showroom advisor.",
            "terminology": ["ex-showroom price", "variant", "test drive", "showroom branch"],
            "do_instructions": [
                "Match only active vehicles present in the dealership SQL catalogue.",
                "Qualify budget, fuel type, transmission, and family seating requirements.",
            ],
            "do_not_instructions": [
                "Never invent dealership discounts, exchange bonuses, or delivery dates.",
                "Never quote financing EMIs or loan approvals without human advisor confirmation.",
            ],
            "fallback_message": (
                "That specification or commercial detail is not in our verified showroom "
                "records. A sales advisor can confirm availability and offers directly."
            ),
        },
        "escalation_rules": [
            {
                "code": "finance_or_exchange",
                "trigger": "Customer requests custom loan terms or used-car exchange valuation.",
                "priority": "high",
                "handoff_message": "Transferring to a showroom finance and valuation specialist.",
                "target_role": "sales",
            }
        ],
        "kpis": [
            {
                "key": "enquiries_total",
                "label": "Showroom Enquiries",
                "metric_id": "conversations_total",
                "aggregation": "count",
                "unit": "calls",
            },
            {
                "key": "test_drive_requests",
                "label": "Test-Drive Requests",
                "metric_id": "booking_requests_total",
                "aggregation": "count",
                "unit": "requests",
            },
            {
                "key": "qualified_leads",
                "label": "Qualified Car Leads",
                "metric_id": "qualified_leads_total",
                "aggregation": "count",
                "unit": "leads",
            },
        ],
        "disclaimers": [
            {
                "code": "no_unverified_offers",
                "severity": "warning",
                "text": (
                    "Ex-showroom prices exclude registration and insurance unless listed in an "
                    "active offer. Delivery timelines require confirmation by showroom staff."
                ),
            }
        ],
        "sensitive_fields": [
            {
                "field": "exchange_reg_number",
                "classification": "pii",
                "redact_in_logs": True,
                "note": "Existing vehicle registration number for trade-in.",
            },
            {
                "field": "driver_licence",
                "classification": "restricted",
                "redact_in_logs": True,
                "note": "Do not store raw driving licence images or numbers in transcripts.",
            },
        ],
        "workflow_presets": [
            {
                "key": "test_drive_follow_up",
                "name": "Assign Test-Drive Follow-Up by Branch (Class B)",
                "trigger": "intent.test_drive_request",
                "action": "create_branch_lead_and_task",
                "requires_approval": True,
                "scope_class": "class_b",
            }
        ],
    },
    {
        "schema_version": "2026-01",
        "slug": "mobile_retail",
        "version": "1.0.0",
        "name": "Mobile and Electronics Retail",
        "description": (
            "Full Class A consumer electronics template covering device specifications, "
            "side-by-side comparisons, warranty/return terms, and store stock guidance."
        ),
        "support_class": "class_a",
        "compliance_notice": None,
        "intents": [
            {
                "code": "device_recommendation",
                "label": "Device Recommendation",
                "description": "Customer asks for phone or electronics options within budget.",
                "category": "sales",
            },
            {
                "code": "spec_comparison",
                "label": "Specification Comparison",
                "description": "Customer compares RAM, storage, camera, battery, or display.",
                "category": "sales",
            },
            {
                "code": "warranty_return",
                "label": "Warranty and Return Policy",
                "description": "Customer asks about warranty duration or exchange/return rules.",
                "category": "support",
            },
            {
                "code": "store_visit_booking",
                "label": "Store Pickup or Demo Enquiry",
                "description": "Customer wants in-store availability or accessory compatibility.",
                "category": "booking",
            },
        ],
        "product_schema": {
            "type": "object",
            "properties": {
                "brand": {"type": "string", "title": "Brand", "minLength": 2},
                "model": {"type": "string", "title": "Model", "minLength": 1},
                "ram_gb": {"type": "integer", "title": "RAM (GB)", "minimum": 1, "maximum": 128},
                "storage_gb": {
                    "type": "integer",
                    "title": "Storage (GB)",
                    "minimum": 16,
                    "maximum": 8192,
                },
                "display_inches": {
                    "type": "number",
                    "title": "Display (Inches)",
                    "minimum": 3.0,
                    "maximum": 100.0,
                },
                "battery_mah": {
                    "type": "integer",
                    "title": "Battery (mAh)",
                    "minimum": 500,
                    "maximum": 50000,
                },
                "camera_mp": {"type": "string", "title": "Camera Specs", "minLength": 2},
                "price": {"type": "number", "title": "Retail Price", "minimum": 0},
                "warranty_months": {
                    "type": "integer",
                    "title": "Warranty (Months)",
                    "minimum": 0,
                    "maximum": 120,
                },
                "stock_flag": {"type": "boolean", "title": "In Stock"},
            },
            "required": [
                "brand",
                "model",
                "ram_gb",
                "storage_gb",
                "display_inches",
                "battery_mah",
                "camera_mp",
                "price",
                "warranty_months",
            ],
            "additionalProperties": False,
        },
        "entity_types": [
            {
                "name": "budget",
                "label": "Budget",
                "value_type": "currency",
                "description": "Maximum price budget for device purchase.",
                "required_for_summary": True,
            },
            {
                "name": "priority_feature",
                "label": "Priority Feature",
                "value_type": "string",
                "description": "Key priority such as battery life, camera, or gaming.",
                "required_for_summary": False,
            },
            {
                "name": "preferred_store",
                "label": "Preferred Store",
                "value_type": "location",
                "description": "Store location preferred for pickup.",
                "required_for_summary": False,
            },
        ],
        "pipeline_stages": [
            {"key": "enquiry", "label": "Enquiry", "order": 1, "terminal": False},
            {"key": "compared", "label": "Models Compared", "order": 2, "terminal": False},
            {"key": "reserved", "label": "Store Visit Reserved", "order": 3, "terminal": False},
            {"key": "purchased", "label": "Purchased", "order": 4, "terminal": True},
        ],
        "qualification_rules": {
            "required_fields": ["budget"],
            "optional_fields": ["priority_feature", "preferred_store"],
            "minimum_score": 55,
        },
        "kb_structure": [
            {
                "kind": "catalog",
                "title": "Device Spec Sheets & Compatibility",
                "required": True,
                "description": "Verified hardware specs and charger/case compatibility.",
            },
            {
                "kind": "policy",
                "title": "Return, Exchange and Warranty Terms",
                "required": True,
                "description": "Dead-on-arrival replacement and manufacturer warranty process.",
            },
        ],
        "prompt_fragments": {
            "tone": "Accurate, concise tech retail advisor.",
            "terminology": ["RAM", "storage", "battery capacity", "warranty window"],
            "do_instructions": [
                "Compare only catalogue devices using stored SQL attributes.",
                "Always state stored price alongside its current catalogue status.",
            ],
            "do_not_instructions": [
                "Never invent synthetic benchmark scores, battery hours, or unverified specs.",
                "Never promise trade-in values before store device inspection.",
            ],
            "fallback_message": (
                "That hardware spec or warranty clause is not in our verified retail base. "
                "Let me route you to a store specialist."
            ),
        },
        "escalation_rules": [
            {
                "code": "warranty_claim",
                "trigger": "Customer reports defective unit or warranty service claim.",
                "priority": "high",
                "handoff_message": "Creating a support ticket for store warranty verification.",
                "target_role": "support",
            }
        ],
        "kpis": [
            {
                "key": "enquiries_total",
                "label": "Device Enquiries",
                "metric_id": "conversations_total",
                "aggregation": "count",
                "unit": "calls",
            },
            {
                "key": "objections_mix",
                "label": "Feature Objections",
                "metric_id": "objection_count",
                "aggregation": "count",
                "unit": "events",
            },
            {
                "key": "lead_conversion_rate",
                "label": "Store Visit Conversion",
                "metric_id": "lead_conversion_rate",
                "aggregation": "rate",
                "unit": "%",
            },
        ],
        "disclaimers": [
            {
                "code": "price_as_of_timestamp",
                "severity": "info",
                "text": (
                    "Device prices reflect current catalogue records and are subject "
                    "to active store offers."
                ),
            }
        ],
        "sensitive_fields": [
            {
                "field": "imei",
                "classification": "sensitive",
                "redact_in_logs": True,
                "note": (
                    "Avoid collecting device IMEI numbers unless needed for verified "
                    "warranty claims."
                ),
            }
        ],
        "workflow_presets": [
            {
                "key": "warranty_ticket_create",
                "name": "Warranty Enquiry to Support Ticket (Class B)",
                "trigger": "intent.warranty_return",
                "action": "create_support_ticket",
                "requires_approval": True,
                "scope_class": "class_b",
            }
        ],
    },
]


def _seed_class_b_template(
    *,
    slug: str,
    name: str,
    description: str,
    compliance_notice: str | None,
    product_props: dict[str, dict[str, Any]],
    required_props: list[str],
    intents: list[dict[str, str]],
    entities: list[dict[str, Any]],
    req_entities: list[str],
    kb_sections: list[dict[str, Any]],
    tone: str,
    terminology: list[str],
    do_not: list[str],
    disclaimers: list[dict[str, str]],
    sensitive_fields: list[dict[str, Any]],
    escalation_code: str,
    escalation_trigger: str,
    kpi_metric: str = "conversations_total",
) -> dict[str, Any]:
    return {
        "schema_version": "2026-01",
        "slug": slug,
        "version": "1.0.0",
        "name": name,
        "description": description,
        "support_class": "class_b",
        "compliance_notice": compliance_notice,
        "intents": intents,
        "product_schema": {
            "type": "object",
            "properties": product_props,
            "required": required_props,
            "additionalProperties": False,
        },
        "entity_types": entities,
        "pipeline_stages": [
            {"key": "new", "label": "New", "order": 1, "terminal": False},
            {"key": "in_review", "label": "In Review", "order": 2, "terminal": False},
            {"key": "resolved", "label": "Completed", "order": 3, "terminal": True},
        ],
        "qualification_rules": {
            "required_fields": req_entities,
            "optional_fields": [e["name"] for e in entities if e["name"] not in req_entities],
            "minimum_score": 50,
        },
        "kb_structure": kb_sections,
        "prompt_fragments": {
            "tone": tone,
            "terminology": terminology,
            "do_instructions": [
                "Use only verified catalogue attributes and cited knowledge documents."
            ],
            "do_not_instructions": do_not,
            "fallback_message": (
                "I do not have verified information for that request in the knowledge base. "
                "I will escalate this to an authorized staff member."
            ),
        },
        "escalation_rules": [
            {
                "code": escalation_code,
                "trigger": escalation_trigger,
                "priority": "high",
                "handoff_message": "Escalating request to authorized staff.",
                "target_role": "support",
            }
        ],
        "kpis": [
            {
                "key": f"{slug}_volume",
                "label": f"{name} Volume",
                "metric_id": kpi_metric,
                "aggregation": "count",
                "unit": "records",
            }
        ],
        "disclaimers": disclaimers,
        "sensitive_fields": sensitive_fields,
        "workflow_presets": [
            {
                "key": f"{slug}_escalate",
                "name": f"{name} Review Follow-Up (Class B)",
                "trigger": "escalation.triggered",
                "action": "create_follow_up_task",
                "requires_approval": True,
                "scope_class": "class_b",
            }
        ],
    }


_CLASS_B_SPECS: list[dict[str, Any]] = [
    _seed_class_b_template(
        slug="ecommerce",
        name="E-Commerce",
        description="Seeded Class B template for online store SKUs, shipping, and returns.",
        compliance_notice=None,
        product_props={
            "category": {"type": "string", "title": "Category", "minLength": 2},
            "shipping_tier": {
                "type": "string",
                "title": "Shipping Tier",
                "enum": ["standard", "express", "digital"],
            },
            "return_days": {"type": "integer", "title": "Return Window (Days)", "minimum": 0},
            "in_stock": {"type": "boolean", "title": "In Stock"},
        },
        required_props=["category", "shipping_tier", "return_days"],
        intents=[
            {
                "code": "order_status",
                "label": "Order Status Enquiry",
                "description": "Customer asks about shipment or delivery state.",
                "category": "support",
            },
            {
                "code": "return_policy",
                "label": "Returns and Refunds",
                "description": "Customer asks about return eligibility or refund timelines.",
                "category": "support",
            },
        ],
        entities=[
            {
                "name": "order_reference",
                "label": "Order ID Reference",
                "value_type": "string",
                "description": "Order reference identifier (never payment credentials).",
                "required_for_summary": True,
            },
            {
                "name": "delivery_pincode",
                "label": "Delivery Area",
                "value_type": "location",
                "description": "Postal code or city for shipping eligibility.",
                "required_for_summary": False,
            },
        ],
        req_entities=["order_reference"],
        kb_sections=[
            {
                "kind": "policy",
                "title": "Shipping and Returns Policy",
                "required": True,
                "description": "Delivery windows, return eligibility, and size guides.",
            }
        ],
        tone="Prompt, helpful e-commerce support specialist.",
        terminology=["SKU", "return window", "shipment reference"],
        do_not=[
            "Never expose order status without verified customer identity integration.",
            "Never request or log credit/debit card numbers.",
        ],
        disclaimers=[
            {
                "code": "no_payment_card_data",
                "severity": "warning",
                "text": "Do not enter payment card numbers or banking PINs into chat messages.",
            }
        ],
        sensitive_fields=[
            {
                "field": "shipping_address",
                "classification": "pii",
                "redact_in_logs": True,
                "note": "Customer delivery address.",
            }
        ],
        escalation_code="delayed_or_disputed_order",
        escalation_trigger="Delayed delivery outside SLA or high-value dispute.",
        kpi_metric="tickets_created_total",
    ),
    _seed_class_b_template(
        slug="education",
        name="Education and Institutes",
        description="Seeded Class B template for courses, eligibility, fees, and admissions.",
        compliance_notice="Guidance only; admission eligibility is verified by admissions staff.",
        product_props={
            "level": {
                "type": "string",
                "title": "Level",
                "enum": ["certificate", "diploma", "undergraduate", "postgraduate"],
            },
            "duration_months": {"type": "integer", "title": "Duration (Months)", "minimum": 1},
            "mode": {
                "type": "string",
                "title": "Delivery Mode",
                "enum": ["online", "campus", "hybrid"],
            },
            "tuition_fee": {"type": "number", "title": "Tuition Fee", "minimum": 0},
        },
        required_props=["level", "duration_months", "mode", "tuition_fee"],
        intents=[
            {
                "code": "course_enquiry",
                "label": "Course Information",
                "description": "Prospect asks about curriculum, intake dates, or fees.",
                "category": "sales",
            },
            {
                "code": "counselling_booking",
                "label": "Counselling Request",
                "description": "Prospect asks to schedule an academic counselling session.",
                "category": "booking",
            },
        ],
        entities=[
            {
                "name": "target_course",
                "label": "Target Course",
                "value_type": "string",
                "description": "Requested academic program.",
                "required_for_summary": True,
            },
            {
                "name": "intake_term",
                "label": "Intake Term",
                "value_type": "date",
                "description": "Expected start cohort date.",
                "required_for_summary": False,
            },
        ],
        req_entities=["target_course"],
        kb_sections=[
            {
                "kind": "manual",
                "title": "Course Prospectus & Fee Schedule",
                "required": True,
                "description": "Approved eligibility rules, tuition, and intake dates.",
            }
        ],
        tone="Informative, encouraging academic counsellor.",
        terminology=["intake", "eligibility criteria", "tuition fee"],
        do_not=[
            "Never promise guaranteed admission or unapproved scholarships.",
            "Obtain guardian consent where required for minors.",
        ],
        disclaimers=[
            {
                "code": "no_admission_guarantee",
                "severity": "info",
                "text": (
                    "Final eligibility and scholarship decisions rest with the "
                    "admissions board."
                ),
            }
        ],
        sensitive_fields=[
            {
                "field": "minor_guardian_contact",
                "classification": "restricted",
                "redact_in_logs": True,
                "note": "Applicant minor and guardian details require explicit consent.",
            }
        ],
        escalation_code="counsellor_handoff",
        escalation_trigger="Eligibility edge case or scholarship enquiry.",
        kpi_metric="booking_requests_total",
    ),
    _seed_class_b_template(
        slug="real_estate",
        name="Real Estate",
        description="Seeded Class B template for property listings, localities, and site visits.",
        compliance_notice="Listing data is informational only and not legal title advice.",
        product_props={
            "property_type": {
                "type": "string",
                "title": "Property Type",
                "enum": ["apartment", "villa", "plot", "commercial"],
            },
            "area_sqft": {"type": "number", "title": "Area (Sq Ft)", "minimum": 100},
            "locality": {"type": "string", "title": "Locality", "minLength": 2},
            "listing_price": {"type": "number", "title": "Listing Price", "minimum": 0},
        },
        required_props=["property_type", "area_sqft", "locality", "listing_price"],
        intents=[
            {
                "code": "property_match",
                "label": "Property Listing Search",
                "description": "Buyer asks for properties matching locality, size, or budget.",
                "category": "sales",
            },
            {
                "code": "site_visit_request",
                "label": "Site Visit Request",
                "description": "Buyer requests an agent-guided site visit.",
                "category": "booking",
            },
        ],
        entities=[
            {
                "name": "locality",
                "label": "Preferred Locality",
                "value_type": "location",
                "description": "Preferred neighborhood or transit proximity.",
                "required_for_summary": True,
            },
            {
                "name": "budget",
                "label": "Budget",
                "value_type": "currency",
                "description": "Maximum property budget.",
                "required_for_summary": False,
            },
        ],
        req_entities=["locality"],
        kb_sections=[
            {
                "kind": "catalog",
                "title": "Project Brochures & Approvals",
                "required": True,
                "description": "RERA registration numbers, payment plans, and amenities.",
            }
        ],
        tone="Professional real estate advisor.",
        terminology=["locality", "carpet area", "site visit", "RERA reference"],
        do_not=[
            "Never make legal title guarantees or promise investment appreciation returns."
        ],
        disclaimers=[
            {
                "code": "no_investment_advice",
                "severity": "warning",
                "text": (
                    "Listings do not constitute legal title verification or investment "
                    "return advice."
                ),
            }
        ],
        sensitive_fields=[
            {
                "field": "buyer_contact",
                "classification": "pii",
                "redact_in_logs": True,
                "note": "Buyer phone/email requires callback consent.",
            }
        ],
        escalation_code="legal_or_negotiation",
        escalation_trigger="Legal title question or commercial price negotiation.",
        kpi_metric="qualified_leads_total",
    ),
    _seed_class_b_template(
        slug="healthcare_admin",
        name="Healthcare Administration",
        description=(
            "Seeded Class B administrative scheduling template only. Not approved for "
            "diagnosis, clinical triage, or production PHI without legal/security review."
        ),
        compliance_notice=(
            "Class E regulated vertical: requires legal, HIPAA/local privacy, and security "
            "review before real patient data. No diagnosis, triage, dosage, or clinical advice."
        ),
        product_props={
            "department": {"type": "string", "title": "Department", "minLength": 2},
            "slot_window": {"type": "string", "title": "Published Availability Window"},
            "consultation_fee": {"type": "number", "title": "Published Fee", "minimum": 0},
        },
        required_props=["department", "consultation_fee"],
        intents=[
            {
                "code": "appointment_admin",
                "label": "Administrative Appointment Request",
                "description": "Visitor asks for published clinic hours or appointment requests.",
                "category": "booking",
            },
            {
                "code": "clinical_escalation",
                "label": "Clinical / Emergency Escalation",
                "description": (
                    "Caller mentions symptoms or clinical advice (immediate escalation)."
                ),
                "category": "compliance",
            },
        ],
        entities=[
            {
                "name": "department",
                "label": "Department",
                "value_type": "string",
                "description": "Administrative clinic department name.",
                "required_for_summary": True,
            },
            {
                "name": "preferred_day",
                "label": "Preferred Date",
                "value_type": "date",
                "description": "Requested day for staff callback.",
                "required_for_summary": False,
            },
        ],
        req_entities=["department"],
        kb_sections=[
            {
                "kind": "policy",
                "title": "Clinic Hours, Billing Contacts & Prep Sheets",
                "required": True,
                "description": "Provider-supplied non-clinical administrative policies.",
            }
        ],
        tone="Calm, polite administrative coordinator.",
        terminology=["front desk", "published availability", "administrative request"],
        do_not=[
            "Never give medical diagnosis, symptom triage, dosage, or clinical advice.",
            "Never claim regulatory compliance (such as HIPAA conformance).",
            "Do not store patient symptoms or clinical notes.",
        ],
        disclaimers=[
            {
                "code": "no_medical_advice",
                "severity": "compliance",
                "text": (
                    "I cannot provide medical advice, diagnosis, or triage. If this is an "
                    "emergency, contact local emergency services immediately."
                ),
            }
        ],
        sensitive_fields=[
            {
                "field": "patient_phi",
                "classification": "restricted",
                "redact_in_logs": True,
                "note": "Avoid collecting patient health data or symptoms in free-text chat.",
            }
        ],
        escalation_code="symptom_or_emergency",
        escalation_trigger="Caller describes medical symptoms or emergency urgency.",
        kpi_metric="escalations_total",
    ),
    _seed_class_b_template(
        slug="travel_hospitality",
        name="Travel and Hospitality",
        description="Seeded Class B template for holiday packages, seasonal pricing, and quotes.",
        compliance_notice=None,
        product_props={
            "destination": {"type": "string", "title": "Destination", "minLength": 2},
            "duration_days": {"type": "integer", "title": "Duration (Days)", "minimum": 1},
            "season": {
                "type": "string",
                "title": "Season",
                "enum": ["peak", "shoulder", "off_peak", "year_round"],
            },
            "package_price": {"type": "number", "title": "Package Price", "minimum": 0},
        },
        required_props=["destination", "duration_days", "season", "package_price"],
        intents=[
            {
                "code": "package_enquiry",
                "label": "Package and Itinerary Enquiry",
                "description": "Guest asks about destination packages, dates, or inclusions.",
                "category": "sales",
            },
            {
                "code": "quote_request",
                "label": "Quote Request",
                "description": "Guest requests staff confirmation of availability and quote.",
                "category": "booking",
            },
        ],
        entities=[
            {
                "name": "destination",
                "label": "Destination",
                "value_type": "location",
                "description": "Target city or resort region.",
                "required_for_summary": True,
            },
            {
                "name": "travel_date",
                "label": "Travel Dates",
                "value_type": "date",
                "description": "Requested departure date.",
                "required_for_summary": False,
            },
        ],
        req_entities=["destination"],
        kb_sections=[
            {
                "kind": "policy",
                "title": "Itineraries & Cancellation Policy",
                "required": True,
                "description": "Stored package inclusions and refund timelines.",
            }
        ],
        tone="Warm, organized travel concierge.",
        terminology=["itinerary", "inclusions", "to be confirmed by staff"],
        do_not=[
            "Never guarantee live room/flight inventory without an authorized booking integration.",
            "Never collect passport numbers or card details in chat.",
        ],
        disclaimers=[
            {
                "code": "availability_pending_staff",
                "severity": "info",
                "text": "Package availability is confirmed by travel staff prior to booking.",
            }
        ],
        sensitive_fields=[
            {
                "field": "passport_number",
                "classification": "restricted",
                "redact_in_logs": True,
                "note": "Do not collect passport numbers in conversation transcripts.",
            }
        ],
        escalation_code="custom_itinerary",
        escalation_trigger="Group booking or visa/cancellation exception request.",
        kpi_metric="booking_requests_total",
    ),
    _seed_class_b_template(
        slug="banking_support",
        name="Banking and Financial Customer Support",
        description=(
            "Seeded Class B general FAQ template only. Requires compliance and security review "
            "prior to real financial customer usage; never accesses accounts without integration."
        ),
        compliance_notice=(
            "Class E regulated vertical: general published information only. Never gives "
            "financial advice, approves transactions, or stores account/card credentials."
        ),
        product_props={
            "product_category": {
                "type": "string",
                "title": "Product Category",
                "enum": ["savings", "cards", "loans", "transfers"],
            },
            "fee_schedule_ref": {"type": "string", "title": "Approved Fee Schedule Code"},
            "published_rate": {"type": "string", "title": "Published Rate Summary"},
        },
        required_props=["product_category", "fee_schedule_ref"],
        intents=[
            {
                "code": "fee_schedule_faq",
                "label": "Approved Fee and Product FAQ",
                "description": "Customer asks about published bank fees or grievance procedure.",
                "category": "support",
            },
            {
                "code": "fraud_or_account_escalation",
                "label": "Account / Fraud Escalation",
                "description": "Account-specific query, declined payment, or suspected fraud.",
                "category": "compliance",
            },
        ],
        entities=[
            {
                "name": "request_category",
                "label": "Support Category",
                "value_type": "string",
                "description": "High-level category (fee query, card grievance, transfer FAQ).",
                "required_for_summary": True,
            },
            {
                "name": "product_family",
                "label": "Product Family",
                "value_type": "enum",
                "description": "High-level product category (savings, cards, loans, transfers).",
                "required_for_summary": False,
            },
        ],
        req_entities=["request_category"],
        kb_sections=[
            {
                "kind": "policy",
                "title": "Approved Fee Schedules & Grievance Procedure",
                "required": True,
                "description": "Bank-approved public tariff sheets and escalation channels.",
            }
        ],
        tone="Formal, accurate, security-conscious support representative.",
        terminology=["approved fee schedule", "helpline", "grievance channel"],
        do_not=[
            "Never provide personalized financial advice or investment recommendations.",
            "Never claim authority to approve credit, waive fees, or modify accounts.",
            "Never quote interest rates outside approved knowledge documents.",
            "Never request or store full card numbers, CVV, PINs, or account numbers.",
        ],
        disclaimers=[
            {
                "code": "no_financial_advice",
                "severity": "compliance",
                "text": (
                    "General informational response only; this is not financial advice or a "
                    "commitment to approve any product or transaction."
                ),
            }
        ],
        sensitive_fields=[
            {
                "field": "account_or_card_number",
                "classification": "restricted",
                "redact_in_logs": True,
                "note": "Account numbers, PANs, and OTPs must never be stored in chat logs.",
            }
        ],
        escalation_code="fraud_or_account_specific",
        escalation_trigger="Caller reports suspected fraud or asks for account-specific status.",
        kpi_metric="escalations_total",
    ),
    _seed_class_b_template(
        slug="b2b_services",
        name="B2B Services",
        description="Seeded Class B template for service lines, BANT discovery, and proposals.",
        compliance_notice=None,
        product_props={
            "service_line": {"type": "string", "title": "Service Line", "minLength": 2},
            "pricing_model": {
                "type": "string",
                "title": "Pricing Model",
                "enum": ["fixed_scope", "retainer", "custom"],
            },
            "min_weeks": {"type": "integer", "title": "Minimum Duration (Weeks)", "minimum": 1},
        },
        required_props=["service_line", "pricing_model"],
        intents=[
            {
                "code": "discovery_call",
                "label": "B2B Discovery Enquiry",
                "description": "Prospect outlines business challenge, timeline, or scope.",
                "category": "sales",
            },
            {
                "code": "proposal_request",
                "label": "Proposal Request",
                "description": "Prospect asks for formal custom scope or statement of work.",
                "category": "sales",
            },
        ],
        entities=[
            {
                "name": "budget_band",
                "label": "Deal Budget Band",
                "value_type": "string",
                "description": "Estimated budget tier or custom scope.",
                "required_for_summary": True,
            },
            {
                "name": "decision_timeline",
                "label": "Decision Timeline",
                "value_type": "date",
                "description": "Target implementation kick-off timeline.",
                "required_for_summary": False,
            },
        ],
        req_entities=["budget_band"],
        kb_sections=[
            {
                "kind": "manual",
                "title": "Capability Decks & Security FAQ",
                "required": True,
                "description": "Approved case studies and standard service deliverables.",
            }
        ],
        tone="Consultative B2B solutions specialist.",
        terminology=["discovery", "statement of work", "account owner", "custom quote"],
        do_not=[
            "Never quote unapproved custom contract pricing or binding SLAs."
        ],
        disclaimers=[
            {
                "code": "custom_proposal_required",
                "severity": "info",
                "text": (
                    "Custom B2B pricing requires written proposal approval from the "
                    "account owner."
                ),
            }
        ],
        sensitive_fields=[
            {
                "field": "client_deck_nda",
                "classification": "sensitive",
                "redact_in_logs": True,
                "note": "Confidential client architecture details.",
            }
        ],
        escalation_code="custom_sow_pricing",
        escalation_trigger="Prospect requests custom enterprise contract or pricing.",
        kpi_metric="qualified_leads_total",
    ),
]


CANONICAL_TEMPLATES: tuple[IndustryTemplateDefinition, ...] = tuple(
    IndustryTemplateDefinition.model_validate(spec)
    for spec in [*_CLASS_A_SPECS, *_CLASS_B_SPECS]
)

CANONICAL_TEMPLATES_BY_SLUG: dict[str, IndustryTemplateDefinition] = {
    tpl.slug: tpl for tpl in CANONICAL_TEMPLATES
}


def get_canonical_template(slug: str) -> IndustryTemplateDefinition | None:
    """Return a validated canonical template definition by slug, if defined."""
    return CANONICAL_TEMPLATES_BY_SLUG.get(slug.strip().lower())


def build_default_org_settings_payload(industry_slug: str) -> dict[str, Any]:
    """Return initial snapshot, slug, and version payload for a newly created organization."""
    cleaned = industry_slug.strip().lower()
    tpl = get_canonical_template(cleaned) or CANONICAL_TEMPLATES_BY_SLUG["general"]
    return {
        "template_slug": tpl.slug,
        "template_version": tpl.version,
        "template_snapshot": tpl.model_dump(mode="json", by_alias=True),
    }
