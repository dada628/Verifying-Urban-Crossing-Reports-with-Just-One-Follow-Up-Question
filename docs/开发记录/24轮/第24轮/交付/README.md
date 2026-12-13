# R24.0 本地核验包 · 外部回执

本包按 f58b18f 制作。[外层指纹](delivery.json)和[清单](MANIFEST.csv)随本回执保留。包内不含本次打包后才生成的外部审计回执。请在项目根目录打开 artifacts/M6-1/review/START.html，或另行解压同目录上一级的 M6-local-review.zip。仅供本地查看。不要上传整个 artifacts，也不要把本地快照当成公开 Git 仓库。

## 已完成

- [打包记录](pack24-1.txt)扫描1950份已跟踪文件，181处链接，10份diff，PDF 28页。92份文本另制路径脱敏副本，记录原件和副本指纹。原始历史日志ZIP和内部手册Word未收入复核包。其余材料含源码、开发基准、脚本及证据。快速ZIP另验其内部指纹。
- [独立解压](unpack24.txt)逐一复算1952个文件，另对清单本身复算。共1953个条目，88,487,069字节。日志中的 signed-by-digest 仅表示散列核对，并无数字签名。PDF无嵌入式可点击链接，数据与素材入口放在同目录逐页蓝图和评分索引。包内再次运行本轮证据检查通过。
- 离线 Chromium 读取实际解压后的首页，10处入口文件均存在。[桌面](start-1320.png)与[移动](start-390.png)无横向溢出。单独启动Playwright时[驱动断连](start24a.txt)，按照项目 judge.isolate 选用系统 Node 设置 PLAYWRIGHT_NODEJS_PATH 后[重验通过](start24b.txt)，见[副本指纹](startup-mapping.json)。此项只检查静态首页，完整交互另见开发记录。
- [Git历史筛查](history-audit.json)覆盖交付源码检查点的219个可达提交、1987个blob，1823个可解码文本对象中85个有路径模式，2个作者标识。未匹配到脚本定义的疑似密钥项。扫描不覆盖未引用对象、所有二进制内部信息、屏幕逐帧和媒体授权。434项媒体仅按文件指纹计。本机路径、作者身份与潜在个人信息仍要本人复审。不能据此批准发布。

## 只读核验

在完整本地仓库使用 Python 3.12 与 PyMuPDF 执行以下命令。先对外层 ZIP 核验散列，随后解压至临时目录并复算。打包命令仅在 f58b18f 的干净副本上按原始检查点复现，本回执提交会改变随后生成的源码归档指纹。

```powershell
py -3.12 scripts/finals_check_pack.py artifacts/M6-1/M6-local-review.zip
py -3.12 scripts/finals_verify.py
```
