"""Check committed R28 evidence without servers, external requests or model dependencies."""
from pathlib import Path
from hashlib import sha256
import json

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / "docs/开发记录/国一冲刺8轮/第28轮"
RUN = BASE / "运行"


def verify(directory, stem):
    path = RUN / directory
    payload = json.loads((path / (stem + ".json")).read_bytes())
    lines = (path / (stem + ".sse")).read_text("utf8").splitlines()
    frames = [json.loads(line.removeprefix("data: ")) for line in lines if line]
    stages = ["start", "snapshot", "T01", "T05", "gate", "rank", "T04"]
    assert [row["stage"] for row in frames] == stages
    assert [row["seq"] for row in frames] == list(range(len(stages)))
    assert all(0 <= x["ms"] <= y["ms"] for x, y in zip(frames, frames[1:]))
    assert {row["stage"]:row["data"] for row in frames[1:]} == payload
    receipt = payload["T04"].pop("receipt")
    assert {row["run"] for row in frames} == {receipt["run"]}
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    assert receipt["digest"] == "sha256:" + sha256(canonical.encode()).hexdigest()
    snapshot, plan = payload["snapshot"], payload["rank"]
    assert receipt["input_fingerprint"] == snapshot["input_fingerprint"]
    assert all(receipt[k] == plan[k] for k in plan)
    assert not plan["calls"] and not plan["matrix"] and not payload["gate"]["asked_count"]
    assert not payload["T05"]["model_calls"] and not payload["T05"]["candidate_count"]
    if stem == "manual":
        assert snapshot["photo"]["status"] == "UNVERIFIED"
        assert plan["state"] == "WAIT" and plan["reason"] == "HIGH_OBSTRUCTION_RISK"
        assert plan["actions"] == ["L0", "LN", "T", "R"] and plan["total_cost"] == 4
    else:
        assert plan["state"] == "DIRECT" and plan["actions"] == ["LN"] and plan["total_cost"] == 1
    for language in ("zh", "en"):
        text = (path / f"{stem}-{language}.md").read_text("utf8")
        assert text == payload["T04"][language]["markdown"]
        assert snapshot["input_fingerprint"] in text
        assert all(line in text for line in snapshot["segments"][0]["text"].splitlines())
    print("PASS", directory, stem, receipt["run"], plan["state"], plan["total_cost"])
    return receipt["run"], snapshot["projection_hash"]


if __name__ == "__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    pins = json.loads((BASE / "SHA256.json").read_bytes())
    for name, digest in pins.items():
        f = (BASE / name).resolve()
        assert f.is_relative_to(BASE) and sha256(f.read_bytes()).hexdigest() == digest, name
    results = [verify("1440", stem) for stem in ("number", "url")]
    assert results[0][1] == results[1][1]
    results.extend(verify(width, "manual") for width in ("1440", "1280", "390"))
    assert len({run for run, _ in results}) == 5
    print("PASS", len(pins), "archive digests, five runs, ten Markdown exports, no inference")
