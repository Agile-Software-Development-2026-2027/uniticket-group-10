"""La domanda tra un modulo proposto da solo e i suoi gemelli: in cosa differiscono."""

import asyncio
import json
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.graph import END, START, MessagesState, StateGraph
from langgraph.prebuilt import ToolNode

from app import tools
from app.client.api import UniTicketAPI
from app.client.context import ConversationContext, UserContext
from app.decision import Decision, Estimate, decide, twin_question
from app.decision.differences import difference_question, twins
from helpers import make_category

CERTIFICATO_DIBEST = make_category(1, "Richiesta certificato di laurea", structure_name="DiBEST")
PERGAMENA = make_category(5, "Duplicato pergamena di laurea", structure_name="Servizi Didattici")
INFORTUNIO_STUDENTE = make_category(
    6, "Denuncia infortunio per STUDENTE UNICAL", structure_name="Area Servizi Generali",
    audience={"students": True}, field_labels=["Matricola", "Corso di studi"])
INFORTUNIO_ESTERNO = make_category(
    7, "Denuncia infortunio per SOGGETTO ESTERNO", structure_name="Area Servizi Generali",
    audience={"guests": True, "anonymous": True}, field_labels=["Ente di appartenenza", "Corso di studi"])
BIBLIOTECARIO_BAU = make_category(8, "BAU - Chiedi al Bibliotecario", structure_name="Sistema Bibliotecario")
BIBLIOTECARIO_TAR = make_category(9, "TAR - Chiedi al Bibliotecario", structure_name="Sistema Bibliotecario")
TASSE = make_category(10, "Pagamento tasse", structure_name="Servizi Didattici")
USER = UserContext(first_name="Ada", last_name="Rossi", email="ada.rossi@unical.it", identifier=1,
                   is_employee=False)


def test_similar_forms_differ_in_the_words_of_the_title_who_they_are_for_and_their_fields():
    question = difference_question([INFORTUNIO_STUDENTE, INFORTUNIO_ESTERNO])

    assert question == {"about": "difference", "options": [
        {"id": 6, "name": "Denuncia infortunio per STUDENTE UNICAL", "title_differs_in": "STUDENTE UNICAL",
         "for": "studenti", "fields": ["Matricola"]},
        {"id": 7, "name": "Denuncia infortunio per SOGGETTO ESTERNO", "title_differs_in": "SOGGETTO ESTERNO",
         "for": "esterni, chiunque", "fields": ["Ente di appartenenza"]},
    ]}


def test_the_same_form_of_two_libraries_differs_in_the_library():
    question = difference_question([BIBLIOTECARIO_BAU, BIBLIOTECARIO_TAR])

    assert [option["title_differs_in"] for option in question["options"]] == ["BAU", "TAR"]
    assert all("structure" not in option and "for" not in option for option in question["options"])


def test_the_structure_is_a_difference_only_when_it_changes():
    question = difference_question([CERTIFICATO_DIBEST, PERGAMENA])

    assert [option["structure"] for option in question["options"]] == [
        "Dipartimento di Biologia, Ecologia e Scienze della Terra (DiBEST)", "Servizi Didattici"]


def test_forms_with_unrelated_titles_have_no_difference_to_ask():
    assert difference_question([CERTIFICATO_DIBEST, TASSE]) is None
    # "di", "richiesta" o un anno in comune non bastano.
    assert difference_question([make_category(11, "Richiesta di badge"), make_category(12, "Rimborso di spese")]) is None
    assert difference_question([make_category(11, "Richiesta badge"), make_category(12, "Richiesta rimborso")]) is None
    assert difference_question([make_category(11, "Piani di studio 2026"), make_category(12, "Incarichi 2026")]) is None


def test_identical_forms_with_nothing_that_tells_them_apart_have_no_difference_to_ask():
    twins = [make_category(13, "Richiesta certificato"), make_category(14, "Richiesta certificato")]

    assert difference_question(twins) is None


class EvenModel:
    """Modello finto: ogni candidato ricevuto è ugualmente probabile, come per le versioni di più dipartimenti."""

    max_candidates = 16

    def estimate(self, query, candidates):
        return Estimate(categories=[(category, 1 / len(candidates)) for category in candidates])


@pytest.fixture(autouse=True)
def even_decision_model(monkeypatch):
    monkeypatch.setattr(tools, "decision_model", EvenModel())


def find(found, history):
    """Chiama find_ticket_categories dopo i messaggi dati, con la ricerca che restituisce `found`."""
    client = AsyncMock(spec=UniTicketAPI)
    client.search_ticket_categories.return_value = found
    workflow = StateGraph(MessagesState, context_schema=ConversationContext)
    workflow.add_node("tools", ToolNode([tools.find_ticket_categories]))
    workflow.add_edge(START, "tools")
    workflow.add_edge("tools", END)
    call = {"name": "find_ticket_categories", "args": {"query": "certificato"}, "id": "call-2", "type": "tool_call"}
    state = asyncio.run(workflow.compile().ainvoke(
        {"messages": [*history, AIMessage(content="", tool_calls=[call])]},
        context=ConversationContext(uniticket=client, user=USER)))
    return json.loads(state["messages"][-1].content)


