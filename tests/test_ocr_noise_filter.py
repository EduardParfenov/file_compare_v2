"""Тесты подавления графического OCR-шума (improve-scanned-ocr-quality).

Проверяют пункты 1.4, 1.5 и 1.8 матрицы ``tasks.md``. Источники входа — только
синтетические сканы из ``tmp_path``; ``input/`` и ``.env`` не читаются.
"""

from __future__ import annotations

from typing import Any

from services.pdf_handler import extract_text_and_coords, normalize_scanned_pdf

GARBAGE = ("\\57/", "NeFBH", "NoFBH", "TnH-or", "#2", "#22")


def _extracted_blob(data: dict[str, Any]) -> str:
    """Собрать весь текст извлечения: основной, зоны, юниты и слова."""
    parts = [data["full_text"]]
    for page in data["pages"]:
        for field in ("header_lines", "footer_lines"):
            parts.extend(line["text"] for line in page[field])
        parts.extend(word["word"] for word in page["words"])
    parts.extend(unit["text"] for unit in data["units"])
    return "\n".join(parts)


def _payload_blob(payload: dict[str, Any], side: str) -> str:
    """Собрать текст слов, строк зон и блоков из ответа /compare."""
    pages = payload[side]["pages"]
    parts = [word["word"] for page in pages for word in page["words"]]
    for page in pages:
        for field in ("header_lines", "footer_lines"):
            parts.extend(line["text"] for line in page[field])
    for panel in ("left_panel", "right_panel"):
        parts.extend(str(block.get("text", "")) for block in payload[panel]["blocks"])
    return "\n".join(parts)


def _payload_texts(
    payload: dict[str, Any], side: str, ops: tuple[str, ...]
) -> list[str]:
    """Собрать тексты блоков заданных операций из панели ответа /compare."""
    return [
        str(block.get("text", ""))
        for block in payload[side]["blocks"]
        if block["op"] in ops and block.get("text")
    ]


def _panel_text(payload: dict[str, Any], side: str) -> str:
    """Собрать видимый текст панели без дублирования блоков MOVED."""
    return "".join(
        str(block.get("text", ""))
        for block in payload[side]["blocks"]
        if block["op"] != "MOVED"
    )


def _all_zone_ops(payload: dict[str, Any], side: str) -> set[str]:
    """Собрать все операции строк колонтитулов панели ответа /compare."""
    return {
        str(line["op"])
        for page in payload[side]["pages"]
        for field in ("header_lines", "footer_lines")
        for line in page[field]
    }


def test_graphic_noise_lines_not_in_streams(make_letter_scans, post_compare) -> None:
    """1.4: мусорные строки бланка не попадают в потоки и не дают ложный diff."""
    garbage_a = [
        (72.0, 50.0, "\\57/ & #2"),
        (72.0, 65.0, "NeFBH-TnH-or _"),
        (72.0, 80.0, "& / #2"),
    ]
    garbage_b = [
        (72.0, 50.0, "\\57/ & #22"),
        (72.0, 65.0, "NoFBH-TnH-or _"),
        (72.0, 80.0, "& / #22"),
    ]
    clean = [
        (72.0, 100.0, "Акционерное общество ВЕКТОР"),
        (72.0, 120.0, "Исх. №ВК-101/2026"),
        (72.0, 160.0, "Основной текст письма без правок."),
    ]
    path_a, path_b = make_letter_scans(
        [*garbage_a, *clean], [*garbage_b, *clean], "noise"
    )

    response = post_compare(path_a, path_b)

    assert response.status_code == 200
    payload = response.json()
    blob = _payload_blob(payload, "coords_left")
    assert not [token for token in GARBAGE if token in blob]
    changed = _payload_texts(payload, "left_panel", ("DELETE",)) + _payload_texts(
        payload, "right_panel", ("INSERT",)
    )
    assert not [token for token in GARBAGE if any(token in text for text in changed)]
    assert payload["summary"]["equal_chars"] > 0
    assert payload["summary"]["inserted_chars"] == 0
    assert payload["summary"]["deleted_chars"] == 0


