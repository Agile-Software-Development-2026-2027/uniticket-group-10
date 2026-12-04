"""FastAPI AG-UI backend for UniTicket."""

import logging
from typing import Any

from ag_ui.core import RunAgentInput
from ag_ui.encoder import EventEncoder
from fastapi import Depends, FastAPI, HTTPException, Header, Request
from fastapi.responses import StreamingResponse
from langgraph.checkpoint.memory import InMemorySaver

from .client.client import UniTicketClient
from .client.context import UserContext, ConversationContext, TaxpayerData

from .graph import create_graph
from .ag_ui.agent import UniTicketAgent

logger = logging.getLogger(__name__)
# di default nel log escono solo i warning: così vediamo anche i verdetti del guardrail
logging.basicConfig(level=logging.WARNING)
logging.getLogger("app.guardrail").setLevel(logging.INFO)
app = FastAPI(title="UniTicket assistant")

agent = UniTicketAgent(
    name="uniticket",
    graph=create_graph(checkpointer=InMemorySaver()),
    emit_raw_events=False,
    config={"recursion_limit": 12}, # <-- Quante iterazioni può fare l'agente per uno step, serve per evitare loop strani
)


def _to_category_id(raw: Any) -> int | None:
    if raw in (None, "") or isinstance(raw, bool):
        return None
    try:
        parsed = int(raw)
        return parsed if parsed > 0 else None
    except (TypeError, ValueError):
        return None


# Un giorno farà dei controlli seri... forse
def require_session_cookie(cookie: str = Header(alias="Cookie")) -> str:
    if not cookie or not cookie.strip():
        raise HTTPException(status_code=401, detail="Session cookie required")
    return cookie


@app.post("/conversation")
async def run_agent(input_data: RunAgentInput, request: Request, session_cookie: str = Depends(require_session_cookie)):
    # Based on the official ag_ui_langgraph endpoint implementation:
    # https://github.com/ag-ui-protocol/ag-ui/blob/main/integrations/langgraph/python/ag_ui_langgraph/endpoint.py
    # Praticamente fanno una roba strana, prendono l'istanza di base, e per ogni richiesta clonano l'agente...? 
    # Faccio la stessa cosa (copia e incolla e inietto il Context quando faccio la clonazione)

    accept_header = request.headers.get("accept")
    encoder = EventEncoder(accept=accept_header)

    request_data = await request.json()
    user_ctx_data = request_data.get("user") or {}
    raw_taxpayer_data = user_ctx_data.get("taxpayer_data")
    try:
        taxpayer_data = TaxpayerData.model_validate(raw_taxpayer_data) if raw_taxpayer_data is not None else None
    except Exception as error:
        logger.exception("Failed to validate taxpayer data")
        raise HTTPException(status_code=422, detail="Invalid conversation context") from error

    category_id = _to_category_id(request_data.get("category_id"))
    raw_form_fields = request_data.get("form_fields")
    form_fields = dict(raw_form_fields) if (category_id is not None and isinstance(raw_form_fields, dict)) else {}

    async def event_generator():
        async with UniTicketClient(session_cookie=session_cookie) as client:
            # Create context.
            user_ctx = UserContext(
                first_name=user_ctx_data.get("first_name") or "",
                last_name=user_ctx_data.get("last_name") or "",
                email=user_ctx_data.get("email") or "",
                taxpayer_data=taxpayer_data,
                identifier=user_ctx_data.get("identifier") or 0,
                is_employee=bool(user_ctx_data.get("is_employee", False)),
            )

            ctx = ConversationContext(
                uniticket=client,
                user=user_ctx,
                category_id=category_id,
                form_fields=form_fields,
            )

            request_agent = agent.for_request(ctx) # Clona agent e le assegna il context
            async for event in request_agent.run(input_data):
                yield encoder.encode(event)

    return StreamingResponse(event_generator(), media_type=encoder.get_content_type())


@app.get("/health")
def health():
    return {"status": "ok"}