## 1. Красные тесты до правки кода

> Тесты написаны и запущены до правки кода: JS — 5 из 5 красных, Python — 4 красных
> и 1 зелёный guard-тест (инфраструктура). Полный прогон: `npm test` — 5 failed / 44 passed;
> `pytest -q` — 4 failed / 168 passed. Атрибуты тестов — `tests/AI_ANALYSIS_CONTEXT_TEST_MATRIX.md`.

- [x] 1.1 В `tests/js/` добавить тест на настоящем `static/app.js` в jsdom: после подмены ответа `/compare` и нажатия `#btnAiAnalyze` перехватить запрос к `/api/v1/analyze`; тело запроса содержит `prompt` и `context` со `summary`, `meta` и изменёнными блоками из `state.diffResult` (проверка по `URLSearchParams`). Отдельный сценарий проверяет, что пустой промпт не отменяет нажатие кнопки.
- [x] 1.2 В том же jsdom-тесте проверить, что вызов `/compare` НЕ порождает запросов к `/api/v1/analyze` и вызовов модели: анализ стартует только по кнопке «Запустить ИИ-анализ изменений» и несёт `context`.
- [x] 1.3 Добавлен Python/HTTP-тест с моком vLLM: `POST /api/v1/analyze` с `prompt` и `context` передаёт `context` в `VllmClient.stream_analysis`; повторный вызов только с `prompt` принимается (обратная совместимость), SSE-ответ и кадры не меняются.
- [x] 1.4 Добавлен тест `services/vllm_client.py` с моком OpenAI: при `context` `messages` содержат system-инструкцию и user-данные; без `context` остаётся одно system-сообщение; `temperature`/`max_tokens` не меняются.
- [x] 1.5 В jsdom-тесте подменены 2D-контекст (`drawImage`) и `toDataURL`; проверено, что отчёт по странице рисует A+B в один offscreen-canvas, отправляет ОДИН PNG в поле `image` и сохраняет `system_prompt`; отсутствие страницы B даёт явную ошибку и НЕ отправляет запрос. Проверено также, что кнопка отчёта не вызывает `/analyze` (разные назначения двух кнопок).
- [x] 1.6 Дополнены тесты SSE-контракта: с запросом, несущим `context`, 502 до первого фрагмента и кадр `event: error` в середине стрима остаются рабочими; исходные сценарии `/api/v1/ai-report-page` сохранены в `tests/test_streaming_errors.py`.
- [x] 1.7 Добавлена проверка, что docstring `services/vllm_client.py` описывает реальные `stream_analysis`/`stream_analysis_with_image`, а не `analyze_changes`/`analyze_page`.
- [x] 1.8 Тесты используют только синтетические PDF через `tmp_path`/`make_pdf` и моки vLLM; `input/` и `.env` не читаются. Красный прогон зафиксирован до правки кода.

## 2. Реализация

> Выполнено точечно: `static/app.js`, `main.py`, `services/vllm_client.py`.
> `/api/v1/compare`, его ответ, P0.4, масштаб, геометрия панели, цвета, контракт
> `/api/v1/ai-report-page`, `config.py` и архивные артефакты не изменены.

- [x] 2.1 `static/app.js`: вынести сборку контекста из `state.diffResult` в отдельную функцию (`summary`, `meta`, изменённые блоки с `side`/`op`/`text`/`char_start`/`char_end`) и дополнить `runAiAnalysis()` отправкой `prompt` + `context`; `/compare` и сохранение `state.diffResult` оставить без вызовов ИИ.
- [x] 2.2 `main.py`: добавить опциональное поле формы `context` в `/api/v1/analyze` и передать его в `vllm_client.stream_analysis(prompt, context=...)`; обязательный `prompt`, HTTP 502, `event: error` и заголовки SSE сохранить.
- [x] 2.3 `services/vllm_client.py`: принять `context: str | None`, строить `messages` из system-инструкции и (при наличии) user-контекста; исправить docstring модуля на реальные методы.
- [x] 2.4 `static/app.js`: в `generateAiPageReport()` рисовать текущие страницы A и B в один offscreen-canvas, отправлять один PNG в существующем поле `image` вместе с `system_prompt`; при отсутствии страницы B — явная ошибка без запроса.
- [x] 2.5 Не менять `/api/v1/compare`, его ответ, P0.4, per-page масштаб, геометрию ИИ-панели, цвета, `config.py`, внешний контракт `/api/v1/ai-report-page` и архивные OpenSpec-артефакты; не добавлять зависимостей.

## 3. Локальные проверки перед PR

> Результаты: `pytest -q` — 172 passed; `npm test` — 49 passed;
> `ruff check .`, `ruff format --check .`, `node --check static/app.js` — без ошибок;
> `openspec validate fix-ai-analysis-context --strict` — valid; `openspec validate --specs` — 5 passed, 0 failed.

- [x] 3.1 `pytest -q` — зелёный, без `skipped`/`error`.
- [x] 3.2 `npm test` — зелёный, включая новые jsdom-тесты на настоящем `static/app.js` (без Python-портов).
- [x] 3.3 `ruff check .`, `ruff format --check .`, `node --check static/app.js` — без ошибок.
- [x] 3.4 `openspec validate fix-ai-analysis-context --strict` и `openspec validate --specs` — успешно.
- [x] 3.5 Зафиксировать результаты прогонов; при красном тесте править код, а не ослаблять проверки.

## 4. Приёмка и архивация по §10 AGENTS.md

- [x] 4.1 Создана ветка `fix/ai-analysis-context` от `main` (по разрешению пользователя), выполнен коммит `13390a7`, сделан push и открыт PR #24: https://github.com/EduardParfenov/file_compare_v2/pull/24. Прямой push в `main` не выполнялся.
- [x] 4.2 CI PR #24 зелёный: workflow run `50790963962`, `js-tests` — SUCCESS (13 с) https://github.com/EduardParfenov/file_compare_v2/actions/runs/50790963962/job/156740809667, `pytest` — SUCCESS (4 мин 5 с) https://github.com/EduardParfenov/file_compare_v2/actions/runs/50790963962/job/156740809190. PR в состоянии `MERGEABLE`.
- [x] 4.3 Задачи приёмки закрыты фактами GitHub, дельта синхронизирована с главной спекой `pdf-hybrid-comparison`, change заархивирован в PR #24 до слияния. Канонический порядок `AGENTS.md` §10 соблюсти; архивные артефакты после архивации не дополняются.

После слияния PR #24 в `main` рабочая ветка `fix/ai-analysis-context` удаляется локально и удалённо; факт удаления фиксируется в `backlog.md`, а не в архивном артефакте (§10 `AGENTS.md`, `change-lifecycle`).
