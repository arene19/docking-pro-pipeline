"""Every setting ``product_routes`` reads from the environment must reach the container.

``config/product.example.yaml``, ``docs/SHIPPING_RUNBOOK.md`` and the module's own
docstring tell a lab that ``DOCKING_PRO_UPDATE_CHECK=0`` in the pack's ``.env``
turns update checks off (GxP change control), and that the other product
settings can be overridden the same way. Docker Compose reads ``.env`` only to
substitute ``${NAME:-}`` references; a name the service's ``environment:`` list
does not mention never reaches the API. For the first release neither customer
compose file mentioned any of them, so the documented switch did nothing, and
``scripts/wsl/serve.sh`` (which mirrors compose's list) ignored them too.

These tests hold the three places together:

  * the names are derived from the *source* of ``product_routes.py`` (an AST
    walk, not a hand-kept list), and the walk is itself tested, because a
    derivation that finds nothing makes every later assertion pass;
  * each customer compose file passes every one of them as ``NAME=${NAME:-}``,
    so an unset name reaches the code as an empty string;
  * ``serve --print-env`` hands a ``.env`` value for each one to the API;
  * an empty string behaves exactly like an unset variable in the code, which
    is what makes the empty default safe.

Not covered on purpose: the Streamlit ``docking-pro`` service (it does not serve
``product_routes``) and the dev compose files, which do not ship to labs.
"""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
PRODUCT_ROUTES = ROOT / "src" / "docking_pro" / "api" / "product_routes.py"
SERVE = ROOT / "scripts" / "wsl" / "serve.sh"
COMPOSE_FILES = ("docker-compose.customer.yml", "docker-compose.customer.gpu.yml")
SERVICE = "docking-pro-api"

# What product_routes reads today. Spelled out so that a name added to (or
# dropped from) the source fails here and says what to do; the assertion that
# the derivation returns exactly this set is the tripwire.
EXPECTED_NAMES = frozenset(
    {
        "DOCKING_PRO_HELP_URL",
        "DOCKING_PRO_SUPPORT_EMAIL",
        "DOCKING_PRO_SUPPORT_URL",
        "DOCKING_PRO_UPDATE_MANIFEST_URL",
        "DOCKING_PRO_UPDATE_PUBLIC_KEY",
        "DOCKING_PRO_UPDATE_FOLLOW_MANIFEST_URL",
        "DOCKING_PRO_CRASH_REPORT_URL",
        "DOCKING_PRO_REPORT_URL",
        "DOCKING_PRO_UPDATE_CHECK",
    }
)

# The signing key's private half is vendor-only (scripts/check_release_secrets.py
# keeps it out of packs); it must never be offered to a container as a setting.
NEVER_PASSED = ("DOCKING_PRO_UPDATE_PRIVATE_KEY",)


# ------------------------------------------------------ deriving the names ----
def _is_environ(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "environ"
        and isinstance(node.value, ast.Name)
        and node.value.id == "os"
    )


def _environ_read_args(tree: ast.AST) -> list[ast.expr]:
    """The name expression of every ``os.environ.get(..)``, ``os.environ[..]``, ``os.getenv(..)``.

    Only these node shapes count. A string that merely *mentions* a variable
    (a docstring, a message such as "... (DOCKING_PRO_UPDATE_CHECK=0)") is not
    a read, and treating every string constant as one would invent names.
    """
    found: list[ast.expr] = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and node.args:
            func = node.func
            if isinstance(func, ast.Attribute) and func.attr == "get" and _is_environ(func.value):
                found.append(node.args[0])
            elif (
                isinstance(func, ast.Attribute)
                and func.attr == "getenv"
                and isinstance(func.value, ast.Name)
                and func.value.id == "os"
            ):
                found.append(node.args[0])
        elif isinstance(node, ast.Subscript) and _is_environ(node.value):
            found.append(node.slice)
    return found


