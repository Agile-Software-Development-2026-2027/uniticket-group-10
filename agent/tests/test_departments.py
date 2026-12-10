"""I dipartimenti nel prompt del triage: l'assistente chiede quale serve, il codice non decide nulla."""

from app.decision.departments import department_list
from app.agents.triage import TRIAGE_SYSTEM_PROMPT


def test_the_triage_prompt_lists_every_department_with_its_full_name_and_courses():
    listed = department_list()

    assert len(listed.splitlines()) == 14
    assert "- DiScAG: Dipartimento di Scienze Aziendali e Giuridiche. Corsi: " in listed
    assert "Giurisprudenza" in listed
    assert TRIAGE_SYSTEM_PROMPT.endswith(listed)
