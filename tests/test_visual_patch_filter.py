"""Красные тесты визуального сравнения патчей (add-visual-patch-noise-filter).

Пункты 1.1–1.5 и 1.9 матрицы ``tasks.md``. Входы — только синтетические сканы
из ``tmp_path``; ``input/`` и ``.env`` не читаются. Мок подменяет лишь внешнюю
границу ``ocrmypdf.ocr``; извлечение, выравнивание, diff и ``/compare`` работают
настоящие.
"""

from __future__ import annotations

from typing import Any

import fitz
import pytest

BODY = (72.0, 300.0, "Основной текст письма.")
GRAPHIC_HEAD = (72.0, 50.0, "БЛАНК ПРЕДПРИЯТИЯ")
NOISE_A = (72.0, 50.0, "№ 101/26-А")
NOISE_B = (72.0, 50.0, "TNH-OR 57")
EXPECTED_COMPARE_KEYS = {
    "ok",
    "left_panel",
    "right_panel",
    "coords_left",
    "coords_right",
    "summary",
    "meta",
}


def _select(path_a: str, path_b: str, normalized_pair) -> tuple[set[tuple], set[tuple]]:
    """Вызвать отбор визуально совпадающих пар на нормализованной паре."""
    from services.pdf_handler import _read_ocr_lines
    from services.visual_patch_filter import select_visual_noise_pairs

    norm_a, norm_b = normalized_pair(path_a, path_b)
    lines_a, heights_a = _read_ocr_lines(norm_a, {1})
    lines_b, heights_b = _read_ocr_lines(norm_b, {1})
    return select_visual_noise_pairs(
        norm_a, norm_b, lines_a, lines_b, {**heights_a, **heights_b}
    )


def _dropped_texts(keys: set[tuple]) -> set[str]:
    """Извлечь тексты отсеянных строк из ключей симметричной пары."""
    return {str(key[3]) for key in keys}


def _streams(data: dict[str, Any]) -> str:
    """Собрать все текстовые потоки результата извлечения."""
    parts = [str(unit["text"]) for unit in data["units"]]
    for page in data["pages"]:
        parts.extend(str(word["word"]) for word in page["words"])
        parts.extend(str(block["text"]) for block in page["blocks"])
        for field in ("header_lines", "footer_lines"):
            parts.extend(str(line["text"]) for line in page[field])
    return "\n".join(parts)


def _panel_texts(payload: dict[str, Any], side: str, op: str) -> list[str]:
    """Вернуть тексты блоков одной операции панели ответа /compare."""
    return [
        str(block.get("text", ""))
        for block in payload[side]["blocks"]
        if block["op"] == op and block.get("text")
    ]


def _payload_blob(payload: dict[str, Any]) -> str:
    """Собрать слова координат и тексты изменённых блоков обеих панелей."""
    parts: list[str] = []
    for side in ("coords_left", "coords_right"):
        for page in payload[side]["pages"]:
            parts.extend(str(word["word"]) for word in page["words"])
    for side in ("left_panel", "right_panel"):
        parts.extend(_panel_texts(payload, side, "DELETE"))
        parts.extend(_panel_texts(payload, side, "INSERT"))
    return "\n".join(parts)


def test_visually_identical_pair_dropped_symmetrically(
    make_visual_ocr_pair, post_compare, normalized_pair
) -> None:
    """1.1: визуально одинаковый бланк с разным OCR отсекается парно до потоков."""
    graphic = [GRAPHIC_HEAD, BODY]
    path_a, path_b = make_visual_ocr_pair(
        graphic, None, [NOISE_A, BODY], [NOISE_B, BODY], "same_visual"
    )

    drop_a, drop_b = _select(path_a, path_b, normalized_pair)

    assert NOISE_A[2] in _dropped_texts(drop_a)
    assert NOISE_B[2] in _dropped_texts(drop_b)

    from services.pdf_handler import prepare_ocr_pair

    norm_a, norm_b = normalized_pair(path_a, path_b)
    data_a, data_b = prepare_ocr_pair(norm_a, norm_b, {1}, {1})
    for data, noise in ((data_a, NOISE_A), (data_b, NOISE_B)):
        assert noise[2] not in _streams(data)
        assert BODY[2] in _streams(data)

    response = post_compare(path_a, path_b)
    assert response.status_code == 200
    payload = response.json()
    assert set(payload) == EXPECTED_COMPARE_KEYS
    assert payload["summary"]["deleted_chars"] == 0
    assert payload["summary"]["inserted_chars"] == 0


