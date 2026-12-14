"""Дифф-движок в стиле Git Split Diff на базе Google diff-match-patch.

Сравнивает текст А (исходная версия) и текст Б (измененная версия) и
разделяет операции EQUAL / INSERT / DELETE на два параллельных потока
отображения:

* Левая панель (исходный файл): только EQUAL (обычный текст) и DELETE
  (удаленный текст). Операции INSERT игнорируются, чтобы структура не
  разъезжалась.
* Правая панель (измененный файл): только EQUAL (обычный текст) и INSERT
  (добавленный текст). Операции DELETE игнорируются.

Колонтитулы сравниваются отдельно от основного текста: ``compute_zone_diff``
строит агрегированный diff потока и постраничные блоки. ``MOVED`` и итоговые
счётчики ``moved_chars`` / ``header_footer_chars`` выставляет слой API после
выравнивания юнитов; здесь ключи присутствуют с нулевыми значениями.

Возвращает JSON-структуру с двумя раздельными массивами/строками с
HTML-разметкой и метаданными для левой и правой панели соответственно.

Подсветка (классы Tailwind):
* Удаленные фрагменты (левая панель): `<span class="bg-red-500/30 line-through">`.
* Добавленные фрагменты (правая панель): `<span class="bg-green-500/30">`.
"""

from __future__ import annotations

import html
from dataclasses import asdict, dataclass
from typing import List

import diff_match_patch as dmp_module

# Константы операций diff_match_patch:
# DIFF_EQUAL = 0, DIFF_INSERT = 1, DIFF_DELETE = -1
DIFF_EQUAL = 0
DIFF_INSERT = 1
DIFF_DELETE = -1


@dataclass
class DiffBlock:
    """Один блок результата diff с типом операции и текстом."""

    op: str  # "EQUAL" | "INSERT" | "DELETE"
    text: str
    html: str  # HTML-разметка для вставки в соответствующую панель
    char_start: int  # Абсолютное смещение от начала текста этой панели
    char_end: int  # Абсолютное смещение от начала текста этой панели (конец)


def _escape(text: str) -> str:
    """Экранировать HTML-спецсимволы для безопасной вставки в DOM."""
    return html.escape(text, quote=False)


def _wrap_deleted(text: str) -> str:
    """Обернуть удаленный текст в подсветку красной с зачеркиванием (левая панель)."""
    return f'<span class="bg-red-500/30 line-through">{_escape(text)}</span>'


def _wrap_inserted(text: str) -> str:
    """Обернуть добавленный текст в подсветку зеленой (правая панель)."""
    return f'<span class="bg-green-500/30">{_escape(text)}</span>'


def compute_diff(text_a: str, text_b: str) -> dict:
    """Вычислить diff между текстом А и текстом Б в формате Git Split Diff.

    Args:
        text_a: Исходный текст (старая версия).
        text_b: Измененный текст (новая версия).

    Returns:
        Словарь со структурой:
        {
            "left_panel": {          # Исходная версия (левое окно)
                "blocks": [DiffBlock],  # только EQUAL и DELETE
                "html": str          # собранная HTML-разметка левой панели
            },
            "right_panel": {         # Измененная версия (правое окно)
                "blocks": [DiffBlock],  # только EQUAL и INSERT
                "html": str          # собранная HTML-разметка правой панели
            },
            "summary": {
                "equal_chars": int,
                "inserted_chars": int,
                "deleted_chars": int,
                "moved_chars": int,
                "header_footer_chars": int
            }
        }

    Левая панель содержит EQUAL и DELETE (INSERT игнорируется).
    Правая панель содержит EQUAL и INSERT (DELETE игнорируется).
    Неизмененный текст (EQUAL) присутствует в обеих панелях без подсветки.
    """
    dmp = dmp_module.diff_match_patch()
    diffs: List = dmp.diff_main(text_a, text_b)

    left_blocks: List[DiffBlock] = []
    right_blocks: List[DiffBlock] = []

    equal_chars = 0
    inserted_chars = 0
    deleted_chars = 0
    # Заполняются слоем API после выравнивания юнитов и diff колонтитулов.
    moved_chars = 0
    header_footer_chars = 0

    # Сквозные символьные смещения для каждой панели (независимые).
    left_char_offset = 0
    right_char_offset = 0

    for op_code, text in diffs:
        text_len = len(text)
        if op_code == DIFF_EQUAL:
            # Неизмененный текст — присутствует в обеих панелях без подсветки.
            escaped = _escape(text)
            left_blocks.append(
                DiffBlock(
                    op="EQUAL",
                    text=text,
                    html=escaped,
                    char_start=left_char_offset,
                    char_end=left_char_offset + text_len,
                )
            )
            right_blocks.append(
                DiffBlock(
                    op="EQUAL",
                    text=text,
                    html=escaped,
                    char_start=right_char_offset,
                    char_end=right_char_offset + text_len,
                )
            )
            equal_chars += text_len
            left_char_offset += text_len
            right_char_offset += text_len
        elif op_code == DIFF_DELETE:
            # Удаленный текст — только левая панель, красная подсветка + зачеркивание.
            left_blocks.append(
                DiffBlock(
                    op="DELETE",
                    text=text,
                    html=_wrap_deleted(text),
                    char_start=left_char_offset,
                    char_end=left_char_offset + text_len,
                )
            )
            deleted_chars += text_len
            left_char_offset += text_len
            # Правая панель: игнорируем.
        elif op_code == DIFF_INSERT:
            # Добавленный текст — только правая панель, зеленая подсветка.
            right_blocks.append(
                DiffBlock(
                    op="INSERT",
                    text=text,
                    html=_wrap_inserted(text),
                    char_start=right_char_offset,
                    char_end=right_char_offset + text_len,
                )
            )
            inserted_chars += text_len
            right_char_offset += text_len
            # Левая панель: игнорируем.

    left_html = "".join(block.html for block in left_blocks)
    right_html = "".join(block.html for block in right_blocks)

    return {
        "left_panel": {
            "blocks": [asdict(block) for block in left_blocks],
            "html": left_html,
        },
        "right_panel": {
            "blocks": [asdict(block) for block in right_blocks],
            "html": right_html,
        },
        "summary": {
            "equal_chars": equal_chars,
            "inserted_chars": inserted_chars,
            "deleted_chars": deleted_chars,
            "moved_chars": moved_chars,
            "header_footer_chars": header_footer_chars,
        },
    }


