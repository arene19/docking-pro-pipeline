"""The second redaction pass, on its own.

Pure stdlib — no boto3, no AWS — so the tests that hold the privacy promise
run in every environment, including one where the Lambda's own dependencies
are not installed.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "infra" / "reports"))

import redaction  # noqa: E402

# ------------------------------------------------- the redaction unit itself


@pytest.mark.parametrize(
    "text,gone",
    [
        ("dock CC(=O)Oc1ccccc1C(=O)O failed", "CC(=O)Oc1ccccc1C(=O)O"),
        ('smiles="c1ccc(cc1)C(=O)O"', "c1ccc(cc1)C(=O)O"),
        ("inchi=InChI=1S/C9H8O4/c1-6(10)13-8-5-3-2-4-7(8)9(11)12", "C9H8O4"),
        ("token: abcdef1234567890", "abcdef1234567890"),
        ("https://x.test/a?key=secretvalue", "secretvalue"),
    ],
)
def test_redact_text_removes(text, gone):
    assert gone not in redaction.redact_text(text)


@pytest.mark.parametrize(
    "text",
    [
        "the docking run finished but the heatmap stayed empty",
        "E3002 ref ABC-123: no poses were produced",
        "finished 20 poses in 41.2 s",
        "Windows 11 Pro 10.0.26200, 16 cpu, 31.7 GB",
    ],
)
def test_redact_text_leaves_a_readable_log_alone(text):
    assert redaction.redact_text(text) == text


def test_redaction_recurses_but_stops_before_a_hostile_nesting_depth():
    deep: dict = {"a": "CC(=O)Oc1ccccc1C(=O)O"}
    for _ in range(40):
        deep = {"a": deep}
    out = redaction.redact_value("a", deep)
    assert "too deeply nested" in json.dumps(out)
    assert "CC(=O)Oc1ccccc1C(=O)O" not in json.dumps(out)
