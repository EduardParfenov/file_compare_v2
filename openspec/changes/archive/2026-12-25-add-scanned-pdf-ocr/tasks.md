## 1. Красные тесты (до реализации)

> Все тесты используют только синтетические PDF из `tmp_path` через `make_pdf`/`make_scanned_pdf`/`make_mixed_pdf`/`fitz`; чтение `input/` и `.env` запрещено. Подробная матрица «пункт плана → вход → проверяем → ожидаемый результат» — в `tests/OCR_TEST_MATRIX.md`.

- [x] 1.1 Фабрики синтетического «скана» в `tests/conftest.py`: `_render_scan_png`, `make_scanned_pdf`, `make_mixed_pdf`. **Вход:** текст для рендера. **Проверяем:** страница содержит PNG с текстом, `page.get_text("text").strip() == ""`, размер страницы сохранён. **Ожидаемый результат:** валидный PDF без текстового слоя, но с визуальным содержимым (не пустой белый лист).
- [x] 1.2 Unit-тест `tests/test_scanned_pdf_ocr.py::test_scanned_pdf_extract_text_and_coords` (красный до реализации → зелёный). **Вход:** синтетический скан + мок `ocrmypdf.ocr`, добавляющий текстовый слой. **Проверяем:** вызов OCR с `pages="1"`, `language="rus+eng"`; результат `extract_text_and_coords(normalize_scanned_pdf(...))`. **Ожидаемый результат:** непустые `full_text`, `words`, `units`; `page_count == 1`; все bbox в границах страницы.
- [x] 1.3 Unit-тест `...::test_mixed_pdf_ocr_only_for_pages_without_text_layer` (красный до реализации → зелёный). **Вход:** смешанный PDF (страница 1 с текстовым слоем, страница 2 без текстового слоя), мок OCR. **Проверяем:** аргумент `pages` вызова OCR и неизменность текста/слов страницы 1. **Ожидаемый результат:** `pages == [2]`, `language == "rus+eng"`, `page_count == 2`, текст и слова страницы 1 совпадают с исходными, на странице 2 текст распознан.
- [x] 1.4 Интеграционный тест `...::test_compare_two_scanned_pdfs` (красный до реализации → зелёный). **Вход:** два синтетических скана с отличающимся текстом, POST `/api/v1/compare`. **Проверяем:** статус, набор ключей ответа, панели, `summary`, `meta`, границы координат, число вызовов OCR. **Ожидаемый результат:** HTTP 200, без новых ключей в контракте, непустые панели и `summary`, `page_count_a/b == 1`, координаты в границах страниц, OCR вызван для каждого файла.
- [x] 1.5 Negative-тесты `...::test_compare_ocr_failure_returns_clear_error` и `...::test_compare_empty_ocr_result_returns_error_with_page_number` (КРАСНЫЕ). **Вход:** сканы + мок OCR с `RuntimeError("tesseract failed: /tmp/opencode/secret_dir/...")` либо мок без добавления текста. **Проверяем:** статус, текст `detail`, отсутствие панелей. **Ожидаемый результат:** HTTP 400, понятное сообщение с указанием страницы 1, без `/tmp`, `secret_dir`, `tesseract`, без ложных совпадений.
- [x] 1.6 Обновлённый `tests/test_pdf_handler.py::test_pdf_no_text_raises_error` и `...::test_pdf_no_text_without_image_still_raises` (КРАСНЫЕ). **Вход:** `pdf_no_text` (пустая страница без изображения) + мок недоступного/пустого OCR. **Проверяем:** поведение при сбое и при доступном OCR с пустым результатом. **Ожидаемый результат:** `PdfHandlerError` в обоих случаях; успешное распознавание скана с изображением проверяется отдельно (п. 1.2, 1.4, 3.5).
- [x] 1.7 Тест `...::test_temp_files_removed_after_compare_and_on_ocr_failure` (красный до реализации → зелёный). **Вход:** сканы на `/api/v1/compare`, перехват `main._save_upload_to_tmp` и `output_file` мока OCR при успехе и при сбое. **Проверяем:** существование всех созданных путей после ответа. **Ожидаемый результат:** удалены исходные temp-файлы и временный OCR-PDF в обоих сценариях.
- [x] 1.8 Дополнительные тесты контракта: `...::test_compare_runs_ocr_in_threadpool` (`asyncio.to_thread`, решение 5), `...::test_ocr_languages_default` (`OCR_LANGUAGES="rus+eng"` и `.env.example`), `...::test_real_ocr_recognizes_synthetic_scan` (настоящий OCRmyPDF + Tesseract) — были красными до реализации, теперь зелёные. Playwright-тест на сканах не добавляется: статика и рендер визуальных страниц не меняются.

### Факт красного прогона (2026-12-24, с установленным OCR-стеком)

`pytest -q` при установленных `ocrmypdf 17.16.0` и `tesseract 5.5.0 (rus+eng)`: **11 failed, 171 passed, 4 warnings**, без `skipped`/`error`. Красные — только 10 тестов из `tests/test_scanned_pdf_ocr.py` и обновлённый `tests/test_pdf_handler.py::test_pdf_no_text_raises_error`; остальные 171 тест проекта остались зелёными. `ruff check` / `ruff format --check` для изменённых файлов — чисто.

