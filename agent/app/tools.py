"""Strumenti che l'agente può chiamare durante la conversazione."""

from asyncio import to_thread
from datetime import datetime
import json
import os
from typing import Annotated, Any
from urllib.parse import urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field
from langchain_core.callbacks import adispatch_custom_event
from langchain_core.messages import AnyMessage, HumanMessage, ToolMessage
from langchain_core.tools import tool, ToolException
from langgraph.prebuilt import ToolRuntime
from langgraph.types import Command
from tavily import AsyncTavilyClient

from .client.api import FormField
from .client.context import ConversationContext
from .decision import belongs_elsewhere, confirm_department, decide_with, departments, stop_asking
from .decision.jev import jev
from .guardrail.node import visible

decision_model = jev
# Quello che l'assistente legge di una categoria decisa: URL e visibilità restano nel catalogo.
CANDIDATE_FIELDS = {"id", "name", "description", "structure_id", "structure_name"}


def _is_unical_url(url: Any) -> bool:
    if not isinstance(url, str):
        return False
    try:
        parsed = urlsplit(url)
    except ValueError:
        return False
    host = parsed.hostname
    if parsed.scheme != "https" or host is None:
        return False
    host = host.rstrip(".")
    return host == "unical.it" or host.endswith(".unical.it")


@tool(parse_docstring=True)
async def search_unical_web(query: str) -> list[dict[str, str]]:
    """Search official UniCal websites for university procedures, services, and acronyms.

    Args:
        query: The information to find on official UniCal websites.
    """
    api_key = os.getenv("TAVILY_API_KEY")
    if not api_key:
        raise RuntimeError("TAVILY_API_KEY is required to search UniCal websites.")

    async with AsyncTavilyClient(api_key=api_key) as client:
        payload = await client.search(
            query=query,
            include_domains=["unical.it"],
            include_domains_mode="restrict",
            max_results=5,
            search_depth="basic",
        )
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        raise ValueError("Tavily returned an invalid search response.")
    return [
        {"title": result.get("title", ""), "url": result["url"], "content": result.get("content", "")}
        for result in payload["results"]
        if isinstance(result, dict) and _is_unical_url(result.get("url"))
    ]


@tool(parse_docstring=True)
async def search_ticket_categories(
    runtime: ToolRuntime[ConversationContext],
    query: str,
    structure_ids: list[int] | None = None,
    excluded_category_ids: list[int] | None = None,
) -> list[dict]:
    """Cerca le categorie di ticket più pertinenti alla richiesta, ordinate per rilevanza.

        PREREQUISITO: Usa questo tool solo DOPO aver ottenuto l'elenco delle
        strutture
        tramite `get_available_structures`.

        Args:
            query: Testo da cercare, eventualmente riformulato per migliorare i
            risultati.
            structure_ids: ID delle strutture rilevanti selezionati da
            `get_available_structures`. Usa None solo se nessuna struttura è
            compatibile.
            excluded_category_ids: ID delle categorie da escludere dalla ricerca.
    """
    categories = await runtime.context.uniticket.search_ticket_categories(
        query,
        excluded_category_ids=excluded_category_ids,
        structure_ids=structure_ids,
    )
    return [category.model_dump() for category in categories]


@tool
async def get_structures(runtime: ToolRuntime[ConversationContext]) -> list[dict]:
    """Get the structures available to the current user."""
    structures = await runtime.context.uniticket.get_structures()
    return [structure.model_dump() for structure in structures]


# Recupera il modulo della categoria scelta e restituisce i dati che l'agente può leggere.
@tool(parse_docstring=True)
async def get_form_schema(
    ticket_id: Annotated[int, Field(gt=0, strict=True)],
    runtime: ToolRuntime[ConversationContext],
) -> dict:
    """Legge campi, obbligatorietà e regole del modulo senza compilare o creare richieste.

    Usare questo tool quando servono i campi di una categoria individuata dalla ricerca.
    I permessi sono verificati dall'API.

    Args:
        ticket_id: ID della TicketCategory scelta, non di una richiesta compilata.
    """
    try:
        schema = await runtime.context.uniticket.get_form_schema(ticket_id)
        # Conserva anche vincoli e colonne delle tabelle, senza aggiungere valori assenti.
        return schema.model_dump(exclude_unset=True)
    except httpx.HTTPStatusError as error:
        return {"error": "Schema non disponibile per questa categoria o sessione.",
                "status": error.response.status_code}
    except httpx.RequestError:
        return {"error": "Servizio UniTicket non raggiungibile.", "status": 503}
    except ValueError:
        return {"error": "La risposta dello schema non è valida.", "status": 502}


