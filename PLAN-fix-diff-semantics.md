# План реализации: `fix-diff-semantics`

Документ для сохранения контекста задачи. Дата: 2026-12-07. Пока не реализовано: все артефакты планирования готовы и валидны, код не менялся.

## 1. Зачем этот change

Текущий diff показывает перенос текста как ложные `DELETE`/`INSERT`, а подавление `otherDocText.includes(w.word)` (`static/app.js:281-288`) скрывает реальные правки повторяющихся слов. Колонтитулы вынесены из основного текста, но `footer_diff` не показан пользователю; верхние зоны не обрабатываются.

Цель: сделать `MOVED` отдельной операцией, убрать опасное подавление, показывать изменения колонтитулов на странице и в списке, согласовать `summary` с видимой подсветкой.

Предыдущий change `fix-moved-text-and-footers` заархивирован как `2026-12-04-fix-moved-text-and-footers`; его решение **не отменяется**, а дополняется: слова колонтитулов по-прежнему отсутствуют в `pages[].words`, но добавляются строки `header_lines`/`footer_lines`.

## 2. Источники истины (читать при потере контекста)

1. `openspec/changes/fix-diff-semantics/proposal.md` — Why / What / Impact.
2. `openspec/changes/fix-diff-semantics/specs/pdf-hybrid-comparison/spec.md` — delta-требования и сценарии; MUST/SHALL формулировки.
3. `openspec/changes/fix-diff-semantics/design.md` — решения D1–D7, риски, альтернативы.
4. `openspec/changes/fix-diff-semantics/tasks.md` — 29 чек-боксов, это рабочий чек-лист.
5. `openspec/specs/pdf-hybrid-comparison/spec.md` — главная спецификация; дельта будет синхронизирована в неё перед архивацией.
6. `BACKLOG-header-footer-diff.md` — decision log, остаточные задачи и раздел «Геометрия боксов колонтитулов — не забыть».
7. `backlog.md` — P0.3/P0.4 (геометрия/скролл — **отдельный** change), P1.5, P2.1, P2.2.
8. `openspec/specs/change-lifecycle/spec.md` и `AGENTS.md` §8/§9/§10 — правила git, разрешений и архивации.
9. Архив `openspec/changes/archive/2026-12-04-fix-moved-text-and-footers/` — предыдущие решения и датированное уточнение; **не переписывать**.

## 3. Цель и границы

**В объёме:** юниты и три потока символов; `MOVED`; подавление по идентификатору/счётчику; симметричные зоны header/footer; постраничные diff колонтитулов; боксы целых строк на странице; список колонтитулов в сайдбаре; гаусовские стрелки по нажатию; согласованный `summary`.

**Вне объёма:** P0.3/P0.4 (масштаб, resize, lock-step скролл), замена `diff-match-patch`, ИИ-контекст (P0.5), изменение архивных артефактов, приглушённые стили и стрелки для колонтитулов.

## 4. Архитектура (сжато)

### 4.1 Извлечение и потоки (D1, D7)

Три независимых потока: `main`, `header`, `footer`. В `extract_text_and_coords` добавляются `header_lines`/`footer_lines` со `{text, bbox, char_start, char_end}`; индексы считаются внутри своего потока. `words` основного текста, `full_text`, `footer_diff` и обратная совместимость сохраняются. Нормализация (NFKC, nbsp, дефисы, переносы, повторяющиеся пробелы) хранит карту `normalized → original`; тихий `idx = page_char_offset` заменяется warning'ом.

### 4.2 Выравнивание и операции (D1)

Юнит: `unit_id`, `page_no`, `bbox`, `text`, `text_hash`, `zone`. LCS по `text_hash`, fuzzy-подобие для `MODIFIED`; типы `EQUAL`, `MODIFIED` (внутри DMP), `INSERT`, `DELETE`, `MOVED`. `MOVED` — совпадающий текст, другая позиция, совпадающий счётчик вхождений; перенесённый и отредактированный блок остаётся `MOVED` с внутренним diff. При неоднозначных дублях `MOVED` не ставится — `DELETE`/`INSERT`.

### 4.3 Стрелки (D2, D3)

Один SVG-слой поверх обеих панелей, `pointer-events: none`, не более одной стрелки. Гауссоподобная S-кривая кубической Безье:

```text
dx = clamp(|x2 - x1| * 0.45, 40, 180) * sign(x2 - x1)
C1 = (x1 + dx, y1); C2 = (x2 - dx, y2)
path = "M x1 y1 C C1 C2 x2 y2"
```

`stroke-width: 3`; цвета `#EAB308` (`MOVED`), `#EF4444` (`DELETE`), `#22C55E` (`INSERT`). `MOVED` — всегда от центра bbox в A к центру bbox в B. `DELETE` в A — к месту удалённого фрагмента в B через ближайший `EQUAL`-якорь; `INSERT` в B — к месту вставки в A. Показ по клику, повторный клик по тому же блоку скрывает стрелку, клик по другому заменяет, `Escape` и новое сравнение скрывают. Если цель не видна — панель прокручивается к ней. Пересчёт на скролле/resize через `requestAnimationFrame` и `ResizeObserver`.

