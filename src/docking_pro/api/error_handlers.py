"""The two handlers that turn a failure into a body the UI can render.

They used to live inside ``server.create_app``, which was fine while that was
the only app. It is not: ``create_workspace_router`` builds the Setup, results
and workspace routes, and anything that mounts that router on an app of its own
— a test, a tool, a future split of the API — gets routes that raise
``AreneError`` and no handler to catch it, so a coded failure arrives as an
unhandled 500 with a traceback. One function, called wherever an app is built,
is the fix.

The pair is deliberate and ordered: a coded failure answers with its own status
and payload, and *anything else* becomes ``E9000`` with a reference, so nothing
reaches a user as a bare traceback. FastAPI handles its own ``HTTPException``
before either of these, so the second really is the unexpected case.
"""

from __future__ import annotations

import logging
from typing import Any

from docking_pro.errors import AreneError, log_error

__all__ = ["register_error_handlers"]


def register_error_handlers(app: Any, *, logger: logging.Logger | None = None) -> None:
    """Register the coded-error and catch-all handlers on ``app``.

    ``logger`` is where the one log line a report's ``ref`` has to find goes;
    callers pass their own so the line keeps the module name it had before.
    """
    from fastapi.responses import JSONResponse

    log = logger or logging.getLogger(__name__)

    from docking_pro.licensing.license_manager import ProductionDeployError

    @app.exception_handler(ProductionDeployError)
    async def production_deploy_error_handler(_request, exc: ProductionDeployError):
        """A customer install that is missing a setting says which, not "E9000".

        The install boots without the audit signing key (see
        ``shared.deploy_notices``), so an action that needs it can now reach here
        at request time. The message already names the variable and the fix; the
        catch-all below would replace it with a reference to the log.
        """
        log.warning("Refused: %s", exc)
        return JSONResponse(status_code=503, content={"detail": str(exc)})

    @app.exception_handler(AreneError)
    async def arene_error_handler(_request, exc: AreneError):
        """Turn a coded failure into the one body the UI knows how to show.

        The log line goes out here, with the same ref the user sees, so a report
        quoting "E2104, ref 7KQ-4F2" lands on the right lines.
        """
        log_error(log, exc)
        return JSONResponse(status_code=exc.status_code, content=exc.to_payload())

    @app.exception_handler(Exception)
    async def unexpected_error_handler(_request, exc: Exception):
        """Anything with no code becomes E9000 rather than a bare traceback.

        The traceback goes to the log under this ref; the user gets a code to
        quote and a Report button.
        """
        wrapped = log_error(log, exc)
        return JSONResponse(status_code=wrapped.status_code, content=wrapped.to_payload())
