"""The catalogue is data with three consumers; these tests keep them in step.

The consumers are the Python API, the Rust desktop shell (which embeds the same
JSON) and docs/ERROR_CODES.md (generated from it). The failure this guards
against is the ordinary one: somebody adds a code in Python, the Rust table is
not updated, and six months later a user quotes a code that means one thing to
them and another to us.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from docking_pro.errors import (
    CATALOGUE_PATH,
    UNEXPECTED_CODE,
    AreneError,
    all_codes,
    catalogue,
    help_url,
    log_error,
    new_ref,
)

REPO_ROOT = Path(__file__).resolve().parents[1]

_VALID_AREAS = {"startup", "prep", "docking", "analysis", "export", "licence", "unexpected"}
_RANGE_BY_AREA = {
    "startup": "1",
    "prep": "2",
    "docking": "3",
    "analysis": "4",
    "export": "4",
    "licence": "5",
    "unexpected": "9",
}


# --------------------------------------------------------------- the catalogue


def test_catalogue_is_valid_json_with_a_schema_version():
    raw = json.loads(CATALOGUE_PATH.read_text(encoding="utf-8"))
    assert raw["schema_version"] == 1
    assert isinstance(raw["codes"], dict)
    assert raw["codes"], "the catalogue is empty"


@pytest.mark.parametrize("code", sorted(all_codes()))
def test_every_code_is_well_formed(code):
    entry = all_codes()[code]
    assert re.fullmatch(r"E\d{4}", code), f"{code} is not E####"
    assert entry["title"].strip(), f"{code} has no title"
    assert entry["hint"].strip(), f"{code} has no hint"
    assert entry["area"] in _VALID_AREAS, f"{code} has area {entry['area']!r}"
    assert 100 <= int(entry["status"]) <= 599, f"{code} has status {entry['status']!r}"
    assert entry.get("since"), f"{code} does not say which version it appeared in"


@pytest.mark.parametrize("code", sorted(all_codes()))
def test_code_number_matches_its_area(code):
    """E2xxx is preparation, E3xxx is docking, and so on.

    The ranges are the only thing that makes a bare code readable in a report
    subject line before anyone looks it up.
    """
    entry = all_codes()[code]
    expected = _RANGE_BY_AREA[entry["area"]]
    assert code[1] == expected, f"{code} is in area {entry['area']} but numbered E{code[1]}xxx"


@pytest.mark.parametrize("code", sorted(all_codes()))
def test_hint_stands_on_its_own(code):
    """A hint must be an instruction, not a restatement of the title.

    Start-up codes fire when there is no help page and possibly no network, so
    the hint is all the user gets.
    """
    entry = all_codes()[code]
    hint = entry["hint"].strip()
    assert len(hint) > 30, f"{code}: the hint is too short to help"
    assert hint != entry["title"].strip(), f"{code}: the hint just repeats the title"
    assert hint[0].isupper(), f"{code}: the hint should read as a sentence"
    assert hint.endswith((".", "!")), f"{code}: the hint should read as a sentence"


def test_unexpected_code_exists_because_everything_falls_back_to_it():
    assert UNEXPECTED_CODE in all_codes()


def test_retired_codes_are_never_live():
    raw = json.loads(CATALOGUE_PATH.read_text(encoding="utf-8"))
    retired = {c for c, e in raw["codes"].items() if e.get("retired")}
    assert retired.isdisjoint(set(all_codes())), "a retired code is still being served"
    assert set(catalogue()["retired"]) == retired


def test_legacy_names_from_open_bat_are_unique():
    """open.bat's names map onto codes one-for-one, so an old launch.log still reads."""
    legacy = [e["legacy"] for e in all_codes().values() if e.get("legacy")]
    assert len(legacy) == len(set(legacy)), "two codes claim the same open.bat name"


def test_every_open_bat_failure_name_has_a_code():
    """Every coded failure open.bat can produce exists in the catalogue.

    open.bat is the Docker route's launcher and is still shipped; the plan moves
    its names here, so a report from a Docker customer resolves to a code too.
    """
    open_bat = REPO_ROOT / "open.bat"
    if not open_bat.exists():
        pytest.skip("open.bat is not in this checkout")
    names = set(re.findall(r'call :fail "([A-Z0-9_]+)"', open_bat.read_text(encoding="utf-8", errors="replace")))
    covered = {e["legacy"] for e in all_codes().values() if e.get("legacy")}
    assert names <= covered, f"open.bat failures with no code: {sorted(names - covered)}"


# --------------------------------------------------------------- AreneError


def test_raising_a_code_carries_title_hint_and_a_reference():
    err = AreneError("E2021", detail="RDKit returned no conformer for lig_7")
    assert err.code == "E2021"
    assert err.title
    assert err.hint
    assert re.fullmatch(r"[23456789A-HJKMNP-Z]{3}-[23456789A-HJKMNP-Z]{3}", err.ref)
    assert err.status_code == all_codes()["E2021"]["status"]


def test_unknown_code_becomes_unexpected_but_records_what_was_asked_for():
    err = AreneError("E0000", detail="typo")
    assert err.code == UNEXPECTED_CODE
    assert err.requested_code == "E0000"


def test_payload_withholds_the_detail_by_default():
    """The detail is written for us and can name a path on disk.

    The user gets the ref instead, which is how they hand us the detail.
    """
    err = AreneError("E3002", detail="/home/arene/workspaces/acme/secret_target.pdbqt")
    payload = err.to_payload()
    assert "detail" not in payload
    assert set(payload) >= {"code", "title", "hint", "ref"}
    assert "secret_target" not in json.dumps(payload)
    assert err.to_payload(include_detail=True)["detail"].endswith(".pdbqt")