def env_names_read(source: str) -> set[str]:
    """Every environment name ``_configured()`` and the rest of the module read.

    ``_configured()`` builds eight of them as ``f"DOCKING_PRO_{key.upper()}"``
    inside ``for key in ("help_url", ...)``; the shape is asserted rather than
    assumed, so a changed prefix or loop cannot leave this quietly stale.
    Every other read must be a literal ``"DOCKING_PRO_..."``; anything else
    cannot be derived and fails loudly instead of being skipped.
    """
    tree = ast.parse(source)
    functions = {n.name: n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)}
    assert "_configured" in functions, "product_routes.py has no _configured(); update this test"

    loops = [
        n
        for n in ast.walk(functions["_configured"])
        if isinstance(n, ast.For)
        and isinstance(n.iter, ast.Tuple)
        and n.iter.elts
        and all(isinstance(e, ast.Constant) and isinstance(e.value, str) for e in n.iter.elts)
    ]
    assert len(loops) == 1, f"expected one `for key in (<strings>)` loop in _configured(), found {len(loops)}"
    loop = loops[0]
    assert isinstance(loop.target, ast.Name)
    var = loop.target.id

    def is_prefixed_upper_of_loop_var(arg: ast.expr) -> bool:
        if not isinstance(arg, ast.JoinedStr) or len(arg.values) != 2:
            return False
        head, tail = arg.values
        if not (isinstance(head, ast.Constant) and head.value == "DOCKING_PRO_"):
            return False
        call = getattr(tail, "value", None)
        return (
            isinstance(tail, ast.FormattedValue)
            and isinstance(call, ast.Call)
            and isinstance(call.func, ast.Attribute)
            and call.func.attr == "upper"
            and not call.args
            and isinstance(call.func.value, ast.Name)
            and call.func.value.id == var
        )

    loop_reads = [a for a in _environ_read_args(loop) if is_prefixed_upper_of_loop_var(a)]
    assert len(loop_reads) == 1, (
        f'_configured() no longer reads os.environ.get(f"DOCKING_PRO_{{{var}.upper()}}") inside its '
        "loop; this test cannot derive the names. Update env_names_read() with the new shape."
    )

    names = {"DOCKING_PRO_" + str(e.value).upper() for e in loop.iter.elts}  # type: ignore[attr-defined]
    for arg in _environ_read_args(tree):
        if any(arg is a for a in loop_reads):
            continue
        assert isinstance(arg, ast.Constant) and isinstance(arg.value, str), (
            f"product_routes.py reads the environment with a name this test cannot derive "
            f"({ast.dump(arg)[:80]}); extend env_names_read()"
        )
        if arg.value.startswith("DOCKING_PRO_"):
            names.add(arg.value)
    return names


def product_env_names() -> set[str]:
    return env_names_read(PRODUCT_ROUTES.read_text(encoding="utf-8"))


# -------------------------------------------- the derivation can fail (control) --
SYNTHETIC = '''
import os

def _configured():
    for key in ("alpha", "beta_gamma"):
        env = os.environ.get(f"DOCKING_PRO_{key.upper()}")

def switch():
    """Mentions DOCKING_PRO_NOT_A_READ=0 in prose only."""
    message = "DOCKING_PRO_ALSO_NOT_A_READ"
    return os.environ.get("DOCKING_PRO_SWITCH") or os.environ["DOCKING_PRO_OTHER"]
'''


def test_derivation_finds_reads_and_ignores_mentions() -> None:
    assert env_names_read(SYNTHETIC) == {
        "DOCKING_PRO_ALPHA",
        "DOCKING_PRO_BETA_GAMMA",
        "DOCKING_PRO_SWITCH",
        "DOCKING_PRO_OTHER",
    }


def test_derivation_fails_when_the_loop_shape_changes() -> None:
    renamed_prefix = SYNTHETIC.replace('f"DOCKING_PRO_{key.upper()}"', 'f"ARENE_{key.upper()}"')
    assert renamed_prefix != SYNTHETIC
    with pytest.raises(AssertionError, match="cannot derive the names"):
        env_names_read(renamed_prefix)
    computed = SYNTHETIC.replace('os.environ.get("DOCKING_PRO_SWITCH")', "os.environ.get(some_name)")
    with pytest.raises(AssertionError, match="cannot derive"):
        env_names_read(computed)


def test_product_routes_reads_exactly_the_expected_names() -> None:
    found = product_env_names()
    assert found == EXPECTED_NAMES, (
        "product_routes.py reads a different set of environment names than this test expects.\n"
        f"  new in the code: {sorted(found - EXPECTED_NAMES)}\n"
        f"  gone from the code: {sorted(EXPECTED_NAMES - found)}\n"
        "Pass each new name from BOTH customer compose files (docking-pro-api, as "
        "`- NAME=${NAME:-}`) and from ARENE_ALLOWLIST in scripts/wsl/serve.sh, then update "
        "EXPECTED_NAMES here."
    )


# ----------------------------------------------------------------- compose ----
def _api_environment(compose: str) -> list[str]:
    data = yaml.safe_load((ROOT / compose).read_text(encoding="utf-8"))
    return [str(entry) for entry in data["services"][SERVICE]["environment"]]


