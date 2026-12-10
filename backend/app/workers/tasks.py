"""Job handlers of this worker, by job type.

A worker takes only jobs it has a handler for, so a job type without one here
stays queued until a worker that can do it is deployed.
"""
from __future__ import annotations

from app.domain.statuses import JobType
from app.services.embedding_service import get_embedding_service
from app.services.file_storage import get_file_storage
from app.workers.runner import JobHandler


def build_job_handlers() -> dict[JobType, JobHandler]:
    """Create the handlers with the services of this process.

    Called once at start-up, by the worker only: the parser and the embedding
    service need libraries that the web image does not have.
    """
    from app.services.resume_parser import RuleBasedResumeParser
    from app.workers.parse_and_predict import ParseAndPredict

    return {
        "parse_and_predict": ParseAndPredict(
            storage=get_file_storage(),
            parser=RuleBasedResumeParser(),
            embeddings=get_embedding_service(),
        ),
    }
