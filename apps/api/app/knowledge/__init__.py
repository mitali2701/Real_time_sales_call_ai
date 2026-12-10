"""Knowledge ingestion, sanitization, chunking, and background indexing domain."""

from app.knowledge.router import (
    get_file_storage_backend,
    get_knowledge_repository,
    get_knowledge_service,
    knowledge_router,
)

__all__ = [
    "get_file_storage_backend",
    "get_knowledge_repository",
    "get_knowledge_service",
    "knowledge_router",
]
