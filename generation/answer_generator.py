from db.models.filing_chunk import FilingChunk
from generation.citations import (
    CITATION_RULES,
    format_sources,
    resolve_citations
)
from generation.llm import APP_MODEL, build_chat_model, generate_text
from models.answer import Answer
from prompts.answer_prompt import (
    ANSWER_PROMPT,
    ANSWER_SYSTEM_PROMPT
)


class AnswerGenerator:

    def __init__(
        self,
        model: str = APP_MODEL
    ):

        self.llm = build_chat_model(model)

    def generate_answer(
        self,
        query: str,
        chunks: list[FilingChunk]
    ) -> Answer:

        user_prompt = ANSWER_PROMPT.format(
            context=format_sources(chunks),
            query=query
        )

        text, citations = resolve_citations(
            generate_text(
                self.llm, ANSWER_SYSTEM_PROMPT + CITATION_RULES, user_prompt
            ),
            chunks
        )

        return Answer(
            text=text,
            sources=chunks,
            citations=citations
        )
