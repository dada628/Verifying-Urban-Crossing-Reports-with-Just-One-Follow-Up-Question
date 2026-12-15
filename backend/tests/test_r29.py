"""All markers are generated in memory. Never use real credentials or machine identities."""
from io import BytesIO
from zipfile import ZipFile
from urllib.parse import quote
import pytest
from scripts import audit_release_hygiene as audit

def test_hidden_paths():
    name="Z"+":\\"+"Users\\fiction\\trace.log"
    for sample in [name,quote(name,safe=""),quote(quote(name,safe=""),safe="")]:
        assert audit.inspect_text(sample)["local"]

@pytest.mark.parametrize("sample,category", [
    ("fake"+"@"+"demo.org","email"),
    ("sk-"+"x"*30,"credential"),
    ("Bearer "+"Y"*24,"credential"),
    ("Cookie: T="+"F"*18,"credential"),
    ('"provider_'+'payload": {"value": 5}',"private_payload"),
    ("wxid_"+"f"*5,"local")
])
def test_red_flags(sample,category):
    assert audit.inspect_text(sample)[category]

@pytest.mark.parametrize("sample",[
    "https://www.openstreetmap.org/copyright",
    "Matt Brown | Colourful crossing | CC BY 2.0",
    "OPENAI_API_KEY="+"<your_key_here>",
    "https://creativecommons.org/licenses/by/2.0/",
])
def test_public(sample):
    assert not audit.inspect_text(sample)

def test_nested_and_duplicate(tmp_path):
    data=BytesIO()
    with ZipFile(data,"w") as z:
        z.writestr("file.txt","X"+":/secret/log")
    for file in ["first.zip","copy.zip","wrong.txt"]:
        (tmp_path/file).write_bytes(data.getvalue())
    result=audit.collect(["first.zip","copy.zip","wrong.txt"],tmp_path)
    assert result["counts"]["disguise"]==1 and result["counts"]["local"]==3
    assert len(result["duplicate_zips"])==1

@pytest.mark.parametrize("name",["fixtures/.r26-private/input.json","fixtures/holdout_fresh/x",".env","sub/x.sqlite3"])
def test_private_name(name):
    assert audit.classify(name,b"{}")["excluded_material"]

def test_anchor_and_escape(tmp_path):
    (tmp_path/"README.md").write_text("## 结果\n[a](#结果) [b](#x) [c](../README.md) ![d](none.png)", "utf8")
    assert audit.links(tmp_path)["broken"]==["#x","../README.md","none.png"]

def test_digest_mutation():
    assert audit.digest(b"frozen")!=audit.digest(b"mutated")

def test_reject_rehashed_or_extra_file(tmp_path):
    from scripts.r29_candidate import check
    audit.save(tmp_path/'RELEASE.json',{'files':[{'path':'a','after':audit.digest(b'v1')}]})
    f=tmp_path/'a'
    f.write_bytes(b'v1')
    check(tmp_path)
    f.write_bytes(b'v2')
    with pytest.raises(ValueError,match='digest mismatch'):check(tmp_path)
    f.write_bytes(b'v1')
    (tmp_path/'.env').write_bytes(b'')
    with pytest.raises(ValueError,match='inventory mismatch'):check(tmp_path)


def test_redaction_keeps_json_and_evidence():
    from scripts.r29_candidate import clean
    raw={"where":"Z"+":/Users"+"/fiction/log","error":"FAILED"}
    import json
    out=json.loads(clean(json.dumps(raw)))
    assert out["error"]=="FAILED" and "fiction" not in out["where"]
