"""Build a local reviewer copy. No credential lookup, external service or publication."""
from pathlib import Path
from io import BytesIO, StringIO
import csv
import json
import subprocess
import sys
from hashlib import sha256
from zipfile import ZipFile, ZIP_DEFLATED, ZipInfo
from check_r23 import git, ROOT, check, JUNK
from finals_verify import verify

FOLDER="docs/开发记录/24轮/第24轮"
FAST="40ec8a1893a3cbb7068e7556daea19a56c6d04d5b6a3b8bbc9d8df2d5860f6ee"
DIGEST=lambda b: sha256(b).hexdigest()

def landing(head):
    entries=[
        ("01","只补问一句","28 页技术报告 · 含开发评测边界",FOLDER+"/只补问一句-技术报告.pdf"),
        ("02","先试一个路口","源码环境及三种启动路径","README.md"),
        ("03","审阅证据","13 个评分主张和代码、日志、画面索引",FOLDER+"/02-评分索引.md"),
        ("04","看一次撤回","桌面 Chromium 真实演练 · 无配音",FOLDER+"/运行/1440/interaction.webm"),
        ("05","复核计时","12 步桌面模拟与真实失败记录",FOLDER+"/验收与开发记录.md"),
        ("06","查协作过程","4 条核心链和 1 条补充链","docs/ai-evolution/README.md"),
        ("07","准备视频","6 分 30 秒分镜台本 · 尚无成片",FOLDER+"/03-逐镜台本.md"),
        ("08","核对待办","M6 逐项结论与内部评分","docs/里程碑/M6.md"),
        ("09","复演输入","另行解压 · 使用包内 README · 无缓存","R23-offline.zip"),
        ("10","本轮目录","字幕、录制清单、PDF素材与赛务链接",FOLDER+"/README.md")]
    page="""<!doctype html><html lang=zh-CN><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>只补问一句 · 本地核验</title><style>
body{background:#f1f6f5;color:#163942;font:17px/1.65 "Microsoft YaHei",sans-serif;margin:5vw auto;width:min(92%,990px)}
h1{font-size:clamp(36px,6vw,68px);margin:10px 0}b{color:#006960}main{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,375px),1fr));gap:14px;margin:28px 0}
a{display:grid;padding:18px 25px;background:white;color:inherit;text-decoration:none;border-left:4px solid #138778}
a:hover,a:focus{outline:3px solid #006960}small{font-size:15px;color:#385462}code{word-break:break-all}</style>
<b>国赛本地审阅　/　R24.0　/　未发布</b><h1>只补问一句</h1>
先回看真实报错，再复核一次决定。M5 在线路径、独立留出成绩及 M6 均未通过。<main>"""
    for k,title,note,path in entries:
        page+=f'<a href="{path}"><b>{k}　{title}</b><small>{note}</small></a>'
    return (page+"""</main>本地工作副本不含 Git 对象、原始日志 ZIP 或内部 Word 手册。历史正文中本机路径已另作脱敏。
运行历史复验须回到完整原仓库。Markdown 请用编辑器阅读。<br>文件明细见 MANIFEST.csv。版本 <code>"""+head+"</code></html>").encode()

def build(out,ref):
    if not __debug__:
        raise RuntimeError("assertions required")
    head=git("rev-parse",ref+"^{commit}").decode().strip()
    if git("rev-parse","HEAD").decode().strip()!=head:
        raise ValueError("Run in a clean checkout of the chosen revision")
    if git("status","--short","--untracked-files=no"):
        raise ValueError("Tracked changes pending")
    verify()
    out.mkdir(parents=True,exist_ok=False)
    audit=out/"private-audit"
    check(audit)
    summary=json.loads((audit/"audit.json").read_bytes())
    assert summary["head"]==head
    hist=subprocess.check_output([sys.executable,"scripts/finals_privacy.py"],cwd=ROOT)
    assert json.loads(hist)["head"]==head
    assets=out/"review"
    assets.mkdir()
    rows=[]
    def save(name,body,kind,orig=None):
        assert not JUNK.search(name) and (assets/name).resolve().is_relative_to(assets.resolve())
        target=assets/name
        target.parent.mkdir(parents=True,exist_ok=True)
        assert not target.exists()
        target.write_bytes(body)
        rows.append([name,len(body),DIGEST(body),kind,orig or DIGEST(body)])
    changed={x["source"]:x for x in summary["derivatives"]}
    excludes=[]
    with ZipFile(BytesIO(git("archive","--format=zip",head))) as tree:
        for n in sorted(tree.namelist()):
            if n.endswith("/"):
                continue
            if n.endswith((".docx",".zip")):
                excludes.append(n)
                continue
            raw=tree.read(n)
            if n in changed:
                entry=changed[n]
                body=(audit/entry["copy"]).read_bytes()
                assert DIGEST(raw)==entry["original"] and DIGEST(body)==entry["digest"]
                save(n,body,"路径脱敏",entry["original"])
            else:
                save(n,raw,"Git导出")
    for shot in json.loads((assets/FOLDER/"03-镜头表.json").read_bytes()):
        assert (assets/FOLDER/shot["material"]).is_file(),shot["material"]
    fast=(ROOT/"artifacts/R23-offline.zip").read_bytes()
    assert DIGEST(fast)==FAST
    with ZipFile(BytesIO(fast)) as z:
        assert not z.testzip()
        for line in z.read("SHA256SUMS.txt").decode().splitlines():
            h,n=line.split("  ",1)
            assert DIGEST(z.read(n))==h and not JUNK.search(n)
    save("R23-offline.zip",fast,"实测原包")
    save("START.html",landing(head),"导航")
    save("history-audit.json",hist,"历史文本审计")
    status=dict(version="R24.0-local",head=head,access="local-only",counts=summary["counts"],
                excluded=excludes,redactions=len(changed),M6="BLOCKED",formal="BLOCKED",online="NOT_RUN")
    save("status.json",json.dumps(status,ensure_ascii=False,indent=2).encode(),"元数据")
    stream=StringIO(newline="")
    csvout=csv.writer(stream,lineterminator="\n")
    csvout.writerow(["相对路径","字节","SHA256","来源","原件SHA256"])
    csvout.writerows(rows)
    manifest=stream.getvalue().encode("utf-8-sig")
    (assets/"MANIFEST.csv").write_bytes(manifest)
    archive=out/"M6-local-review.zip"
    with ZipFile(archive,"x") as z:
        for name in [r[0] for r in rows]+["MANIFEST.csv"]:
            z.writestr(ZipInfo(name),(assets/name).read_bytes(),compress_type=ZIP_DEFLATED)
    with ZipFile(archive) as z:
        assert z.testzip() is None and len(z.namelist())==len(rows)+1
        assert z.read("MANIFEST.csv")==manifest
        for n,length,h,*_ in rows:
            assert z.getinfo(n).file_size==length and DIGEST(z.read(n))==h,n
    status.update(files_including_manifest=len(rows)+1,bytes=archive.stat().st_size,
                  sha256=DIGEST(archive.read_bytes()),manifest_sha256=DIGEST(manifest))
    result=json.dumps(status,ensure_ascii=False,indent=2)
    (out/"delivery.json").write_bytes(result.encode())
    print(result)

if __name__=="__main__":
    build(Path(sys.argv[1]),sys.argv[2])
