## 0. Матрица «вход → проверяем → ожидаемый результат»

> Все тесты — честные, на синтетических PDF из `tmp_path` через `fitz` +
> `cyrillic_font`, `extract_text_and_coords`, `post_compare` и прямые тесты
> `align_units`.
> `input/` и `.env` не читаются без отдельного явного разрешения на конкретный
> файл; содержимое `input/` никогда не копируется в `tests/`, `openspec/`,
> документацию или ответ. Критерии K1–K5 и базовые замеры —
> `tests/OCR_QUALITY_MATRIX.md`.

| Пункт | Вход | Проверяем | Ожидаемый результат |
| --- | --- | --- | --- |
| 0.1 | Прямой вызов `align_units`: уникальная строка с равным `text_hash` (счётчики 1:1), разнесённая `get_opcodes()` по разным опкодам (`insert`/`delete` или `replace`), при том же текстовом окружении | Операция для этой пары, `source_unit_id`/`target_unit_id`, якоря `EQUAL` | `EQUAL` в обеих панелях; нет ложных `DELETE`/`INSERT`; `EQUAL`-якорь сохранён |
| 0.2 | Прямой вызов `align_units`: та же уникальная идентичная строка при смене контекста (другие соседи, другая страница, та же зона) | Операция для пары, блоки `MOVED` в обеих панелях | `MOVED` (жёлтая подсветка, линия A→B), а не `DELETE`/`INSERT`; `moved_chars` согласован |
| 0.3 | Прямой вызов `align_units`: дубли (счётчики > 1 в обеих версиях) внутри многопозиционной замены | Операции для дублей | `MOVED` не ставятся; при совпавших счётчиках и неизменном порядке дубли остаются `EQUAL`, при неоднозначном сопоставлении — `DELETE` в A и `INSERT` в B |
| 0.4 | Прямой вызов `align_units`: непарные обрывки внутри `replace` без counterpart с равным хешем | Операции для обрывков | `DELETE` в A и `INSERT` в B сохраняются; принудительного слияния в `EQUAL`/`MOVED` нет |
| 0.5 | Прямой вызов `align_units`: остаток `replace` с настоящей правкой (замена буквы, вставка) после выделения уникальных пар | `MODIFIED` / `DELETE` / `INSERT` для остатка | Реальная правка не скрыта, границы и char-индексы согласованы |
| 0.6 | Прямой вызов `align_units`: уникальная строка внутри `replace` с `context_before_hashes`/`context_after_hashes` из исходного потока до подавления шума | Решение `MOVED` по исходному контексту | Защита P0+P1 не сломана: `MOVED` и `moved_chars` совпадают с расчётом до подавления шума |
| 0.7 | Два синтетических PDF с текстовым слоем из `tmp_path`, в которых идентичная уникальная строка разнесена опкодами многопозиционной замены | `POST /api/v1/compare`: панели, `op`, `summary`, контракт, `align_units` | Ложные красная/зелёная подсветки исчезли; `summary` согласован с видимыми операциями; схема ответа неизменна |
| 0.8 | Синтетический набор K1–K5 из `tests/OCR_QUALITY_MATRIX.md` | Метрики K1, K3, K4, K5 (K2 покрыт регрессионными тестами пяти правок в `improve-scanned-ocr-quality`), `pytest -q`, `npm test` | Метрики в пределах порогов; тесты зелёные, без `skipped`/`error` |
| 0.9 | `input/скан_1.pdf` и `input/скан_2.pdf` — **только при отдельном явном разрешении на каждый конкретный файл**, замер вне репозитория | Агрегированные счётчики `DELETE`/`INSERT`, `MOVED`, `moved_chars`, пять реальных правок | Число ложных `DELETE`/`INSERT` снижается; `MOVED` = 2 / `moved_chars` = 54; 5/5 реальных правок; в репозиторий и ответ — только агрегаты |

## 1. Красные тесты (до реализации)

