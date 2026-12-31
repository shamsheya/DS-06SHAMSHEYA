import json
import subprocess
import sys

import pytest
import streamlit as st
import yaml
from streamlit.testing.v1 import AppTest


def feature(js, psi, breach, **pvalue):
    return {"js_divergence": js, "psi": psi, "breach": breach, **pvalue}


# Both files must work as the Streamlit Cloud main file.
@pytest.fixture(params=["streamlit_app.py", "src/dashboard.py"])
def app(request, tmp_path, monkeypatch):
    with open("config.yaml", encoding="utf-8") as f:
        cfg = yaml.safe_load(f)
    cfg["data"]["baseline_path"] = str(tmp_path / "data" / "train.csv")
    cfg["output_dirs"] = {
        "models_dir": str(tmp_path / "models"),
        "registry_path": str(tmp_path / "models" / "registry.csv"),
        "logs_dir": str(tmp_path / "logs"),
        "charts_dir": str(tmp_path / "charts"),
        "metrics_path": str(tmp_path / "metrics.json"),
    }
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    monkeypatch.setenv("DRIFTSENSE_CONFIG", str(path))
    st.cache_resource.clear()
    return AppTest.from_file(f"../{request.param}", default_timeout=30)


def test_first_visit_has_no_results(app):
    app.run()
    assert not app.exception
    assert "No results yet" in app.info[0].value
    assert [b.disabled for b in app.button] == [False, True]


def test_results_are_displayed(app, tmp_path):
    windows = [
        {"window": i, "data_drift": i == 2, "concept_drift": i == 2, "error_rate": 0.1 * i,
         "model_version": 2 if i == 2 else None,
         "features": {"f1": feature(0.2, 0.3, i == 2, ks_pvalue=1e-9),
                      "cat": feature(0.01, 0.02, False, chi2_pvalue=0.4)}}
        for i in (1, 2)
    ]
    thresholds = {"ks_pvalue_lt": 0.05, "chi2_pvalue_lt": 0.05, "js_divergence_gt": 0.1, "psi_gt": 0.25}
    (tmp_path / "metrics.json").write_text(
        json.dumps({"thresholds": thresholds, "total_windows": 2, "windows": windows}))
    app.run()
    assert not app.exception
    assert [m.value for m in app.metric] == ["2 / 2", "1", "1", "1"]
    assert app.selectbox[0].value == 2
    app.radio[0].set_value("PSI").run()
    assert not app.exception


@pytest.mark.parametrize("args", [["src/dashboard.py"], ["-m", "src.dashboard"]])
def test_flask_dashboard_starts_as_script_or_module(args):
    result = subprocess.run([sys.executable, *args, "--help"], capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    assert "DriftSense local dashboard" in result.stdout
