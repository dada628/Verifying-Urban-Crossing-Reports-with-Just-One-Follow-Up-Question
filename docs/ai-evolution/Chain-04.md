# Chain-04 · 地图与真实 SSE

## 任务与首次回应

- [R17 用户原文、首条公开回应与后续进展](原始摘录/R17.md) · [当轮整理](R17.md) · [开发记录](../开发记录/24轮/第17轮/验收与开发记录.md)
- [R18 用户原文、首条公开回应与后续进展](原始摘录/R18.md) · [当轮整理](R18.md) · [开发记录](../开发记录/24轮/第18轮/验收与开发记录.md)

## 复盘与定位

实现检查点 59c1b48 → a55a9dc → f56d1b9 → ed7518f。

三栏工作台将 Leaflet 环带、证据锚点及任务同步。原生 :target 曾未激活，瓦片失败切回后容器仍不可用。恢复真实锚点并重建有尺寸的地图容器。六阶段 SSE 加入后 M1 把 6 行进度算进 2 项任务，改为独立列表。另见 5eca877 的摘要与取消守卫。锁后揭示、断流游标续读、切案取消、单一问句双语与回复沙箱均有浏览器记录。

- a55a9dc → [8be2b0f 源码差异](diff/8be2b0f.diff) · `frontend/app/coordinate-map.tsx`、`frontend/app/desk.css`、`frontend/app/disclosure.tsx`、`frontend/app/evidence-desk.tsx`。全量 `git diff 36e049c4 f6aaf4d4`。
- ed7518f → [40ee36e 源码差异](diff/40ee36e.diff) · `backend/main.py`、`frontend/app/coordinate-map.tsx`、`frontend/app/pipeline.css`、`frontend/app/pipeline.tsx`。全量 `git diff 879a0adf d44d037a`。

## 当时的失败与复验

[R17 运行证据原件](../开发记录/24轮/第17轮/运行证据.json)

`try17b` · 退出码 1 · 命令与输出尾部摘录

~~~~text
.venv/Scripts/python.exe -X utf8 scripts/verify_r17.py --width 1440
ms
  -   - waiting for locator(".survey")
  -     9 × locator resolved to <div class="survey" data-source="svg" data-map="failed" data-sector="expanded" data-pending="L0,LN,T,R" data-scope="sha256:01398d97829fb7f7fb35b42f8205cdcd8516da175dc897a34ab363f20a49fc0b">…</div>
  -       - unexpected value "failed"
~~~~

`try17c` · 退出码 0 · 命令与输出尾部摘录

~~~~text
.venv/Scripts/python.exe -X utf8 scripts/verify_r17.py --width 1440
rted and stalled local tiles, retry
PASS 1440 swap rejected and recovered
PASS 1440 invalid rejected and recovered
PASS 1440 future rejected and recovered
PASS 1440 foreign rejected and recovered
PASS 1440 image unavailable retry and missing SVG renderer API fallback
PASS R17 interaction and geometry suite
~~~~

## 现场证据

- [R17 浏览器/02-map-1440.png](../开发记录/24轮/第17轮/浏览器/02-map-1440.png)
- [R18 history-ui02.txt](../开发记录/24轮/第18轮/history-ui02.txt)
- [R18 r17.txt](../开发记录/24轮/第18轮/r17.txt)
- R18 原始日志.zip（历史引用，未随此包提供）
- [R18 复验/5598799-drill-proxy.sse](../开发记录/24轮/第18轮/复验/5598799-drill-proxy.sse)
- [R18 复验/1440-flows.json](../开发记录/24轮/第18轮/复验/1440-flows.json)
- R18 复验/1440-e3648b.webm（历史引用，未随此包提供）
- R18 复验/390-0bbf98.webm（历史引用，未随此包提供）

## 评委复验

先按[根目录入口](../../README.md)完成独立演练，再在副本根目录执行以下命令。输出目录已存在时换新名称。浏览器与连续演练另查本轮回执。

```powershell
backend/.venv/Scripts/python.exe -X utf8 -m pytest backend/tests/test_stream.py -q
```

历史 R18 文本未统一附退出码，见原日志，未由报错反推数值。新回放拦截外部瓦片。


[查看原始引用文本](../../references/docs/ai-evolution/Chain-04.md.txt)
