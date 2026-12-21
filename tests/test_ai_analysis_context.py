"""Красные тесты change'а fix-ai-analysis-context для бэкенда.

Проверяется передача контекста из `/api/v1/analyze` в vLLM, обратная
совместимость с вызовом только с `prompt`, построение сообщений клиентом,
сохранение SSE-контракта и исправление docstring. vLLM мокируется; PDF для
проверки `/compare` создаются синтетически через фикстуры `tmp_path/make_pdf`.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

import services.vllm_client as vllm_module
from services.vllm_client import VllmClient, VllmClientError

#: Вход: контекст результата /compare — сводка, метаданные и изменённые блоки.
CONTEXT: dict[str, Any] = {
    "summary": {
        "equal_chars": 10,
        "inserted_chars": 1,
        "deleted_chars": 1,
        "moved_chars": 0,
    },
    "meta": {
        "file_a": "a.pdf",
        "file_b": "b.pdf",
        "page_count_a": 1,
        "page_count_b": 1,
    },
    "changes": [
        {"side": "left", "op": "DELETE", "text": "x", "char_start": 0, "char_end": 1},
        {"side": "right", "op": "INSERT", "text": "x", "char_start": 0, "char_end": 1},
    ],
}
CONTEXT_JSON = json.dumps(CONTEXT, ensure_ascii=False)


class _ChunkStream:
    """Async-итератор с заранее заданными фрагментами ответа модели."""

    def __init__(self, chunks: list[Any]) -> None:
        self._iterator = iter(chunks)

    def __aiter__(self) -> _ChunkStream:
        return self

    async def __anext__(self) -> Any:
        try:
            return next(self._iterator)
        except StopIteration as exc:
            raise StopAsyncIteration from exc


def _yield_chunk(text: str) -> Any:
    """Собрать минимальный chunk OpenAI API с текстом фрагмента."""
    delta = SimpleNamespace(content=text)
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta)])


async def _collect(stream: AsyncIterator[str]) -> list[str]:
    """Собрать все фрагменты async-генератора в список."""
    return [chunk async for chunk in stream]


class _RecordingVllmClient:
    """Мок vLLM: записывает аргументы и имитирует сбой до/в середине стрима."""

    def __init__(self, *, fail: bool = False, fail_mid_stream: bool = False) -> None:
        self.calls: list[dict[str, Any]] = []
        self.fail = fail
        self.fail_mid_stream = fail_mid_stream

    async def stream_analysis(self, prompt: str, **kwargs: Any) -> AsyncIterator[str]:
        self.calls.append({"prompt": prompt, **kwargs})
        if self.fail:
            raise VllmClientError("vLLM недоступен")
        yield "часть ответа"
        if self.fail_mid_stream:
            raise VllmClientError("соединение оборвано")

    async def stream_analysis_with_image(
        self,
        system_prompt: str,
        image_base64: str,
        image_mime_type: str = "image/png",
        **kwargs: Any,
    ) -> AsyncIterator[str]:
        yield "страница проанализирована"


def _sse_frames(body: str) -> list[dict[str, str | None]]:
    """Разобрать тело SSE на кадры {event, data}."""
    frames: list[dict[str, str | None]] = []
    for block in body.split("\n\n"):
        block = block.strip()
        if not block:
            continue
        event = None
        data = None
        for line in block.split("\n"):
            if line.startswith("event:"):
                event = line[len("event:") :].strip()
            elif line.startswith("data:"):
                data = line[len("data:") :].strip()
        frames.append({"event": event, "data": data})
    return frames


# ---------------------------------------------------------------------------
# 1.3 /analyze: контекст доходит до клиента, вызов только с prompt работает
# ---------------------------------------------------------------------------


def test_analyze_passes_context_and_prompt_only_stays_compatible(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    """Контекст передаётся в клиент; старый вызов только с prompt принимается."""
    mock = _RecordingVllmClient()
    monkeypatch.setattr("main.vllm_client", mock)

    response = client.post(
        "/api/v1/analyze",
        data={"prompt": "разбери изменения", "context": CONTEXT_JSON},
    )

    assert response.status_code == 200
    assert mock.calls == [
        {"prompt": "разбери изменения", "context": CONTEXT_JSON}
    ]  # до правки: контекст не передан

    old_response = client.post("/api/v1/analyze", data={"prompt": "только промпт"})
    assert old_response.status_code == 200
    assert mock.calls[-1] == {"prompt": "только промпт", "context": None}


# ---------------------------------------------------------------------------
# 1.6 SSE-контракт при запросе с контекстом
# ---------------------------------------------------------------------------


def test_analyze_with_context_keeps_502_and_error_event(
    monkeypatch: pytest.MonkeyPatch, client: TestClient
) -> None:
    """Сбой до первого фрагмента — 502, в середине — event: error; контекст передан."""
    failing = _RecordingVllmClient(fail=True)
    monkeypatch.setattr("main.vllm_client", failing)
    response = client.post(
        "/api/v1/analyze",
        data={"prompt": "разбери изменения", "context": CONTEXT_JSON},
    )
    assert response.status_code == 502
    assert failing.calls == [
        {"prompt": "разбери изменения", "context": CONTEXT_JSON}
    ]  # до правки: контекст не передан

    mid_stream = _RecordingVllmClient(fail_mid_stream=True)
    monkeypatch.setattr("main.vllm_client", mid_stream)
    streamed = client.post(
        "/api/v1/analyze",
        data={"prompt": "разбери изменения", "context": CONTEXT_JSON},
    )
    assert streamed.status_code == 200
    frames = _sse_frames(streamed.text)
    assert any(frame["event"] == "error" for frame in frames)
    assert mid_stream.calls == [
        {"prompt": "разбери изменения", "context": CONTEXT_JSON}
    ]


# ---------------------------------------------------------------------------
# 1.4 Клиент vLLM: сообщения из инструкции и данных
# ---------------------------------------------------------------------------


def test_vllm_client_builds_messages_from_instruction_and_data() -> None:
    """При контексте — system + user, без контекста — только system."""
    client = VllmClient(
        api_url="http://vllm.invalid/v1", api_key="dummy-key", model="qwen3-vl-8b"
    )
    captured: dict[str, Any] = {}

    async def fake_create(**kwargs: Any) -> Any:
        captured.clear()
        captured.update(kwargs)
        return _ChunkStream([_yield_chunk("ответ")])

    client.client.chat.completions.create = fake_create  # type: ignore[method-assign]

    chunks = asyncio.run(
        _collect(client.stream_analysis("Инструкция", context=CONTEXT_JSON))
    )

    assert chunks == ["ответ"]
    assert captured["messages"] == [
        {"role": "system", "content": "Инструкция"},
        {"role": "user", "content": CONTEXT_JSON},
    ]  # до правки: аргумент context не принимается
    assert captured["temperature"] == 0.3
    assert captured["max_tokens"] == 1024

    captured.clear()
    asyncio.run(_collect(client.stream_analysis("Инструкция")))
    assert captured["messages"] == [{"role": "system", "content": "Инструкция"}]


# ---------------------------------------------------------------------------
# 1.7 Docstring клиента
# ---------------------------------------------------------------------------


def test_vllm_client_docstring_names_real_methods() -> None:
    """Docstring модуля описывает реальные методы, а не несуществующие."""
    doc = vllm_module.__doc__ or ""
    assert "stream_analysis" in doc
    assert "stream_analysis_with_image" in doc
    assert "analyze_changes" not in doc  # до правки: упоминается несуществующий метод
    assert "analyze_page" not in doc


# ---------------------------------------------------------------------------
# 1.8 Инфраструктура: синтетические PDF и отсутствие вызова vLLM в /compare
# ---------------------------------------------------------------------------


def test_compare_uses_synthetic_pdfs_and_never_calls_vllm(
    monkeypatch: pytest.MonkeyPatch,
    client: TestClient,
    pdf_a: str,
    pdf_b: str,
) -> None:
    """Сравнение синтетических PDF не обращается к ИИ-модели."""
    mock = _RecordingVllmClient()
    monkeypatch.setattr("main.vllm_client", mock)

    with open(pdf_a, "rb") as file_a, open(pdf_b, "rb") as file_b:
        response = client.post(
            "/api/v1/compare",
            files={
                "file_a": ("a.pdf", file_a, "application/pdf"),
                "file_b": ("b.pdf", file_b, "application/pdf"),
            },
        )

    assert response.status_code == 200
    assert mock.calls == []
