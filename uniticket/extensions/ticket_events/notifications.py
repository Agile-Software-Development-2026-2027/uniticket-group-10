"""Notifiche di indicizzazione dopo il commit."""
import logging
from functools import partial

from django.db import transaction

from .interfaces import CategoryOperation
from .orchestrator import synchronize

logger = logging.getLogger("ticket_events")


# Registra la notifica sul database che ha emesso il signal.
def notify_after_commit(operation: CategoryOperation, category_id: int, *, using: str) -> None:
    transaction.on_commit(partial(safe_notify, operation, category_id), using=using)


# Chiama synchronize() e registra eventuali errori dopo il commit.
def safe_notify(operation: CategoryOperation, category_id: int) -> None:
    try:
        synchronize(operation, category_id)
    except Exception:
        # Mostra l’errore e la categoria coinvolta; non riprova la chiamata.
        logger.exception(
            "Index notification failed: operation=%s, category_id=%s",
            operation,
            category_id,
        )
