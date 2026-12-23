## Why

Спецификация `openspec/specs/continuous-integration/spec.md` требует строгой
валидации `openspec validate --specs --strict`, но `.github/workflows/ci.yml`
выполняет команду без `--strict`. Причина зафиксирована в `backlog.md` (P2.13,
P2.14) и проверена на PR #26: 15 требований в главных спеках длиннее 500
символов (4 в `agent-governance`, 11 в `pdf-hybrid-comparison`, максимум 1785).
Локальный OpenSpec CLI 1.12.0 выдаёт для них только `INFO`, а свежая версия
CLI, устанавливаемая на раннере, трактует их как `WARNING` и при `--strict`
завершается с ошибкой (run `51309007189`).

## What Changes

- Длинные требования в `openspec/specs/agent-governance/spec.md` и
  `openspec/specs/pdf-hybrid-comparison/spec.md` разбиваются на компактные
  требования с сохранением всех формулировок `SHALL`/`MUST`, смысла и сценариев
  (сценарии переносятся дословно к соответствующим частям).
- `.github/workflows/ci.yml` возвращается к `openspec validate --specs --strict`;
  версия OpenSpec CLI на раннере не фиксируется — после разбиения строгая
  проверка проходит на любой версии.
- Добавляется требование о компактности формулировок требований в главных
  спецификациях, чтобы расхождение не возникло снова.
- `README.md` и `backlog.md` приводятся к факту; P2.14 закрывается по зелёному
  прогону CI.

### Non-goals

- Изменение поведения приложения, API, diff, ИИ-контекста, геометрии и
  настроек конфигурации.
- Переписывание архивных артефактов OpenSpec (`openspec/changes/archive/*`).
- Фиксация версии OpenSpec CLI (`@fission-ai/openspec@...`) и отложенный
  P0.4 (привязка скролла к текстовым якорям).
- Коммиты, push, PR, merge и архивация без отдельного разрешения.

## Capabilities

### New Capabilities

— нет.

### Modified Capabilities

- `continuous-integration`: ADDED требование о компактности формулировок
  требований главных спецификаций (≤500 символов; примеры и крайние случаи —
  в сценариях); CI выполняет уже требуемое спецификацией
  `openspec validate --specs --strict`.
- `agent-governance`, `pdf-hybrid-comparison`: семантико-сохраняющее разбиение
  длинных требований без изменения их сути и сценариев.

## Impact

- Спеки: 4 требования в `agent-governance` и 11 в `pdf-hybrid-comparison`;
  `change-lifecycle`, `configuration`, `continuous-integration` длинных
  требований не имеют.
- CI: `.github/workflows/ci.yml` — `--strict` возвращается; шаг
  `ruff format --check`, установка браузера и прогоны тестов не меняются.
- Документация: `README.md` (описание проверок CI), `backlog.md` (P2.13, P2.14,
  декомпозиция change'ов). `AGENTS.md` не меняется.
- Тесты: `tests/test_followup_docs_consistency.py` проверяет 6 подстрок в
  сценариях `pdf-hybrid-comparison` — сценарии переносятся дословно, поэтому
  проверка остаётся зелёной. Полные `pytest`, `npm test`, `ruff` и
  `openspec validate --specs --strict` должны быть зелёными.
- Порядок: отдельная ветка от `main`, приёмка фактами GitHub, закрытие задач и
  архивация change'а в том же PR до слияния (§10 `AGENTS.md`).
