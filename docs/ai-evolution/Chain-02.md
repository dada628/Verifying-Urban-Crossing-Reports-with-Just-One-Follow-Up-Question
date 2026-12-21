# Chain-02 · 单句排序与零收益

## 任务与首次回应

- [R11 用户原文、首条公开回应与后续进展](原始摘录/R11.md) · [当轮整理](R11.md) · [开发记录](../开发记录/24轮/第11轮/验收与开发记录.md)
- [R12 用户原文、首条公开回应与后续进展](原始摘录/R12.md) · [当轮整理](R12.md) · [开发记录](../开发记录/24轮/第12轮/验收与开发记录.md)

## 复盘与定位

实现检查点 a2ed5b4 → c63fc04。

把回退收益并入最小值会使可问候选全部归零。这是方法反例，未发现旧生产版全量死锁的运行证据。实际红测是日期诊断编号可冒用、重复动作破坏矩阵、东西两版胜者行缺完整契约。保留诊断编号，投影前去重，服务端写齐条件、成本与引用。#5598799 合格演练 Q1 两项各 4−3=1，五项回退各 4−4=0。Q2 仅日期在隔离诊断中为 0。施工目录漏 PARTIAL_SITE_OBSERVATION 拒收，补齐后即使可解最低值 1，高遮挡仍 WAIT。按最低收益降序、难度和编号升序选一条。

- f8b1f28 → [d555b6c 源码差异](diff/d555b6c.diff) · `backend/app/ranker.py`、`backend/app/t02/validation.py`、`frontend/app/ranking.ts`。全量 `git diff 23f9c26b 3e65b964`。
- c63fc04 → [8b38c23 源码差异](diff/8b38c23.diff) · `backend/app/matrix.py`、`backend/app/offline.py`、`backend/app/ranker.py`、`backend/app/routing.py`。全量 `git diff 29308b60 7530cee3`。

## 当时的失败与复验

[R11 运行证据原件](../开发记录/24轮/第11轮/运行证据.json)

`red3` · 退出码 1 · 命令与输出尾部摘录

~~~~text
backend/.venv/Scripts/python.exe -X utf8 -m pytest -q backend/tests/test_ranker.py --tb=short -s
N', 'T', 'R', 'LN'], input_type=list]
=========================== short test summary info ===========================
FAILED backend/tests/test_ranker.py::test_reserved_diagnostic_id_is_never_a_winner
FAILED backend/tests/test_ranker.py::test_repeated_action_cannot_inflate_matrix
2 failed, 42 passed in 2.82s
~~~~

`ranker` · 退出码 0 · 命令与输出尾部摘录

~~~~text
backend/.venv/Scripts/python.exe -X utf8 -m pytest -q backend/tests/test_ranker.py --tb=short -s
...PASS Q1 min=1 Q2 min=0; five fallback rows each retain 4
..PASS 6 permutations -> b,z,a_works
.......................................
44 passed in 2.48s
~~~~

[R12 运行证据原件](../开发记录/24轮/第12轮/运行证据.json)

`red` · 退出码 1 · 命令与输出尾部摘录

~~~~text
backend/.venv/Scripts/python.exe -X utf8 -m pytest -q backend/tests/test_m3.py --tb=short -s
ndler': 'project'}
E     Use -v to get more diff
=========================== short test summary info ===========================
FAILED backend/tests/test_m3.py::test_complete_winner_contract[around] - Asse...
FAILED backend/tests/test_m3.py::test_complete_winner_contract[east] - Assert...
2 failed in 0.48s
~~~~

`m3test` · 退出码 0 · 命令与输出尾部摘录

~~~~text
backend/.venv/Scripts/python.exe -X utf8 -m pytest -q backend/tests/test_m3.py --tb=short -s
.....................................................PASS rollback ranking_runs all seven tables unchanged
.PASS rollback t02_runs all seven tables unchanged
.PASS rollback t05_runs all seven tables unchanged
.
56 passed in 2.77s
~~~~

## 现场证据

- [R11 复验/B1.json](../开发记录/24轮/第11轮/复验/B1.json)
- [R11 复验/COVERAGE-WORKS-01.json](../开发记录/24轮/第11轮/复验/COVERAGE-WORKS-01.json)
- [R11 收益复算表.md](../开发记录/24轮/第11轮/收益复算表.md)
- [R12 复验/5598799-drill.json](../开发记录/24轮/第12轮/复验/5598799-drill.json)
- [R12 独立抽检.txt](../开发记录/24轮/第12轮/独立抽检.txt)

## 评委复验

先按[根目录入口](../../README.md)完成独立演练，再在副本根目录执行以下命令。输出目录已存在时换新名称。浏览器与连续演练另查本轮回执。

```powershell
backend/.venv/Scripts/python.exe -X utf8 -m scripts.verify_r12 --out artifacts/chain02-new
```

合格观察者为演练。公开原案资格未知，禁止把试算收益说成已节省工时。
