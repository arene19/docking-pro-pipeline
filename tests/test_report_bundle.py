"""What a bug report may and may not carry.

The first group is the promise the whole feature rests on: a lab's structures,
SMILES and compound names do not leave the PC. Those tests are written to fail
loudly — they look for the actual molecule name in the actual bytes that would
be posted, not for a flag saying redaction ran.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

import pytest

from docking_pro.api.report_routes import (
    REPORT_SCHEMA,
    MAX_PAYLOAD_BYTES,
    ReportIn,
    build_name_map,
    build_report_payload,
    collect_facts,
    licence_fingerprint,
    local_names,
    log_tail,
    payload_size,
    pseudonymise,
    trim_to_size,
    update_channel,
)

# A deliberately recognisable set: if any of these strings reaches a payload,
# the test says which kind of thing leaked.
LIGAND = "zeta_inhibitor_7"
RECEPTOR = "ACME_TARGET_X1"
STATION = "ProjectHedgehog"
SMILES = "CC(=O)Oc1ccccc1C(=O)O"


@pytest.fixture
def install(tmp_path, monkeypatch):
    """A workspace holding one named ligand, one named receptor and a log."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()

    for sub in ("pdbqt_ligands", "pdbqt_receptors", "proteins/raw", "logs", "workspaces"):
        (tmp_path / sub).mkdir(parents=True, exist_ok=True)
    (tmp_path / "pdbqt_ligands" / f"{LIGAND}.pdbqt").write_text("ATOM\n", encoding="utf-8")
    (tmp_path / "proteins" / "raw" / f"{RECEPTOR}.pdb").write_text("ATOM\n", encoding="utf-8")
    (tmp_path / "workspaces" / STATION).mkdir(parents=True, exist_ok=True)
    (tmp_path / "VERSION").write_text("1.0.5\n", encoding="utf-8")

    log = tmp_path / "logs" / "docking_pro.log"
    log.write_text(
        "\n".join(
            [
                f"2026-12-24 10:00:00 | INFO | prep | [{LIGAND}] generating conformers",
                f'2026-12-24 10:00:01 | INFO | prep | smiles="{SMILES}"',
                f"2026-12-24 10:00:02 | INFO | grid | box for /app/workspaces/{STATION}/proteins/raw/{RECEPTOR}.pdb",
                f"2026-12-24 10:00:03 | ERROR | dock | E3002 ref ABC-123: no poses for {LIGAND} in {RECEPTOR}",
                "2026-12-24 10:00:04 | INFO | api | X-API-Key: sk-live-abcdef123456",
                "2026-12-24 10:00:05 | INFO | net | callback from 192.168.3.44",
                "2026-12-24 10:00:06 | INFO | user | mailto chemist@acme-therapeutics.com",
            ]
        )
        + "\n",
        encoding="utf-8",
    )
    yield tmp_path
    get_project_root.cache_clear()
    clear_paths_cache()


def _payload(**kwargs):
    payload, name_map = build_report_payload(ReportIn(**kwargs))
    return payload, name_map, json.dumps(payload)


# ----------------------------------------------- the promise to the lab


def test_no_ligand_name_reaches_the_payload(install):
    _, _, text = _payload(user_text="it failed")
    assert LIGAND not in text, "a ligand name reached the report"


def test_no_receptor_name_reaches_the_payload(install):
    _, _, text = _payload(user_text="it failed")
    assert RECEPTOR not in text, "a receptor name reached the report"
    assert RECEPTOR.lower() not in text.lower(), "a receptor name reached the report in another case"


def test_no_station_or_project_name_reaches_the_payload(install):
    _, _, text = _payload(user_text="it failed")
    assert STATION not in text, "a project name reached the report"


def test_no_smiles_reaches_the_payload(install):
    _, _, text = _payload(user_text="it failed")
    assert SMILES not in text, "a SMILES reached the report"


def test_a_name_the_user_types_is_pseudonymised_too(install):
    """People put the compound in "what were you doing". That is still a name."""
    _, _, text = _payload(user_text=f"I was docking {LIGAND} against {RECEPTOR} and it failed")
    assert LIGAND not in text
    assert RECEPTOR not in text


