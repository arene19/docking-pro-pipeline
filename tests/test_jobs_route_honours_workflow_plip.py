"""``workflow.run_enable_plip`` is the PLIP switch; the single-job route ignored it.

``run_defaults.pipeline_options_from_workflow`` reads the key, ``api/batch_routes``
reads it at two sites, ``ui/app.py`` writes it and ``export/methods_export``
documents it as "only the request". ``api/server.py`` had zero occurrences of it:
``_run_options_from_payload`` built the merged workflow dict, took
``post_dock_enforce_hbond`` and ``required_hbond_residues`` out of it, and resolved
PLIP from the body field alone.

What that cost a customer, demonstrated on a real run before this fix was written
(Pro tier, PLIP licensed, ``POST /jobs`` with ``workflow.run_enable_plip: true``):

* ``config_snapshot.yaml`` recorded ``run_enable_plip: true`` -- the request was
  accepted and written down,
* the run did not profile,
* and ``manifest.warnings`` was empty, ``build_run_caveats`` returned ``[]``, and the
  methods paragraph contained **no sentence about interaction profiling at all**.

Not a wrong sentence: a missing one. Nothing was lying. ``_plip_clause`` returns ``""``
when nothing was requested and ``plip_profiled`` was honestly ``False``; both behaved
as designed on a ``plip_requested`` that was false because the request never reached
it. Every disclosure added by #114, #142 and #156 is about a run that *tried*, and this
is a run that never tried.

So these tests assert at the branch point -- what the route's own helpers resolve --
and then carry one case through a real ``run_pipeline`` to ``build_run_caveats``,
because the surface that stayed silent is the one worth guarding.
"""

from __future__ import annotations

import pytest

from docking_pro.export.report_export import build_run_caveats
from docking_pro.workspace.manager import save_station_config

from test_tier_downgrade_disclosure_real_callers import (  # noqa: E402
    _latest_run,
    _plip_downgrade_lines,
    _run_config,
    _run_with_kwargs,
    _seed_station_artifacts,
    academic_station,  # noqa: F401  (fixture)
    pro_station,  # noqa: F401  (fixture)
)


def _payload(**kwargs):
    from docking_pro.api.server import DockJobRequestModel

    base = {
        "ligands": {"lig_a": "CCO"},
        "receptor_name": "TargetA",
        "enable_flexible": False,
        "report_current_only": True,
    }
    base.update(kwargs)
    return DockJobRequestModel(**base)


def _options(payload):
    from docking_pro.api.server import _run_options_from_payload

    return _run_options_from_payload(payload)


def _kwargs(options) -> dict:
    kwargs = options.as_kwargs()
    kwargs.pop("enable_flexible", None)
    return kwargs


# --- the branch point -------------------------------------------------------


def test_omitting_enable_plip_is_not_the_same_as_sending_false(pro_station) -> None:
    """The precedence this fix rests on needs the field to be three-valued.

    While ``enable_plip`` defaulted to ``False`` there was no way to tell "the
    caller said no" from "the caller did not say", and so no way to let the
    workflow key decide without overriding an explicit refusal.
    """
    assert _payload().enable_plip is None
    assert _payload(enable_plip=False).enable_plip is False
    assert _payload(enable_plip=True).enable_plip is True


def test_workflow_key_alone_enables_plip_on_a_licensed_tier(pro_station) -> None:
    station_id, tmp_path = pro_station
    _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config())

    options = _options(_payload(workflow={"run_enable_plip": True}))

    assert options.enable_plip is True, (
        "a Pro job that asked for PLIP in the documented place did not get it"
    )
    assert options.plip_requested is True, (
        "plip_requested is what makes a refusal disclosable; it must carry the "
        "request however the request arrived"
    )


def test_the_station_default_also_counts_as_asking(pro_station) -> None:
    """``ui/app.py`` writes the key into the station config, not into a payload."""
    station_id, tmp_path = pro_station
    _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config(run_enable_plip=True))

    options = _options(_payload())

    assert options.enable_plip is True
    assert options.plip_requested is True


def test_an_explicit_false_still_wins_over_the_workflow_key(pro_station) -> None:
    """Honouring the key must not take away the body field's ability to say no."""
    station_id, tmp_path = pro_station
    _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config(run_enable_plip=True))

    options = _options(_payload(enable_plip=False, workflow={"run_enable_plip": True}))

    assert options.enable_plip is False
    assert options.plip_requested is False, (
        "a caller who explicitly declined PLIP has not been refused anything, so "
        "there is nothing to disclose"
    )


def test_no_one_asked_means_no_request_recorded(pro_station) -> None:
    station_id, tmp_path = pro_station
    _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config())

    options = _options(_payload())

    assert options.enable_plip is False
    assert options.plip_requested is False


def test_the_snapshot_and_the_run_options_cannot_disagree(pro_station) -> None:
    """The defect in one line: the request was recorded and then not executed.

    ``_build_runtime_config`` writes the merged workflow into the config that
    becomes ``config_snapshot.yaml``. If that says PLIP was asked for, the options
    the same payload produces have to agree, or the run folder documents a request
    the run ignored.
    """
    from docking_pro.api.server import _build_runtime_config

    station_id, tmp_path = pro_station
    _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config())

    payload = _payload(workflow={"run_enable_plip": True})
    snapshot_says = bool(_build_runtime_config(payload)["workflow"].get("run_enable_plip"))

    assert snapshot_says is True
    assert _options(payload).plip_requested is snapshot_says


