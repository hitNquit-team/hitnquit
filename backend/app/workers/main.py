"""Entry point of the worker process: ``python -m app.workers.main``."""
from __future__ import annotations

import asyncio
import logging
import signal
import time

from app.core.config import get_settings
from app.core.logging_config import configure_logging
from app.db.session import AsyncSessionLocal, engine
from app.services.embedding_service import get_embedding_service
from app.services.job_queue import RetryPolicy
from app.workers.runner import Worker
from app.workers.tasks import build_job_handlers

logger = logging.getLogger(__name__)


def _stop_on_signals(stop: asyncio.Event) -> None:
    """Finish the current job and exit on SIGINT/SIGTERM (``docker stop``)."""
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(signum, stop.set)
        except NotImplementedError:
            # Windows event loops have no add_signal_handler.
            signal.signal(signum, lambda *_: loop.call_soon_threadsafe(stop.set))


async def _load_embedding_model() -> None:
    """Load the model before the first job, so that job does not pay for it.

    A failure is not fatal: every job tries again, and fails with
    EMBEDDING_FAILED if the model still cannot be loaded.
    """
    service = get_embedding_service()
    started = time.perf_counter()
    try:
        await asyncio.to_thread(service.load)
    except Exception:
        logger.exception("embedding model %s could not be loaded at start-up", service.model_id)
        return
    duration_ms = round((time.perf_counter() - started) * 1000, 1)
    logger.info(
        "embedding model %s loaded in %.0f ms",
        service.model_id,
        duration_ms,
        extra={"step": "load_model", "duration_ms": duration_ms},
    )


async def run() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.log_format)
    worker = Worker(
        AsyncSessionLocal,
        build_job_handlers(),
        RetryPolicy.from_settings(settings),
        poll_seconds=settings.worker_poll_seconds,
    )
    stop = asyncio.Event()
    _stop_on_signals(stop)

    await _load_embedding_model()
    logger.info("worker started; job types: %s", ", ".join(worker.job_types))
    try:
        await worker.run_forever(stop)
    finally:
        await engine.dispose()
        logger.info("worker stopped")


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
