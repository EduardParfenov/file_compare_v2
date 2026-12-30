"""Извлечение текста и координат из PDF-файлов через PyMuPDF (fitz).

Отвечает за:

- извлечение плоского текста каждой страницы;
- выделение колонтитулов в симметричных зонах (60 pt, для документов короче
  3 страниц — строгая полоса 30 pt и ширина строки ≤ 50% страницы) с проверкой
  повторяемости: текст зон уходит в ``header_text`` / ``footer_text``, а строки —
  в ``header_lines`` / ``footer_lines`` и не участвуют в основном тексте;
- консервативное отсечение графического OCR-шума только на страницах без
  исходного текстового слоя;
- извлечение координат слов и текстовых блоков (X, Y, ширина, высота)
  через ``get_text("words")`` и ``get_text("blocks")`` для наложения
  прозрачного diff-слоя поверх подложки страниц;
- нормализацию текста с картой смещений: глобальные индексы слов остаются
  в исходной шкале координат;
- построение устойчивых юнитов (``units``) для последующего выравнивания;
- рендер конкретной страницы в PNG (байты) для ИИ-отчёта по странице.
"""

from __future__ import annotations

import hashlib
import logging
import os
import re
import tempfile
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from difflib import SequenceMatcher

import fitz  # PyMuPDF
import ocrmypdf

from config import settings

logger = logging.getLogger(__name__)

#: Высота верхней полосы колонтитула в пунктах.
HEADER_BAND: float = 60.0
#: Высота нижней полосы колонтитула в пунктах (прежнее имя сохранено).
FOOTER_BAND: float = 60.0
#: Минимальное число страниц, на которых строка зоны должна повторяться,
#: чтобы считаться колонтитулом. Для документов короче порога зона
#: определяется только геометрией (прежнее поведение).
SERVICE_ZONE_MIN_PAGES: int = 3
#: Строгая полоса колонтитула для документов короче ``SERVICE_ZONE_MIN_PAGES``.
SHORT_DOC_STRICT_BAND: float = 30.0
#: Максимальная доля ширины страницы для строки зоны в строгом режиме.
SHORT_DOC_LINE_MAX_WIDTH_RATIO: float = 0.5
#: Символы-маркеры графического мусора OCR бланка/логотипа.
OCR_NOISE_MARKERS: tuple[str, ...] = ("\\", "&", "_", "#")
#: Верхняя полоса бланка/логотипа/номера для эвристики OCR-шума (доля высоты).
OCR_NOISE_HEAD_RATIO: float = 0.28
#: Минимальная длина кириллического слова, защищённого от отсечения.
OCR_PROTECTED_WORD_RE = re.compile(r"[А-Яа-яЁё]{3,}")
#: Минимальное число кириллических букв в защищённой длинной строке.
OCR_PROTECTED_CYRILLIC_MIN: int = 12
#: Допуски сопоставления шумовых пар между версиями А и Б (пункты).
OCR_SYMMETRY_Y_TOL: float = 25.0
OCR_SYMMETRY_WIDTH_TOL: float = 45.0
#: Минимальное текстовое подобие для выбора лучшего counterpart в геометрической полосе.
OCR_SYMMETRY_MIN_RATIO: float = 0.30
#: Радиус исходного контекста для защиты MOVED при подавлении шума.
OCR_CONTEXT_RADIUS: int = 3


@dataclass(frozen=True)
class NormalizedText:
    """Нормализованный текст и карта его смещений в исходный текст.

    Attributes:
        text: Нормализованная строка.
        offsets: Для каждого нормализованного символа — исходный индекс;
            последний элемент равен длине исходной строки.
    """

    text: str
    offsets: list[int]


@dataclass(frozen=True)
class TextUnit:
    """Юнит текста — строка PyMuPDF с устойчивым идентификатором.

    Attributes:
        unit_id: Хеш страницы, bbox (до 1 pt) и нормализованного текста.
        page_no: Номер страницы (1-based).
        bbox: Координаты строки в пунктах страницы.
        text: Исходный текст строки.
        text_hash: Хеш нормализованного текста для LCS-выравнивания.
        zone: Один из потоков ``main``, ``header``, ``footer``.
        text_index: Порядковый номер юнита в текстовом потоке документа;
            используется только для диагностики.
        global_char_start: Начало юнита в символьном потоке (для main — global).
        global_char_end: Конец юнита в символьном потоке.
    """

    unit_id: str
    page_no: int
    bbox: list[float]
    text: str
    text_hash: str
    zone: str
    text_index: int
    global_char_start: int | None = None
    global_char_end: int | None = None


@dataclass(frozen=True)
class _Line:
    """Строка страницы с координатами (внутреннее представление)."""

    bbox: list[float]
    text: str


