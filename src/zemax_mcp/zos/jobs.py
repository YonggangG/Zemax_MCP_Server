"""Non-CLR multistart control plane. The native job runs on the ZOS worker."""

from __future__ import annotations

from threading import Event, Lock
from typing import Any

from zemax_mcp.errors import SessionError


class Job:
    def __init__(self) -> None:
        self.cancel = Event()
        self._lock = Lock()
        self._data: dict[str, Any] = {"state": "idle", "running": False}

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return dict(self._data)

    def start(self) -> dict[str, Any]:
        with self._lock:
            if self._data["running"]:
                raise SessionError("a multistart job is already running")
            self.cancel.clear()
            self._data = {"state": "running", "running": True, "trials_completed": 0}
            return dict(self._data)

    def update(self, **values: Any) -> None:
        with self._lock:
            self._data.update(values)

    def stop(self) -> dict[str, Any]:
        with self._lock:
            if self._data["running"]:
                self.cancel.set()
                self._data["state"] = "stopping"
            return dict(self._data)
