"""Costruisce l'agente che aiuta a compilare il modulo aperto."""

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel

from ..client.context import ConversationContext
from ..guardrail.node import HideStopped
from ..tools import form_filler_tools


def create_form_filler_agent(model: BaseChatModel, system_prompt: str):
    """Configura il form filler con il suo prompt, i suoi tool e il contesto."""
    return create_agent(
        model=model,
        tools=form_filler_tools,
        system_prompt=system_prompt,
        context_schema=ConversationContext,
        # Esclude i messaggi fermati dal guardrail.
        middleware=[HideStopped()],
    )
