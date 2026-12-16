## 1. Воспроизведение дефекта тестами (красный прогон)

- [x] 1.1 Обновить `tests/test_semantic_details.py::test_zone_lines_carry_ops`. Вход: `POST /api/v1/compare` с одностраничными PDF, колонтитулы `Foot A` / `Foot B`. Ожидаемый результат: `coords_left ⊆ {EQUAL, DELETE}` и есть `DELETE`, `coords_right ⊆ {EQUAL, INSERT}` и есть `INSERT`. Проверка: тест падает на текущем коде, потому что `coords_right` содержит `DELETE`.
- [x] 1.2 Добавить регрессионные тесты в `tests/test_zone_footer_op_per_panel.py` (`test_zone_ops_via_api`, `test_zone_ops_direct`, `test_zone_page_number_change_ops`) на синтетических PDF из `tmp_path` через `fitz`, без `input/`. Вход: 4 страницы; основная пара — в A `Head_v3.docx` / `Report_v3.docx` / `2`, в B `Head_v4` / `Report_v4` / `2`; пара для номера — `2` → `3` при неизменных остальных строках. Ожидаемый результат на каждой странице: header `DELETE` в A / `INSERT` в B; footer `["DELETE", "EQUAL"]` / `["INSERT", "EQUAL"]`; для смены номера `["EQUAL", "DELETE"]` / `["EQUAL", "INSERT"]` при `EQUAL` в header. Проверка: все тесты падают до исправления — в B `DELETE`, включая неизменённую строку.
- [x] 1.3 Добавить браузерные тесты полной цепочки `test_zone_boxes_have_op_colors` и `test_zone_page_number_box_colors` (вместо jsdom-теста с фиксированным payload: тот проверял бы уже корректный маппинг `op → цвет` и был бы зелёным, не воспроизводя дефект). Вход: обе пары PDF через интерфейс, чтение `getComputedStyle(...).backgroundColor` у `.diff-line[data-stream="header"]` и `[data-stream="footer"]`. Ожидаемый результат: по одному боксу на страницу в каждой зоне и панели, красному в A (`rgba(239, 68, 68, 0.3)`) и зелёному в B (`rgba(34, 197, 94, 0.3)`); в паре со сменой номера верхняя зона боксов не имеет. Проверка: тесты падают на текущем коде — бокс B красный, а число боксов расходится с ожидаемым.

### Факт красного прогона (2026-12-16)

- `pytest -q tests/test_semantic_details.py::test_zone_lines_carry_ops tests/test_zone_footer_op_per_panel.py` — **6 failed in 11.96s**, без `skipped` и `error`.
- Состав: тест 1.1, три теста 1.2 и два браузерных теста 1.3 — все красные.
- Причина падений: `op` в `coords_right` равен `DELETE` как для замены текста, так и для смены номера страницы и неизменённой строки; в UI бокс B получает фон `rgba(239, 68, 68, 0.3)` вместо зелёного, а число боксов больше ожидаемого.

## 2. Исправление бэкенда

- [x] 2.1 В `main.py::_annotate_zone_ops` проставлять `op` отдельно для каждого документа: для `data_a` брать блоки только из `left_panel`, для `data_b` — только из `right_panel`; убрать общий список блоков из двух панелей. Проверка: тесты 1.1, 1.2 и 1.3 становятся зелёными; `coords_right` не содержит `DELETE`.
- [x] 2.2 Уточнить docstring `_line_op` (`main.py`): диапазоны `char_start`/`char_end` относятся к потоку одной панели. Логику функции, `compute_diff`, `compute_zone_diff`, `summary` и фронтенд не менять. Проверка: `ruff check .` и `ruff format --check .` — без ошибок; `git diff --stat` показывает правку в `main.py`, тестах и OpenSpec-артефактах этого change'а.

## 3. Локальная проверка

- [x] 3.1 Полный прогон Python-тестов. Проверка: `pytest -q` — зелёный, новые тесты не пропущены (`skipped`).
- [x] 3.2 Полный прогон JS-тестов. Проверка: `npm test` — зелёный.
- [x] 3.3 Линтинг и форматирование. Проверка: `ruff check .` и `ruff format --check .` — успешно; `node --check static/app.js` — OK.
- [x] 3.4 Валидация OpenSpec. Проверка: `openspec validate fix-zone-footer-op-per-panel --strict` и `openspec validate --specs` — успешно.
- [x] 3.5 Ручная верификация на двух реальных PDF (`1101_5-П-АСУ-ТТ05_3.pdf` и `_4.pdf`) только по явному разрешению пользователя на эти файлы. Проверка: в A бокс колонтитула красный, в B зелёный, неизменённая строка номера страницы в B без подсветки; `/api/v1/health` возвращает `status: "ok"` без раскрытия адреса vLLM.

## 4. Приёмка и архивация

- [x] 4.1 Открыть PR в `main` из ветки `fix/zone-footer-op-per-panel`, дождаться зелёного CI и зафиксировать ID PR и прогон. Проверка: PR создан, проверки `pytest` и `js-tests` зелёные; прямой push в `main` не выполнялся.
- [x] 4.2 После подтверждения приёмки фактами GitHub закрыть задачи и заархивировать change в том же PR до слияния, затем удалить рабочую ветку локально и удалённо. Проверка: канонический порядок §10 `AGENTS.md` соблюдён; факт приёмки (ID PR, ссылки на прогон) зафиксирован в этом файле.

## Факт приёмки (2026-12-16)

- **Pull request:** #21 — https://github.com/EduardParfenov/file_compare_v2/pull/21 (head `fix/zone-footer-op-per-panel`, base `main`).
- **Прогон проверки:** GitHub Actions run `49747513715` — job `js-tests` — SUCCESS (9 c) https://github.com/EduardParfenov/file_compare_v2/actions/runs/49747513715/job/153250617407; job `pytest` — SUCCESS (2 мин 39 c) https://github.com/EduardParfenov/file_compare_v2/actions/runs/49747513715/job/153250616972.
- **Локальные проверки:** `pytest -q` — 145 passed; `npm test` — 27 passed; `ruff check .` — All checks passed; `ruff format --check .` — 28 files already formatted; `node --check static/app.js` — OK; `openspec validate fix-zone-footer-op-per-panel --strict` — valid; `openspec validate --specs` — 5 passed, 0 failed.
- **Реальные файлы:** на `1101_5-П-АСУ-ТТ05_3.pdf` / `1101_5-П-АСУ-ТТ05_4.pdf` через API и в браузере: A — 32 `DELETE` (красный), B — 32 `INSERT` (зелёный), ложных пометок нет; `/api/v1/health` — `status: "ok"`, адрес vLLM не раскрыт.
- **Порядок:** архивирование выполняется в PR #21 до слияния, канонический порядок §10 `AGENTS.md` соблюдён.
