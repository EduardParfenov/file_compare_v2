"""Регрессионные тесты деталей change'а `fix-diff-semantics`.

Проверяют постраничную изоляцию diff колонтитулов и сопоставление строк
потока с блоками в реальном `static/app.js` (через браузер, не Python-порт).
"""

from __future__ import annotations

from services.diff_engine import compute_zone_diff


def test_zone_diff_is_isolated_by_page() -> None:
    """Изменение колонтитула на странице 3 не затрагивает другие страницы."""
    pages_a = [
        {
            "page_number": number,
            "footer_text": "Footer old" if number == 3 else "Common",
        }
        for number in range(1, 4)
    ]
    pages_b = [
        {
            "page_number": number,
            "footer_text": "Footer new" if number == 3 else "Common",
        }
        for number in range(1, 4)
    ]

    result = compute_zone_diff(pages_a, pages_b, "footer")

    assert [page["page_number"] for page in result["pages"]] == [1, 2, 3]
    changed = [
        block["op"]
        for block in result["pages"][2]["left_panel"]["blocks"]
        if block["op"] != "EQUAL"
    ]
    assert "DELETE" in changed
    for index in (0, 1):
        ops = [block["op"] for block in result["pages"][index]["left_panel"]["blocks"]]
        assert set(ops) == {"EQUAL"}


def test_map_lines_to_ops_assigns_zone_ops(browser_page) -> None:
    """Строки потока получают операции из постраничного diff."""
    page, _ = browser_page
    ops = page.evaluate(
        """async () => {
            const mod = await import('/static/app.js');
            const lines = [
                {text: 'Head', bbox: [0, 0, 40, 10], char_start: 0, char_end: 4, stream: 'header'},
                {text: '2', bbox: [0, 0, 8, 10], char_start: 5, char_end: 6, stream: 'header'},
            ];
            const blocks = [
                {op: 'EQUAL', char_start: 0, char_end: 4},
                {op: 'DELETE', char_start: 5, char_end: 6},
                {op: 'INSERT', char_start: 5, char_end: 6},
            ];
            return mod.mapLinesToOps(lines, blocks).map((item) => item.op);
        }"""
    )
    assert ops == ["EQUAL", "INSERT"]
