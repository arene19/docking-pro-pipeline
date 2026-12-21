"""Review summary PR 16 (Streamlit permissions): 15#1, 15#3, 15#5.

The Streamlit rollback path still ships (``docker compose --profile streamlit``),
so these findings still apply. 15#3 and 15#5 are exercised directly; the
Streamlit widget gates of 15#1 are checked in the source, as the surrounding
``app.py`` tests do.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from docking_pro.licensing.rbac import Role, UserIdentity

APP = Path(__file__).resolve().parents[1] / "src" / "docking_pro" / "ui" / "app.py"


def _app_source() -> str:
    return APP.read_text(encoding="utf-8")


def _block(src: str, start: str, end: str) -> str:
    i = src.index(start)
    return src[i : src.index(end, i)]


# ── 15#1: Fresh/Replace and cache-clear ask the N-017 permission ────────────


def test_results_policy_options_are_gated() -> None:
    src = _app_source()
    radio = _block(src, 'results_policy = st.radio(', 'key=sk("results_policy")')
    assert "options=list(RESULTS_POLICIES) if may_remove_results else [DEFAULT_RESULTS_POLICY]" in radio
    assert "index=_safe_results_policy_index(workflow_cfg) if may_remove_results else 0" in radio
    assert "may_remove_results = _can_remove_results()" in src


def test_cache_clear_button_asks_permission_first() -> None:
    src = _app_source()
    handler = _block(src, 'if st.button("Clear selected cache"', "clear_ligand_cache(")
    assert handler.index("if not _can_remove_results():") < handler.index("elif not cache_names:")


def test_archive_expander_and_config_writer_share_one_check() -> None:
    src = _app_source()
    assert "def _can_remove_results() -> bool:" in src
    expander = _block(src, "def _render_archive_expander()", "archivable = find_archivable_results()")
    assert "if not _can_remove_results():" in expander
    # Second layer: a stale or crafted policy cannot reach the run.
    writer = _block(src, 'requested_policy = results_policy if results_policy', 'workflow["results_policy"] = requested_policy')
    assert "if requested_policy != DEFAULT_RESULTS_POLICY and not _can_remove_results():" in writer
    assert "requested_policy = DEFAULT_RESULTS_POLICY" in writer


# ── 15#3: Station Access only acts on Save, diffed against a snapshot ───────


class _Col:
    def __init__(self, recorder: dict) -> None:
        self.recorder = recorder

    def markdown(self, *_a, **_k) -> None:
        return None

    def caption(self, text: str = "") -> None:
        self.recorder.setdefault("captions", []).append(text)

    def multiselect(self, *_a, **kwargs):
        self.recorder["default"] = list(kwargs.get("default") or [])
        return self.recorder["selected"]

    def button(self, *_a, **_k) -> bool:
        return bool(self.recorder.get("save_clicked"))


def _render_access_panel(*, granted, snapshot_seed, selected, save_clicked):
    """Render the panel once with a given session state and widget value."""
    recorder = {"selected": list(selected), "save_clicked": save_clicked}
    session: dict[str, object] = dict(snapshot_seed)
    st_mock = MagicMock()
    st_mock.session_state = session
    st_mock.columns.side_effect = lambda spec: [_Col(recorder) for _ in range(len(spec))]

    with (
        patch("docking_pro.ui.components.user_management.st", st_mock),
        patch("docking_pro.ui.components.user_management.current_identity",
              return_value=UserIdentity(email="admin@example.com", role=Role.ADMIN)),
        patch("docking_pro.ui.components.user_management.can", return_value=True),
        patch("docking_pro.ui.components.user_management.list_stations",
              return_value=[{"id": "s1"}, {"id": "s2"}, {"id": "s3"}]),
        patch("docking_pro.ui.components.user_management.list_users",
              return_value=[{"email": "chemist@example.com", "role": Role.CHEMIST.value}]),
        patch("docking_pro.ui.components.user_management.list_granted_station_ids",
              return_value=list(granted)),
        patch("docking_pro.ui.components.user_management.grant_station_access") as grant,
        patch("docking_pro.ui.components.user_management.revoke_station_access") as revoke,
        patch("docking_pro.ui.components.user_management._record_admin_event"),
        patch("docking_pro.ui.components.user_management._refresh_user_management_widgets"),
    ):
        from docking_pro.ui.components.user_management import render_station_access_panel

        render_station_access_panel()
    return grant, revoke, session, recorder


def _snapshot_key(session: dict) -> str:
    keys = [k for k in session if str(k).endswith("__snapshot")]
    assert len(keys) == 1, session
    return keys[0]


def test_a_rerun_with_a_new_grant_revokes_nothing(station_free=None) -> None:
    """The widget was created with [s1]; s2 was granted elsewhere afterwards.

    On the old code this rerun compared the stale widget value [s1] with the
    fresh grants {s1, s2} and revoked s2 with no button press.
    """
    _, _, session, _ = _render_access_panel(
        granted=["s1"], snapshot_seed={}, selected=["s1"], save_clicked=False
    )
    snapshot_state = {_snapshot_key(session): ["s1"]}

    grant, revoke, _s, recorder = _render_access_panel(
        granted=["s1", "s2"],
        snapshot_seed=snapshot_state,
        selected=["s1"],
        save_clicked=False,
    )
    revoke.assert_not_called()
    grant.assert_not_called()
    assert any("s2" in text for text in recorder.get("captions", []))


def test_no_write_happens_until_save_is_pressed() -> None:
    grant, revoke, _session, _rec = _render_access_panel(
        granted=["s1"], snapshot_seed={}, selected=["s1", "s3"], save_clicked=False
    )
    grant.assert_not_called()
    revoke.assert_not_called()


def test_save_applies_only_the_difference_against_the_snapshot() -> None:
    """s2 arrived after the widget was created: Save must not revoke it."""
    seeded = {}
    _, _, session, _ = _render_access_panel(
        granted=["s1"], snapshot_seed=seeded, selected=["s1"], save_clicked=False
    )
    snapshot_state = {_snapshot_key(session): ["s1"]}

    grant, revoke, _session2, recorder = _render_access_panel(
        granted=["s1", "s2"],
        snapshot_seed=snapshot_state,
        selected=["s1", "s3"],
        save_clicked=True,
    )
    assert recorder["default"] == ["s1"]
    grant.assert_called_once()
    assert grant.call_args[0][1] == "s3"
    revoke.assert_not_called()
    assert any("s2" in text for text in recorder.get("captions", []))


def test_save_still_revokes_what_the_admin_deselected() -> None:
    _, _, session, _ = _render_access_panel(
        granted=["s1", "s2"], snapshot_seed={}, selected=["s1", "s2"], save_clicked=False
    )
    snapshot_state = {_snapshot_key(session): ["s1", "s2"]}

    grant, revoke, _s, _rec = _render_access_panel(
        granted=["s1", "s2"], snapshot_seed=snapshot_state, selected=["s1"], save_clicked=True
    )
    revoke.assert_called_once()
    assert revoke.call_args[0][1] == "s2"
    grant.assert_not_called()


# ── 15#5: an upload replaces the stored receptor only after it validates ───


@pytest.fixture()
def station(monkeypatch, tmp_path):
    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    from docking_pro.paths import clear_paths_cache, rel

    clear_paths_cache()
    custom = rel("proteins", "custom")
    custom.mkdir(parents=True, exist_ok=True)
    yield custom
    clear_paths_cache()


GOOD_PDB = (
    b"ATOM      1  N   ALA A   1      11.104   6.134  -6.504  1.00  0.00           N\n"
    b"ATOM      2  CA  ALA A   1      11.639   6.071  -5.147  1.00  0.00           C\n"
    b"ATOM      3  C   ALA A   1      13.146   6.199  -5.153  1.00  0.00           C\n"
    b"END\n"
)


def _reject(_path):
    return False, "No ATOM/HETATM records found."


def _accept(_path):
    return True, "Valid PDB file"


def test_rejected_upload_leaves_the_existing_receptor_untouched(station) -> None:
    from docking_pro.pipeline.protein_prep import save_uploaded_receptor

    target = station / "TARGET_A.pdb"
    target.write_bytes(GOOD_PDB)

    with pytest.raises(ValueError):
        save_uploaded_receptor(b"not a pdb\n", "bad.pdb", target_name="TARGET_A", validate=_reject)

    assert target.read_bytes() == GOOD_PDB
    assert list(station.glob("*.incoming")) == []


def test_accepted_upload_replaces_the_receptor(station) -> None:
    from docking_pro.pipeline.protein_prep import save_uploaded_receptor

    target = station / "TARGET_A.pdb"
    target.write_bytes(b"ATOM  old\n")

    saved = save_uploaded_receptor(
        GOOD_PDB, "new.pdb", target_name="TARGET_A", validate=_accept
    )

    assert Path(saved) == target
    assert target.read_bytes() == GOOD_PDB
    assert list(station.glob("*.incoming")) == []


def test_real_validator_rejects_a_truncated_upload(station) -> None:
    """End to end with the shipped validator, not a stub."""
    from docking_pro.ui.components.receptor_input import _accept_upload
    from docking_pro.pipeline.protein_prep import save_uploaded_receptor

    target = station / "TARGET_A.pdb"
    target.write_bytes(GOOD_PDB)

    with pytest.raises(ValueError):
        save_uploaded_receptor(
            b"HEADER    truncated text export\n",
            "bad.pdb",
            target_name="TARGET_A",
            validate=_accept_upload,
        )

    assert target.read_bytes() == GOOD_PDB


def test_receptor_input_validates_and_writes_each_upload_once() -> None:
    src = (
        Path(__file__).resolve().parents[1]
        / "src" / "docking_pro" / "ui" / "components" / "receptor_input.py"
    ).read_text(encoding="utf-8")
    call = _block(src, "saved = save_uploaded_receptor(", "except ValueError")
    assert "validate=_accept_upload" in call
    guard = _block(src, 'token = str(getattr(uploaded, "file_id"', "saved = save_uploaded_receptor(")
    assert 'cached.get("token") == token' in guard
