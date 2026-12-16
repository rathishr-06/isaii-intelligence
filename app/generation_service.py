"""Stage: answer generation with the configured Ollama chat model (Qwen 2.5).

Generation is not streamed. While the model works, the UI shows the stage as
``running`` (a real backend state), and afterwards it shows the measured
latency. Token counts and speed come from Ollama's own response metadata
(``prompt_eval_count``, ``eval_count``, ``eval_duration``) and are shown only
when Ollama actually returns them.
"""

from __future__ import annotations

import time
from datetime import datetime, timezone

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import HumanMessage, SystemMessage

ABSTAIN_ANSWER = "I don't have enough information in the indexed company sources to answer that."

SYSTEM_PROMPT_TEMPLATE = """You are Isaii Intelligence, an assistant that answers questions about {company} using ONLY the numbered sources provided in the context.

Rules:
1. Use only facts stated in the context. Never use outside knowledge and never guess.
2. After each sentence that uses a source, cite it with its label in square brackets, e.g. [S1] or [S1][S3].
3. Only cite labels that appear in the context.
4. If the context does not contain the answer, reply with exactly: "{abstain}"
5. Do not answer questions about private individuals or personal information.
6. Be concise and factual.

This is an unofficial technical prototype; it does not speak for {company}."""

USER_PROMPT_TEMPLATE = """Context:
{context}

Question: {question}

Answer (with [S#] citations):"""


def build_llm(settings) -> BaseChatModel:
    from langchain_ollama import ChatOllama

    return ChatOllama(
        model=settings.llm_model,
        base_url=settings.ollama_base_url,
        temperature=settings.llm_temperature,
        client_kwargs={"timeout": settings.llm_timeout_seconds},
    )


def build_gemini_llm(settings) -> BaseChatModel:
    from langchain_google_genai import ChatGoogleGenerativeAI

    return ChatGoogleGenerativeAI(
        model=settings.llm_model,
        google_api_key=settings.gemini_api_key or None,
        temperature=settings.llm_temperature,
        timeout=settings.llm_timeout_seconds,
        max_retries=2,
    )


def build_chat_model(settings) -> BaseChatModel:
    if settings.llm_provider == "gemini":
        return build_gemini_llm(settings)
    return build_llm(settings)


def build_prompts(company: str, context: str, question: str) -> tuple[str, str]:
    system = SYSTEM_PROMPT_TEMPLATE.format(company=company, abstain=ABSTAIN_ANSWER)
    user = USER_PROMPT_TEMPLATE.format(context=context, question=question)
    return system, user


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def generate(llm: BaseChatModel, model_name: str, system_prompt: str, user_prompt: str) -> dict:
    started = _now()
    t0 = time.perf_counter()
    message = llm.invoke([SystemMessage(content=system_prompt), HumanMessage(content=user_prompt)])
    latency = round((time.perf_counter() - t0) * 1000, 2)
    meta = getattr(message, "response_metadata", {}) or {}
    usage = getattr(message, "usage_metadata", None) or {}

    prompt_tokens = meta.get("prompt_eval_count", usage.get("input_tokens"))
    completion_tokens = meta.get("eval_count", usage.get("output_tokens"))
    eval_duration_ns = meta.get("eval_duration")
    tokens_per_second = None
    if completion_tokens and eval_duration_ns:
        tokens_per_second = round(completion_tokens / (eval_duration_ns / 1e9), 2)

    # Some providers (e.g. Gemini) return a list of content blocks; .text joins
    # the text parts in langchain-core 1.x.
    text = getattr(message, "text", None)
    if callable(text) and not isinstance(text, str):  # langchain-core < 1.0: method
        text = text()
    if isinstance(text, str):
        content = str(text)
    else:
        content = message.content if isinstance(message.content, str) else str(message.content)
    return {
        "model": model_name,
        "answer": content.strip(),
        "started_at": started,
        "finished_at": _now(),
        "latency_ms": latency,
        "usage": {
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion_tokens,
            "tokens_per_second": tokens_per_second,
            "ollama_total_duration_ms": round(meta["total_duration"] / 1e6, 2) if meta.get("total_duration") else None,
            "ollama_load_duration_ms": round(meta["load_duration"] / 1e6, 2) if meta.get("load_duration") else None,
            "source": "ollama response metadata" if "eval_count" in meta else ("langchain usage_metadata" if usage else "not reported by model"),
        },
        "streaming": False,
    }
