from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, Mock, patch
from uuid import uuid4

from ag_ui.core import EventType, RunAgentInput, RunFinishedEvent, RunStartedEvent
from ag_ui_langgraph import LangGraphAgent
from fastapi.testclient import TestClient
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime

from app import graph as graph_module
from app import main
from app.ag_ui.agent import UniTicketAgent
from app.client.api import UniTicketAPI
from app.client.context import UserContext, ConversationContext
from app.graph import synchronization_node

def make_graph():
    builder = StateGraph(dict)
    builder.add_node("respond", lambda state: {})
    builder.add_edge(START, "respond")
    builder.add_edge("respond", END)
    return builder.compile()


def make_conversation_context(uniticket=None):
    return ConversationContext(
        uniticket=uniticket or Mock(spec=UniTicketAPI),
        user=UserContext(
            first_name="Mario",
            last_name="Rossi",
            email="mario@unical.it",
            identifier=1,
            is_employee=False,
        ),
    )


class FakeFormFillerModel(BaseChatModel):
    @property
    def _llm_type(self) -> str:
        return "fake-form-filler"

    def bind_tools(self, tools, **kwargs):
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        if any(isinstance(m, ToolMessage) for m in messages):
            msg = AIMessage(content="Campo compilato.")
        else:
            msg = AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "set_field",
                        "args": {"field_id": "subject", "value": "Acquisto cavi HDMI"},
                        "id": "call_1",
                        "type": "tool_call",
                    }
                ],
            )
        return ChatResult(generations=[ChatGeneration(message=msg)])


class UniTicketAgentTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.agent = UniTicketAgent(name="uniticket", graph=make_graph())
        self.context = make_conversation_context()
        self.agent._runtime_context = self.context

    def test_clone_does_not_copy_runtime_context(self):
        cloned = self.agent.clone()

        self.assertIsNone(cloned._runtime_context)
        self.assertIs(self.agent._runtime_context, self.context)

    def test_for_request_uses_new_context_without_changing_original(self):
        context = make_conversation_context()

        request_agent = self.agent.for_request(context)

        self.assertIs(request_agent._runtime_context, context)
        self.assertIs(self.agent._runtime_context, self.context)
        self.assertIsNot(request_agent._runtime_context, self.agent._runtime_context)

    async def test_clone_preserves_allowed_events_and_filters_stream(self):
        self.agent.allow_events = {EventType.RUN_FINISHED}
        cloned = self.agent.clone()
        self.assertEqual(cloned.allow_events, {EventType.RUN_FINISHED})

        input_data = RunAgentInput(
            thread_id="thread-1", run_id="run-1", messages=[],
            state={}, tools=[], context=[], forwarded_props={},
        )
        started = RunStartedEvent(type=EventType.RUN_STARTED, thread_id="thread-1", run_id="run-1")
        finished = RunFinishedEvent(type=EventType.RUN_FINISHED, thread_id="thread-1", run_id="run-1")

        async def events(agent, input):
            yield started
            yield finished

        with patch.object(LangGraphAgent, "run", events):
            received = [event async for event in cloned.run(input_data)]

        self.assertEqual(received, [finished])

    async def test_synchronization_node_syncs_opened_form_runtime_context_into_state(self):
        context = ConversationContext(
            uniticket=Mock(spec=UniTicketAPI),
            user=UserContext(
                first_name="Ciccio",
                last_name="Pasticcio",
                email="ciccio.pasticcio@unical.it",
                identifier=676767,
                is_employee=True,
            ),
            category_id=12,
            form_fields={"subject": "Test"},
        )

        result = synchronization_node(
            state={"category_id": "", "form_fields": {}},
            runtime=Runtime(context=context),
        )

        self.assertEqual(result["category_id"], 12)
        self.assertEqual(result["form_fields"], {"subject": "Test"})