def test_a_smiles_the_user_pastes_is_redacted(install):
    _, _, text = _payload(user_text=f'it broke on smiles="{SMILES}"')
    assert SMILES not in text


def test_credentials_ip_addresses_and_emails_do_not_travel_in_the_log(install):
    payload, _, text = _payload()
    joined = "\n".join(payload["log_tail"])
    assert "sk-live-abcdef123456" not in text
    assert "192.168.3.44" not in joined
    assert "chemist@acme-therapeutics.com" not in text


def test_the_log_is_still_worth_reading_after_all_that(install):
    """Redaction that leaves nothing readable is a different kind of failure."""
    payload, _, _ = _payload()
    joined = "\n".join(payload["log_tail"])
    assert "E3002 ref ABC-123" in joined, "the code and ref must survive"
    assert "no poses for" in joined, "the message must survive"
    assert "<ligand-1>" in joined, "the molecule should appear as a token, not vanish"
    assert "10:00:03" in joined, "timestamps must survive"


def test_the_name_map_stays_on_the_machine(install):
    """The map is how the user reads our answer back onto their own names."""
    payload, name_map, text = _payload()
    assert name_map[LIGAND] == "<ligand-1>"
    assert "name_map" not in payload
    for real_name in name_map:
        assert real_name not in text


def test_inputs_are_not_attached_unless_asked(install):
    payload, _, _ = _payload()
    assert payload["inputs_attached"] is False
    payload2, _, _ = _payload(include_inputs=True)
    assert payload2["inputs_attached"] is True


# ------------------------------------------------------- the licence key