@tool(parse_docstring=True)
async def find_ticket_categories(
    query: str,
    runtime: ToolRuntime[ConversationContext],
    excluded_category_ids: list[int] | None = None,
) -> dict:
    """Cerca nel catalogo le categorie adatte alla richiesta e decide cosa farne: proporle, chiedere un chiarimento o dire che nessuna va bene.

    Args:
        query: La richiesta dell'utente con le sue parole, completa di quello che ha detto nei messaggi precedenti.
        excluded_category_ids: ID delle categorie da non considerare, per esempio quelle che l'utente ha già scartato.
    """
    # Ricerca e decisione in un passo solo: i candidati vanno a Jev così come li ordina la ricerca,
    # senza che l'LLM li ricopi o li scremi: scremandoli a mano perdeva il modulo giusto prima di Jev.
    # I messaggi fermati dal guardrail restano nello state: le loro parole non devono contare.
    messages = visible((runtime.state or {}).get("messages", []))
    excluded = [*(excluded_category_ids or []), *confirmations_declined(messages)]
    candidates = await runtime.context.uniticket.search_ticket_categories(
        query, excluded_category_ids=excluded or None)
    decision = await to_thread(decide_with, decision_model, query, candidates)
    # Una sola categoria di un dipartimento che l'utente non ha nominato diventa una conferma da chiedere:
    # si guardano le parole dell'utente, non la query, in cui l'assistente potrebbe averlo dedotto.
    said = ". ".join(message.text for message in messages if isinstance(message, HumanMessage))
    decision = confirm_department(decision, said, confirmations_asked(messages))
    # Dopo una domanda non se ne fa un'altra se resta più probabile che non ci sia nulla.
    decision = stop_asking(decision, questions_asked(messages))
    result = {
        "action": decision.action,
        "categories": [category.model_dump(include=CANDIDATE_FIELDS) for category in decision.categories],
    }
    if decision.action == "CONFIRM":
        result.update(departments.describe(decision.categories[0].structure_name))
    return result


def past_decisions(messages: list[AnyMessage]) -> list[tuple[int, dict]]:
    """Le decisioni già prese da find_ticket_categories in questa conversazione, con la posizione del messaggio."""
    return [(index, json.loads(message.content)) for index, message in enumerate(messages)
            if isinstance(message, ToolMessage) and message.name == find_ticket_categories.name
            and message.status == "success"]


def confirmations_asked(messages: list[AnyMessage]) -> set[int]:
    """Le categorie per cui in questa conversazione è già stata chiesta la conferma del dipartimento."""
    return {category["id"] for _, decision in past_decisions(messages) if decision["action"] == "CONFIRM"
            for category in decision["categories"]}


def confirmations_declined(messages: list[AnyMessage]) -> list[int]:
    """Le categorie di cui si è chiesta conferma a chi poi ha detto di essere di un altro dipartimento.

    Non vanno riproposte: senza questo, se l'assistente ricerca senza escluderle, la stessa categoria
    torna da sola e, a conferma già chiesta, passa per la risposta giusta. La risposta alla conferma è
    quello che l'utente scrive prima della ricerca seguente: un corso nominato dopo, in un'altra
    richiesta, non è un no.
    """
    decisions = past_decisions(messages)
    declined = []
    for (index, decision), (next_index, _) in zip(decisions, [*decisions[1:], (len(messages), None)]):
        if decision["action"] != "CONFIRM":
            continue
        answer = ". ".join(message.text for message in messages[index + 1:next_index]
                           if isinstance(message, HumanMessage))
        declined += [category["id"] for category in decision["categories"]
                     if belongs_elsewhere(category["structure_name"], answer)]
    return declined


def questions_asked(messages: list[AnyMessage]) -> int:
    """Quante domande (ASK) sono state fatte per la richiesta in corso: una proposta o un "non c'è" la chiudono."""
    asked = 0
    for _, decision in past_decisions(messages):
        if decision["action"] == "ASK":
            asked += 1
        elif decision["action"] in ("PROPOSE", "NO_MATCH"):
            asked = 0
    return asked


