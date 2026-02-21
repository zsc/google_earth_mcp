from __future__ import annotations

import pathlib
import sys
from typing import Any, Literal

import anyio
from mcp.server.fastmcp import FastMCP
from .http_kml import KmlHttpServer
from .kml import count_placemarks, validate_kml_id
from .state import State
from .stdio_transport import filtered_stdio_server


def _ok(**payload: Any) -> dict[str, Any]:
    return {"ok": True, **payload}


def _err(code: str, message: str, **extra: Any) -> dict[str, Any]:
    err_obj: dict[str, Any] = {"code": code, "message": message}
    if extra:
        err_obj.update(extra)
    return {"ok": False, "error": err_obj}


def _resolve_write_path(path: str, write_root: pathlib.Path) -> pathlib.Path:
    target = pathlib.Path(path).expanduser().resolve()
    root = write_root.expanduser().resolve()
    if not target.is_relative_to(root):
        raise ValueError(f"Refusing to write outside write root: {root}")
    return target


def _normalize_positions(coords: list[list[float]]) -> list[list[float]]:
    positions: list[list[float]] = []
    for idx, raw in enumerate(coords):
        if not isinstance(raw, list) or len(raw) not in (2, 3):
            raise ValueError(f"Invalid coordinate at index {idx}: expected [lon,lat] or [lon,lat,alt]")
        lon = float(raw[0])
        lat = float(raw[1])
        alt = float(raw[2]) if len(raw) == 3 else 0.0
        positions.append([lon, lat, alt])
    return positions


