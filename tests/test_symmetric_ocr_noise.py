"""Тесты симметричного подавления шума и защиты MOVED (P0+P1).

Все входы — синтетические сканы из ``tmp_path``; ``input/`` и ``.env`` не
читаются. Матрица «вход → проверяем → ожидаемый результат» —
``openspec/changes/improve-scanned-ocr-quality/tasks.md`` (п. 1.11–1.14).
"""

from __future__ import annotations

from typing import Any

CLEAN = [
    (72.0, 100.0, "Акционерное общество ВЕКТОР"),
    (72.0, 120.0, "Исх. №ВК-101/2026"),
    (72.0, 160.0, "Раздел первый."),
    (72.0, 250.0, "Сведения направлены адресату."),
    (72.0, 290.0, "Срок рассмотрения установлен."),
]
NOISE_A = "\\57/ 2 : #2"
NOISE_B = "57/ 2 : x2"


def _payload_blob(payload: dict[str, Any], side: str) -> str:
    """Собрать текст слов, строк зон и блоков панели ответа /compare."""
    pages = payload[side]["pages"]
    parts = [word["word"] for page in pages for word in page["words"]]
    for page in pages:
        for field in ("header_lines", "footer_lines"):
            parts.extend(line["text"] for line in page[field])
    for panel in ("left_panel", "right_panel"):
        parts.extend(str(block.get("text", "")) for block in payload[panel]["blocks"])
    return "\n".join(parts)


def _texts(payload: dict[str, Any], side: str, op: str) -> list[str]:
    """Вернуть тексты блоков одной операции панели."""
    return [
        str(block.get("text", ""))
        for block in payload[side]["blocks"]
        if block["op"] == op and block.get("text")
    ]


def test_symmetric_pair_drops_noise_in_both_versions(
    make_letter_scans, post_compare
) -> None:
    """1.11: взаимно сопоставленная шумовая пара отсекается в обеих версиях."""
    noise = (72.0, 190.0, NOISE_A)
    noise_b = (72.0, 190.0, NOISE_B)
    lines_a = [*CLEAN, noise, (72.0, 350.0, "Основной текст.")]
    lines_b = [
        *CLEAN,
        noise_b,
        (72.0, 350.0, "Основной текст."),
        (72.0, 380.0, "добавлено"),
    ]
    path_a, path_b = make_letter_scans(lines_a, lines_b, "sym_pair")

    response = post_compare(path_a, path_b)

    assert response.status_code == 200
    payload = response.json()
    blob = _payload_blob(payload, "coords_left") + _payload_blob(
        payload, "coords_right"
    )
    assert "#2" not in blob and "x2" not in blob
    assert any("добавлено" in text for text in _texts(payload, "right_panel", "INSERT"))
    assert payload["summary"]["deleted_chars"] == 0


def test_unpaired_noise_is_not_dropped(make_letter_scans, post_compare) -> None:
    """1.12: одиночный шум без counterpart не отсекается в одностороннем порядке."""
    lines_a = [*CLEAN, (72.0, 190.0, "\\57/ & #2")]
    lines_b = [*CLEAN]
    path_a, path_b = make_letter_scans(lines_a, lines_b, "unpaired")

    response = post_compare(path_a, path_b)

    assert response.status_code == 200
    payload = response.json()
    assert "#2" in _payload_blob(payload, "coords_left")
    assert any("#2" in text for text in _texts(payload, "left_panel", "DELETE"))


def test_moved_context_preserved_after_noise_suppression(
    make_letter_scans, post_compare
) -> None:
    """1.13: отсечение одиночного шума перед переносом не ломает MOVED."""
    # Общий якорь «Срок...» выпадает из окна радиуса 3 из-за шумовой строки
    # перед переносом; при одностороннем отсечении шума он вернулся бы в окно
    # и ошибочно превратил MOVED в EQUAL.
    lines_a = [
        (72.0, 100.0, "Срок рассмотрения установлен."),
        (72.0, 120.0, "Уникальная строка А один"),
        (72.0, 140.0, "Уникальная строка А два"),
        (72.0, 160.0, "\\57/ & #2"),
        (72.0, 180.0, "Инженер АСУТП Петров"),
        (72.0, 200.0, "Копия: Примерову"),
        (72.0, 220.0, "Отдел кадров"),
    ]
    lines_b = [
        (72.0, 100.0, "Уникальная строка Б один"),
        (72.0, 120.0, "Уникальная строка Б два"),
        (72.0, 140.0, "Срок рассмотрения установлен."),
        (72.0, 160.0, "Инженер АСУТП Петров"),
        (72.0, 500.0, "Дополнительный абзац Б"),
        (72.0, 520.0, "Заключительная строка Б"),
    ]
    path_a, path_b = make_letter_scans(lines_a, lines_b, "moved_context")

    response = post_compare(path_a, path_b)

    assert response.status_code == 200
    payload = response.json()
    for side in ("left_panel", "right_panel"):
        assert any(
            "Инженер АСУТП Петров" in text for text in _texts(payload, side, "MOVED")
        ), side
    assert payload["summary"]["moved_chars"] >= len("Инженер АСУТП Петров")


def test_p1_predicate_protects_number_and_long_cyrillic(
    make_letter_scans, post_compare
) -> None:
    """1.14: латино-доминантный бланк отсекается, номер и длинная строка защищены."""
    body = [
        (72.0, 260.0, "Отдел БРИ подтвердил."),
        (72.0, 300.0, "Сведения направлены адресату."),
    ]
    lines_a = [
        (72.0, 60.0, "GIPROVOSTOKNEFT 22"),
        (72.0, 100.0, "Исх. №ВК-101/2026"),
        (72.0, 150.0, "Акционерное общество ВЕКТОР"),
        *body,
    ]
    lines_b = [
        (72.0, 60.0, "GIPROVOSTOKNEFT 222"),
        (72.0, 100.0, "Исх. №ВК-101/2026"),
        (72.0, 400.0, "Акционерное общество ВЕКТОР"),
        (72.0, 260.0, "Отдел БРП подтвердил."),
        (72.0, 300.0, "Сведения направлены адресату."),
    ]
    path_a, path_b = make_letter_scans(lines_a, lines_b, "p1_guard")

    response = post_compare(path_a, path_b)

    assert response.status_code == 200
    payload = response.json()
    blob = _payload_blob(payload, "coords_left") + _payload_blob(
        payload, "coords_right"
    )
    assert "GIPROVOSTOKNEFT" not in blob
    assert "Исх. №ВК-101/2026" in blob
    for side in ("left_panel", "right_panel"):
        assert any(
            "Акционерное общество ВЕКТОР" in text
            for text in _texts(payload, side, "MOVED")
        ), side
    assert "БРИ" in _payload_blob(payload, "coords_left")
    assert "БРП" in _payload_blob(payload, "coords_right")
