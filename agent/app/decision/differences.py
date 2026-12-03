"""Cosa chiedere quando il modello propone un solo modulo ma uno quasi uguale resta possibile.

Moduli quasi uguali cambiano in una cosa ("Chiusura Erasmus Studio" e "... Traineeship", "Denuncia infortunio per
STUDENTE UNICAL" e "per SOGGETTO ESTERNO"). Se l'utente non ha detto la parola che li distingue, invece di
proporne uno solo si chiede tra i due (`twins`) in base a quella cosa.
Le differenze le trova il codice; la domanda la scrive l'assistente.
"""

import re

from ..client.api import Catalog
from .cards import MAX_FIELD_LABELS, audience_text
from .departments import departments, normalize
from .rules import MAX_OPTIONS, Decision

# Le parole comuni a tutti i titoli devono dire qualcosa: "di" e "per" non fanno simili due moduli, e
# nemmeno "richiesta" (in 108 titoli su 232), "domanda", "modulo", le preposizioni articolate o un anno.
MIN_SHARED_WORD_CHARS = 4
GENERIC_TITLE_WORDS = frozenset({
    "richiesta", "richieste", "domanda", "domande", "modulo", "della", "delle", "dello", "degli", "dell",
    "alla", "alle", "agli", "dalla", "dalle", "nella", "nelle", "sulla", "presso"})
_WORD = re.compile(r"\w+")


def telling(word: str) -> bool:
    """Una parola comune a due titoli che li rende simili: non corta, non generica, non un numero."""
    return len(word) >= MIN_SHARED_WORD_CHARS and word not in GENERIC_TITLE_WORDS and not word.isdigit()


def difference_question(categories: list[Catalog]) -> dict | None:
    """In cosa differiscono moduli simili: le parole del titolo che non hanno in comune, a chi sono rivolti,
    i campi che solo alcuni hanno e, se cambia, la struttura.

    Simili vuol dire che i titoli hanno in comune almeno una parola che dice qualcosa: con titoli diversi
    l'assistente sceglie da sé cosa chiedere. Nome e descrizione li legge già nelle categorie.
    """
    words = [_WORD.findall(category.name) for category in categories]
    shared = set.intersection(*({normalize(word) for word in title} for title in words))
    if not any(map(telling, shared)):
        return None
    audiences = {audience_text(category.audience) for category in categories}
    structures = {category.structure_name for category in categories}
    labels = [{normalize(label) for label in category.field_labels} for category in categories]
    common_labels = set.intersection(*labels)
    options = []
    for category, title in zip(categories, words):
        option = {"id": category.id, "name": category.name}
        own_words = " ".join(word for word in title if normalize(word) not in shared)
        if own_words:
            option["title_differs_in"] = own_words
        if len(audiences) > 1 and audience_text(category.audience):
            option["for"] = audience_text(category.audience)
        own_fields = [label for label in category.field_labels if normalize(label) not in common_labels]
        if own_fields:
            option["fields"] = own_fields[:MAX_FIELD_LABELS]
        if len(structures) > 1:
            option["structure"] = departments.label(category.structure_name)
        options.append(option)
    if all(option.keys() == {"id", "name"} for option in options):
        return None
    return {"about": "difference", "options": options}


def telling_words(name: str) -> set[str]:
    """Le parole di un titolo che dicono qualcosa (vedi `telling`), normalizzate."""
    return {word for word in map(normalize, _WORD.findall(name)) if telling(word)}


def twins(decision: Decision, said: str, asked_together: list[set[int]] = ()) -> list[Catalog]:
    """I moduli quasi uguali a quello proposto da solo, che all'utente potrebbero servire al suo posto.

    Quasi uguale vuol dire: ancora possibile per il modello (tra le alternative della decisione), della stessa
    struttura e con parole che dicono qualcosa in comune nel titolo ("Chiusura Erasmus Studio" e "Chiusura
    Erasmus Traineeship"). Non lo è più se l'utente ha scritto una parola che è nel titolo di uno solo dei due
    ("traineeship"), né se i due gli sono già stati chiesti insieme.
    """
    if decision.action != "PROPOSE" or len(decision.categories) != 1:
        return []
    chosen = decision.categories[0]
    chosen_words = telling_words(chosen.name)
    written = set(normalize(said).split())
    found = []
    for other in decision.alternatives:
        other_words = telling_words(other.name)
        if other.structure_name != chosen.structure_name or not chosen_words & other_words:
            continue
        if (chosen_words ^ other_words) & written:
            continue
        if any({chosen.id, other.id} <= together for together in asked_together):
            continue
        found.append(other)
    return found[:MAX_OPTIONS - 1]


def twin_question(decision: Decision, said: str, asked_together: list[set[int]] = ()) -> tuple[Decision, dict] | None:
    """Se il modulo proposto da solo ha dei gemelli, una domanda (ASK) tra lui e loro su cosa li distingue.

    Il proposto resta il primo e la domanda lo segnala (`most_likely`). Se tutti insieme non hanno abbastanza in
    comune si chiede solo del gemello più probabile; se non c'è nulla che li distingua, nessuna domanda.
    """
    found = twins(decision, said, asked_together)
    if not found:
        return None
    chosen = decision.categories[0]
    for group in ([chosen, *found], [chosen, found[0]]):
        question = difference_question(group)
        if question:
            return Decision("ASK", group), {**question, "most_likely": chosen.id}
    return None
