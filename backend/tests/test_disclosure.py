"""The runtime disclosure receipt is independent of historical offline fixtures."""
from backend.tests.test_workbench import local_db


def test_no_receipt_no_bytes(local_db):
    from scripts.verify_r15 import Client
    code,data=Client().post("reveal",{})
    assert code==403 and set(data)=={"detail"}
