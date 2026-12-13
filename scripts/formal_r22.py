"""Check R22 readiness. Exit 2 signals a blocked formal experiment. No paid dispatch."""
import json
from backend.evaluation.holdout import preflight

if __name__ == "__main__":
    status = preflight()
    print(json.dumps(status,indent=2))
    raise SystemExit(2)
