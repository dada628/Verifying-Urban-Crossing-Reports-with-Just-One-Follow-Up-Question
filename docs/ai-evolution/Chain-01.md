# Chain-01 · 截点与后见泄露

## 任务与首次回应

- [R05 用户原文、首条公开回应与后续进展](原始摘录/R05.md) · [当轮整理](R05.md) · [开发记录](../开发记录/24轮/第05轮/验收与开发记录.md)
- [R15 用户原文、首条公开回应与后续进展](原始摘录/R15.md) · [当轮整理](R15.md) · [开发记录](../开发记录/24轮/第15轮/验收与开发记录.md)

## 复盘与定位

实现检查点 c2dc2d3 → 4b28cf3。

#4927158 的 A 只含早期原文，缓存绑定案件、时点、来源和输入摘要。改变两项时间曾能将 c4 倒填到 A，缺少采集时间也未按待核处理。以冻结发布时间约束可见性。第二段把授权推进到服务端，暴露重算版本摘要和无改动事件编号可复用的缺口，回查首次审计并登记幂等键。未锁、仅锁阶段均不可读取东北侧增量。B 揭示后仍 WAIT。

- 2bd0468 → [b013af3 源码差异](diff/b013af3.diff) · `backend/app/archives.py`、`backend/app/snapshot_builder.py`、`scripts/browser_r05.py`。全量 `git diff 9aba49a4 e8dd25be`。
- 04f9d1b → [7229172 源码差异](diff/7229172.diff) · `backend/app/disclosure/__init__.py`、`frontend/app/globals.css`、`scripts/browser_r15.py`。全量 `git diff 9f03ebe5 2042919e`。

## 当时的失败与复验

[R05 运行证据原件](../开发记录/24轮/第05轮/运行证据.json)

`timeRed` · 退出码 1 · 命令与输出尾部摘录

~~~~text
backend/.venv/Scripts/python.exe -X utf8 -m pytest -q backend/tests/test_cutoffs.py --tb=short -k 'backdating_both or unknown_capture'
rors.pydantic.dev/2.14/v/string_type
=========================== short test summary info ===========================
FAILED backend/tests/test_cutoffs.py::test_backdating_both_clocks_cannot_publish_c4
FAILED backend/tests/test_cutoffs.py::test_unknown_capture_time_is_pending - ...
2 failed, 24 deselected in 0.70s
~~~~

`timeGreen` · 退出码 0 · 命令与输出尾部摘录

~~~~text
backend/.venv/Scripts/python.exe -X utf8 -m pytest -q backend/tests/test_cutoffs.py --tb=short -k 'backdating_both or unknown_capture'
..                                                                       [100%]
2 passed, 24 deselected in 0.50s
~~~~

[R15 运行证据原件](../开发记录/24轮/第15轮/运行证据.json)

`fault15` · 退出码 1 · 命令与输出尾部摘录

~~~~text
backend/.venv/Scripts/python.exe -X utf8 -m pytest -q backend/tests/test_disclosure.py --tb=short -s -k 'rehashed or noop'
03
E   assert 200 == 403
=========================== short test summary info ===========================
FAILED backend/tests/test_disclosure.py::test_rehashed_revision_requires_original_journal
FAILED backend/tests/test_disclosure.py::test_noop_id_cannot_be_repurposed - ...
2 failed, 52 deselected in 1.29s
~~~~

`test15` · 退出码 0 · 命令与输出尾部摘录

~~~~text
backend/.venv/Scripts/python.exe -X utf8 -m pytest -q backend/tests/test_disclosure.py --tb=short -s
'disclosures': 0, 'disclosure_audit': 4}
.reveal reveal [200, 200] {'assessment_versions': 1, 'assessment_locks': 1, 'disclosures': 1, 'disclosure_audit': 4}
.assess reveal [200, 200] {'assessment_versions': 2, 'assessment_locks': 1, 'disclosures': 1, 'disclosure_audit': 4}
..............
54 passed in 21.85s
~~~~

## 现场证据

- [R05 载荷/A.model.json](../开发记录/24轮/第05轮/载荷/A.model.json)
- [R05 载荷/B.model.json](../开发记录/24轮/第05轮/载荷/B.model.json)
- [R15 复验/A.json](../开发记录/24轮/第15轮/复验/A.json)
- [R15 复验/draft-A.json](../开发记录/24轮/第15轮/复验/draft-A.json)
- [R15 复验/assessment-lock-receipt.json](../开发记录/24轮/第15轮/复验/assessment-lock-receipt.json)
- [R15 复验/B.json](../开发记录/24轮/第15轮/复验/B.json)
- [R15 复验/diff.json](../开发记录/24轮/第15轮/复验/diff.json)

## 评委复验

先按[根目录入口](../../README.md)完成独立演练，再在副本根目录执行以下命令。输出目录已存在时换新名称。浏览器与连续演练另查本轮回执。

```powershell
backend/.venv/Scripts/python.exe -X utf8 scripts/verify_replay.py --case 4927158
```

截点验证证明可见性和归属，不证明当前路况。
