from types import SimpleNamespace

from generation import answer_generator
from generation.answer_generator import AnswerGenerator
from models.answer import Answer


def test_generate_answer(monkeypatch):
    chunks = [
        SimpleNamespace(
            ticker="AAPL", form_type="10-K", filing_date="2026-11-03",
            accession_number="0001", section="Risk Factors",
            chunk_index=index, text=text,
        )
        for index, text in enumerate(["Unrelated.", "Tariffs raise costs."])
    ]

    def fake_claude(llm, system, prompt):
        assert "Tariffs raise costs." in prompt
        return "Tariffs raise costs [2]."

    monkeypatch.setattr(answer_generator, "generate_text", fake_claude)

    answer = AnswerGenerator().generate_answer(
        query="What do tariffs do?", chunks=chunks
    )

    assert isinstance(answer, Answer)
    assert answer.text == "Tariffs raise costs [1]."
    assert answer.sources == chunks
    assert [c.text for c in answer.citations] == ["Tariffs raise costs."]
