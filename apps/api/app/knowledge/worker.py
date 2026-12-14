"""Background PostgreSQL SKIP LOCKED knowledge ingestion worker runner & lifecycle."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import socket
import uuid
from collections.abc import Callable

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings, get_settings
from app.core.db import create_async_db_engine, create_session_factory, session_scope
from app.core.jobs import SqlJobQueueRepository
from app.knowledge.repository import SqlKnowledgeRepository
from app.knowledge.service import ChunkPostProcessor, KnowledgeIngestionService
from app.knowledge.storage import (
    FileStorageBackend,
    LocalFileStorageBackend,
    resolve_local_storage_root,
)

logger = logging.getLogger(__name__)
PostProcessorFactory = Callable[[AsyncSession], ChunkPostProcessor | None]


async def run_worker_tick(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    storage: FileStorageBackend | None = None,
    worker_id: str = "kb-worker",
    limit: int = 10,
    post_processor_factory: PostProcessorFactory | None = None,
) -> int:
    """Execute one SKIP LOCKED poll cycle cleanly inside an isolated async DB session."""
    resolved_storage = storage or LocalFileStorageBackend(
        resolve_local_storage_root(settings.storage_url)
    )
    async with session_scope(session_factory) as session:
        repo = SqlKnowledgeRepository(session)
        jobs = SqlJobQueueRepository(session)
        post_processor = (
            post_processor_factory(session) if post_processor_factory is not None else None
        )
        service = KnowledgeIngestionService(
            settings=settings,
            storage=resolved_storage,
            post_processor=post_processor,
        )
        return await service.run_worker_once(
            repo=repo,
            jobs=jobs,
            worker_id=worker_id,
            limit=limit,
        )


class KnowledgeWorker:
    """Lifecycle-managed asyncio worker polling PostgreSQL SKIP LOCKED ingestion queue."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        settings: Settings,
        storage: FileStorageBackend | None = None,
        worker_id: str | None = None,
        batch_limit: int = 10,
        poll_interval_seconds: float | None = None,
        post_processor_factory: PostProcessorFactory | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._settings = settings
        self._storage = storage or LocalFileStorageBackend(
            resolve_local_storage_root(settings.storage_url)
        )
        self._worker_id = worker_id or f"kb-{socket.gethostname()}-{uuid.uuid4().hex[:8]}"
        self._batch_limit = max(1, batch_limit)
        self._poll_interval = max(
            0.05,
            poll_interval_seconds
            if poll_interval_seconds is not None
            else settings.kb_worker_poll_interval_seconds,
        )
        self._post_processor_factory = post_processor_factory
        self._stop_event = asyncio.Event()
        self._task: asyncio.Task[None] | None = None
        self.processed_total: int = 0

    @property
    def worker_id(self) -> str:
        """Stable unique worker identifier recorded in job locks."""
        return self._worker_id

    @property
    def is_running(self) -> bool:
        """Return True while background worker task is active."""
        return self._task is not None and not self._task.done()

    async def run_once(self) -> int:
        """Claim and process up to batch_limit pending jobs in one cycle."""
        count = await run_worker_tick(
            session_factory=self._session_factory,
            settings=self._settings,
            storage=self._storage,
            worker_id=self._worker_id,
            limit=self._batch_limit,
            post_processor_factory=self._post_processor_factory,
        )
        self.processed_total += count
        return count

    async def _loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                processed = await self.run_once()
            except Exception:
                logger.exception("Knowledge ingestion worker tick failed cleanly.")
                processed = 0
            if processed >= self._batch_limit and not self._stop_event.is_set():
                continue
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._stop_event.wait(), timeout=self._poll_interval)

    def start(self) -> None:
        """Start background worker task idempotently inside the active asyncio loop."""
        if self._task is not None and not self._task.done():
            return
        self._stop_event.clear()
        self._task = asyncio.create_task(self._loop(), name=f"worker-{self._worker_id}")

    async def stop(self, timeout_seconds: float = 5.0) -> None:
        """Signal shutdown and await graceful worker completion."""
        self._stop_event.set()
        if self._task is None:
            return
        try:
            await asyncio.wait_for(self._task, timeout=timeout_seconds)
        except TimeoutError:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        finally:
            self._task = None


def build_standalone_knowledge_worker(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    storage: FileStorageBackend | None = None,
    worker_id: str | None = None,
) -> KnowledgeWorker:
    """Construct standalone KnowledgeWorker wired with configured embedding post-processor."""
    from app.knowledge.retrieval import make_embedding_post_processor_factory

    return KnowledgeWorker(
        session_factory=session_factory,
        settings=settings,
        storage=storage,
        worker_id=worker_id,
        post_processor_factory=make_embedding_post_processor_factory(settings),
    )


async def _run_cli() -> None:  # pragma: no cover
    settings = get_settings()
    db_dsn = settings.database_url.get_secret_value().strip()
    if not db_dsn:
        raise RuntimeError("DATABASE_URL must be configured to run knowledge worker.")
    engine = create_async_db_engine(
        db_dsn, app_env=settings.app_env, echo=settings.db_echo
    )
    factory = create_session_factory(engine)
    worker = build_standalone_knowledge_worker(session_factory=factory, settings=settings)
    worker.start()
    try:
        while worker.is_running:
            await asyncio.sleep(1.0)
    finally:
        await worker.stop()
        await engine.dispose()


if __name__ == "__main__":  # pragma: no cover
    asyncio.run(_run_cli())
