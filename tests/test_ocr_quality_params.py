"""Тесты безопасных параметров предобработки скана (improve-scanned-ocr-quality).

Проверяют пункты 1.1–1.3 матрицы ``tasks.md`` на синтетических сканах из
``tmp_path``. Приватные ``input/`` и ``.env`` в тестах не используются.
"""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import fitz
import ocrmypdf

from services.pdf_handler import extract_text_and_coords, normalize_scanned_pdf


def _install_ocr_spy(
    monkeypatch: Any,
    calls: list[dict[str, Any]],
    *,
    real: bool = False,
) -> None:
    """Подменить `ocrmypdf.ocr` шпионом, при желании делегируя настоящему вызову.

    Args:
        monkeypatch: Объект подмены pytest.
        calls: Список, куда записываются именованные аргументы вызова.
        real: Вызывать ли настоящий `ocrmypdf.ocr` после записи аргументов.
    """
    original = ocrmypdf.ocr

    def _spy(input_file_or_options: Any, output_file: Any = None, **kwargs: Any) -> Any:
        calls.append(dict(kwargs))
        if real:
            return original(input_file_or_options, output_file, **kwargs)
        shutil.copyfile(str(input_file_or_options), str(output_file))
        with fitz.open(str(output_file)) as doc:
            for token in str(kwargs["pages"]).split(","):
                doc[int(token.strip()) - 1].insert_text(
                    (72, 100), "Hello World", fontsize=18
                )
            doc.saveIncr()
        return None

    monkeypatch.setattr("services.pdf_handler.ocrmypdf.ocr", _spy)


def _assert_safe_params(call: dict[str, Any]) -> None:
    """Проверить фиксированный набор безопасных параметров OCR из D1."""
    assert call["pages"] == "1"
    assert call["language"] == "rus+eng"
    assert call["optimize"] == 0
    assert call["oversample"] == 300
    assert call["tesseract_pagesegmode"] == 3
    assert call["rotate_pages"] is False
    assert call["deskew"] is False
    assert call["clean"] is False
    assert "tessedit_char_whitelist" not in str(call.get("tesseract_config", ""))


def test_ocr_called_with_safe_preprocessing(make_scanned_pdf, monkeypatch) -> None:
    """1.1: вызов OCR передаёт безопасные параметры предобработки."""
    scan = make_scanned_pdf("Hello World", "params.pdf")
    calls: list[dict[str, Any]] = []
    _install_ocr_spy(monkeypatch, calls)

    normalize_scanned_pdf(scan)

    assert len(calls) == 1
    _assert_safe_params(calls[0])


def test_mixed_pdf_preprocessing_only_for_empty_pages(
    make_mixed_pdf, monkeypatch
) -> None:
    """1.2: предобработка применяется только к странице без текстового слоя."""
    mixed = make_mixed_pdf("mixed_params.pdf")
    first_before = extract_text_and_coords(mixed)["pages"][0]
    calls: list[dict[str, Any]] = []

    def _fake_ocr(
        input_file_or_options: Any, output_file: Any = None, **kwargs: Any
    ) -> None:
        calls.append(dict(kwargs))
        shutil.copyfile(str(input_file_or_options), str(output_file))
        with fitz.open(str(output_file)) as doc:
            for token in str(kwargs["pages"]).split(","):
                doc[int(token.strip()) - 1].insert_text(
                    (72, 100), "Recognized second page", fontsize=18
                )
            doc.saveIncr()

    monkeypatch.setattr("services.pdf_handler.ocrmypdf.ocr", _fake_ocr)

    data = extract_text_and_coords(normalize_scanned_pdf(mixed))

    assert len(calls) == 1
    assert calls[0]["pages"] == "2"
    assert calls[0]["oversample"] == 300
    assert data["pages"][0]["text"] == first_before["text"]
    assert data["pages"][0]["words"] == first_before["words"]
    assert "Recognized second page" in data["pages"][1]["text"]


def test_real_ocr_preserves_page_geometry(make_scanned_pdf, monkeypatch) -> None:
    """1.3: настоящий OCR с безопасными параметрами сохраняет геометрию страницы."""
    scan = make_scanned_pdf(
        "Hello World\nThis is a scanned document.", "real_params.pdf"
    )
    with fitz.open(scan) as doc:
        original_size = (doc[0].rect.width, doc[0].rect.height)
    calls: list[dict[str, Any]] = []
    _install_ocr_spy(monkeypatch, calls, real=True)

    data = extract_text_and_coords(normalize_scanned_pdf(scan))
    page = data["pages"][0]

    assert len(calls) == 1
    assert calls[0]["oversample"] == 300
    assert calls[0]["tesseract_pagesegmode"] == 3
    assert (page["width"], page["height"]) == original_size
    assert "Hello" in data["full_text"]
    assert page["words"]
    for word in page["words"]:
        assert 0 <= word["x0"] <= word["x1"] <= page["width"] + 1
        assert 0 <= word["y0"] <= word["y1"] <= page["height"] + 1


def test_failure_and_temp_cleanup_with_new_params(
    make_scanned_pdf, monkeypatch
) -> None:
    """1.9: при сбое OCR параметры переданы, ошибка понятная, temp-файл удалён."""
    from services.pdf_handler import PdfHandlerError

    scan = make_scanned_pdf("Hello World", "fail_params.pdf")
    calls: list[dict[str, Any]] = []
    output_paths: list[str] = []

    def _failing_ocr(
        input_file_or_options: Any, output_file: Any = None, **kwargs: Any
    ) -> None:
        calls.append(dict(kwargs))
        output_paths.append(str(output_file))
        raise RuntimeError("tesseract failed: /tmp/opencode/secret_dir/scan.pdf")

    monkeypatch.setattr("services.pdf_handler.ocrmypdf.ocr", _failing_ocr)

    try:
        normalize_scanned_pdf(scan)
    except PdfHandlerError as exc:
        assert "1" in str(exc)
        assert "/tmp" not in str(exc)
        assert "secret_dir" not in str(exc)
        assert "tesseract" not in str(exc)
    else:
        raise AssertionError("Ожидалась PdfHandlerError при сбое OCR")

    assert len(calls) == 1
    assert calls[0]["oversample"] == 300
    assert all(not Path(path).exists() for path in output_paths)
