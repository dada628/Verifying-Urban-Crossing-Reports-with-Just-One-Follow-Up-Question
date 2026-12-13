"""Loopback-only test provider. Retains request counts, never headers or raw input."""
import json
import os
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from time import monotonic, sleep
from hashlib import sha256
from backend.app import t01, t02, t05


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self.server.photos.append(self.path)
        self.send_response(404)
        self.end_headers()

    def do_POST(self):
        assert self.path == "/v1/chat/completions"
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        data = body["messages"][-1]["content"]
        if len(body["messages"]) == 1:
            from backend.evaluation.strategies import contract_only
            task, raw = "B2", contract_only(data)
            p = json.loads(raw)
        elif isinstance(data, list):
            p = json.loads(data[0]["text"])
            url = p["attachment_url"]
            task, raw = "T05", t05.offline_result(url, sha256(t05.local_image(url)).hexdigest())
        else:
            p = json.loads(data)
            task, raw = ("T02", t02.fixture(p)) if "catalogs" in p else ("T01", t01.fixture(p))
        log = self.server.hits
        item = dict(task=task, note=p["note_id"], start_ms=round(1000*(monotonic()-self.server.origin)),
                    payload_hash=sha256(json.dumps(p, sort_keys=True).encode()).hexdigest())
        log.append(item)
        test = self.server.faults.pop(0) if self.server.faults else "ok"
        if self.server.browser and p["note_id"] == 5587611:
            test = "bad"
        if self.server.browser and p["note_id"] == 5625401:
            test = (1.4,"ok")
        if isinstance(test, tuple):
            sleep(test[0])
            test = test[1]
        if test == "close":
            return
        if test == "bad":
            raw = "{"
        if test in ("future","foreign","state","gain","level"):
            out = json.loads(raw)
            if test == "future":
                out["observations"][0]["refs"][0]["segment_id"] = "future"
            elif test == "foreign":
                out["note_id"] = 5598799
            elif test == "level":
                out["observations"][0]["source_level"] = "VERIFIED"
            else:
                out[test] = "DIRECT" if test=="state" else 99
            raw = json.dumps(out)
        content = json.dumps({"choices":[{"finish_reason":"stop","message":{"content":raw}}]}).encode()
        item["end_ms"] = round(1000*(monotonic()-self.server.origin))
        try:
            self.send_response(200)
            self.send_header("Content-Length",str(len(content)))
            self.end_headers()
            self.wfile.write(content)
        except OSError:
            pass


@contextmanager
def mock(browser=False):
    with ThreadingHTTPServer(("127.0.0.1",0), Handler) as server:
        server.origin, server.hits, server.faults = monotonic(), [], []
        server.browser = browser
        server.photos = []
        server.config = dict(OPENAI_API_KEY=os.urandom(16).hex(), CROSSING_MODEL_MODE="online",
                             OPENAI_BASE_URL=f"http://127.0.0.1:{server.server_port}/v1",
                             OPENAI_MODEL="test-text", OPENAI_VISION_MODEL="test-vision")
        Thread(target=server.serve_forever, args=(.02,), daemon=True).start()
        try:
            yield server
        finally:
            server.shutdown()


if __name__=="__main__":
    import sys
    from pathlib import Path
    import uvicorn
    from backend import main
    main.DATABASE=Path(sys.argv[1])
    with mock(browser=True) as srv:
        os.environ.update(srv.config)
        if sys.argv[2]=="missing":
            os.environ.pop("OPENAI_API_KEY")
        api=uvicorn.Server(uvicorn.Config(main.app,host="127.0.0.1",port=8000,log_level="warning"))
        worker=Thread(target=api.run,daemon=True)
        worker.start()
        sys.stdin.readline()
        api.should_exit=True
        worker.join(8)
        assert srv.config["OPENAI_API_KEY"].encode() not in main.DATABASE.read_bytes()
        Path(sys.argv[3]).write_text(json.dumps(srv.hits,indent=2),"utf8")
