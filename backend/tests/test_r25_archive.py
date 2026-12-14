"""An R22 archive cannot be substituted for a current, or modified, report."""
import json
from pathlib import Path
from shutil import copyfile

import pytest

from scripts import check_r22

ORIGINAL = Path(__file__).resolve().parents[2]/"docs/开发记录/24轮/第22轮/开发验证"


def test_old_rules_are_checked_against_their_own_pins(monkeypatch):
    check_r22.validate(ORIGINAL)
    read = check_r22.read

    def corrupted(path):
        data = read(path)
        if path.name == "r22.json":
            data["rules/branch_catalogs.json"] += " "
        return data

    monkeypatch.setattr(check_r22, "read", corrupted)
    with pytest.raises(AssertionError, match="branch_catalogs"):
        check_r22.validate(ORIGINAL)


def test_archive_does_not_cover_other_reports(tmp_path):
    (tmp_path/"dev").mkdir()
    copyfile(ORIGINAL/"preflight.json", tmp_path/"preflight.json")
    (tmp_path/"dev/report.json").write_text("{}", encoding="utf-8")
    with pytest.raises(AssertionError):
        check_r22.validate(tmp_path)
    gate = check_r22.read(tmp_path/"preflight.json")
    gate["pins"]["rules/ranking.json"] = "0" * 64
    (tmp_path/"preflight.json").write_text(json.dumps(gate), encoding="utf-8")
    with pytest.raises(AssertionError):
        check_r22.validate(tmp_path)