def _moved_blocks(alignment: list[dict], panel: str) -> list[dict]:
    """Построить блоки MOVED для одной панели с якорями и смещением цели."""
    is_left = panel == "left"
    source_anchor: str | None = None
    target_anchor: str | None = None
    blocks: list[dict] = []
    for item in alignment:
        if item["op"] == "EQUAL":
            source_anchor = item["source_unit_id"]
            target_anchor = item["target_unit_id"]
        elif item["op"] == "MOVED":
            unit_id = item["source_unit_id"] if is_left else item["target_unit_id"]
            target_bbox = item["target_bbox"] or [0.0, 0.0, 0.0, 0.0]
            blocks.append(
                {
                    "op": "MOVED",
                    "text": item["text"],
                    "html": "",
                    "char_start": None,  # сопоставление слов идёт по unit_id
                    "char_end": None,
                    "unit_id": unit_id,
                    "source_unit_id": item["source_unit_id"],
                    "target_unit_id": item["target_unit_id"],
                    "source_anchor_id": source_anchor,
                    "target_anchor_id": target_anchor,
                    "target_offset_y": (target_bbox[3] - target_bbox[1]) / 2,
                    "source_bbox": item["source_bbox"],
                    "target_bbox": item["target_bbox"],
                }
            )
    return blocks


def _equal_anchors(alignment: list[dict]) -> list[dict]:
    """Собрать стабильные якорные пары только из операций EQUAL."""
    anchors: list[dict] = []
    for item in alignment:
        if item["op"] != "EQUAL" or item.get("zone", "main") != "main":
            continue
        if not item.get("source_unit_id") or not item.get("target_unit_id"):
            continue
        a_start = item.get("source_char_start")
        a_end = item.get("source_char_end")
        b_start = item.get("target_char_start")
        b_end = item.get("target_char_end")
        if a_start is None or a_end is None:
            a_start, a_end = item.get("global_char_start"), item.get("global_char_end")
        if b_start is None or b_end is None:
            b_start, b_end = a_start, a_end
        if a_start is None or a_end is None or b_start is None or b_end is None:
            continue
        anchors.append(
            {
                "a_start": a_start,
                "a_end": a_end,
                "b_start": b_start,
                "b_end": b_end,
                "source_id": item["source_unit_id"],
                "target_id": item["target_unit_id"],
            }
        )
    return anchors


def _nearest_equal(anchors: list[dict], position: int, is_delete: bool) -> dict | None:
    """Выбрать ближайший EQUAL-якорь перед позицией, иначе после неё."""
    start_key = "a_start" if is_delete else "b_start"
    end_key = "a_end" if is_delete else "b_end"
    before = [anchor for anchor in anchors if anchor[end_key] <= position]
    if before:
        return before[-1]
    after = [anchor for anchor in anchors if anchor[start_key] >= position]
    return after[0] if after else None


def _unit_offset(item: dict, is_delete: bool) -> float:
    """Половина высоты bbox целого юнита для точки разрыва."""
    bbox = item.get("source_bbox") if is_delete else item.get("target_bbox")
    if not bbox:
        return 0.0
    return float((bbox[3] - bbox[1]) / 2)


