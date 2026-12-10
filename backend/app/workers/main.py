"""Entry point of the worker process: ``python -m app.workers.main``."""
from __future__ import annotations

import asyncio
import logging
import signal

from app.core.config import get_settings
from app.core.logging_config import configure_logging
from app.db.session import AsyncSessionLocal, engine
from app.services.job_queue import RetryPolicy
from app.workers.runner import Worker
from app.workers.tasks import JOB_HANDLERS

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


async def run() -> None:
    settings = get_settings()
    configure_logging(settings.log_level)
    worker = Worker(
        AsyncSessionLocal,
        JOB_HANDLERS,
        RetryPolicy.from_settings(settings),
        poll_seconds=settings.worker_poll_seconds,
    )
    stop = asyncio.Event()
    _stop_on_signals(stop)

    if worker.job_types:
        logger.info("worker started; job types: %s", ", ".join(worker.job_types))
    else:
        logger.warning("worker started without job handlers; queued jobs are left untouched")
    try:
        await worker.run_forever(stop)
    finally:
        await engine.dispose()
        logger.info("worker stopped")


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