def run(*, bind: str, port: int, state_dir: pathlib.Path, write_root: pathlib.Path) -> None:
    state = State(state_dir)

    url_host = "127.0.0.1"
    http = KmlHttpServer(bind=bind, port=port, url_host=url_host, state=state)
    http.start()

    print(
        f"[gearth-mcp] KML HTTP: {http.bootstrap_url} (live: {http.live_url})",
        file=sys.stderr,
    )

    mcp = FastMCP(name="gearth")

    @mcp.tool(name="gearth.status")
    def gearth_status() -> dict[str, Any]:
        with state.lock:
            if state.custom_kml_document_xml is not None:
                feature_count = count_placemarks(state.custom_kml_document_xml)
            else:
                feature_count = len(state.features)
            return {
                "http": {
                    "host": url_host,
                    "port": http.port,
                    "bootstrap_url": http.bootstrap_url,
                    "live_url": http.live_url,
                },
                "refresh": {
                    "mode": state.refresh.refresh_mode,
                    "interval_s": state.refresh.refresh_interval_s,
                    "view_mode": state.refresh.view_refresh_mode,
                    "view_time_s": state.refresh.view_refresh_time_s,
                    "view_format": state.refresh.view_format,
                },
                "content": {"feature_count": feature_count, "last_updated": state.last_updated},
                "view": state.last_view,
            }

    @mcp.tool(name="gearth.bootstrap.write")
    def gearth_bootstrap_write(path: str) -> dict[str, Any]:
        try:
            out_path = _resolve_write_path(path, write_root=write_root)
        except Exception as e:
            return _err(
                "write_root_violation",
                str(e),
                hint="Set --write-root or GEARTH_WRITE_ROOT to allow this path.",
            )

        out_path.parent.mkdir(parents=True, exist_ok=True)
        body = http.render_bootstrap()
        out_path.write_text(body, "utf-8")
        return _ok(path=str(out_path), hint="Double-click to open in Google Earth Pro")

    @mcp.tool(name="gearth.content.set_kml")
    def gearth_content_set_kml(
        kml_document_xml: str, min_refresh_period_s: float = 1.0
    ) -> dict[str, Any]:
        kml_document_xml = kml_document_xml.strip()
        if not kml_document_xml.startswith("<Document"):
            return _err("invalid_kml", "kml_document_xml must start with <Document")

        if min_refresh_period_s < 0:
            return _err("invalid_refresh_period", "min_refresh_period_s must be >= 0")

        with state.lock:
            state.custom_kml_document_xml = kml_document_xml
            state.min_refresh_period_s = float(min_refresh_period_s)
            state.touch()
            state.save()

        return _ok(feature_count=count_placemarks(kml_document_xml))

    @mcp.tool(name="gearth.feature.add_placemark")
    def gearth_feature_add_placemark(
        id: str,
        lon: float,
        lat: float,
        alt: float = 0.0,
        name: str | None = None,
        description: str | None = None,
        style: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            feature_id = str(id)
            validate_kml_id(feature_id)
        except Exception as e:
            return _err("invalid_id", str(e))

        feature: dict[str, Any] = {
            "id": feature_id,
            "name": name,
            "description": description,
            "style": style or {},
            "geometry": {"type": "Point", "coordinates": [float(lon), float(lat), float(alt)]},
        }

        with state.lock:
            state.custom_kml_document_xml = None
            state.features[feature_id] = feature
            state.touch()
            state.save()

        return _ok(id=feature_id)

    @mcp.tool(name="gearth.feature.upsert_geometry")
    def gearth_feature_upsert_geometry(
        id: str,
        type: Literal["LineString", "Polygon"],
        coordinates: list[list[float]],
        name: str | None = None,
        description: str | None = None,
        style: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        try:
            feature_id = str(id)
            validate_kml_id(feature_id)
        except Exception as e:
            return _err("invalid_id", str(e))

        try:
            positions = _normalize_positions(coordinates)
        except Exception as e:
            return _err("invalid_coordinates", str(e))

        if type == "LineString" and len(positions) < 2:
            return _err("invalid_coordinates", "LineString requires at least 2 positions")
        if type == "Polygon" and len(positions) < 3:
            return _err("invalid_coordinates", "Polygon requires at least 3 positions")

        geometry: dict[str, Any]
        if type == "Polygon":
            if positions[0] != positions[-1]:
                positions.append(list(positions[0]))
            geometry = {"type": "Polygon", "coordinates": [positions]}
        else:
            geometry = {"type": "LineString", "coordinates": positions}

        feature: dict[str, Any] = {
            "id": feature_id,
            "name": name,
            "description": description,
            "style": style or {},
            "geometry": geometry,
        }

        with state.lock:
            state.custom_kml_document_xml = None
            state.features[feature_id] = feature
            state.touch()
            state.save()

        return _ok(id=feature_id)

    @mcp.tool(name="gearth.feature.delete")
    def gearth_feature_delete(id: str) -> dict[str, Any]:
        with state.lock:
            state.custom_kml_document_xml = None
            state.features.pop(id, None)
            state.touch()
            state.save()
        return _ok()

    @mcp.tool(name="gearth.refresh.configure")
    def gearth_refresh_configure(
        refreshMode: Literal["onChange", "onInterval", "onExpire"] = "onInterval",
        refreshInterval_s: float = 2.0,
        viewRefreshMode: Literal["never", "onStop", "onRequest", "onRegion"] = "never",
        viewRefreshTime_s: float = 0.0,
        viewFormat: str | None = None,
    ) -> dict[str, Any]:
        if refreshInterval_s <= 0:
            return _err("invalid_refresh_interval", "refreshInterval_s must be > 0")

        if viewRefreshTime_s < 0:
            return _err("invalid_view_refresh_time", "viewRefreshTime_s must be >= 0")

        view_format = viewFormat
        if viewRefreshMode in ("onStop", "onRegion") and not view_format:
            view_format = "BBOX=[bboxWest],[bboxSouth],[bboxEast],[bboxNorth]"

        with state.lock:
            state.refresh.refresh_mode = refreshMode
            state.refresh.refresh_interval_s = float(refreshInterval_s)
            state.refresh.view_refresh_mode = viewRefreshMode
            state.refresh.view_refresh_time_s = float(viewRefreshTime_s)
            state.refresh.view_format = view_format if viewRefreshMode != "never" else None
            state.touch()
            state.save()
        return _ok()

    async def _run_stdio() -> None:
        async with filtered_stdio_server(ignore_invalid_json=sys.stdin.isatty()) as (
            read_stream,
            write_stream,
        ):
            await mcp._mcp_server.run(  # type: ignore[attr-defined]
                read_stream,
                write_stream,
                mcp._mcp_server.create_initialization_options(),  # type: ignore[attr-defined]
            )

    try:
        anyio.run(_run_stdio)
    finally:
        http.shutdown()
