"""Excel builder (daemon copy) — openpyxl, workspace-jailed output.

Deterministic `.xlsx` generation on the user's machine (native layer),
then the workbook is opened in Excel/Numbers for a visual verify step.
"""

from __future__ import annotations

from pathlib import Path

from autocompute_daemon.terminal import resolve_workspace_path


def build_excel(path: str, rows: list[dict], *, workspace_root: Path,
                sheet_title: str = "Jobs") -> Path:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    from openpyxl.utils import get_column_letter

    target = resolve_workspace_path(path, workspace_root)
    target.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()
    ws = wb.active
    ws.title = sheet_title[:31]
    headers = list(rows[0].keys()) if rows else ["title", "company", "location", "url"]
    fill = PatternFill(start_color="1F4E79", end_color="1F4E79", fill_type="solid")
    font = Font(color="FFFFFF", bold=True)
    for col, h in enumerate(headers, start=1):
        cell = ws.cell(row=1, column=col, value=h)
        cell.fill = fill
        cell.font = font
        ws.column_dimensions[get_column_letter(col)].width = max(14, min(48, len(str(h)) + 8))
    for r, row in enumerate(rows, start=2):
        for c, h in enumerate(headers, start=1):
            ws.cell(row=r, column=c, value=row.get(h, ""))
    ws.freeze_panes = "A2"
    ws.auto_filter.ref = ws.dimensions
    wb.save(target)
    return target
