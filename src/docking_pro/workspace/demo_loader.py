"""Demo project onboarding for new Docking Stations."""

from __future__ import annotations

import shutil
from pathlib import Path

import yaml

from docking_pro.logging_config import get_logger
from docking_pro.paths import get_project_root, station_root, validate_station_id
from docking_pro.pipeline.config_utils import save_master_config

logger = get_logger(__name__)


def demo_template_path() -> Path:
    return get_project_root() / "config" / "default.yaml"


def sample_pack_dir() -> Path:
    return get_project_root() / "data" / "examples" / "sample_report_pack"


def load_demo_project(station_id: str, *, include_sample_results: bool = True) -> None:
    """Populate a station with the VKORC1 demo config and optional sample outputs."""
    safe_id = validate_station_id(station_id)

    template = demo_template_path()
    if not template.exists():
        raise FileNotFoundError("Demo template config/default.yaml not found.")

    with open(template, encoding="utf-8") as handle:
        config = yaml.safe_load(handle) or {}

    config["project_name"] = config.get("project_name", "Arene Docking Demo")
    config["demo"] = True
    save_master_config(config, safe_id)

    if include_sample_results:
        pack = sample_pack_dir()
        if pack.is_dir():
            results_root = station_root(safe_id) / "results"
            for source_file in pack.rglob("*"):
                if source_file.is_file():
                    rel_parts = source_file.relative_to(pack).parts
                    target = results_root.joinpath(*rel_parts)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source_file, target)
            logger.info("Loaded sample report pack into station %s", safe_id)
        else:
            logger.info("Sample report pack not found — demo config only for %s", safe_id)


def is_demo_station(station_id: str) -> bool:
    """Return True if the station was populated by load_demo_project.

    Uses an explicit ``demo: true`` marker written into config_master.yaml
    rather than a fragile substring match on the project name, so renaming
    a demo project (or naming a non-demo project "demo") can't misclassify it.
    """
    try:
        safe_id = validate_station_id(station_id)
    except ValueError:
        return False
    config_path = station_root(safe_id) / "config_master.yaml"
    if not config_path.exists():
        return False
    with open(config_path, encoding="utf-8") as handle:
        config = yaml.safe_load(handle) or {}
    return config.get("demo") is True
