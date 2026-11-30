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

    async def test_create_graph_propagates_context_and_preserves_user_fields(self):
        uniticket = AsyncMock(spec=UniTicketAPI)
        uniticket.get_form_schema.return_value = SimpleNamespace(
            fields=[
                SimpleNamespace(id="subject", disabled=False, label="Oggetto", type="text", required=True),
                SimpleNamespace(id="notes", disabled=False, label="Note", type="text", required=False),
            ]
        )
        ctx = make_conversation_context(uniticket=uniticket)
        ctx.category_id = 12
        ctx.form_fields = {"notes": "Nota utente"}

        with patch.object(graph_module, "llm", FakeFormFillerModel()):
            compiled = graph_module.create_graph()

        result = await compiled.ainvoke(
            {
                "messages": [HumanMessage(content="Imposta oggetto Acquisto cavi HDMI")],
            },
            context=ctx,
        )

        uniticket.get_form_schema.assert_awaited_once_with(12)
        self.assertEqual(result["category_id"], 12)
        self.assertEqual(result["form_fields"], {"notes": "Nota utente"})
        self.assertTrue(
            any(
                isinstance(msg, ToolMessage) and "Form fields successfully updated." in msg.content
                for msg in result["messages"]
            )
        )
        self.assertEqual(result["messages"][-1].content, "Campo compilato.")

    def test_form_fields_sync_updates_clears_and_resets_without_invoking_llm(self):
        thread_id = str(uuid4())
        captured = []

        def fake_for_request(ctx):
            captured.append(ctx)
            fake = MagicMock()

            async def fake_run(input_data):
                yield RunFinishedEvent(
                    type=EventType.RUN_FINISHED,
                    thread_id=input_data.thread_id,
                    run_id=input_data.run_id,
                )

            fake.run = fake_run
            return fake

        mock_client = AsyncMock()
        mock_client.__aenter__.return_value = mock_client
        mock_client.__aexit__.return_value = None

        with (
            patch.object(main, "UniTicketClient", return_value=mock_client),
            patch.object(main.agent, "for_request", side_effect=fake_for_request),
            patch.object(main.agent.graph, "ainvoke", side_effect=AssertionError("LLM should not run")),
        ):
            client = TestClient(main.app)
            headers = {"Cookie": "sessionid=test"}

            res = client.post(
                "/form-fields",
                json={"threadId": thread_id, "category_id": 12, "field_id": "subject", "value": "Ciao"},
                headers=headers,
            )
            self.assertEqual(res.status_code, 200)
            self.assertEqual(res.json()["form_fields"], {"subject": "Ciao"})

            cleared = client.post(
                "/form-fields",
                json={"threadId": thread_id, "category_id": 12, "field_id": "subject", "value": ""},
                headers=headers,
            )
            self.assertEqual(cleared.json()["form_fields"], {"subject": ""})

            conv = client.post(
                "/conversation",
                json={
                    "threadId": thread_id,
                    "runId": str(uuid4()),
                    "messages": [{"id": "m1", "role": "user", "content": "Aiuto"}],
                    "tools": [],
                    "context": [],
                    "state": {},
                    "forwardedProps": {},
                    "category_id": 12,
                    "user": {
                        "first_name": "Mario",
                        "last_name": "Rossi",
                        "email": "mario@unical.it",
                        "identifier": 1,
                        "is_employee": False,
                    },
                },
                headers=headers,
            )
            self.assertEqual(conv.status_code, 200)
            self.assertEqual(captured[0].category_id, 12)
            self.assertEqual(captured[0].form_fields, {"subject": ""})

            switched = client.post(
                "/form-fields",
                json={"threadId": thread_id, "category_id": 99, "field_id": "notes", "value": "Altro"},
                headers=headers,
            )
            self.assertEqual(switched.json(), {"ok": True, "category_id": 99, "form_fields": {"notes": "Altro"}})