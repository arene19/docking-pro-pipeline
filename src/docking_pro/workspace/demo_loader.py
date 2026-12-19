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


DEMO_STATION_NAME = "Arene Demo"


class DemoStationNeeded(RuntimeError):
    """The demo needs a fresh station, and this caller may not create one."""


def _demo_template_config() -> dict:
    """The config a new station is seeded from, or {} when there is none."""
    template = demo_template_path()
    if not template.exists():
        return {}
    try:
        with open(template, encoding="utf-8") as handle:
            return yaml.safe_load(handle) or {}
    except (OSError, yaml.YAMLError):
        return {}


def station_has_user_content(station_id: str) -> bool:
    """True when a station holds work that loading the demo would destroy.

    05#3: ``load_demo_project`` replaces ``config_master.yaml`` wholesale and
    copies the sample pack over ``results/``, so every receptor, ligand, binding
    box, docking parameter and report in the station is lost. Callers use this
    to send the demo to a station of its own instead.

    What counts is work *the user* put there, which is not the same as a
    non-empty library: ``create_station`` seeds every new station from the same
    ``config/default.yaml`` the demo loads, so a brand-new station already lists
    the sample receptor and ligands. An entry is therefore the user's only when
    it differs from that template — a target they added or renamed, a binding
    box or activity flag they changed, a docking parameter they tuned — or when
    anything at all has been written under ``results/``.
    """
    try:
        safe_id = validate_station_id(station_id)
    except ValueError:
        # An unusable id is not a station to overwrite; treat it as occupied so
        # no caller takes the destructive path on it.
        return True

    results_root = station_root(safe_id) / "results"
    try:
        if any(path.is_file() for path in results_root.rglob("*")):
            return True
    except OSError:
        return True

    try:
        from docking_pro.pipeline.config_utils import load_master_config

        config = load_master_config(safe_id) or {}
    except Exception:
        # A config that cannot be read may still hold the user's work, and a
        # demo load would overwrite it either way.
        logger.warning("Could not read config for station %s; treating it as populated", safe_id)
        return True

    template = _demo_template_config()
    for section in ("receptors", "ligands"):
        entries = config.get(section) or {}
        seeded = template.get(section) or {}
        for name, entry in entries.items():
            if name not in seeded or entry != seeded[name]:
                return True

    station_params = config.get("docking_params") or {}
    seeded_params = template.get("docking_params") or {}
    for key, value in station_params.items():
        if key not in seeded_params or value != seeded_params[key]:
            return True

    return False


def _free_demo_station_name(base: str = DEMO_STATION_NAME) -> str:
    """A demo station name no station is using yet."""
    from docking_pro.workspace.manager import sanitize_station_id

    for attempt in range(1, 51):
        name = base if attempt == 1 else f"{base} {attempt}"
        if not station_root(sanitize_station_id(name)).exists():
            return name
    raise RuntimeError("Could not find an unused name for a demo station")


def create_demo_station(*, include_sample_results: bool = True, name: str | None = None) -> str:
    """Create a station of its own and load the demo project into it.

    Returns the new station's id. Nothing outside the new station is touched.
    """
    from docking_pro.workspace.manager import create_station

    station_name = name or _free_demo_station_name()
    station_id = create_station(
        station_name,
        "Example project: VKORC1 with warfarin and aspirin, plus sample results.",
    )
    load_demo_project(station_id, include_sample_results=include_sample_results)
    logger.info("Created demo station %s rather than overwriting an existing one", station_id)
    return station_id


def resolve_demo_target(
    station_id: str,
    *,
    include_sample_results: bool = True,
    allow_create: bool = True,
) -> tuple[str, bool]:
    """Load the demo without ever destroying a user's work.

    Loads into ``station_id`` when that station is empty; otherwise creates a
    fresh demo station and loads there. Returns ``(station_id, created_new)``.
    Raises :class:`DemoStationNeeded` when a fresh station is required but
    ``allow_create`` is False, so the caller can tell the user rather than
    overwrite anything.
    """
    safe_id = validate_station_id(station_id)
    if not station_has_user_content(safe_id):
        load_demo_project(safe_id, include_sample_results=include_sample_results)
        return safe_id, False
    if not allow_create:
        raise DemoStationNeeded(
            "This station already has your own targets, compounds or results. "
            "Loading the example would replace them, so it needs a station of its own — "
            "ask an administrator to create one, or open an empty station first."
        )
    return create_demo_station(include_sample_results=include_sample_results), True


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