class PdfHandlerError(Exception):
    """Базовая ошибка обработки PDF."""


def normalize_text(text: str) -> NormalizedText:
    """Нормализовать текст и построить карту смещений в исходную строку.

    NFKC, неразрывные пробелы, дефисные переносы, мягкие дефисы и
    повторяющиеся пробелы не смещают индексы слов: каждый символ
    нормализованной строки помнит свой исходный индекс.

    Args:
        text: Исходный текст страницы или слова.

    Returns:
        Нормализованный текст вместе с картой смещений.
    """
    chars: list[str] = []
    offsets: list[int] = []
    index = 0
    while index < len(text):
        char = text[index]
        if char in "-\u2010\u2011\u2012\u2013" and index + 1 < len(text):
            if text[index + 1] in "\n\r":
                index += 2  # дефисный перенос: соединяем две части слова
                continue
        if char == "\u00ad":
            index += 1  # мягкий дефис невидим
            continue
        canonical = " " if char == "\u00a0" else unicodedata.normalize("NFKC", char)
        for out_char in canonical:
            chars.append(out_char)
            offsets.append(index)
        index += 1

    result_chars: list[str] = []
    result_offsets: list[int] = []
    for out_char, offset in zip(chars, offsets, strict=True):
        if out_char.isspace():
            if result_chars and result_chars[-1].isspace():
                continue
            result_chars.append(" ")
        else:
            result_chars.append(out_char)
        result_offsets.append(offset)
    result_offsets.append(len(text))
    return NormalizedText("".join(result_chars), result_offsets)


def _page_lines(page: fitz.Page) -> list[_Line]:
    """Извлечь строки страницы из ``get_text("dict")`` в порядке чтения."""
    lines: list[_Line] = []
    for block in page.get_text("dict").get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            text = "".join(span["text"] for span in line.get("spans", []))
            if text.strip():
                lines.append(_Line(bbox=[float(v) for v in line["bbox"]], text=text))
    return lines


def _line_zone(
    line: _Line, page_width: float, page_height: float, strict: bool = False
) -> str:
    """Определить зону строки по её центру и ширине в строгом режиме."""
    if (
        strict
        and (line.bbox[2] - line.bbox[0]) > page_width * SHORT_DOC_LINE_MAX_WIDTH_RATIO
    ):
        return "main"
    center_y = (line.bbox[1] + line.bbox[3]) / 2
    header_band = SHORT_DOC_STRICT_BAND if strict else HEADER_BAND
    footer_band = SHORT_DOC_STRICT_BAND if strict else FOOTER_BAND
    if center_y < header_band:
        return "header"
    if center_y > page_height - footer_band:
        return "footer"
    return "main"


def _repetition_key(text: str) -> str:
    """Построить шаблон строки: цифры заменяются заполнителем ``#``."""
    return re.sub(r"\d+", "#", normalize_text(text).text)


def _has_mixed_script_token(text: str) -> bool:
    """Проверить наличие токена с кириллицей и латиницей одновременно."""
    for token in text.split():
        has_cyrillic = any("\u0400" <= char <= "\u04ff" for char in token)
        has_latin = any(("A" <= char <= "Z") or ("a" <= char <= "z") for char in token)
        if has_cyrillic and has_latin:
            return True
    return False


def _line_text_hash(text: str) -> str:
    """Вычислить хеш нормализованной строки по правилу ``_make_unit``."""
    return hashlib.sha256(normalize_text(text).text.encode("utf-8")).hexdigest()[:16]


def _is_protected_ocr_line(text: str) -> bool:
    """Проверить защиту длинной чистой кириллической строки или номера/даты."""
    if any(marker in text for marker in OCR_NOISE_MARKERS):
        return False
    if _has_mixed_script_token(text):
        return False
    cyrillic = sum("\u0400" <= char <= "\u04ff" for char in text)
    if OCR_PROTECTED_WORD_RE.search(text) and cyrillic >= OCR_PROTECTED_CYRILLIC_MIN:
        return True
    letters = sum(char.isalpha() for char in text)
    digits = sum(char.isdigit() for char in text)
    latin = sum(("A" <= char <= "Z") or ("a" <= char <= "z") for char in text)
    return letters >= 3 and digits >= 3 and latin <= 2


def _has_cyrillic_text(lines: list[_Line]) -> bool:
    """Проверить наличие кириллицы в потоке строк."""
    return any(
        any("\u0400" <= char <= "\u04ff" for char in line.text) for line in lines
    )


