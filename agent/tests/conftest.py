import pytest

from app import graph
from helpers import FixedScores


@pytest.fixture(autouse=True)
def guardrail_lets_everything_pass(monkeypatch):
    # nei test Jev non c'è: di default il guardrail lascia passare tutto, chi lo vuole provare passa il suo modello
    monkeypatch.setattr(graph, "jev_guard", FixedScores({"caso": 0.0}))
    monkeypatch.setattr(graph, "jev_output_guard", FixedScores({"caso": 0.0}))
