"""Тесты-спецификации для этапов 1–2 плана `fix-diff-semantics`.

Проверяют контракт извлечения (три потока, зоны header/footer, строки с
координатами) и поведение выравнивания (`MOVED`, дубли, внутренний diff).
Все тесты написаны до реализации и должны быть красными на текущем коде.
"""

from __future__ import annotations

import importlib
from pathlib import Path

import fitz
import pytest

from services.pdf_handler import extract_text_and_coords


def _make_layered_pdf(
    tmp_path: Path,
    name: str,
    pages: list[dict[str, object]],
) -> str:
    """Собрать PDF со строками тела, верхним и нижним колонтитулами.

    Args:
        tmp_path: Временный каталог pytest.
        name: Имя файла.
        pages: Список словарей с ключами header, main, footer.

    Returns:
        Путь к созданному PDF.
    """
    path = tmp_path / name
    doc = fitz.open()
    for spec in pages:
        page = doc.new_page()
        header = str(spec.get("header", ""))
        footer = str(spec.get("footer", ""))
        if header:
            page.insert_text((72, 20), header, fontsize=10)
        for index, line in enumerate(spec.get("main", [])):  # type: ignore[union-attr]
            page.insert_text((72, 100 + index * 20), str(line), fontsize=12)
        if footer:
            page.insert_text((72, page.rect.height - 20), footer, fontsize=10)
    doc.save(str(path))
    doc.close()
    return str(path)


def test_extraction_exposes_three_streams(tmp_path: Path) -> None:
    """Потоки main/header/footer разделены, строки несут bbox и индексы."""
    pdf = _make_layered_pdf(
        tmp_path,
        "streams.pdf",
        [{"header": "ACME", "main": ["Body"], "footer": "1"}],
    )

    data = extract_text_and_coords(pdf)
    page = data["pages"][0]

    assert page["header_text"] == "ACME"
    assert page["footer_text"] == "1"
    assert "Body" in page["text"]
    assert "ACME" not in page["text"]
    assert "1" not in page["text"]

    assert len(page["header_lines"]) == 1
    assert len(page["footer_lines"]) == 1
    header_line = page["header_lines"][0]
    footer_line = page["footer_lines"][0]
    assert header_line["stream"] == "header"
    assert footer_line["stream"] == "footer"
    assert header_line["bbox"][1] > 0
    assert footer_line["bbox"][3] > header_line["bbox"][3]
    assert header_line["char_start"] == 0
    assert footer_line["char_end"] > footer_line["char_start"]
    assert page["words"][0]["stream"] == "main"


def test_header_footer_zones_use_defaults(tmp_path: Path) -> None:
    """По умолчанию зоны по 40 pt, порог повторяемости — 3 страницы."""
    pages = [{"header": "HEAD", "main": ["Body"], "footer": "COMMON"} for _ in range(3)]
    pages.append({"header": "HEAD", "main": ["Body"], "footer": "UNIQUE"})
    pdf = _make_layered_pdf(tmp_path, "zones.pdf", pages)

    data = extract_text_and_coords(pdf)

    assert [p["header_text"] for p in data["pages"]] == ["HEAD"] * 4
    assert [p["footer_text"] for p in data["pages"][:3]] == ["COMMON"] * 3
    assert data["pages"][3]["footer_text"] == ""
    assert "UNIQUE" in data["pages"][3]["text"]


def test_main_indices_are_not_shifted_by_service_zones(tmp_path: Path) -> None:
    """Индексы слов тела считаются в потоке main и не смещаются колонтитулом."""
    pdf = _make_layered_pdf(
        tmp_path,
        "indices.pdf",
        [{"header": "HEAD", "main": ["Alpha Beta"], "footer": "PAGE"}],
    )

    data = extract_text_and_coords(pdf)
    word = next(w for w in data["pages"][0]["words"] if w["word"] == "Alpha")
    stream_text = data["pages"][0]["text"]

    assert word["stream"] == "main"
    assert stream_text[word["global_char_start"] : word["global_char_end"]] == "Alpha"


def test_alignment_module_is_available() -> None:
    """Модуль выравнивания юнитов существует."""
    importlib.import_module("services.alignment")


def test_moved_unit_is_classified(tmp_path: Path) -> None:
    """Перенесённый юнит получает MOVED с источником и приёмником."""
    alignment = importlib.import_module("services.alignment")
    units_a = [
        {"unit_id": "a1", "text_hash": "h1", "page_no": 1, "bbox": [0, 0, 10, 10]},
        {"unit_id": "a2", "text_hash": "h2", "page_no": 1, "bbox": [0, 20, 10, 30]},
    ]
    units_b = [
        {"unit_id": "b1", "text_hash": "h2", "page_no": 1, "bbox": [0, 0, 10, 10]},
        {"unit_id": "b2", "text_hash": "h1", "page_no": 1, "bbox": [0, 20, 10, 30]},
    ]

    result = alignment.align_units(units_a, units_b)

    moved = [item for item in result if item["op"] == "MOVED"]
    assert len(moved) == 2
    assert {item["source_unit_id"] for item in moved} == {"a1", "a2"}
    assert {item["target_unit_id"] for item in moved} == {"b2", "b1"}


def test_ambiguous_duplicate_is_not_moved() -> None:
    """Неоднозначные дубли не помечаются MOVED."""
    alignment = importlib.import_module("services.alignment")
    units_a = [
        {"unit_id": "a1", "text_hash": "same", "page_no": 1, "bbox": [0, 0, 10, 10]},
        {"unit_id": "a2", "text_hash": "same", "page_no": 1, "bbox": [0, 20, 10, 30]},
    ]
    units_b = [
        {"unit_id": "b1", "text_hash": "same", "page_no": 1, "bbox": [0, 40, 10, 50]},
    ]

    result = alignment.align_units(units_a, units_b)

    assert not [item for item in result if item["op"] == "MOVED"]
    assert [item["op"] for item in result].count("DELETE") >= 1


@pytest.mark.parametrize("key", ["moved_chars", "header_footer_chars"])
def test_summary_has_new_keys(key: str) -> None:
    """Сводка содержит новые ключи и сохраняет старые."""
    from services.diff_engine import compute_diff

    # Вход: исходный текст «Alpha», изменённый «Alpha Beta».
    summary = compute_diff("Alpha", "Alpha Beta")["summary"]
    assert key in summary
    assert "equal_chars" in summary
