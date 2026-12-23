## 1. Разбиение длинных требований (красный прогон)

> До правки: `openspec validate --specs --strict` локально на CLI 1.12.0 даёт
> `5 passed, 0 failed` (INFO), а на свежем CLI раннера падает из-за 15 требований
> >500 символов (PR #26, run `51309007189`).

- [x] 1.1 Зафиксировать список длинных требований: 4 в
  `openspec/specs/agent-governance/spec.md`, 11 в
  `openspec/specs/pdf-hybrid-comparison/spec.md`; проверить, что
  `change-lifecycle`, `configuration`, `continuous-integration` их не содержат.
- [x] 1.2 Разбить 4 требования `agent-governance` на компактные (≤500 символов)
  с сохранением всех `SHALL`/`MUST` и дословным переносом сценариев (7 → 13
  требований).
- [x] 1.3 Разбить 11 требований `pdf-hybrid-comparison` на компактные
  (≤500 символов); все формулировки и сценарии сохранены, включая 6 подстрочек,
  проверяемых `tests/test_followup_docs_consistency.py` (31 → 68 требований).
- [x] 1.4 Проверить автоматически, что ни одно требование во всех
  `openspec/specs/*/spec.md` не длиннее 500 символов, и сверрить множество
  предложений `SHALL`/`MUST` до и после разбиения. Единственная правка формулировки —
  добавлено `SHALL НЕ` в требование «Боксы подсветки без видимого текста»
  для соответствия RFC 2119; смысл не изменён.

## 2. Строгая валидация в CI и документация

- [x] 2.1 В `.github/workflows/ci.yml` возвращён `openspec validate --specs --strict`;
  версия OpenSpec CLI не фиксирована, остальные шаги не изменены.
- [x] 2.2 Обновлён `README.md` (раздел «Автоматические проверки (CI)»): строгий
  режим включён, длинные требования вынесены в сценарии.
- [x] 2.3 Обновлён `backlog.md`: P2.14 закрыт, расхождение `--strict` убрано из
  остатка P2.13 и декомпозиции change'ов.
- [x] 2.4 Архивные артефакты `openspec/changes/archive/*`, `AGENTS.md` и код
  приложения не изменены.

## 3. Локальные проверки

> Результаты: `pytest -q` — 172 passed; `npm test` — 49 passed;
> `ruff check .`, `ruff format --check .` — без ошибок;
> `openspec validate strict-openspec-validation --strict` — valid;
> `openspec validate --specs --strict` — 5 passed, 0 failed.

- [x] 3.1 `pytest -q` — зелёный, включая `tests/test_followup_docs_consistency.py`
  и `tests/test_docs_consistency.py`.
- [x] 3.2 `npm test`, `ruff check .`, `ruff format --check .` — без ошибок.
- [x] 3.3 `openspec validate strict-openspec-validation --strict` и
  `openspec validate --specs --strict` — успешно на локальном CLI.

## 4. Приёмка и архивация по §10 AGENTS.md

- [x] 4.1 Открыть PR в `main` из отдельной ветки, дождаться зелёных `pytest` и
  `js-tests` с `--strict`, зафиксировать ID PR и ссылку на прогон.
- [x] 4.2 После подтверждения приёмки фактами GitHub закрыть задачи приёмки,
  синхронизировать дельту и заархивировать change **в том же PR до слияния**;
  удалить рабочую ветку после слияния.

## Факт приёмки (2026-12-23)

- **Pull request:** #27 — https://github.com/EduardParfenov/file_compare_v2/pull/27
  (head `feature/strict-openspec-validation`, base `main`), коммит `7617700`.
- **Прогон проверки:** GitHub Actions run `51327317245` — `js-tests` — SUCCESS
  (9 с) https://github.com/EduardParfenov/file_compare_v2/actions/runs/51327317245/job/158565369802;
  `pytest` — SUCCESS (4 мин 27 с, включая `openspec validate --specs --strict`
  на свежем CLI раннера) https://github.com/EduardParfenov/file_compare_v2/actions/runs/51327317245/job/158565370274.
- **Локальные проверки:** `pytest -q` — 172 passed; `npm test` — 49 passed;
  `ruff check .`, `ruff format --check .` — без ошибок;
  `openspec validate --specs --strict` — 5 passed, 0 failed;
  `openspec validate strict-openspec-validation --strict` — valid.
- **Порядок:** дельта синхронизирована в главные спецификации, задачи закрыты и
  change перенесён в архив в PR #27 до слияния, канонический порядок §10
  `AGENTS.md` соблюдён.
