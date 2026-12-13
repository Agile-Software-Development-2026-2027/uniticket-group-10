# Agent graph flow

Each chat turn starts in the main graph built by [create_graph()](../app/graph.py).
The guardrail checks the turn before `state_sync` reads the current form data.
`route_to_agent()` reads `current_agent` and picks the next node.

```mermaid
flowchart TD
    Start([Start of a chat turn]) --> Guardrail[guardrail]
    Guardrail -->|Allowed| Sync[state_sync]
    Guardrail -->|Stopped| End([End of turn])
    Sync --> Route{route_to_agent}
    Route -->|triage_agent| Triage[Triage]
    Route -->|form_filler_agent| FormFiller[Form filler]
    Triage --> End
    FormFiller --> End
    Triage -. form_filling_handoff .-> Sync
    FormFiller -. triage_handoff .-> Sync
```

Without an open form, `state_sync` selects triage. With an open form, it loads the schema and field
values and uses the active agent, defaulting to the form filler if none has been selected yet.
A handoff changes `current_agent` and returns to `state_sync` in the same turn.

## Output guardrail

Both agents give every model answer to [OutputGuard](../app/guardrail/output.py) in the same step that calls
the model. The judge reads the last user message with everything the user would see in this turn: the text, the
`set_field` values and the quick replies. Answers that only start a search are not judged.

`OUTPUT_GUARD` chooses what happens:

- `log` (default): the answer is streamed as usual, the judge runs in the background and its verdict goes to
  the log.
- `block`: the answer is sent all at once, only if it passes. Otherwise the user gets a fixed reply, the tools
  do not run and the answer is not saved. The same happens when the judge does not answer.

Separately, [SaferAgent](../app/ag_ui/agent.py) removes from the events what the widget does not use: the
messages in the state, the model name and the results of every tool except `suggest_tickets` and `set_field`.

## Triage

[create_triage_graph()](../app/agents/triage.py) calls the model and runs the requested tools.
If the category search returns results to show, `propose` builds the `suggest_tickets` call for the cards.

```mermaid
flowchart TD
    Assistant[assistant] -->|Tool requested| Tools[tools]
    Assistant -->|No tool requested| End([Return to the main graph])
    Tools -->|Categories to show| Propose[propose]
    Propose -->|suggest_tickets| Tools
    Tools -->|Other result| Assistant
```

## Form filler

[create_form_filler_agent()](../app/agents/form_filler.py) uses the LangChain model and tool loop.
It receives the open form's schema and values. `set_field` applies a value to a field, while
`validate_form` checks collected values through the UniTicket API. The form filler owns `validate_form`.