@tool
async def suggest_tickets(
    ticket_ids: list[int],
    runtime: ToolRuntime[ConversationContext],
) -> dict:
    """Display selected ticket categories as clickable cards.

    The graph calls it with the categories decided by find_ticket_categories:
    the assistant never calls it. Ticket titles, structures, and URLs are loaded
    from the authorized catalog.
    """
    categories = {category.id: category for category in await runtime.context.uniticket.get_ticket_categories()}
    return {"tickets": [
        {
            "category_id": categories[ticket_id].id,
            "title": categories[ticket_id].name,
            "structure_name": categories[ticket_id].structure_name,
            "url": categories[ticket_id].url,
        }
        for ticket_id in ticket_ids if ticket_id in categories
    ]}


# Controlla i dati raccolti con le regole di validazione di UniTicket, senza creare richieste.
@tool(parse_docstring=True)
async def validate_form(
    ticket_id: Annotated[int, Field(gt=0, strict=True)],
    data: dict[str, Any],
    runtime: ToolRuntime[ConversationContext],
) -> dict:
    """Controlla i dati raccolti per un modulo senza creare, inviare o modificare richieste.

    Usare questo tool dopo aver letto lo schema del modulo e raccolto i valori
    dall'utente. Accetta anche dati incompleti: restituisce i campi obbligatori mancanti
    e gli errori sui valori, così si può guidare l'utente a correggerli.
    I permessi sono verificati dall'API.

    Args:
        ticket_id: ID della TicketCategory scelta, non di una richiesta compilata.
        data: Valori raccolti finora, con l'ID del campo come chiave.
    """
    try:
        result = await runtime.context.uniticket.validate_form(ticket_id, data)
        return result.model_dump()
    except httpx.HTTPStatusError as error:
        return {"error": "Validazione non disponibile per questa categoria o sessione.",
                "status": error.response.status_code}
    except httpx.RequestError:
        return {"error": "Servizio UniTicket non raggiungibile.", "status": 503}
    except ValueError:
        return {"error": "La risposta della validazione non è valida.", "status": 502}


def _is_scalar(item: Any) -> bool:
    return isinstance(item, (str, int, float)) and not isinstance(item, bool)


# Una data e un'ora d'esempio: mostrano al modello i formati del campo meglio dei codici di strftime.
SAMPLE_MOMENT = datetime(2026, 12, 31, 9, 30)


def _choice_error(field: FormField, values: list[Any]) -> dict | None:
    """L'errore per i valori che non sono tra le opzioni del campo, con le opzioni ammesse.

    Le opzioni hanno valore ed etichetta: il modello passa spesso l'etichetta, che il widget non sa applicare.
    """
    choices = getattr(field, "constraints", {}).get("choices")
    if not isinstance(choices, list):
        return None
    options = [choice for choice in choices if isinstance(choice, dict) and "value" in choice]
    allowed = {str(option["value"]) for option in options}
    invalid = [item for item in values if str(item) not in allowed]
    if not invalid:
        return None
    return {
        "error": (
            f"Valori non ammessi per il campo '{field.id}': {invalid}. "
            "Usa il valore (value) di una delle opzioni, non la sua etichetta (label)."
        ),
        "allowed_values": [{"value": option["value"], "label": option.get("label")} for option in options],
    }


def _parses(value: str, input_format: str) -> bool:
    try:
        datetime.strptime(value.strip(), input_format)
    except ValueError:
        return False
    return True


