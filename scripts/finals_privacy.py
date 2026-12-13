"""Read-only audit of reachable historical text. Never print matches or authors."""
from collections import Counter
from pathlib import Path
import json
import subprocess
from check_r23 import git, ROOT, SECRET, JUNK, BINARY, scrub

def run():
    head=git("rev-parse","HEAD").decode().strip()
    counts=Counter()
    findings=[]
    authors=set(git("log","--format=%an <%ae>",head).splitlines())
    rows=git("-c","core.quotePath=false","rev-list","--objects",head).decode().splitlines()
    with subprocess.Popen(["git","cat-file","--batch"],cwd=ROOT,stdin=subprocess.PIPE,stdout=subprocess.PIPE) as pipe:
        for row in rows:
            oid,_,name=row.partition(" ")
            pipe.stdin.write((oid+"\n").encode())
            pipe.stdin.flush()
            digest,kind,size=pipe.stdout.readline().split()
            assert digest.decode()==oid
            data=pipe.stdout.read(int(size))
            assert pipe.stdout.read(1)==b"\n"
            counts[kind.decode()]+=1
            if kind==b"tree":
                continue
            if name and JUNK.search(name):
                findings.append(["review_path",oid])
            ext=Path(name).suffix.lower()
            if ext in BINARY or ext in (".zip",".docx",".pdf"):
                counts["media_or_container"]+=1
                continue
            try:
                body=data.decode("utf-8-sig")
            except UnicodeDecodeError:
                counts["binary"]+=1
                continue
            if name=="backend/tests/compatible_server.py":
                body=body.replace("OPENAI_API_KEY="+"os.urandom(16).hex(),","")
            if SECRET.search(body):
                findings.append(["potential_secret",oid])
            counts["text"]+=1
            if scrub(body)!=body:
                counts["text_needing_path_review"]+=1
        pipe.stdin.close()
        assert pipe.wait()==0
    result=dict(head=head,counts=counts,author_identities=len(authors),review=findings,
                exclusions="HEAD ancestors, text heuristics only. Review metadata, images, containers and permissions manually.")
    print(json.dumps(result,indent=2))
    if findings:
        raise SystemExit(1)

if __name__=="__main__":
    run()
