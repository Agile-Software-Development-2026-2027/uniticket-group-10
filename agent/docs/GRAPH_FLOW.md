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
