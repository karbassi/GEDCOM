"""A record's cross-reference id is limited to ``[A-Z0-9_]+``, never ``VOID`` (§1.3)."""

from __future__ import annotations

import json
import re
from pathlib import Path

import pytest

import gedcom
from gedcom import (
    Attribute,
    Document,
    Family,
    Individual,
    Submitter,
    ValidationError,
    XrefError,
    dump_gedzip,
    dumps,
    read_path,
    read_text,
    validate,
)
from gedcom.cli import main
from gedcom.cli.loader import build_document
from gedcom.cli.schema import GUIDE, dialect_schema, json_schema
from gedcom.lines import BannedCharacterError

# Forbidden, but still one unambiguous `@…@` token the reader takes back.
_READABLE_BAD_IDS = ["F6a", "f1", "A-1", "A.1", "É1", "\u0661", "void"]
# Forbidden, and writing them would corrupt the line or null every pointer.
_UNWRITABLE_IDS = ["A 1", "@I1@", "I1\n", "", "VOID"]


@pytest.mark.parametrize("xref_id", _READABLE_BAD_IDS + _UNWRITABLE_IDS)
def test_validate_reports_forbidden_id(xref_id: str) -> None:
    messages = validate(Document(records=[Submitter("A", xref_id=xref_id)]), strict=False)
    assert len(messages) == 1
    assert "invalid cross-reference id" in messages[0]
    assert repr(f"@{xref_id}@") in messages[0]
    assert "\n" not in messages[0]


@pytest.mark.parametrize("xref_id", ["I1", "F6A", "_X", "_", "1", "VOID1", "A" * 500])
def test_validate_accepts_permitted_id(xref_id: str) -> None:
    doc = Document(records=[Submitter("A", xref_id=xref_id)])
    assert validate(doc) == []
    assert f"0 @{xref_id}@ SUBM\n" in dumps(doc)


def test_message_says_which_record() -> None:
    records = [Individual(), Family(), Family(xref_id="F6a")]
    (message,) = validate(Document(records=records), strict=False)
    assert message.startswith("Family record 2: ")


@pytest.mark.parametrize("ids", [["i1"], ["VOID"], ["I1", "I1"]])
def test_bad_id_does_not_hide_structure_issues(ids: list[str]) -> None:
    records = [Individual(xref_id=i, attributes=[Attribute("NCHI", "abc")]) for i in ids]
    messages = validate(Document(records=list(records)), strict=False)
    assert sum("NCHI" in message for message in messages) == len(ids)


def test_writer_refuses_forbidden_id_in_strict_mode() -> None:
    with pytest.raises(ValidationError, match="invalid cross-reference id"):
        dumps(Document(records=[Submitter("A", xref_id="F6a")]))


@pytest.mark.parametrize("xref_id", _READABLE_BAD_IDS)
def test_lenient_writer_warns_and_round_trips_readable_id(xref_id: str) -> None:
    person = Individual(xref_id=xref_id)
    doc = Document(records=[person, Family(xref_id="F1", husband=person)])
    with pytest.warns(UserWarning, match="invalid cross-reference id"):
        text = dumps(doc, strict=False)
    assert f"0 @{xref_id}@ INDI\n" in text
    assert f"1 HUSB @{xref_id}@\n" in text
    with pytest.warns(UserWarning, match="invalid cross-reference id"):
        assert dumps(read_text(text), strict=False) == text


@pytest.mark.parametrize("xref_id", _UNWRITABLE_IDS)
def test_lenient_writer_refuses_unwritable_id(xref_id: str) -> None:
    doc = Document(records=[Submitter("A", xref_id=xref_id)])
    with pytest.warns(UserWarning), pytest.raises(XrefError, match="invalid cross-reference id"):
        dumps(doc, strict=False)


def test_lenient_writer_refuses_control_character_in_id() -> None:
    doc = Document(records=[Submitter("A", xref_id="A\x01")])
    with pytest.warns(UserWarning), pytest.raises(BannedCharacterError):
        dumps(doc, strict=False)


