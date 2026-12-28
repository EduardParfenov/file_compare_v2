"""Регрессионные тесты деталей change'а `fix-diff-semantics`.

Проверяют внутреннюю постраничную изоляцию diff колонтитулов и то, что
операция `op` проставлена в строках ответа `/api/v1/compare`.
"""

from __future__ import annotations

from pathlib import Path

import fitz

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


def test_zone_lines_carry_ops(client, tmp_path: Path) -> None:
    """Операция колонтитула проставлена отдельно для A и B.

    Вход: два одностраничных PDF с колонтитулами ``Foot A`` и ``Foot B``.
    Ожидаемый результат: в ``coords_left`` замена даёт ``DELETE``, в
    ``coords_right`` — ``INSERT``; ``DELETE`` в правой части недопустим.
    """
    paths = []
    for name, footer in (("a.pdf", "Foot A"), ("b.pdf", "Foot B")):
        path = tmp_path / name
        doc = fitz.open()
        page = doc.new_page(width=595, height=842)
        page.insert_text((72, 120), "Main text", fontsize=12)
        # Одностраничный документ: колонтитул в строгой полосе 30 pt (дельта
        # improve-scanned-ocr-quality); строка на 56 pt от края — уже тело.
        page.insert_text((72, 820), footer, fontsize=10)
        doc.save(str(path))
        doc.close()
        paths.append(str(path))

    with open(paths[0], "rb") as file_a, open(paths[1], "rb") as file_b:
        response = client.post(
            "/api/v1/compare",
            files={
                "file_a": ("a.pdf", file_a, "application/pdf"),
                "file_b": ("b.pdf", file_b, "application/pdf"),
            },
        )
    assert response.status_code == 200
    payload = response.json()
    lines_left = payload["coords_left"]["pages"][0]["footer_lines"]
    lines_right = payload["coords_right"]["pages"][0]["footer_lines"]
    assert lines_left and lines_right
    assert all(line["op"] in {"EQUAL", "DELETE"} for line in lines_left)
    assert all(line["op"] in {"EQUAL", "INSERT"} for line in lines_right)
    assert any(line["op"] == "DELETE" for line in lines_left)
    assert any(line["op"] == "INSERT" for line in lines_right)
