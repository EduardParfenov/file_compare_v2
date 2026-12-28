"""Тесты зон колонтитулов для коротких документов (improve-scanned-ocr-quality).

Проверяют пункты 1.6 и 1.7 матрицы ``tasks.md`` на синтетических PDF из
``tmp_path``; ``input/`` и ``.env`` не используются.
"""

from __future__ import annotations

from pathlib import Path

import fitz

from services.pdf_handler import extract_text_and_coords


def _make_short_doc(
    path: Path, lines: list[tuple[float, float, str]], font_path: str
) -> str:
    """Создать одностраничный PDF с заданными координатами строк.

    Args:
        path: Путь к файлу.
        lines: Строки ``(x, y, текст)`` в пунктах страницы A4.
        font_path: Путь к шрифту с поддержкой кириллицы.

    Returns:
        Путь к созданному PDF.
    """
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    page.insert_font(fontname="cyr", fontfile=font_path)
    for x, y, text in lines:
        page.insert_text((x, y), text, fontsize=10, fontname="cyr")
    doc.save(str(path))
    doc.close()
    return str(path)


def test_single_page_body_line_near_bottom_stays_in_main(
    tmp_path: Path, cyrillic_font: str
) -> None:
    """1.6: длинная строка тела у нижнего поля не становится колонтитулом."""
    long_body = "Длинная строка основного текста письма, расположенная у нижнего поля"
    long_header = "Заголовок письма на всю ширину бланка организации ВЕКТОР"
    path = _make_short_doc(
        tmp_path / "short_zones.pdf",
        [
            (72.0, 18.0, "БЛАНК"),
            (72.0, 45.0, long_header),
            (72.0, 160.0, "Основной абзац письма."),
            (72.0, 800.0, long_body),
            (72.0, 828.0, "Стр. 1"),
        ],
        cyrillic_font,
    )

    page = extract_text_and_coords(path)["pages"][0]

    assert long_body in page["text"]
    assert long_header in page["text"]
    assert long_body not in page["footer_text"]
    assert long_header not in page["header_text"]
    assert "Стр. 1" in page["footer_text"]
    assert "БЛАНК" in page["header_text"]


def test_short_footer_at_edge_and_multipage_repeated_footer(
    tmp_path: Path, post_compare, cyrillic_font: str
) -> None:
    """1.7: короткий колонтитул у края и повторяющийся 60 pt колонтитул работают."""
    long_body = "Длинная строка основного текста письма, расположенная у нижнего поля"
    base = [
        (72.0, 18.0, "БЛАНК"),
        (72.0, 160.0, "Основной абзац письма."),
        (72.0, 800.0, long_body),
    ]
    path_a = _make_short_doc(
        tmp_path / "edge_a.pdf", [*base, (72.0, 828.0, "Стр. 1")], cyrillic_font
    )
    path_b = _make_short_doc(
        tmp_path / "edge_b.pdf", [*base, (72.0, 828.0, "Стр. 2")], cyrillic_font
    )

    response = post_compare(path_a, path_b)
    assert response.status_code == 200
    payload = response.json()
    footer_a = payload["coords_left"]["pages"][0]["footer_lines"]
    footer_b = payload["coords_right"]["pages"][0]["footer_lines"]
    assert [line["op"] for line in footer_a] == ["DELETE"]
    assert [line["op"] for line in footer_b] == ["INSERT"]
    assert long_body in payload["coords_left"]["pages"][0]["text"]
    assert long_body in payload["coords_right"]["pages"][0]["text"]

    multi_lines = [
        (72.0, 45.0, "Header stable"),
        (72.0, 120.0, "Body line"),
        (72.0, 790.0, "Common footer"),
    ]
    doc = fitz.open()
    for _ in range(4):
        page = doc.new_page(width=595, height=842)
        page.insert_font(fontname="cyr", fontfile=cyrillic_font)
        for x, y, text in multi_lines:
            page.insert_text((x, y), text, fontsize=10, fontname="cyr")
    multi_path = tmp_path / "multi.pdf"
    doc.save(str(multi_path))
    doc.close()

    multi = extract_text_and_coords(str(multi_path))
    assert all(
        page["footer_text"].strip() == "Common footer" for page in multi["pages"]
    )
    assert all(
        page["header_text"].strip() == "Header stable" for page in multi["pages"]
    )
    assert all("Common footer" not in page["text"] for page in multi["pages"])
    assert all(
        all("Common footer" not in word["word"] for word in page["words"])
        for page in multi["pages"]
    )


def test_moved_signature_line_not_footer_insert(
    tmp_path: Path, post_compare, cyrillic_font: str
) -> None:
    """Перенесённая строка подписи не превращается в INSERT колонтитула."""
    signature = "Инженер АСУТП Петров"
    common = [
        (72.0, 160.0, "Раздел первый."),
        (72.0, 220.0, "Раздел второй."),
        (72.0, 420.0, "Сведения направлены адресату."),
    ]
    path_a = _make_short_doc(
        tmp_path / "move_a.pdf",
        [*common, (72.0, 620.0, signature), (72.0, 640.0, "Копия: Примерову")],
        cyrillic_font,
    )
    path_b = _make_short_doc(
        tmp_path / "move_b.pdf",
        [
            *common,
            (72.0, 680.0, "(846)"),
            (72.0, 700.0, "Дополнение к письму"),
            (72.0, 720.0, "Новый абзац"),
            (72.0, 790.0, signature),
        ],
        cyrillic_font,
    )

    response = post_compare(path_a, path_b)

    assert response.status_code == 200
    payload = response.json()
    for side in ("left_panel", "right_panel"):
        moved = [
            block["text"]
            for block in payload[side]["blocks"]
            if block["op"] == "MOVED" and block.get("text")
        ]
        assert any(signature in text for text in moved), side
    for side in ("coords_left", "coords_right"):
        ops = {
            line["op"]
            for page in payload[side]["pages"]
            for line in page["footer_lines"]
        }
        assert ops <= {"EQUAL"}
