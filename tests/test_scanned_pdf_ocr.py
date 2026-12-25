"""Тесты OCR для сканированных и смешанных PDF (change add-scanned-pdf-ocr).

Все входные данные — синтетические PDF из ``tmp_path`` (фабрики
``make_scanned_pdf`` / ``make_mixed_pdf`` из ``tests/conftest.py``).
Приватные ``input/`` и ``.env`` в тестах не используются.

Матрица входов и ожидаемых результатов: ``tests/OCR_TEST_MATRIX.md``.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import fitz
import pytest

from config import Settings
from services.pdf_handler import PdfHandlerError, extract_text_and_coords

DEFAULT_OCR_TEXT = "Hello World\nThis is a scanned document."
EXPECTED_COMPARE_KEYS = {
    "ok",
    "left_panel",
    "right_panel",
    "coords_left",
    "coords_right",
    "summary",
    "meta",
}


def _normalize(pdf_path: str) -> str:
    """Вызвать публичную нормализацию OCR (импорт отложен для честного красного прогона)."""
    from services.pdf_handler import normalize_scanned_pdf

    return normalize_scanned_pdf(pdf_path)


def _install_fake_ocr(
    monkeypatch: pytest.MonkeyPatch,
    calls: list[dict[str, Any]],
    *,
    error: Exception | None = None,
    recognized_text: str | None = DEFAULT_OCR_TEXT,
) -> None:
    """Подменить `ocrmypdf.ocr`: записать вызов и добавить текстовый слой."""

    def _fake_ocr(
        input_file_or_options: Any,
        output_file: Any = None,
        *,
        language: Any = None,
        pages: str | None = None,
        **kwargs: Any,
    ) -> None:
        source = str(input_file_or_options)
        destination = str(output_file)
        calls.append(
            {
                "input_file": source,
                "output_file": destination,
                "pages": pages,
                "language": language,
            }
        )
        if error is not None:
            raise error
        shutil.copyfile(source, destination)
        if recognized_text is None:
            return
        doc = fitz.open(destination)
        try:
            for token in str(pages).split(","):
                page = doc[int(token.strip()) - 1]
                if not page.get_text("text").strip():
                    page.insert_text((72, 100), recognized_text, fontsize=18)
            doc.saveIncr()
        finally:
            doc.close()

    monkeypatch.setattr("services.pdf_handler.ocrmypdf.ocr", _fake_ocr)


def _post_compare(client, path_a: str, path_b: str):
    """Отправить два локальных PDF на /api/v1/compare."""
    with open(path_a, "rb") as f_a, open(path_b, "rb") as f_b:
        return client.post(
            "/api/v1/compare",
            files={
                "file_a": ("a.pdf", f_a, "application/pdf"),
                "file_b": ("b.pdf", f_b, "application/pdf"),
            },
        )


def _assert_bboxes_inside_pages(payload: dict) -> None:
    """Проверить, что координаты всех слов и блоков лежат в границах страниц."""
    for side in ("coords_left", "coords_right"):
        for page in payload[side]["pages"]:
            width, height = page["width"], page["height"]
            for item in [*page["words"], *page["blocks"]]:
                assert 0 <= item["x0"] <= item["x1"] <= width + 1
                assert 0 <= item["y0"] <= item["y1"] <= height + 1


def test_scanned_pdf_extract_text_and_coords(make_scanned_pdf, monkeypatch):
    """1.2 / сценарий «PDF без текстового слоя»: скан даёт текст, слова и юниты."""
    scan = make_scanned_pdf(DEFAULT_OCR_TEXT, "scan.pdf")
    with fitz.open(scan) as doc:
        assert doc[0].get_text("text").strip() == ""
    calls: list[dict[str, Any]] = []
    _install_fake_ocr(monkeypatch, calls)

    data = extract_text_and_coords(_normalize(scan))

    assert len(calls) == 1
    assert calls[0]["pages"] == "1"
    assert calls[0]["language"] == "rus+eng"
    assert data["page_count"] == 1
    assert data["full_text"].strip()
    assert data["pages"][0]["words"]
    assert data["units"]
    _assert_bboxes_inside_pages({"coords_left": data, "coords_right": data})


def test_mixed_pdf_ocr_only_for_pages_without_text_layer(make_mixed_pdf, monkeypatch):
    """1.3 / сценарий «Смешанный PDF»: OCR только для страницы без текстового слоя."""
    mixed = make_mixed_pdf("mixed.pdf")
    original_first = extract_text_and_coords(mixed)["pages"][0]
    calls: list[dict[str, Any]] = []
    _install_fake_ocr(monkeypatch, calls)

    data = extract_text_and_coords(_normalize(mixed))

    assert len(calls) == 1
    assert calls[0]["pages"] == "2"
    assert calls[0]["language"] == "rus+eng"
    assert data["page_count"] == 2
    assert data["pages"][0]["text"] == original_first["text"]
    assert data["pages"][0]["words"] == original_first["words"]
    assert data["pages"][0]["text"].strip()
    assert data["pages"][1]["text"].strip()


def test_compare_two_scanned_pdfs(client, make_scanned_pdf, monkeypatch):
    """1.4 / сценарий «Успешное извлечение»: /compare на двух сканах даёт 200 и diff."""
    scan_a = make_scanned_pdf(DEFAULT_OCR_TEXT, "scan_a.pdf")
    scan_b = make_scanned_pdf(
        "Hello World\nThis is a scanned document.\nAdded scanned paragraph.",
        "scan_b.pdf",
    )
    calls: list[dict[str, Any]] = []
    _install_fake_ocr(monkeypatch, calls)

    response = _post_compare(client, scan_a, scan_b)

    assert response.status_code == 200
    body = response.json()
    assert set(body) == EXPECTED_COMPARE_KEYS
    assert len(calls) == 2
    assert body["left_panel"]["blocks"] or body["right_panel"]["blocks"]
    assert body["summary"]
    assert body["meta"]["page_count_a"] == 1
    assert body["meta"]["page_count_b"] == 1
    _assert_bboxes_inside_pages(body)


def test_compare_ocr_failure_returns_clear_error(client, make_scanned_pdf, monkeypatch):
    """1.5 / сценарий «Сбой OCR»: HTTP 400 без внутренних путей и деталей движка."""
    scan = make_scanned_pdf(DEFAULT_OCR_TEXT, "scan_fail.pdf")
    calls: list[dict[str, Any]] = []
    _install_fake_ocr(
        monkeypatch,
        calls,
        error=RuntimeError(
            "tesseract failed: /tmp/opencode/secret_dir/scan_fail.pdf not readable"
        ),
    )

    response = _post_compare(client, scan, scan)

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "OCR" in detail or "распозна" in detail
    assert "1" in detail
    assert "/tmp" not in detail
    assert "secret_dir" not in detail
    assert "tesseract" not in detail
    assert "left_panel" not in response.json()


def test_compare_empty_ocr_result_returns_error_with_page_number(
    client, make_scanned_pdf, monkeypatch
):
    """1.5: пустой распознанный текст после OCR — ошибка с номером страницы."""
    scan = make_scanned_pdf(DEFAULT_OCR_TEXT, "scan_empty.pdf")
    calls: list[dict[str, Any]] = []
    _install_fake_ocr(monkeypatch, calls, recognized_text=None)

    response = _post_compare(client, scan, scan)

    assert response.status_code == 400
    assert "1" in response.json()["detail"]
    assert "left_panel" not in response.json()


def test_compare_runs_ocr_in_threadpool(client, make_scanned_pdf, monkeypatch):
    """Решение 5: нормализация вызывается через asyncio.to_thread, не в event loop."""
    import main

    scan = make_scanned_pdf(DEFAULT_OCR_TEXT, "scan_thread.pdf")
    calls: list[dict[str, Any]] = []
    _install_fake_ocr(monkeypatch, calls)
    to_thread_calls: list[str] = []
    original_to_thread = main.asyncio.to_thread

    async def _tracked_to_thread(func, *args, **kwargs):
        to_thread_calls.append(getattr(func, "__name__", "<callable>"))
        return await original_to_thread(func, *args, **kwargs)

    monkeypatch.setattr(main.asyncio, "to_thread", _tracked_to_thread)

    response = _post_compare(client, scan, scan)

    assert response.status_code == 200
    assert "normalize_scanned_pdf" in to_thread_calls


def test_temp_files_removed_after_compare_and_on_ocr_failure(
    client, make_scanned_pdf, monkeypatch
):
    """1.7: удаляются исходные temp-файлы и временный OCR-PDF при успехе и сбое."""
    import main

    scan = make_scanned_pdf(DEFAULT_OCR_TEXT, "scan_tmp.pdf")
    upload_paths: list[str] = []
    original_save = main._save_upload_to_tmp

    async def _tracked_save(upload):
        path = await original_save(upload)
        upload_paths.append(path)
        return path

    monkeypatch.setattr(main, "_save_upload_to_tmp", _tracked_save)
    calls: list[dict[str, Any]] = []
    _install_fake_ocr(monkeypatch, calls)

    ok_response = _post_compare(client, scan, scan)
    assert ok_response.status_code == 200
    assert len(calls) == 2
    assert upload_paths
    assert all(not Path(p).exists() for p in upload_paths)
    assert all(not Path(call["output_file"]).exists() for call in calls)

    calls.clear()
    upload_paths.clear()
    _install_fake_ocr(monkeypatch, calls, error=RuntimeError("OCR недоступен"))
    fail_response = _post_compare(client, scan, scan)
    assert fail_response.status_code == 400
    assert upload_paths
    assert all(not Path(p).exists() for p in upload_paths)
    assert all(not Path(call["output_file"]).exists() for call in calls)


def test_ocr_languages_default():
    """Решение 7: OCR_LANGUAGES по умолчанию = rus+eng и есть в .env.example."""
    settings = Settings.from_env({})
    assert settings.OCR_LANGUAGES == "rus+eng"
    env_example = Path(__file__).resolve().parents[1] / ".env.example"
    assert "OCR_LANGUAGES=rus+eng" in env_example.read_text(encoding="utf-8")


def test_real_ocr_recognizes_synthetic_scan(make_scanned_pdf):
    """Сценарий «PDF без текстового слоя»: настоящий OCRmyPDF + Tesseract."""
    scan = make_scanned_pdf("Hello World\nThis is a scanned document.", "real_scan.pdf")

    data = extract_text_and_coords(_normalize(scan))

    assert data["page_count"] == 1
    assert "Hello" in data["full_text"]
    assert data["pages"][0]["words"]
    _assert_bboxes_inside_pages({"coords_left": data, "coords_right": data})


def test_pdf_no_text_without_image_still_raises(pdf_no_text, monkeypatch):
    """Пустая страница без изображения не даёт ложного текста после OCR."""
    calls: list[dict[str, Any]] = []
    _install_fake_ocr(monkeypatch, calls, recognized_text=None)

    with pytest.raises(PdfHandlerError):
        extract_text_and_coords(_normalize(pdf_no_text))
