import numpy as np
import pytest

from src.concept_drift import ConceptDriftDetector


@pytest.mark.parametrize("name", ["adwin", "ddm", "pagehinkley", "kswin"])
def test_detector_quiet_when_stable_and_fires_on_shift(name):
    rng = np.random.default_rng(0)
    det = ConceptDriftDetector(detector=name)
    stable = (rng.random(2000) < 0.2).astype(int)
    shifted = (rng.random(2000) < 0.7).astype(int)
    false_alarms = sum(det.update(e)["change_detected"] for e in stable)
    # KSWIN tests every sample at alpha=0.005, so a few false alarms are expected.
    assert false_alarms <= (40 if name == "kswin" else 0)
    assert any(det.update(e)["change_detected"] for e in shifted)


def test_unknown_detector_rejected():
    with pytest.raises(ValueError):
        ConceptDriftDetector(detector="nope")