def test_gedzip_follows_the_same_rule(tmp_path: Path) -> None:
    doc = Document(records=[Submitter("A", xref_id="F6a")])
    out = tmp_path / "out.gdz"
    with pytest.raises(ValidationError):
        dump_gedzip(doc, out)
    with pytest.warns(UserWarning):
        dump_gedzip(doc, out, strict=False)
    assert [record.xref_id for record in read_path(out).records] == ["F6a"]


def test_xref_error_is_public() -> None:
    assert "XrefError" in gedcom.__all__


# --- CLI ---------------------------------------------------------------------


def _authoring(tmp_path: Path, document: dict[str, object] | None = None) -> str:
    path = tmp_path / "in.json"
    path.write_text(json.dumps(document or {"families": [{"xref": "F6a"}]}), encoding="utf-8")
    return str(path)


def test_cli_validate_fails_on_lowercase_xref(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main(["validate", _authoring(tmp_path)]) == 1
    assert "Family record 1: invalid cross-reference id '@F6a@'" in capsys.readouterr().err


def test_cli_strict_build_refuses_lowercase_xref(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out.ged"
    assert main(["build", _authoring(tmp_path), "-o", str(out)]) == 1
    assert "invalid cross-reference id '@F6a@'" in capsys.readouterr().err
    assert not out.exists()


def test_cli_lenient_build_warns_and_emits(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    out = tmp_path / "out.ged"
    assert main(["build", _authoring(tmp_path), "-o", str(out), "--lenient"]) == 0
    assert "warning: Family record 1: invalid cross-reference id" in capsys.readouterr().err
    assert "0 @F6a@ FAM" in out.read_text(encoding="utf-8")


def test_cli_failed_lenient_build_still_shows_warnings(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _authoring(tmp_path, {"families": [{"xref": "F6a"}, {"xref": "VOID"}]})
    out = str(tmp_path / "out.ged")
    assert main(["build", source, "--lenient"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "warning: Family record 1" in captured.err
    assert "error: invalid cross-reference id '@VOID@'" in captured.err

    assert main(["build", source, "-o", out, "--lenient", "--json"]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] is False
    assert "@VOID@" in result["error"]["message"]
    assert len(result["warnings"]) == 2


@pytest.mark.parametrize(
    ("document", "suffix", "expected"),
    [
        ({"submitters": [{"xref": "U1", "name": "A\x01"}]}, "ged", "U+0001"),
        (
            {"multimedia": [{"xref": "O1", "files": [{"path": "no.jpg", "form": "image/jpeg"}]}]},
            "gdz",
            "does not exist",
        ),
    ],
)
def test_cli_reports_unwritable_document_without_traceback(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    document: dict[str, object],
    suffix: str,
    expected: str,
) -> None:
    out = str(tmp_path / f"out.{suffix}")
    assert main(["build", _authoring(tmp_path, document), "-o", out, "--json"]) == 1
    assert expected in json.loads(capsys.readouterr().out)["error"]["message"]


def test_cli_reports_unwritable_output_path(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    source = _authoring(tmp_path, {"families": [{"xref": "F1"}]})
    out = str(tmp_path / "missing" / "out.ged")
    assert main(["build", source, "-o", out]) == 2
    assert f"error: cannot access {out}" in capsys.readouterr().err


def test_wrapped_handle_is_the_same_as_the_bare_handle() -> None:
    doc = build_document(
        {"individuals": [{"xref": "@I1@"}], "families": [{"xref": "F1", "husband": "@I1@"}]}
    )
    assert validate(doc) == []
    assert doc.records[0].xref_id == "I1"


def test_schemas_state_the_rule() -> None:
    pattern = json_schema()["$defs"]["handle"]["pattern"]
    for handle in ("I1", "@I1@", "_", "VOID1"):
        assert re.search(pattern, handle)
    for handle in ("F6a", "VOID", "@VOID@", "", "A 1"):
        assert not re.search(pattern, handle)
    for section in dialect_schema()["sections"]:
        assert "A-Z, 0-9, _ only; not VOID" in section["fields"]["xref"]
    assert "not VOID" in GUIDE