def test_visually_distinct_pair_kept_including_single_letter(
    make_visual_ocr_pair, post_compare, normalized_pair
) -> None:
    """1.2: визуальная разница (включая одну букву) сохраняется полностью."""
    wide_a = (72.0, 60.0, "А1 Б2 В3 Г4 Д5 Е6 Ж7 З8 И9 К0 Л1 М2")
    wide_b = (72.0, 60.0, "А1 Б2 В3 Г4 Д5 Е6 Ж7 З8 И9 К0 Л1 М3")
    short_a = (72.0, 100.0, "БРИ-17")
    short_b = (72.0, 100.0, "БРП-17")
    path_a, path_b = make_visual_ocr_pair(
        [GRAPHIC_HEAD, wide_a, short_a, BODY],
        [GRAPHIC_HEAD, wide_b, short_b, BODY],
        [wide_a, short_a, BODY],
        [wide_b, short_b, BODY],
        "distinct_visual",
    )

    drop_a, drop_b = _select(path_a, path_b, normalized_pair)
    assert _dropped_texts(drop_a) == set()
    assert _dropped_texts(drop_b) == set()

    response = post_compare(path_a, path_b)
    assert response.status_code == 200
    payload = response.json()
    # diff-match-patch выдаёт внутристрочную замену односимвольными блоками.
    assert set(_panel_texts(payload, "left_panel", "DELETE")) >= {"2", "И"}
    assert set(_panel_texts(payload, "right_panel", "INSERT")) >= {"3", "П"}
    assert payload["summary"]["deleted_chars"] == 2
    assert payload["summary"]["inserted_chars"] == 2


def _make_line(x: float, y: float, text: str):
    """Создать строку с bbox вне границ страницы для проверки fail-safe."""
    from services.pdf_handler import _Line

    return _Line(bbox=[x, y, x + 40.0, y + 12.0], text=text)


def test_unavailable_patch_fails_safe(
    make_visual_ocr_pair, monkeypatch, caplog, normalized_pair
) -> None:
    """1.3: патч вне границ страницы не отсекается, предупреждение залогировано."""
    from services import visual_patch_filter as vpf

    path_a, path_b = make_visual_ocr_pair(
        [GRAPHIC_HEAD, BODY], None, [NOISE_A, BODY], [NOISE_B, BODY], "outside_clip"
    )
    outside_pair = vpf._PatchPair(
        1,
        (1, 50, 40, NOISE_A[2]),
        (1, 50, 40, NOISE_B[2]),
        _make_line(700.0, 50.0, NOISE_A[2]),
        _make_line(700.0, 50.0, NOISE_B[2]),
        1.0,
    )
    monkeypatch.setattr(vpf, "_collect_pairs", lambda *args: [outside_pair])

    with caplog.at_level("WARNING"):
        drop_a, drop_b = _select(path_a, path_b, normalized_pair)

    assert drop_a == set() and drop_b == set()
    assert caplog.records


def test_render_error_fails_safe(
    make_visual_ocr_pair, monkeypatch, caplog, normalized_pair
) -> None:
    """1.3: сбой рендера патча не отсекает пару и не проглатывает ошибку тихо."""
    path_a, path_b = make_visual_ocr_pair(
        [GRAPHIC_HEAD, BODY], None, [NOISE_A, BODY], [NOISE_B, BODY], "render_fail"
    )

    def _broken_pixmap(self, *args, **kwargs):
        raise RuntimeError("искусственный сбой рендера")

    monkeypatch.setattr(fitz.Page, "get_pixmap", _broken_pixmap)
    with caplog.at_level("WARNING"):
        drop_a, drop_b = _select(path_a, path_b, normalized_pair)

    assert _dropped_texts(drop_a) == set()
    assert _dropped_texts(drop_b) == set()
    assert caplog.records


def test_unpaired_candidate_never_dropped(
    make_visual_ocr_pair, post_compare, normalized_pair
) -> None:
    """1.4: одиночный кандидат без counterpart не отсекается в одну сторону."""
    path_a, path_b = make_visual_ocr_pair(
        [GRAPHIC_HEAD, BODY], None, [NOISE_A, BODY], [BODY], "unpaired_patch"
    )

    drop_a, drop_b = _select(path_a, path_b, normalized_pair)
    assert _dropped_texts(drop_a) == set()
    assert _dropped_texts(drop_b) == set()

    response = post_compare(path_a, path_b)
    assert response.status_code == 200
    assert any(
        NOISE_A[2] in text
        for text in _panel_texts(response.json(), "left_panel", "DELETE")
    )


def test_protected_lines_not_candidates(
    make_visual_ocr_pair, post_compare, normalized_pair
) -> None:
    """1.5: длинная чистая кириллица и структурированный номер не отсекаются."""
    protected_number = (72.0, 90.0, "Исх. №ВК-101/2026")
    long_cyrillic_a = (72.0, 130.0, "Акционерное общество ВЕКТОР")
    long_cyrillic_b = (72.0, 400.0, "Акционерное общество ВЕКТОР")
    graphic = [GRAPHIC_HEAD, protected_number, long_cyrillic_a, BODY]
    graphic_b = [
        GRAPHIC_HEAD,
        protected_number,
        BODY,
        (72.0, 400.0, "Акционерное общество ВЕКТОР"),
    ]
    path_a, path_b = make_visual_ocr_pair(
        graphic,
        graphic_b,
        [NOISE_A, protected_number, long_cyrillic_a, BODY],
        [NOISE_B, protected_number, BODY, long_cyrillic_b],
        "protected",
    )

    drop_a, drop_b = _select(path_a, path_b, normalized_pair)
    assert _dropped_texts(drop_a) == {NOISE_A[2]}
    assert _dropped_texts(drop_b) == {NOISE_B[2]}

    response = post_compare(path_a, path_b)
    assert response.status_code == 200
    payload = response.json()
    for side in ("left_panel", "right_panel"):
        assert any(
            "Акционерное общество ВЕКТОР" in text
            for text in _panel_texts(payload, side, "MOVED")
        ), side
    coords = payload["coords_left"]["pages"][0]
    assert "ВК-101/2026" in " ".join(word["word"] for word in coords["words"])


