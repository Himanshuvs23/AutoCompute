from pathlib import Path

import pytest

from app.agent.tools import build_excel_workbook, create_workspace_file, safe_math
from app.security.redaction import redact_text


def test_safe_math_basic():
    assert safe_math("12*8") == 96
    assert safe_math("(2+3)/5") == 1.0


def test_safe_math_rejects_code():
    with pytest.raises(ValueError):
        safe_math("__import__('os').system('id')")


def test_safe_math_rejects_names():
    with pytest.raises(ValueError):
        safe_math("x + y")


def test_workspace_jail_blocks_traversal(tmp_path: Path):
    with pytest.raises(ValueError):
        create_workspace_file("../../escape.txt", "x", tmp_path)


def test_workspace_file_created(tmp_path: Path):
    p = create_workspace_file("notes/hello.txt", "hi", tmp_path)
    assert p.read_text() == "hi"
    assert tmp_path.resolve() in p.parents or p.parent == tmp_path.resolve() / "notes"


def test_excel_workbook_created(tmp_path: Path):
    p = build_excel_workbook("jobs.xlsx", [{"title": "Eng", "company": "Co"}], workspace_root=tmp_path)
    assert p.exists() and p.stat().st_size > 0


def test_redaction_masks_secrets():
    out = redact_text("mail me at a@b.com key sk-abcdefgh123456 password=hunter2")
    assert out.redactions >= 2
    assert "hunter2" not in out.text
    assert "sk-abcdefgh" not in out.text
