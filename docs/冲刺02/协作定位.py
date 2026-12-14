"""从八轮公开对话逐字提取片段。记录序号从 1 开始，按 UTC 排列。"""
import json
from pathlib import Path
import subprocess

here = Path(__file__).resolve().parent
origin = here.parent / "冲刺01" / "协作记录"
# 采用连续原文，不能从另一位发言人的消息拼接缺失反馈。
chains = [
    ("首判能读到什么", "2bd0468 b013af3 04f9d1b 7229172", [
        (5, 1, "参赛者要求", "主动构造跨截点污染、篡改时间及提前读取后续证据等反例"),
        (5, 7, "助手发现", "把东北侧评论的发生时间和可见时间一起倒填，原先的时间顺序检查会放行"),
        (5, 7, "助手修订", "现在会用已验收原文的发布时间拦截倒填，缺采集时间的材料单独转待核。"),
        (15, 1, "参赛者后续约束", "拒收响应不得包含任何截点B后续正文、未来证据片段、后续草稿、未解锁观察结果或历史增量。"),
        (15, 8, "助手复验", "桌面和手机浏览器都验证了未锁直访、改稿未重锁、跨案回执和版本漂移四类拒收。"),
    ], "第 5 轮修复时间倒填。第 15 轮增加锁判和拒收约束，另补首次审计与事件标识检查。没有记录显示参赛者先指出了双时间倒填漏洞。"),
    ("只问日期会减少任务吗", "f8b1f28 d555b6c c63fc04 8b38c23", [
        (11, 1, "参赛者要求", "禁止为了完成对照实验而放宽 T02 生产候选校验条件或将 Q2 混入真实生产候选。"),
        (11, 2, "助手方案", "第 11 轮会把生产选问和 Q2、施工反例的诊断复算分开，确保展示收益时不会绕过资格或遮挡闸门。"),
        (11, 8, "助手发现", "定位候选能冒用 `q_date`，重复动作会导致矩阵校验异常。"),
        (11, 8, "助手修订", "现在生产路径保留了诊断专用编号，动作在投影前去重"),
        (12, 1, "参赛者后续约束", "保留生产 T02 对日期问句的 NO_ACTION_CHANGE 拒收和 q_date 诊断专用编号保护，禁止放宽生产候选校验、禁止将诊断问句写入真实交接草稿或剪贴板。"),
        (12, 4, "助手后续方案", "我会让工作台、决策和审计共用完整矩阵，同时保留旧版归档的复算能力。"),
    ], "专项中两项测试先失败、后通过，另 42 项与之合计 44 项。第 12 轮明确保留专用编号并检查草稿和剪贴板。第 11 轮的编号漏洞由助手追加测试发现。参见演示 03:30–05:45。"),
    ("局部未见和错认路口", "af909f6 0ffd380 97bbeac 5f29145", [
        (13, 1, "参赛者要求", "泛泛表示“没找到”、仅检查局部路段、存在遮挡、观察区间不完整、不能确认查找对象或缺少观察日期时，禁止升级为完整范围否定"),
        (13, 4, "助手方案", "接下来会重点测试“有遮挡”和“无遮挡”、局部未见和完整排查，以及同一编号跨案复用。"),
        (13, 6, "助手发现", "首跑暴露了 7 个误判，包括把“没能找到”当成找到、把猜测坐标当成有效定位，以及漏掉“但没有检查北侧”。"),
        (14, 1, "参赛者后续约束", "立即撤销依赖当前薄弱、失效或矛盾依据建立的优先项，完整保留或恢复 L0、LN、T、R 四项必要核验动作"),
        (14, 4, "助手复验", "同一工作流的两阶段测试已跑通，成本从 4 降到 3，追加“现场确认是相邻另一处设施”后恢复到 4。"),
    ], "第 13 轮修正语义误分。第 14 轮指令要求撤回旧优先项并恢复任务，5f29145 修订的是回滚验收范围。现有对话没有逐条人工纠正七个误判的记录。"),
    ("地图与执行进度", "a55a9dc 8be2b0f ed7518f 40ee36e", [
        (17, 1, "参赛者要求", "所有定位交互应支持纯键盘操作，并适配 prefers-reduced-motion 减少动态效果偏好"),
        (17, 5, "助手方案", "我会恢复原生锚点行为，同时保留跨标签定位和返回原位置的功能。"),
        (18, 1, "参赛者后续约束", "同步更新地图、任务、成本、状态徽章与 T04 交接，asked_count 保持 1，不得二次发问"),
        (18, 7, "助手发现", "第 4 轮又把六个流水线步骤算进了待核任务。"),
        (18, 7, "助手方案", "并把阶段进度与任务清单分开标记，保留原来的测试断言。"),
    ], "第 18 轮旧浏览器检查匹配到八行，任务仍为两项。40ee36e 区分进度与任务列表。消息中的“第 4 轮”指被复跑的历史测试。没有参赛者在发现计数差异后逐次引导修复的原话。"),
]


def evidence():
    result = []
    for i, (title, commits, lines, note) in enumerate(chains, 1):
        anchors = []
        for n, j, label, quote in lines:
            tag = f"R{n:02}"
            data = json.loads((origin / (tag+".json")).read_text(encoding="utf-8"))
            row = data[j-1]
            role = 'user' if label.startswith('参赛者') else 'commentary'
            if row['role'] != role or quote not in row['text'] or not row['verified_in_prior_index']:
                raise ValueError((tag, j, label, "原始引用或角色不符"))
            anchors.append(dict(tag=tag, position=j, label=label, quote=quote, utc=row['utc'],
                                source_sha256=row['source_sha256']))
        result.append(dict(id=f"Chain-{i:02}", title=title, commits=commits.split(), anchors=anchors, note=note))
    return result


def markdown(data, prefix):
    rows = ["# 表 1 的四组协作出处", "",
            "序号从每轮第一条公开消息起算。点击轮号打开整轮记录。互动版可以在评审入口点选片段，回看完整原话及时间。", "",
            "**参赛者提出的约束、助手自查发现的问题和后续加严要求分别标注。** 四组都能定位到前后两轮指令，现有材料不足以认定其中三组具备发现缺陷后由参赛者逐次引导修复的完整对话。", ""]
    for ch in data:
        rows.extend(["## "+ch['id']+"　"+ch['title'],""])
        for q in ch['anchors']:
            link = f"[{q['tag']} 第 {q['position']} 条]({prefix}协作记录/{q['tag']}.json)"
            rows.append(f"- {link}　**{q['label']}**　{q['quote']}")
        c = ch["commits"]
        rows.extend(["",f"两轮提交分别为 `{c[0]}` → `{c[1]}`、`{c[2]}` → `{c[3]}`。"+ch['note'], ""])
    return "\n".join(rows)


if __name__ == '__main__':
    data = evidence()
    for ch in data:
        for rev in ch["commits"]:
            subprocess.run(["git","cat-file","-e",rev+"^{commit}"],cwd=here,check=True)
    (here/'协作出处.md').write_text(markdown(data, "../冲刺01/"), encoding='utf8', newline="\n")
    print("PASS",len(data),"groups",sum(len(x['anchors']) for x in data),"verified excerpts, 16 commits")
