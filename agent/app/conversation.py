"""Cosa dice la conversazione delle ricerche già fatte: le categorie decise e le domande fatte.

Ogni risultato di find_ticket_categories resta nella conversazione come messaggio del tool, con l'azione
decisa e le categorie: da quei messaggi si ricava tutto il resto.
"""

import json

from langchain_core.messages import AnyMessage, ToolMessage

from .decision import Action

# Il tool del triage che cerca e decide.
FIND_TOOL = "find_ticket_categories"


def find_result(message: AnyMessage) -> dict | None:
    """Il risultato di find_ticket_categories, se il messaggio lo è e la ricerca è riuscita."""
    if isinstance(message, ToolMessage) and message.name == FIND_TOOL and message.status == "success":
        return json.loads(message.content)
    return None


def questions_asked(messages: list[AnyMessage]) -> int:
    """Quante domande (ASK) sono state fatte per la richiesta in corso: una proposta o un "non c'è" la chiudono."""
    # shortcut: conta dall'ultima proposta, non per argomento: chi cambia richiesta dopo una domanda riparte
    # con una domanda già contata. Da rivedere se capita spesso.
    asked = 0
    for message in messages:
        action = (find_result(message) or {}).get("action")
        if action == Action.ASK:
            asked += 1
        elif action in (Action.PROPOSE, Action.NO_MATCH):
            asked = 0
    return asked
