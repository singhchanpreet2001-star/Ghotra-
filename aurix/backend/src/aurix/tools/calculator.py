"""Exact arithmetic for the model: a safe expression evaluator (no eval, no attribute access)."""

from __future__ import annotations

import ast
import math
import operator
from typing import Any

from aurix.security.permissions import PermissionLevel
from aurix.tools.base import Tool, ToolContext, ToolError

_BIN = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.FloorDiv: operator.floordiv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCS = {
    "sqrt": math.sqrt,
    "log": math.log,
    "log10": math.log10,
    "exp": math.exp,
    "sin": math.sin,
    "cos": math.cos,
    "tan": math.tan,
    "abs": abs,
    "round": round,
    "min": min,
    "max": max,
    "floor": math.floor,
    "ceil": math.ceil,
}
_CONSTS = {"pi": math.pi, "e": math.e}
MAX_EXPONENT = 10_000
MAX_LEN = 500


def evaluate(expression: str) -> float | int:
    if len(expression) > MAX_LEN:
        raise ToolError("expression too long")
    try:
        tree = ast.parse(expression.replace("^", "**"), mode="eval")
    except SyntaxError as e:
        raise ToolError(f"invalid expression: {e.msg}") from e

    def ev(node: ast.AST) -> Any:
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and type(node.value) in (int, float):
            return node.value
        if isinstance(node, ast.Name) and node.id in _CONSTS:
            return _CONSTS[node.id]
        if isinstance(node, ast.BinOp) and type(node.op) in _BIN:
            left, right = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Pow) and abs(right) > MAX_EXPONENT:
                raise ToolError("exponent too large")
            return _BIN[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
            return _UNARY[type(node.op)](ev(node.operand))
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id in _FUNCS
            and not node.keywords
        ):
            return _FUNCS[node.func.id](*[ev(a) for a in node.args])
        raise ToolError(f"unsupported element: {type(node).__name__}")

    try:
        return ev(tree)
    except ZeroDivisionError as e:
        raise ToolError("division by zero") from e
    except (ValueError, OverflowError, TypeError) as e:
        raise ToolError(str(e)) from e


async def _handle(args: dict[str, Any], _ctx: ToolContext) -> str:
    result = evaluate(str(args["expression"]))
    if isinstance(result, float) and result.is_integer() and abs(result) < 1e15:
        result = int(result)
    return str(result)


calculator_tool = Tool(
    name="calculate",
    description=(
        "Evaluate an arithmetic expression exactly. Use this for every non-trivial calculation instead of "
        "computing in your head. Supports + - * / // % ** (or ^), parentheses, pi, e and the functions "
        "sqrt, log, log10, exp, sin, cos, tan, abs, round, min, max, floor, ceil."
    ),
    input_schema={
        "type": "object",
        "properties": {"expression": {"type": "string", "description": "e.g. 1250 * 1.21 - 300"}},
        "required": ["expression"],
        "additionalProperties": False,
    },
    level=PermissionLevel.AUTONOMOUS,
    handler=_handle,
    category="math",
)
