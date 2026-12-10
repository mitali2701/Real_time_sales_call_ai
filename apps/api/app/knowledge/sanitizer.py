"""Upload signature validation, hidden/zero-width sanitization, and injection flagging (S-04)."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from app.errors import ProblemError

ZERO_WIDTH_RE = re.compile(r"[\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufeff]")
CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")

_INJECTION_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "ignore_instructions",
        re.compile(r"\bignore\s+(?:all\s+|any\s+|previous\s+){1,3}instructions?\b", re.IGNORECASE),
    ),
    (
        "system_prompt_probe",
        re.compile(
            r"\b(?:system\s+prompt|developer\s+instructions?|reveal\s+prompt)\b",
            re.IGNORECASE,
        ),
    ),
    (
        "role_override",
        re.compile(
            r"\b(?:you\s+are\s+now\s+|disregard\s+previous|bypass\s+safety|"
            r"override\s+rules|act\s+as\s+(?:root|admin|system))\b",
            re.IGNORECASE,
        ),
    ),
    (
        "chat_delimiter_injection",
        re.compile(r"(?:<\|im_start\|>|<\|system\|>|\[INST\]|<<SYS>>)", re.IGNORECASE),
    ),
)

_BINARY_SIGNATURES: tuple[bytes, ...] = (
    b"MZ",
    b"\x7fELF",
    b"\xca\xfe\xba\xbe",
    b"\xcf\xfa\xed\xfe",
    b"#!/",
)

EXTENSION_TO_MIME: dict[str, str] = {
    "pdf": "application/pdf",
    "txt": "text/plain",
}


class UploadRejectedError(ProblemError):
    """Raised on malformed, oversized, encrypted, or disallowed upload content."""

    def __init__(self, *, status: int = 415, detail: str) -> None:
        super().__init__(
            status=status,
            title="Upload rejected",
            detail=detail,
            problem_type="upload-rejected",
        )


def sanitize_filename(raw_name: str | None) -> str:
    """Validate client filename without allowing path traversal or empty segments."""
    if not raw_name or "\x00" in raw_name:
        raise UploadRejectedError(status=400, detail="Invalid filename.")
    if ".." in raw_name or "/" in raw_name or "\\" in raw_name:
        raise UploadRejectedError(
            status=400, detail="Filename must not contain directory traversal or separators."
        )
    base = os.path.basename(raw_name).strip()
    if not base or "." not in base:
        raise UploadRejectedError(status=400, detail="Filename must include an allowed extension.")
    return base[:255]


def detect_extension_and_verify_signature(
    *,
    filename: str,
    raw_bytes: bytes,
    max_file_bytes: int,
    allowed_extensions: frozenset[str] = frozenset({"pdf", "txt"}),
) -> tuple[str, str]:
    """Verify file size, extension, and actual magic bytes rather than trusting headers."""
    if len(raw_bytes) == 0:
        raise UploadRejectedError(status=400, detail="Uploaded file is empty (0 bytes).")
    if len(raw_bytes) > max_file_bytes:
        raise UploadRejectedError(
            status=413,
            detail=f"File exceeds maximum allowed size ({max_file_bytes} bytes).",
        )

    ext = filename.rsplit(".", 1)[-1].lower()
    if ext not in allowed_extensions:
        raise UploadRejectedError(
            status=415,
            detail=f"Unsupported file type '.{ext}'. Allowed: {sorted(allowed_extensions)}.",
        )

    for sig in _BINARY_SIGNATURES:
        if raw_bytes.startswith(sig):
            raise UploadRejectedError(
                status=415, detail="Executable or binary signatures are not permitted."
            )

    if ext == "pdf":
        # PDF header typically starts cleanly with %PDF- (allow leading whitespace <= 16 bytes)
        head = raw_bytes[:32].lstrip()
        if not head.startswith(b"%PDF-"):
            raise UploadRejectedError(
                status=415,
                detail="File extension is .pdf but content does not match PDF signature.",
            )
        return ext, "application/pdf"

    if ext == "txt":
        if (
            b"\x00" in raw_bytes[:8192]
            or raw_bytes.startswith(b"%PDF-")
            or raw_bytes.startswith(b"PK\x03\x04")
        ):
            raise UploadRejectedError(
                status=415, detail="Binary content detected inside .txt upload."
            )
        try:
            raw_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise UploadRejectedError(
                status=415, detail="Text files must be valid UTF-8 encoded text."
            ) from exc
        return ext, "text/plain"

    if ext == "docx":
        if not raw_bytes.startswith(b"PK\x03\x04"):
            raise UploadRejectedError(
                status=415,
                detail="File extension is .docx but content is not a valid OOXML archive.",
            )
        return ext, "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

    if ext == "csv":
        if (
            b"\x00" in raw_bytes[:8192]
            or raw_bytes.startswith(b"%PDF-")
            or raw_bytes.startswith(b"PK\x03\x04")
        ):
            raise UploadRejectedError(
                status=415, detail="Binary content detected inside .csv upload."
            )
        try:
            raw_bytes.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise UploadRejectedError(
                status=415, detail="CSV files must be valid UTF-8 encoded text."
            ) from exc
        return ext, "text/csv"

    raise UploadRejectedError(status=415, detail=f"Unsupported file type '.{ext}'.")


@dataclass(frozen=True, slots=True)
class SanitizationResult:
    """Sanitized document text plus security warning flags."""

    cleaned_text: str
    warning_flags: tuple[str, ...]
    stripped_zero_width_count: int


def sanitize_extracted_text(text: str) -> SanitizationResult:
    """Strip zero-width/control characters and flag instruction-like prompt injections."""
    cleaned, zw_count = ZERO_WIDTH_RE.subn("", text)
    cleaned = CONTROL_CHAR_RE.sub("", cleaned)

    flags: list[str] = []
    if zw_count > 0:
        flags.append("zero_width_chars_stripped")

    for label, pattern in _INJECTION_PATTERNS:
        if pattern.search(cleaned):
            if "prompt_injection_suspected" not in flags:
                flags.append("prompt_injection_suspected")
            flags.append(f"injection_pattern:{label}")

    return SanitizationResult(
        cleaned_text=cleaned,
        warning_flags=tuple(flags),
        stripped_zero_width_count=zw_count,
    )