def _is_ocr_noise(
    line: _Line, page_height: float, cyrillic_context: bool = True
) -> bool:
    """Оценить, является ли строка кандидатом в графический шум верхней зоны.

    Правило латино-доминантности применяется только при кириллическом
    контексте документа, чтобы не отсекать текст латиницей.

    Args:
        line: Строка распознанной страницы.
        page_height: Высота страницы в пунктах.
        cyrillic_context: Есть ли кириллица в сравниваемых документах.

    Returns:
        True, если строка — кандидат на симметричное подавление.
    """
    text = line.text
    if _is_protected_ocr_line(text):
        return False
    center_y = (line.bbox[1] + line.bbox[3]) / 2
    if center_y >= page_height * OCR_NOISE_HEAD_RATIO:
        return False
    if any(marker in text for marker in OCR_NOISE_MARKERS):
        return True
    nonspace = [char for char in text if not char.isspace()]
    letter_ratio = (
        sum(char.isalpha() for char in nonspace) / len(nonspace) if nonspace else 0.0
    )
    latin = sum(("A" <= char <= "Z") or ("a" <= char <= "z") for char in text)
    return (
        letter_ratio < 0.5
        or (cyrillic_context and latin >= 8)
        or _has_mixed_script_token(text)
    )


_LineFingerprint = tuple[int, int, str]
_LineKey = tuple[int, int, int, str]


def _fingerprint(line: _Line) -> _LineFingerprint:
    """Построить локальный ключ строки без её порядкового номера."""
    return (round(line.bbox[1]), round(line.bbox[2] - line.bbox[0]), line.text)


def _line_key(line: _Line, page_no: int) -> _LineKey:
    """Построить ключ строки с номером страницы для симметричного исключения."""
    return (page_no, *_fingerprint(line))


def _text_ratio(text_a: str, text_b: str) -> float:
    """Оценить подобие нормализованных строк в нижнем регистре."""
    return SequenceMatcher(
        None, normalize_text(text_a).text.lower(), normalize_text(text_b).text.lower()
    ).ratio()


def _page_noise_pairs(
    lines_a: list[_Line],
    lines_b: list[_Line],
    page_height: float,
    page_no: int,
    cyrillic_context: bool,
) -> list[tuple[float, _LineKey, _LineKey]]:
    """Найти лучшие геометрические пары кандидатов в шум на одной странице."""
    pairs: list[tuple[float, _LineKey, _LineKey]] = []
    for line_a in lines_a:
        if not _is_ocr_noise(line_a, page_height, cyrillic_context):
            continue
        center_a = (line_a.bbox[1] + line_a.bbox[3]) / 2
        width_a = line_a.bbox[2] - line_a.bbox[0]
        best: tuple[float, _LineKey | None] = (0.0, None)
        for line_b in lines_b:
            if not _is_ocr_noise(line_b, page_height, cyrillic_context):
                continue
            center_b = (line_b.bbox[1] + line_b.bbox[3]) / 2
            width_b = line_b.bbox[2] - line_b.bbox[0]
            if (
                abs(center_a - center_b) > OCR_SYMMETRY_Y_TOL
                or abs(width_a - width_b) > OCR_SYMMETRY_WIDTH_TOL
            ):
                continue
            ratio = _text_ratio(line_a.text, line_b.text)
            if ratio >= OCR_SYMMETRY_MIN_RATIO and ratio > best[0]:
                best = (ratio, _line_key(line_b, page_no))
        if best[1] is not None:
            pairs.append((best[0], _line_key(line_a, page_no), best[1]))
    return pairs


def _symmetric_noise_pairs(
    lines_a: dict[int, list[_Line]],
    lines_b: dict[int, list[_Line]],
    heights: dict[int, float],
) -> tuple[set[_LineKey], set[_LineKey]]:
    """Отобрать взаимно-лучшие пары шума для симметричного отсечения."""
    all_lines = [line for group in lines_a.values() for line in group]
    all_lines.extend(line for group in lines_b.values() for line in group)
    cyrillic_context = _has_cyrillic_text(all_lines)
    candidates: list[tuple[float, _LineKey, _LineKey]] = []
    for page_no in sorted(lines_a.keys() | lines_b.keys()):
        height = heights.get(page_no)
        if height is not None:
            candidates.extend(
                _page_noise_pairs(
                    lines_a.get(page_no, []),
                    lines_b.get(page_no, []),
                    height,
                    page_no,
                    cyrillic_context,
                )
            )
    candidates.sort(reverse=True)
    drop_a: set[_LineKey] = set()
    drop_b: set[_LineKey] = set()
    for _, key_a, key_b in candidates:
        if key_a in drop_a or key_b in drop_b:
            continue
        drop_a.add(key_a)
        drop_b.add(key_b)
    return drop_a, drop_b


