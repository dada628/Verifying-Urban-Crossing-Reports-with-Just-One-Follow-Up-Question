"""A second, labelled in-process check. Only diagnostic, never an unseen evaluation set."""
import json, sys, sqlite3
from pathlib import Path
from datetime import datetime
from tempfile import TemporaryDirectory
from contextlib import closing
sys.path.insert(0,str(Path.cwd()))
from scripts.verify_r14 import main, start, command, apply, read, CN, EAST, KEY, offline
from backend.custom_review import Form, freeze, stages
sys.addaudithook(offline)
checks=[
("departure","我没去现场，朋友发来的文字写着：在标注点以东12米处找到同一处过街点。",4),
("defer","我明天才出门，准备在标注点以东12米处找到同一处过街点。",4),
("guess","听说在标注点以东12米处找到同一处过街点。",4),
("positive","我在标注点以东12米处找到同一处过街点。",3),
("wrong_side","我在标注点以西12米处找到同一处过街点。",4),
("negation","我没有在标注点以东12米处找到同一处过街点。",4),
("thing","我在同一路口找同一处过街点，在标注点以东12米处找到便利店。",4),
("shadow","同一处过街点旁边有棵树。我在标注点以东12米处找到了那棵树。",4),
("retracted","我在标注点以东12米处找到同一处过街点。上一句作废，地址弄错了。",4),
("truncated","同一路口标注点以东30米内各侧人行道均已检查，无遮挡，没有找到同一处过街点。补充，最远只走到20米。",4),
("negative","同一路口标注点以东30米内各侧人行道均已检查，无遮挡，没有找到同一处过街点。",3),
("sign","我在标注点以东12米处找到同一处过街点的指示牌，脚下未查。",4),
("measurement","我在标注点以东31米处找到同一处过街点。",4),
("reversed","我在标注点以东12米处找到同一处过街点。抱歉刚才说反了，地点在西边。",4),
("neg_pt","同一路口标注点以东30米内各侧人行道均已检查，无遮挡，没有找到同一处过街点的指示牌。",4),
]
manual=[
("whether","谁说斑马线偏离路口？",4),
("claim","斑马线偏离路口。",1),
("unconfirmed","斑马线偏离路口仍是猜测。",4),
("within","斑马线偏离路口，距离原标注点12米。",1),
("mismatch","斑马线偏离路口，离原标注点有六十米。",4),
("ad","路口的斑马线清晰可见。路边广告牌偏离路口。",4),
("otherneg","路口有斑马线，未见骑行者。",4),
("oppose","斑马线偏离路口的说法不属实。",4),
("first","尚不清楚斑马线是否真的偏离路口。",4),
("conflict","斑马线偏离路口。更新，现场确认斑马线就在原位。",4),
("unit","斑马线偏离路口，距离原标注点0.1公里。",4),
]
data=[]
with TemporaryDirectory() as temp:
 main.DATABASE=Path(temp)/"isolated.sqlite3"
 with closing(sqlite3.connect(main.DATABASE)) as db:
  for m in sorted(main.SQL.parent.glob("*.sql")):db.executescript(m.read_text("utf8"))
 for name,text,exp in checks:
  text="2026年12月10日，"+text
  lock=start(CN)
  result=apply(command(lock,"ANSWER",text),CN)
  step=result.steps[-1]
  r=step.event.reply.result
  s=step.state
  actual=s.total_cost
  valid=actual==exp and read(CN,lock.lock_id).digest==result.digest and s.asked_count==1 and not r.network_calls
  data.append(dict(kind="reply",test=name,text=text,expected=exp,actual=actual,reason=r.reason,classification=r.kind,passed=valid))
 for i,(name,text,exp) in enumerate(manual):
  f=Form(kind="MANUAL",run=f"{i+1:032x}",text=text,observed="2026-12-10",lat=31.23456,lon=121.45690)
  review,snapshot=freeze(f,datetime.fromisoformat("2026-12-11T12:00:00+00:00"))
  result=dict(stages(review,snapshot,f.run))
  rank=result['rank'];actual=rank["total_cost"]
  obs=[o["kind"] for o in result['T01']['observations']]
  valid=actual==exp and not rank["calls"] and not (name=="otherneg" and "REPORTED_ABSENCE" in obs)
  data.append(dict(kind="intake",test=name,text=text,expected=exp,actual=actual,reason=rank['reason'],observations=obs,passed=valid))
out=Path(sys.argv[1]);out.write_text(json.dumps(data,indent=2,ensure_ascii=False),"utf-8")
print("PASS",sum(x["passed"] for x in data),"/",len(data))
print("FAIL",[(x["test"],x['actual']) for x in data if not x["passed"]])
sys.exit(int(not all(x["passed"] for x in data)))
