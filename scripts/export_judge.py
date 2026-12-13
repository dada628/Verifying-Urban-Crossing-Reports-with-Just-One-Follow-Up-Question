"""Narrow R23 runtime only. No Git history, user logs, paid run or submission package."""
import argparse
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
from check_r23 import BINARY, DRIVE, JUNK, SECRET, git, scrub

INTRO = """# 只补问一句 · 第23轮离线复演

仅含本地演练运行树和第22轮开发复算输入。无 Git 历史、外部推送、正式成绩或参赛提交材料。
Windows x64、PowerShell 7、Python 3.12、Node 24、npm 11。先解压到可写新目录，再从该目录运行。
默认自动安装锁定依赖与 Chromium，需可用的 pip、npm 和浏览器下载源。模型全程离线。

```powershell
py -3.12 -X utf8 scripts/judge.py
```

已有完整 wheel 目录、npm 缓存及 Playwright 1148 浏览器和 FFmpeg 时，可在上面命令后加 --wheels 和目录路径。
仅手动体验加 --serve，打开 http://127.0.0.1:3000/，Ctrl+C 停止。占用 3000 与 8000 时先停止自己的旧服务。
自动验收查看 artifacts/judge-* 下的 timing.json、offline-1440 和 offline-390。失败保留该目录再换新副本。
主案先锁后揭。#5598799 公开原案 WAIT，合格演练 ASK，定位后追加错对象证据恢复邻近任务。中文仅演练。
仅使用以上快速入口。完整历史测试和 Git 取证需另用原仓库。M5 在线、正式留出和 M6 均未通过验收。

公开素材 © OpenStreetMap contributors，https://www.openstreetmap.org/copyright ，ODbL 1.0。
"""


def export(path):
    rev = git("rev-parse", "HEAD").decode().strip()
    tree = ZipFile(BytesIO(git("archive", "--format=zip", rev, "--", "backend", "frontend",
        "scripts", "rules", "fixtures", "docs/开发记录/24轮/第22轮/开发验证")))
    hashes = []
    with ZipFile(path, "x", ZIP_DEFLATED) as target:
        for name in sorted(tree.namelist()):
            if name.endswith("/") or (name.startswith("backend/tests/") and not name.startswith("backend/tests/data/")):
                continue
            data = tree.read(name)
            if JUNK.search(name):
                raise ValueError(name)
            if Path(name).suffix not in BINARY:
                text = data.decode("utf-8-sig")
                if SECRET.search(text) or DRIVE.search(text) or scrub(text) != text:
                    raise ValueError(name)
            hashes.append(sha256(data).hexdigest()+"  "+name)
            target.writestr(name, data)
        target.writestr("README.md", INTRO+"\nGit "+rev+"\n")
        target.writestr("SHA256SUMS.txt", "\n".join(hashes)+"\n")
    with ZipFile(path) as check:
        if check.testzip():
            raise RuntimeError("CRC mismatch")
    print(rev, len(hashes), path.name, sha256(path.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("zip", type=Path)
    export(parser.parse_args().zip)
