import json
import sys
import time

import pytest
import yaml

from src.dashboard import create_app

POST_HEADERS = {"X-DriftSense": "1"}


@pytest.fixture
def app(tmp_path):
    with open("config.yaml", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    cfg["output_dirs"] = {
        "models_dir": str(tmp_path / "models"),
        "registry_path": str(tmp_path / "models" / "registry.csv"),
        "logs_dir": str(tmp_path / "logs"),
        "charts_dir": str(tmp_path / "charts"),
        "metrics_path": str(tmp_path / "metrics.json"),
    }
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return create_app(str(path))


def wait(runner):
    deadline = time.time() + 20
    while runner.state["running"] and time.time() < deadline:
        time.sleep(0.05)
    assert not runner.state["running"]


def test_empty_state_and_page(app):
    client = app.test_client()
    assert client.get("/").status_code == 200
    body = client.get("/api/state").get_json()
    assert body["metrics"] == {} and body["registry"] == [] and body["charts"] == []


def test_partial_metrics_write_keeps_last_snapshot(app, tmp_path):
    client = app.test_client()
    metrics = tmp_path / "metrics.json"
    metrics.write_text(json.dumps({"windows": [1]}))
    assert client.get("/api/state").get_json()["metrics"] == {"windows": [1]}
    metrics.write_text('{"windows": [')
    assert client.get("/api/state").get_json()["metrics"] == {"windows": [1]}


def test_rejects_cross_site_and_foreign_host(app):
    client = app.test_client()
    assert client.post("/api/run/monitor").status_code == 403
    assert client.get("/api/state", headers={"Host": "evil.example"}).status_code == 403
    assert client.post("/api/run/nope", headers=POST_HEADERS).status_code == 404


def test_job_success_failure_and_single_flight(app):
    client, runner = app.test_client(), app.config["runner"]
    runner.jobs["monitor"] = [("ok", [sys.executable, "-c", "import time; time.sleep(1)"])]
    assert client.post("/api/run/monitor", headers=POST_HEADERS).status_code == 202
    assert client.post("/api/run/monitor", headers=POST_HEADERS).status_code == 409
    wait(runner)
    assert runner.state["error"] is None
    runner.jobs["monitor"] = [("bad", [sys.executable, "-c", "raise SystemExit(3)"])]
    assert client.post("/api/run/monitor", headers=POST_HEADERS).status_code == 202
    wait(runner)
    assert "exit code 3" in runner.state["error"]