def _page_original_contexts(
    original: list[_Line], kept: list[_Line]
) -> dict[_LineFingerprint, tuple[set[str], set[str]]]:
    """Собрать хеши соседей исходного потока для сохранённых строк."""
    hashes = [_line_text_hash(line.text) for line in original]
    kept_set = {_fingerprint(line) for line in kept}
    result: dict[_LineFingerprint, tuple[set[str], set[str]]] = {}
    for index, line in enumerate(original):
        fp = _fingerprint(line)
        if fp not in kept_set:
            continue
        before = set(hashes[max(0, index - OCR_CONTEXT_RADIUS) : index])
        after = set(hashes[index + 1 : index + 1 + OCR_CONTEXT_RADIUS])
        result[fp] = (before, after)
    return result


def _noise_block(entry: tuple, noise_bboxes: list[list[float]]) -> bool:
    """Проверить, попадает ли блок в отсеянную строку графического шума."""
    if not noise_bboxes:
        return False
    bbox = [float(entry[0]), float(entry[1]), float(entry[2]), float(entry[3])]
    return any(_inside(bbox, excluded) for excluded in noise_bboxes)


def _filter_ocr_noise(
    lines: list[_Line], page_height: float
) -> tuple[list[_Line], list[list[float]]]:
    """Отсечь графический OCR-шум и вернуть оставшиеся строки и их bbox."""
    cyrillic_context = _has_cyrillic_text(lines)
    kept: list[_Line] = []
    excluded_bboxes: list[list[float]] = []
    for line in lines:
        if _is_ocr_noise(line, page_height, cyrillic_context):
            excluded_bboxes.append(line.bbox)
            logger.debug("Отсечён графический OCR-шум: %d символов", len(line.text))
        else:
            kept.append(line)
    return kept, excluded_bboxes


def _apply_exclusions(
    lines: list[_Line], page_no: int, excluded: set[_LineKey]
) -> tuple[list[_Line], list[list[float]]]:
    """Исключить симметрично отсеянные строки и вернуть их bbox."""
    kept: list[_Line] = []
    noise_bboxes: list[list[float]] = []
    for line in lines:
        if _line_key(line, page_no) in excluded:
            noise_bboxes.append(line.bbox)
        else:
            kept.append(line)
    return kept, noise_bboxes


def _repeated_zone_texts(
    lines_by_page: list[list[_Line]], sizes: list[tuple[float, float]]
) -> dict[str, set[str]]:
    """Найти шаблоны зон, повторяющиеся минимум на трёх страницах."""
    counts: dict[str, Counter[str]] = {"header": Counter(), "footer": Counter()}
    strict = len(lines_by_page) < SERVICE_ZONE_MIN_PAGES
    for lines, (width, height) in zip(lines_by_page, sizes, strict=True):
        seen: dict[str, set[str]] = {"header": set(), "footer": set()}
        for line in lines:
            zone = _line_zone(line, width, height, strict)
            if zone in seen:
                seen[zone].add(_repetition_key(line.text))
        for zone, keys in seen.items():
            counts[zone].update(keys)
    threshold = min(SERVICE_ZONE_MIN_PAGES, max(1, len(lines_by_page)))
    return {
        zone: {key for key, count in counter.items() if count >= threshold}
        for zone, counter in counts.items()
    }


def _join_zone_lines(lines: list[_Line], stream: str) -> tuple[str, list[dict]]:
    """Собрать текст потока и метаданные его строк с индексами в потоке."""
    offset = 0
    items: list[dict] = []
    for line in lines:
        end = offset + len(line.text)
        items.append(
            {
                "text": line.text,
                "bbox": line.bbox,
                "char_start": offset,
                "char_end": end,
                "stream": stream,
            }
        )
        offset = end + 1
    return "\n".join(line.text for line in lines), items


def _build_page_parts(
    lines: list[_Line],
    page_width: float,
    page_height: float,
    repeated: dict[str, set[str]],
    strict: bool,
) -> dict:
    """Разделить строки страницы на основной текст и два потока колонтитулов."""
    header_raw: list[_Line] = []
    footer_raw: list[_Line] = []
    main_raw: list[_Line] = []
    service_bboxes: list[list[float]] = []
    for line in lines:
        zone = _line_zone(line, page_width, page_height, strict)
        key = _repetition_key(line.text)
        if zone in ("header", "footer") and key in repeated[zone]:
            target = header_raw if zone == "header" else footer_raw
            target.append(line)
            service_bboxes.append(line.bbox)
        else:
            main_raw.append(line)

    main_text, main_lines = _join_zone_lines(main_raw, "main")
    header_text, header_lines = _join_zone_lines(header_raw, "header")
    footer_text, footer_lines = _join_zone_lines(footer_raw, "footer")
    unit_lines = (
        [(line, "main", index) for index, line in enumerate(main_raw)]
        + [(line, "header", index) for index, line in enumerate(header_raw)]
        + [(line, "footer", index) for index, line in enumerate(footer_raw)]
    )
    return {
        "text": main_text,
        "main_lines": main_lines,
        "header_text": header_text,
        "footer_text": footer_text,
        "header_lines": header_lines,
        "footer_lines": footer_lines,
        "service_bboxes": service_bboxes,
        "unit_lines": unit_lines,
    }


