from pathlib import Path

import pytest

from aurix.tools.base import ToolContext, ToolError
from aurix.tools.calculator import calculator_tool, evaluate
from aurix.tools.workspace import make_workspace_tools, resolve_inside


@pytest.mark.parametrize(
    ("expr", "value"),
    [
        ("1250 * 1.21", 1512.5),
        ("2^10", 1024),
        ("sqrt(16) + max(1, 7)", 11.0),
        ("(10 - 4) / 4", 1.5),
        ("round(pi, 2)", 3.14),
        ("-3 ** 2", -9),
    ],
)
def test_calculator_evaluates(expr: str, value: float) -> None:
    assert evaluate(expr) == pytest.approx(value)


@pytest.mark.parametrize(
    "expr",
    [
        "__import__('os').system('id')",
        "().__class__",
        "open('x')",
        "9 ** 999999",
        "1/0",
        "x + 1",
        "lambda: 1",
        "[1, 2]",
    ],
)
def test_calculator_rejects_unsafe_or_invalid(expr: str) -> None:
    with pytest.raises(ToolError):
        evaluate(expr)


async def test_calculator_tool_formats_integers() -> None:
    assert await calculator_tool.handler({"expression": "10 / 2"}, ToolContext(None)) == "5"


def test_workspace_paths_cannot_escape(tmp_path: Path) -> None:
    root = tmp_path / "ws"
    root.mkdir()
    (tmp_path / "secret.txt").write_text("x")
    assert resolve_inside(root, "notes/a.txt") == (root / "notes/a.txt").resolve()
    for bad in ["../secret.txt", "/etc/passwd", "notes/../../secret.txt", ""]:
        with pytest.raises(ToolError):
            resolve_inside(root, bad)
    (root / "link").symlink_to(tmp_path)
    with pytest.raises(ToolError):
        resolve_inside(root, "link/secret.txt")


async def test_workspace_tools_roundtrip(tmp_path: Path) -> None:
    tools = {t.name: t for t in make_workspace_tools(tmp_path / "ws")}
    assert int(tools["workspace_write"].level) == 2
    assert int(tools["workspace_read"].level) == 1
    ctx = ToolContext(None)
    out = await tools["workspace_write"].handler({"path": "plans/a.md", "content": "hallo"}, ctx)
    assert out.startswith("Created")
    assert await tools["workspace_read"].handler({"path": "plans/a.md"}, ctx) == "hallo"
    assert "plans" in await tools["workspace_list"].handler({}, ctx)
