"""Celery tasks for the calls app."""
import logging

from celery import shared_task

logger = logging.getLogger(__name__)


@shared_task
def sweep_stale_calls() -> int:
    """Finalize abandoned ringing/active calls (see services.sweep_stale_calls)."""
    from apps.calls import services

    count = services.sweep_stale_calls()
    if count:
        logger.info("Call sweeper finalized %s stale call(s)", count)
    return count
