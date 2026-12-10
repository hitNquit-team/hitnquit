"""Model 1: turn a resume file into a normalised profile without personal data.

    parser = RuleBasedResumeParser()
    result = parser.parse(content, mime_type=MIME_PDF)
    result.profile          # ParsedProfileV1
    result.sanitized_text   # the resume text after masking

The pipeline is extraction -> sanitization -> sections -> roles, education,
skills. Sanitization comes before anything else reads the text. The parser is
deterministic and works offline; its vocabulary lives in ``data/``.
"""
from __future__ import annotations

from app.services.resume_parser.errors import ParsingFailedError, ResumeParsingError, UnreadableDocumentError
from app.services.resume_parser.interface import MIME_DOCX, MIME_PDF, ParsedResume, ResumeParser
from app.services.resume_parser.rule_based import RuleBasedResumeParser
from app.services.resume_parser.skills import canonical_skill

__all__ = [
    "MIME_DOCX",
    "MIME_PDF",
    "ParsedResume",
    "ParsingFailedError",
    "ResumeParser",
    "ResumeParsingError",
    "RuleBasedResumeParser",
    "UnreadableDocumentError",
    "canonical_skill",
]
