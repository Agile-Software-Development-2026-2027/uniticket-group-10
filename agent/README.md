# UniTicket agent

FastAPI exposes `/conversation` through the official `ag-ui-langgraph` adapter.
Django authenticates the browser session and validates persistent thread ownership
before forwarding a run. The agent is reachable only on the internal Docker network.

See the [agent graph flow](docs/GRAPH_FLOW.md) for the routing and tool loops.
