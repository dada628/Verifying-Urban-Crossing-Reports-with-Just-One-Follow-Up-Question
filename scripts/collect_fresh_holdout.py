"""Single R26 capture. No arguments read only. No accounts, credentials or retry loop."""
import argparse
import sys
import time
from datetime import datetime
from email.utils import parsedate_to_datetime
from pathlib import Path
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, Request, build_opener
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from scripts.fresh_sampling import (
    P, PIN, PRIVATE, FINAL, LABEL, now, require, digest, pin_check, project, groups, history,
    hashes, lock, read, write, json, Counter, utc
)

URL = "https://api.openstreetmap.org/api/0.6/notes/search.json"
AGENT = "CrossingReview/26.1 (university crossing verification; small read-only sample)"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def query(box, end):
    return URL+"?"+urlencode({"q":"crossing","bbox":",".join(map(str,box)), "closed":-1,
        "limit":1000,"from":P["start"],"to":end,"sort":"created_at","order":"oldest"})


def fetch(url):
    req = Request(url,headers={"User-Agent":AGENT,"Accept":"application/json"})
    with build_opener(NoRedirect).open(req,timeout=20) as res:
        return res.status, res.headers.get("Date"), res.read(8000001)


def request(city, end, get):
    url = query(P["boxes"][city],end)
    report = dict(city=city,url=url,method="GET",started=now(),http=None,count=None,
                  error=None,retries=0,received=0)
    rows = []
    try:
        status, date, data = get(url)
        report.update(http=status,server_date=date,sha256=digest(data),received=len(data))
        require(status==200 and len(data)<=8000000,"HTTP_OR_SIZE")
        body = json.loads(data)
        items = body["features"]
        require(body["type"]=="FeatureCollection" and type(items) is list,"RESPONSE")
        report["count"] = len(items)
        require(len(items)<1000,"TRUNCATED")
        require(date and utc(parsedate_to_datetime(date).isoformat()) >= end,"STALE_SOURCE")
        for item in items:
            rows.append(project(item, city, end))
    except HTTPError as e:
        report.update(http=e.code,error="HTTP_"+str(e.code))
        e.close()
    except Exception as e:
        report["error"] = str(e) if type(e) is ValueError and str(e).isidentifier() else type(e).__name__
    report["ended"] = now()
    return report, rows if not report["error"] else []


def capture(root, get=fetch, pause=time.sleep):
    require(not root.exists(), "REUSE_ONLY")
    end = min(P["stop"],now())
    require(end>P["start"],"WINDOW_NOT_STARTED")
    root.mkdir(parents=True,exist_ok=False)
    write(root/"start.json",dict(protocol=PIN,cutoff=end,created=now(),license=LABEL))
    records,logs = [],[]
    failures = 0
    for city in P["boxes"]:
        if logs:
            pause(2.1)
        event,rows = request(city,end,get)
        write(root/"requests"/(city+".json"), event)
        records.extend(rows)
        logs.append(event)
        print(city, event["http"], event["count"], event["error"] or "OK", flush=True)
        failures = failures+1 if event["error"] else 0
        if event["http"] in (401,403,429) or failures>=3:
            break
    graph = groups(records,history())
    write(root/"events.json",records)
    write(root/"groups.json",graph)
    reasons = Counter(r["reason"] or "PENDING_REVIEW" for r in graph["records"])
    complete = len(logs)==len(P["boxes"]) and all(not t["error"] for t in logs)
    counts = [t["count"] for t in logs if t["count"] is not None]
    result = dict(version=P["version"],cutoff=end,protocol=PIN,requests=len(logs),parsed=len(records),
                  raw_received=sum(counts) if counts else None,complete=complete,
                  excluded_or_pending=dict(reasons), unqueried=list(P["boxes"])[len(logs):],
                  responses=logs, hashes=hashes(root))
    write(root/"capture.json",result)
    lock(root)
    return result


def main():
    ap=argparse.ArgumentParser()
    ap.add_argument("--collect",action="store_true",help="first and only network capture")
    args=ap.parse_args()
    pin_check()
    root=PRIVATE/"capture"
    if FINAL.exists() or root.exists() or not args.collect:
        print("READ_ONLY: reuse or verify existing capture; no network")
    else:
        result=capture(root)
        write(PRIVATE/"capture-anchor.json",{"capture":digest((root/"capture.json").read_bytes())})
        (PRIVATE/"capture-anchor.json").chmod(0o444)
        print("CAPTURE ONLY",result["complete"],result["excluded_or_pending"])
    from scripts.verify_holdout_fresh import verify
    return verify()


if __name__=="__main__":
    sys.exit(main())
