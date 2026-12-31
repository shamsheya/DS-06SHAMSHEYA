"""Streamlit front end for DriftSense (entry point for Streamlit Community Cloud).

Shows the artefacts written by the CLI and launches the same CLI commands.
No ML logic lives here.
"""
import json
import os
import time
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)  # config.yaml uses paths relative to the project root

from src.dashboard import JobRunner, _read_registry, _tail  # noqa: E402
from src.utils import load_config  # noqa: E402

CONFIG = os.environ.get("DRIFTSENSE_CONFIG", "config.yaml")
COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600"]

st.set_page_config(page_title="DriftSense", layout="wide")


@st.cache_resource
def get_runner(config_path: str) -> JobRunner:
    """One runner per server, so visitors cannot start overlapping runs."""
    cfg = load_config(config_path)
    data_dir = os.path.dirname(cfg["data"]["baseline_path"]) or "."
    return JobRunner(config_path, data_dir, os.path.join(cfg["output_dirs"]["logs_dir"], "dashboard_job.log"))


def read_metrics(path: str) -> dict:
    try:
        with open(path, encoding="utf-8") as f:
            st.session_state["metrics"] = json.load(f)
    except FileNotFoundError:
        st.session_state["metrics"] = {}
    except (OSError, json.JSONDecodeError):
        pass  # the monitor is mid-write; keep the previous snapshot
    return st.session_state.get("metrics", {})


def drift_chart(windows: list, metric: str, label: str, threshold: float) -> alt.LayerChart:
    rows = [{"Window": w["window"], "Feature": name, label: values[metric]}
            for w in windows for name, values in w["features"].items()]
    lines = alt.Chart(pd.DataFrame(rows)).mark_line(point=True).encode(
        x=alt.X("Window:Q", axis=alt.Axis(tickMinStep=1)),
        y=alt.Y(f"{label}:Q"),
        color=alt.Color("Feature:N", scale=alt.Scale(range=COLORS), legend=alt.Legend(orient="top")),
        tooltip=["Window", "Feature", alt.Tooltip(f"{label}:Q", format=".3f")],
    )
    rule = alt.Chart(pd.DataFrame({"Threshold": [threshold]})).mark_rule(
        strokeDash=[6, 4], color="gray").encode(y=alt.Y("Threshold:Q", title=label), tooltip=["Threshold"])
    return rule + lines


def error_chart(windows: list) -> alt.LayerChart:
    df = pd.DataFrame([{"Window": w["window"], "Error rate": w["error_rate"],
                        "Concept drift": w["concept_drift"]} for w in windows])
    base = alt.Chart(df).encode(
        x=alt.X("Window:Q", axis=alt.Axis(tickMinStep=1)),
        y=alt.Y("Error rate:Q", axis=alt.Axis(format="%")),
        tooltip=["Window", alt.Tooltip("Error rate:Q", format=".1%"), "Concept drift"],
    )
    marks = base.transform_filter(alt.datum["Concept drift"]).mark_point(
        shape="diamond", size=130, filled=True, color="#dc3c3d", opacity=1)
    return base.mark_line(color=COLORS[0]) + marks


cfg = load_config(CONFIG)
out = cfg["output_dirs"]
runner = get_runner(CONFIG)
job = dict(runner.state)
metrics = read_metrics(out.get("metrics_path", "outputs/metrics.json"))
windows = metrics.get("windows", [])
registry = _read_registry(out["registry_path"])

st.title("DriftSense")
st.caption(f"Detector {cfg['concept_drift']['detector']}, breach rule {cfg['drift'].get('aggregate_rule', 'any')}, "
           f"retraining strategy {cfg['retraining']['strategy']}")

ready = bool(registry) and os.path.exists(cfg["data"]["baseline_path"])
left, right, _ = st.columns([1, 1, 3])
if left.button("Run full pipeline", type="primary", disabled=job["running"], width="stretch"):
    runner.start("pipeline")
    st.rerun()
