"""Failures a resume parser reports to the job pipeline."""
from __future__ import annotations


class ResumeParsingError(Exception):
    """Base class of every failure a parser raises on purpose.

    ``code`` is the job error code the pipeline stores. Messages are fixed
    strings chosen by the parser and never quote the document, so they are
    safe to log and to return from the API.
    """

    code: str = "PARSING_FAILED"


class UnreadableDocumentError(ResumeParsingError):
    """No usable text: empty, corrupt, encrypted, oversized or image-only."""

    code = "UNREADABLE_DOCUMENT"


class ParsingFailedError(ResumeParsingError):
    """The text was read but could not be turned into a profile."""

    code = "PARSING_FAILED"