### 4.4 Колонтитулы на странице (D7)

Diff считается постранично: `compute_diff(header_a[i], header_b[i])` и то же для `footer`. Агрегированные `header_diff`/`footer_diff` сохраняются, добавляются `header_diff_pages`/`footer_diff_pages`. `mapLinesToOps` сопоставляет строки с блоками и рисует бокс **всей строки** в `.diff-layer` обычным красным/зелёным цветом. Список «Изменения в колонтитулах» остаётся как навигация (клик → страница) и сводка. Стрелки для колонтитулов не показываются.

### 4.5 Контракт `/api/v1/compare` (D5)

Добавляются: `header_diff`, `header_diff_pages`, `footer_diff_pages`, `header_lines`/`footer_lines` в `coords_left/right.pages[i]`, `op: "MOVED"`, `unit_id`, `source_anchor_id`, `target_anchor_id`, `target_offset_y` в блоках. Сохраняются: `EQUAL`/`INSERT`/`DELETE`, `footer_diff`, `pages[].words`, `coords_left/right`, `meta`, прежние ключи `summary`.

### 4.6 Сводка (D4)

`equal_chars`, `inserted_chars`, `deleted_chars` остаются; добавляются `moved_chars`, `header_footer_chars`. Счётчики соответствуют видимым боксам и операциям.

## 5. Порядок реализации

| Этап | Задачи из `tasks.md` | Файлы | Контрольная точка |
| --- | --- | --- | --- |
| 0. Подготовка | — | ветка `docs/fix-diff-semantics` | планирование закоммичено, тесты зелёные до начала кода |
| 1. Извлечение | 1.1–1.3, 1.7 | `services/pdf_handler.py`, `services/diff_engine.py` | тесты на `unit_id`, зоны 40 pt/3 страницы, `header_lines`/`footer_lines`, независимость индексов, постраничный diff |
| 2. Выравнивание | 1.4–1.6 | новый модуль выравнивания в `services/`, `services/diff_engine.py` | `MOVED`, дубли, правка внутри переноса, `summary` с новыми ключами |
| 3. API | 2.1–2.2 | `main.py`, `AGENTS.md` §14, `README.md` | `tests/test_main.py` на полный состав ответа; `test_docs_consistency.py` зелёный |
| 4. Фронтенд | 3.1–3.9 | `static/app.js`, `static/index.html`, `static/styles.css` | браузерные тесты: цвета, форма/ширина стрелки, toggle, автоскролл, боксы строк, список, сброс состояния |
| 5. Тесты | 4.1–4.5 | `tests/` | регрессионная ценность на старом коде, полный `pytest -q` зелёный |
| 6. Документы | 5.1–5.4 | `openspec/specs/`, `BACKLOG-header-footer-diff.md`, `backlog.md` | `openspec validate --specs` зелёный, геометрия P0.3/P0.4 не объявлена закрытой |
| 7. Приёмка | 6.1–6.2 | PR в `main` | факты PR + CI, синхронизация дельты, архивация **в том же PR до слияния** |

## 6. Ключевые решения пользователя (2026-12-07)

1. Кривая — кубическая Безье, не поточечный гауссов CDF.
2. Конец красной/зелёной стрелки — ближайший `EQUAL`-якорь.
3. Цель вне экрана — автоскролл противоположной панели.
4. Перенесённый и отредактированный блок — `MOVED` с внутренним diff.
5. Неоднозначные дубли — `MOVED` не ставится.
6. Зоны колонтитулов — 40 pt сверху/снизу, порог 3 страницы.
7. `summary` — старые ключи сохраняются, добавляются новые.
8. Колонтитулы: список оставляем, подсвечиваем всю строку, без стрелок, обычные цвета.
9. Геометрия/масштаб/lock-step — отдельным change'ом, не здесь.

## 7. Тестирование

- Юнит: выравнивание, счётчики, карта смещений, якоря, `summary`, `mapLinesToOps`.
- Интеграционные на синтетических PDF: перенос, дубли, правка внутри переноса, верхний/нижний колонтитулы с привязкой к странице.
- Браузерные на реальном `app.js` через Playwright: не Python-порт. Проверять также исчезновение стрелки по повторному нажатию и отсутствие стрелки у колонтитулов.
- Команды: `pytest -q`, `ruff check`, `ruff format --check`, `openspec validate fix-diff-semantics --strict`, `openspec validate --specs`, `openspec list`.

## 8. Риски и стоп-факторы

- **Геометрия.** Подсветка колонтитулов наследует неисправленный слой: `state.scale = 1.0`, вьюпорт `renderedPagesA || renderedPagesB`, абсолютные спейсеры, скролл по номеру страницы. Подробный чек-лист — в `BACKLOG-header-footer-diff.md`. Не переносить исправление геометрии в этот change.
- **Шум нумерации.** Постраничный diff честно подсвечивает изменившиеся номера; приглушённые стили запрещены решением пользователя.
- **Обратная совместимость.** Не удалять старые поля ответа и ключи `summary`.
- **Архив.** Не переписывать `2026-12-04-fix-moved-text-and-footers`; новые факты фиксировать в документации и главных спеках.
- **Права.** `git commit`/`push`, создание веток, удаление файлов и переходы между артефактами OpenSpec — только с явного разрешения пользователя (§8 AGENTS.md).

