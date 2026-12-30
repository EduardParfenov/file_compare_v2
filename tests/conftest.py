"""Общие фикстуры для тестов проекта file-compare-v2.

Предоставляет:
- `client` — TestClient FastAPI-приложения (без запуска uvicorn).
- `make_pdf` — фабрика временного валидного PDF-файла с заданным текстом
  через PyMuPDF (не зависит от пользовательских файлов в `input/`).
- `pdf_a` / `pdf_b` — два временных PDF (исходная и измененная версия)
  для тестирования эндпоинта `/api/v1/compare`.
- `pdf_no_text` — PDF без текстового слоя (пустая страница без изображения).
- `make_scanned_pdf` / `make_mixed_pdf` — синтетические сканы и смешанный PDF
  (страница с текстовым слоем + страница без текстового слоя) для OCR-тестов.
- `make_letter_scans` / `letter_case` — пара синтетических сканов письма с
  управляемым OCR-слоем и контролируемыми правками для калибровки качества.
- `live_server` — приложение, поднятое в фоновом потоке на свободном
  локальном порту (один сервер на всю сессию тестов).
- `chromium_browser` — браузер Chromium для Playwright (один на модуль).
- `browser_page` — страница браузера с накопленным списком JS-ошибок
  (свежая страница на каждый тестовый модуль).
- `pdf_files` — пара тестовых PDF для браузерных сценариев.

Браузерный харнесс вынесен сюда, потому что он дословно повторялся в двух
тестовых файлах; общее состояние — сервер — живёт на сессию, а браузер,
страница и список JS-ошибок — на модуль: открытый контекст Playwright
держит в главном потоке работающий event loop asyncio, и на сессионной
области он ломал бы `asyncio.run()` в небраузерных тестах, а список
ошибок не должен попадать из одного модуля в другой.
"""

from __future__ import annotations

import hashlib
import logging
import os
import shutil
import socket
import subprocess
import threading
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import fitz  # PyMuPDF
import pytest
import uvicorn
from fastapi.testclient import TestClient
from playwright.sync_api import Browser, Page, TimeoutError as PlaywrightTimeoutError
from playwright.sync_api import sync_playwright

from main import app

logger = logging.getLogger(__name__)

#: Размер окна браузера в браузерных тестах.
#: 1280x800 — тот размер, при котором измерен обрезанный интерфейс
#: (body.scrollHeight = 865 при высоте окна 800).
BROWSER_VIEWPORT = {"width": 1280, "height": 800}