def _anchors_from_alignment(alignment: list[dict]) -> list[dict]:
    """Построить якорные записи для целых юнитов DELETE/INSERT."""
    equals = _equal_anchors(alignment)
    result: list[dict] = []
    for item in alignment:
        if item["op"] not in ("DELETE", "INSERT") or item.get("zone", "main") != "main":
            continue
        is_delete = item["op"] == "DELETE"
        position = item.get("global_char_start")
        if position is None:
            continue
        anchor = _nearest_equal(equals, position, is_delete)
        result.append(
            {
                "op": item["op"],
                "start": position,
                "end": item.get("global_char_end") or position,
                "source_anchor_id": anchor["source_id"] if anchor else None,
                "target_anchor_id": anchor["target_id"] if anchor else None,
                "target_offset_y": _unit_offset(item, is_delete),
            }
        )
    return result


def _add_anchor_fields(
    blocks: list[dict], anchors: list[dict], is_delete: bool
) -> None:
    """Наложить якорные записи на символьные блоки DELETE или INSERT."""
    target_op = "DELETE" if is_delete else "INSERT"
    for block in blocks:
        if block["op"] != target_op:
            continue
        start, end = block["char_start"], block["char_end"]
        candidates = [
            anchor
            for anchor in anchors
            if anchor["op"] == target_op
            and anchor["start"] <= end
            and anchor["end"] >= start
        ]
        chosen = candidates[0] if candidates else None
        block["source_anchor_id"] = chosen["source_anchor_id"] if chosen else None
        block["target_anchor_id"] = chosen["target_anchor_id"] if chosen else None
        block["target_offset_y"] = chosen["target_offset_y"] if chosen else 0.0


def compute_diff_with_coords(
    text_a: str,
    text_b: str,
    coords_a: dict | None = None,
    coords_b: dict | None = None,
    alignment: list[dict] | None = None,
) -> dict:
    """Вычислить diff с привязкой к координатам текстовых блоков.

    Расширяет compute_diff, добавляя координаты блоков из pdf_handler для
    каждой панели и — при наличии выравнивания — блоки ``MOVED`` с якорями.

    Args:
        text_a: Исходный текст.
        text_b: Измененный текст.
        coords_a: Координаты блоков исходного документа (из pdf_handler).
        coords_b: Координаты блоков измененного документа (из pdf_handler).
        alignment: Результат ``align_units``; None — только символьный diff.

    Returns:
        Словарь, совместимый с compute_diff, плюс поля coords_left/coords_right.
    """
    result = compute_diff(text_a, text_b)
    if alignment:
        result["left_panel"]["blocks"].extend(_moved_blocks(alignment, "left"))
        result["right_panel"]["blocks"].extend(_moved_blocks(alignment, "right"))
        anchors = _anchors_from_alignment(alignment)
        _add_anchor_fields(result["left_panel"]["blocks"], anchors, True)
        _add_anchor_fields(result["right_panel"]["blocks"], anchors, False)
        result["summary"]["moved_chars"] = sum(
            len(item["text"]) for item in alignment if item["op"] == "MOVED"
        )
    result["coords_left"] = coords_a or {}
    result["coords_right"] = coords_b or {}
    return result


def compute_zone_diff(pages_a: list[dict], pages_b: list[dict], zone: str) -> dict:
    """Вычислить агрегированный и постраничный diff зоны колонтитулов.

    Индексы блоков постраничного diff считаются внутри потока страницы —
    они сопоставляются с ``header_lines`` / ``footer_lines`` этой страницы.

    Args:
        pages_a: Страницы исходной версии из ``pdf_handler``.
        pages_b: Страницы изменённой версии из ``pdf_handler``.
        zone: Имя потока: ``header`` или ``footer``.

    Returns:
        Словарь с ключами ``diff`` (агрегированный результат ``compute_diff``)
        и ``pages`` (список постраничных результатов с ``page_number``).
    """
    field = f"{zone}_text"

    def zone_text(pages: list[dict], index: int) -> str:
        if index >= len(pages):
            return ""
        return str(pages[index].get(field, "") or "")

    aggregated_a = "\n".join(
        text for text in (zone_text(pages_a, i) for i in range(len(pages_a))) if text
    )
    aggregated_b = "\n".join(
        text for text in (zone_text(pages_b, i) for i in range(len(pages_b))) if text
    )
    per_page: list[dict] = []
    for index in range(max(len(pages_a), len(pages_b))):
        result = compute_diff(zone_text(pages_a, index), zone_text(pages_b, index))
        result["page_number"] = index + 1
        per_page.append(result)
    return {"diff": compute_diff(aggregated_a, aggregated_b), "pages": per_page}
