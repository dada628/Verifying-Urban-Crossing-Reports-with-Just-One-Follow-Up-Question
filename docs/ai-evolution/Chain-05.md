# Chain-05 · 超时回执与模板指纹

## 任务与首次回应

- [R22 用户原文、首条公开回应与后续进展](原始摘录/R22.md) · [当轮整理](R22.md) · [开发记录](../开发记录/24轮/第22轮/验收与开发记录.md)

## 复盘与定位

实现检查点 bdf8ade → 23a875d。

格式修复等待 HTTP 清理时预算已到，回执未及时终结造成 BAD_ATTEMPTS。先在阶段退出时终结，再允许网络收尾。另一问题在工作树和 Git 文本换行不同导致预检指纹不一致，保留两种原始字节摘要并对照运行文本。跨目录 preflight 差异须与模板字节检测分开查。

- bdf8ade → [50d5d61 源码差异](diff/50d5d61.diff) · `backend/app/model_adapter.py`。全量 `git diff 82322501 ca6db984`。
- 23a875d → [bf64ef7 源码差异](diff/bf64ef7.diff) · `backend/evaluation/holdout.py`、`scripts/check_r22.py`。全量 `git diff bb3d908e 2c5b7452`。

## 当时的失败与复验

## 现场证据

- [R22 timeout-red.txt](../开发记录/24轮/第22轮/timeout-red.txt)
- [R22 timeout-green.txt](../开发记录/24轮/第22轮/timeout-green.txt)
- [R22 t01-bytes.txt](../开发记录/24轮/第22轮/t01-bytes.txt)
- [R22 cross.txt](../开发记录/24轮/第22轮/cross.txt)
- [R22 cross-v2.txt](../开发记录/24轮/第22轮/cross-v2.txt)
- [R22 验收与开发记录.md](../开发记录/24轮/第22轮/验收与开发记录.md)

## 评委复验

先按[根目录入口](../../README.md)完成独立演练，再在副本根目录执行以下命令。输出目录已存在时换新名称。浏览器与连续演练另查本轮回执。

```powershell
backend/.venv/Scripts/python.exe -X utf8 -m pytest backend/tests/test_r22_timeout.py backend/tests/test_r22.py -q
```

没有独立用户修复追问或全部原始退出码。源于第22轮的自查，不能替代前四条。
