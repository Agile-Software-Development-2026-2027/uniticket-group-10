"""La conferma del dipartimento: una categoria di dipartimento è certa solo per chi lo ha nominato."""

from app.decision import departments



def test_departments_are_recognized_by_name_acronym_and_degree_course():
    assert departments.named_in("sono iscritta al DiBEST") == {"dibest"}
    assert departments.named_in("Dipartimento di Fisica, terzo anno") == {"fisica"}
    assert departments.named_in("faccio giurisprudenza") == {"discag"}
    assert departments.named_in("studio Ingegneria per l'Ambiente") == {"diam"}


def test_part_of_a_word_or_a_generic_word_names_no_department():
    assert departments.named_in("fisicamente non riesco a venire") == set()
    assert departments.named_in("mi serve un certificato di laurea in scienze") == set()
