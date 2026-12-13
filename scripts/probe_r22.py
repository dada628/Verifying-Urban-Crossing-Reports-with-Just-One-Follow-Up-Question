"""Test transport only. Use a loopback HTTP server, never ambient provider credentials."""
from collections import Counter
import json
import os
from unittest.mock import patch

from backend.evaluation.development import development
from backend.evaluation.strategies import ROUTES, transport_probe
from backend.tests.compatible_server import mock


def verify():
    with mock() as srv, patch.dict(os.environ, {**srv.config, "CROSSING_JSON_MODE":"json_object"}):
        total = Counter()
        for item in development():
            for route in ROUTES:
                first = len(srv.hits)
                run, calls = transport_probe(item, route, "loopback", authorized_endpoint=srv.config["OPENAI_BASE_URL"])
                received = [hit["task"] for hit in srv.hits[first:]]
                print(json.dumps(dict(view=item.case_id, route=route, received=received, calls=calls,
                    violations=run.violations, wall_ms=run.elapsed_ms, repairs=run.repairs, degraded=run.degraded)))
                assert received==[a["task"] for a in calls]
                assert run.network_calls==len(received)==sum(t.requests for t in run.stages)
                assert not any(t.fixtures for t in run.stages)
                assert run.excluded=="TRANSPORT_PROBE" and run.raw is not None
                assert received[0]==("B2" if route=="B2" else "T01")
                assert received.count("T05")==int(item.case_id=="CN-02" and route!="Text-Only")
                assert received.count("T02")==int(route not in ("B1","B2") and run.gate.reason=="ELIGIBLE")
                if route!="B2":
                    assert not run.violations
                total.update(received)
        print("PASS loopback development transport",dict(total),len(srv.hits),"actual provider requests 0")
        return total


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("Assertions required")
    verify()
