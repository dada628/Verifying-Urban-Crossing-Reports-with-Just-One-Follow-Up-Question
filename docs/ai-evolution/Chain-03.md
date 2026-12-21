# Chain-03 · 弱证据与撤回

## 任务与首次回应

- [R13 用户原文、首条公开回应与后续进展](原始摘录/R13.md) · [当轮整理](R13.md) · [开发记录](../开发记录/24轮/第13轮/验收与开发记录.md)
- [R14 用户原文、首条公开回应与后续进展](原始摘录/R14.md) · [当轮整理](R14.md) · [开发记录](../开发记录/24轮/第14轮/验收与开发记录.md)

## 复盘与定位

实现检查点 d79802e → f1e74ef → 6deff68。

T03 必须绑定真实问句和实答引文。否定、未查范围、猜测坐标等误分导致 7 条失败，分离候选抽取与语义守卫。后续纯函数按版本处理事件，同键同载荷幂等，乱序拒收。PARTIAL、WEAK_NEGATIVE 不扣动作，WRONG_OBJECT 和 CONFLICT 分开。准确定位使 LN 暂退，反证撤回旧优先项，查 withdrawn_action_ids 和恢复的 LN，4→3→4，发问预算仍为 1。第14轮实测还发现回滚核对只预期13张表，实际15张，修复的是验收覆盖。

- af909f6 → [0ffd380 源码差异](diff/0ffd380.diff) · `backend/app/t03/__init__.py`、`backend/app/t03/guard.py`。全量 `git diff bb864747 4cbb1f3d`。
- 97bbeac → [5f29145 源码差异](diff/5f29145.diff) · `scripts/check_r14.py`、`scripts/verify_r14.py`。全量 `git diff 60b32cda e1b034b3`。

## 当时的失败与复验

[R13 运行证据原件](../开发记录/24轮/第13轮/运行证据.json)

`faults13` · 退出码 1 · 命令与输出尾部摘录

~~~~text
backend/.venv/Scripts/python.exe -X utf8 -m pytest -q backend/tests/test_t03.py --tb=short -s
3002]
FAILED backend/tests/test_t03.py::test_no_overclaim[2026 \u5e74 10 \u6708 24 \u65e5\uff0c\u6211\u5728\u6807\u6ce8\u70b9\u5317\u4fa7\u6ca1\u80fd\u627e\u5230\u540c\u4e00\u8def\u53e3\u7684\u540c\u4e00\u5904\u8fc7\u8857\u70b9\uff0c\u5b9a\u4f4d\u662f 51.5197896, -0.0890307\u3002]
7 failed, 86 passed in 24.76s
~~~~

`test13` · 退出码 0 · 命令与输出尾部摘录

~~~~text
backend/.venv/Scripts/python.exe -X utf8 -m pytest -q backend/tests/test_t03.py --tb=short -s
...........................................................................................PASS rollback both reply tables, seven M3 tables unchanged
.............
104 passed in 27.93s
~~~~

[R14 运行证据原件](../开发记录/24轮/第14轮/运行证据.json)

`probe14` · 退出码 1 · 命令与输出尾部摘录

~~~~text
backend/.venv/Scripts/python.exe -X utf8 scripts/verify_r14.py
智创新与AI应用挑战赛1\scripts\verify_r14.py", line 153, in run
    check("4-rollback",dict(error=error,same=tables()==before,count=len(before)),
  File "<REPO>\scripts\verify_r14.py", line 99, in check
    assert not diff,(key,diff)
           ^^^^^^^^
AssertionError: ('4-rollback', {'count': [13, 15]})
~~~~

`probe14e` · 退出码 0 · 命令与输出尾部摘录

~~~~text
py -3 -X utf8 scripts/check_r14.py
G_REPLY SIMULATE_SEND ['L0', 'LN', 'T', 'R'] 4 gain 0 budget 1 ['o1'] [] withdraw [] restore []
PASS 3 WAIT UNKNOWN ['L0', 'LN', 'T', 'R'] 4 gain 0 budget 1 ['o1'] ['90fd52a51fb14c829bd3ffd1131a2cac'] withdraw [] restore []
PASS 22 traces. T03 grades supplied, accounting recomputed without application imports.
~~~~

## 现场证据

- [R13 复验/H1.json](../开发记录/24轮/第13轮/复验/H1.json)
- [R13 复验/H7.json](../开发记录/24轮/第13轮/复验/H7.json)
- [R14 复验/1-progress.json](../开发记录/24轮/第14轮/复验/1-progress.json)
- [R14 复验/2-withdrawn.json](../开发记录/24轮/第14轮/复验/2-withdrawn.json)
- [R14 复测截图/page-withdrawn-390.png](../开发记录/24轮/第14轮/复测截图/page-withdrawn-390.png)

## 评委复验

先按[根目录入口](../../README.md)完成独立演练，再在副本根目录执行以下命令。输出目录已存在时换新名称。浏览器与连续演练另查本轮回执。

```powershell
backend/.venv/Scripts/python.exe -X utf8 scripts/verify_replay.py --q1-replies
```

演练回复排除于真实实答分母。连续版本需同时核对 R14 两份回执。