def _inside(inner: list[float], outer: list[float]) -> bool:
    """Проверить, что центр inner лежит внутри outer (с допуском 1 pt)."""
    center_x = (inner[0] + inner[2]) / 2
    center_y = (inner[1] + inner[3]) / 2
    return (
        outer[0] - 1 <= center_x <= outer[2] + 1
        and outer[1] - 1 <= center_y <= outer[3] + 1
    )


def _word_entry(entry: tuple, start: int | None, end: int | None, stream: str) -> dict:
    """Собрать словарь слова с координатами и индексами в потоке."""
    return {
        "x0": float(entry[0]),
        "y0": float(entry[1]),
        "x1": float(entry[2]),
        "y1": float(entry[3]),
        "word": entry[4],
        "block": int(entry[5]),
        "line": int(entry[6]),
        "word_no": int(entry[7]),
        "global_char_start": start,
        "global_char_end": end,
        "stream": stream,
    }


def _attach_unit(word: dict, bbox: list[float], units: list[tuple[_Line, str]]) -> None:
    """Привязать слово к юниту строки по пересечению bbox."""
    for line, unit_id in units:
        if _inside(bbox, line.bbox):
            word["unit_id"] = unit_id
            return


def _build_words(
    page: fitz.Page, parts: dict, global_offset: int, page_no: int
) -> list[dict]:
    """Сопоставить слова страницы с текстом и юнитами через карту смещений."""
    normalized = normalize_text(parts["text"])
    zone_lines = {
        "main": parts["main_lines"],
        "header": parts["header_lines"],
        "footer": parts["footer_lines"],
    }
    main_units = [
        (
            line,
            _make_unit(page_no, line, zone, index, zone_lines[zone][index])["unit_id"],
        )
        for line, zone, index in parts["unit_lines"]
        if zone == "main"
    ]
    cursor = 0
    words: list[dict] = []
    for entry in page.get_text("words") or []:
        bbox = [float(value) for value in entry[:4]]
        if any(_inside(bbox, zone) for zone in parts["service_bboxes"]):
            continue
        word_norm = normalize_text(entry[4]).text
        idx = normalized.text.find(word_norm, cursor)
        if idx == -1:
            logger.warning(
                "Слово '%s' не сопоставлено с текстом страницы %d: ложный индекс не выдан",
                entry[4],
                page_no,
            )
            word = _word_entry(entry, None, None, "main")
            _attach_unit(word, bbox, main_units)
            words.append(word)
            continue
        start = normalized.offsets[idx]
        end = normalized.offsets[idx + len(word_norm)]
        cursor = idx + len(word_norm)
        word = _word_entry(entry, global_offset + start, global_offset + end, "main")
        _attach_unit(word, bbox, main_units)
        words.append(word)
    return words


def _make_unit(
    page_no: int,
    line: _Line,
    zone: str,
    text_index: int,
    line_item: dict | None = None,
) -> dict:
    """Построить юнит строки со стабильным идентификатором и ranges."""
    normalized = normalize_text(line.text).text
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()
    coords = "|".join(str(round(value)) for value in line.bbox)
    identity = f"{page_no}|{coords}|{normalized}"
    unit_id = hashlib.sha256(identity.encode("utf-8")).hexdigest()[:16]
    return {
        "unit_id": unit_id,
        "page_no": page_no,
        "bbox": list(line.bbox),
        "text": line.text,
        "text_hash": digest[:16],
        "zone": zone,
        "text_index": text_index,
        "global_char_start": (line_item or {}).get("char_start"),
        "global_char_end": (line_item or {}).get("char_end"),
    }


def _pages_without_text_layer(doc: fitz.Document) -> list[int]:
    """Вернуть 1-based номера страниц без текстового слоя."""
    return [
        page_number
        for page_number, page in enumerate(doc, 1)
        if not page.get_text("text").strip()
    ]


def _remove_tmp(path: str) -> None:
    """Удалить временный файл, зафиксировав неудачу в логе."""
    try:
        os.remove(path)
    except OSError:
        logger.debug("Не удалось удалить временный OCR-файл", exc_info=True)


def _check_ocr_quality(ocr_path: str, pages: list[int]) -> None:
    """Проверить, что на страницах после OCR есть читаемый текст."""
    with fitz.open(ocr_path) as doc:
        for page_no in pages:
            page = doc[page_no - 1]
            text = page.get_text("text").strip()
            if not text or len(text) < 3 or not page.get_text("words"):
                raise PdfHandlerError(
                    f"Не удалось распознать страницу {page_no}: "
                    "текст после OCR отсутствует или нечитаем."
                )


