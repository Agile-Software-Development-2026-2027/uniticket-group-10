"""Il nodo del guardrail che mettiamo all'inizio del grafo.

Guardiamo l'ultimo messaggio dell'utente: se non passa rispondiamo noi con un testo fisso e l'agente non parte.
Il messaggio fermato resta nella cronologia, ma nei turni dopo non lo facciamo più leggere al modello.
"""

from asyncio import to_thread
from uuid import uuid4

from langchain.agents.middleware import AgentMiddleware
from langchain_core.callbacks import adispatch_custom_event
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage

from .rules import GuardModel, Verdict, judge

# oltre questa lunghezza non chiamiamo nemmeno Jev
MAX_CHARS = 2000
# lo mettiamo sulle nostre risposte fisse, per riconoscerle nei turni dopo
MARK = "guardrail"

# le risposte sono uguali per tutti i casi, così non diciamo quale controllo è scattato
REFUSAL = ("Non posso aiutarti con questa richiesta. Posso aiutarti a trovare il servizio giusto o a capire "
           "come presentare una richiesta.\n\nI can't help with this request. I can help you find the right "
           "service or understand how to submit a request.")
UNAVAILABLE = ("L'assistente non è disponibile in questo momento. Riprova tra poco.\n\n"
               "The assistant is not available right now. Please try again shortly.")
TOO_LONG = ("Il messaggio è troppo lungo, prova a scriverlo più breve.\n\n"
            "Your message is too long, please write a shorter one.")
REPLIES = {Verdict.BLOCKED: REFUSAL, Verdict.NOT_EVALUATED: UNAVAILABLE}


def stopped(message: AnyMessage) -> bool:
    """Ci dice se il messaggio è una nostra risposta fissa."""
    return bool(message.additional_kwargs.get(MARK))


def visible(messages: list[AnyMessage]) -> list[AnyMessage]:
    """Togliamo i messaggi fermati e le nostre risposte fisse, così il modello non li vede.

    Senza questo basterebbe scrivere "continua" per far leggere al modello la richiesta appena rifiutata.
    """
    kept = []
    for message in messages:
        if stopped(message):
            while kept and isinstance(kept[-1], HumanMessage):
                kept.pop()
            continue
        kept.append(message)
    return kept


def new_user_text(messages: list[AnyMessage]) -> str:
    """Il testo scritto dall'utente dopo l'ultima risposta: di solito è un messaggio solo.

    Li prendiamo tutti perché il client potrebbe mandarne due insieme, uno da fermare e uno innocuo in fondo.
    """
    texts = []
    for message in reversed(messages):
        if not isinstance(message, HumanMessage):
            break
        texts.append(message.text)
    return "\n".join(reversed(texts))


class HideStopped(AgentMiddleware):
    """Middleware per gli agenti: prima di chiamare il modello nascondiamo i messaggi fermati."""

    def wrap_model_call(self, request, handler):
        return handler(request.override(messages=visible(request.messages)))

    async def awrap_model_call(self, request, handler):
        return await handler(request.override(messages=visible(request.messages)))


def make_guardrail_node(model: GuardModel, max_chars: int = MAX_CHARS):
    """Crea il nodo con il modello che gli passiamo: Jev, oppure uno finto nei test."""

    async def guardrail_node(state) -> dict:
        text = new_user_text(state["messages"])
        if not text:  # l'utente non ha scritto niente di nuovo, non c'è nulla da giudicare
            return {}
        if len(text) > max_chars:
            reply = TOO_LONG
        else:
            verdict = await to_thread(judge, model, text)
            if verdict is Verdict.ALLOWED:
                return {}
            reply = REPLIES[verdict]
        message = AIMessage(content=reply, id=str(uuid4()), additional_kwargs={MARK: True})
        # senza questo evento il widget non riceve la risposta, perché non è il modello a scriverla
        await adispatch_custom_event("manually_emit_message", {"message_id": message.id, "message": reply})
        return {"messages": [message]}

    return guardrail_node


def after_guardrail(state) -> str:
    """Se l'ultimo messaggio è una nostra risposta fissa il turno finisce qui, altrimenti andiamo avanti."""
    messages = state["messages"]
    return "stopped" if messages and stopped(messages[-1]) else "allowed"