- [x] 1.1 Тест `tests/test_alignment_replace_pairs.py::test_unique_identical_unit_in_replace_is_equal` (красный → зелёный). **Вход:** прямой `align_units`, п. 0.1. **Проверяем:** операцию и якорь `EQUAL`. **Ожидаемый результат:** таблица п. 0.1.
- [x] 1.2 Тест `...::test_unique_identical_unit_in_replace_is_moved` (красный → зелёный). **Вход:** п. 0.2. **Проверяем:** `MOVED` в обеих панелях, `moved_chars`. **Ожидаемый результат:** таблица п. 0.2.
- [x] 1.3 Тест `...::test_duplicate_hashes_in_replace_stay_delete_insert` (красный → зелёный). **Вход:** п. 0.3. **Проверяем:** отсутствие `MOVED` для дублей, сохранение уникальной пары. **Ожидаемый результат:** таблица п. 0.3.
- [x] 1.4 Тест `...::test_unpaired_fragments_in_replace_are_not_suppressed` (красный → зелёный). **Вход:** п. 0.4. **Проверяем:** `DELETE`/`INSERT` для непарных обрывков. **Ожидаемый результат:** таблица п. 0.4.
- [x] 1.5 Тест `...::test_real_edit_in_replace_remains_visible` (красный → зелёный). **Вход:** п. 0.5. **Проверяем:** `MODIFIED` / `DELETE` / `INSERT` для остатка. **Ожидаемый результат:** таблица п. 0.5.
- [x] 1.6 Тест `...::test_original_context_protects_moved_inside_replace` (красный → зелёный). **Вход:** п. 0.6. **Проверяем:** `MOVED` с исходным контекстом после подавления шума. **Ожидаемый результат:** таблица п. 0.6; регрессий `tests/test_symmetric_ocr_noise.py` нет.
- [x] 1.7 Тест `tests/test_alignment_replace_pairs_pdf.py::test_identical_line_in_replace_not_highlighted_via_compare` (красный → зелёный). **Вход:** два синтетических PDF из `tmp_path` (`fitz`), п. 0.7. **Проверяем:** ответ `/api/v1/compare`, `summary`, схемы панелей, `align_units`. **Ожидаемый результат:** таблица п. 0.7.
- [x] 1.8 Калибровочный тест `tests/test_alignment_replace_pairs_pdf.py::test_calibration_k1_k5_on_synthetic_replace_pair` + факт красного прогона (ниже). **Вход:** п. 0.8. **Проверяем:** K1, K3, K4, K5 и полный `pytest -q`. **Ожидаемый результат:** таблица п. 0.8, без `skipped`/`error`.

### Факт красного прогона (2026-12-28)

`pytest -q`: **8 failed, 199 passed, 4 warnings**, без `skipped`/`error`. Упали ровно 8 новых тестов:
`tests/test_alignment_replace_pairs.py` (1.1–1.6) и
`tests/test_alignment_replace_pairs_pdf.py` (1.7, калибровка K1–K5);
в каждом пара уникальных идентичных юнитов (`1:1`) даёт
`['DELETE', 'INSERT']` вместо `['EQUAL']` или `['MOVED']`. Все 199 прежних
тестов зелёные. `ruff check .` и `ruff format --check .` — чисто (40 файлов).
`input/` и `.env` не читались; входы — только синтетические PDF из `tmp_path`
через `cyrillic_font` и `fitz`.

## 2. Реализация

- [x] 2.1 В `services/alignment.py::align_units` **до** цикла по `SequenceMatcher.get_opcodes()` сопоставить однозначные пары с равным `text_hash` и счётчиками `1:1` во всём документе через `_same_hash_item` по D2; поместить их индексы в `used_a`/`used_b`.
- [x] 2.2 В цикле по опкодам обрабатывать только неиспользованные индексы (`equal` → `_same_hash_item`, `replace` → `_replace_items`) в порядке возрастания, сохранив `_leftover_moves` и финальный проход `DELETE`/`INSERT` без изменений (D2, D3).
- [x] 2.3 Сохранить `_same_context` и исходный контекст `context_before_hashes`/`context_after_hashes`, правила `MOVED` и дублей, семантику операций, цвета, якори, `summary`, контракт `/api/v1/compare`, P0.4, per-page масштаб, геометрию AI-панели, ИИ-роуты, статику, JS-тесты, DOCX и другие форматы. Не подключать VL-проверку (P3), не добавлять зависимости, не трогать `config.py`, `.env.example`, `ci.yml` и архивные OpenSpec-артефакты.
- [x] 2.4 Соблюсти `AGENTS.md` §5: типизация всех публичных функций, `from __future__ import annotations`, Google-docstrings, ≤40 строк на функцию, ≤4 уровня вложенности, ≤5 аргументов; `ruff check .` и `ruff format --check .` чистые.

## 3. Калибровка

