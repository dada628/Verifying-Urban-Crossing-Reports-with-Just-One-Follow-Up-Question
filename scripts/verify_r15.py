"""ASGI acceptance with a fresh database, no external transport."""
import asyncio
from contextlib import closing
from copy import deepcopy
from pathlib import Path
import json
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from backend import main
from backend.app import disclosure
from backend.app.schemas import sha256_json
from scripts.verify_r08 import save
from scripts.verify_r03 import offline

CASE="4927158"
OTHER="5522687"


class Client:
    def __init__(self,loop=None):
        self.cookie=""
        self.loop=loop

    def post(self,op,body,case=CASE):
        async def call():
            messages=[]
            path=f"/api/cases/{case}/{op}"
            headers=[(b"content-type",b"application/json"),(b"cookie",self.cookie.encode())]
            async def receive():
                return {"type":"http.request","body":json.dumps(body).encode()}
            async def send(message):
                messages.append(message)
            await main.app(dict(type="http",path=path,method="POST",headers=headers,
                                scheme="http",http_version="1.1",query_string=b""),receive,send)
            first=messages[0]
            for name,value in first["headers"]:
                if name==b"set-cookie":
                    assert b"httponly" in value.lower() and b"samesite=strict" in value.lower()
                    self.cookie=value.decode().split(";")[0]
            assert b"no-store" in dict(first["headers"])[b"cache-control"]
            return first["status"],json.loads(messages[-1]["body"])
        return self.loop.run_until_complete(call()) if self.loop else asyncio.run(call())


def request(view,op="lock",note=""):
    a=view["current"]
    body=dict(event_id=uuid4().hex,expected_revision=a["revision"],
              input_fingerprint=a["packet"]["review"]["input_fingerprint"])
    if op=="assess":
        body.update(reviewer_note=note)
    else:
        body.update(draft=deepcopy(a["draft"]))
    if op=="reveal":
        body.update(receipt=deepcopy(view["receipt"]))
    return body


def start(client,case=CASE):
    code,a=client.post("assess",{},case)
    assert code==200,a
    code,r=client.post("lock",request(a),case)
    assert code==200,r
    return r
