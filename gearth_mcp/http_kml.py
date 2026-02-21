from __future__ import annotations

import datetime as dt
import http.server
import socketserver
import threading
import urllib.parse
from typing import Any

from .kml import render_bootstrap_kml, render_live_kml
from .state import State


def _utc_now_iso() -> str:
    return (
        dt.datetime.now(dt.timezone.utc)
        .replace(microsecond=0)
        .isoformat()
        .replace("+00:00", "Z")
    )


class _Handler(http.server.BaseHTTPRequestHandler):
    server: "_KmlThreadingHttpServer"  # type: ignore[assignment]

    def do_HEAD(self) -> None:  # noqa: N802
        self._handle(send_body=False)

    def do_GET(self) -> None:  # noqa: N802
        self._handle(send_body=True)

    def _handle(self, *, send_body: bool) -> None:
        parsed = urllib.parse.urlparse(self.path)
        if parsed.path == "/bootstrap.kml":
            body = self.server.render_bootstrap()
            self._send_kml(200, body, send_body=send_body)
            return

        if parsed.path == "/live.kml":
            query = urllib.parse.parse_qs(parsed.query, keep_blank_values=True)
            self.server.note_view_query(query)
            body = self.server.render_live()
            self._send_kml(200, body, send_body=send_body)
            return

        self.send_response(404)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.end_headers()
        if send_body:
            self.wfile.write(b"not found\n")

    def _send_kml(self, status: int, body: str, *, send_body: bool) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/vnd.google-earth.kml+xml; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if send_body:
            self.wfile.write(data)


class _KmlThreadingHttpServer(socketserver.ThreadingMixIn, http.server.HTTPServer):
    daemon_threads = True

    def __init__(
        self,
        server_address: tuple[str, int],
        *,
        state: State,
        url_host: str,
    ) -> None:
        super().__init__(server_address, _Handler)
        self._state = state
        self._url_host = url_host

    def _live_url(self) -> str:
        host, port = self.server_address
        _ = host  # bind host may differ from url host
        return f"http://{self._url_host}:{port}/live.kml"

    def _bootstrap_url(self) -> str:
        _, port = self.server_address
        return f"http://{self._url_host}:{port}/bootstrap.kml"

    def render_bootstrap(self) -> str:
        with self._state.lock:
            refresh = self._state.refresh
            return render_bootstrap_kml(
                live_url=self._live_url(),
                refresh_mode=refresh.refresh_mode,
                refresh_interval_s=refresh.refresh_interval_s,
                view_refresh_mode=refresh.view_refresh_mode,
                view_refresh_time_s=refresh.view_refresh_time_s,
                view_format=refresh.view_format,
            )

    def render_live(self) -> str:
        with self._state.lock:
            return render_live_kml(
                min_refresh_period_s=self._state.min_refresh_period_s,
                kml_document_xml=self._state.custom_kml_document_xml,
                features=dict(self._state.features),
            )

    def note_view_query(self, query: dict[str, list[str]]) -> None:
        bbox = None
        bbox_raw = query.get("BBOX")
        if bbox_raw and bbox_raw[0]:
            try:
                west_south_east_north = [float(v) for v in bbox_raw[0].split(",")]
                if len(west_south_east_north) == 4:
                    bbox = {
                        "west": west_south_east_north[0],
                        "south": west_south_east_north[1],
                        "east": west_south_east_north[2],
                        "north": west_south_east_north[3],
                    }
            except Exception:
                bbox = None

        with self._state.lock:
            view: dict[str, Any] = {"ts": _utc_now_iso(), "query": query}
            if bbox is not None:
                view["bbox"] = bbox
            self._state.last_view = view


class KmlHttpServer:
    def __init__(self, *, bind: str, port: int, url_host: str, state: State) -> None:
        self._server = _KmlThreadingHttpServer((bind, port), state=state, url_host=url_host)
        self._thread = threading.Thread(target=self._server.serve_forever, name="kml-http", daemon=True)

    @property
    def bind(self) -> str:
        host, _ = self._server.server_address
        return host

    @property
    def port(self) -> int:
        _, port = self._server.server_address
        return port

    @property
    def bootstrap_url(self) -> str:
        return self._server._bootstrap_url()

    @property
    def live_url(self) -> str:
        return self._server._live_url()

    def render_bootstrap(self) -> str:
        return self._server.render_bootstrap()

    def render_live(self) -> str:
        return self._server.render_live()

    def start(self) -> None:
        self._thread.start()

    def shutdown(self) -> None:
        self._server.shutdown()
        self._server.server_close()