- [x] 3.1 Снять базовые метрики K1–K5 на синтетике до правки кода и повторить после реализации (п. 0.8); сверить с `tests/OCR_QUALITY_MATRIX.md`.
- [ ] 3.2 При отдельном явном разрешении на `input/скан_1.pdf` и `input/скан_2.pdf` выполнить агрегированный замер вне репозитория (п. 0.9), без чтения `.env`, без копирования файлов и фрагментов текста в репозиторий и ответ.
- [ ] 3.3 Подтвердить снижение ложных `DELETE`/`INSERT`, сохранение `MOVED` (2 / 54 символа) и пять известных реальных правок на двух реальных сканах; при нарушении любого порога откатить решение и пересмотреть D2.
- [x] 3.4 Добавить в `tests/OCR_QUALITY_MATRIX.md` датированное уточнение о снятии ограничения P2 на синтетике с фактическими счётчиками. Архивный `openspec/changes/archive/2026-12-28-improve-scanned-ocr-quality/design.md` **не изменён** (правило неизменяемости архивных артефактов).

## 4. Локальные проверки перед PR

- [x] 4.1 `pytest -q` — зелёный, без `skipped`/`error`.
- [x] 4.2 `npm test` — строго зелёный; статика и JS-тесты не менялись.
- [x] 4.3 `ruff check .` и `ruff format --check .` — чисто.
- [x] 4.4 `openspec validate fix-alignment-identical-replace-pairs --strict` — valid; `openspec validate --specs --strict` — зелёный.
- [x] 4.5 Ручная проверка: `uvicorn main:app` стартует, `/api/v1/health` возвращает `status: "ok"`, `vllm_model` и `vllm_configured` без адреса эндпоинта; `POST /api/v1/compare` сохраняет контракт.

### Факт зелёного прогона после реализации (2026-12-28)

- `pytest -q` — **207 passed, 4 warnings**, без `skipped`/`error` (8 новых
  тестов зелёные, 199 прежних без регрессий). Первый полный прогон после
  правки дал 3 флаковых падения браузерных тестов из-за
  `net::ERR_TIMED_OUT` при загрузке внешнего CDN; модуль
  `tests/test_frontend_ui_layout.py` отдельно — 6 passed, повторный полный
  прогон — 207 passed.
- `npm test` — 49 passed; `ruff check .` и `ruff format --check .` — чисто
  (40 файлов); все функции `services/alignment.py` укладываются в лимиты
  §5 (≤40 строк, ≤4 уровня вложенности, ≤5 аргументов).
- `openspec validate fix-alignment-identical-replace-pairs --strict` — valid;
  `openspec validate --specs --strict` — 5 passed, 0 failed.
- `uvicorn main:app`: `GET /api/v1/health` → `200`
  `{"status":"ok","vllm_model":"qwen3-vl-8b","vllm_configured":true}` без
  адреса эндпоинта; `POST /api/v1/compare` на синтетических PDF → `200` с
  исходной схемой ответа.
- Задачи 3.2/3.3 (реальные сканы) остаются открытыми: разрешение на
  конкретные файлы `input/` не выдавалось, `input/` и `.env` не читались.

## 5. Приёмка и архивация (по `AGENTS.md` §10)

- [x] 5.1 Отдельная ветка `feature/fix-alignment-identical-replace-pairs` от `main`, коммит `2d73738` и push в `origin` выполнены с явного разрешения пользователя; прямой push в `main` не выполнялся.
- [x] 5.2 PR #30 в `main` создан с явного разрешения; CI зелёный, факт приёмки зафиксирован ниже (ID PR + ссылки на прогон проверки).
- [x] 5.3 Задачи приёмки закрыты и change переносится в архив **в том же PR #30 до слияния**; слияние на GitHub и удаление рабочей ветки выполняются отдельно после подтверждения приёмки.

## Факт приёмки (2026-12-28)

- **Pull request:** #30 — https://github.com/EduardParfenov/file_compare_v2/pull/30 (head `feature/fix-alignment-identical-replace-pairs`, base `main`), коммит `2d73738`.
- **Прогон проверки:** GitHub Actions run `52283684673` — job `pytest` — SUCCESS (4 мин 35 с) https://github.com/EduardParfenov/file_compare_v2/actions/runs/52283684673/job/161689822866; job `js-tests` — SUCCESS (13 с) https://github.com/EduardParfenov/file_compare_v2/actions/runs/52283684673/job/161689821790.
- **Локальные проверки перед пушем:** `pytest -q` — 207 passed, 4 warnings; `npm test` — 49 passed; `ruff check .` и `ruff format --check .` — чисто; `openspec validate fix-alignment-identical-replace-pairs --strict` — valid; `openspec validate --specs --strict` — 5 passed, 0 failed.
- **Порядок:** задачи приёмки закрыты и change заархивирован в PR #30 до слияния, канонический порядок `AGENTS.md` §10 соблюдён; прямой push в `main` не выполнялся.
