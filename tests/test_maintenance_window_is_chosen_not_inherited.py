"""No pack may inherit its maintenance window from a default nobody chose.

A signed licence key carries two separate things: the tier, which a verified
signature grants permanently, and a date, which governs only which NEW releases
may install. Every Pro and Enterprise pack the shipped tooling had ever cut
carried a date of 2099-12-31, because ``update-customer.sh`` minted with
``generate_license_key(ProductTier('${tier}'))`` -- no date -- and had no flag
with which an operator could have supplied one. The paid-update model was
therefore enforced on no pack the release scripts produce.

These tests are about 2099 as a VALUE, never as a mention: both scripts now
discuss the old default in comments and in an error message, so a bare
``grep 2099 scripts/`` matches the fix itself and proves nothing. What is
asserted here is that no mint inherits a date and that no shell parameter
supplies one as a default.
"""

from __future__ import annotations

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"

#: A shell parameter expansion handing out a hardcoded date, e.g. ``${2:-2099-12-31}``.
INHERITED_DATE = re.compile(r":-\s*[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _is_comment(line: str) -> bool:
    return line.lstrip().startswith("#")


def test_the_inherited_date_pattern_can_match_something() -> None:
    """Control. A probe that cannot match reports a clean tree for the wrong reason."""
    assert INHERITED_DATE.search('EXPIRY="${2:-2099-12-31}"')
    assert not INHERITED_DATE.search('EXPIRY="${2:-}"')


def test_the_comment_filter_hides_mentions_without_hiding_code() -> None:
    """Control for the filter, which is the part that can silently neuter the guard.

    The guard is about 2099 as a VALUE. It is applied to code lines only, because
    the fix's own comment in generate-customer-license.sh quotes the old default
    verbatim -- and on its first run this guard flagged that comment and failed on
    the branch that closes the defect. Skipping comments is right; skipping too
    much would make the guard unable to fail, so both halves are pinned here.
    """
    code = 'EXPIRY="${2:-2099-12-31}"'
    mention = '# No default. This used to be "${2:-2099-12-31}", so every key minted'
    assert INHERITED_DATE.search(code) and not _is_comment(code)
    assert INHERITED_DATE.search(mention) and _is_comment(mention)
    assert _is_comment("   # indented comment")
    assert not _is_comment('  EXPIRY="${2:-2099-12-31}"  # trailing note')


def test_no_script_hands_out_a_maintenance_date_as_a_default() -> None:
    """The exact set, not membership: name every offender, so a new one is visible."""
    offenders = sorted(
        f"{path.relative_to(ROOT).as_posix()}:{line.strip()}"
        for path in SCRIPTS.rglob("*.sh")
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
        if INHERITED_DATE.search(line) and not _is_comment(line)
    )
    assert offenders == [], offenders


def test_the_guard_still_fires_on_a_planted_code_line(tmp_path) -> None:
    """Proof the comment filter did not make the guard unable to fail at all.

    Runs the same expression over a scripts/ directory with one planted default,
    so a green result above is evidence about the real scripts rather than about a
    filter that excludes everything.
    """
    fake = tmp_path / "scripts"
    fake.mkdir()
    (fake / "planted.sh").write_text(
        '#!/usr/bin/env bash\n# mentions ${2:-2099-12-31} in a comment\nEXPIRY="${2:-2099-12-31}"\n',
        encoding="utf-8",
    )
    offenders = sorted(
        f"{path.name}:{line.strip()}"
        for path in fake.rglob("*.sh")
        for line in path.read_text(encoding="utf-8").splitlines()
        if INHERITED_DATE.search(line) and not _is_comment(line)
    )
    assert offenders == ['planted.sh:EXPIRY="${2:-2099-12-31}"'], offenders


def test_every_mint_in_the_release_tooling_passes_an_expiry() -> None:
    """A call with no ``expiry=`` takes the function's own default silently."""
    calls = [
        f"{path.relative_to(ROOT).as_posix()}:{line.strip()}"
        for path in SCRIPTS.rglob("*.sh")
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
        if "generate_license_key(" in line and "def generate_license_key" not in line
    ]
    # Control: there are mints to find at all, so an empty `missing` below is a
    # fact about the scripts and not about the search.
    assert calls, "no generate_license_key call found in scripts/ -- the probe is broken"
    missing = [line for line in calls if "expiry=" not in line]
    assert missing == [], missing


def test_no_product_code_mints_without_an_expiry() -> None:
    """Same rule for ``src/``, which today has no callers -- this keeps it that way."""
    calls = [
        f"{path.relative_to(ROOT).as_posix()}:{line.strip()}"
        for path in (ROOT / "src").rglob("*.py")
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines()
        if "generate_license_key(" in line and "def generate_license_key" not in line
    ]
    missing = [line for line in calls if "expiry=" not in line]
    assert missing == [], missing


def _working_bash(tmp_path: Path) -> str:
    """The first bash on this box that can actually run a script at this path.

    On Windows, ``bash`` on PATH is often WSL's, which cannot ``execvp`` a Windows
    path: it fails every case identically with rc=1, so the refusal below and its
    controls all "agree" and the test proves nothing. That happened while writing
    this file and was caught only because the two accept-cases failed the same way
    as the three refuse-cases. So each candidate is tried on a trivial script whose
    only job is to exit 3; a bash that runs it returns 3 and WSL does not.
    """
    probe = tmp_path / "bash-probe.sh"
    probe.write_text("exit 3\n", encoding="utf-8")
    candidates = [
        "C:/Program Files/Git/bin/bash.exe",
        "C:/Program Files/Git/usr/bin/bash.exe",
        shutil.which("bash"),
        "/bin/bash",
    ]
    for candidate in candidates:
        if not candidate:
            continue
        try:
            done = subprocess.run(
                [candidate, str(probe)],
                capture_output=True,
                text=True,
                cwd=str(tmp_path),
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if done.returncode == 3:
            return candidate
    pytest.skip("no bash on this machine can run a script at this path")


def _run_assembler(tmp_path: Path, *args: str) -> subprocess.CompletedProcess[str]:
    """Run update-customer.sh in an empty tree, where only the early checks are reachable.

    The script ``cd``s to its own parent, so a copy in ``tmp_path`` can run the
    argument loop and the maintenance-window check and nothing else: the first
    thing after that check is ``echo VERSION > VERSION``, then a launcher script
    that does not exist here. That is the point -- it proves the refusal happens
    before any side effect, by letting the side effects be missing. The accept
    cases below die at the missing launcher instead, having written VERSION, which
    is what makes the absence of VERSION in the refuse cases evidence rather than
    a coincidence of an empty directory.
    """
    shell = _working_bash(tmp_path)
    (tmp_path / "scripts").mkdir(exist_ok=True)
    target = tmp_path / "scripts" / "update-customer.sh"
    target.write_bytes((SCRIPTS / "update-customer.sh").read_bytes())
    return subprocess.run(
        [shell, str(target), "1.0.0", *args],
        capture_output=True,
        text=True,
        cwd=str(tmp_path),
        timeout=60,
    )


def test_a_paid_pack_with_no_window_is_refused_before_anything_changes(tmp_path) -> None:
    done = _run_assembler(tmp_path, "--tier=pro")
    assert done.returncode == 2, (done.returncode, done.stdout, done.stderr)
    assert "--maintenance-end=YYYY-MM-DD is required" in done.stderr
    assert "Nothing has been changed" in done.stderr
    # The refusal must precede the VERSION rewrite, so prove the rewrite did not happen.
    assert not (tmp_path / "VERSION").exists(), "VERSION was written before the refusal"


def test_all_tiers_is_refused_too_since_it_cuts_paid_packs(tmp_path) -> None:
    done = _run_assembler(tmp_path, "--all-tiers")
    assert done.returncode == 2, (done.returncode, done.stdout, done.stderr)
    assert "--maintenance-end=YYYY-MM-DD is required" in done.stderr


def test_a_malformed_date_is_refused_with_the_value_quoted(tmp_path) -> None:
    done = _run_assembler(tmp_path, "--tier=pro", "--maintenance-end=31-01-2028")
    assert done.returncode == 2, (done.returncode, done.stdout, done.stderr)
    assert "must be YYYY-MM-DD, got '31-01-2028'" in done.stderr
    assert not (tmp_path / "VERSION").exists()


def test_an_academic_pack_needs_no_window_and_gets_past_the_check(tmp_path) -> None:
    """Control: the check can PASS. Academic packs mint no key, so they need no date.

    Getting past it means failing later and differently -- there is no image, no
    launcher script and no tree here -- which is exactly how a check that is not
    simply always-refusing looks.
    """
    done = _run_assembler(tmp_path, "--tier=academic")
    assert done.returncode != 2, (done.returncode, done.stdout, done.stderr)
    assert "--maintenance-end" not in done.stderr


def test_a_paid_pack_with_a_window_gets_past_the_check(tmp_path) -> None:
    """The other half of the control: a well-formed date is accepted, not merely tolerated."""
    done = _run_assembler(tmp_path, "--tier=pro", "--maintenance-end=2028-01-31")
    assert done.returncode != 2, (done.returncode, done.stdout, done.stderr)
    assert "is required" not in done.stderr
    assert "must be YYYY-MM-DD" not in done.stderr


@pytest.mark.parametrize(
    "script,flag",
    [
        ("release.sh", "--maintenance-end"),
        ("rebuild-all-tiers.sh", "--maintenance-end="),
    ],
)
def test_the_callers_can_express_the_window(script: str, flag: str) -> None:
    """A refusal in the assembler is a wall unless its callers can answer it.

    ``release.sh`` rejects unknown options outright, so a caller that could not
    pass this flag would turn the new refusal into an unreachable release path.
    """
    text = (SCRIPTS / script).read_text(encoding="utf-8")
    assert flag in text, f"{script} cannot pass a maintenance window"
    assert "update-customer.sh" in text


# ── the shape is not the date ────────────────────────────────────────────────
#
# Found by MASTER 4 reviewing the first version of this branch, whose only check
# was the regex above. 2028-02-31 matches it and is not a day, and the failure is
# silent in the worst direction: datetime.fromisoformat refuses it, _signed_tier
# then returns None, and the key grants NO TIER. The pack assembles, passes
# assert-customer-pack.sh (which only checks the key is non-empty), the script
# exits 0 -- and the install refuses to start, because enforce_production_deploy()
# sees a key that verifies as nothing. A paying lab gets a pack that will not boot.


def test_an_impossible_date_is_refused_before_anything_changes(tmp_path) -> None:
    result = _run_assembler(tmp_path, "--tier=pro", "--maintenance-end=2028-02-31")
    assert result.returncode == 2, result.stdout + result.stderr
    assert "not a real" in (result.stdout + result.stderr)
    assert not (tmp_path / "VERSION").exists(), "refused after a side effect"


def test_a_month_that_does_not_exist_is_refused(tmp_path) -> None:
    result = _run_assembler(tmp_path, "--tier=pro", "--maintenance-end=2028-13-01")
    assert result.returncode == 2, result.stdout + result.stderr
    assert not (tmp_path / "VERSION").exists()


def test_a_window_that_has_already_closed_is_refused(tmp_path) -> None:
    """A pack whose update window ended before it was cut contradicts itself."""
    result = _run_assembler(tmp_path, "--tier=pro", "--maintenance-end=2020-01-01")
    assert result.returncode == 2, result.stdout + result.stderr
    assert "already past" in (result.stdout + result.stderr)
    assert not (tmp_path / "VERSION").exists()


def test_a_real_leap_day_is_accepted(tmp_path) -> None:
    """Control: the calendar check must let a real date through.

    2028-02-29 exists and 2028-02-31 does not, so a checker that merely rejected
    February dates, or everything, would pass the three tests above and fail here.
    Getting past the check means dying at the missing launcher with VERSION
    written, which is what makes the absence of VERSION above evidence.
    """
    result = _run_assembler(tmp_path, "--tier=pro", "--maintenance-end=2028-02-29")
    assert result.returncode != 2, result.stdout + result.stderr
    assert "not a real" not in (result.stdout + result.stderr)
    assert (tmp_path / "VERSION").exists(), "did not reach the first side effect"


def test_the_mint_itself_refuses_a_date_the_verifier_cannot_read() -> None:
    """The layer no caller can bypass with its own format check."""
    from docking_pro.licensing.license_manager import generate_license_key
    from docking_pro.licensing.tier_manager import ProductTier

    for bad in ("2028-02-31", "2028-13-01", "not-a-date", ""):
        with pytest.raises(ValueError, match="not a date this product can read"):
            generate_license_key(ProductTier.PRO, bad)


def test_the_mint_accepts_a_real_date(monkeypatch) -> None:
    """Control for the test above: it must be able to pass, not only to raise.

    This needs a signing keypair and the refusal test does not, which is worth
    saying rather than smoothing over: the date check runs BEFORE the private-key
    check, so a bad date raises ValueError whether or not a key is available. That
    ordering is deliberate -- a vendor with no key should still be told the date is
    wrong -- but it means the refusal test alone cannot show the mint works. Only
    this one does, and the first version of it had no keypair and failed in the
    leg for that reason, not for anything about dates.
    """
    from docking_pro.licensing.license_manager import generate_license_key, verify_license
    from docking_pro.licensing.tier_manager import ProductTier
    from license_test_keys import install_test_keypair

    install_test_keypair(monkeypatch)
    key = generate_license_key(ProductTier.PRO, "2099-01-01")
    assert verify_license(key) == ProductTier.PRO


def test_the_release_script_refuses_the_window_before_it_verifies() -> None:
    """Knowable before anything starts, so it must not wait on verify-release.sh."""
    text = (SCRIPTS / "release.sh").read_text(encoding="utf-8")
    refusal = text.find("--maintenance-end=YYYY-MM-DD is required")
    verify = text.find("verify-release.sh ||")
    assert refusal != -1, "preflight refusal not found"
    assert verify != -1, "verify-release.sh invocation not found"
    assert refusal < verify, "the window is checked only after verify-release.sh has run"


def test_the_powershell_caller_can_express_a_window() -> None:
    """``-Packs`` calls --all-tiers, which now refuses without one, so it could only throw."""
    text = (SCRIPTS / "apply-ui-everywhere.ps1").read_text(encoding="utf-8")
    assert "$MaintenanceEnd" in text, "no parameter with which to pass a window"
    assert "--maintenance-end=" in text, "--all-tiers is still called with no window"


def test_no_shipped_text_shows_the_mint_without_a_window() -> None:
    """Docs that print a command which now exits 2 teach the reader a broken one."""
    bare = re.compile(
        r"generate-customer-license\.sh\s+(?:pro|enterprise|academic)"
        r"(?!\s*[0-9<])"
    )
    offenders = []
    for rel in (
        "docs/VENDOR_LICENSE_KEYS.md", "docs/UPDATES.md",
        "CUSTOMER_INSTALL.md", ".env.example",
        "src/docking_pro/licensing/license_manager.py",
        "scripts/publish-image.sh",
    ):
        path = ROOT / rel
        if not path.exists():
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if bare.search(line):
                offenders.append(f"{rel}:{n}: {line.strip()}")
    assert not offenders, "a command that now exits 2:\n" + "\n".join(offenders)


def test_the_bare_command_pattern_can_match_something() -> None:
    """Control: the sweep above is empty because the text was fixed, not because
    the pattern cannot match."""
    bare = re.compile(
        r"generate-customer-license\.sh\s+(?:pro|enterprise|academic)"
        r"(?!\s*[0-9<])"
    )
    assert bare.search("./scripts/generate-customer-license.sh pro")
    assert bare.search("run generate-customer-license.sh enterprise | grep KEY")
    assert not bare.search("./scripts/generate-customer-license.sh pro 2027-12-31")
    assert not bare.search("./scripts/generate-customer-license.sh pro <window-end>")