def test_pair_limit_and_pdf_error(
    make_visual_ocr_pair, monkeypatch, caplog, normalized_pair
) -> None:
    """1.9: лимит пар соблюдается, ошибка открытия даёт доменную ошибку."""
    from services import visual_patch_filter
    from services.pdf_handler import PdfHandlerError

    monkeypatch.setattr(visual_patch_filter, "VISUAL_PATCH_MAX_PAIRS", 1)
    graphic = [GRAPHIC_HEAD, BODY]
    ocr_a = [NOISE_A, (72.0, 70.0, "№ 102/26-Б"), BODY]
    ocr_b = [NOISE_B, (72.0, 70.0, "TNH-OR 58"), BODY]
    path_a, path_b = make_visual_ocr_pair(
        graphic,
        None,
        ocr_a,
        ocr_b,
        "limit",
    )

    with caplog.at_level("WARNING"):
        drop_a, drop_b = _select(path_a, path_b, normalized_pair)

    assert len(drop_a) == 1 and len(drop_b) == 1
    assert caplog.records

    with pytest.raises(PdfHandlerError) as exc_info:
        visual_patch_filter.select_visual_noise_pairs(
            "/несуществующий/файл_a.pdf",
            "/несуществующий/файл_b.pdf",
            {},
            {},
            {},
        )
    assert "несуществующий" not in str(exc_info.value)


def test_identical_recognized_text_not_candidate(
    make_visual_ocr_pair, post_compare, normalized_pair
) -> None:
    """Сценарий спеки: одинаковый распознанный текст не отсекается."""
    graphic = [GRAPHIC_HEAD, BODY]
    path_a, path_b = make_visual_ocr_pair(
        graphic, None, graphic, graphic, "identical_text"
    )

    drop_a, drop_b = _select(path_a, path_b, normalized_pair)
    assert drop_a == set() and drop_b == set()

    response = post_compare(path_a, path_b)
    assert response.status_code == 200
    summary = response.json()["summary"]
    assert summary["deleted_chars"] == 0 and summary["inserted_chars"] == 0
    assert summary["equal_chars"] > 0


def test_p0p1_floor_keeps_graphically_distinct_noise(
    make_letter_scans, post_compare
) -> None:
    """Вариант 1 (D1, D6): нижний уровень P0+P1 сохраняется без регрессий."""
    from services import visual_patch_filter  # noqa: F401

    clean = [
        (72.0, 100.0, "Акционерное общество ВЕКТОР"),
        (72.0, 120.0, "Исх. №ВК-101/2026"),
        (72.0, 300.0, "Основной текст письма."),
    ]
    lines_a = [*clean, (72.0, 190.0, "\\57/ 2 : #2")]
    lines_b = [*clean, (72.0, 190.0, "57/ 2 : x2")]
    path_a, path_b = make_letter_scans(lines_a, lines_b, "p0p1_floor")

    response = post_compare(path_a, path_b)
    assert response.status_code == 200
    payload = response.json()
    assert "#2" not in _payload_blob(payload) and "x2" not in _payload_blob(payload)
    assert payload["summary"]["deleted_chars"] == 0


def test_scale_difference_does_not_lose_real_edit(
    make_visual_ocr_pair, post_compare, normalized_pair
) -> None:
    """D3: разница масштаба сканов не создаёт асимметрии и не скрывает правку."""
    graphic = [GRAPHIC_HEAD, BODY]
    path_a, path_b = make_visual_ocr_pair(
        graphic, None, [NOISE_A, BODY], [NOISE_B, BODY], "scale_noise", fontsize_b=10.3
    )
    drop_a, drop_b = _select(path_a, path_b, normalized_pair)
    assert len(drop_a) == len(drop_b)

    edit_a = (72.0, 60.0, "БРИ-17")
    edit_b = (72.0, 60.0, "БРП-17")
    edit_graphic_a = [GRAPHIC_HEAD, edit_a, BODY]
    edit_graphic_b = [GRAPHIC_HEAD, edit_b, BODY]
    path_a, path_b = make_visual_ocr_pair(
        edit_graphic_a,
        edit_graphic_b,
        edit_graphic_a,
        edit_graphic_b,
        "scale_edit",
        fontsize_b=10.3,
    )
    response = post_compare(path_a, path_b)
    assert response.status_code == 200
    payload = response.json()
    assert "И" in _panel_texts(payload, "left_panel", "DELETE")
    assert "П" in _panel_texts(payload, "right_panel", "INSERT")
