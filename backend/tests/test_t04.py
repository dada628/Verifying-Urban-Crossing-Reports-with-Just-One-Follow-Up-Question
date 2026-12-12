"""Round 16. R15 and R14 are upstream authorities."""
from backend.tests.test_workbench import local_db
from scripts.verify_r15 import Client,start,request


def test_only_after_reveal(local_db):
    client=Client()
    v=start(client)
    cmd={"scope":"later","lock_id":v["receipt"]["lock_id"],"operation":"read"}
    assert client.post("transfer",cmd)[0]==403
    code,b=client.post("reveal",request(v,"reveal"))
    assert code==200
    code,res=client.post("transfer",cmd)
    assert code==200,res
    assert res["zh"]["handoff"]["target"]==b["later"]["draft"]["handoff"]["target"]
    assert res["zh"]["handoff"]["evidence"]==["n1","n2","b2","b3a","b3"]
