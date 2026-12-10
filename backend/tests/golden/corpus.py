"""All resume specifications of the golden set, in the order of their ids.

``corpus_dev`` is the split a parser author may see; the ``corpus_holdout_*``
modules are the test split.
"""
from __future__ import annotations

from . import corpus_dev, corpus_holdout_a, corpus_holdout_b, corpus_holdout_c, corpus_holdout_d
from .specification import ResumeSpec

RESUMES: tuple[ResumeSpec, ...] = (
    *corpus_dev.RESUMES,
    *corpus_holdout_a.RESUMES,
    *corpus_holdout_b.RESUMES,
    *corpus_holdout_c.RESUMES,
    *corpus_holdout_d.RESUMES,
)
