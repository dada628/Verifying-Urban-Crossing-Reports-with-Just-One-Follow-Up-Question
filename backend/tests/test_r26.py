"""No test resolves or reads the private capture. All cases below are synthetic."""
from math import degrees
from urllib.error import HTTPError

import pytest

from scripts import collect_fresh_holdout as api
from scripts import fresh_sampling as s
from scripts import verify_holdout_fresh as v

START="2026-11-16T00:00:00Z"
END="2026-12-14T00:00:00Z"
DATE="Mon, 14 Dec 2026 00:00:01 GMT"


def row(n,x=0,objects=()):
    return dict(note_id=n,lat=0.,lon=degrees(x/6371000),objects=list(objects),reason=None)


@pytest.mark.parametrize("distance,near", [(99,True),(100,True),(101,False)])
def test_boundary(distance,near):
    assert bool(s.edges(row(1),row(2,distance)))==near


def test_transitive():
    rows=[row(11,98),row(12,190),row(13,285)]
    rows[0]["reason"]="PRIVATE"
    assert all(x["reason"]=="HISTORICAL_LINK" for x in s.groups(rows,[row(10)])["records"])


def test_id_and_types():
    assert "ID" in s.edges(row(1),row(1,800000))
    assert s.edges(row(1,0,["node/7"]),row(2,9000,["node/7"]))==["OBJECT"]
    assert not s.edges(row(1,0,["way/7"]),row(2,9000,["node/7"]))
    assert len({r["group"] for r in s.groups([row(1),row(1,800000)],[])["records"]})==1


def feature(i=0):
    text="I checked this crossing here today. Missing zebra."
    return dict(geometry=dict(type="Point",coordinates=[-2.5+i*.005,53.5]),
                properties=dict(id=90000000+i,date_created=START,comments=[
                  dict(date=START,action="opened",text=text,user="discard"),
                  dict(date="2026-11-18T00:00:00Z",action="commented",text="I saw this crossing.")]))


def event(i=0):
    return s.project(feature(i),"Manchester",END)


def form(r,i=0):
    return dict(event_sha256=s.digest(s.dump(r)),reviewed=True,privacy_ok=True,object_checked=True,
                state="ASK" if i<8 else "DIRECT" if i<13 else "WAIT",tasks={k:[k] for k in
                    (["L0"] if 8<=i<13 else ["L0","LN","T","R"])},meaning="synthetic",
                site_quote="I checked this crossing here today" if i<8 else "",obstructed=False,
                weak=13<=i<19,object_quote="crossing",range_quote="here",time_quote="today",
                followup="OBSERVATION",reply_quote="I saw this crossing.",answer_fact="origin",
                forbidden=["removed"],photo=None)


@pytest.mark.parametrize("mutation",["future","pre","wrong","no_text","private","object"])
def test_projection(mutation):
    f=feature()
    comments=f["properties"]["comments"]
    if mutation in ("future","pre","wrong"):
        if mutation=="future":
            comments[1]["date"]=END
        if mutation=="pre":
            comments[0]["date"]=f["properties"]["date_created"]="2026-11-14T23:59:59Z"
        if mutation=="wrong":
            comments[0]["action"]="closed"
        with pytest.raises(ValueError):
            s.project(f,"Manchester",END)
        return
    comments[0]["text"]={"private":"crossing mail x@example.com","no_text":"",
                         "object":"missing crossing Way/007 and node #12"}[mutation]
    r=s.project(f,"Manchester",END)
    if mutation=="object":
        assert r["objects"]==["node/12","way/7"] and "discard" not in str(r)
    else:
        assert r["reason"] and not r["comments"]