def test_the_licence_key_itself_never_travels(install, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", "ARENE-SECRET-KEY-DO-NOT-SEND")
    payload, _, text = _payload()
    assert "ARENE-SECRET-KEY-DO-NOT-SEND" not in text
    assert payload["licence_fingerprint"]
    assert len(payload["licence_fingerprint"]) == 16


def test_the_fingerprint_is_stable_and_differs_per_key(install, monkeypatch):
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", "key-one")
    first = licence_fingerprint()
    assert licence_fingerprint() == first
    monkeypatch.setenv("DOCKING_PRO_LICENSE_KEY", "key-two")
    assert licence_fingerprint() != first


def test_no_licence_means_no_fingerprint(install, monkeypatch):
    monkeypatch.delenv("DOCKING_PRO_LICENSE_KEY", raising=False)
    assert licence_fingerprint() is None
    payload, _, _ = _payload()
    assert payload["licence_fingerprint"] is None


# ------------------------------------------------------------- the rest


def test_payload_names_its_schema_and_the_code_and_ref(install):
    payload, _, _ = _payload(code="E3002", ref="ABC-123")
    assert payload["schema"] == REPORT_SCHEMA
    assert payload["code"] == "E3002"
    assert payload["ref"] == "ABC-123"
    assert payload["app_version"] == "1.0.5"
    assert payload["created_at"]


def test_an_over_long_code_is_refused_before_it_reaches_the_builder(install):
    """The model rejects it, so the route answers 422 and nothing is built."""
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        ReportIn(code="<script>alert(1)</script>")


def test_punctuation_in_a_code_or_ref_is_stripped(install):
    payload, _, _ = _payload(code="E30<02>", ref="../etc/pw")
    assert payload["code"] == "E3002"
    assert "/" not in payload["ref"] and "." not in payload["ref"]


def test_only_a_real_address_is_kept_as_reply_to(install):
    assert _payload(reply_to="chemist@acme.com")[0]["reply_to"] == "chemist@acme.com"
    assert _payload(reply_to="not an address")[0]["reply_to"] == ""


def test_facts_describe_the_machine_without_naming_the_user(install):
    facts = collect_facts({"windows_build": "26200", "wsl_version": "2.6.3"})
    assert facts["machine"]["os"]
    assert set(facts["gpu"]) == {"gnina_gpu_env", "wsl_libcuda", "nvidia_dev", "dxg_dev"}
    assert facts["host"]["windows_build"] == "26200"
    assert "wsl" in facts and "is_wsl" in facts["wsl"]


def test_host_facts_from_the_desktop_are_scrubbed_like_everything_else(install):
    facts = collect_facts({"profile": r"C:\Users\jsmith\AppData\Local\AreneDocking"})
    assert "jsmith" not in json.dumps(facts)


def test_channel_defaults_to_stable_and_rejects_anything_else(install, monkeypatch):
    monkeypatch.delenv("DOCKING_PRO_UPDATE_CHANNEL", raising=False)
    assert update_channel() == "stable"
    monkeypatch.setenv("DOCKING_PRO_UPDATE_CHANNEL", "beta")
    assert update_channel() == "beta"
    monkeypatch.setenv("DOCKING_PRO_UPDATE_CHANNEL", "nightly-from-a-blog")
    assert update_channel() == "stable"


def test_an_oversized_report_is_trimmed_from_the_oldest_lines(install):
    """The failure is at the end of the log, so the end is what must survive."""
    payload, _, _ = _payload()
    payload["log_tail"] = [f"line {i} " + "x" * 400 for i in range(20000)]
    assert payload_size(payload) > MAX_PAYLOAD_BYTES
    trimmed = trim_to_size(dict(payload))
    assert payload_size(trimmed) <= MAX_PAYLOAD_BYTES
    assert trimmed["log_truncated"] is True
    assert trimmed["log_tail"][-1] == payload["log_tail"][-1], "the newest line was dropped"


def test_a_missing_log_file_is_not_an_error(tmp_path, monkeypatch):
    """A report about "it does not start" is exactly when there may be no log."""
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, get_project_root

    get_project_root.cache_clear()
    clear_paths_cache()
    assert log_tail({}) == []
    payload, _ = build_report_payload(ReportIn(code="E1020"))
    assert payload["log_tail"] == []
    assert payload["code"] == "E1020"


def test_pseudonymise_replaces_the_longest_name_first():
    """Otherwise "aspirin" inside "aspirin_tautomer_2" leaves a fragment behind."""
    name_map = build_name_map({"ligand": ["aspirin_tautomer_2", "aspirin"]})
    out = pseudonymise("docking aspirin_tautomer_2 and aspirin", name_map)
    assert "aspirin" not in out
    assert out == "docking <ligand-1> and <ligand-2>"


def test_local_names_ignores_names_too_short_to_be_identifying(install):
    """Replacing every two-letter string would turn the log into tokens."""
    (install / "pdbqt_ligands" / "ab.pdbqt").write_text("ATOM\n", encoding="utf-8")
    assert "ab" not in local_names()["ligand"]
    assert LIGAND in local_names()["ligand"]


# ------------------------------------------- structures pasted in free text


@pytest.mark.parametrize(
    "structure",
    [
        "CC(=O)Oc1ccccc1C(=O)O",          # aspirin
        "CN1C=NC2=C1C(=O)N(C(=O)N2C)C",   # caffeine
        "C1CC1N2C=NC3=C2N=CN=C3N",        # a purine-ish ring system
    ],
)
def test_a_bare_structure_in_the_users_words_is_redacted(install, structure):
    """The common case: somebody pastes the compound into "what were you doing"."""
    _, _, text = _payload(user_text=f"this one broke: {structure} thanks")
    assert structure not in text


def test_ordinary_english_is_left_alone(install):
    """Redaction that eats the message defeats the purpose of asking for it."""
    words = "The docking run finished but the interaction heatmap stayed empty afterwards"
    payload, _, _ = _payload(user_text=words)
    assert payload["user_text"] == words


def test_long_chemistry_words_are_not_mistaken_for_structures(install):
    """These look SMILES-ish to a character class; RDKit knows they are not."""
    words = "Caffeine and Acetaminophen in the Pyridine-2-carboxamide series"
    payload, _, _ = _payload(user_text=words)
    for word in ("Caffeine", "Acetaminophen"):
        assert word in payload["user_text"]


def test_a_labelled_smiles_is_still_caught(install):
    _, _, text = _payload(user_text=f'smiles="{SMILES}" is the one')
    assert SMILES not in text
