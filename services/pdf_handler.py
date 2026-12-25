"""Извлечение текста и координат из PDF-файлов через PyMuPDF (fitz).

Отвечает за:

- извлечение плоского текста каждой страницы;
- выделение колонтитулов в симметричных зонах по 40 pt (сверху и снизу)
  с проверкой повторяемости (минимум на 3 страницах): текст зон уходит в
  ``header_text`` / ``footer_text``, а строки — в ``header_lines`` /
  ``footer_lines`` и не участвуют в основном тексте;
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
from dataclasses import dataclass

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


def _line_zone(line: _Line, page_height: float) -> str:
    """Определить зону строки по её вертикальному центру."""
    center_y = (line.bbox[1] + line.bbox[3]) / 2
    if center_y < HEADER_BAND:
        return "header"
    if center_y > page_height - FOOTER_BAND:
        return "footer"
    return "main"


def _repetition_key(text: str) -> str:
    """Построить шаблон строки: цифры заменяются заполнителем ``#``."""
    return re.sub(r"\d+", "#", normalize_text(text).text)


def _repeated_zone_texts(
    lines_by_page: list[list[_Line]], heights: list[float]
) -> dict[str, set[str]]:
    """Найти шаблоны зон, повторяющиеся минимум на трёх страницах."""
    counts: dict[str, Counter[str]] = {"header": Counter(), "footer": Counter()}
    for lines, height in zip(lines_by_page, heights, strict=True):
        seen: dict[str, set[str]] = {"header": set(), "footer": set()}
        for line in lines:
            zone = _line_zone(line, height)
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
    lines: list[_Line], height: float, repeated: dict[str, set[str]]
) -> dict:
    """Разделить строки страницы на основной текст и два потока колонтитулов."""
    header_raw: list[_Line] = []
    footer_raw: list[_Line] = []
    main_raw: list[_Line] = []
    service_bboxes: list[list[float]] = []
    for line in lines:
        zone = _line_zone(line, height)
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
        ocrmypdf.ocr(
            pdf_path,
            ocr_path,
            pages=",".join(str(page_no) for page_no in empty_pages),
            language=settings.OCR_LANGUAGES,
            optimize=0,
        )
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


def extract_text_and_coords(pdf_path: str) -> dict:
    """Извлечь текст, координаты, потоки колонтитулов и юниты из PDF.

    Три потока независимы: индексы ``header_lines`` / ``footer_lines``
    считаются внутри своих зон, индексы слов основного текста — внутри
    ``text`` страницы и сквозь весь документ. Слова зон в ``words`` не
    попадают, что продолжает решение предыдущего change'а.

    Args:
        pdf_path: Путь к PDF-файлу.

    Returns:
        Словарь с ключами ``page_count``, ``pages``, ``full_text``, ``units``.
        Каждая страница содержит ``text``, ``header_text``, ``footer_text``,
        ``header_lines``, ``footer_lines``, ``words``, ``blocks``, ``width``
        и ``height``.

    Raises:
        PdfHandlerError: Если файл не открывается или нет текстового слоя.
    """
    try:
        doc = fitz.open(pdf_path)
    except Exception as exc:  # noqa: BLE001
        raise PdfHandlerError(f"Не удалось открыть PDF '{pdf_path}': {exc}") from exc

    try:
        raw_pages = [(page, _page_lines(page), page.rect.height) for page in doc]
        repeated = _repeated_zone_texts(
            [lines for _, lines, _ in raw_pages],
            [height for _, _, height in raw_pages],
        )

        pages_data: list[dict] = []
        units: list[dict] = []
        full_text_parts: list[str] = []
        global_char_offset = 0
        zone_counters = {"main": 0, "header": 0, "footer": 0}

        for page_number, (page, lines, height) in enumerate(raw_pages, 1):
            parts = _build_page_parts(lines, height, repeated)
            words = _build_words(page, parts, global_char_offset, page_number)
            blocks = [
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
            ]
            pages_data.append(
                {
                    "page_number": page_number,
                    "text": parts["text"],
                    "header_text": parts["header_text"],
                    "footer_text": parts["footer_text"],
                    "header_lines": parts["header_lines"],
                    "footer_lines": parts["footer_lines"],
                    "width": float(page.rect.width),
                    "height": float(page.rect.height),
                    "words": words,
                    "blocks": blocks,
                }
            )
            page_units = []
            zone_lines = {
                "main": parts["main_lines"],
                "header": parts["header_lines"],
                "footer": parts["footer_lines"],
            }
            for line, zone, local_index in parts["unit_lines"]:
                global_index = zone_counters[zone]
                zone_counters[zone] += 1
                unit = _make_unit(
                    page_number,
                    line,
                    zone,
                    global_index,
                    zone_lines[zone][local_index],
                )
                if zone == "main" and unit["global_char_start"] is not None:
                    unit["global_char_start"] += global_char_offset
                    unit["global_char_end"] += global_char_offset
                page_units.append(unit)
            units.extend(page_units)
            full_text_parts.append(parts["text"])
            global_char_offset += len(parts["text"]) + 1
    finally:
        doc.close()

    full_text = "\n".join(full_text_parts)
    if not full_text.strip():
        raise PdfHandlerError(
            f"PDF '{pdf_path}' не содержит текстового слоя (вероятно, отсканированный документ)."
        )

    return {
        "page_count": len(pages_data),
        "pages": pages_data,
        "full_text": full_text,
        "units": units,
    }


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
