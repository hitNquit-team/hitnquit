"""The contract between Model 1 parsers and the rest of the pipeline."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from app.schemas.profile import ParsedProfileV1

MIME_PDF = "application/pdf"
MIME_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


@dataclass(frozen=True, slots=True)
class ParsedResume:
    """What a parser returns for one document."""

    profile: ParsedProfileV1
    # The resume text after masking. Soft-skill evidence quotes are substrings of it.
    # Masking is best effort: on unseen resumes names still got through
    # (docs/EPIC2_RESULTS.md). Do not store, log or send this text anywhere.
    sanitized_text: str


class ResumeParser(Protocol):
    """Turns the bytes of a resume into a profile without personal data.

    Implementations raise ``UnreadableDocumentError`` when no text can be read
    and ``ParsingFailedError`` when the text is not a resume or the type is
    not supported.
    """

    parser_version: str

    def parse(self, content: bytes, *, mime_type: str) -> ParsedResume:
        ...