def _free_port() -> int:
    """Найти свободный TCP-порт для тестового сервера."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _chromium_installed() -> bool:
    """Проверить, установлен ли браузер Chromium для Playwright."""
    try:
        with sync_playwright() as p:
            return Path(p.chromium.executable_path).exists()
    except Exception:  # noqa: BLE001
        return False


@pytest.fixture
def client() -> TestClient:
    """TestClient для FastAPI-приложения."""
    return TestClient(app)


@pytest.fixture(scope="session")
def cyrillic_font() -> str:
    """Найти системный шрифт с поддержкой кириллицы через ``fc-match``.

    Returns:
        Путь к файлу шрифта, пригодного для ``fitz.Page.insert_font``.

    Raises:
        RuntimeError: Если утилита или шрифт недоступны.
    """
    fc_match = shutil.which("fc-match")
    if fc_match is None:
        raise RuntimeError(
            "Не найдена утилита fc-match для выбора кириллического шрифта"
        )
    result = subprocess.run(
        [fc_match, "-f", "%{file}", ":lang=ru"],
        capture_output=True,
        text=True,
        check=True,
    )
    font_path = result.stdout.strip()
    if not Path(font_path).is_file():
        raise RuntimeError(f"Системный шрифт с кириллицей не найден: {font_path}")
    return font_path


def _insert_lines(
    page: fitz.Page,
    lines: list[tuple[float, float, str]],
    font_path: str,
    render_mode: int = 0,
    fontsize: float = 10.0,
) -> None:
    """Вставить строки с кириллицей на страницу PDF.

    Args:
        page: Страница PyMuPDF.
        lines: Строки ``(x, y, текст)`` в пунктах страницы.
        font_path: Путь к шрифту с поддержкой кириллицы.
        render_mode: Режим отрисовки текста (3 — невидимый слой OCR).
        fontsize: Размер шрифта в пунктах.
    """
    page.insert_font(fontname="cyr", fontfile=font_path)
    for x, y, text in lines:
        page.insert_text(
            (x, y), text, fontsize=fontsize, fontname="cyr", render_mode=render_mode
        )


@pytest.fixture
def make_pdf(tmp_path):
    """Фабрика: создать временный PDF-файл с заданным текстом на одной странице.

    Args:
        text: Текст, который будет размещён на странице.
        filename: Имя файла (по умолчанию "test.pdf").
        font_path: Путь к шрифту с кириллицей; None — встроенный шрифт.

    Returns:
        Путь к созданному PDF-файлу.
    """

    def _create(
        text: str = "", filename: str = "test.pdf", font_path: str | None = None
    ) -> str:
        path = tmp_path / filename
        doc = fitz.open()
        page = doc.new_page()
        if text:
            if font_path:
                _insert_lines(page, [(72.0, 72.0, text)], font_path)
            else:
                page.insert_text((72, 72), text, fontsize=12)
        doc.save(str(path))
        doc.close()
        return str(path)

    return _create


def _render_scan_png(text: str) -> tuple[bytes, float, float]:
    """Отрендерить текстовую страницу в PNG для синтетического скана.

    Args:
        text: Текст, который должен быть виден на изображении скана.

    Returns:
        Кортеж (байты PNG, ширина страницы, высота страницы).
    """
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text((72, 100), text, fontsize=18)
    pix = page.get_pixmap(matrix=fitz.Matrix(2.0, 2.0))
    width, height = page.rect.width, page.rect.height
    doc.close()
    return pix.tobytes("png"), width, height


@pytest.fixture
def make_scanned_pdf(tmp_path):
    """Фабрика синтетического скана: изображение с текстом, без текстового слоя.

    Returns:
        Функция ``(text, filename) -> str`` с путём к созданному PDF.
    """

    def _create(
        text: str = "Hello World\nThis is a scanned document.",
        filename: str = "scan.pdf",
    ) -> str:
        png, width, height = _render_scan_png(text)
        path = tmp_path / filename
        doc = fitz.open()
        page = doc.new_page(width=width, height=height)
        page.insert_image(page.rect, stream=png)
        doc.save(str(path))
        doc.close()
        return str(path)

    return _create


@pytest.fixture
def make_mixed_pdf(tmp_path):
    """Фабрика смешанного PDF: страница 1 с текстом, страница 2 без текстового слоя.

    Returns:
        Функция ``(filename) -> str`` с путём к созданному PDF.
    """

    def _create(filename: str = "mixed.pdf") -> str:
        png, width, height = _render_scan_png("Scanned second page.")
        path = tmp_path / filename
        doc = fitz.open()
        page_one = doc.new_page(width=width, height=height)
        page_one.insert_text((72, 100), "Text layer page one.", fontsize=18)
        page_two = doc.new_page(width=width, height=height)
        page_two.insert_image(page_two.rect, stream=png)
        doc.save(str(path))
        doc.close()
        return str(path)

    return _create


def _scan_pdf_from_lines(
    path: Path,
    lines: list[tuple[float, float, str]],
    font_path: str,
    title: str | None = None,
    fontsize: float = 10.0,
) -> str:
    """Создать одностраничный PDF-скан: изображение с текстом, без текстового слоя.

    Args:
        path: Путь к создаваемому PDF.
        lines: Строки ``(x, y, текст)`` в пунктах страницы A4.
        font_path: Путь к шрифту с поддержкой кириллицы.
        title: Метаданные для различения байтов при одинаковой графике.
        fontsize: Размер шрифта в пунктах.

    Returns:
        Путь к созданному PDF-скану.
    """
    doc = fitz.open()
    page = doc.new_page(width=595, height=842)
    _insert_lines(page, lines, font_path, fontsize=fontsize)
    pix = page.get_pixmap(matrix=fitz.Matrix(2.0, 2.0))
    png = pix.tobytes("png")
    doc.close()
    scan = fitz.open()
    scan_page = scan.new_page(width=595, height=842)
    scan_page.insert_image(scan_page.rect, stream=png)
    if title is not None:
        scan.set_metadata({"title": title})
    scan.save(str(path))
    scan.close()
    return str(path)


@pytest.fixture
def make_letter_scans(tmp_path, monkeypatch, cyrillic_font):
    """Фабрика пары синтетических сканов с заданным распознанным слоем.

    Подменяется только внешняя граница ``ocrmypdf.ocr``: она копирует скан и
    добавляет текстовый слой по хешу байтов входного PDF, поэтому сопоставление
    работает и после переименования файлов при загрузке через ``/compare``.

    Returns:
        Функция ``(lines_a, lines_b, name) -> (path_a, path_b)``.
    """
    registry: dict[str, list[tuple[float, float, str]]] = {}

    def _fake_ocr(
        input_file_or_options: Any,
        output_file: Any = None,
        **kwargs: Any,
    ) -> None:
        source = Path(str(input_file_or_options))
        destination = Path(str(output_file))
        shutil.copyfile(source, destination)
        lines = registry[hashlib.sha256(source.read_bytes()).hexdigest()]
        ordered = sorted(lines, key=lambda item: (item[1], item[0]))
        with fitz.open(destination) as doc:
            _insert_lines(doc[0], ordered, cyrillic_font)
            doc.saveIncr()

    monkeypatch.setattr("services.pdf_handler.ocrmypdf.ocr", _fake_ocr)

    def _create(
        lines_a: list[tuple[float, float, str]],
        lines_b: list[tuple[float, float, str]],
        name: str = "letter",
    ) -> tuple[str, str]:
        path_a = _scan_pdf_from_lines(
            tmp_path / f"{name}_a.pdf", lines_a, cyrillic_font
        )
        path_b = _scan_pdf_from_lines(
            tmp_path / f"{name}_b.pdf", lines_b, cyrillic_font
        )
        for path, lines in ((path_a, lines_a), (path_b, lines_b)):
            digest = hashlib.sha256(Path(path).read_bytes()).hexdigest()
            registry[digest] = lines
        return path_a, path_b

    return _create


@pytest.fixture
def make_visual_ocr_pair(tmp_path, monkeypatch, cyrillic_font):
    """Фабрика пары сканов с управляемой графикой и невидимым слоем OCR.

    Позволяет задать разный распознанный текст при визуально одинаковых (или
    намеренно разных) отрендеренных страницах. Мок подменяет только внешнюю
    границу ``ocrmypdf.ocr``; OCR-слой невидим (render_mode=3), как в настоящем
    OCRmyPDF, поэтому не искажает графику при Comparison патчей.

    Returns:
        Функция ``(graphic_a, graphic_b, ocr_a, ocr_b, name, fontsize_b)``,
        возвращающая ``(path_a, path_b)``; ``fontsize_b`` позволяет задать
        небольшую разницу масштаба сканирования между версиями.
    """
    registry: dict[str, list[tuple[float, float, str]]] = {}

    def _fake_ocr(
        input_file_or_options: Any,
        output_file: Any = None,
        **kwargs: Any,
    ) -> None:
        source = Path(str(input_file_or_options))
        destination = Path(str(output_file))
        shutil.copyfile(source, destination)
        lines = registry[hashlib.sha256(source.read_bytes()).hexdigest()]
        ordered = sorted(lines, key=lambda item: (item[1], item[0]))
        with fitz.open(destination) as doc:
            _insert_lines(doc[0], ordered, cyrillic_font, render_mode=3)
            doc.saveIncr()

    monkeypatch.setattr("services.pdf_handler.ocrmypdf.ocr", _fake_ocr)

    def _create(
        graphic_a: list[tuple[float, float, str]],
        graphic_b: list[tuple[float, float, str]] | None,
        ocr_a: list[tuple[float, float, str]],
        ocr_b: list[tuple[float, float, str]],
        name: str = "visual",
        fontsize_b: float = 10.0,
    ) -> tuple[str, str]:
        if graphic_b is None:
            graphic_b = graphic_a
        paths: list[str] = []
        for suffix, graphic, ocr, fontsize in (
            ("a", graphic_a, ocr_a, 10.0),
            ("b", graphic_b, ocr_b, fontsize_b),
        ):
            path = _scan_pdf_from_lines(
                tmp_path / f"{name}_{suffix}.pdf",
                graphic,
                cyrillic_font,
                title=suffix,
                fontsize=fontsize,
            )
            registry[hashlib.sha256(Path(path).read_bytes()).hexdigest()] = ocr
            paths.append(path)
        return paths[0], paths[1]

    return _create


@pytest.fixture
def letter_case():
    """Контролируемый кейс одностраничного письма: шум бланка и пять правок.

    Returns:
        Словарь с ``lines_a``, ``lines_b``, ``garbage`` и ``edits``.
    """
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
    common_head = [
        (72.0, 100.0, "Акционерное общество ВЕКТОР"),
        (72.0, 120.0, "Исх. №ВК-101/2026"),
        (72.0, 160.0, "Раздел первый."),
        (72.0, 320.0, "Сведения направлены адресату."),
        (72.0, 360.0, "Срок рассмотрения установлен."),
    ]
    common_tail = [
        (72.0, 500.0, "Дополнительные сведения приложены."),
        (72.0, 540.0, "Контактный телефон:(495) 000-00-00"),
    ]
    lines_a = [
        *garbage_a,
        *common_head,
        (72.0, 240.0, "Отдел БРИ подтвердил."),
        (72.0, 280.0, "Требования данной системы не соответствуют."),
        *common_tail,
        (72.0, 620.0, "Инженер АСУТП Петров"),
        (72.0, 640.0, "удалено и добавлено"),
        (72.0, 700.0, "Копия: А.П. Примерову"),
        (72.0, 720.0, "Копия: И.И. Ответственный"),
    ]
    lines_b = [
        *garbage_b,
        *common_head,
        (72.0, 240.0, "Отдел БРП подтвердил."),
        (72.0, 335.0, "Перенесено"),
        (72.0, 380.0, "добавлено"),
        *common_tail,
        (72.0, 555.0, "Вставка один"),
        (72.0, 565.0, "Вставка два"),
        (72.0, 575.0, "Вставка три"),
        (72.0, 600.0, "Требования данной системы не соответствуют."),
        (72.0, 700.0, "Копия: И.И. Ответственный"),
        (72.0, 720.0, "Копия: А.П. Примерову"),
        (72.0, 740.0, "(846)"),
        (72.0, 790.0, "Инженер АСУТП Петров"),
    ]
    return {
        "lines_a": lines_a,
        "lines_b": lines_b,
        "garbage": ("\\57/", "NeFBH", "NoFBH", "TnH-or", "#2", "#22"),
        "edits": {
            "insert": "добавлено",
            "before": "БРИ",
            "after": "БРП",
            "moved_phrase": "Требования данной системы не соответствуют.",
            "moved_signature": "Инженер АСУТП Петров",
            "reordered": "Копия: А.П. Примерову",
        },
    }


@pytest.fixture
def normalized_pair():
    """Нормализовать пару сканов и удалить временные OCR-файлы после теста.

    Returns:
        Функция ``(path_a, path_b) -> (norm_a, norm_b)``.
    """
    from services.pdf_handler import normalize_scanned_pdf

    created: list[str] = []

    def _normalize(path_a: str, path_b: str) -> tuple[str, str]:
        norm_a, norm_b = normalize_scanned_pdf(path_a), normalize_scanned_pdf(path_b)
        created.extend(
            norm
            for norm, original in ((norm_a, path_a), (norm_b, path_b))
            if norm != original
        )
        return norm_a, norm_b

    yield _normalize
    for path in created:
        os.remove(path)


@pytest.fixture
def post_compare(client):
    """Отправить два локальных PDF на ``POST /api/v1/compare``.

    Returns:
        Функция ``(path_a, path_b) -> httpx.Response``.
    """

    def _post(path_a: str, path_b: str):
        with open(path_a, "rb") as f_a, open(path_b, "rb") as f_b:
            return client.post(
                "/api/v1/compare",
                files={
                    "file_a": ("a.pdf", f_a, "application/pdf"),
                    "file_b": ("b.pdf", f_b, "application/pdf"),
                },
            )

    return _post


@pytest.fixture
def pdf_a(make_pdf) -> str:
    """Исходная версия PDF (версия А)."""
    return make_pdf("Hello World\nThis is the original document.", "a.pdf")


@pytest.fixture
def pdf_b(make_pdf) -> str:
    """Измененная версия PDF (версия Б) с добавленным абзацем."""
    return make_pdf(
        "Hello World\nThis is the original document.\nAdded paragraph.",
        "b.pdf",
    )


@pytest.fixture
def pdf_no_text(make_pdf) -> str:
    """PDF без текстового слоя (отсканированный документ): страница без текста."""
    return make_pdf("", "no_text.pdf")


@pytest.fixture(scope="session")
def live_server() -> Iterator[str]:
    """Поднять приложение в фоновом потоке и вернуть его базовый URL.

    Сервер живёт на всю сессию тестов: один uvicorn вместо одного на
    каждый тестовый модуль.

    Yields:
        Базовый URL приложения, например ``http://127.0.0.1:34567``.
    """
    port = _free_port()
    server_config = uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="warning"
    )
    server = uvicorn.Server(server_config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.time() + 15
    while not server.started:
        if time.time() > deadline:
            server.should_exit = True
            pytest.skip("Не удалось запустить тестовый сервер uvicorn")
        time.sleep(0.05)

    yield f"http://127.0.0.1:{port}"

    server.should_exit = True
    thread.join(timeout=5)


@pytest.fixture(scope="module")
def chromium_browser() -> Iterator[Browser]:
    """Браузер Chromium для браузерных тестов.

    Область видимости — модуль, а не сессия: открытый контекст
    ``sync_playwright()`` держит в главном потоке работающий event loop
    asyncio, и на сессионной области он ломал бы ``asyncio.run()`` в
    небраузерных тестах (проверено: ``RuntimeError: asyncio.run() cannot be
    called from a running event loop``). Контекст закрывается вместе с
    модулем — работающего цикла в главном потоке не остаётся.

    При отсутствии Chromium тесты пропускаются, а не падают.

    Yields:
        Запущенный браузер Chromium.
    """
    if not _chromium_installed():
        pytest.skip("Требуется браузер Playwright: playwright install chromium")
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        yield browser
        browser.close()


@pytest.fixture(scope="module")
def browser_page(
    chromium_browser: Browser, live_server: str
) -> Iterator[tuple[Page, list[dict]]]:
    """Открыть страницу приложения и собирать ошибки JavaScript.

    Страница и список ошибок — на уровне модуля: ошибки, накопленные в
    одном тестовом модуле, не должны попадать в проверки другого.

    Yields:
        Кортеж (страница браузера, список ошибок JavaScript).
    """
    js_errors: list[dict] = []
    page = chromium_browser.new_page(viewport=BROWSER_VIEWPORT)

    def on_page_error(exc) -> None:
        js_errors.append({"message": str(exc), "stack": getattr(exc, "stack", None)})

    def on_console(msg) -> None:
        if msg.type == "error":
            js_errors.append({"message": msg.text, "stack": None})

    page.on("pageerror", on_page_error)
    page.on("console", on_console)

    url = f"{live_server}/static/index.html"
    try:
        page.goto(url, wait_until="load", timeout=45000)
    except PlaywrightTimeoutError:
        # Внешние CDN (Tailwind/pdf.js/шрифты) могут отвечать медленно:
        # продолжаем после готовности DOM, не прерывая модуль ошибкой setup.
        logger.debug("Таймаут ожидания CDN при загрузке %s", url, exc_info=True)
        page.goto(url, wait_until="domcontentloaded", timeout=45000)
    page.wait_for_timeout(2000)

    yield page, js_errors

    page.close()


@pytest.fixture(scope="module")
def pdf_files(tmp_path_factory) -> list[str]:
    """Создать пару тестовых PDF-файлов для браузерных сценариев.

    Вторая версия отличается от первой: один абзац удалён, другой добавлен —
    так diff содержит и операцию DELETE, и операцию INSERT.

    Returns:
        Список из двух путей: исходная версия и изменённая.
    """
    tmp_dir = tmp_path_factory.mktemp("browser_pdfs")
    paths = []
    for name, lines in (
        (
            "a.pdf",
            [
                "Original document content.",
                "Second paragraph of the original document.",
                "Third paragraph of the original document.",
            ],
        ),
        (
            "b.pdf",
            [
                "Original document content.",
                "Third paragraph of the original document.",
                "Added paragraph of the new version.",
            ],
        ),
    ):
        path = tmp_dir / name
        doc = fitz.open()
        page = doc.new_page()
        for index, line in enumerate(lines):
            page.insert_text((72, 72 + index * 20), line, fontsize=12)
        doc.save(str(path))
        doc.close()
        paths.append(str(path))
    return paths