if right.button("Run monitor only", disabled=job["running"] or not ready, width="stretch",
                help="Needs data and a trained model. Run the full pipeline first."):
    runner.start("monitor")
    st.rerun()

if job["running"]:
    total = metrics.get("total_windows")
    monitoring = job["step"] == "Monitoring stream" and total
    progress = f" {len(windows)} of {total} windows" if monitoring else ""
    st.info(f"{job['step'] or 'Starting'}...{progress}")
elif job["error"]:
    st.error(job["error"])
elif job["finished"]:
    st.success(f"Finished in {job['finished'] - job['started']:.0f} s.")
elif not windows:
    st.info("No results yet. Run the full pipeline to generate data, train a model and monitor the stream.")

if windows:
    tiles = st.columns(5)
    tiles[0].metric("Windows processed", f"{len(windows)} / {metrics['total_windows']}")
    tiles[1].metric("Data drift windows", sum(w["data_drift"] for w in windows))
    tiles[2].metric("Concept drift windows", sum(w["concept_drift"] for w in windows))
    tiles[3].metric("Automatic retrains", sum(w["model_version"] is not None for w in windows))
    if registry:
        tiles[4].metric("Latest model", f"v{registry[-1]['version']}", help=f"AUC {registry[-1]['auc']:.3f}")

    limits = metrics["thresholds"]
    a, b = st.columns(2)
    with a:
        st.subheader("Feature drift by window")
        choice = st.radio("Measure", ["JS divergence", "PSI"], horizontal=True)
        key, limit = (("js_divergence", limits["js_divergence_gt"]) if choice == "JS divergence"
                      else ("psi", limits["psi_gt"]))
        st.altair_chart(drift_chart(windows, key, choice, limit), width="stretch")
        st.caption(f"Dashed line: threshold {limit}")
    with b:
        st.subheader("Model error rate by window")
        if any(w["error_rate"] is not None for w in windows):
            st.altair_chart(error_chart(windows), width="stretch")
            st.caption("Red diamonds: concept drift detected")
        else:
            st.caption("No labels or model were available, so there is no error rate.")

    st.subheader("Statistical tests")
    first = next((i for i, w in enumerate(windows) if w["data_drift"]), 0)
    number = st.selectbox("Window", [w["window"] for w in windows], index=first)
    current = next(w for w in windows if w["window"] == number)
    tests = pd.DataFrame([{
        "Feature": name, "KS p-value": v.get("ks_pvalue"), "Chi-square p-value": v.get("chi2_pvalue"),
        "JS divergence": v["js_divergence"], "PSI": v["psi"], "Breach": "Yes" if v["breach"] else "No",
    } for name, v in current["features"].items()])
    for col in ("KS p-value", "Chi-square p-value"):
        tests[col] = [f"{p:.2g}" if pd.notna(p) else "n/a" for p in tests[col]]
    st.dataframe(tests, hide_index=True, width="stretch")

    with st.expander("All windows"):
        st.dataframe(pd.DataFrame([{
            "Window": w["window"], "Data drift": w["data_drift"], "Concept drift": w["concept_drift"],
            "Error rate": w["error_rate"], "New model": w["model_version"],
        } for w in windows]), hide_index=True, width="stretch")

if registry:
    st.subheader("Model registry")
    models = pd.DataFrame(registry)[["version", "timestamp", "train_rows", "auc", "accuracy", "notes"]]
    models["timestamp"] = pd.to_datetime(models["timestamp"], unit="s")
    st.dataframe(models.iloc[::-1].rename(columns={"timestamp": "saved (UTC)"}), hide_index=True,
                 width="stretch")

charts = sorted(Path(out["charts_dir"]).glob("*.png"))
if charts and not job["running"]:
    with st.expander("Chart files written by the monitor"):
        columns = st.columns(3)
        for i, path in enumerate(charts):
            columns[i % 3].image(path.read_bytes(), caption=path.name)

log = _tail(os.path.join(out["logs_dir"], "dashboard_job.log"))
if log:
    with st.expander("Run log"):
        st.code(log, language=None)

if job["running"]:
    time.sleep(1.5)
    st.rerun()
