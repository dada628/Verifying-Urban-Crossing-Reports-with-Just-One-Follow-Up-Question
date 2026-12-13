"""No ports, supplier calls, browser downloads or project mutations in these unit tests."""
import json
import os
from pathlib import Path
import socket
from types import SimpleNamespace

import pytest

from scripts import judge


def test_isolate(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    for name in ("OPENAI_API_KEY", "CROSSING_MODEL_MODE", "CROSSING_JSON_MODE", "NODE_OPTIONS",
                 "PYTHONPATH", "NO_PROXY", "NEXT_TELEMETRY_DISABLED", "PYTHONUTF8", "PYTHONUNBUFFERED"):
        monkeypatch.setenv(name, "test")
    judge.isolate()
    assert Path.cwd() == judge.ROOT
    assert "OPENAI_API_KEY" not in os.environ and "CROSSING_JSON_MODE" not in os.environ
    assert os.environ["CROSSING_MODEL_MODE"] == "offline"


@pytest.mark.parametrize("flag", ["--online", "--mode=online", "--openai"])
def test_no_paid_switch(monkeypatch, flag):
    monkeypatch.setattr(judge.sys, "argv", ["judge", flag])
    with pytest.raises(SystemExit) as err:
        judge.main()
    assert err.value.code == 2


def environment(monkeypatch, tmp_path):
    monkeypatch.setattr(judge, "ROOT", tmp_path)
    monkeypatch.setattr(judge, "FRONT", tmp_path/"frontend")
    monkeypatch.setattr(judge.sys, "version_info", (3, 12))
    monkeypatch.setattr(judge.shutil, "which", lambda name: name)
    monkeypatch.setattr(judge.subprocess, "check_output",
                        lambda cmd, **kw: "v24.14.0" if cmd[0] == "node" else "11.9.0")
    (tmp_path/"scripts").mkdir()


def test_missing_node(monkeypatch, tmp_path):
    environment(monkeypatch, tmp_path)
    monkeypatch.setattr(judge.shutil, "which", lambda name: None)
    with pytest.raises(RuntimeError, match="node"):
        judge.precheck()


def test_private_env(monkeypatch, tmp_path):
    environment(monkeypatch, tmp_path)
    target = tmp_path/".env.local"
    target.write_text("private")
    with pytest.raises(RuntimeError, match="环境"):
        judge.precheck()
    assert target.read_text() == "private"


def test_changed_lock(monkeypatch, tmp_path):
    environment(monkeypatch, tmp_path)
    (tmp_path/"scripts/judge-lock.json").write_text(json.dumps({"pkg": "invalid"}))
    (tmp_path/"pkg").write_text("different")
    with pytest.raises(RuntimeError, match="依赖锁"):
        judge.precheck()


def test_incomplete_environment(tmp_path):
    with pytest.raises(RuntimeError, match="不完整"):
        judge.dependencies(tmp_path/judge.BIN, "missing", SimpleNamespace(wheels=None))


@pytest.mark.parametrize("occupied", [3000, 8000])
def test_port_conflict(monkeypatch, occupied):
    class Probe(socket.socket):
        def bind(self, address):
            if address[1] == occupied:
                raise OSError("busy")
    monkeypatch.setattr(socket, "socket", Probe)
    with pytest.raises(RuntimeError, match=str(occupied)):
        judge.ports()


def test_invalid_python(monkeypatch):
    monkeypatch.setattr(judge.sys, "version_info", (3, 9))
    with pytest.raises(RuntimeError, match="3.12"):
        judge.precheck()
