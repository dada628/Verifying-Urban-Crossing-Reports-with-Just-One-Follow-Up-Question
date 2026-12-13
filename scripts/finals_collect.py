"""Write redacted derivatives without editing the private terminal output."""
from pathlib import Path
from hashlib import sha256
import json
import re
import sys
from check_r23 import ROOT, SECRET, DRIVE, scrub

TARGET=ROOT/"docs/开发记录/24轮/第24轮/运行"
RAW=ROOT/"artifacts/r24raw"


def collect():
    table={}
    for f in sorted(RAW.iterdir()):
        if f.suffix not in (".json",".txt",".log"):
            continue
        if f.suffix==".log" and not f.with_suffix(".json").exists():
            continue
        if f.stem=="serial" and not (RAW/"probe.json").exists():
            continue
        orig=f.read_bytes()
        src=orig.decode("utf-8-sig")
        if f.suffix==".json":
            record=json.loads(src)
            if record["command"][0]==sys.executable or Path(record["command"][0]).is_absolute():
                record["command"][:1]=["py","-3.12"]
            src=json.dumps(record,ensure_ascii=False,indent=2)+"\n"
        src=scrub(src.replace(str(ROOT),"<REPO>").replace(ROOT.as_posix(),"<REPO>"))
        src=re.sub(r'(?i)(?:[\\/]+AppData[\\/]+[^\s"]*)',"/<APP>",src)
        if SECRET.search(src) or DRIVE.search(src):
            raise RuntimeError("Manual review required: "+f.name)
        data=src.encode()
        table[f.name]=dict(original=sha256(orig).hexdigest(),copy=sha256(data).hexdigest())
        (TARGET/f.name).write_bytes(data)
    (TARGET/"logs.json").write_bytes(json.dumps(table,indent=2).encode())
    print("redacted",len(table))


if __name__=="__main__":
    collect()
