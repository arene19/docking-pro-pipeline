"""The configuration handed to PoseBusters - what we pay to compute.

Separate from ``test_pose_validity.py`` because that module is skipped wherever
PoseBusters is not installed, and none of this needs it: the pruning is a pure
function over a configuration mapping, which is the point of having split it
out of the call site. It therefore runs on a developer's host as well as in the
container, where the measured behaviour it guards actually shows up.
"""

from __future__ import annotations

import pytest


# ---------------------------------------------------------------------------
# The configuration handed to PoseBusters: pay for what is read, nothing else
# ---------------------------------------------------------------------------


def _stock_like_config() -> dict:
    """A config shaped like PoseBusters' own ``mol``, with its real columns."""
    return {
        "tests": {"mol_pred_loaded": True},
        "modules": [
            {
                "name": "loading",
                "function": "loading",
                "chosen_binary_test_output": ["mol_pred_loaded"],
            },
            {
                "name": "sanity",
                "function": "sanity",
                "chosen_binary_test_output": [
                    "sanitization",
                    "all_atoms_connected",
                    "no_radicals",
                ],
            },
            {
                "name": "distance_geometry",
                "function": "distance_geometry",
                "chosen_binary_test_output": [
                    "bond_lengths",
                    "bond_angles",
                    "internal_steric_clash",
                ],
            },
            {
                "name": "flatness",
                "function": "flatness",
                "chosen_binary_test_output": [
                    "aromatic_ring_flatness",
                    "double_bond_flatness",
                    "non-aromatic_ring_non-flatness",
                ],
            },
            {
                "name": "energy_ratio",
                "function": "energy_ratio",
                "parameters": {"n_confs": 50},
                "chosen_binary_test_output": ["energy_ratio_passes"],
            },
        ],
    }


def test_the_energy_module_is_dropped_because_its_column_is_discarded() -> None:
    """Measured on 2026-12-28: eleven conformer-generation failures at ~60 s
    each, seventeen minutes of a twenty-minute validity pass, all of it
    computing ``internal_energy`` - a column this module has always discarded on
    purpose."""
    from docking_pro.pipeline.pose_validity import prune_unread_energy_modules

    pruned = prune_unread_energy_modules(_stock_like_config())
    assert pruned is not None
    names = [module["name"] for module in pruned["modules"]]
    assert names == ["loading", "sanity", "distance_geometry", "flatness"]
    # Everything else about the config is carried through untouched.
    assert pruned["tests"] == {"mol_pred_loaded": True}


def test_pruning_never_drops_a_module_whose_output_is_read() -> None:
    """Fail-safe: if a future PoseBusters moves a geometry check into the energy
    module, that module stays, slow or not. Dropping a check silently would be
    far worse than paying for one."""
    from docking_pro.pipeline.pose_validity import prune_unread_energy_modules

    config = _stock_like_config()
    config["modules"][-1]["chosen_binary_test_output"] = [
        "energy_ratio_passes",
        "bond_angles",
    ]
    assert prune_unread_energy_modules(config) is None


def test_pruning_declines_rather_than_guesses() -> None:
    """``None`` means "use the stock configuration unchanged". A pruning that
    cannot be applied confidently is not applied."""
    from docking_pro.pipeline.pose_validity import prune_unread_energy_modules

    config = _stock_like_config()
    config["modules"] = config["modules"][:4]          # nothing to drop
    assert prune_unread_energy_modules(config) is None
    assert prune_unread_energy_modules({}) is None
    assert prune_unread_energy_modules({"modules": "not a list"}) is None
    assert prune_unread_energy_modules({"modules": []}) is None


def test_every_column_the_checker_reads_still_has_a_module(monkeypatch) -> None:
    """The verdict must be unchanged by the pruning: every column in the two
    maps this file reads is still produced by a module that survives."""
    from docking_pro.pipeline import pose_validity

    pruned = pose_validity.prune_unread_energy_modules(_stock_like_config())
    assert pruned is not None
    produced: set[str] = set()
    for module in pruned["modules"]:
        produced |= pose_validity._module_output_names(module)
    wanted = (set(pose_validity._POSEBUSTERS_COLUMN_MAP)
              | set(pose_validity._POSEBUSTERS_LOAD_COLUMNS))
    assert wanted - produced == set(), (
        "pruning removed a module that produces a column the checker reads"
    )


def test_the_stock_config_can_be_restored_with_one_environment_variable(
    monkeypatch,
) -> None:
    from docking_pro.pipeline import pose_validity

    pose_validity._POSEBUSTERS_CONFIG_CACHE.clear()
    monkeypatch.setenv(pose_validity.POSEBUSTERS_FULL_CONFIG_ENV, "1")
    assert pose_validity._posebusters_config() == "mol"
    assert "config" not in pose_validity._POSEBUSTERS_CONFIG_CACHE


def test_without_posebusters_the_config_is_the_stock_string(monkeypatch) -> None:
    """An environment with no PoseBusters must not raise here; the caller's own
    fallback handles the absence."""
    from docking_pro.pipeline import pose_validity

    pose_validity._POSEBUSTERS_CONFIG_CACHE.clear()
    monkeypatch.delenv(pose_validity.POSEBUSTERS_FULL_CONFIG_ENV, raising=False)
    monkeypatch.setattr(
        pose_validity, "logger", pose_validity.logger
    )
    import builtins

    real_import = builtins.__import__

    def _no_posebusters(name, *args, **kwargs):
        if name == "posebusters":
            raise ImportError("no posebusters in this environment")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", _no_posebusters)
    assert pose_validity._posebusters_config() == "mol"
    pose_validity._POSEBUSTERS_CONFIG_CACHE.clear()
