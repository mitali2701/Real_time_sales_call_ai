"""Application configuration loaded from environment variables."""

from __future__ import annotations

import ipaddress
import secrets
from functools import lru_cache
from ipaddress import IPv4Network, IPv6Network
from typing import Any

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed runtime settings for the CONVORA AI backend."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "CONVORA AI API"
    app_version: str = "0.1.0"
    app_env: str = Field(default="local")
    api_v1_prefix: str = "/api/v1"
    app_base_url: str = "http://localhost:5173"
    allowed_origins: str = "http://127.0.0.1:5173,http://localhost:5173"
    database_url: SecretStr = SecretStr("")
    database_url_migrations: SecretStr = SecretStr("")
    db_echo: bool = False
    secret_key: SecretStr = SecretStr("")
    session_idle_minutes: int = 60
    session_absolute_hours: int = 12
    session_cookie_secure: bool | None = None
    email_transport: str = "console"
    email_console_outbox_path: str = ""
    email_api_url: str = ""
    email_api_key: SecretStr = SecretStr("")
    email_from: str = "noreply@convora.example"
    email_verification_ttl_hours: int = 24
    email_reset_ttl_minutes: int = 15
    invitation_ttl_hours: int = 168
    data_encryption_key: SecretStr = SecretStr("")
    data_encryption_key_id: str = "dek-v1"
    data_encryption_previous_keys: SecretStr = SecretStr("")
    mfa_issuer: str = "CONVORA AI"
    mfa_step_up_ttl_seconds: int = 300
    rate_limit_mfa_limit: int = 5
    rate_limit_mfa_window_seconds: int = 300
    trusted_proxies: str = ""
    rate_limit_register_limit: int = 5
    rate_limit_register_window_seconds: int = 300
    rate_limit_login_ip_limit: int = 20
    rate_limit_login_ip_window_seconds: int = 300
    rate_limit_login_failure_threshold: int = 5
    rate_limit_login_failure_window_seconds: int = 900
    rate_limit_login_lockout_seconds: int = 60
    rate_limit_login_delay_base_seconds: float = 0.25
    rate_limit_login_delay_max_seconds: float = 2.0
    rate_limit_reset_request_limit: int = 3
    rate_limit_reset_request_window_seconds: int = 900
    rate_limit_reset_confirm_limit: int = 5
    rate_limit_reset_confirm_window_seconds: int = 900
    rate_limit_verify_resend_limit: int = 3
    rate_limit_verify_resend_window_seconds: int = 900
    rate_limit_upload_limit: int = 20
    rate_limit_upload_window_seconds: int = 60
    rate_limit_ai_limit: int = 30
    rate_limit_ai_window_seconds: int = 60
    github_oauth_enabled: bool = False
    github_oauth_client_id: str = ""
    github_oauth_client_secret: SecretStr = SecretStr("")
    github_oauth_authorize_url: str = Field(
        default="https://github.com/login/oauth/authorize"
    )
    github_oauth_token_url: str = Field(
        default="https://github.com/login/oauth/access_token"
    )
    github_oauth_api_base_url: str = Field(default="https://api.github.com")
    max_orgs_per_user: int = 3
    rate_limit_oauth_limit: int = 20
    rate_limit_oauth_window_seconds: int = 300
    rate_limit_org_create_limit: int = 5
    rate_limit_org_create_window_seconds: int = 3600
    argon2_time_cost: int = 2
    argon2_memory_cost: int = 19456
    argon2_parallelism: int = 1
    storage_url: str = ""
    max_kb_file_bytes: int = 10 * 1024 * 1024
    max_kb_pdf_pages: int = 100
    kb_parser_timeout_seconds: float = 10.0
    kb_lock_stale_seconds: int = 300
    kb_process_inline: bool = True
    kb_worker_enabled: bool = False
    kb_worker_poll_interval_seconds: float = 2.0
    max_audio_bytes: int = 50 * 1024 * 1024
    max_audio_minutes: int = 45
    audio_temp_ttl_seconds: int = 3600
    whisper_model_size: str = "small"
    whisper_fallback_model_size: str = "tiny"
    whisper_device: str = "cpu"
    whisper_compute_type: str = "int8"
    stt_backend: str = "auto"
    stt_api_url: str = ""
    stt_api_key: SecretStr | None = None
    stt_api_model: str = "whisper-large-v3-turbo"
    stt_timeout_seconds: float = 60.0
    speech_process_inline: bool = True
    ffmpeg_timeout_seconds: float = 30.0
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_allowed_private_hosts: str = "ollama,ollama-local"
    ollama_enabled: bool = True
    ollama_model: str = ""
    llm_provider: str = "ollama"
    llm_api_base_url: str = ""
    llm_api_key: SecretStr | None = None
    gemini_api_base_url: str = "https://generativelanguage.googleapis.com"
    gemini_api_key: SecretStr | None = None
    gemini_primary_model: str = "gemini-3.8-flash"
    gemini_secondary_model: str = "gemini-3.5-flash-lite"
    llm_primary_model: str = "qwen3:8b"
    llm_secondary_model: str = "gemma4:e4b"
    llm_fallback_model: str = "phi3:mini"
    llm_num_ctx: int = 8192
    llm_connect_timeout_seconds: float = 3.0
    llm_first_token_timeout_seconds: float = 20.0
    llm_total_timeout_seconds: float = 60.0
    llm_assistant_total_timeout_seconds: float = 20.0
    llm_overall_timeout_seconds: float = 42.0
    allow_cloud_inference: bool = False
    ai_daily_request_limit: int = 500
    ai_daily_token_limit: int = 500_000
    ai_circuit_failure_threshold: int = 3
    ai_circuit_open_seconds: int = 60
    ai_max_concurrent_per_model: int = 4
    ai_max_concurrent_per_org: int = 2
    embedding_model: str = "bge-m3"
    embedding_backend: str = "auto"
    embedding_dimensions: int = 1024
    rag_min_signal_threshold: float = 0.24
    rag_top_k: int = 8
    hf_token: SecretStr | None = None
    diarization_backend: str = "stub"
    diarization_model: str = "pyannote/speaker-diarization-community-1"
    diarization_min_speakers: int = 1
    diarization_max_speakers: int = 4

    @property
    def allowed_ollama_hosts(self) -> tuple[str, ...]:
        """Return lowercase private Docker/internal hostnames explicitly permitted for Ollama."""
        return tuple(
            h.strip().lower() for h in self.ollama_allowed_private_hosts.split(",") if h.strip()
        )

    @property
    def trusted_proxy_networks(self) -> tuple[IPv4Network | IPv6Network, ...]:
        """Parse comma-separated trusted proxy IPs or CIDRs, failing closed if invalid."""
        networks: list[IPv4Network | IPv6Network] = []
        for entry in self.trusted_proxies.split(","):
            cleaned = entry.strip()
            if not cleaned:
                continue
            networks.append(ipaddress.ip_network(cleaned, strict=False))
        return tuple(networks)

    @property
    def cors_origins(self) -> list[str]:
        """Return non-empty trimmed CORS origin URLs."""
        return [origin.strip() for origin in self.allowed_origins.split(",") if origin.strip()]

    @property
    def is_local_or_test(self) -> bool:
        """Return True only for local development or automated test environments."""
        return self.app_env.strip().lower() in {"local", "test"}

    @property
    def effective_cookie_secure(self) -> bool:
        """Enforce Secure cookies outside local/test; fail closed if disabled."""
        if not self.is_local_or_test:
            if self.session_cookie_secure is False:
                raise ValueError("Session cookies must be Secure outside local/test environments.")
            return True
        if self.session_cookie_secure is not None:
            return self.session_cookie_secure
        return True

    @property
    def session_cookie_name(self) -> str:
        """Return __Host-prefixed cookie name when Secure is active, dev fallback otherwise."""
        return "__Host-convora_sid" if self.effective_cookie_secure else "convora_sid"

    @property
    def oauth_cookie_name(self) -> str:
        """Return __Host-prefixed OAuth transient state cookie name when Secure is active."""
        return "__Host-convora_gh_oauth" if self.effective_cookie_secure else "convora_gh_oauth"

    @property
    def github_oauth_configured(self) -> bool:
        """Return True only when GitHub OAuth is explicitly enabled with client credentials."""
        return bool(
            self.github_oauth_enabled
            and self.github_oauth_client_id.strip()
            and self.github_oauth_client_secret.get_secret_value().strip()
        )

    @property
    def validated_secret_key(self) -> str:
        """Return signing secret, rejecting missing or placeholder keys outside local/test."""
        raw = self.secret_key.get_secret_value()
        cleaned = raw.strip()
        lowered = cleaned.lower()
        is_placeholder = (
            len(cleaned) < 32
            or lowered.startswith("local-dev-only")
            or lowered.startswith("replace-with")
        )
        if not self.is_local_or_test and is_placeholder:
            raise ValueError(
                "A non-placeholder SECRET_KEY (>= 32 chars) is required outside local/test."
            )
        if not cleaned:
            ephemeral = secrets.token_hex(32)
            self.secret_key = SecretStr(ephemeral)
            return ephemeral
        return raw

    @property
    def validated_data_encryption_key(self) -> str:
        """Return envelope encryption key, rejecting missing/short keys outside local/test."""
        cleaned = self.data_encryption_key.get_secret_value().strip()
        if not self.is_local_or_test and len(cleaned) < 32:
            raise ValueError("DATA_ENCRYPTION_KEY (>= 32 chars) is required outside local/test.")
        return cleaned or self.validated_secret_key

    @property
    def parsed_previous_data_encryption_keys(self) -> tuple[str, ...]:
        """Return validated retired DEK materials accepted during key rotation windows."""
        keys: list[str] = []
        for entry in self.data_encryption_previous_keys.get_secret_value().split(","):
            cleaned = entry.strip()
            if not cleaned:
                continue
            if len(cleaned) < 32:
                raise ValueError(
                    "Each DATA_ENCRYPTION_PREVIOUS_KEYS entry must be at least 32 characters."
                )
            keys.append(cleaned)
        return tuple(keys)

    def model_post_init(self, __context: Any) -> None:
        """Enforce safe environment defaults and forbid SQL echo logging outside local/test."""
        if not self.is_local_or_test and self.db_echo:
            raise ValueError("DB_ECHO cannot be enabled outside local/test environments.")
        if self.is_local_or_test and not self.secret_key.get_secret_value().strip():
            self.secret_key = SecretStr(secrets.token_hex(32))


@lru_cache
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()