def _field_value(field: FormField, value: Any) -> tuple[Any, dict | None]:
    """Il valore come lo applica il widget, o l'errore da dare al modello se il campo non può prenderlo.

    None svuota sempre il campo. Una scelta deve essere tra le opzioni; una scelta multipla vuole una lista
    (un valore singolo diventa una lista di un elemento); una casella vuole true o false; date e ore devono
    essere in uno dei formati che il modulo accetta; un allegato lo aggiunge solo l'utente.
    """
    if value is None:
        return None, None
    if field.type == "multiple_choice":
        values = [value] if _is_scalar(value) else value
        if not isinstance(values, list) or not all(_is_scalar(item) for item in values):
            return value, {"error": f"Il campo '{field.id}' vuole una lista di valori."}
        return values, _choice_error(field, values)
    if field.type == "choice":
        if not _is_scalar(value):
            return value, {"error": f"Il campo '{field.id}' vuole un solo valore."}
        return value, _choice_error(field, [value])
    if field.type == "boolean":
        if isinstance(value, str) and value.strip().lower() in ("true", "false"):
            value = value.strip().lower() == "true"
        if not isinstance(value, bool):
            return value, {"error": f"Il campo '{field.id}' è una casella: usa true o false."}
        return value, None
    if field.type in ("date", "datetime", "time"):
        formats = getattr(field, "constraints", {}).get("input_formats")
        if value == "" or not isinstance(formats, list) or not formats:
            return value, None
        if isinstance(value, str) and any(_parses(value, item) for item in formats):
            return value, None
        examples = [SAMPLE_MOMENT.strftime(item) for item in formats]
        return value, {
            "error": f"Il campo '{field.id}' vuole un valore in uno di questi formati, come negli esempi: {examples}."
        }
    if field.type == "file":
        return value, {
            "error": f"Il campo '{field.id}' è un allegato: l'assistente non può caricarlo, lo aggiunge l'utente."
        }
    return value, None


def _is_empty(value: Any) -> bool:
    """Un campo senza valore: vuoto, non spuntato o senza opzioni scelte."""
    return value is None or value is False or value == "" or value == []


def _as_text(value: Any) -> Any:
    """Il valore da confrontare: il browser rimanda testi, l'agente può aver scritto numeri o booleani."""
    if isinstance(value, list):
        return sorted(str(_as_text(item)) for item in value)
    if isinstance(value, bool):
        return str(value).lower()
    return str(value).strip()


@tool(parse_docstring=True)
async def set_field(
    field_id: str | int,
    value: Any,
    runtime: ToolRuntime[ConversationContext],
    overwrite: bool = False,
) -> dict[str, Any]:
    """Aggiorna il valore di un campo nel form del ticket attualmente aperto senza inviare il ticket.

    Usa solo gli identificativi dei campi appartenenti al form aperto.

    Args:
        field_id: Identificativo del campo da aggiornare nel form aperto.
        value: Valore da assegnare al campo. Per choice e multiple_choice il value delle choices (per
            multiple_choice una lista), per date e ore uno dei formati di input_formats, per le caselle true o false.
        overwrite: true solo se l'utente ha chiesto esplicitamente di cambiare un campo che nel modulo ha già un valore.
    """
    normalized_field_id = str(field_id)
    category_id = runtime.context.category_id

    if category_id is None:
        return {
            "ok": False,
            "field_id": normalized_field_id,
            "error": "Nessun form ticket è attualmente aperto.",
        }

    try:
        schema = await runtime.context.uniticket.get_form_schema(category_id)
    except ValueError as exc:
        return {
            "ok": False,
            "field_id": normalized_field_id,
            "error": str(exc),
        }
    except httpx.HTTPStatusError as exc:
        return {
            "ok": False,
            "field_id": normalized_field_id,
            "error": f"Impossibile leggere lo schema del form (HTTP {exc.response.status_code}).",
        }
    except httpx.HTTPError as exc:
        return {
            "ok": False,
            "field_id": normalized_field_id,
            "error": f"Errore di comunicazione con UniTicket: {exc}",
        }

    editable_fields = {f.id: f for f in schema.fields if not f.disabled}
    if normalized_field_id not in editable_fields:
        return {
            "ok": False,
            "field_id": normalized_field_id,
            "error": (
                f"Il campo '{normalized_field_id}' non appartiene ai campi modificabili "
                f"del form aperto (categoria {category_id})."
            ),
            "available_fields": [
                {"id": f.id, "label": f.label, "type": f.type, "required": f.required}
                for f in editable_fields.values()
            ],
        }

    value, error = _field_value(editable_fields[normalized_field_id], value)
    if error is not None:
        return {"ok": False, "field_id": normalized_field_id, **error}

    # Il widget scrive il valore nel modulo: un campo che ha già un valore, scritto dall'utente o in un turno
    # precedente, cambia solo se l'utente lo chiede.
    in_form = runtime.context.form_fields.get(normalized_field_id)
    if not overwrite and not _is_empty(in_form) and _as_text(in_form) != _as_text(value):
        return {
            "ok": False,
            "field_id": normalized_field_id,
            "current_value": in_form,
            "error": (
                f"Il campo '{normalized_field_id}' ha già un valore nel modulo: {in_form!r}. Cambialo solo se "
                "l'utente te lo chiede esplicitamente: in quel caso richiama set_field con overwrite=true."
            ),
        }

    current_fields = runtime.state.get("form_fields") or {}
    updated_fields = current_fields | runtime.context.form_fields | {normalized_field_id: value}

    return Command(
        update={
            "form_fields": updated_fields,
            "messages": [
                ToolMessage(
                    content=json.dumps(
                        {
                            "ok": True,
                            "field_id": normalized_field_id,
                            "value": value,
                            "message": "Form fields successfully updated.",
                        }
                    ),
                    tool_call_id=runtime.tool_call_id,
                )
            ],
        }
    )

