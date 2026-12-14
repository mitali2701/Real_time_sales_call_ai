"""Provider-neutral LLM adapter interfaces and private-network Ollama implementation."""

from app.ai.adapters.base import (
    AdapterHealthStatus,
    LLMAdapter,
    LLMAdapterError,
    LLMConfigurationError,
    LLMGenerateRequest,
    LLMGenerateResult,
    LLMStructuredOutputError,
    LLMTimeoutError,
    LLMUnavailableError,
    LLMUnsafeUrlError,
    validate_private_ollama_url,
    validate_public_https_endpoint,
)
from app.ai.adapters.health import (
    AiHealthOut,
    ai_health_router,
    get_llm_adapter,
    get_model_config_repository,
    resolve_task_model_config,
)
from app.ai.adapters.ollama import (
    DeterministicStubLLMAdapter,
    OllamaHttpLLMAdapter,
    StubCallRecord,
    build_llm_adapter,
)
from app.ai.adapters.openai_compat import OpenAICompatibleLLMAdapter
from app.ai.adapters.repository import (
    ModelConfigRecord,
    ModelConfigRepository,
    SqlModelConfigRepository,
    StaticModelConfigRepository,
    default_model_config_for_task,
)

__all__ = [
    "AdapterHealthStatus",
    "AiHealthOut",
    "DeterministicStubLLMAdapter",
    "LLMAdapter",
    "LLMAdapterError",
    "LLMConfigurationError",
    "LLMGenerateRequest",
    "LLMGenerateResult",
    "LLMStructuredOutputError",
    "LLMTimeoutError",
    "LLMUnavailableError",
    "LLMUnsafeUrlError",
    "ModelConfigRecord",
    "ModelConfigRepository",
    "OllamaHttpLLMAdapter",
    "OpenAICompatibleLLMAdapter",
    "SqlModelConfigRepository",
    "StaticModelConfigRepository",
    "StubCallRecord",
    "ai_health_router",
    "build_llm_adapter",
    "default_model_config_for_task",
    "get_llm_adapter",
    "get_model_config_repository",
    "resolve_task_model_config",
    "validate_private_ollama_url",
    "validate_public_https_endpoint",
]
