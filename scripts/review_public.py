"""Verify the published 107 files. Full four additional recordings use check_r28.py."""
from hashlib import sha256
import json
from check_r28 import BASE, verify

if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    pins = json.loads((BASE / "SHA256.json").read_bytes())
    recordings = {"IDE.webm", *(f"界面/{w}/交互.webm" for w in ("1440", "1280", "390"))}
    assert len(pins) == 111 and {n for n in pins if n.endswith(".webm")} == recordings
    for n in recordings:
        pins.pop(n)
    for name, digest in pins.items():
        f = (BASE / name).resolve()
        assert f.is_relative_to(BASE) and sha256(f.read_bytes()).hexdigest() == digest, name
    results = [verify("1440", stem) for stem in ("number", "url")]
    assert results[0][1] == results[1][1]
    results.extend(verify(width, "manual") for width in ("1440", "1280", "390"))
    assert len({run for run, _ in results}) == 5
    print("PASS", len(pins), "published digests (four videos held separately), five runs, ten Markdown exports, no inference")
