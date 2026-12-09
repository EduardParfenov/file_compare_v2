"""Проверка соответствия артефактов change'а тестам раздела 11 плана.

Каждый из шести новых тестов сопоставлен со сценарием в дельта-спеке
и в главной спецификации. Документы не должны расходиться с тестами.
"""

from __future__ import annotations

from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
FOLLOWUP_TESTS = REPO_ROOT / "tests" / "test_followup_semantics.py"
PLAN = REPO_ROOT / "PLAN-fix-diff-semantics.md"
PROPOSAL = REPO_ROOT / "openspec" / "changes" / "fix-diff-semantics" / "proposal.md"
DESIGN = REPO_ROOT / "openspec" / "changes" / "fix-diff-semantics" / "design.md"
TASKS = REPO_ROOT / "openspec" / "changes" / "fix-diff-semantics" / "tasks.md"
DELTA_SPEC = (
    REPO_ROOT
    / "openspec"
    / "changes"
    / "fix-diff-semantics"
    / "specs"
    / "pdf-hybrid-comparison"
    / "spec.md"
)
MAIN_SPEC = REPO_ROOT / "openspec" / "specs" / "pdf-hybrid-comparison" / "spec.md"

#: (имя теста, подстрока сценария в спецификации)
SCENARIOS = (
    (
        "test_geometric_shift_is_not_moved",
        "Геометрический сдвиг без смены порядка не MOVED",
    ),
    (
        "test_geometric_shift_has_no_yellow_boxes",
        "жёлтая подсветка `MOVED` не показывается",
    ),
    (
        "test_arrows_have_no_triangle_markers",
        "Треугольные наконечники линий SHALL НЕ использоваться",
    ),
    (
        "test_unique_page_number_footers_are_recognized",
        "Разные номера страниц — один колонтитул",
    ),
    (
        "test_multipage_footer_changes_are_visible_in_ui",
        "Список заполнен изменёнными колонтитулами",
    ),
    (
        "test_moved_box_has_no_outline",
        "Жёлтый блок MOVED без контура",
    ),
)


def _text(path: Path) -> str:
    """Прочитать текстовый артефакт в кодировке UTF-8."""
    return path.read_text(encoding="utf-8")


@pytest.mark.parametrize(("test_name", "scenario"), SCENARIOS)
def test_scenario_covered_in_both_specs(test_name: str, scenario: str) -> None:
    """Тест описан и в дельта-спеке, и в главной спецификации."""
    assert test_name in _text(FOLLOWUP_TESTS)
    assert scenario in _text(DELTA_SPEC)
    assert scenario in _text(MAIN_SPEC)


def test_plan_tasks_design_and_proposal_updated() -> None:
    """План, чек-лист, design и proposal содержат уточнения 2026-12-08."""
    assert "## 11. Уточнения после проверки в браузере" in _text(PLAN)
    assert "## 12. Повторный анализ на реальных PDF" in _text(PLAN)
    assert "## 7. Уточнения после проверки в браузере" in _text(TASKS)
    assert "## 8. Повторный анализ на реальных PDF" in _text(TASKS)
    assert "## Уточнения после проверки в браузере (2026-12-08" in _text(DESIGN)
    assert "### D9. Отказ от `text_index` как критерия `MOVED`" in _text(DESIGN)
    assert "### Уточнения после проверки в браузере (2026-12-08" in _text(PROPOSAL)
    tasks_text = _text(TASKS)
    for number in range(1, 7):
        assert f"- [x] 7.{number}" in tasks_text
    for number in range(1, 6):
        assert f"- [x] 8.{number}" in tasks_text