def test_recovery_resolves_a_job_the_same_way_submission_did(pro_station) -> None:
    """``request=payload.model_dump()`` is what job recovery replays.

    Recovery rebuilds the config through ``_build_runtime_config``, which merges the
    station workflow, while the options came from the unmerged request dict. A job
    could therefore come back from recovery with different PLIP and H-bond settings
    from the ones it was submitted with.
    """
    from docking_pro.api.server import _run_options_from_request_dict

    station_id, tmp_path = pro_station
    _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config(run_enable_plip=True))

    payload = _payload()
    recovered = _run_options_from_request_dict(payload.model_dump())

    # Asserted on its own and not only against submission: the two agreeing is
    # also true when both ignore the station default, which is what they did
    # before this fix. Agreement is the invariant; honouring the key is the
    # thing that has to be true for the agreement to be worth anything.
    assert recovered.plip_requested is True
    assert recovered.enable_plip is True
    assert recovered == _options(payload)


# --- and through a real run, to the surface that stayed silent --------------


def test_an_unlicensed_workflow_key_request_reaches_the_run_caveats(academic_station) -> None:
    """The silent case, end to end.

    Academic does not license ``Feature.PLIP``. Before the fix this run produced no
    profile and no caveat, because ``plip_requested`` was false and the orchestrator
    had no refusal to disclose. The run itself is real; only docking and the plots
    are stubbed.
    """
    station_id, tmp_path = academic_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config())
    station_root = tmp_path / "workspaces" / station_id

    options = _options(_payload(workflow={"run_enable_plip": True}))
    plip = _run_with_kwargs(config_path, station_root, _kwargs(options))

    assert not plip.called, "PLIP ran on a tier that does not license Feature.PLIP"

    run_id, manifest = _latest_run(station_root)
    disclosures = _plip_downgrade_lines(manifest.get("warnings") or [])
    assert disclosures, (
        "a job asked for PLIP through workflow.run_enable_plip, lost it to the tier "
        f"gate, and the manifest says nothing: {manifest.get('warnings') or []!r}"
    )
    assert _plip_downgrade_lines(build_run_caveats(run_id).get("warnings") or []), (
        "the refusal does not reach the Run Caveats every export surface reads"
    )


def test_a_licensed_workflow_key_request_profiles_and_adds_no_caveat(pro_station) -> None:
    """The fix must not buy disclosure by refusing runs or warning about nothing."""
    station_id, tmp_path = pro_station
    config_path = _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config())
    station_root = tmp_path / "workspaces" / station_id

    options = _options(_payload(workflow={"run_enable_plip": True}))
    plip = _run_with_kwargs(config_path, station_root, _kwargs(options))

    assert plip.called, "a licensed job that asked for PLIP did not profile"
    _run_id, manifest = _latest_run(station_root)
    assert not _plip_downgrade_lines(manifest.get("warnings") or [])


@pytest.mark.parametrize("asked", [True, False])
def test_the_body_field_keeps_working_exactly_as_before(pro_station, asked: bool) -> None:
    """Nothing above may change what an existing caller sending the field gets."""
    station_id, tmp_path = pro_station
    _seed_station_artifacts(station_id, tmp_path)
    save_station_config(station_id, _run_config())

    options = _options(_payload(enable_plip=asked))

    assert options.enable_plip is asked
    assert options.plip_requested is asked


def _flag_payload(**kwargs):
    from docking_pro.api.server import DockJobRequestModel

    return DockJobRequestModel(ligands={"lig_a": "CCO"}, receptor_name="TargetA", **kwargs)


def test_single_job_route_honours_the_other_workflow_run_keys(pro_station) -> None:
    """KNOWN-PROBLEMS #178: flexible / re-protonation / report-scope follow workflow.run_*."""
    from docking_pro.api.server import _run_options_from_request_dict

    payload = _flag_payload(
        workflow={
            "run_enable_flexible": False,
            "run_force_reprotonation": True,
            "run_report_current_only": False,
        }
    )
    options = _options(payload)
    assert options.enable_flexible is False
    assert options.force_reprotonation is True
    assert options.report_all is True
    recovered = _run_options_from_request_dict(payload.model_dump())
    assert (recovered.enable_flexible, recovered.force_reprotonation, recovered.report_all) == (
        False,
        True,
        True,
    )


def test_an_explicit_request_value_beats_the_workflow_key(pro_station) -> None:
    payload = _flag_payload(
        enable_flexible=True,
        force_reprotonation=False,
        report_current_only=True,
        workflow={
            "run_enable_flexible": False,
            "run_force_reprotonation": True,
            "run_report_current_only": False,
        },
    )
    options = _options(payload)
    assert (options.enable_flexible, options.force_reprotonation, options.report_all) == (
        True,
        False,
        False,
    )


def test_with_nothing_said_the_documented_defaults_apply(pro_station) -> None:
    options = _options(_flag_payload())
    assert (options.enable_flexible, options.force_reprotonation, options.report_all) == (
        True,
        False,
        False,
    )
