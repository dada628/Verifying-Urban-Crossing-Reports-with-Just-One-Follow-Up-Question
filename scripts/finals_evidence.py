"""Local-only chain verification and two-commit historical replay. No remote Git operations."""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile
import argparse
import json
import re
import subprocess
from check_r23 import git, scrub, ROOT
from judge import BACK, isolate

ARCHIVE = ROOT/"docs/开发记录/24轮"
CHAINS = ROOT/"docs/ai-evolution"


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read(p):
    return json.loads(p.read_bytes())


def verify():
    refs = "bba212f 966d1ad 1ec7e15 2fcc50c 9b7d3f5 811dcb2 ba8f8bb c5a1786 09b3b65 4c09120".split()
    for ref in refs:
        git("merge-base","--is-ancestor",ref,"HEAD")
        print("ancestor",git("show","-s","--format=%h %s",ref).decode().strip())
    pins = read(ARCHIVE/"第23轮/文件指纹.json")
    with ZipFile(BytesIO(git("archive","--format=zip",pins["revision"],"--","scripts","docs/ai-evolution",
                              "docs/开发记录/24轮/第23轮"))) as z:
        for name,digest in pins["files"].items():
            require(sha256(z.read(name)).hexdigest()==digest,name)
    require(len(pins["files"])==176,"pin count")
    print("PASS 176 historical blobs")
    for n, rounds, pairs in (
        (1,(5,15),[("timeRed","timeGreen"),("fault15","test15")]),
        (2,(11,12),[("red3","ranker"),("red","m3test")]),
        (3,(13,14),[("faults13","test13"),("probe14","probe14e")]),
        (4,(17,18),[("try17b","try17c")]),
        (5,(22,),[])):
        text = (CHAINS/f"Chain-{n:02}.md").read_text("utf8")
        links = re.findall(r"\]\(([^)]+)\)",text)
        for link in links:
            require((CHAINS/link).is_file(),link)
        for i,r in enumerate(rounds):
            src = CHAINS/f"原始摘录/R{r:02}.md"
            raw = src.read_text("utf8")
            require("## user" in raw and "## commentary" in raw and "## final_answer" in raw,r)
            print("PASS chain",n,"public round",r,"sha256",sha256(src.read_bytes()).hexdigest())
            if i<len(pairs):
                events = read(ARCHIVE/f"第{r:02}轮/运行证据.json")
                codes = [events[k]["exit_code"] for k in pairs[i]]
                require(codes==[1,0],pairs[i])
                print("  historic",pairs[i],codes)
        diffs = [x for x in links if x.endswith(".diff")]
        require(len(diffs)==2,n)
        for name in diffs:
            ref = Path(name).stem
            data = git("diff","--no-color",ref+"^",ref,"--","backend/app","backend/main.py",
                       "backend/evaluation","frontend/app","scripts")
            require(data==(CHAINS/name).read_bytes(),ref)
            print("  verified",ref,len(data),"bytes")
    for k,seconds in (("cold2-trial",215.859),("cache-trial",142.719),("installed2-trial",83.375),
                      ("zip-timing",116.547),("cold-trial",127.781),("installed-trial",17.657)):
        v=read(ARCHIVE/f"第23轮/{k}.json")
        require(v.get("wall",v.get("seconds"))==seconds,k)
        print("R23",k,seconds)
    print("PASS 5 chains, 9 public excerpts, 10 diffs; no assertion about missing IDE footage")


def historical(out):
    out.mkdir(parents=True,exist_ok=False)
    for ref,code in [("f8b1f28",1),("d555b6c",0)]:
        dest = out/ref
        with ZipFile(BytesIO(git("archive","--format=zip",ref,"--","backend","fixtures","rules","scripts"))) as z:
            z.extractall(dest)
        args = ["-X","utf8","-m","pytest","-q","backend/tests/test_ranker.py","--tb=short",
                "-k","reserved_diagnostic_id or repeated_action"]
        result = subprocess.run([BACK,*args],cwd=dest,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
        print(ref,args,"exit",result.returncode,flush=True)
        raw=result.stdout.decode("utf8","replace")
        (out/(ref+".txt")).write_bytes(result.stdout)
        print(scrub(raw))
        require(result.returncode==code and ("2 failed" if code else "2 passed") in raw,ref)


if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("--replay",type=Path)
    args=ap.parse_args()
    isolate()
    verify()
    if args.replay:
        historical(args.replay)
