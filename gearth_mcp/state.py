from __future__ import annotations

import dataclasses
import datetime as dt
import json
import pathlib
import threading
from typing import Any


def _utc_now_iso() -> str:
    return (
        dt.datetime.now(dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


@dataclasses.dataclass
class RefreshConfig:
    refresh_mode: str = "onInterval"
    refresh_interval_s: float = 2.0
    view_refresh_mode: str = "never"
    view_refresh_time_s: float = 0.0
    view_format: str | None = None


class State:
    def __init__(self, state_dir: pathlib.Path) -> None:
        self._lock = threading.RLock()
        self._state_dir = state_dir.expanduser().resolve()
        self._state_file = self._state_dir / "state.json"

        self.refresh = RefreshConfig()
        self.min_refresh_period_s: float = 1.0
        self.custom_kml_document_xml: str | None = None
        self.features: dict[str, dict[str, Any]] = {}

        self.last_updated: str = _utc_now_iso()
        self.last_view: dict[str, Any] | None = None

        self._load()

    @property
    def lock(self) -> threading.RLock:
        return self._lock

    @property
    def state_dir(self) -> pathlib.Path:
        return self._state_dir

    def touch(self) -> None:
        self.last_updated = _utc_now_iso()

    def to_dict(self) -> dict[str, Any]:
        return {
            "refresh": dataclasses.asdict(self.refresh),
            "min_refresh_period_s": self.min_refresh_period_s,
            "custom_kml_document_xml": self.custom_kml_document_xml,
            "features": self.features,
            "last_updated": self.last_updated,
            "last_view": self.last_view,
        }

    def save(self) -> None:
        with self._lock:
            self._state_dir.mkdir(parents=True, exist_ok=True)
            tmp = self._state_file.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(self.to_dict(), ensure_ascii=False, indent=2) + "\n", "utf-8")
            tmp.replace(self._state_file)

    def _load(self) -> None:
        with self._lock:
            if not self._state_file.exists():
                return
            try:
                data = json.loads(self._state_file.read_text("utf-8"))
            except Exception:
                return

            refresh = data.get("refresh")
            if isinstance(refresh, dict):
                self.refresh.refresh_mode = str(refresh.get("refresh_mode", self.refresh.refresh_mode))
                self.refresh.refresh_interval_s = float(
                    refresh.get("refresh_interval_s", self.refresh.refresh_interval_s)
                )
                self.refresh.view_refresh_mode = str(
                    refresh.get("view_refresh_mode", self.refresh.view_refresh_mode)
                )
                self.refresh.view_refresh_time_s = float(
                    refresh.get("view_refresh_time_s", self.refresh.view_refresh_time_s)
                )
                view_format = refresh.get("view_format")
                self.refresh.view_format = str(view_format) if view_format is not None else None

            try:
                self.min_refresh_period_s = float(
                    data.get("min_refresh_period_s", self.min_refresh_period_s)
                )
            except Exception:
                pass

            custom = data.get("custom_kml_document_xml")
            self.custom_kml_document_xml = str(custom) if custom is not None else None

            features = data.get("features")
            if isinstance(features, dict):
                self.features = features

            last_updated = data.get("last_updated")
            if isinstance(last_updated, str) and last_updated:
                self.last_updated = last_updated

            last_view = data.get("last_view")
            if isinstance(last_view, dict):
                self.last_view = last_view
