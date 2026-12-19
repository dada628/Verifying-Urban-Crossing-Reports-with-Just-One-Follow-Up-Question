"""A readiness probe must not create an assessment before a person opens the UI."""
from pathlib import Path
import runpy
import sys
from types import SimpleNamespace

import pytest


@pytest.mark.parametrize("mode", [[], ["--online"]])
def test_launcher_probes_do_not_render_a_case(monkeypatch, mode):
    script = Path(__file__).resolve().parents[2]/"scripts/dev"
    monkeypatch.setattr(sys, "argv", [str(script), "--isolated", *mode])
    d = runpy.run_path(str(script))["main"].__globals__
    calls = []
    d.update(ports=lambda isolated:(18101,13101), run=lambda *args, **kwargs:None,
             launch=lambda *args:SimpleNamespace(poll=lambda:1),
             ready=lambda proc,url:calls.append(url),
             shutil=SimpleNamespace(which=lambda name:name),
             subprocess=SimpleNamespace(run=lambda *args,**kwargs:SimpleNamespace(returncode=0), DEVNULL=-3))
    with pytest.raises(SystemExit, match="exited unexpectedly"):
        d["main"]()
    assert calls==["http://127.0.0.1:18101/api/health","http://127.0.0.1:13101/icon.svg"]
