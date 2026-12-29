"""Local dashboard server: a read-only JSON API, the page, and recorded output files.

Security posture (the release gates for a tool with no users):
- Binds to the loopback address only. There is no option to bind elsewhere.
- Refuses requests whose Host header is not a loopback name on this port (blocks DNS rebinding).
- GET only. Every other method gets 405. Approvals and retries stay on the CLI.
- Serves a file only when the database records it as an artifact of that asset, and only from the output folder.
"""

from __future__ import annotations

import json
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from tbj_asset_factory.config import Settings
from tbj_asset_factory.dashboard import api
from tbj_asset_factory.storage.database import create_sqlite_engine
from tbj_asset_factory.storage.jobs import JobStore
from tbj_asset_factory.storage.repository import AssetRepository

STATIC_DIR = Path(__file__).resolve().parent / "static"
LOOPBACK_NAMES = frozenset({"127.0.0.1", "localhost"})
ASSET_ID = re.compile(r"^[a-z0-9_]{1,128}$")
DEFAULT_PORT = 8765
CONTENT_SECURITY_POLICY = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
)


class DashboardServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, port: int, settings: Settings, repository: AssetRepository) -> None:
        super().__init__(("127.0.0.1", port), DashboardHandler)
        self.settings = settings
        self.repository = repository
        self.jobs = JobStore(repository.engine)


def make_server(settings: Settings, port: int = DEFAULT_PORT) -> DashboardServer:
    repository = AssetRepository(create_sqlite_engine(settings.database_path))
    if not repository.schema_ready():
        raise RuntimeError("the database has no tables yet; run 'init' first")
    return DashboardServer(port, settings, repository)


def host_allowed(host_header: str | None, port: int) -> bool:
    if not host_header:
        return False
    name, separator, given_port = host_header.rpartition(":")
    if not separator:
        return False
    return name in LOOPBACK_NAMES and given_port == str(port)


class DashboardHandler(BaseHTTPRequestHandler):
    server: DashboardServer

    def do_GET(self) -> None:  # noqa: N802 - http.server naming
        if not host_allowed(self.headers.get("Host"), self.server.server_address[1]):
            self._send(403, "text/plain; charset=utf-8", b"forbidden host")
            return
        path = urlsplit(self.path).path
        if path in ("/", "/index.html"):
            self._send(200, "text/html; charset=utf-8", (STATIC_DIR / "index.html").read_bytes())
        elif path == "/static/app.js":
            self._send(200, "text/javascript; charset=utf-8", (STATIC_DIR / "app.js").read_bytes())
        elif path == "/api/assets":
            self._json(api.asset_list(self.server.repository))
        elif path.startswith("/api/assets/"):
            self._asset_route(path[len("/api/assets/") :])
        elif path.startswith("/files/"):
            self._file(unquote(path[len("/files/") :]))
        else:
            self._send(404, "text/plain; charset=utf-8", b"not found")

    def do_POST(self) -> None:  # noqa: N802
        self._method_not_allowed()

    do_PUT = do_PATCH = do_DELETE = do_POST  # noqa: N815

    def _asset_route(self, rest: str) -> None:
        asset_id, _, sub = rest.partition("/")
        if not ASSET_ID.match(asset_id):
            self._send(404, "text/plain; charset=utf-8", b"not found")
            return
        repository = self.server.repository
        if sub == "":
            data = api.asset_detail(repository, asset_id)
        elif sub == "job":
            data = api.job_detail(self.server.jobs, asset_id)
        elif sub == "files":
            data = api.version_files(repository, asset_id)
        else:
            data = None
        if data is None:
            self._send(404, "text/plain; charset=utf-8", b"not found")
        else:
            self._json(data)

    def _file(self, relative: str) -> None:
        parts = relative.split("/")
        if (
            not relative
            or relative.startswith("/")
            or "\\" in relative
            or ".." in parts
            or not ASSET_ID.match(parts[0])
            or api.recorded_file(self.server.repository, parts[0], relative) is None
        ):
            self._send(404, "text/plain; charset=utf-8", b"not found")
            return
        output_root = self.server.settings.output_dir.resolve()
        target = (output_root / relative).resolve()
        if not target.is_relative_to(output_root) or not target.is_file():
            self._send(404, "text/plain; charset=utf-8", b"not found")
            return
        self._send(200, api.content_type(relative), target.read_bytes())

    def _json(self, data: object) -> None:
        body = json.dumps(data, indent=2, sort_keys=True).encode("utf-8")
        self._send(200, "application/json; charset=utf-8", body)

    def _method_not_allowed(self) -> None:
        self._send(405, "text/plain; charset=utf-8", b"read-only: use the command line to change anything", {"Allow": "GET"})

    def _send(self, status: int, content_type: str, body: bytes, extra: dict[str, str] | None = None) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy", CONTENT_SECURITY_POLICY)
        for name, value in (extra or {}).items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002 - base class signature
        return
