"""Review summary PR 14 (session and key handling in the UI): 13#2, 13#5, 13#6,
13#7, 13#10.

All five are client-side state bugs. The repo has no browser or JS test runner,
so these check the React source for the guards (as ``test_arene_audit_fixes.py``
does).
"""

from __future__ import annotations

import re
from pathlib import Path

WEB_SRC = Path(__file__).resolve().parents[1] / "web" / "src"


def _read(rel: str) -> str:
    return (WEB_SRC / rel).read_text(encoding="utf-8")


def _block(src: str, start: str, end: str) -> str:
    i = src.index(start)
    return src[i : src.index(end, i)]


# ── 13#2: a tracked job does not survive the end of a session ───────────────


def test_end_session_drops_the_tracked_job_and_its_poll() -> None:
    state = _read("state.tsx")
    end = _block(state, "const endSession = useCallback(", "}, [dropTrackedJob]);")
    assert "dropTrackedJob();" in end
    drop = _block(state, "const dropTrackedJob = useCallback(", "}, []);")
    assert "window.clearInterval(pollRef.current)" in drop
    assert "setJobRun(null);" in drop


def test_sso_login_as_another_account_drops_the_tracked_job() -> None:
    state = _read("state.tsx")
    exchange = _block(state, "const exchangeDesktopAuthCode = useCallback(", "[markPending, dropTrackedJob],")
    guard = exchange.index('if (localStorage.getItem("arene_identity_email") !== result.email) dropTrackedJob();')
    assert guard < exchange.index("setApiKey(result.api_key, remember);")


# ── 13#6: every key change is probed first and resets the previous user ─────


def test_probe_does_not_store_the_key_or_end_the_session() -> None:
    api = _read("api.ts")
    probe = _block(api, "probeApiKey: (key: string) =>", "}),")
    assert "apiKey: key.trim()" in probe and "authLost: false" in probe
    request = _block(api, "async function request<T>(", "\n}\n")
    assert "const key = opts.apiKey ?? apiKey();" in request


def test_switch_api_key_probes_then_resets_identity_job_and_station() -> None:
    state = _read("state.tsx")
    switch = _block(state, "const switchApiKey = useCallback(", "[dropTrackedJob],")
    probe = switch.index("await api.probeApiKey(trimmed);")
    assert probe < switch.index("setApiKey(trimmed")
    for step in (
        'localStorage.setItem("arene_identity_email", email);',
        "dropTrackedJob();",
        "localStorage.removeItem(STATION_KEY);",
    ):
        assert probe < switch.index(step), step


def test_pages_change_keys_only_through_switch_api_key() -> None:
    for page in ("pages/LoginPage.tsx", "pages/SettingsPage.tsx", "pages/StationsPage.tsx"):
        src = _read(page)
        assert not re.search(r"\bsetApiKey\(", src), page
        assert not re.search(r"\bclearApiKey\(", src), page
        assert "switchApiKey(" in src, page
    assert "onBlur" not in _block(_read("pages/StationsPage.tsx"), 'id="api-key-input"', "Save key")


def test_api_key_login_no_longer_stores_before_probing() -> None:
    login = _read("pages/LoginPage.tsx")
    on_login = _block(login, "const onApiKeyLogin = async () => {", "\n  };\n")
    assert on_login.index("await switchApiKey(key, { remember });") < on_login.index("cancelLogin(true);")
    assert "finishLocalLogin" not in login


# ── 13#5: a minted key stays with the user it was minted for ────────────────


def test_admin_minted_key_is_owned_by_its_user() -> None:
    admin = _read("pages/AdminPage.tsx")
    assert "useState<{ email: string; key: string } | null>(null)" in admin
    assert "{mintedKey && mintedKey.email === selectedUser && (" in admin
    mint = _block(admin, "const res = await api.mintUserApiKey(", "Mint API key")
    assert "setMintedKey({ email, key: res.api_key });" in mint
    assert "if (userDetailGen.current === gen) setApiKeys(" in mint


def test_admin_select_and_revoke_are_disabled_while_busy() -> None:
    admin = _read("pages/AdminPage.tsx")
    select = admin[: admin.index("onClick={() => openManagedUser(email,")]
    assert select[select.rindex("<button") :].count("disabled={busy}") == 1
    revoke = admin[: admin.index("await api.revokeApiKey(hash);")]
    assert "disabled={busy}" in revoke[revoke.rindex("<button") :]


# ── 13#7: clearing the key signs out ─────────────────────────────────────────


def test_settings_clear_signs_out() -> None:
    settings = _read("pages/SettingsPage.tsx")
    clear = _block(settings, "async function clearKeyAndSignOut()", "\n  }\n")
    assert "await signOut();" in clear
    assert "onClick={() => void clearKeyAndSignOut()}" in settings


# ── 13#10: keys are kept for the browser session by default ─────────────────


def test_api_keys_default_to_session_storage_in_the_browser() -> None:
    api = _read("api.ts")
    assert "export function setApiKey(key: string, remember = false) {" in api
    login = _read("pages/LoginPage.tsx")
    assert "const [remember, setRemember] = useState(desktop);" in login
    state = _read("state.tsx")
    assert "setApiKey(cfg.local_api_key, false);" in state