def test_five_real_edits_survive_noise_filter(
    make_letter_scans, letter_case, post_compare
) -> None:
    """1.5: пять известных правок остаются видимыми, переносы получают MOVED."""
    path_a, path_b = make_letter_scans(
        letter_case["lines_a"], letter_case["lines_b"], "edits"
    )

    response = post_compare(path_a, path_b)

    assert response.status_code == 200
    payload = response.json()
    edits = letter_case["edits"]
    deletes = _payload_texts(payload, "left_panel", ("DELETE",))
    inserts = _payload_texts(payload, "right_panel", ("INSERT",))
    changed = deletes + inserts
    assert not [
        token
        for token in letter_case["garbage"]
        if any(token in text for text in changed)
    ]
    assert any(edits["insert"] in text for text in inserts)
    assert edits["before"] in _panel_text(payload, "left_panel")
    assert edits["after"] in _panel_text(payload, "right_panel")
    assert edits["before"] not in _panel_text(payload, "right_panel")
    assert edits["after"] not in _panel_text(payload, "left_panel")
    assert "INSERT" not in _all_zone_ops(payload, "coords_right")
    assert "DELETE" not in _all_zone_ops(payload, "coords_left")

    for side in ("left_panel", "right_panel"):
        moved = _payload_texts(payload, side, ("MOVED",))
        for marker in ("moved_phrase", "moved_signature", "reordered"):
            assert any(edits[marker] in text for text in moved), (side, marker)


def test_native_text_layer_untouched(
    make_pdf, make_letter_scans, cyrillic_font
) -> None:
    """1.8: фильтр затрагивает только OCR-страницы, не текстовый слой."""
    lines = [
        "Основной текст документа.",
        "\\57/ & #2",
        "NeFBH-TnH-or _",
        "Исх. №ВК-101/2026",
    ]
    native = make_pdf("\n".join(lines), "native.pdf", font_path=cyrillic_font)
    scan_lines = [(72.0, 80.0 + index * 20.0, text) for index, text in enumerate(lines)]
    scanned, _ = make_letter_scans(scan_lines, scan_lines, "native_vs_scan")

    native_blob = _extracted_blob(extract_text_and_coords(native))
    scan_blob = _extracted_blob(
        extract_text_and_coords(normalize_scanned_pdf(scanned), {1})
    )

    for line in lines:
        assert line in native_blob
    assert "\\57/ & #2" not in scan_blob
    assert "NeFBH-TnH-or _" not in scan_blob


def test_mixed_pdf_compare_filters_only_ocr_page(
    tmp_path, monkeypatch, post_compare, cyrillic_font
) -> None:
    """Смешанный PDF: шум на собственной странице сохранён, на OCR-странице отсечён."""
    import fitz

    garbage = ["\\57/ & #2", "NeFBH-TnH-or _"]
    path = tmp_path / "mixed_quality.pdf"
    doc = fitz.open()
    native_page = doc.new_page(width=595, height=842)
    native_page.insert_font(fontname="cyr", fontfile=cyrillic_font)
    for index, text in enumerate(["Основной текст.", *garbage]):
        native_page.insert_text(
            (72.0, 160.0 + index * 20.0), text, fontsize=10, fontname="cyr"
        )
    png = native_page.get_pixmap(matrix=fitz.Matrix(2, 2)).tobytes("png")
    scan_page = doc.new_page(width=595, height=842)
    scan_page.insert_image(scan_page.rect, stream=png)
    doc.save(str(path))
    doc.close()

    def _fake_ocr(input_file_or_options, output_file=None, **kwargs):
        import shutil

        shutil.copyfile(str(input_file_or_options), str(output_file))
        with fitz.open(str(output_file)) as result:
            page = result[1]
            page.insert_font(fontname="cyr", fontfile=cyrillic_font)
            for index, text in enumerate([*garbage, "Вторая страница."]):
                page.insert_text(
                    (72.0, 160.0 + index * 20.0), text, fontsize=10, fontname="cyr"
                )
            result.saveIncr()

    monkeypatch.setattr("services.pdf_handler.ocrmypdf.ocr", _fake_ocr)

    response = post_compare(str(path), str(path))

    assert response.status_code == 200
    payload = response.json()
    native_text = payload["coords_left"]["pages"][0]["text"]
    ocr_text = payload["coords_left"]["pages"][1]["text"]
    for token in garbage:
        assert token in native_text
        assert token not in ocr_text
    assert "Вторая страница." in ocr_text
    assert payload["summary"]["inserted_chars"] == 0
    assert payload["summary"]["deleted_chars"] == 0


def test_all_noise_ocr_returns_clear_error_without_paths(
    make_letter_scans, post_compare
) -> None:
    """Скан только с графическим мусором даёт понятную ошибку без внутренних путей."""
    garbage = [(72.0, 50.0, "\\57/ & #2"), (72.0, 65.0, "NeFBH-TnH-or _")]
    path_a, path_b = make_letter_scans(garbage, garbage, "only_noise")

    response = post_compare(path_a, path_b)

    assert response.status_code == 400
    detail = response.json()["detail"]
    assert "текстового слоя" in detail
    assert "/tmp" not in detail
    assert "tesseract" not in detail
    assert "left_panel" not in response.json()
