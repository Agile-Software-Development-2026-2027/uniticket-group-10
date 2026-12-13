import unittest
from unittest.mock import patch

from ag_ui.core import (
    EventType,
    RawEvent,
    RunAgentInput,
    RunErrorEvent,
    RunFinishedEvent,
    RunStartedEvent,
    StateSnapshotEvent,
    StateDeltaEvent,
    TextMessageContentEvent,
    TextMessageEndEvent,
    TextMessageStartEvent,
    TokenUsage,
    ToolCallEndEvent,
    ToolCallResultEvent,
    ToolCallStartEvent,
)
from ag_ui_langgraph import LangGraphAgent
from langgraph.graph import END, START, StateGraph

from app.ag_ui.agent import SaferAgent

CARDS = '{"tickets": []}'


def make_graph():
    builder = StateGraph(dict)
    builder.add_node("respond", lambda state: {})
    builder.add_edge(START, "respond")
    builder.add_edge("respond", END)
    return builder.compile()


class SaferAgentTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.agent = SaferAgent(name="uniticket", graph=make_graph())
        self.input = RunAgentInput(
            thread_id="thread-1", run_id="run-1", messages=[],
            state={}, tools=[], context=[], forwarded_props={},
        )

    async def test_only_allowed_events_are_forwarded(self):
        allowed_events = [
            RunStartedEvent(type=EventType.RUN_STARTED, thread_id="thread-1", run_id="run-1"),
            TextMessageStartEvent(type=EventType.TEXT_MESSAGE_START, message_id="message-1", role="assistant"),
            TextMessageContentEvent(type=EventType.TEXT_MESSAGE_CONTENT, message_id="message-1", delta="Ciao"),
            TextMessageEndEvent(type=EventType.TEXT_MESSAGE_END, message_id="message-1"),
            ToolCallStartEvent(type=EventType.TOOL_CALL_START, tool_call_id="tool-1", tool_call_name="set_field"),
            ToolCallEndEvent(type=EventType.TOOL_CALL_END, tool_call_id="tool-1"),
            ToolCallResultEvent(type=EventType.TOOL_CALL_RESULT, message_id="result-1", tool_call_id="tool-1", content='{"ok": true}'),
            RunFinishedEvent(type=EventType.RUN_FINISHED, thread_id="thread-1", run_id="run-1"),
            StateSnapshotEvent(type=EventType.STATE_SNAPSHOT,snapshot={"form_fields": {"subject": "Ciao"}},),
        ]

        async def events(agent, input):
            for event in allowed_events:
                yield RawEvent(type=EventType.RAW, event={"secret": "private-data"})
                yield event
            yield StateDeltaEvent(
                type=EventType.STATE_DELTA,
                delta=[],
            )

        with patch.object(LangGraphAgent, "run", events):
            received = [event async for event in self.agent.run(self.input)]

        self.assertEqual(received, allowed_events)

    async def test_the_browser_receives_only_what_the_widget_uses(self):
        async def events(agent, input):
            yield StateSnapshotEvent(type=EventType.STATE_SNAPSHOT, snapshot={
                "messages": [{"content": "SEGRETO"}], "form_schema": {"id": "SEGRETO"}, "form_fields": {"nome": "Ada"}})
            yield ToolCallStartEvent(type=EventType.TOOL_CALL_START, tool_call_id="1", tool_call_name="search_unical_web")
            yield ToolCallResultEvent(type=EventType.TOOL_CALL_RESULT, message_id="r1", tool_call_id="1", content="SEGRETO")
            # senza l'inizio della chiamata non sappiamo di che tool è il risultato, quindi lo nascondiamo
            yield ToolCallResultEvent(type=EventType.TOOL_CALL_RESULT, message_id="r2", tool_call_id="2", content="SEGRETO")
            # un campo non scritto: l'errore può ripetere quello che ha scritto il modello
            yield ToolCallStartEvent(type=EventType.TOOL_CALL_START, tool_call_id="3", tool_call_name="set_field")
            yield ToolCallResultEvent(type=EventType.TOOL_CALL_RESULT, message_id="r3", tool_call_id="3",
                                      content='{"ok": false, "field_id": "SEGRETO"}')
            yield ToolCallStartEvent(type=EventType.TOOL_CALL_START, tool_call_id="4", tool_call_name="suggest_tickets")
            yield ToolCallResultEvent(type=EventType.TOOL_CALL_RESULT, message_id="r4", tool_call_id="4", content=CARDS)
            yield RunFinishedEvent(type=EventType.RUN_FINISHED, thread_id="thread-1", run_id="run-1",
                                   usage=[TokenUsage(provider="ollama", model="SEGRETO")])

        with patch.object(LangGraphAgent, "run", events):
            received = [event async for event in self.agent.run(self.input)]

        self.assertEqual(received[0].snapshot, {"form_fields": {"nome": "Ada"}})
        self.assertNotIn("SEGRETO", "".join(event.model_dump_json() for event in received))
        results = [event.content for event in received if event.type == EventType.TOOL_CALL_RESULT]
        self.assertEqual(results, ["true", "true", '{"ok": false}', CARDS])

    async def test_none_allows_all_events(self):
        agent = SaferAgent(name="uniticket", graph=make_graph(), allow_events=None)
        emitted = [
            RunStartedEvent(type=EventType.RUN_STARTED, thread_id="thread-1", run_id="run-1"),
            RawEvent(type=EventType.RAW, event={"data": "test"}),
            RunFinishedEvent(type=EventType.RUN_FINISHED, thread_id="thread-1", run_id="run-1"),
        ]

        async def events(agent, input):
            for event in emitted:
                yield event

        with patch.object(LangGraphAgent, "run", events):
            received = [event async for event in agent.run(self.input)]

        self.assertEqual(received, emitted)

    async def test_clone_preserves_allowed_events_and_filters_stream(self):
        self.agent.allow_events = {EventType.RUN_FINISHED}
        cloned = self.agent.clone()
        self.assertEqual(cloned.allow_events, {EventType.RUN_FINISHED})

        started = RunStartedEvent(type=EventType.RUN_STARTED, thread_id="thread-1", run_id="run-1")
        finished = RunFinishedEvent(type=EventType.RUN_FINISHED, thread_id="thread-1", run_id="run-1")

        async def events(agent, input):
            yield started
            yield finished

        with patch.object(LangGraphAgent, "run", events):
            received = [event async for event in cloned.run(self.input)]

        self.assertEqual(received, [finished])

    async def test_run_error_does_not_leak_internal_details(self):
        secret = "Internal failure: api_key=private-test-key"
        internal_error = RunErrorEvent(
            type=EventType.RUN_ERROR, message=secret, code="PRIVATE_ERROR_CODE",
        )
        finished = RunFinishedEvent(type=EventType.RUN_FINISHED, thread_id="thread-1", run_id="run-1")

        async def events(agent, input):
            yield internal_error
            yield finished

        with patch.object(LangGraphAgent, "run", events), self.assertLogs(
            "app.ag_ui.agent", level="ERROR",
        ) as logs:
            received = [event async for event in self.agent.run(self.input)]

        self.assertEqual(received, [
            RunErrorEvent(type=EventType.RUN_ERROR, message="An unexpected error occurred."),
            finished,
        ])
        serialized = "".join(event.model_dump_json() for event in received)
        self.assertNotIn("private-test-key", serialized)
        self.assertNotIn("PRIVATE_ERROR_CODE", serialized)
        self.assertEqual(internal_error.message, secret)
        self.assertIn(secret, logs.output[0])

    async def test_run_sanitizes_client_state_and_control_fields(self):
        client_input = self.input.model_copy(update={
            "state": {
                "category_id": 12,
                "form_fields": {"subject": "Ciao"},
                "internal_flag": True,
            },
            "forwarded_props": {"nodeName": "after_guardrail"},
            "resume": [
                {
                    "interruptId": "interrupt-1",
                    "status": "resolved",
                    "payload": {"approved": True},
                }
            ],
        })

        captured = []
        finished = RunFinishedEvent(
            type=EventType.RUN_FINISHED,
            thread_id="thread-1",
            run_id="run-1",
        )

        async def events(agent, input):
            captured.append(input)
            yield finished

        with patch.object(LangGraphAgent, "run", events):
            received = [event async for event in self.agent.run(client_input)]

        self.assertEqual(received, [finished])
        self.assertEqual(
            captured[0].state,
            {"form_fields": {"subject": "Ciao"}},
        )
        self.assertEqual(captured[0].forwarded_props, {})
        self.assertIsNone(captured[0].resume)