## 9. Состояние и продолжение

- Ветка: `docs/fix-diff-semantics` от `main`.
- Готово: `proposal`, `specs`, `design`, `tasks` (4/4, strict valid), обновлённый `BACKLOG-header-footer-diff.md`, этот план.
- Не сделано: весь код, все тесты, синхронизация главной спеки, PR, архивация.
- При потере контекста: прочитать этот файл, затем `tasks.md` (сверху вниз), затем `design.md` D1–D7 и delta-спецификацию. Не начинать этап 1 без разрешения пользователя на изменение кода.

Фактический хеш коммита планирования: `git log -1 --oneline` в ветке `docs/fix-diff-semantics`.

## 10. Тесты-спецификации (намеренно красные до реализации)

Файлы: `tests/test_semantic_backend.py` (этапы 1–2), `tests/test_semantic_api_contract.py` (этап 3), `tests/test_semantic_frontend.py` (этап 4, реальный `app.js` через Playwright).

Команда: `pytest -q tests/test_semantic_backend.py tests/test_semantic_api_contract.py tests/test_semantic_frontend.py`.
Факт на 2026-12-07: **14 failed** — все падают по отсутствующей функциональности, ни одного зелёного или пропущенного.

| Тест | Пункт плана | Вход | Ожидаемый результат | Почему красный сейчас |
| --- | --- | --- | --- | --- |
| `test_extraction_exposes_three_streams` | 4.1, этап 1 | PDF со строкой `ACME`, телом `Body`, футером `1` | `header_text`, `footer_text`, `header_lines`/`footer_lines` с bbox и индексами, `words[].stream == "main"` | `KeyError: 'header_text'` |
| `test_header_footer_zones_use_defaults` | 4.1, этап 1 | 4 страницы: 3 с общим футером, 1 с уникальным | зоны 40 pt, порог 3 страницы; уникальная строка остаётся в теле | `KeyError: 'header_text'` |
| `test_main_indices_are_not_shifted_by_service_zones` | 4.1, этап 1 | PDF с `HEAD`, `Alpha Beta`, `PAGE` | индекс слова `Alpha` указывает на подстроку в потоке `main` | `KeyError: 'stream'` |
| `test_alignment_module_is_available` | 4.2, этап 2 | импорт `services.alignment` | модуль существует | `ModuleNotFoundError` |
| `test_moved_unit_is_classified` | 4.2, этап 2 | два набора юнитов с переставленными `text_hash` | два `MOVED` с `source_unit_id`/`target_unit_id` | `ModuleNotFoundError` |
| `test_ambiguous_duplicate_is_not_moved` | 4.2, этап 2 | дубли с неоднозначным сопоставлением | `MOVED` нет, есть `DELETE` | `ModuleNotFoundError` |
| `test_summary_has_new_keys[moved_chars]` | 4.6, этап 2 | `compute_diff("Alpha", "Alpha Beta")` | ключ `moved_chars` и старые ключи | `AssertionError` |
| `test_summary_has_new_keys[header_footer_chars]` | 4.6, этап 2 | тот же вход | ключ `header_footer_chars` и старые ключи | `AssertionError` |
| `test_compare_exposes_full_semantic_contract` | 4.5, этап 3 | два PDF через `POST /api/v1/compare` | `header_diff`, `header_diff_pages`, `footer_diff_pages`, `header_lines`/`footer_lines`, новые ключи `summary` + обратная совместимость | `AssertionError: 'header_diff'` |
| `test_moved_block_is_rendered_with_yellow_style` | 4.4, этап 4 | PDF с переставленными абзацами | хотя бы один `.diff-word.moved` | `AssertionError` |
| `test_arrow_appears_on_click_and_hides_on_second_click` | 4.3, этап 4 | PDF с удалённым предложением | после клика 1 путь стрелки, после повторного — 0 | `assert 0 == 1` |
| `test_footer_line_box_exists_and_has_no_arrow` | 4.4 + 4.3, этап 4 | PDF с изменённым футером | `.diff-line[data-stream="footer"]` с ненулевой высотой; клик не даёт стрелки | `AssertionError` (бокса нет) |
| `test_header_footer_list_is_kept` | 4.4, этап 4 | тот же PDF | текст «Изменения в колонтитулах» в интерфейсе | `assert 0 >= 1` |
| `test_arrow_keeps_target_after_resize` | 4.3 + риск «геометрия», этап 4 | PDF с удалением, resize 1280×800 → 1024×700 | атрибут `d` стрелки меняется, цель остаётся привязана | `assert 0 == 1` |

После реализации все 14 тестов должны стать зелёными; до этого коммит тестов не должен восприниматься как готовое решение.
