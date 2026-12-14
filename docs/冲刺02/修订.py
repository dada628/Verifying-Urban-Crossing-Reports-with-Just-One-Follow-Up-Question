"""从已确认的 01 稿生成带原生书签和内部链接的 02 工作稿。后续用 Word 更新域和导出。"""
from copy import deepcopy
from hashlib import sha256
from pathlib import Path
import sys
import docx
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import RGBColor
from docx.text.run import Run

report = Path(__file__).resolve().parents[1] / "技术报告"
source = report / "只补问一句-技术报告-冲刺01.docx"
if sha256(source.read_bytes()).hexdigest() != "ce18acc7a03e8f2547e8ae1e220e07639b75d9194f0a6af0879713cdad2d0d93":
    raise ValueError("01 版源稿与核过的版本不同，须复核原文和定位。")
out = Path(sys.argv[1])
if out.exists() or not __debug__:
    raise RuntimeError("请使用新的工作稿路径且不要关闭断言。")
out.parent.mkdir(parents=True, exist_ok=True)
d = docx.Document(source)
ps = d.paragraphs


def edit(p, expected, new):
    assert expected in p.text, expected
    assert not p._p.xpath('w:hyperlink|.//m:oMath|.//w:drawing|.//w:fldChar')
    runs = [r for r in p.runs if r.text]
    for run in runs:
        if expected in run.text:
            run.text = run.text.replace(expected, new, 1)
            return
    assert expected == p.text
    runs[0].text = new
    for run in runs[1:]:
        run.text = ""


def revise(index, start, body):
    p = ps[index]
    assert p.text.startswith(start)
    edit(p, p.text, body)


def bookmark(start, end, name, number):
    # 从目标图的起点跳入，选区延伸至图题。阅读时无需再向上翻页找图。
    mark, close = OxmlElement("w:bookmarkStart"), OxmlElement("w:bookmarkEnd")
    for tag in (mark, close):
        tag.set(qn("w:id"), str(number))
    mark.set(qn("w:name"), name)
    start.runs[0]._r.addprevious(mark)
    end._p.append(close)


def cite(i, title, bookmark_name, suffix=None):
    p = ps[i]
    r = p.runs[0]
    def clone(value):
        dup = Run(deepcopy(r._r), p)
        dup.text = value
        return dup
    if suffix is None:
        p._p.append(clone("（见")._r)
    a = OxmlElement("w:hyperlink")
    a.set(qn("w:anchor"), bookmark_name)
    a.set(qn("w:tooltip"), "转到附录 " + title)
    link = clone(title)
    link.font.color.rgb = RGBColor.from_string("23558A")
    link.font.underline = True
    a.append(link._r)
    p._p.append(a)
    p._p.append(clone(suffix or "）。")._r)


assert sum(p.text.count("邻域搜索") for p in ps) == 4
for i in (3, 218, 219):
    edit(ps[i], "邻域搜索", "邻近搜索")

# 表 1 的协作编号与待复核的原始消息一一对应。
table = d.tables[0]
for i in range(1, 5):
    p = table.cell(i, 0).paragraphs[0]
    line = Run(deepcopy(p.runs[0]._r), p)
    line.text = "\nChain-0" + str(i)
    p._p.append(line._r)
edit(table.cell(4, 2).paragraphs[0], "旧验收脚本将六行进度误计为任务", "验收脚本多算六行进度，将两项任务数成八项")
edit(table.cell(4, 3).paragraphs[0], "进度与任务使用独立列表并分开计数", "区分两种列表，原检查只匹配两项任务")
revise(69, "把定位题", "第 11 轮，助手按原指令补测了两个反例。把定位题的编号改成 q_date，旧版仍选中了它。把邻近搜索写入清单两次，程序就无法生成矩阵。修订版将该编号留给日期题，并在计费前去重。两项测试由失败转为通过（Chain-02，f8b1f28 → d555b6c）。包括这两项在内，修订版通过了全部 44 项专项检查。第 12 轮又要求核对日期题不会进入交接草稿或剪贴板。")
revise(99, "锁判时", "锁判时，服务端保存首判、交接草稿和输入指纹。申请揭示历史时，服务端核对会话、案件、版本与回执。若首判被改动，摘要就与原值不符，服务端拒绝揭示。")
cite(99, "图 A1（b）、（c）", "FigA1History", "记录了案例 4927158 的两次操作。锁判后仍只显示截点 A 的材料。揭示历史后，编辑者才能从交接单回到询问东北侧位置的评论。")
revise(102, "程序先检查", "程序先排查证据失效与冲突，再判断任务是否明确。需要补问时，依次核对遮挡风险、观察资格和发问次数。仅凭账号、关单记录或附件无法证实本人到场。")
cite(102, "图 A1（a）", "FigA1Flow", "展示了案例 4927158 的首判。由于观察者能否辨认该设施尚不明确，工作台跳过选问，保留四项任务。")
revise(106, "第 18 轮", "第 18 轮回归测试中，交接单列出两项任务，验收脚本却数出了八项。任务和执行进度都用有序列表展示，脚本把六行进度也算了进去。将进度改用无序列表后，同一条检查只匹配到两项任务。")
revise(124, "“没找到”", "“没找到”有时也足以让接手人暂缓沿街查找。前提是观察者写明日期和路口，查遍约定范围，且视线没有受阻。若只看清南侧的人行道，北侧围挡后仍有盲区，就得保留邻近搜索。表 4 前两种答复各能减少一项任务，定位题的最低可解收益为 1。只知道日期，四项任务仍要完成，收益为 0")
cite(124, "图 A2", "FigA2Compare")
revise(127, "图 1", "图 1（b）中，观察者起初给出日期和坐标，编辑者可先按坐标核实，暂缓邻近搜索（LN）。随后，观察者说明照片拍的是另一个路口。工作台撤回旧坐标的优先标记，交接单重新列出四项任务，地图也恢复了标示邻近搜索范围的蓝色环带")
cite(127, "图 A3", "FigA3Restore")
revise(152, "案例 4927158", "案例 4927158 的安全岛去向待查，5587611 存在严重遮挡，5598799 无法确认观察者是否到场。这三件各留四项任务，另两件各有一项明确任务。五件都在拟问前完成分流，四种策略得到相同结果。图 A2 沿用 5598799 的原文，另设一位能辨认现场设施的观察者，展示定位答复怎样减少一项查找任务。程序每次只开放一种定位问题，尚无法比较多道合格问句的排序效果。")
revise(165, "这五件报错", "五件报错在开发时都已查阅。主策略与 B1 各判对五件，相差零个百分点。五件中每多判对一件，准确率就相差 20 个百分点。B1 已全部判对，这组案例无法检验提高 10 个百分点的目标。现有历史中也没有与锁定问句匹配的真实答复，实答准确率尚无从计算。")
assert "已锁定" in ps[206].text and "图 A1" in ps[209].text
bookmark(ps[205], ps[209], "FigA1History", 101)
bookmark(d.tables[9].cell(0, 0).paragraphs[0], ps[204], "FigA1Flow", 102)
bookmark(ps[210], ps[216], "FigA2Compare", 103)
bookmark(ps[218], ps[224], "FigA3Restore", 104)
d.save(out)
print("已生成工作稿，四处图号、四个书签。")
