"""A record's cross-reference id is limited to ``[A-Z0-9_]+``, never ``VOID`` (§1.3)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from gedcom import Document, Submitter, ValidationError, dumps, validate
from gedcom.cli import main
from gedcom.xref import XrefError

_BAD_IDS = ["F6a", "f1", "A-1", "A.1", "A 1", "@I1@", "É1", "\u0661", "I1\n", "", "VOID"]


@pytest.mark.parametrize("xref_id", _BAD_IDS)
def test_validate_reports_forbidden_id(xref_id: str) -> None:
    messages = validate(Document(records=[Submitter("A", xref_id=xref_id)]), strict=False)
    assert len(messages) == 1
    assert "invalid cross-reference id" in messages[0]


@pytest.mark.parametrize("xref_id", ["I1", "F6A", "_X", "1", "VOID1"])
def test_validate_accepts_permitted_id(xref_id: str) -> None:
    assert validate(Document(records=[Submitter("A", xref_id=xref_id)])) == []


def test_writer_refuses_forbidden_id_in_strict_mode() -> None:
    with pytest.raises(ValidationError, match="invalid cross-reference id"):
        dumps(Document(records=[Submitter("A", xref_id="F6a")]))


def test_writer_refuses_forbidden_id_in_lenient_mode() -> None:
    doc = Document(records=[Submitter("A", xref_id="F6a")])
    with pytest.warns(UserWarning), pytest.raises(XrefError, match="invalid cross-reference id"):
        dumps(doc, strict=False)


def _authoring(tmp_path: Path) -> str:
    path = tmp_path / "in.json"
    path.write_text(json.dumps({"families": [{"xref": "F6a"}]}), encoding="utf-8")
    return str(path)


def test_cli_validate_fails_on_lowercase_xref(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["validate", _authoring(tmp_path)]) == 1
    assert "invalid cross-reference id @F6a@" in capsys.readouterr().err


@pytest.mark.parametrize("flags", [[], ["--lenient"]])
def test_cli_build_refuses_lowercase_xref(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], flags: list[str]
) -> None:
    out = tmp_path / "out.ged"
    assert main(["build", _authoring(tmp_path), "-o", str(out), *flags]) == 1
    assert "invalid cross-reference id @F6a@" in capsys.readouterr().err
    assert not out.exists()
