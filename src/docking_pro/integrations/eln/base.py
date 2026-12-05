"""Abstract ELN/LIMS connector contract."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from docking_pro.integrations.eln.payload import HitExportPayload


@dataclass(frozen=True)
class ElnPushResult:
    """Outcome of a single connector push attempt."""

    ok: bool
    external_id: str | None = None
    error: str | None = None


class ElnConnector(ABC):
    """Vendor-specific ELN/LIMS client. Chats 1–3 implement concrete subclasses."""

    name: str

    @abstractmethod
    def is_configured(self) -> bool:
        """True when required env/secrets for this connector are present."""

    @abstractmethod
    def push_hits(self, payload: HitExportPayload) -> ElnPushResult:
        """Push hit rows to the external system. Must not raise to callers."""
