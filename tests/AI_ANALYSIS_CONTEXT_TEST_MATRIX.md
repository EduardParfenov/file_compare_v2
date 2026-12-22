# Матрица атрибутов тестов change'а `fix-ai-analysis-context`

Источник пунктов — `openspec/changes/fix-ai-analysis-context/tasks.md`, раздел 1.
Формат атрибутов: **что проверяем / вход / ожидаемые результаты**.
Красный прогон выполнен до правки кода (`static/app.js`, `main.py`,
`services/vllm_client.py` остаются прежними).

## 1. Красные тесты

| Пункт | Что проверяем | Вход | Ожидаемые результаты | Тест | Прогон до правки |
| --- | --- | --- | --- | --- | --- |
| 1.1 | Кнопка анализа передаёт в `/analyze` промпт и контекст из `state.diffResult` | Результат `/compare` с блоками DELETE/INSERT; клик по `#btnAiAnalyze`; перехват `fetch` | `URLSearchParams` содержат `prompt` и `context`; `context.summary`/`meta` равны результату, `changes` содержат `{side:left, op:DELETE}` и `{side:right, op:INSERT}` с `text`/`char_start`/`char_end` | `tests/js/ai-analysis-context.test.js` → «1.1 кнопка анализа…» | красный: `body.has("context") === false` |
| 1.1a (сценарий спеки) | Пустой пользовательский промпт не отменяет кнопку | `#aiSystemPrompt` очищен; клик по `#btnAiAnalyze` | Запрос содержит дефолтную инструкцию в `prompt`, тот же `context`, в `#aiOutput` есть фрагмент SSE | `tests/js/ai-analysis-context.test.js` → «сценарий: пустой промпт…» | красный: `body.has("context") === false` |
| 1.2 | `/compare` не вызывает ИИ; анализ стартует только кнопкой | Клик по `#btnCompare` внутри `mountApp`, затем клик по `#btnAiAnalyze` | После сравнения запросов к `/analyze` нет; после клика запрос есть и содержит `context` | `tests/js/ai-analysis-context.test.js` → «1.2 /compare не вызывает ИИ…» | красный: `context` отсутствует |
| 1.3 | Контекст доходит до `VllmClient`; вызов только с `prompt` совместим | `POST /api/v1/analyze` с `prompt` + `context` (JSON), затем только `prompt`; мок `main.vllm_client` | Мок получил `context` как keyword; старый вызов принимается, `context` равен `None`, SSE-фреймы на месте | `tests/test_ai_analysis_context.py::test_analyze_passes_context_and_prompt_only_stays_compatible` | красный: мок получил только `prompt` |
| 1.4 | Клиент строит `messages` из инструкции и данных | `VllmClient.stream_analysis("Инструкция", context=...)`; мок `chat.completions.create` | При контексте: `system` + `user`; без контекста: только `system`; `temperature=0.3`, `max_tokens=1024` | `tests/test_ai_analysis_context.py::test_vllm_client_builds_messages_from_instruction_and_data` | красный: `TypeError: unexpected keyword argument 'context'` |
| 1.5 | Отчёт по странице рисует A+B в один offscreen-canvas | Две отрендеренные страницы, подмены `drawImage`/`toDataURL`, клик по `#btnAiPageReport` | Два `drawImage` (canvas A, canvas B), один `toDataURL` не из A/B, одно поле `image` (PNG) и `system_prompt`, `/analyze` не вызывается | `tests/js/ai-analysis-context.test.js` → «1.5 отчёт по странице рисует A+B…» | красный: `drawCalls` пуст, PNG берётся из canvas A |
| 1.5a (сценарий спеки) | Без страницы B — явная ошибка без запроса | `page_count_b = 0` в ответе `/compare`, клик по `#btnAiPageReport` | `#aiError` содержит упоминание B, запроса к `/api/v1/ai-report-page` нет | `tests/js/ai-analysis-context.test.js` → «1.5 сценарий: без страницы B…» | красный: запрос отправлен, ошибки нет |
| 1.5b (сценарий спеки) | Разные назначения двух кнопок | Клик по `#btnAiPageReport` после сравнения | Запрос уходит только на `/api/v1/ai-report-page`, `/analyze` не вызывается | входит в тест 1.5 (последняя проверка) | зелёная часть красного теста |
| 1.6 | SSE-контракт 502/`event: error` сохраняется при запросе с `context` | `POST /analyze` с `prompt` + `context`; мок падает до первого фрагмента и в середине стрима | 502 до первого фрагмента; 200 + кадр `event: error` в середине; в обоих случаях контекст передан в клиент | `tests/test_ai_analysis_context.py::test_analyze_with_context_keeps_502_and_error_event`; базовые сценарии — `tests/test_streaming_errors.py` | красный: контекст в мок не передан |
| 1.7 | Docstring клиента описывает реальные методы | Импорт `services.vllm_client`, чтение `__doc__` | Есть `stream_analysis`/`stream_analysis_with_image`, нет `analyze_changes`/`analyze_page` | `tests/test_ai_analysis_context.py::test_vllm_client_docstring_names_real_methods` | красный: в docstring не найден `stream_analysis` |
| 1.8 | Инфраструктура: синтетические PDF, моки vLLM, без приватных данных | `POST /compare` с `pdf_a`/`pdf_b` из `tmp_path/make_pdf`, мок vLLM | Ответ 200, вызовов vLLM нет; тесты не читают `input/` и `.env` | `tests/test_ai_analysis_context.py::test_compare_uses_synthetic_pdfs_and_never_calls_vllm` | зелёный guard-тест (проверка инфраструктуры, не поведения change'а) |

## Сводка прогонов до правки кода

| Команда | Результат |
| --- | --- |
| `npx vitest run tests/js/ai-analysis-context.test.js` | 5 failed / 5 — все красные по ожидаемым причинам |
| `npm test` | 1 failed file, 5 failed / 44 passed — существующие JS-тесты не затронуты |
| `.venv/bin/pytest -q tests/test_ai_analysis_context.py` | 4 failed / 1 passed (guard 1.8) |
| `.venv/bin/pytest -q` | 4 failed / 168 passed — существующие Python-тесты не затронуты |
| `.venv/bin/ruff check tests/test_ai_analysis_context.py` | без ошибок |
| `.venv/bin/ruff format --check tests/test_ai_analysis_context.py` | отформатировано |
| `node --check tests/js/ai-analysis-context.test.js` | без ошибок |

Причины красного прогона фиксируют дефекты: контекст не передаётся в `/analyze`
и клиенту, композит A+B не рисуется, проверки отсутствия B нет, docstring
описывает несуществующие методы.

## Сводка прогонов после реализации

| Команда | Результат |
| --- | --- |
| `npx vitest run tests/js/ai-analysis-context.test.js` | 5 passed |
| `npm test` | 49 passed (10 файлов) |
| `.venv/bin/pytest -q tests/test_ai_analysis_context.py` | 5 passed |
| `.venv/bin/pytest -q` | 172 passed, 4 warnings |
| `.venv/bin/ruff check .`, `.venv/bin/ruff format --check .`, `node --check static/app.js` | без ошибок |
| `openspec validate fix-ai-analysis-context --strict` | valid |
| `openspec validate --specs` | 5 passed, 0 failed |

Все проверки стали зелёными без ослабления идентификаторов тестов: исправлен
только гонка в сценарии пустого промпта (ожидание SSE-фрагмента перед проверкой
вывода). Код изменён точечно в `static/app.js`, `main.py`, `services/vllm_client.py`.