def test_references_do_not_use_ambiguous_characters():
    """0/O and 1/I/L are what people mistype reading a ref into an email."""
    refs = "".join(new_ref() for _ in range(300)).replace("-", "")
    assert not set(refs) & set("01OIL")


def test_references_are_unique_enough_to_find_one_report():
    """Up to two chance collisions are allowed: one is not a defect in the refs.

    A ref is six characters from a 31-letter alphabet (887,503,681 values), so
    2000 random draws contain a repeat in about 1 run in 440 (birthday bound,
    computed, not measured). The pro leg of CI run 53121199753 got 1999 unique
    of 2000, which is exactly one repeat. Three or more repeats is about 2e-9;
    a three-character ref repeats about 65 times (measured 63), so the test still fails on the
    defect it guards.
    """
    assert len({new_ref() for _ in range(2000)}) >= 1998


def test_log_message_contains_the_code_and_the_ref_the_user_sees():
    """This is the whole point of the ref: the report quotes it, the log has it."""
    err = AreneError("E3001", detail="vina exited 1", job_id="job_42")
    message = err.log_message()
    assert err.code in message and err.ref in message
    assert "vina exited 1" in message
    assert "job_id=job_42" in message


def test_log_error_wraps_a_plain_exception_as_e9000(caplog):
    logger = __import__("logging").getLogger("test_error_catalogue")
    with caplog.at_level("ERROR"):
        wrapped = log_error(logger, ValueError("something odd"))
    assert wrapped.code == UNEXPECTED_CODE
    assert wrapped.ref in caplog.text
    assert "ValueError: something odd" in caplog.text


def test_log_error_passes_an_arene_error_through_unchanged():
    logger = __import__("logging").getLogger("test_error_catalogue")
    err = AreneError("E4011")
    assert log_error(logger, err) is err


def test_no_help_link_while_no_documentation_host_is_set():
    """Better no link than a link to a domain we do not own yet."""
    if catalogue()["help_base_url"]:
        assert help_url("E9000").endswith("E9000")
    else:
        assert help_url("E9000") is None
        assert "help_url" not in AreneError("E9000").to_payload()


# --------------------------------------------------- the other two consumers


def test_the_desktop_shell_embeds_this_exact_file():
    """Not a copied table: the Rust shell include_str!s the catalogue itself."""
    rust = REPO_ROOT / "desktop" / "src-tauri" / "src" / "errors.rs"
    if not rust.exists():
        pytest.skip("the desktop crate is not in this checkout")
    source = rust.read_text(encoding="utf-8")
    match = re.search(r'include_str!\("([^"]+)"\)', source)
    assert match, "errors.rs no longer embeds the catalogue"
    embedded = (rust.parent / match.group(1)).resolve()
    assert embedded == CATALOGUE_PATH.resolve(), f"errors.rs embeds {embedded}, not the catalogue"


def test_the_codes_the_desktop_raises_exist_in_the_catalogue():
    """The shell's pre-API codes are the ones nobody can look up when they fire."""
    rust = REPO_ROOT / "desktop" / "src-tauri" / "src"
    if not rust.exists():
        pytest.skip("the desktop crate is not in this checkout")
    used = set()
    for path in rust.rglob("*.rs"):
        used |= set(re.findall(r'AreneError::new\("(E\d{4})"', path.read_text(encoding="utf-8")))
    unknown = used - set(all_codes()) - {"E0000"}  # E0000 is the unknown-code test
    assert not unknown, f"the desktop raises codes the catalogue does not define: {sorted(unknown)}"


def test_the_help_page_is_generated_and_current():
    result = subprocess.run(
        [sys.executable, str(REPO_ROOT / "scripts" / "generate_error_docs.py"), "--check"],
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr or result.stdout


@pytest.mark.parametrize("code", sorted(all_codes()))
def test_severity_is_absent_or_an_exempting_class(code):
    """``severity`` lets a fix reach installs outside their update period
    (docking_pro.updates.maintenance), so the field takes only the two values
    that justify that, and absence means ordinary."""
    severity = all_codes()[code].get("severity")
    assert severity in (None, "security", "data-loss"), f"{code} has severity {severity!r}"


def test_e5002_is_retired_because_expiry_no_longer_drops_the_tier():
    """Its hint said the install falls back to Academic when the licence expires.
    Under perpetual licensing that is false; E5004 replaces it."""
    assert "E5002" in catalogue()["retired"]
    assert "E5004" in all_codes() and all_codes()["E5004"]["area"] == "licence"


# Every code that carries a severity, and the severity it carries. EDIT THIS ON
# PURPOSE, IN THE SAME CHANGE THAT TAGS A CODE, AND SAY WHY IN THAT PR.
#
# A severity lets a release reach installs outside their paid update period
# (docking_pro.updates.maintenance). Nothing on a customer's install can check
# that the tag is true: the exemption is a signed vendor promise, not a
# client-verified check. This pin cannot make the vendor honest. What it does is
# turn a quiet relabel - one line in catalogue.json - into a deliberate,
# reviewable edit of this dict, which a reviewer sees beside the fix it claims.
SEVERITY_PINS: dict[str, str] = {}


def test_every_severity_is_pinned_and_no_pin_has_drifted():
    actual = {code: entry["severity"] for code, entry in all_codes().items() if entry.get("severity")}
    assert actual == SEVERITY_PINS, (
        "a code's severity changed without SEVERITY_PINS being edited; tagging a code "
        "security/data-loss lets its fix reach lapsed installs, so it must be deliberate"
    )