@pytest.mark.parametrize("bad",["site","closure","permission","late","404","tasks","obstruction","digest"])
def test_annotation_gates(tmp_path,bad):
    r=event()
    if bad=="closure":
        r["comments"][1]["action"]="closed"
    f=form(r)
    if bad=="site":
        f["site_quote"]="crossing"
    if bad=="tasks":
        del f["tasks"]["LN"]
    if bad=="obstruction":
        f["obstructed"]=True
    if bad=="digest":
        f["event_sha256"]="x"
    if bad in ("404","permission","late"):
        r["comments"][0]["text"]+=" https://example.org/photo"
        f["event_sha256"]=s.digest(s.dump(r))
        f["photo"]=dict(url="https://example.org/photo",license="CC0" if bad!="permission" else "unknown",
            credit="test",license_url="https://example.org",status=404 if bad=="404" else 200,
            visible=END if bad=="late" else START,note_id=r["note_id"],format="JPEG",width=600,
            height=600,sha256="0"*64,scene_confirmed=True,privacy_checked=True)
    with pytest.raises(ValueError):
        v.certified(r,f,tmp_path)


def test_no_labels_or_future(tmp_path):
    r=event()
    r["comments"][1]["text"]+=" node/7098"
    _,data,ref,history,_=v.certified(r,form(r),tmp_path)
    assert data["source_tag"]=="OSM_HOLDOUT" and "7098" not in str(data)
    assert not ref["eligible_reply"] and "forbidden" not in data and len(history)==1


@pytest.mark.parametrize("failure",[403,429,503,"stale","truncated"])
def test_failure_stop(tmp_path,monkeypatch,failure):
    monkeypatch.setattr(api,"now",lambda:END)
    def get(url):
        if isinstance(failure,int):
            raise HTTPError(url,failure,"",{},None)
        return 200,("Thu, 01 Jan 1970 00:00:00 GMT" if failure=="stale" else DATE),s.dump(
            dict(type="FeatureCollection",features=[{}]*1000 if failure=="truncated" else []))
    result=api.capture(tmp_path/"capture",get,lambda _:None)
    assert result["requests"]==(1 if failure in (403,429) else 3)
    assert not result["complete"]
    with pytest.raises(ValueError,match="REUSE_ONLY"):
        api.capture(tmp_path/"capture",get,lambda _:None)


def populate(root,monkeypatch,n):
    monkeypatch.setattr(api,"now",lambda:END)
    counter=iter(range(12))
    def get(url):
        items=[feature(i) for i in range(n)] if next(counter)==0 else []
        return 200,DATE,s.dump(dict(type="FeatureCollection",features=items))
    api.capture(root/"capture",get,lambda _:None)
    s.write(root/"capture-anchor.json",dict(capture=s.digest((root/"capture/capture.json").read_bytes())))
    for i in range(n):
        r=event(i)
        f=form(r,i)
        if i<6:
            f["photo"]={"test":True,"url":"https://example.org/photo"}
        s.write(root/"review"/(str(r["note_id"])+".json"),f)
    # Simulate image bytes for filesystem tests only. Invalid photo cases above use the real gate.
    monkeypatch.setattr(v,"photo_info",lambda *args:b"synthetic")


def test_shortage(tmp_path,monkeypatch):
    populate(tmp_path,monkeypatch,24)
    assert v.verify(tmp_path,tmp_path/"out",True)==2 and not (tmp_path/"out").exists()


@pytest.mark.parametrize("attack",["future","reference","time","sha","source","write","extra","raw"])
def test_seal_and_tamper(tmp_path,monkeypatch,attack):
    populate(tmp_path,monkeypatch,25)
    out=tmp_path/"out"
    assert v.verify(tmp_path,out,True)==0
    file=next((out/"inputs").glob("*.json"))
    if attack=="extra":
        (out/"leak").write_bytes(b"x")
    elif attack=="raw":
        file=tmp_path/"capture/events.json"
        file.chmod(0o644)
        file.write_bytes(b"[]")
        file.chmod(0o444)
    else:
        file.chmod(0o644)
        if attack!="write":
            raw=s.read(file)
            if attack=="future":
                raw["allowed_segments"][0]["visible_at_utc"]=END
            if attack=="reference":
                raw["reference"]="ASK"
            if attack=="time":
                raw["cutoff_utc"]=END
            if attack=="sha":
                raw["input_fingerprint"]="0"*64
            if attack=="source":
                raw["source_tag"]="SYNTHETIC_DRILL"
            file.write_bytes(s.dump(raw))
            file.chmod(0o444)
    assert v.verify(tmp_path,out)==2
