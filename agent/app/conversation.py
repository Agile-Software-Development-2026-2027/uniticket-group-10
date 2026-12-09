"""Cosa dice la conversazione delle ricerche già fatte: le decisioni prese e le domande fatte.

Ogni risultato di find_ticket_categories resta nella conversazione come messaggio del tool, con l'azione
decisa e le categorie: da quei messaggi si ricava tutto il resto.
"""

import json

from langchain_core.messages import AnyMessage, ToolMessage

# Il tool di tools.py che cerca e decide.
FIND_TOOL = "find_ticket_categories"


def past_decisions(messages: list[AnyMessage]) -> list[tuple[int, dict]]:
    """Le decisioni già prese da find_ticket_categories, ognuna con la posizione del suo messaggio."""
    return [(index, json.loads(message.content)) for index, message in enumerate(messages)
            if isinstance(message, ToolMessage) and message.name == FIND_TOOL and message.status == "success"]


def questions_asked(messages: list[AnyMessage]) -> int:
    """Quante domande (ASK) sono state fatte per la richiesta in corso: una proposta o un "non c'è" la chiudono."""
    asked = 0
    for _, decision in past_decisions(messages):
        if decision["action"] == "ASK":
            asked += 1
        elif decision["action"] in ("PROPOSE", "NO_MATCH"):
            asked = 0
    return asked
