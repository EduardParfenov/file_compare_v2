"""Тесты-спецификации для этапа 3 плана `fix-diff-semantics`.

Проверяют расширенный контракт `POST /api/v1/compare`: постраничные diff
колонтитулов, строки с координатами, операцию MOVED и новые ключи summary.
Тесты написаны до реализации и должны быть красными.
"""

from __future__ import annotations

from pathlib import Path

import fitz


def _make_pdf(tmp_path: Path, name: str, main: str, footer: str) -> str:
    """Создать PDF с основным текстом и нижним колонтитулом."""
    path = tmp_path / name
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 100), main, fontsize=12)
    page.insert_text((72, page.rect.height - 20), footer, fontsize=10)
    doc.save(str(path))
    doc.close()
    return str(path)


def test_compare_exposes_full_semantic_contract(client, tmp_path: Path) -> None:
    """Ответ содержит новые поля и сохраняет прежние."""
    pdf_a = _make_pdf(tmp_path, "a.pdf", "Alpha paragraph", "Foot A")
    pdf_b = _make_pdf(tmp_path, "b.pdf", "Alpha paragraph Beta", "Foot B")

    with open(pdf_a, "rb") as f_a, open(pdf_b, "rb") as f_b:
        response = client.post(
            "/api/v1/compare",
            files={
                "file_a": ("a.pdf", f_a, "application/pdf"),
                "file_b": ("b.pdf", f_b, "application/pdf"),
            },
        )

    assert response.status_code == 200
    body = response.json()

    # Новые поля — их нет в текущей реализации.
    assert "header_diff" in body
    assert "header_diff_pages" in body
    assert "footer_diff_pages" in body
    assert isinstance(body["header_diff_pages"], list)
    assert isinstance(body["footer_diff_pages"], list)

    page_left = body["coords_left"]["pages"][0]
    page_right = body["coords_right"]["pages"][0]
    assert "header_lines" in page_left
    assert "footer_lines" in page_left
    assert "header_lines" in page_right
    assert "footer_lines" in page_right
    assert "bbox" in page_left["footer_lines"][0]
    assert "char_start" in page_left["footer_lines"][0]

    assert "moved_chars" in body["summary"]
    assert "header_footer_chars" in body["summary"]

    # Обратная совместимость сохраняется.
    assert "left_panel" in body
    assert "right_panel" in body
    assert "footer_diff" in body
    assert "words" in page_left
    assert "equal_chars" in body["summary"]
    assert "meta" in body