При установке выявлена ошибка в первом варианте тестов: `ocrmypdf.ocr` принимает первые два аргумента позиционно и `pages` строкой (`"1"`, `"2"`), а не списком. Мок и ожидания исправлены; реальным вызовом подтверждено распознавание синтетического скана (`Hello World ...`, 7 слов, bbox в границах страницы).

## 2. Реализация

- [x] 2.1 В `services/pdf_handler.py` добавить `normalize_scanned_pdf(pdf_path: str) -> str` и импорт `import ocrmypdf`: определение страниц без текстового слоя (`page.get_text("text").strip() == ""`), нормализация через `ocrmypdf.ocr(input_path, output_path, pages="номера через запятую", language=settings.OCR_LANGUAGES, optimize=0)` (проверено на ocrmypdf 17.16.0: первые два аргумента позиционные, `pages` — строка) и обёртка ошибок в `PdfHandlerError` с понятным текстом и номером страницы без внутренних путей. Если страниц без текстового слоя нет — OCR не запускать.
- [x] 2.2 В `main.py::compare()` перед `extract_text_and_coords()` вызывать `normalize_scanned_pdf` через `asyncio.to_thread` для каждого файла; добавить сконвертированный temp-путь в `tmp_paths` для удаления в `finally`. Контракт ответа и обработку `PdfHandlerError` → HTTP 400 сохранить.
- [x] 2.3 В `config.py` добавить `OCR_LANGUAGES` с дефолтом `"rus+eng"`; в `.env.example` — публичную строку `OCR_LANGUAGES=rus+eng`. Секреты и жёстко заданные пути не добавлять.
- [x] 2.4 В `requirements.txt` добавить `ocrmypdf`; в `.github/workflows/ci.yml` в job `pytest` минимально установить системные `tesseract-ocr`, `tesseract-ocr-rus`, `tesseract-ocr-eng`. Больше `ci.yml` не трогать.
- [x] 2.5 Не изменять статику (`static/index.html`, `static/app.js`, `static/styles.css`), JS-тесты, контракт `/compare`, P0.4, per-page масштаб, геометрию AI-панели, `/api/v1/analyze`, `/api/v1/ai-report-page`, цвета, Split Diff, DOCX и другие форматы, архивные OpenSpec-артефакты.
- [x] 2.6 Актуализировать `deploy.md` по факту реализации (подтвердить системные apt-пакеты tesseract, `ocrmypdf` в `requirements.txt`, `OCR_LANGUAGES` в `.env.example` и шаг проверки `/api/v1/health`); сохранить правило обновления документа при смене зависимостей и переходе на Docker. Каркас документа создан на этапе красных тестов.

## 3. Локальные проверки перед PR

- [x] 3.1 `pytest -q` — **182 passed, 4 warnings**, без `skipped`/`error` (с установленным `ocrmypdf 17.16.0` и `tesseract 5.5.0 rus+eng`).
- [x] 3.2 `npm test` — **49 passed** (10 файлов), строго зелёный; статика и JS-тесты не менялись.
- [x] 3.3 `ruff check .` — All checks passed; `ruff format --check .` — 33 files already formatted.
- [x] 3.4 `openspec validate add-scanned-pdf-ocr --strict` — valid; `openspec validate --specs --strict` — 5 passed, 0 failed.
- [x] 3.5 Ручная проверка: `uvicorn main:app --host 127.0.0.1 --port 18991` стартует, `GET /api/v1/health` возвращает `{"status":"ok","vllm_model":"qwen3-vl-8b","vllm_configured":true}` без адреса эндпоинта; сравнение двух синтетических сканов закрыто интеграционным тестом `test_compare_two_scanned_pdfs` без правки фронтенда.

## 4. Приёмка и архивация (по `AGENTS.md` §10)

- [x] 4.1 Создана ветка `feature/add-scanned-pdf-ocr` от `main`, коммит `611f44f`, выполнен push и открыт PR #28 в `main`. Прямой push в `main` не выполнялся.
- [x] 4.2 CI зелёный, приёмка подтверждена фактами GitHub (PR #28, run `51744057006`); задачи закрыты и change заархивирован в том же PR до слияния. Рабочая ветка будет удалена после мержа.

## Факт приёмки (2026-12-25)

- **Pull request:** #28 — https://github.com/EduardParfenov/file_compare_v2/pull/28 (head `feature/add-scanned-pdf-ocr`, base `main`), коммит `611f44f`.
- **Прогон проверки:** GitHub Actions run `51744057006` — job `pytest` — SUCCESS (4 мин 49 с) https://github.com/EduardParfenov/file_compare_v2/actions/runs/51744057006/job/159961459609; job `js-tests` — SUCCESS (20 с) https://github.com/EduardParfenov/file_compare_v2/actions/runs/51744057006/job/159961460039.
- **Локальные проверки перед пушем:** `pytest -q` — 182 passed, 4 warnings; `npm test` — 49 passed; `ruff check .`, `ruff format --check .` — чисто; `openspec validate add-scanned-pdf-ocr --strict` — valid; `openspec validate --specs --strict` — 5 passed, 0 failed.
- **Порядок:** задачи закрыты и change заархивирован в PR #28 до слияния, канонический порядок `AGENTS.md` §10 соблюдён; прямой push в `main` не выполнялся.
