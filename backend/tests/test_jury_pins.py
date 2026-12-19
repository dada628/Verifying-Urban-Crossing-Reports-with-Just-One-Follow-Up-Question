"""A newer development tree can run synthetic tests, never inherit a sealed batch."""
from pathlib import Path
import pytest
from scripts import fresh_sampling as sampling


def test_development_pins_do_not_authorize_a_formal_run():
    sampling.pin_check(development=True)
    assert set(sampling.DEV_REVIEW) <= set(sampling.P["sha256"])
    assert all(sampling.P["sha256"][path] != checksum for path,checksum in sampling.DEV_REVIEW.items())
    with pytest.raises(ValueError,match="^CHANGED "):
        sampling.pin_check()


@pytest.mark.parametrize("name", sorted(sampling.DEV_REVIEW))
def test_development_code_drift_is_refused(monkeypatch,name):
    original = Path.read_bytes
    def tampered(path):
        raw = original(path)
        return raw + b"\n# synthetic drift\n" if path == sampling.ROOT / name else raw
    monkeypatch.setattr(Path,"read_bytes",tampered)
    with pytest.raises(ValueError,match="^CHANGED " + name):
        sampling.pin_check(development=True)
