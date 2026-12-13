"""An expired join may precede the transport finally block by a clock tick."""
from backend.app.model_adapter import Attempt, ModelAdapter


def test_repair_receipt_published_before_http_cleanup():
    now = [0.0]
    adapter = ModelAdapter(clock=lambda:now[0])
    adapter.begin("T01")
    adapter.calls = [
        Attempt(task="T01", start_ms=1, end_ms=6021, remaining_ms=7999, repair=False, outcome="FORMAT_ERROR"),
        Attempt(task="T01", start_ms=6022, end_ms=0, remaining_ms=1978, repair=True, outcome="MODEL_FAILURE"),
    ]
    adapter.connection = object()
    now[0] = 7.999
    first, second = adapter.receipts()
    assert first.outcome=="FORMAT_ERROR"
    assert second.outcome=="MODEL_TIMEOUT"
    assert second.end_ms==7999 and second.repair and second.start_ms==6022
    # A late transport completion must not mutate the already published copy.
    adapter.calls[1].outcome = "RECEIVED"
    assert second.outcome=="MODEL_TIMEOUT"