def answered(decision):
    return ToolMessage(content=json.dumps(decision), name="find_ticket_categories", tool_call_id="call-1")


def test_the_tool_asks_nothing_between_several_proposed_forms():
    # Le card mostrano già tutti i moduli proposti: si chiede solo quando ne viene proposto uno.
    result = find([INFORTUNIO_STUDENTE, INFORTUNIO_ESTERNO], [HumanMessage("devo denunciare un infortunio")])

    assert result["action"] == "PROPOSE" and "question" not in result


def test_the_tool_asks_nothing_for_a_single_category_or_unrelated_ones():
    assert "question" not in find([TASSE], [HumanMessage("devo pagare le tasse")])
    assert "question" not in find([CERTIFICATO_DIBEST, TASSE], [HumanMessage("certificato e tasse, studio biologia")])


CHIUSURA_STUDIO = make_category(20, "Richiesta Chiusura Erasmus Studio", structure_name="DIAm")
CHIUSURA_TRAINEESHIP = make_category(21, "Richiesta Chiusura Erasmus Traineeship", structure_name="DIAm")
AVVIO_STUDIO = make_category(22, "Richiesta Avvio Erasmus Studio", structure_name="DIAm")
# Le stime di Jev per "Chiusura Erasmus, studente di Ingegneria per l'Ambiente" (02/12/2026).
ERASMUS = Estimate(categories=[(CHIUSURA_STUDIO, 0.9345), (CHIUSURA_TRAINEESHIP, 0.036), (AVVIO_STUDIO, 0.0128)],
                   no_match=0.0167)


def proposal_with(alternatives, chosen=CHIUSURA_STUDIO):
    return Decision("PROPOSE", [chosen], alternatives=alternatives)


def test_a_near_twin_still_possible_for_the_model_is_a_twin():
    assert twins(decide(ERASMUS), "devo chiudere l'erasmus") == [CHIUSURA_TRAINEESHIP]


def test_a_twin_must_be_of_the_same_structure_with_a_similar_title():
    elsewhere = make_category(23, "Richiesta Chiusura Erasmus Traineeship", structure_name="DiBEST")
    unrelated = make_category(24, "Rimborso spese di missione", structure_name="DIAm")

    assert twins(proposal_with([elsewhere, unrelated]), "devo chiudere l'erasmus") == []


def test_no_twin_if_the_user_wrote_the_word_that_tells_them_apart():
    assert twins(decide(ERASMUS), "devo chiudere l'erasmus traineeship") == []
    assert twins(decide(ERASMUS), "chiudere l'erasmus studio") == []


def test_no_twin_for_a_question_already_asked_or_without_a_single_proposal():
    assert twins(decide(ERASMUS), "chiudere l'erasmus", asked_together=[{20, 21}]) == []
    assert twins(Decision("ASK", [CHIUSURA_STUDIO], alternatives=[CHIUSURA_TRAINEESHIP]), "erasmus") == []
    assert twins(Decision("CONFIRM", [CHIUSURA_STUDIO], alternatives=[CHIUSURA_TRAINEESHIP]), "erasmus") == []


def test_a_proposal_with_a_twin_becomes_a_question_on_what_tells_them_apart():
    decision, question = twin_question(decide(ERASMUS), "devo chiudere l'erasmus")

    assert decision == Decision("ASK", [CHIUSURA_STUDIO, CHIUSURA_TRAINEESHIP])
    assert question["most_likely"] == 20
    assert [option["title_differs_in"] for option in question["options"]] == ["Studio", "Traineeship"]


def test_identical_twins_with_nothing_that_tells_them_apart_ask_nothing():
    twin = make_category(25, "Richiesta Chiusura Erasmus Studio", structure_name="DIAm")

    assert twin_question(proposal_with([twin]), "chiudere l'erasmus") is None


class ErasmusModel:
    """Modello finto: le stime di Jev per chi deve chiudere l'Erasmus, sui candidati che riceve."""

    max_candidates = 16

    def estimate(self, query, candidates):
        return ERASMUS


def test_the_tool_asks_between_a_proposal_and_its_twin_only_once(monkeypatch):
    monkeypatch.setattr(tools, "decision_model", ErasmusModel())
    found = [CHIUSURA_STUDIO, CHIUSURA_TRAINEESHIP, AVVIO_STUDIO]
    # Il dipartimento è nominato: altrimenti prima viene la sua conferma (CONFIRM).
    request = HumanMessage("devo chiudere l'erasmus, sono di ingegneria per l'ambiente")
    first = find(found, [request])

    again = find(found, [request, answered(first), HumanMessage("non lo so")])

    assert first["action"] == "ASK"
    assert [category["id"] for category in first["categories"]] == [20, 21]
    assert first["question"]["most_likely"] == 20
    assert again["action"] == "PROPOSE" and "question" not in again