def pages_without_text_layer(pdf_path: str) -> list[int]:
    """Вернуть 1-based номера страниц PDF без текстового слоя.

    Args:
        pdf_path: Путь к PDF-файлу.

    Returns:
        Список номеров страниц, прошедших OCR.

    Raises:
        PdfHandlerError: Если файл не открывается.
    """
    try:
        with fitz.open(pdf_path) as doc:
            return _pages_without_text_layer(doc)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Не удалось открыть PDF для определения OCR-страниц")
        raise PdfHandlerError("Не удалось открыть PDF для распознавания.") from exc


def _run_ocr(pdf_path: str, ocr_path: str, empty_pages: list[int]) -> None:
    """Запустить OCRmyPDF с безопасными параметрами для заданных страниц.

    Args:
        pdf_path: Путь к исходному PDF.
        ocr_path: Путь к временному PDF результата.
        empty_pages: 1-based номера страниц без текстового слоя.
    """
    ocrmypdf.ocr(
        pdf_path,
        ocr_path,
        pages=",".join(str(page_no) for page_no in empty_pages),
        language=settings.OCR_LANGUAGES,
        optimize=0,
        oversample=300,
        tesseract_pagesegmode=3,
        rotate_pages=False,
        deskew=False,
        clean=False,
    )


def normalize_scanned_pdf(pdf_path: str) -> str:
    """Нормализовать PDF: OCR только для страниц без текстового слоя.

    Args:
        pdf_path: Путь к исходному PDF-файлу.

    Returns:
        Исходный путь, если страниц без текстового слоя нет, либо путь к
        временному PDF с распознанным текстом (удаляется вызывающим кодом).

    Raises:
        PdfHandlerError: Если PDF не открывается, OCR завершился с ошибкой
            либо распознанный текст отсутствует или нечитаем.
    """
    try:
        with fitz.open(pdf_path) as doc:
            empty_pages = _pages_without_text_layer(doc)
    except Exception as exc:  # noqa: BLE001
        logger.exception("Не удалось открыть PDF для распознавания")
        raise PdfHandlerError("Не удалось открыть PDF для распознавания.") from exc

    if not empty_pages:
        return pdf_path

    tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".pdf")
    ocr_path = tmp.name
    tmp.close()
    try:
        _run_ocr(pdf_path, ocr_path, empty_pages)
        _check_ocr_quality(ocr_path, empty_pages)
    except PdfHandlerError:
        _remove_tmp(ocr_path)
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("Сбой OCR при нормализации PDF")
        _remove_tmp(ocr_path)
        raise PdfHandlerError(
            f"Не удалось распознать страницу {empty_pages[0]}: сбой OCR."
        ) from exc
    return ocr_path


@dataclass
class _ExtractionState:
    """Накопители и счётчики при обходе страниц документа."""

    pages_data: list[dict] = field(default_factory=list)
    units: list[dict] = field(default_factory=list)
    global_char_offset: int = 0
    zone_counters: dict[str, int] = field(
        default_factory=lambda: {"main": 0, "header": 0, "footer": 0}
    )


def _page_blocks(page: fitz.Page, noise_bboxes: list[list[float]]) -> list[dict]:
    """Собрать блоки страницы, исключив отсеянный графический шум OCR."""
    return [
        {
            "x0": float(entry[0]),
            "y0": float(entry[1]),
            "x1": float(entry[2]),
            "y1": float(entry[3]),
            "text": entry[4],
            "block_no": int(entry[5]),
            "block_type": int(entry[6]),
        }
        for entry in page.get_text("blocks") or []
        if not _noise_block(entry, noise_bboxes)
    ]


@dataclass
class _ExtractionOptions:
    """Параметры подавления шума и исходного контекста при извлечении."""

    ocr_pages: set[int] = field(default_factory=set)
    exclude_lines: set[_LineKey] | None = None
    original_lines: dict[int, list[_Line]] | None = None
    attach_context: bool = False


def _page_units(
    page_number: int,
    parts: dict,
    zone_counters: dict[str, int],
    global_char_offset: int,
    contexts: dict[_LineFingerprint, tuple[set[str], set[str]]] | None = None,
) -> list[dict]:
    """Построить юниты страницы со сквозными индексами и исходным контекстом."""
    zone_lines = {
        "main": parts["main_lines"],
        "header": parts["header_lines"],
        "footer": parts["footer_lines"],
    }
    result: list[dict] = []
    for line, zone, local_index in parts["unit_lines"]:
        global_index = zone_counters[zone]
        zone_counters[zone] += 1
        unit = _make_unit(
            page_number, line, zone, global_index, zone_lines[zone][local_index]
        )
        if zone == "main" and unit["global_char_start"] is not None:
            unit["global_char_start"] += global_char_offset
            unit["global_char_end"] += global_char_offset
        context = (contexts or {}).get(_fingerprint(line))
        if context:
            unit["context_before_hashes"] = sorted(context[0])
            unit["context_after_hashes"] = sorted(context[1])
        result.append(unit)
    return result


