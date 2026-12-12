"""Local HTTP E2E FastAPI server using real routes, auth, CSRF, and in-memory persistence.

Used when running Playwright E2E locally on developer workstations without Docker/PostgreSQL;
CI runs the exact same Playwright spec against Docker Compose + PostgreSQL 16 (`e2e.yml`).
"""

from __future__ import annotations

import os
import secrets
import tempfile
from pathlib import Path

import uvicorn

from app.ai.adapters.base import LLMAdapter
from app.ai.adapters.repository import StaticModelConfigRepository
from app.ai.router import InMemoryAiUsageRepository, ModelRouter
from app.analytics.repository import InMemoryAnalyticsRepository, get_analytics_repository
from app.auth.email import ConsoleEmailSink
from app.auth.mfa import get_mfa_repository
from app.auth.router import get_auth_repository
from app.auth.security import PasswordService
from app.business.products import get_catalog_repository
from app.business.templates.router import get_template_repository
from app.config import Settings
from app.consent.router import get_consent_repository
from app.conversations.analysis import (
    get_conversation_analysis_repository,
    get_model_router,
)
from app.core.audit import get_audit_repository
from app.core.jobs import get_job_repository
from app.core.rate_limit import get_rate_limit_backend
from app.crm.repository import InMemoryCrmRepository, get_crm_repository
from app.knowledge.retrieval import get_retrieval_repository
from app.knowledge.router import get_file_storage_backend, get_knowledge_repository
from app.knowledge.storage import LocalFileStorageBackend
from app.main import create_app
from app.orgs.router import get_org_repository
from app.orgs.setup import get_setup_repository
from app.speech.diarization import get_participant_repository
from app.speech.router import get_speech_repository
from tests.auth.conftest import (
    InMemoryAuditRepository,
    InMemoryAuthRepository,
    InMemoryCatalogRepository,
    InMemoryConsentRepository,
    InMemoryConversationAnalysisRepository,
    InMemoryJobQueueRepository,
    InMemoryKnowledgeRepository,
    InMemoryMfaRepository,
    InMemoryOrgRepository,
    InMemoryParticipantRepository,
    InMemoryRateLimitBackend,
    InMemoryRetrievalRepository,
    InMemorySetupRepository,
    InMemorySpeechRepository,
    InMemoryTemplateRepository,
    _OfflineStubLLMAdapter,
)


def build_local_e2e_app(outbox_path: str, storage_dir: Path) -> object:
    """Construct the real CONVORA AI FastAPI app wired for local HTTP E2E testing."""
    app_base_url = os.getenv("APP_BASE_URL", "http://127.0.0.1:4173")
    settings = Settings(
        app_env="test",
        app_base_url=app_base_url,
        allowed_origins=f"{app_base_url},http://localhost:4173",
        secret_key=os.getenv("SECRET_KEY", secrets.token_hex(32)),
        data_encryption_key=os.getenv("DATA_ENCRYPTION_KEY", secrets.token_hex(32)),
        session_cookie_secure=False,
        email_transport="console",
        email_console_outbox_path=outbox_path,
        storage_url=f"file://{storage_dir.as_posix()}",
    )
    app = create_app(settings)
    repo = InMemoryAuthRepository()
    org_repo = InMemoryOrgRepository(repo)
    audit_repo = InMemoryAuditRepository(repo)
    mfa_repo = InMemoryMfaRepository(repo)
    template_repo = InMemoryTemplateRepository(repo)
    catalog_repo = InMemoryCatalogRepository(repo)
    job_repo = InMemoryJobQueueRepository(repo)
    knowledge_repo = InMemoryKnowledgeRepository(repo)
    retrieval_repo = InMemoryRetrievalRepository(repo)
    setup_repo = InMemorySetupRepository(repo)
    consent_repo = InMemoryConsentRepository(
        auth=repo, setup=setup_repo, knowledge=knowledge_repo
    )
    speech_repo = InMemorySpeechRepository(repo)
    analysis_repo = InMemoryConversationAnalysisRepository(repo)
    participant_repo = InMemoryParticipantRepository(speech_repo)
    ai_usage_repo = InMemoryAiUsageRepository()
    crm_repo = InMemoryCrmRepository()
    analytics_repo = InMemoryAnalyticsRepository(consent_repo=consent_repo, crm_repo=crm_repo)

    offline_adapter: LLMAdapter = _OfflineStubLLMAdapter()  # type: ignore[assignment]
    default_model_router = ModelRouter(
        settings=settings,
        primary_adapter=offline_adapter,
        secondary_adapter=offline_adapter,
        config_repo=StaticModelConfigRepository(settings=settings),
        usage_repo=ai_usage_repo,
    )
    storage = LocalFileStorageBackend(storage_dir)
    rate_limits = InMemoryRateLimitBackend()
    email_sink = ConsoleEmailSink(outbox_path=outbox_path)
    password_service = PasswordService(time_cost=2, memory_cost=19456, parallelism=1)

    app.state.email_sender = email_sink
    app.state.password_service = password_service
    app.dependency_overrides[get_auth_repository] = lambda: repo
    app.dependency_overrides[get_org_repository] = lambda: org_repo
    app.dependency_overrides[get_audit_repository] = lambda: audit_repo
    app.dependency_overrides[get_mfa_repository] = lambda: mfa_repo
    app.dependency_overrides[get_template_repository] = lambda: template_repo
    app.dependency_overrides[get_catalog_repository] = lambda: catalog_repo
    app.dependency_overrides[get_job_repository] = lambda: job_repo
    app.dependency_overrides[get_knowledge_repository] = lambda: knowledge_repo
    app.dependency_overrides[get_retrieval_repository] = lambda: retrieval_repo
    app.dependency_overrides[get_setup_repository] = lambda: setup_repo
    app.dependency_overrides[get_consent_repository] = lambda: consent_repo
    app.dependency_overrides[get_speech_repository] = lambda: speech_repo
    app.dependency_overrides[get_conversation_analysis_repository] = lambda: analysis_repo
    app.dependency_overrides[get_participant_repository] = lambda: participant_repo
    app.dependency_overrides[get_model_router] = lambda: default_model_router
    app.dependency_overrides[get_crm_repository] = lambda: crm_repo
    app.dependency_overrides[get_analytics_repository] = lambda: analytics_repo
    app.dependency_overrides[get_file_storage_backend] = lambda: storage
    app.dependency_overrides[get_rate_limit_backend] = lambda: rate_limits
    return app


def main() -> None:
    outbox = os.getenv(
        "EMAIL_CONSOLE_OUTBOX_PATH",
        str(Path(tempfile.gettempdir()) / "convora-e2e-outbox.jsonl"),
    )
    storage_dir = Path(tempfile.mkdtemp(prefix="convora_e2e_storage_"))
    host = os.getenv("E2E_API_HOST", "127.0.0.1")
    port = int(os.getenv("E2E_API_PORT", "8000"))
    app = build_local_e2e_app(outbox_path=outbox, storage_dir=storage_dir)
    uvicorn.run(app, host=host, port=port, log_level="warning")  # type: ignore[arg-type]


if __name__ == "__main__":
    main()
