"""Compatibility alias — implementation lives in ``docking_pro.shared.desktop_sso``.

``sys.modules`` replacement keeps ``import docking_pro.ui.desktop_sso`` and
monkeypatches (including private attrs like ``_JWKS_CACHE``) working until the
Streamlit UI is removed.
"""

from __future__ import annotations

import sys

from docking_pro.shared import desktop_sso as _impl

sys.modules[__name__] = _impl
