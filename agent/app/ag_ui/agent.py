import logging

from ag_ui.core import EventType, RunAgentInput, RunErrorEvent
from ag_ui_langgraph import LangGraphAgent
from langchain_core.messages import HumanMessage

from ..client.context import ConversationContext

ALLOWED_EVENTS = {
    EventType.RUN_STARTED,
    EventType.RUN_FINISHED,
    EventType.RUN_ERROR,
    EventType.TEXT_MESSAGE_START,
    EventType.TEXT_MESSAGE_CONTENT,
    EventType.TEXT_MESSAGE_END,
    EventType.TOOL_CALL_START,
    EventType.TOOL_CALL_END,
    EventType.TOOL_CALL_RESULT,
    EventType.STATE_SNAPSHOT,
    EventType.CUSTOM,
}

logger = logging.getLogger(__name__)


def only_form_fields(state) -> dict:
    """Dallo state del client teniamo solo form_fields, e solo se è un dizionario."""
    fields = state.get("form_fields") if isinstance(state, dict) else None
    return {"form_fields": dict(fields)} if isinstance(fields, dict) else {}


class SaferAgent(LangGraphAgent):
    def __init__(self, *, allow_events: set[EventType] | None = ALLOWED_EVENTS, **kwargs):
        super().__init__(**kwargs)
        self.allow_events = allow_events

    def clone(self):
        agent = super().clone()
        agent.allow_events = self.allow_events
        return agent

    def langgraph_default_merge_state(self, state, messages, input):
        # dal client accettiamo come nuovi solo i messaggi dell'utente: senza questo si potrebbe
        # mandare un messaggio finto di sistema o dell'assistente e saltare il guardrail
        known = {message.id for message in state.get("messages", [])}
        messages = [message for message in messages if message.id in known or isinstance(message, HumanMessage)]
        return super().langgraph_default_merge_state(state, messages, input)

    async def run(self, input: RunAgentInput):
        # questi campi li manda il client e l'adapter li usa senza controlli, quindi li svuotiamo:
        # con nodeName si potrebbe ripartire da un nodo dopo il guardrail; dello state teniamo solo
        # form_fields, che il guardrail giudica come primo nodo del grafo, prima di ogni altro uso
        input = input.model_copy(update={
            "forwarded_props": {},
            "resume": None,
            "state": only_form_fields(input.state),
        })
        async for event in super().run(input):
            if self.allow_events is not None and event.type not in self.allow_events:
                continue
            if event.type == EventType.RUN_ERROR:
                logger.error(event.message)
                yield RunErrorEvent(type=EventType.RUN_ERROR, message="An unexpected error occurred.")
            else:
                yield event


class UniTicketAgent(SaferAgent):
    _runtime_context: ConversationContext | None = None

    def for_request(self, context: ConversationContext) -> "UniTicketAgent":
        """Crea una nuova istanza dell'agente con il contesto runtime nuovo."""
        agent = self.clone()
        if agent is self:
            raise RuntimeError("Agent cloning returned the original instance")

        if context is self._runtime_context:
            raise ValueError("Runtime context must be a new instance")

        agent._runtime_context = context
        return agent

    def get_stream_kwargs(self, **kwargs):
        if self._runtime_context is None:
            raise RuntimeError("Contesto runtime mancante: crea l'agente con for_request().")

        options = super().get_stream_kwargs(**kwargs)
        options["context"] = self._runtime_context
        return options
