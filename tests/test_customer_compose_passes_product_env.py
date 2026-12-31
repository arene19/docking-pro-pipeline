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

The second half of this file is the same defect for the names the *pack itself*
writes, or its own install guide tells a lab to set. ``scripts/update-customer.sh``
puts ``DOCKING_PRO_AUDIT_STRICT=1`` and ``DOCKING_PRO_API_REDACT_JOBS=1`` in an
Enterprise pack's ``.env`` (Pro gets the second), ``scripts/assert-customer-pack.sh``
refuses a pack without them, and ``CUSTOMER_INSTALL.md`` also tells an Enterprise lab
to set ``DOCKING_PRO_STATION_ZIP_MAX_MB``. Neither compose file passed any of the
three, so the code that reads them (``is_audit_strict()``, ``_api_redact_enabled()``,
``station_zip_max_bytes()``) never saw them. Those names are derived from the three
documents, and every one of them must either be passed or be listed in
``PACK_NAMES_NOT_PASSED`` with the reason it is not.

Not covered on purpose: the Streamlit ``docking-pro`` service (it does not serve
``product_routes``) and the dev compose files, which do not ship to labs.
"""

from __future__ import annotations

import ast
import re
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


# =============================================================================
# The names the pack itself writes, and the settings its install guide documents
# =============================================================================
UPDATE_CUSTOMER = ROOT / "scripts" / "update-customer.sh"
ASSERT_PACK = ROOT / "scripts" / "assert-customer-pack.sh"
CUSTOMER_INSTALL = ROOT / "CUSTOMER_INSTALL.md"
ENV_EXAMPLE = ROOT / ".env.example"

# The three settings this half was written for. Each is read by code that treats an
# empty string like an unset variable, which is the only reason compose may hand it
# over as ``NAME=${NAME:-}`` to a pack whose .env does not mention it (Academic's does
# not). That is tested below, and these names are checked against the derived ones, so
# this tuple cannot drift away from what the pack writes and documents.
STRICT_NAMES = (
    "DOCKING_PRO_AUDIT_STRICT",
    "DOCKING_PRO_API_REDACT_JOBS",
    "DOCKING_PRO_STATION_ZIP_MAX_MB",
)

# Names the pack writes into .env that the API container is deliberately not given from
# it, each with the reason. Every other pack-written name must be passed. A name listed
# here that the pack stops writing, or that compose starts passing, fails: the list
# cannot go stale quietly.
PACK_NAMES_NOT_PASSED = {
    "DOCKING_PRO_USE_PREBUILT": (
        "read on the host by resolve-compose-file.py and the launchers to pick the compose "
        "file; the container's deploy mode is the literal DOCKING_PRO_DEPLOY=customer"
    ),
    "DOCKING_PRO_IMAGE": "substituted into `image:` by compose, never an environment entry",
    "DOCKING_PRO_DEPLOY": "compose writes it literally as `customer`; a .env value must not move it",
    "DOCKING_PRO_REACT_URL": (
        "read by the desktop launchers; the container's ui_mode default is the same "
        "address the pack writes"
    ),
}

_ENV_ASSIGN = re.compile(r"^(DOCKING_PRO_[A-Z0-9_]+)=", re.MULTILINE)
_PASSED_ENTRY = re.compile(
    r"^(?P<name>[A-Za-z_][A-Za-z0-9_]*)=\$\{(?P<ref>[A-Za-z_][A-Za-z0-9_]*):-(?P<default>.*)\}$"
)


# ------------------------------------------------------ deriving the names ----
def _env_heredoc_bodies(script: str) -> list[str]:
    """Each ``cat > "${release_dir}/.env" <<EOF`` body in update-customer.sh.

    ``.env.customer.template`` is a different file and is not matched: the closing
    quote must follow ``.env`` directly.
    """
    bodies = re.findall(r'cat > "\$\{release_dir\}/\.env" <<EOF\n(.*?)\nEOF\n', script, re.DOTALL)
    assert bodies, "update-customer.sh no longer writes the pack .env with a heredoc; update this test"
    return bodies


def _names_in_body(script: str, body: str) -> set[str]:
    """Names on the body's own lines, plus those in the shell variables it expands.

    The Pro/Enterprise body takes some lines from ``${audit_line}`` and
    ``${license_key_line}``, assigned earlier (``audit_line`` twice, once per tier).
    A placeholder that cannot be resolved fails instead of being skipped.
    """
    names = set(_ENV_ASSIGN.findall(body))
    for var in re.findall(r"^\$\{([A-Za-z_]+)\}$", body, re.MULTILINE):
        assigned = re.findall(rf'^[ \t]*{var}="([^"]*)"', script, re.MULTILINE)
        assert assigned, (
            f"update-customer.sh puts ${{{var}}} in the pack .env but never assigns it as "
            f'`{var}="..."`; this test cannot derive the names it carries'
        )
        for value in assigned:
            names |= set(_ENV_ASSIGN.findall(value))
    return names


def env_names_the_pack_writes(script: str) -> set[str]:
    return set().union(*(_names_in_body(script, body) for body in _env_heredoc_bodies(script)))


def academic_env_names(script: str) -> set[str]:
    bodies = [b for b in _env_heredoc_bodies(script) if "DOCKING_PRO_TIER=academic" in b]
    assert len(bodies) == 1, f"expected one Academic .env body, found {len(bodies)}"
    return _names_in_body(script, bodies[0])


def env_names_the_gate_requires(script: str) -> set[str]:
    """Names assert-customer-pack.sh insists on in the pack's .env.

    Only the positive checks (``grep -qE '^NAME=..' "${PACK}/.env"``); the ``! grep``
    lines that forbid a secret are not requirements and do not match.
    """
    return set(
        re.findall(
            r"^[ \t]+grep -qE '\^(DOCKING_PRO_[A-Z0-9_]+)=[^']*' \"\$\{PACK\}/\.env\"",
            script,
            re.MULTILINE,
        )
    )


def env_names_documented_for_enterprise(text: str) -> set[str]:
    """The ``.env`` lines CUSTOMER_INSTALL.md tells an Enterprise lab to set."""
    match = re.search(r"Production Enterprise `\.env` should include.*?```bash\n(.*?)```", text, re.DOTALL)
    assert match, "CUSTOMER_INSTALL.md no longer has the 'Production Enterprise .env should include' block"
    return set(_ENV_ASSIGN.findall(match.group(1)))


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def pack_names() -> set[str]:
    return env_names_the_pack_writes(_read(UPDATE_CUSTOMER)) | env_names_the_gate_requires(_read(ASSERT_PACK))


def documented_names() -> set[str]:
    return env_names_documented_for_enterprise(_read(CUSTOMER_INSTALL))


# -------------------------------------------- the derivation can fail (control) --
SYNTHETIC_UPDATE = '''
    if [[ "${tier}" == "academic" ]]; then
    cat > "${release_dir}/.env" <<EOF
DOCKING_PRO_TIER=academic
DOCKING_PRO_ALPHA=1
EOF
    else
    local api_key audit_line=""
    if [[ "${tier}" == "enterprise" ]]; then
      audit_line="DOCKING_PRO_BETA=${beta}
DOCKING_PRO_GAMMA=1"
    elif [[ "${tier}" == "pro" ]]; then
      audit_line="DOCKING_PRO_GAMMA=1"
    fi
    export DOCKING_PRO_NOT_WRITTEN="${x}"
    cat > "${release_dir}/.env" <<EOF
DOCKING_PRO_TIER=${tier}
${audit_line}
EOF
    fi
    cat > "${release_dir}/.env.customer.template" <<EOF
DOCKING_PRO_TEMPLATE_ONLY=1
EOF
    # DOCKING_PRO_ONLY_IN_A_COMMENT=1
'''

SYNTHETIC_ASSERT = '''
  ! grep -qE '^DOCKING_PRO_FORBIDDEN=.+' "${PACK}/.env" \\
    || fail "x"
  grep -qE '^DOCKING_PRO_REQUIRED=1' "${PACK}/.env" \\
    || fail "x"
  grep -qE '^DOCKING_PRO_TEMPLATE_ONLY=.+' "${PACK}/.env.customer.template" \\
    || fail "x"
'''


def test_derivation_of_the_pack_names_finds_writes_and_ignores_mentions() -> None:
    assert env_names_the_pack_writes(SYNTHETIC_UPDATE) == {
        "DOCKING_PRO_TIER",
        "DOCKING_PRO_ALPHA",
        "DOCKING_PRO_BETA",
        "DOCKING_PRO_GAMMA",
    }
    assert academic_env_names(SYNTHETIC_UPDATE) == {"DOCKING_PRO_TIER", "DOCKING_PRO_ALPHA"}
    assert env_names_the_gate_requires(SYNTHETIC_ASSERT) == {"DOCKING_PRO_REQUIRED"}


def test_derivation_fails_when_a_placeholder_or_the_heredoc_cannot_be_read() -> None:
    unassigned = SYNTHETIC_UPDATE.replace("audit_line=", "other_line=")
    with pytest.raises(AssertionError, match="never assigns"):
        env_names_the_pack_writes(unassigned)
    with pytest.raises(AssertionError, match="no longer writes the pack .env"):
        env_names_the_pack_writes("echo nothing is written here\n")
    with pytest.raises(AssertionError, match="no longer has the"):
        env_names_documented_for_enterprise("no block here")


def test_the_derived_names_see_what_the_pack_is_known_to_write() -> None:
    written = env_names_the_pack_writes(_read(UPDATE_CUSTOMER))
    # Present: one on the heredoc's own line, one through ${license_key_line}, and the two
    # that only the multi-line ${audit_line} carries.
    assert {
        "DOCKING_PRO_API_KEY",
        "DOCKING_PRO_LICENSE_KEY",
        "DOCKING_PRO_AUDIT_STRICT",
        "DOCKING_PRO_API_REDACT_JOBS",
    } <= written
    # Absent: a name the script only mentions, and one it deliberately keeps out of the pack.
    assert "DOCKING_PRO_LICENSE_PRIVATE_KEY" not in written
    assert "DOCKING_PRO_IMAGE_PIN" not in written
    required = env_names_the_gate_requires(_read(ASSERT_PACK))
    assert {"DOCKING_PRO_AUDIT_STRICT", "DOCKING_PRO_API_REDACT_JOBS"} <= required
    assert "DOCKING_PRO_LICENSE_SECRET" not in required  # only ever a `! grep`
    assert required <= written, f"the gate requires names the pack never writes: {sorted(required - written)}"
    assert set(STRICT_NAMES) <= written | documented_names()


def test_an_academic_pack_env_has_none_of_the_three_settings() -> None:
    """The reason the empty default has to be safe: Academic's .env never mentions them,
    so compose hands its container ``NAME=`` for each."""
    academic = academic_env_names(_read(UPDATE_CUSTOMER))
    assert "DOCKING_PRO_API_KEY" in academic  # control: the Academic body is read
    assert not academic & set(STRICT_NAMES), sorted(academic & set(STRICT_NAMES))


# ----------------------------------------------------------------- compose ----
def passed_with_default(compose: str) -> dict[str, str]:
    """``NAME -> compose default`` for each ``NAME=${NAME:-default}`` of the API service."""
    out: dict[str, str] = {}
    for entry in _api_environment(compose):
        match = _PASSED_ENTRY.match(entry)
        if match and match.group("ref") == match.group("name"):
            out[match.group("name")] = match.group("default")
    return out


def test_the_pack_ships_exactly_the_compose_files_checked_here() -> None:
    shipped = set(
        re.findall(r'cp (docker-compose\.[A-Za-z0-9.\-]+\.yml) "\$\{release_dir\}/"', _read(UPDATE_CUSTOMER))
    )
    assert shipped == set(COMPOSE_FILES), (
        f"update-customer.sh ships {sorted(shipped)}; this file checks {sorted(COMPOSE_FILES)}. "
        "A compose file that reaches labs must pass the same names."
    )


@pytest.mark.parametrize("compose", COMPOSE_FILES)
def test_every_name_the_pack_writes_reaches_the_api_or_is_exempt_for_a_stated_reason(compose: str) -> None:
    written = pack_names()
    passed = passed_with_default(compose)
    # Control: the lookup finds names known to be passed, one with a non-empty default.
    assert passed["DOCKING_PRO_TIER"] == "academic"
    assert "DOCKING_PRO_LICENSE_KEY" in passed
    unaccounted = sorted(n for n in written if n not in passed and n not in PACK_NAMES_NOT_PASSED)
    assert not unaccounted, (
        f"{compose}: the pack writes these into .env, but {SERVICE} does not pass them as "
        f"`- NAME=${{NAME:-}}`, so the code that reads them never sees them: {unaccounted}. Pass "
        "each one (and add it to ARENE_ALLOWLIST in scripts/wsl/serve.sh), or list it in "
        "PACK_NAMES_NOT_PASSED with the reason it must not reach the container."
    )
    stale = sorted(n for n in PACK_NAMES_NOT_PASSED if n not in written or n in passed)
    assert not stale, f"PACK_NAMES_NOT_PASSED lists names the pack no longer writes or compose now passes: {stale}"


@pytest.mark.parametrize("compose", COMPOSE_FILES)
def test_the_exemptions_are_what_their_reasons_say(compose: str) -> None:
    text = _read(ROOT / compose)
    assert "DOCKING_PRO_DEPLOY=customer" in _api_environment(compose)
    assert re.search(r"^\s+image: \$\{DOCKING_PRO_IMAGE:-[^}]+\}$", text, re.MULTILINE)


@pytest.mark.parametrize("compose", COMPOSE_FILES)
def test_every_setting_the_install_guide_gives_an_enterprise_lab_reaches_the_api(compose: str) -> None:
    documented = documented_names()
    passed = passed_with_default(compose)
    assert {"DOCKING_PRO_TIER", "DOCKING_PRO_AUDIT_HMAC_KEY"} <= documented  # control: the block is read
    missing = sorted(n for n in documented if n not in passed)
    assert not missing, (
        f"{compose}: CUSTOMER_INSTALL.md tells an Enterprise lab to set these in .env, but {SERVICE} "
        f"does not pass them as `- NAME=${{NAME:-}}`: {missing}"
    )


@pytest.mark.parametrize("compose", COMPOSE_FILES)
def test_the_three_settings_pass_through_with_an_empty_default(compose: str) -> None:
    """``${NAME:-}``, not ``${NAME:-1}``: unset must stay unset (the empty string)."""
    passed = passed_with_default(compose)
    assert passed["DOCKING_PRO_SSO_ENABLED"] == ""  # control: an empty default is read as ""
    assert passed["DOCKING_PRO_TIER"] != ""  # control: a non-empty one is not
    wrong = {name: passed.get(name) for name in STRICT_NAMES if passed.get(name) != ""}
    assert not wrong, f"{compose}: these must be passed as NAME=${{NAME:-}} (empty default): {wrong}"


def test_env_example_offers_the_three_settings() -> None:
    lines = _read(ENV_EXAMPLE).splitlines()
    assert "DOCKING_PRO_API_REQUIRE_KEY=1" in lines  # control: the file is read line by line
    missing = [n for n in STRICT_NAMES if not any(line.startswith(f"# {n}=") for line in lines)]
    assert not missing, f".env.example has no commented example for {missing}"


# --------------------------------------------------------------------- WSL ----
def test_serve_passes_the_three_settings_from_the_env_file(tmp_path: Path) -> None:
    from test_wsl_serve_parity import _printed, _run_serve

    names = list(STRICT_NAMES)
    result = _run_serve(tmp_path, env_file=_env_file_for(names))
    printed = _printed(result)
    assert {n: printed.get(n) for n in names} == {n: f"value-of-{i}" for i, n in enumerate(names)}
    assert "ignored" not in result.stderr, result.stderr


def test_serve_leaves_the_three_empty_unless_the_env_file_sets_them(tmp_path: Path) -> None:
    from test_wsl_serve_parity import _printed, _run_serve

    names = list(STRICT_NAMES)
    absent = _printed(_run_serve(tmp_path, env_file="DOCKING_PRO_TIER=academic\n"))
    blank = _printed(_run_serve(tmp_path, env_file="".join(f"{n}=\n" for n in names)))
    assert {n: absent.get(n) for n in names} == {n: "" for n in names}
    assert {n: blank.get(n) for n in names} == {n: "" for n in names}
    # Control: the same run does move a value that .env really sets.
    one = _printed(_run_serve(tmp_path, env_file="DOCKING_PRO_AUDIT_STRICT=1\n"))
    assert one["DOCKING_PRO_AUDIT_STRICT"] == "1"


# --------------------------------------------- empty is the same as unset ----
def test_empty_strict_and_zip_values_behave_like_unset(monkeypatch) -> None:
    """Compose hands the container ``NAME=`` when .env lacks the line. The strict mode
    and the upload cap are only safe to pass through because "" reads as not set."""
    from docking_pro.compliance.audit_events import is_audit_strict
    from docking_pro.workflow.station_io import station_zip_max_bytes

    def snapshot() -> dict[str, object]:
        return {"strict": is_audit_strict(), "zip_bytes": station_zip_max_bytes()}

    for name in STRICT_NAMES:
        monkeypatch.delenv(name, raising=False)
    unset = snapshot()
    for name in STRICT_NAMES:
        monkeypatch.setenv(name, "")
    empty = snapshot()

    assert empty == unset
    assert empty == {"strict": False, "zip_bytes": 500 * 1024 * 1024}
    # Control: the same readers do move when the value is really set.
    monkeypatch.setenv("DOCKING_PRO_AUDIT_STRICT", "1")
    assert is_audit_strict() is True
    monkeypatch.setenv("DOCKING_PRO_AUDIT_STRICT", "0")
    assert is_audit_strict() is False
    monkeypatch.setenv("DOCKING_PRO_STATION_ZIP_MAX_MB", "750")
    assert station_zip_max_bytes() == 750 * 1024 * 1024


def test_empty_redact_value_behaves_like_unset(monkeypatch) -> None:
    """Empty falls through to ``api_rbac_active()`` exactly as unset does, so an Academic
    container (``NAME=``) redacts when it did before and not otherwise."""
    pytest.importorskip("fcntl", reason="docking_pro.api.server imports fcntl; this runs in the container")
    pytest.importorskip("fastapi")
    from docking_pro.api import server
    from docking_pro.integrations.eln.payload import _smiles_redaction_enabled

    name = "DOCKING_PRO_API_REDACT_JOBS"
    for rbac in (False, True):
        monkeypatch.setattr(server, "api_rbac_active", lambda rbac=rbac: rbac)
        monkeypatch.delenv(name, raising=False)
        unset = (server._api_redact_enabled(), _smiles_redaction_enabled())
        monkeypatch.setenv(name, "")
        empty = (server._api_redact_enabled(), _smiles_redaction_enabled())
        assert empty == unset == (rbac, False)

    # Controls: a real value moves both readers, whichever way RBAC points.
    monkeypatch.setattr(server, "api_rbac_active", lambda: False)
    monkeypatch.setenv(name, "1")
    assert (server._api_redact_enabled(), _smiles_redaction_enabled()) == (True, True)
    monkeypatch.setattr(server, "api_rbac_active", lambda: True)
    monkeypatch.setenv(name, "0")
    assert server._api_redact_enabled() is False
