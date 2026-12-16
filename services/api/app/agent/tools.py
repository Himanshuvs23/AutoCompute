"""Server-side deterministic tools.

These run in the cloud (or are mirrored by the daemon for local files):
- safe math via AST whitelist (replaces the legacy `Function()` eval)
- Excel workbook building with openpyxl (career pages -> sheet workflow)
- workspace-jailed file creation (symlinks resolved, allowlisted root)
"""

from __future__ import annotations

import ast
import math
import operator
from pathlib import Path

# ---------------------------------------------------------------------------
# Safe math (AST whitelist — no eval, no Function())
# ---------------------------------------------------------------------------
_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Mod: operator.mod,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _eval_node(node: ast.AST) -> float:
    if isinstance(node, ast.Expression):
        return _eval_node(node.body)
    if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
        return float(node.value)
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval_node(node.left), _eval_node(node.right))
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_eval_node(node.operand))
    raise ValueError("unsupported_expression")


def safe_math(expression: str) -> float:
    if not expression or len(expression) > 200:
        raise ValueError("invalid_expression")
    tree = ast.parse(expression, mode="eval")
    result = _eval_node(tree)
    if math.isnan(result) or math.isinf(result):
        raise ValueError("non_finite_result")
    return result


# ---------------------------------------------------------------------------
# Workspace jail
# ---------------------------------------------------------------------------
def resolve_workspace_path(raw_path: str, workspace_root: Path) -> Path:
    """Resolve `raw_path` strictly inside `workspace_root` (symlinks resolved).

    Raises ValueError on traversal/absolute-escape attempts. Never falls back
    to a broader default path.
    """
    root = workspace_root.expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    candidate = Path(raw_path).expanduser()
    if not candidate.is_absolute():
        candidate = root / candidate
    # Resolve without requiring existence (Python 3.6+ strict=False default).
    resolved = candidate.resolve()
    if resolved != root and root not in resolved.parents:
        raise ValueError("path_escapes_workspace")
    return resolved


def create_workspace_file(raw_path: str, content: str, workspace_root: Path) -> Path:
    target = resolve_workspace_path(raw_path, workspace_root)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return target


# ---------------------------------------------------------------------------
# Excel builder (openpyxl) — career pages / demo data workflow
# ---------------------------------------------------------------------------
def build_excel_workbook(
    output_path: str,
    rows: list[dict],
    *,
    workspace_root: Path,
    sheet_title: str = "Jobs",
) -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    target = resolve_workspace_path(output_path, workspace_root)
    target.parent.mkdir(parents=True, exist_ok=True)

    wb = Workbook()
    ws = wb.active
    ws.title = sheet_title[:31]
    headers = list(rows[0].keys()) if rows else ["title", "company", "location", "url"]
    header_fill = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
    header_font = Font(color="FFFFFF", bold=True)
    for col, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.fill = header_fill
        cell.font = header_font
        ws.column_dimensions[get_column_letter(col)].width = max(14, min(48, len(str(h)) + 8))
    for r_idx, row in enumerate(rows, start=2):
        for c_idx, h in enumerate(headers, start=1):
            ws.cell(row=r_idx, column=c_idx, value=row.get(h, ""))
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    wb.save(target)
    return target
