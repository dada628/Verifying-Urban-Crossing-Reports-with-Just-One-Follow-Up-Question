"""构建本地审阅包。只接收已验过的离线运行树，不读取个人会话或环境配置。"""
from hashlib import sha256
from html import escape
from pathlib import Path
from zipfile import ZipFile, ZIP_DEFLATED
import argparse
import json
import re
import shutil
import subprocess
import sys

base=Path(__file__).resolve().parent
root=base.parents[1]
report=base.parent/"技术报告"
runtime_hash="b0bdd420a97fa7d00540b6d9361aed2156d52d1e2e55018fa2f2405a9f8cb762"
def digest(path):
    return sha256(path.read_bytes()).hexdigest()

def html_index(target):
    pages=[]
    pairs=[("问句的用途",11,12),("证据与撤回",13,14),("地图与任务",17,18),("截点与锁判",5,15)]
    nav=[]
    labels={"user":"参赛者的指令","commentary":"助手进度","final_answer":"助手的完整答复"}
    for title,a,b in pairs:
        nav.append(f'<a href="#R{a:02d}">{title}　{a:02d} / {b:02d}</a>')
        for n in [a,b]:
            key=f"R{n:02d}"
            rows=json.loads((target/'协作记录'/f'{key}.json').read_text('utf8'))
            cards=[]
            for r in rows:
                cards.append(f"""<details><summary><b>{labels[r['role']]}</b>　{escape(r['utc'])}</summary>
                <pre>{escape(r['text'])}</pre><small>原始文本 SHA-256　{r['source_sha256']}</small></details>""")
            pages.append(f'<section id="{key}"><h2>{key}　{title}</h2><a href="协作记录/{key}.json">查看 JSON</a>{"".join(cards)}</section>')
    header="""<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>只补问一句 · 评审入口</title><style>
body{margin:0;background:#f0f4f6;color:#152c43;font:16px/1.78 "Microsoft YaHei",sans-serif}
main{max-width:930px;margin:0 auto;padding:3vw}header{background:#122e47;color:white;padding:32px;border-radius:12px}
h1{font-size:34px;margin:4px 0}h2{margin:0 0 4px;font-size:22px}a{color:#096669;font-weight:600;text-underline-offset:5px}
header a{color:#b9f1df}nav{display:flex;gap:1em;flex-wrap:wrap}details{padding:12px 0;border-top:1px solid #dce5e7}
summary{cursor:pointer;color:#325773}pre{font:inherit;white-space:pre-wrap;overflow-wrap:anywhere}small{overflow-wrap:anywhere}
section{margin:20px 0;background:white;padding:24px;border-radius:12px}input{font:inherit;width:100%;padding:9px;box-sizing:border-box;border:1px solid #a9bac7}
</style><main><header><small>城市过街设施报错高可信核验工作台　/　本地候选版 01</small>
<h1>只补问一句</h1><p>先看一个路口的两份交接单，再复查一次错误定位如何撤回。</p>
<nav><a href="技术报告.pdf">技术报告 · 21 页</a><a href="视频/只补问一句-演示.mp4">演示 · 06:30</a>
<a href="离线复演.zip">离线程序</a><a href="README.md">复演指南</a></nav></header>
<section><h2>三个复核位置</h2>
<p>00:36　先锁定首判。00:46　主动揭示历史。报告第 19 页列出首判材料与新增评论。</p>
<p>02:35　定位后暂缓搜索。02:56　更正路口后恢复原来的四项任务。此段为本地演练。</p>
<p>03:30–05:45　读取协作原文，现场复跑两版代码。为本次重演，音轨为合成普通话。</p>
<a href="协作复核.md">协作与失败索引</a>　<a href="验收/开发九视图.json">九视图复验</a>　<a href="SHA256SUMS.txt">文件指纹</a>
<p>公开开发首轮只有五件，主策略与 B1 持平。在线基线、正式留出与人力节省尚无实测结论。</p></section>
<section><h2>按问题查八轮公开对话</h2><p>每轮的指令、助手进度和完整答复均可展开。助手自查保留原归属。原始摘要在路径脱敏前计算。时间为 UTC。</p>
<nav>"""+''.join(nav)+"""</nav><p><input type="search" placeholder="筛选消息，例如 q_date 或 弱证据" aria-label="筛选协作消息"></p>
<output aria-live="polite">84 条消息</output></section>"""
    tail="""</main><script>const q=document.querySelector('input');
q.oninput=()=>{let n=0;for(const d of document.querySelectorAll('details')){
d.hidden=!d.textContent.toLowerCase().includes(q.value.trim().toLowerCase());if(!d.hidden)n++}
document.querySelector('output').textContent=n+' 条消息'};</script></html>"""
    (target/'打开这里.html').write_text(header+''.join(pages)+tail,encoding='utf8')

