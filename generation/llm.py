"""Every Claude call in the project goes through this module (LangChain)."""
from typing import TypeVar

from anthropic import AnthropicError
from langchain_anthropic import ChatAnthropic
from langchain_core.exceptions import LangChainException
from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import BaseModel

from common.config import settings
from common.logger import logger
from exceptions.custom_exceptions import ServiceException

# Low-cost model for the router, answers and comparisons.
APP_MODEL = "claude-haiku-5-5"

UNAVAILABLE = "The AI service is temporarily unavailable."

Schema = TypeVar("Schema", bound=BaseModel)


def build_chat_model(
    model: str = APP_MODEL,
    effort: str = "medium",
    max_tokens: int = 16000,
    **options,
) -> ChatAnthropic:
    """`effort` sets how much the model thinks; thinking counts as output.

    Uses ANTHROPIC_API_KEY from .env if set. Otherwise the Claude SDK finds
    the credentials itself, such as an `ant auth login` sign-in.
    """
    if settings.ANTHROPIC_API_KEY:
        options["api_key"] = settings.ANTHROPIC_API_KEY
    return ChatAnthropic(
        model=model,
        reasoning_effort=effort,
        max_tokens=max_tokens,
        **options,
    )


def generate_text(llm: ChatAnthropic, system: str, prompt: str) -> str:
    response = _call(llm, system, prompt)
    text = response.text.strip()
    _check_finished(response, has_content=bool(text))
    return text


def generate_structured(
    llm: ChatAnthropic, schema: type[Schema], system: str, prompt: str
) -> Schema:
    """Returns an instance of `schema`; Claude is constrained to match it."""
    structured = llm.with_structured_output(
        schema, method="json_schema", include_raw=True
    )
    result = _call(structured, system, prompt)
    _check_finished(result["raw"], has_content=result["parsed"] is not None)
    return result["parsed"]


def _call(runnable, system: str, prompt: str):
    try:
        return runnable.invoke(
            [SystemMessage(system), HumanMessage(prompt)]
        )
    # The SDK reports missing credentials as a TypeError.
    except (AnthropicError, LangChainException, TypeError) as exc:
        logger.exception("Claude request failed")
        raise ServiceException(UNAVAILABLE) from exc


def _check_finished(response, has_content: bool) -> None:
    """A refused, cut-off or empty reply arrives as a success, not an error."""
    reason = response.response_metadata.get("stop_reason")
    if reason in ("refusal", "max_tokens") or not has_content:
        logger.error("Claude gave no usable reply (stop_reason=%s)", reason)
        raise ServiceException(
            "The AI service could not complete this request."
        ) from RuntimeError(f"no usable reply, stop_reason={reason}")