def _prepare_page_lines(
    page: fitz.Page,
    page_number: int,
    height: float,
    options: _ExtractionOptions,
) -> tuple[list[_Line], list[list[float]], dict]:
    """Отфильтровать шум и собрать исходный контекст строк страницы."""
    lines = _page_lines(page)
    noise_bboxes: list[list[float]] = []
    original = (options.original_lines or {}).get(page_number, lines)
    if options.exclude_lines is not None:
        lines, noise_bboxes = _apply_exclusions(
            lines, page_number, options.exclude_lines
        )
    elif page_number in options.ocr_pages:
        lines, noise_bboxes = _filter_ocr_noise(lines, height)
    contexts = (
        _page_original_contexts(original, lines)
        if options.attach_context and page_number in (options.original_lines or {})
        else {}
    )
    return lines, noise_bboxes, contexts


def _collect_pages(
    doc: fitz.Document,
    repeated: dict[str, set[str]],
    strict: bool,
    state: _ExtractionState,
    options: _ExtractionOptions,
) -> None:
    """Обойти страницы документа и заполнить состояние извлечения."""
    for page_number, page in enumerate(doc, 1):
        width, height = float(page.rect.width), float(page.rect.height)
        lines, noise_bboxes, contexts = _prepare_page_lines(
            page, page_number, height, options
        )
        parts = _build_page_parts(lines, width, height, repeated, strict)
        parts["service_bboxes"].extend(noise_bboxes)
        words = _build_words(page, parts, state.global_char_offset, page_number)
        state.pages_data.append(
            {
                "page_number": page_number,
                "text": parts["text"],
                "header_text": parts["header_text"],
                "footer_text": parts["footer_text"],
                "header_lines": parts["header_lines"],
                "footer_lines": parts["footer_lines"],
                "width": width,
                "height": height,
                "words": words,
                "blocks": _page_blocks(page, noise_bboxes),
            }
        )
        state.units.extend(
            _page_units(
                page_number,
                parts,
                state.zone_counters,
                state.global_char_offset,
                contexts,
            )
        )
        state.global_char_offset += len(parts["text"]) + 1


def _repeated_zone_patterns(doc: fitz.Document) -> dict[str, set[str]]:
    """Построить шаблоны повторяющихся зон по всем страницам документа."""
    raw_lines = [_page_lines(page) for page in doc]
    sizes = [(float(page.rect.width), float(page.rect.height)) for page in doc]
    return _repeated_zone_texts(raw_lines, sizes)


def _finalize_extraction(state: _ExtractionState, pdf_path: str) -> dict:
    """Проверить наличие текста и собрать результат извлечения.

    Args:
        state: Накопленные данные всех страниц.
        pdf_path: Путь к PDF (используется только в серверном логе).

    Returns:
        Словарь ``page_count``, ``pages``, ``full_text``, ``units``.

    Raises:
        PdfHandlerError: Если текстовый слой отсутствует; сообщение не
            содержит внутренних путей.
    """
    full_text = "\n".join(str(page["text"]) for page in state.pages_data)
    if not full_text.strip():
        logger.warning("Пустой текстовый слой после извлечения: %s", pdf_path)
        raise PdfHandlerError(
            "PDF не содержит текстового слоя (вероятно, отсканированный документ "
            "или распознан только графический шум)."
        )
    return {
        "page_count": len(state.pages_data),
        "pages": state.pages_data,
        "full_text": full_text,
        "units": state.units,
    }


def _extract_document(pdf_path: str, options: _ExtractionOptions) -> dict:
    """Извлечь данные документа с заданными опциями подавления и контекста.

    Args:
        pdf_path: Путь к PDF-файлу.
        options: Опции отсечения строк и приписки исходного контекста.

    Returns:
        Словарь с ``page_count``, ``pages``, ``full_text`` и ``units``.

    Raises:
        PdfHandlerError: Если файл не открывается или нет текстового слоя.
    """
    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:  # noqa: BLE001
        raise PdfHandlerError(f"Не удалось открыть PDF '{pdf_path}': {exc}") from exc

    try:
        state = _ExtractionState()
        strict = len(doc) < SERVICE_ZONE_MIN_PAGES
        _collect_pages(doc, _repeated_zone_patterns(doc), strict, state, options)
    finally:
        doc.close()
    return _finalize_extraction(state, pdf_path)


