"""Выравнивание текстовых юнитов двух версий документа.

Операции: ``EQUAL``, ``MODIFIED`` (внутриблочный diff), ``INSERT``,
``DELETE`` и ``MOVED``. ``MOVED`` ставится только для однозначного
сопоставления: перенесённый и отредактированный блок остаётся ``MOVED``
с внутренним diff. При неоднозначных дублях ``MOVED`` не ставится —
блок остаётся ``DELETE`` / ``INSERT`` (решение пользователя 2026-12-07).

Модуль не зависит от ``diff_engine`` на уровне импорта: внутренний diff
запрашивается локальным импортом внутри функции.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import asdict, dataclass, field
from difflib import SequenceMatcher
from typing import Any

#: Порог нечёткого подобия текста для ``MODIFIED`` / ``MOVED`` с правкой.
FUZZY_THRESHOLD: float = 0.6
#: Радиус поиска общего текстового якоря, если соседи не совпали.
CONTEXT_RADIUS: int = 3


@dataclass
class AlignedUnit:
    """Результат выравнивания одного юнита.

    Attributes:
        op: ``EQUAL``, ``MODIFIED``, ``INSERT``, ``DELETE`` или ``MOVED``.
        unit_id: Идентификатор основного юнита операции.
        source_unit_id: Юнит в версии А (для INSERT — None).
        target_unit_id: Юнит в версии Б (для DELETE — None).
        text_hash: Хеш нормализованного текста.
        text: Текст юнита.
        source_bbox: bbox в версии А.
        target_bbox: bbox в версии Б.
        page_no: Номер страницы юнита.
        zone: Поток ``main``, ``header`` или ``footer``.
        inner_diff: Внутриблочный diff для MODIFIED / MOVED с правкой.
        global_char_start: Начало юнита в символьном потоке основной версии.
        global_char_end: Конец юнита в символьном потоке основной версии.
        source_char_start: Начало юнита в версии A.
        source_char_end: Конец юнита в версии A.
        target_char_start: Начало юнита в версии B.
        target_char_end: Конец юнита в версии B.
    """

    op: str
    unit_id: str
    source_unit_id: str | None
    target_unit_id: str | None
    text_hash: str
    text: str
    source_bbox: list[float] | None
    target_bbox: list[float] | None
    page_no: int
    zone: str
    inner_diff: dict | None = None
    global_char_start: int | None = None
    global_char_end: int | None = None
    source_char_start: int | None = None
    source_char_end: int | None = None
    target_char_start: int | None = None
    target_char_end: int | None = None


def _item(
    op: str,
    source: dict | None,
    target: dict | None,
    inner_diff: dict | None = None,
) -> dict:
    """Собрать результат выравнивания для пары юнитов."""
    main = source or target
    return asdict(
        AlignedUnit(
            op=op,
            unit_id=main["unit_id"],
            source_unit_id=source["unit_id"] if source else None,
            target_unit_id=target["unit_id"] if target else None,
            text_hash=main["text_hash"],
            text=main.get("text", ""),
            source_bbox=source["bbox"] if source else None,
            target_bbox=target["bbox"] if target else None,
            page_no=main.get("page_no", 1),
            zone=main.get("zone", "main"),
            inner_diff=inner_diff,
            global_char_start=main.get("global_char_start"),
            global_char_end=main.get("global_char_end"),
            source_char_start=(source or {}).get("global_char_start"),
            source_char_end=(source or {}).get("global_char_end"),
            target_char_start=(target or {}).get("global_char_start"),
            target_char_end=(target or {}).get("global_char_end"),
        )
    )


def _context_window(units: list[dict], index: int, side: str) -> set[str]:
    """Вернуть хеши соседних юнитов с одной стороны от заданного."""
    if side == "before":
        start = max(0, index - CONTEXT_RADIUS)
        neighbors = units[start:index]
    else:
        neighbors = units[index + 1 : index + 1 + CONTEXT_RADIUS]
    return {unit["text_hash"] for unit in neighbors}


def _context_hashes(units: list[dict], index: int, side: str) -> set[str]:
    """Вернуть хеши контекста из исходного потока либо из видимых юнитов."""
    unit = units[index]
    field = "context_before_hashes" if side == "before" else "context_after_hashes"
    if field in unit:
        return set(unit[field] or [])
    return _context_window(units, index, side)


def _same_context(units_a: list[dict], i: int, units_b: list[dict], j: int) -> bool:
    """Сравнить текстовое окружение юнитов в двух версиях.

    Учитываются зона, номер страницы и хеши соседей до/после в радиусе
    ``CONTEXT_RADIUS``. При наличии исходного контекста (до подавления
    OCR-шума) используются его хеши, чтобы отсечение шума не меняло
    решение о переносе. bbox и ``text_index`` не участвуют.
    """
    source, target = units_a[i], units_b[j]
    if source.get("zone", "main") != target.get("zone", "main"):
        return False
    if source.get("page_no") != target.get("page_no"):
        return False
    matched = False
    has_neighbors = False
    for side in ("before", "after"):
        hashes_a = _context_hashes(units_a, i, side)
        hashes_b = _context_hashes(units_b, j, side)
        if hashes_a or hashes_b:
            has_neighbors = True
        # Односторонняя граница — признак смены позиции в тексте.
        if bool(hashes_a) != bool(hashes_b):
            return False
        if hashes_a and hashes_b and (hashes_a & hashes_b):
            matched = True
    # Если соседей нет ни в одной версии, фрагмент считается тем же.
    return matched or not has_neighbors


def _inner_diff(source: dict, target: dict) -> dict:
    """Получить внутриблочный diff через diff-match-patch (локальный импорт)."""
    from services.diff_engine import compute_diff  # импорт внутри функции: нет цикла

    return compute_diff(source.get("text", ""), target.get("text", ""))


def _fuzzy(source: dict, target: dict) -> float:
    """Оценить подобие текстов юнитов через SequenceMatcher."""
    return SequenceMatcher(None, source.get("text", ""), target.get("text", "")).ratio()


def _same_hash_item(
    units_a: list[dict],
    i: int,
    units_b: list[dict],
    j: int,
    counts: tuple[Counter[str], Counter[str]],
) -> list[dict]:
    """Сопоставить юниты с одинаковым хешем, не ставя MOVED при дублях."""
    counts_a, counts_b = counts
    source, target = units_a[i], units_b[j]
    text_hash = source["text_hash"]
    # Разное число вхождений — дубли неоднозначны, MOVED не ставится.
    if counts_a[text_hash] != counts_b[text_hash]:
        return [_item("DELETE", source, None), _item("INSERT", None, target)]
    if source["unit_id"] == target["unit_id"] or _same_context(units_a, i, units_b, j):
        return [_item("EQUAL", source, target)]
    if counts_a[text_hash] == 1:
        return [_item("MOVED", source, target)]
    # Несколько одинаковых фрагментов сопоставить однозначно нельзя.
    return [_item("DELETE", source, None), _item("INSERT", None, target)]


def _replace_items(
    units_a: list[dict], i: int, units_b: list[dict], j: int
) -> list[dict]:
    """Сопоставить юниты в блоке замены: MODIFIED или MOVED с правкой."""
    source, target = units_a[i], units_b[j]
    if source["zone"] != target["zone"] or _fuzzy(source, target) < FUZZY_THRESHOLD:
        return [_item("DELETE", source, None), _item("INSERT", None, target)]
    diff = _inner_diff(source, target)
    op = "MODIFIED" if _same_context(units_a, i, units_b, j) else "MOVED"
    return [_item(op, source, target, diff)]


def _leftover_moves(
    units_a: list[dict],
    units_b: list[dict],
    used_a: set[int],
    used_b: set[int],
) -> list[dict]:
    """Найти однозначные MOVED среди не сопоставленных юнитов."""
    left: dict[str, list[tuple[int, dict]]] = {}
    right: dict[str, list[tuple[int, dict]]] = {}
    for index, unit in enumerate(units_a):
        if index not in used_a:
            left.setdefault(unit["text_hash"], []).append((index, unit))
    for index, unit in enumerate(units_b):
        if index not in used_b:
            right.setdefault(unit["text_hash"], []).append((index, unit))

    items: list[dict] = []
    for text_hash, sources in left.items():
        targets = right.get(text_hash, [])
        if len(sources) != 1 or len(targets) != 1:
            continue
        index_a, source = sources[0]
        index_b, target = targets[0]
        if _same_context(units_a, index_a, units_b, index_b):
            continue
        items.append(_item("MOVED", source, target))
    return items


def _with_defaults(units: list[dict]) -> list[dict]:
    """Добавить зону и текстовый индекс, если их нет в уните."""
    return [
        {
            **unit,
            "zone": unit.get("zone", "main"),
            "text_index": unit.get("text_index", index),
        }
        for index, unit in enumerate(units)
    ]


def _unique_hash_pairs(
    units_a: list[dict],
    units_b: list[dict],
    counts_a: Counter[str],
    counts_b: Counter[str],
) -> list[tuple[int, int]]:
    """Вернуть пары индексов с одинаковым уникальным ``text_hash``.

    Args:
        units_a: Юниты исходной версии.
        units_b: Юниты изменённой версии.
        counts_a: Счётчики хешей в исходной версии.
        counts_b: Счётчики хешей в изменённой версии.

    Returns:
        Список пар ``(index_a, index_b)`` в порядке возрастания ``index_a``.
    """
    unique_b = {
        unit["text_hash"]: index
        for index, unit in enumerate(units_b)
        if counts_b[unit["text_hash"]] == 1
    }
    return [
        (index, unique_b[unit["text_hash"]])
        for index, unit in enumerate(units_a)
        if counts_a[unit["text_hash"]] == 1 and unit["text_hash"] in unique_b
    ]


def _unpaired_indices(start: int, end: int, used: set[int]) -> list[int]:
    """Вернуть неиспользованные индексы интервала в порядке возрастания."""
    return [index for index in range(start, end) if index not in used]


def _finalize_items(
    units_a: list[dict],
    units_b: list[dict],
    used_a: set[int],
    used_b: set[int],
    items: list[dict],
) -> list[dict]:
    """Добавить однозначные MOVED и оставшиеся DELETE/INSERT."""
    moves = _leftover_moves(units_a, units_b, used_a, used_b)
    moved_sources = {move["source_unit_id"] for move in moves}
    moved_targets = {move["target_unit_id"] for move in moves}
    result = [*items, *moves]
    for index, unit in enumerate(units_a):
        if index not in used_a and unit["unit_id"] not in moved_sources:
            result.append(_item("DELETE", unit, None))
    for index, unit in enumerate(units_b):
        if index not in used_b and unit["unit_id"] not in moved_targets:
            result.append(_item("INSERT", None, unit))
    return result


@dataclass
class _AlignState:
    """Состояние выравнивания: юниты, счётчики хешей, результат и индексы."""

    units_a: list[dict]
    units_b: list[dict]
    counts_a: Counter[str]
    counts_b: Counter[str]
    items: list[dict] = field(default_factory=list)
    used_a: set[int] = field(default_factory=set)
    used_b: set[int] = field(default_factory=set)


def _match_unique_hashes(state: _AlignState) -> None:
    """Сопоставить однозначные пары с равным ``text_hash`` до опкодов."""
    for i, j in _unique_hash_pairs(
        state.units_a, state.units_b, state.counts_a, state.counts_b
    ):
        state.items.extend(
            _same_hash_item(
                state.units_a,
                i,
                state.units_b,
                j,
                (state.counts_a, state.counts_b),
            )
        )
        state.used_a.add(i)
        state.used_b.add(j)


def _apply_opcodes(state: _AlignState, matcher: SequenceMatcher) -> None:
    """Обработать ``equal``/``replace``, пропустив уже сопоставленные индексы."""
    for tag, start_a, end_a, start_b, end_b in matcher.get_opcodes():
        if tag not in ("equal", "replace"):
            continue
        indices_a = _unpaired_indices(start_a, end_a, state.used_a)
        indices_b = _unpaired_indices(start_b, end_b, state.used_b)
        for i, j in zip(indices_a, indices_b):
            if tag == "equal":
                state.items.extend(
                    _same_hash_item(
                        state.units_a,
                        i,
                        state.units_b,
                        j,
                        (state.counts_a, state.counts_b),
                    )
                )
            else:
                state.items.extend(_replace_items(state.units_a, i, state.units_b, j))
            state.used_a.add(i)
            state.used_b.add(j)


def align_units(units_a: list[dict], units_b: list[dict]) -> list[dict[str, Any]]:
    """Выровнять юниты двух версий по хешам и текстовому окружению.

    Сначала сопоставляются однозначные пары с равным ``text_hash`` (1:1),
    затем обрабатываются опкоды ``SequenceMatcher`` (LCS и нечёткие замены),
    и наконец ищутся однозначные перемещения среди оставшихся юнитов.
    Решение о переносе принимается по окружению текста и номеру страницы,
    а не по bbox или ``text_index``.

    Args:
        units_a: Юниты исходной версии из ``pdf_handler``.
        units_b: Юниты изменённой версии из ``pdf_handler``.

    Returns:
        Список словарей операций выравнивания с координатами и inner_diff.
    """
    units_a = _with_defaults(units_a)
    units_b = _with_defaults(units_b)
    state = _AlignState(
        units_a,
        units_b,
        Counter(unit["text_hash"] for unit in units_a),
        Counter(unit["text_hash"] for unit in units_b),
    )
    matcher = SequenceMatcher(
        None,
        [unit["text_hash"] for unit in state.units_a],
        [unit["text_hash"] for unit in state.units_b],
        autojunk=False,
    )
    _match_unique_hashes(state)
    _apply_opcodes(state, matcher)
    return _finalize_items(
        state.units_a, state.units_b, state.used_a, state.used_b, state.items
    )
