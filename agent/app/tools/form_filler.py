"""Tool per compilare e validare il modulo aperto."""

import json
import re
from datetime import datetime
from typing import Annotated, Any

import httpx
from langchain_core.messages import ToolMessage
from langchain_core.tools import tool
from langgraph.prebuilt import ToolRuntime
from langgraph.types import Command
from pydantic import Field

from ..client.api import FormField
from ..client.context import ConversationContext
from .shared import SHARED_TOOLS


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
# Come legge le date un <input type="date">, il campo data delle pagine di uniTicket (widgets/date.html di
# bootstrap_italia_template): un valore in un altro formato viene scartato e il campo resta vuoto.
DATE_INPUT_FORMAT = "%Y-%m-%d"
# I numeri come li legge un campo numerico del browser: "3,5" o "tre" li scarta e il campo resta vuoto.
_INTEGER = re.compile(r"-?\d+")
_NUMBER = re.compile(r"-?(\d+(\.\d+)?|\.\d+)([eE][-+]?\d+)?")


def _choice_values(field: FormField, values: list[Any]) -> tuple[list[Any], dict | None]:
    """Ripristina gli spazi delle opzioni originali e rifiuta valori estranei o ambigui.

    Le opzioni hanno valore ed etichetta: il modello passa spesso l'etichetta, che il widget non sa applicare.
    """
    choices = getattr(field, "constraints", {}).get("choices")
    if not isinstance(choices, list):
        return values, None
    options = [choice for choice in choices if isinstance(choice, dict) and "value" in choice]
    allowed = {str(option["value"]) for option in options}
    resolved = []
    for item in values:
        if isinstance(item, str) and item not in allowed:
            matches = {str(option["value"]) for option in options
                       if " ".join(str(option["value"]).split()) == " ".join(item.split())}
            if len(matches) == 1:
                item = matches.pop()
        resolved.append(item)
    values = resolved
    invalid = [item for item in values if str(item) not in allowed]
    if not invalid:
        return values, None
    return values, {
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
    essere in uno dei formati che il modulo accetta, e una data passa in aaaa-mm-gg se il modulo accetta anche
    quello; un numero va scritto con le cifre e il punto per i decimali; un allegato lo aggiunge solo l'utente.
    """
    if value is None:
        return None, None
    if field.type == "multiple_choice":
        values = [value] if _is_scalar(value) else value
        if not isinstance(values, list) or not all(_is_scalar(item) for item in values):
            return value, {"error": f"Il campo '{field.id}' vuole una lista di valori."}
        return _choice_values(field, values)
    if field.type == "choice":
        if not _is_scalar(value):
            return value, {"error": f"Il campo '{field.id}' vuole un solo valore."}
        values, error = _choice_values(field, [value])
        return values[0], error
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
        read_with = next((item for item in formats if isinstance(value, str) and _parses(value, item)), None)
        if read_with is not None:
            if field.type == "date" and DATE_INPUT_FORMAT in formats:
                return datetime.strptime(value.strip(), read_with).strftime(DATE_INPUT_FORMAT), None
            return value, None
        examples = [SAMPLE_MOMENT.strftime(item) for item in formats]
        return value, {
            "error": f"Il campo '{field.id}' vuole un valore in uno di questi formati, come negli esempi: {examples}."
        }
    if field.type in ("integer", "number"):
        integer = field.type == "integer"
        text = "" if isinstance(value, bool) else str(value).strip()
        if value == "" or (_INTEGER if integer else _NUMBER).fullmatch(text):
            return text, None
        written = "un numero intero scritto con le cifre, come 3" if integer else (
            "un numero scritto con le cifre e il punto per i decimali, come 3.5")
        return value, {"error": f"Il campo '{field.id}' vuole {written}."}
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
            multiple_choice una lista), per date e ore uno dei formati di input_formats, per le caselle true o false,
            per i numeri le cifre con il punto per i decimali.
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

    current_fields = runtime.state.get("form_fields") or {}
    in_form = current_fields.get(normalized_field_id)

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
    return Command(
        update={
            "form_fields": {normalized_field_id: value},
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


form_filler_tools = [set_field, validate_form, *SHARED_TOOLS, triage_handoff]