def pack(runtime,output):
    assert digest(runtime)==runtime_hash, '请使用本次已核验的离线运行树。'
    with ZipFile(runtime) as z:
        assert z.testzip() is None and not any(n.endswith('.pdf') for n in z.namelist())
        assert '2d04bd1' in z.read('README.md').decode('utf8')
    output=output.resolve()
    archive=output.with_suffix(".zip")
    if output.exists() or archive.exists():raise FileExistsError(output)
    output.mkdir(parents=True)
    def copy(source,path):
        dest=output/path
        dest.parent.mkdir(exist_ok=True,parents=True)
        shutil.copyfile(source,dest)
    copy(runtime,'离线复演.zip')
    copy(root/'.env.example','.env.example')
    copy(report/'只补问一句-技术报告-冲刺01.pdf','技术报告.pdf')
    copy(report/'只补问一句-技术报告-冲刺01.docx','技术报告.docx')
    for name in ['协作复核.md','核验.py']:copy(base/name,name)
    for folder,ext in [('协作记录',{'.json'}),('复演',{'.ipynb','.py'}),('视频',{'.mp4','.srt'}),('验收',{'.json','.log'})]:
        for file in (base/folder).iterdir():
            if file.is_file() and file.suffix in ext:
                copy(file,folder+'/'+file.name)
    for file in (report/'补充材料').rglob('*'):
        if file.is_file() and file.suffix in {'.py','.json','.tex'}:
            copy(file,'复算/'+file.relative_to(report/'补充材料').as_posix())
    html_index(output)
    (output/'README.md').write_text((base/'分发指南.md').read_text('utf8'),encoding='utf8')
    files=sorted(p for p in output.rglob('*') if p.is_file())
    index=output/'SHA256SUMS.txt'
    index.write_text(''.join(digest(p)+'  '+p.relative_to(output).as_posix()+'\n' for p in files),encoding='utf8',newline='\n')
    assert len(list(output.rglob('*.pdf')))==len(list(output.rglob('*.mp4')))==1
    for p in files:
        if p.suffix in ('.html','.md'):
            s=p.read_text('utf8')
            links=re.findall(r'href="([^"]+)"',s) if p.suffix=='.html' else re.findall(r'\]\(([^)]+)\)',s)
            for v in links:
                if not v.startswith(('#','https://','http://')):assert (p.parent/v).exists(),v
    with ZipFile(archive,'x',ZIP_DEFLATED) as z:
        for p in files+[index]:
            z.write(p,p.relative_to(output).as_posix())
    restored=output.parent/(output.name+'-独立验包')
    restored.mkdir()
    with ZipFile(archive) as z:
        assert z.testzip() is None and len(z.namelist())==len(files)+1
        z.extractall(restored)
    for s in ['核验.py','复算/复算表格.py','复算/复算.py']:
        subprocess.run([sys.executable,'-B','-X','utf8',s],cwd=restored,check=True)
    print('PASS',archive.name,len(files)+1,digest(archive))

if __name__=='__main__':
    if not __debug__:raise SystemExit('请关闭 Python 优化选项')
    parser=argparse.ArgumentParser()
    parser.add_argument('runtime',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    pack(args.runtime,args.output)
