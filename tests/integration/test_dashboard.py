"""The read-only dashboard, served on a random loopback port with real data."""

import hashlib
import http.client
import json
import threading
from pathlib import Path

import pytest

from tbj_asset_factory.cli.main import main
from tbj_asset_factory.config import Settings
from tbj_asset_factory.dashboard.server import host_allowed, make_server
from tbj_asset_factory.storage.database import create_sqlite_engine
from tbj_asset_factory.storage.jobs import JobStore
from tbj_asset_factory.storage.repository import ArtifactRecord, AssetRepository

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "vehicles" / "testmaker_block.json"
ASSET = "vehicle_testmaker_block"
RENDER = f"{ASSET}/v1/geometry/renders/front_ortho.png"
PNG = b"\x89PNG\r\n\x1a\n" + b"fake-but-recorded"


@pytest.fixture
def running(factory_root: Path):
    root = ["--root", str(factory_root)]
    spec_path = factory_root / "testmaker_block.json"
    spec_path.write_text(FIXTURE.read_text(encoding="utf-8"), encoding="utf-8")
    assert main([*root, "init"]) == 0
    assert main([*root, "asset", "register", str(spec_path), "--project", "straits_run"]) == 0

    settings = Settings.load(factory_root)
    repository = AssetRepository(create_sqlite_engine(settings.database_path))
    recorded = settings.output_dir / RENDER
    recorded.parent.mkdir(parents=True)
    recorded.write_bytes(PNG)
    unrecorded = settings.output_dir / ASSET / "v1" / "unrecorded.txt"
    unrecorded.write_text("not recorded", encoding="utf-8")
    repository.record_artifacts(
        ASSET,
        1,
        [ArtifactRecord(kind="render", relative_path=RENDER, sha256=hashlib.sha256(PNG).hexdigest(), size_bytes=len(PNG))],
    )

    server = make_server(settings, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield server, repository
    server.shutdown()
    server.server_close()


def _request(server, path: str, method: str = "GET", host: str | None = None):
    port = server.server_address[1]
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=10)
    connection.putrequest(method, path, skip_host=True, skip_accept_encoding=True)
    connection.putheader("Host", host or f"127.0.0.1:{port}")
    connection.endheaders()
    response = connection.getresponse()
    body = response.read()
    headers = {name.lower(): value for name, value in response.getheaders()}
    connection.close()
    return response.status, headers, body


def test_page_has_footer_and_security_headers(running) -> None:
    server, _ = running
    status, headers, body = _request(server, "/")
    assert status == 200
    assert b"Built by TheBooleanJulian" in body
    assert headers["content-type"].startswith("text/html")
    assert "default-src 'self'" in headers["content-security-policy"]
    assert headers["x-content-type-options"] == "nosniff"
    assert _request(server, "/static/app.js")[1]["content-type"].startswith("text/javascript")


def test_api_lists_assets_and_returns_detail(running) -> None:
    server, _ = running
    status, _, body = _request(server, "/api/assets")
    assets = json.loads(body)
    assert status == 200
    assert [asset["asset_id"] for asset in assets] == [ASSET]
    assert assets[0]["latest_version"] == 1

    status, _, body = _request(server, f"/api/assets/{ASSET}")
    assert status == 200
    assert json.loads(body)["production"]["pipeline"] == "vehicle"

    assert _request(server, "/api/assets/vehicle_missing")[0] == 404
    assert _request(server, "/api/assets/..%2Fsecret")[0] == 404


def test_job_endpoint_is_empty_until_a_job_exists(running) -> None:
    server, repository = running
    assert _request(server, f"/api/assets/{ASSET}/job")[0] == 404

    JobStore(repository.engine).open_job(ASSET, 1, "inputs-1")
    status, _, body = _request(server, f"/api/assets/{ASSET}/job")
    assert status == 200
    assert json.loads(body)["state"] == "queued"


def test_recorded_file_is_served(running) -> None:
    server, _ = running
    status, headers, body = _request(server, f"/files/{RENDER}")
    assert status == 200
    assert headers["content-type"] == "image/png"
    assert body == PNG

    listing = json.loads(_request(server, f"/api/assets/{ASSET}/files")[2])
    entry = listing["versions"][0]["files"][0]
    assert entry["previewable"] is True
    assert entry["url"] == f"/files/{RENDER}"


def test_unrecorded_and_escaping_paths_are_refused(running) -> None:
    server, _ = running
    assert _request(server, f"/files/{ASSET}/v1/unrecorded.txt")[0] == 404
    assert _request(server, "/files/../config/factory.yaml")[0] == 404
    assert _request(server, f"/files/{ASSET}/v1/..%2F..%2Fconfig%2Ffactory.yaml")[0] == 404
    assert _request(server, "/files/vehicle_missing/v1/x.png")[0] == 404


def test_every_write_method_is_refused(running) -> None:
    server, _ = running
    for method in ("POST", "PUT", "PATCH", "DELETE"):
        status, headers, _ = _request(server, f"/api/assets/{ASSET}", method=method)
        assert status == 405, method
        assert headers["allow"] == "GET"


def test_foreign_or_portless_host_is_refused(running) -> None:
    server, _ = running
    port = server.server_address[1]
    assert _request(server, "/api/assets", host=f"evil.example:{port}")[0] == 403
    assert _request(server, "/api/assets", host="127.0.0.1")[0] == 403
    assert _request(server, "/api/assets", host=f"127.0.0.1:{port + 1}")[0] == 403


@pytest.mark.parametrize(
    ("host", "allowed"),
    [
        ("127.0.0.1:8765", True),
        ("localhost:8765", True),
        ("localhost:9999", False),
        ("evil.example:8765", False),
        ("127.0.0.1", False),
        (None, False),
    ],
)
def test_host_header_rules(host: str | None, allowed: bool) -> None:
    assert host_allowed(host, 8765) is allowed
