"""FastAPI AG-UI backend for UniTicket."""

import logging
from typing import Any

from ag_ui.core import RunAgentInput
from ag_ui.encoder import EventEncoder
from fastapi import Depends, FastAPI, HTTPException, Header, Request
from fastapi.responses import StreamingResponse
from langgraph.checkpoint.memory import InMemorySaver
from pydantic import BaseModel, Field

from .client.client import UniTicketClient
from .client.context import UserContext, ConversationContext

from .graph import create_graph
from .ag_ui.agent import UniTicketAgent

logger = logging.getLogger(__name__)
app = FastAPI(title="UniTicket assistant")

agent = UniTicketAgent(
    name="uniticket",
    graph=create_graph(checkpointer=InMemorySaver()),
    emit_raw_events=False,
    config={"recursion_limit": 12}, # <-- Quante iterazioni può fare l'agente per uno step, serve per evitare loop strani
)

_form_state: dict[str, tuple[int | None, dict[str, Any]]] = {}


def _to_category_id(raw: Any) -> int | None:
    if raw in (None, "") or isinstance(raw, bool):
        return None
    try:
        parsed = int(raw)
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None


def _sync_form_state(
    thread_id: str,
    category_id: int | None,
    field_id: str | None = None,
    value: Any = None,
    reset: bool = False,
) -> dict[str, Any]:
    prev_cat, prev_fields = _form_state.get(thread_id, (None, {}))
    fields = {} if (reset or category_id is None or category_id != prev_cat) else dict(prev_fields)
    if category_id is not None and field_id:
        fields[field_id] = value
    _form_state[thread_id] = (category_id, fields)
    return dict(fields)


class FormFieldUpdate(BaseModel):
    thread_id: str = Field(alias="threadId", min_length=1)
    category_id: int | None = None
    field_id: str | None = None
    value: Any = None
    reset: bool = False

    model_config = {"populate_by_name": True}


# Un giorno farà dei controlli seri... forse
def require_session_cookie(cookie: str = Header(alias="Cookie")) -> str:
    if not cookie or not cookie.strip():
        raise HTTPException(status_code=401, detail="Session cookie required")
    return cookie


@app.post("/form-fields")
def update_form_fields(
    payload: FormFieldUpdate,
    session_cookie: str = Depends(require_session_cookie),
):
    category_id = _to_category_id(payload.category_id)
    fields = _sync_form_state(
        thread_id=payload.thread_id,
        category_id=category_id,
        field_id=payload.field_id,
        value=payload.value,
        reset=payload.reset,
    )
    return {"ok": True, "category_id": category_id, "form_fields": fields}


@app.post("/conversation")
async def run_agent(input_data: RunAgentInput, request: Request, session_cookie: str = Depends(require_session_cookie)):
    # Based on the official ag_ui_langgraph endpoint implementation:
    # https://github.com/ag-ui-protocol/ag-ui/blob/main/integrations/langgraph/python/ag_ui_langgraph/endpoint.py
    # Praticamente fanno una roba strana, prendono l'istanza di base, e per ogni richiesta clonano l'agente...? 
    # Faccio la stessa cosa (copia e incolla e inietto il Context quando faccio la clonazione)

    accept_header = request.headers.get("accept")
    encoder = EventEncoder(accept=accept_header)

    request_data = await request.json()
    user_ctx_data = request_data["user"]

    selected_form = _to_category_id(request_data.get("selected_form"))
    current_fields = _sync_form_state(input_data.thread_id, selected_form)

    async def event_generator():
        async with UniTicketClient(session_cookie=session_cookie) as client:
            # Create context.
            user_ctx = UserContext(
                first_name=user_ctx_data["first_name"],
                last_name=user_ctx_data["last_name"],
                email=user_ctx_data["email"],
                identifier=user_ctx_data["identifier"],
                is_employee=user_ctx_data["is_employee"],
            )

            ctx = ConversationContext(
                uniticket=client,
                user=user_ctx,
                category_id=selected_form,
                form_fields=current_fields,
            )

            request_agent = agent.for_request(ctx) # Clona agent e le assegna il context
            async for event in request_agent.run(input_data):
                yield encoder.encode(event)

            _form_state[input_data.thread_id] = (
                ctx.category_id,
                dict(ctx.form_fields) if ctx.category_id is not None else {},
            )

    return StreamingResponse(event_generator(), media_type=encoder.get_content_type())


@app.get("/health")
def health():
    return {"status": "ok"}