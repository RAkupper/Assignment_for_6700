"""Every function, method and class in the package has a docstring.

ruff's D rules skip private names; the course asks for every one, so this checks
the rest.
"""

import ast
from pathlib import Path

SRC = Path(__file__).parents[1] / "src"
DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)


def test_every_definition_has_a_docstring() -> None:
    missing = [
        f"{path.relative_to(SRC)}:{node.lineno} {node.name}"
        for path in sorted(SRC.rglob("*.py"))
        for node in ast.walk(ast.parse(path.read_text()))
        if isinstance(node, DEFINITIONS) and not ast.get_docstring(node)
    ]
    assert missing == []
