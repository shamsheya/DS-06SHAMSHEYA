from pathlib import Path

import pytest

from src import alerting
from src.utils import load_config

CONFIG = str(Path(__file__).resolve().parents[1] / "config.yaml")
ALERT_VARS = ["SLACK_WEBHOOK_URL", "SMTP_HOST", "SMTP_PORT", "SMTP_USERNAME", "SMTP_PASSWORD",
              "EMAIL_FROM", "EMAIL_TO"]


@pytest.fixture
def sent(monkeypatch):
    """Record every attempted network send instead of performing it."""
    calls = []

    class FakeSMTP:
        def __init__(self, host, port, timeout=None):
            calls.append(("smtp", host, port))

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def starttls(self): ...
        def login(self, *args): ...
        def sendmail(self, *args): ...

    class Response:
        status_code = 200
        text = ""

    def fake_post(url, **kwargs):
        calls.append(("slack", url))
        return Response()

    monkeypatch.setattr(alerting.requests, "post", fake_post)
    monkeypatch.setattr(alerting.smtplib, "SMTP", FakeSMTP)
    for var in ALERT_VARS:
        monkeypatch.delenv(var, raising=False)
    return calls


def enabled_config():
    cfg = load_config(CONFIG)
    cfg["alerting"]["slack"]["enabled"] = True
    cfg["alerting"]["email"]["enabled"] = True
    return cfg


def test_env_defaults(monkeypatch):
    monkeypatch.delenv("KAFKA_TOPIC", raising=False)
    assert load_config(CONFIG)["ingestion"]["kafka"]["topic"] == "ml_stream"
    monkeypatch.setenv("KAFKA_TOPIC", "other")
    assert load_config(CONFIG)["ingestion"]["kafka"]["topic"] == "other"


def test_alerts_off_by_default(sent):
    alerting.alert(load_config(CONFIG), "s", "b")
    assert sent == []


def test_enabled_without_secrets_is_dry_run(sent):
    alerting.alert(enabled_config(), "s", "b")
    assert sent == []


def test_enabled_with_secrets_sends(sent, monkeypatch):
    values = ["https://hooks.invalid/x", "smtp.invalid", "2525", "u", "p", "a@b.invalid", "c@d.invalid"]
    for var, value in zip(ALERT_VARS, values, strict=True):
        monkeypatch.setenv(var, value)
    alerting.alert(enabled_config(), "s", "b")
    assert sent == [("slack", "https://hooks.invalid/x"), ("smtp", "smtp.invalid", 2525)]
