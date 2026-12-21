# Матрица атрибутов тестов change'а `fix-ai-panel-responsive-width`

Источник пунктов — `openspec/changes/fix-ai-panel-responsive-width/tasks.md`.
Формат атрибутов: **что проверяем / вход / ожидаемые результаты**.
После правки 2026-12-21 управление сведено к одному переключателю: шапка
«🤖 AI аналитика» вынесена в верхний `<header>`, внешняя кнопка удалена.

## 1–2. Тесты и реализация

| Пункт | Что проверяем | Вход | Ожидаемые результаты | Тест | Прогон |
| --- | --- | --- | --- | --- | --- |
| 1.1 | Сворачивание возвращает 320 px при 1024×700 | Окно 1024×700; `ai=320`, A/B≈351; клик по `#aiPanelHeader` | `ai=0`, `content=0`, A/B≈511 (+160 каждая), прокрутки нет | `test_ai_panel_collapse_width.py::test_collapse_reclaims_320px_at_1024` | было красное, теперь зелёное |
| 1.2 | То же при 800×700 | Окно 800×700; A/B≈239 | `ai=0`, A/B≈399 | `::test_collapse_reclaims_320px_at_800` | зелёное |
| 1.3 | Разворачивание той же шапкой | Закрытая панель; повторный клик | `ai=320`, A/B≈351/239, `#aiPanelContent` виден, индикатор ▲, имя «Свернуть…» | `::test_expand_restores_320px_and_content`, JS «повторный клик…» | зелёное |
| 1.4 | Единственный переключатель доступен и меняет подпись | Закрытая панель; фокус и Enter на `#aiPanelHeader` | Шапка в `<header>` вне `aside`, видна, `aria-controls`, `aria-expanded` false→true, имя «Развернуть…»→«Свернуть…» | `::test_header_toggle_is_keyboard_accessible_when_closed`, `::test_header_markup_has_single_ai_toggle`, JS «переключатель доступен…» | зелёное |
| 1.5 | SSE-вывод не сбрасывается | Мок vLLM: два фрагмента с паузой 2 с; сворачивание между ними | Оба фрагмента остаются в `#aiOutput` после разворачивания | `::test_ai_stream_output_survives_collapse`, JS «вывод ИИ сохраняется…» | зелёное |
| 1.6 | Нет inline, глобальной функции, дубля и JS-ошибок | Клики по шапке; сбор `pageerror`/`console.error` | Нет `onclick`, нет `window.toggleAiPanel`, нет `#aiPanelExternalToggle`, ошибок нет | `::test_single_toggle_does_not_raise_js_errors`, JS «обработчик подписан из модуля…» | зелёное |
| 1.7 | Per-page масштаб после смены ширины | Сравнение PDF; сворачивание; замер `.page-wrap` | A/B≈511, ширина `.page-wrap`≈`clientWidth` контейнера (479), `/api/v1/compare` не вызывался | `::test_per_page_scale_survives_width_change`, JS «после смены ширины…» | зелёное без правки масштаба |
| 1.8 | JS-фикстура имеет шапку в `<header>` | `mountApp()` из `tests/js/fixtures.js` | `#aiPanelHeader` как `<button>`, `#aiPanelToggle` внутри, внешней кнопки нет | все JS-тесты файла | подготовка выполнена |
| 1.9 | Шапка выровнена строго над `aside` | Окна 1024 и 800, открытое и закрытое состояние | Правая граница шапки, `aside` и окна совпадает с точностью 1 px, ширина шапки 320 px | `::test_ai_header_is_right_aligned_above_panel` | зелёное |
| 1.10 | Легенда «Пунктир — пара не определена» удалена | `mountApp(unpairedResult())` | Нет `.diff-legend` и текста «Пунктир»; признак на блоках сохраняется | `tests/js/unpaired-blocks.test.js` 3.8 | зелёное |
| 2.1–2.3 | Разметка, стили, обработчик | `static/index.html`, `styles.css`, `app.js` | Шапка 320 px в `<header>`; `#aiPanel.ai-panel-collapsed` { width:0, flex-basis:0 }; одна подписка из модуля | тесты 1.1–1.7 | зелёное |
| 2.4–2.7 | SSE, явное управление, границы объёма | Те же прогоны | Поток не сбрасывается; нет брейкпойнта; бэкенд/API/цвета/P0.4 не тронуты | тесты 1.5–1.7 | зелёное |

## 3–4. Локальные проверки и приёмка

| Пункт | Что проверяем | Вход | Ожидаемые результаты |
| --- | --- | --- | --- |
| 3.1 | Python-тесты | `pytest -q` | 167 passed |
| 3.2 | JS-тесты | `npm test` | 44 passed |
| 3.3 | Синтаксис и стиль | `ruff check .`, `ruff format --check .`, `node --check static/app.js` | Без ошибок |
| 3.4 | Валидация OpenSpec | `openspec validate fix-ai-panel-responsive-width --strict`, `openspec validate --specs` | valid; 5 passed, 0 failed |
| 3.5 | Браузер, 1024/800 | Ручная проверка после замечаний 2026-12-21 | 320 px открытой панели, 0 в закрытой, A/B +160, шапка прижата вправо строго над панелью, легенда удалена, SSE и масштаб на месте |
| 4.1–4.2 | PR и архивация | Разрешение пользователя, открытый PR | ID PR, зелёный CI, архивация в том же PR; на этом этапе не выполняется |