def extract_text_and_coords(
    pdf_path: str,
    ocr_page_numbers: set[int] | None = None,
    exclude_lines: set[_LineKey] | None = None,
) -> dict:
    """Извлечь текст, координаты, потоки колонтитулов и юниты из PDF.

    Для пары документов с симметричным подавлением используется
    ``prepare_ocr_pair``; непосредственный вызов с ``ocr_page_numbers``
    применяет одиночный предикат к страницам без текстового слоя.

    Args:
        pdf_path: Путь к PDF-файлу.
        ocr_page_numbers: Номера страниц, прошедших OCR (опционально).
        exclude_lines: Явный набор ключей строк для исключения (опционально).

    Returns:
        Словарь с ``page_count``, ``pages``, ``full_text`` и ``units``.

    Raises:
        PdfHandlerError: Если файл не открывается или нет текстового слоя.
    """
    options = _ExtractionOptions(
        ocr_pages=ocr_page_numbers or set(), exclude_lines=exclude_lines
    )
    return _extract_document(pdf_path, options)


def _read_ocr_lines(
    pdf_path: str, ocr_pages: set[int]
) -> tuple[dict[int, list[_Line]], dict[int, float]]:
    """Прочитать строки и высоты OCR-страниц до подавления шума."""
    try:
        with fitz.open(pdf_path) as doc:
            pages = {no: doc[no - 1] for no in sorted(ocr_pages) if 1 <= no <= len(doc)}
            lines = {no: _page_lines(page) for no, page in pages.items()}
            heights = {no: float(page.rect.height) for no, page in pages.items()}
    except Exception as exc:  # noqa: BLE001
        logger.exception("Не удалось прочитать OCR-страницы документа")
        raise PdfHandlerError("Не удалось открыть PDF для распознавания.") from exc
    return lines, heights


def prepare_ocr_pair(
    path_a: str,
    path_b: str,
    ocr_pages_a: set[int],
    ocr_pages_b: set[int],
) -> tuple[dict, dict]:
    """Подготовить пару OCR-документов с симметричным подавлением шума.

        Отсекаются только взаимно сопоставленные пары строк в верхней зоне;
    Контекст юнитов берётся из исходного потока до отсечения.

        Args:
            path_a: Путь к нормализованному PDF версии А.
            path_b: Путь к нормализованному PDF версии Б.
            ocr_pages_a: Номера OCR-страниц версии А.
            ocr_pages_b: Номера OCR-страниц версии Б.

        Returns:
            Кортеж ``(data_a, data_b)`` для сборки ответа сравнения.
    """
    original_a, heights_a = _read_ocr_lines(path_a, ocr_pages_a)
    original_b, heights_b = _read_ocr_lines(path_b, ocr_pages_b)
    heights = {**heights_a, **heights_b}
    drop_a, drop_b = _symmetric_noise_pairs(original_a, original_b, heights)
    from services.visual_patch_filter import select_visual_noise_pairs

    visual_a, visual_b = select_visual_noise_pairs(
        path_a, path_b, original_a, original_b, heights
    )
    drop_a |= visual_a
    drop_b |= visual_b
    logger.debug(
        "Симметрично отсечено шумовых пар: всего %d, визуальных %d",
        len(drop_a),
        len(visual_a),
    )
    data_a = _extract_document(
        path_a, _ExtractionOptions(ocr_pages_a, drop_a, original_a, bool(original_a))
    )
    data_b = _extract_document(
        path_b, _ExtractionOptions(ocr_pages_b, drop_b, original_b, bool(original_b))
    )
    return data_a, data_b


def render_page_to_png(pdf_path: str, page_number: int) -> bytes:
    """Рендер указанной страницы PDF в PNG (байты) для ИИ-отчета по странице.

    Args:
        pdf_path: Путь к PDF-файлу.
        page_number: Номер страницы (1-based).

    Returns:
        Байты PNG-изображения страницы.

    Raises:
        PdfHandlerError: Если страница не существует или не удалось отрендерить.
    """
    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:  # noqa: BLE001
        raise PdfHandlerError(f"Не удалось открыть PDF '{pdf_path}': {exc}") from exc

    if page_number < 1 or page_number > len(doc):
        page_count = len(doc)
        doc.close()
        raise PdfHandlerError(
            f"Страница {page_number} вне диапазона 1..{page_count} для '{pdf_path}'."
        )

    page = doc[page_number - 1]
    # Матрица масштаба 2.0 для достаточного разрешения изображения
    mat = fitz.Matrix(2.0, 2.0)
    pix = page.get_pixmap(matrix=mat)
    png_bytes = pix.tobytes("png")
    doc.close()
    return png_bytes
