# Развёртывание на сервере

Живой документ: **источник истины по установке, конфигурации и запуску приложения на сервере**.
Обновляется при любом изменении зависимостей, настроек, способа запуска или переходе
на Docker/Nginx. Ссылка на этот файл фиксируется в `design.md` change'ов, затрагивающих
окружение; архивные артефакты при этом не переписываются.

Текущее состояние: автоматический OCR принят в `main` (change
`add-scanned-pdf-ocr`, PR #28) и дополнен безопасной предобработкой,
фильтрацией графического OCR-шума и строгой зоной для коротких документов
(change `improve-scanned-ocr-quality`).

## 1. Требования к серверу

- Python 3.11 и `python3-venv`.
- **Системные пакеты OCR (обязательно, вне `.venv`):**
  `tesseract-ocr`, `tesseract-ocr-rus`, `tesseract-ocr-eng`.
  Дополнительные утилиты (`unpaper`, `qpdf`, `pngquant`, `jbig2`) **не требуются**.

Установка и проверка на сервере:

```bash
sudo apt-get update
sudo apt-get install -y tesseract-ocr tesseract-ocr-rus tesseract-ocr-eng

# Проверка после установки:
which tesseract            # /usr/bin/tesseract
tesseract --list-langs     # в списке должны быть eng, osd, rus
dpkg -l tesseract-ocr tesseract-ocr-rus tesseract-ocr-eng  # статус "ii" у всех трёх
```

При стандартной установке через apt дополнительные переменные окружения
(`PATH`, `LD_LIBRARY_PATH`, `TESSDATA_PREFIX`) настраивать **не нужно**:
`ocrmypdf` находит `/usr/bin/tesseract` в `PATH`, а языковые файлы лежат
в `/usr/share/tesseract-ocr/5/tessdata/`.

Подтверждено на рабочей машине (2026-12-25): `/usr/bin/tesseract`, языки
`eng`, `osd`, `rus`, пакеты в статусе `ii`; `.venv/bin/pytest -q tests/test_scanned_pdf_ocr.py`
без всяких `export` — 10 passed, включая `test_real_ocr_recognizes_synthetic_scan`.

**Почему это нельзя поставить через `pip` в `.venv`:** `tesseract` — нативный
исполняемый файл C/C++ с библиотеками `libtesseract5`, `libleptonica6` и файлами
языковых моделей (`tessdata`). `ocrmypdf` в `.venv` — лишь Python-обёртка, которая
вызывает системный `tesseract` из `PATH` как подпроцесс. Поэтому системные пакеты
**не прописываются в `requirements.txt`** и устанавливаются отдельно на сервере
(аналогично — в CI, job `pytest` в `.github/workflows/ci.yml`).

Проверено на `ocrmypdf==17.16.0` + `tesseract 5.5.0`: вызов
`ocrmypdf.ocr(input_path, output_path, pages="1,2", language="rus+eng",
optimize=0, oversample=300, tesseract_pagesegmode=3, rotate_pages=False,
deskew=False, clean=False)` (первые два аргумента позиционные, `pages` —
строка 1-based номеров через запятую).

- `oversample=300` поднимает порог растризации до 300 DPI, не меняя масштаб
  и координаты исходной страницы (в отличие от `image_dpi`).
- `tesseract_pagesegmode=3` сохраняет смешанную вёрстку «бланк + тело».
- `rotate_pages`, `deskew` и `clean` отключены: поворот/дескью подменяют
  изображение страницы и расходят координаты с оригиналом, который рендерит
  фронтенд; `clean` к тому же требует отсутствующего системного `unpaper`.
- `tessedit_char_whitelist` не задаётся (слишком широк для `rus+eng` и
  подавляет легитимные символы).

При `optimize=0` и отключённых `deskew`/`clean` дополнительные системные
утилиты не требуются; если настройки OCR изменятся, requirement
перепроверяется и этот раздел обновляется.

### Что будет при отсутствии системного tesseract

PDF с текстовым слоем продолжают сравниваться без OCR. Загрузка скана без текстового
слоя завершается понятной ошибкой `PdfHandlerError` → HTTP 400 (с указанием номера
страницы), а не тихим пустым результатом и не ложными совпадениями.

## 2. Python-зависимости и `.venv`

Все Python-зависимости ставятся только в локальное виртуальное окружение `.venv/`
в корне проекта (изоляция окружения по `AGENTS.md` §12 и спецификации):

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

В `requirements.txt` из OCR-стека добавлен **только `ocrmypdf`**.
Dev-зависимости (`pytest`, `playwright`, `ruff`) — в `requirements-dev.txt`,
который подключает `requirements.txt` через `-r`.

## 3. Конфигурация

Публичный шаблон — `.env.example`; реальный `.env` создаётся на сервере,
не коммитится и не читается агентом без отдельного разрешения.

| Переменная | Дефолт | Назначение |
| --- | --- | --- |
| `VLLM_API_URL` | `http://localhost:8000/v1` | OpenAI-совместимый эндпоинт vLLM |
| `VLLM_MODEL_NAME` | `qwen3-vl-8b` | Имя мультимодальной модели |
| `VLLM_API_KEY` | пусто | Ключ доступа к vLLM (секрет, только в `.env`) |
| `FASTAPI_HOST` / `FASTAPI_PORT` | `0.0.0.0` / `8000` | Параметры запуска |
| `CORS_ORIGINS` | `*` | Разрешённые источники CORS |
| `OCR_LANGUAGES` | `rus+eng` | Языки OCR для страниц без текстового слоя |

Приоритет конфигурации: встроенные дефолты < переменные окружения оболочки < `.env`. Секреты и внутренние URL в ответах API
и логах не раскрываются (`/api/v1/health` возвращает только `vllm_configured`).

## 4. Запуск и проверка

```bash
.venv/bin/uvicorn main:app --host 0.0.0.0 --port 8000
curl http://127.0.0.1:8000/api/v1/health
# ожидается: {"status": "ok", "vllm_model": "...", "vllm_configured": ...}
```

Каталог статики определяется от `__file__` (`STATIC_DIR`), поэтому запуск не зависит
от текущего рабочего каталога. За реверс-прокси используются относительные AJAX-пути
`/api/v1/...`; SSE-ответы сопровождаются `Cache-Control: no-cache` и
`X-Accel-Buffering: no`.

## 5. CI

`.github/workflows/ci.yml` (job `pytest`) устанавливает системные tesseract и языки
минимальной командой apt перед прогоном `pytest -q`. В change'е
`improve-scanned-ocr-quality` новых системных утилит не потребовалось, поэтому
`ci.yml` не изменялся. При добавлении системной зависимости обновлять **и этот
файл, и ci.yml** (только с отдельного разрешения).

## 6. При переходе на Docker (пока вне объёма)

Dockerfile/docker-compose добавляются отдельным решением. При появлении контейнера:

- в образе приложения установить `apt-get install --no-install-recommends tesseract-ocr tesseract-ocr-rus tesseract-ocr-eng` и удалить списки apt в том же слое (на машине/в образе с vLLM эти пакеты не нужны);
- по-прежнему ставить `ocrmypdf` из `requirements.txt` в `.venv`;
- обновить этот документ и соответствующий CI-пайплайн.

## 7. Когда обновлять этот файл

- Добавление/замена системной зависимости (в том числе переход на Docker).
- Изменение OCR-стека, языков `OCR_LANGUAGES` или настроек `ocrmypdf`.
- Изменение `requirements.txt`, `config.py`, `.env.example` или схемы запуска.
- Появление Nginx/реверс-прокси с новыми требованиями к окружению.
