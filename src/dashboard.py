"""Local web dashboard for DriftSense.

Read-only view over the artefacts written by the CLI (metrics, registry, charts, log),
plus buttons that launch the same CLI commands as subprocesses. No ML logic lives here.
"""
import argparse
import json
import os
import runpy
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any, Dict, List

if __name__ == "__main__" and not __package__:
    # Launched by file path rather than as src.dashboard, so relative imports cannot resolve.
    from streamlit.runtime.scriptrunner import get_script_run_ctx

    _root = Path(__file__).resolve().parent.parent
    if str(_root) not in sys.path:
        sys.path.insert(0, str(_root))
    if get_script_run_ctx(suppress_warning=True) is not None:
        # "streamlit run src/dashboard.py": this file is the Flask server, so show the Streamlit app.
        import streamlit as st

        runpy.run_path(str(_root / "streamlit_app.py"), run_name="__main__")
        st.stop()
    # "python src/dashboard.py": re-run as a package module.
    runpy.run_module("src.dashboard", run_name="__main__", alter_sys=True)
    sys.exit()

import pandas as pd  # noqa: E402
from flask import Flask, abort, jsonify, render_template, request, send_from_directory  # noqa: E402

from .utils import ensure_dir, load_config  # noqa: E402

LOCAL_HOSTS = {"localhost", "127.0.0.1"}


class JobRunner:
    """Runs one CLI pipeline at a time and keeps its output in a log file."""

    def __init__(self, config_path: str, data_dir: str, log_path: str):
        py = [sys.executable, "-u", "-m"]
        generate = ("Generating data", py + ["src.data_generator", "--out", data_dir])
        train = ("Training baseline", py + ["src.cli", "init-model", "--config", config_path])
        watch = ("Monitoring stream", py + ["src.cli", "run-monitor", "--config", config_path])
        self.jobs = {"pipeline": [generate, train, watch], "monitor": [watch]}
        self.log_path = log_path
        self._lock = threading.Lock()
        self.state: Dict[str, Any] = {"running": False, "job": None, "step": None, "error": None,
                                      "started": None, "finished": None}

    def start(self, job: str) -> bool:
        with self._lock:
            if self.state["running"]:
                return False
            self.state = {"running": True, "job": job, "step": None, "error": None,
                          "started": time.time(), "finished": None}
        threading.Thread(target=self._run, args=(self.jobs[job],), daemon=True).start()
        return True

    def _run(self, steps: List) -> None:
        error = None
        try:
            ensure_dir(os.path.dirname(self.log_path) or ".")
            with open(self.log_path, "w", encoding="utf-8") as log:
                for name, cmd in steps:
                    self.state["step"] = name
                    log.write(f"--- {name} ---\n")
                    log.flush()
                    code = subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT).returncode
                    if code != 0:
                        error = f"{name} failed (exit code {code}). See the log below."
                        break
        except Exception as e:
            error = f"Could not run the job: {e}"
        self.state.update(running=False, step=None, error=error, finished=time.time())


def _read_registry(path: str) -> List[Dict]:
    if not os.path.exists(path):
        return []
    # Round-trip through JSON so NaN becomes null.
    return json.loads(pd.read_csv(path).to_json(orient="records"))


def _tail(path: str, lines: int = 200) -> str:
    if not os.path.exists(path):
        return ""
    with open(path, encoding="utf-8", errors="replace") as f:
        return "".join(f.readlines()[-lines:])


def create_app(config_path: str = "config.yaml") -> Flask:
    cfg = load_config(config_path)
    out = cfg["output_dirs"]
    metrics_path = out.get("metrics_path", "outputs/metrics.json")
    charts_dir = Path(out["charts_dir"]).resolve()
    job_log = os.path.join(out["logs_dir"], "dashboard_job.log")
    data_dir = os.path.dirname(cfg["data"]["baseline_path"]) or "."
    runner = JobRunner(config_path, data_dir, job_log)

    app = Flask(__name__)
    app.config["runner"] = runner
    last_metrics: Dict[str, Any] = {}

    @app.before_request
    def local_only():
        # Reject DNS-rebinding and cross-site requests: this server can start processes.
        if request.host.rsplit(":", 1)[0] not in LOCAL_HOSTS:
            abort(403)
        if request.method == "POST" and request.headers.get("X-DriftSense") != "1":
            abort(403)

    @app.get("/")
    def index():
        return render_template("dashboard.html")

    @app.get("/api/state")
    def state():
        nonlocal last_metrics
        try:
            with open(metrics_path, encoding="utf-8") as f:
                last_metrics = json.load(f)
        except FileNotFoundError:
            last_metrics = {}
        except (OSError, json.JSONDecodeError):
            pass  # the monitor is mid-write; keep the previous snapshot
        try:
            registry = _read_registry(out["registry_path"])
        except (OSError, ValueError):
            registry = []
        charts = sorted(p.name for p in charts_dir.glob("*.png")) if charts_dir.exists() else []
        alerting = cfg.get("alerting", {})
        return jsonify(
            job=runner.state,
            metrics=last_metrics,
            registry=registry,
            charts=charts,
            log=_tail(job_log) or _tail(os.path.join(out["logs_dir"], "run.log")),
            config={
                "detector": cfg["concept_drift"]["detector"],
                "aggregate_rule": cfg["drift"].get("aggregate_rule", "any"),
                "strategy": cfg["retraining"]["strategy"],
                "retrain_on": cfg["retraining"]["retrain_on"],
                "slack": bool(alerting.get("slack", {}).get("enabled")),
                "email": bool(alerting.get("email", {}).get("enabled")),
            },
        )

    @app.post("/api/run/<job>")
    def run(job: str):
        if job not in runner.jobs:
            abort(404)
        if not runner.start(job):
            return jsonify(error="A job is already running."), 409
        return jsonify(ok=True), 202

    @app.get("/charts/<path:name>")
    def chart(name: str):
        return send_from_directory(charts_dir, name, max_age=0)

    return app


def main():
    parser = argparse.ArgumentParser(description="DriftSense local dashboard")
    parser.add_argument("--config", default="config.yaml")
    parser.add_argument("--port", type=int, default=8501)
    args = parser.parse_args()
    create_app(args.config).run(host="127.0.0.1", port=args.port, threaded=True)


if __name__ == "__main__":
    main()
