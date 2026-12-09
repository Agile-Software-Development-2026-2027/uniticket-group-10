"""Costruisce il flusso che cerca e propone le tipologie di richiesta."""

import json
from typing import Literal
from uuid import uuid4

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, AnyMessage, SystemMessage, ToolMessage
from langchain_core.runnables import RunnableConfig
from langgraph.graph import START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode, tools_condition

from ..guardrail.node import visible
from ..tools import find_ticket_categories, suggest_tickets, triage_tools


def decided_categories(messages: list[AnyMessage]) -> list[dict]:
    """Le categorie decise da find_ticket_categories nell'ultimo giro di tool; nessuna se non è stato chiamato.

    Il triage può chiamare più tool insieme: il risultato di find non è per forza l'ultimo messaggio.
    """
    for message in reversed(messages):
        if not isinstance(message, ToolMessage):
            break
        if message.name == find_ticket_categories.name and message.status == "success":
            return json.loads(message.content)["categories"]
    return []


def after_tools(state: MessagesState) -> Literal["propose", "assistant"]:
    """Se la decisione porta delle categorie se ne mostrano le card; altrimenti si torna dal triage.

    Vale anche per una domanda (ASK): l'utente che riconosce la sua richiesta tra le card la apre subito.
    """
    return "propose" if decided_categories(state["messages"]) else "assistant"


def propose(state: MessagesState) -> dict:
    """Chiama suggest_tickets con le categorie decise: la chiamata si costruisce qui, non la scrive l'LLM."""
    ticket_ids = [category["id"] for category in decided_categories(state["messages"])]
    call = {"name": suggest_tickets.name, "args": {"ticket_ids": ticket_ids}, "id": f"call_{uuid4().hex}",
            "type": "tool_call"}
    return {"messages": [AIMessage(content="", tool_calls=[call])]}


def create_triage_graph(model: BaseChatModel, system_prompt: str):
    """Il triage: l'assistente conversa e, quando serve, cerca; le card le mostra il grafo."""

    # Passa al modello il prompt e i tool del triage.
    async def call_triage_model(state: MessagesState, config: RunnableConfig) -> dict:
        bound_model = model.bind_tools(triage_tools)
        messages = [SystemMessage(content=system_prompt), *visible(state["messages"])]
        response = await bound_model.ainvoke(messages, config=config)
        return {"messages": [response]}

    workflow = StateGraph(MessagesState)
    workflow.add_node("assistant", call_triage_model)
    workflow.add_node("tools", ToolNode([*triage_tools, suggest_tickets]))
    workflow.add_node("propose", propose)
    workflow.add_edge(START, "assistant")
    # Se l'assistente ha chiamato un tool si va ai tool, altrimenti il triage finisce.
    workflow.add_conditional_edges("assistant", tools_condition)
    workflow.add_conditional_edges("tools", after_tools)
    workflow.add_edge("propose", "tools")
    return workflow.compile()