@pytest.mark.parametrize("compose", COMPOSE_FILES)
def test_compose_passes_every_name_product_routes_reads(compose: str) -> None:
    entries = _api_environment(compose)
    # Control: the lookup finds a name that is known to be passed this way.
    assert "DOCKING_PRO_SSO_ENABLED=${DOCKING_PRO_SSO_ENABLED:-}" in entries
    missing = sorted(
        name for name in product_env_names() if f"{name}=${{{name}:-}}" not in entries
    )
    assert not missing, (
        f"{compose}: {SERVICE} does not pass these as `- NAME=${{NAME:-}}`, so setting them in "
        f"the pack's .env does nothing: {missing}"
    )


@pytest.mark.parametrize("compose", COMPOSE_FILES)
def test_the_private_signing_key_is_never_offered_to_the_container(compose: str) -> None:
    text = (ROOT / compose).read_text(encoding="utf-8")
    assert "DOCKING_PRO_LICENSE_KEY" in text  # control: the search sees a name that is there
    for name in NEVER_PASSED:
        assert name not in text, f"{compose} mentions {name}"
    assert not [n for n in NEVER_PASSED if n in SERVE.read_text(encoding="utf-8")]


# --------------------------------------------------------------------- WSL ----
# These run scripts/wsl/serve.sh through tests/test_wsl_serve_parity.py's helper,
# which skips the test when the machine has no POSIX bash.
def _env_file_for(names: list[str]) -> str:
    return "".join(f"{name}=value-of-{index}\n" for index, name in enumerate(names))


def test_serve_passes_every_name_from_the_env_file(tmp_path: Path) -> None:
    from test_wsl_serve_parity import _printed, _run_serve

    names = sorted(product_env_names())
    result = _run_serve(tmp_path, env_file=_env_file_for(names))
    printed = _printed(result)
    expected = {name: f"value-of-{i}" for i, name in enumerate(names)}
    got = {name: printed.get(name) for name in names}
    assert got == expected, f"serve --print-env dropped or changed .env values: {got}"
    assert "ignored" not in result.stderr, result.stderr


def test_serve_takes_the_off_switch_and_an_empty_value(tmp_path: Path) -> None:
    from test_wsl_serve_parity import _printed, _run_serve

    off = _printed(_run_serve(tmp_path, env_file="DOCKING_PRO_UPDATE_CHECK=0\n"))
    assert off["DOCKING_PRO_UPDATE_CHECK"] == "0"
    empty = _printed(_run_serve(tmp_path, env_file="DOCKING_PRO_UPDATE_CHECK=\n"))
    assert empty["DOCKING_PRO_UPDATE_CHECK"] == ""


# --------------------------------------------- empty is the same as unset ----
def test_empty_values_behave_like_unset_variables(monkeypatch, tmp_path: Path) -> None:
    """Compose passes ``NAME=${NAME:-}``: an unset name arrives as "". That is only
    safe because the code treats "" as not set; this is the test that says so."""
    from docking_pro.api import product_routes as pr
    from docking_pro.paths import clear_paths_cache

    monkeypatch.setenv("DOCKING_PRO_ROOT", str(tmp_path))
    # Only the settings under test: no shipped address or support address, and no
    # tier lookup behind the default update address.
    monkeypatch.setattr(pr, "SHIPPED_MANIFEST_URL", "")
    monkeypatch.setattr(pr, "SHIPPED_SUPPORT_EMAIL", "")
    clear_paths_cache()
    names = sorted(product_env_names())

    def snapshot() -> dict[str, object]:
        cfg = pr._config()
        return {
            "configured": pr._configured(),
            "config": cfg,
            "checks_enabled": pr.update_checks_enabled(),
            "redirect_allowed": pr.update_redirect_allowed(cfg),
            "public_key": pr.update_public_key(cfg),
        }

    for name in names:
        monkeypatch.delenv(name, raising=False)
    unset = snapshot()
    for name in names:
        monkeypatch.setenv(name, "")
    empty = snapshot()

    assert empty == unset
    assert empty["configured"] == {}
    assert empty["checks_enabled"] is True
    assert empty["redirect_allowed"] is True
    assert empty["public_key"] == pr.SHIPPED_PUBLIC_KEY

    # Control: the same snapshot does move when the off switch is really set.
    monkeypatch.setenv("DOCKING_PRO_UPDATE_CHECK", "0")
    assert pr.update_checks_enabled() is False
