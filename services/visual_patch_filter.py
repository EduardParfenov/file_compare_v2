"""Детерминированное визуальное сравнение патчей OCR-страниц.

Дополняет текстовый фильтр P0+P1: симметрично отсекает только те пары строк
верхней зоны с различающимся распознанным текстом, чьи отрендеренные патчи
визуально совпадают. Использует только ``fitz.Pixmap`` и стандартную библиотеку.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import fitz

from services import pdf_handler as ph

logger = logging.getLogger(__name__)

#: Размер приведения патча к фиксированной сетке оттенков серого (пиксели).
VISUAL_PATCH_W: int = 64
VISUAL_PATCH_H: int = 16
#: Сторона квадрата для локальной проверки чувствительности к одной букве.
VISUAL_PATCH_TILE: int = 8
#: Расширение общего clip вокруг объединения bbox обеих версий (пункты).
VISUAL_PATCH_PAD: float = 2.0
#: Допуск по горизонтальному центру при сопоставлении строк (пункты).
VISUAL_PATCH_X_TOL: float = 25.0
#: Строгие пороги при высоком подобии распознанного текста (защита правок):
#: почти полная идентичность растра; P0+P1 уже отсекает шум с высоким подобием.
VISUAL_PATCH_MAX_DIFF: float = 0.005
VISUAL_PATCH_TILE_MAX_DIFF: float = 0.03
#: Калиброванные пороги для низкого подобия (графический мусор OCR).
VISUAL_PATCH_NOISE_MAX_DIFF: float = 0.08
VISUAL_PATCH_NOISE_TILE_MAX_DIFF: float = 0.25
#: Граница подобия текста, ниже которой пара считается мусором OCR.
VISUAL_EDIT_TEXT_RATIO: float = 0.80
#: Максимум проверяемых пар на одну страницу (fail-safe при превышении).
VISUAL_PATCH_MAX_PAIRS: int = 64


@dataclass(frozen=True)
class _PatchPair:
    """Геометрически выровненная пара строк для визуальной проверки."""

    page_no: int
    key_a: ph._LineKey
    key_b: ph._LineKey
    line_a: ph._Line
    line_b: ph._Line
    distance: float


def _open_doc(path: str) -> fitz.Document:
    """Открыть PDF для визуального сравнения, не раскрывая путь в ошибке."""
    try:
        return fitz.open(path)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Не удалось открыть PDF для визуального сравнения")
        raise ph.PdfHandlerError(
            "Не удалось открыть PDF для визуального сравнения."
        ) from exc


def _geometry_distance(line_a: ph._Line, line_b: ph._Line) -> float | None:
    """Вычислить геометрическое расстояние между строками или None."""
    ax0, ay0, ax1, ay1 = line_a.bbox
    bx0, by0, bx1, by1 = line_b.bbox
    dy = abs((ay0 + ay1 - by0 - by1) / 2)
    dx = abs((ax0 + ax1 - bx0 - bx1) / 2)
    dw = abs((ax1 - ax0) - (bx1 - bx0))
    if (
        dy > ph.OCR_SYMMETRY_Y_TOL
        or dx > VISUAL_PATCH_X_TOL
        or dw > ph.OCR_SYMMETRY_WIDTH_TOL
    ):
        return None
    return dy + dx + dw


def _page_pairs(
    lines_a: list[ph._Line],
    lines_b: list[ph._Line],
    height: float,
    page_no: int,
) -> list[_PatchPair]:
    """Найти геометрические пары с различающимся текстом на одной странице."""
    limit = height * ph.OCR_NOISE_HEAD_RATIO

    def _candidates(lines: list[ph._Line]) -> list[ph._Line]:
        return [
            line
            for line in lines
            if (line.bbox[1] + line.bbox[3]) / 2 < limit
            and not ph._is_protected_ocr_line(line.text)
        ]

    candidates_a, candidates_b = _candidates(lines_a), _candidates(lines_b)
    result: list[_PatchPair] = []
    for line_a in candidates_a:
        text_a = ph.normalize_text(line_a.text).text
        variants = [
            (distance, line_b)
            for line_b in candidates_b
            if text_a != ph.normalize_text(line_b.text).text
            and (distance := _geometry_distance(line_a, line_b)) is not None
        ]
        if not variants:
            continue
        distance, line_b = min(variants, key=lambda item: item[0])
        result.append(
            _PatchPair(
                page_no,
                ph._line_key(line_a, page_no),
                ph._line_key(line_b, page_no),
                line_a,
                line_b,
                distance,
            )
        )
    return result


def _collect_pairs(
    lines_a: dict[int, list[ph._Line]],
    lines_b: dict[int, list[ph._Line]],
    heights: dict[int, float],
) -> list[_PatchPair]:
    """Собрать взаимно-лучшие 1:1 пары кандидатов по всем страницам."""
    raw: list[_PatchPair] = []
    for page_no in sorted(lines_a.keys() | lines_b.keys()):
        height = heights.get(page_no)
        if height is not None:
            raw.extend(
                _page_pairs(
                    lines_a.get(page_no, []), lines_b.get(page_no, []), height, page_no
                )
            )
    pairs: list[_PatchPair] = []
    used: set[ph._LineKey] = set()
    for pair in sorted(raw, key=lambda item: item.distance):
        keys = {pair.key_a, pair.key_b}
        if not (keys & used):
            used.update(keys)
            pairs.append(pair)
    return pairs


def _clip_for_pair(
    pair: _PatchPair, rect_a: fitz.Rect, rect_b: fitz.Rect
) -> fitz.Rect | None:
    """Построить общий clip для пары; None при недоступной области."""
    x0 = min(pair.line_a.bbox[0], pair.line_b.bbox[0]) - VISUAL_PATCH_PAD
    y0 = min(pair.line_a.bbox[1], pair.line_b.bbox[1]) - VISUAL_PATCH_PAD
    x1 = max(pair.line_a.bbox[2], pair.line_b.bbox[2]) + VISUAL_PATCH_PAD
    y1 = max(pair.line_a.bbox[3], pair.line_b.bbox[3]) + VISUAL_PATCH_PAD
    clip = fitz.Rect(x0, y0, x1, y1) & rect_a & rect_b
    return None if clip.is_empty or clip.width <= 0 or clip.height <= 0 else clip


def _patch_grayscale(page: fitz.Page, clip: fitz.Rect) -> tuple[bytes, int, int] | None:
    """Отрендерить патч в оттенках серого по фиксированной сетке."""
    matrix = fitz.Matrix(VISUAL_PATCH_W / clip.width, VISUAL_PATCH_H / clip.height)
    try:
        pix = page.get_pixmap(
            matrix=matrix, clip=clip, colorspace=fitz.csGRAY, alpha=False
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("Не удалось отрендерить патч для визуального сравнения: %s", exc)
        return None
    return pix.samples, int(pix.width), int(pix.height)


def _max_tile_diff(diffs: bytes, width: int, height: int) -> float:
    """Вычислить максимальное среднее расхождение по тайлам 8×8 пикселей."""
    worst = 0.0
    for tile_y in range(0, height, VISUAL_PATCH_TILE):
        for tile_x in range(0, width, VISUAL_PATCH_TILE):
            values = [
                diffs[y * width + x]
                for y in range(tile_y, min(tile_y + VISUAL_PATCH_TILE, height))
                for x in range(tile_x, min(tile_x + VISUAL_PATCH_TILE, width))
            ]
            worst = max(worst, sum(values) / (len(values) * 255))
    return worst


def _patches_match(
    page_a: fitz.Page, page_b: fitz.Page, clip: fitz.Rect, text_ratio: float
) -> bool | None:
    """Решить, визуально совпадают ли патчи; None при недоступности."""
    patch_a = _patch_grayscale(page_a, clip)
    patch_b = _patch_grayscale(page_b, clip)
    if patch_a is None or patch_b is None or patch_a[1:] != patch_b[1:]:
        return None
    samples_a, width, height = patch_a
    diffs = bytes(abs(a - b) for a, b in zip(samples_a, patch_b[0], strict=True))
    strict = text_ratio >= VISUAL_EDIT_TEXT_RATIO
    max_diff = VISUAL_PATCH_MAX_DIFF if strict else VISUAL_PATCH_NOISE_MAX_DIFF
    max_tile = (
        VISUAL_PATCH_TILE_MAX_DIFF if strict else VISUAL_PATCH_NOISE_TILE_MAX_DIFF
    )
    return sum(diffs) / (len(diffs) * 255) <= max_diff and (
        _max_tile_diff(diffs, width, height) <= max_tile
    )


def _select_from_docs(
    doc_a: fitz.Document,
    doc_b: fitz.Document,
    pairs: list[_PatchPair],
) -> tuple[set[ph._LineKey], set[ph._LineKey]]:
    """Проверить пары визуально и вернуть симметричные ключи для отсечения."""
    drop_a: set[ph._LineKey] = set()
    drop_b: set[ph._LineKey] = set()
    if len(pairs) > VISUAL_PATCH_MAX_PAIRS:
        logger.warning(
            "Превышен лимит визуальных пар: проверено %d из %d",
            VISUAL_PATCH_MAX_PAIRS,
            len(pairs),
        )
    for pair in pairs[:VISUAL_PATCH_MAX_PAIRS]:
        if pair.page_no > len(doc_a) or pair.page_no > len(doc_b):
            continue
        page_a, page_b = doc_a[pair.page_no - 1], doc_b[pair.page_no - 1]
        clip = _clip_for_pair(pair, page_a.rect, page_b.rect)
        if clip is None:
            logger.warning(
                "Патч пары вне границ страницы: визуальная проверка пропущена"
            )
            continue
        ratio = ph._text_ratio(pair.line_a.text, pair.line_b.text)
        if _patches_match(page_a, page_b, clip, ratio):
            drop_a.add(pair.key_a)
            drop_b.add(pair.key_b)
            logger.debug(
                "Визуально совпадающая пара отсечена на странице %d", pair.page_no
            )
    return drop_a, drop_b


def select_visual_noise_pairs(
    path_a: str,
    path_b: str,
    lines_a: dict[int, list[ph._Line]],
    lines_b: dict[int, list[ph._Line]],
    heights: dict[int, float],
) -> tuple[set[ph._LineKey], set[ph._LineKey]]:
    """Отобрать симметричные пары с визуально совпадающими патчами.

    Args:
        path_a: Путь к нормализованному PDF версии А.
        path_b: Путь к нормализованному PDF версии Б.
        lines_a: Исходные строки OCR-страниц версии А по номерам страниц.
        lines_b: Исходные строки OCR-страниц версии Б по номерам страниц.
        heights: Высоты страниц по их номерам.

    Returns:
        Кортеж ``(drop_a, drop_b)`` ключей строк для симметричного отсечения.

    Raises:
        PdfHandlerError: Если документ не открывается; без внутренних путей.
    """
    with _open_doc(path_a) as doc_a, _open_doc(path_b) as doc_b:
        return _select_from_docs(
            doc_a, doc_b, _collect_pairs(lines_a, lines_b, heights)
        )