@tool(parse_docstring=True)
async def form_filling_handoff(runtime: ToolRuntime[ConversationContext]):
    """
    Passa all'agente di form filling per fillare il form.
    """
    if runtime.context.category_id is None:
        return "Handoff failed: no form has been selected."

    last_ai_message = runtime.state["messages"][-1]

    transfer_message = ToolMessage(
        content="Transferred to form filling agent",
        tool_call_id=runtime.tool_call_id,
    )

    return Command(
        goto="state_sync",
        update={
            "current_agent" : "form_filler_agent",
            "messages": [last_ai_message, transfer_message],
        },
        graph=Command.PARENT,
    )

@tool(parse_docstring=True)
async def triage_handoff(runtime: ToolRuntime[ConversationContext]):
    """
    Passa all'agente di triage per cercare un nuovo form.
    """
    last_ai_message = runtime.state["messages"][-1]

    transfer_message = ToolMessage(
        content="Transferred to triage agent",
        tool_call_id=runtime.tool_call_id,
    )

    return Command(
        goto="state_sync",
        update={
            "current_agent" : "triage_agent",
            "messages": [last_ai_message, transfer_message],
        },
        graph=Command.PARENT,
    )

class FollowUpSuggestion(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")

    title: str = Field(min_length=1, max_length=32)
    prompt: str = Field(min_length=1, max_length=300)


class FollowUpSuggestions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    suggestions: list[FollowUpSuggestion] = Field(max_length=5)


@tool(args_schema=FollowUpSuggestions, return_direct=True)
async def suggest_follow_up_suggestions(suggestions: list[FollowUpSuggestion]):
    """Show follow-up suggestions to the user as optional reply buttons.

    Use this tool when you want to offer possible answers to a question you are about to ask
    the user.

    Replies must be in the user's language. Keep them distinct, concise, and relevant to the
    question and conversation context. Do not invent information or assume facts about the user.
    Never offer invented examples or placeholders for personal data as reply buttons.
    When asking for street addresses, house numbers, postal codes, names, phone numbers,
    emails, dates of birth, or identifiers, request free text instead. Only offer such
    values as choices if the user has already supplied those exact alternatives.
    Each suggestion contains a title shown on the button anda prompt sent as the user's message when clicked.

    Do not call this tool when there are no meaningful options or the user must supply free text.
    This only displays optional reply buttons; it does not answer the user or submit a ticket.
    """
    try:
        await adispatch_custom_event("follow_up_suggestions", {
            "suggestions": [suggestion.model_dump() for suggestion in suggestions],
        })
    except Exception as exc:
        raise ToolException(
            "Unable to emit follow-up suggestions. "
            "Continue without reply buttons.") from exc

    return True

# I tool che il triage può chiamare: suggest_tickets lo chiama il grafo quando ci sono card da mostrare.
# get_structures e search_ticket_categories restano disponibili ma il triage non li riceve:
# filtrare per struttura e scegliere i candidati a mano faceva perdere il modulo giusto prima di Jev.
triage_tools = [find_ticket_categories, get_form_schema, validate_form, suggest_follow_up_suggestions, search_unical_web, form_filling_handoff]
form_filler_tools = [set_field, validate_form, suggest_follow_up_suggestions, search_unical_web, triage_handoff]
tools = [find_ticket_categories, get_form_schema, suggest_tickets, set_field, validate_form, search_unical_web, form_filling_handoff, triage_handoff]