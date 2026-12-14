"""读取独立开发复验目录。仅输出去除模型载荷的分母、门槛及分支统计。"""
from pathlib import Path
from collections import Counter
import json
import sys

if not __debug__:
    raise RuntimeError("请启用断言")
read = lambda path: path.read_text(encoding="utf-8-sig")
data = Path(sys.argv[1])
origin = Path(__file__).resolve().parents[1] / "冲刺01/验收/开发九视图.json"
report = json.loads(read(data/'dev/report.json'))
pool = json.loads(read(data/'pool.json'))
preflight = json.loads(read(data/'preflight.json'))
assert preflight['status']=='BLOCKED' and not preflight['requests'] and preflight['formal_scores'] is None
assert len(pool['exclusions'])==pool['reasons']['EXPOSED_SCREENING_INDEX']==160
assert pool['frozen']['groups']==142 and pool['eligible']==0 and not pool['selected']
assert len(report['runs'])==len(set(v['run_id'] for v in report['runs']))==45
assert len(report['cards'])==45 and len(report['metrics'])==280
assert all(c['reply_event'] is None for c in report['cards'])
assert all(v['network_calls']==0 and not any(s['requests'] for s in v['stages']) for v in report['runs'])
b2=[c for c in report['cards'] if c['strategy']=='B2']
assert len(b2)==9 and all(c['status']=='SKIPPED' for c in b2)
rows = {}
verified = {x['case']: x for x in json.loads(read(origin))}
for r in report['runs']:
    if r['strategy']!='Main':
        continue
    case = r['case_id']
    ref = verified[case]
    projected = {e['field']:json.loads(e['payload']) for e in r['pre_rank']}
    gate, check, rank = r['gate'], projected['candidate_validation'], projected['ranking']
    scores = rank['scores']
    assert ref['fingerprint']==gate['input_fingerprint']==r['input_fingerprint']
    assert ref['gate']==gate['reason'] and ref['cost']==r['total_cost'] and ref['decision']==r['guarded']['state']
    assert ref['t02']==check['fixture_calls']==int(gate['reason']=='ELIGIBLE') and gate['asked_count']==0
    assert ref['accepted']==len(scores) and all(q['question_id']!='q_date' for q in scores)
    assert gate['verified']==bool(check['fixture_calls'])
    facts={c['missing_fact'] for c in scores}
    rows[case]=dict(pool=ref['denominator'], reason=gate['reason'], eligibility=gate['verified'],
                    fixture_calls=check['fixture_calls'], eligible_facts=len(facts), state=ref['decision'],
                    cost=ref['cost'], visual_cues=len(projected['visual_candidates']), winner=rank['winner'])
    if case=='5598799-drill':
        assert len(rank['diagnostic'])==len(scores)==1 and rank['winner']=='q_location'
        for q, value in [(scores[0],1), (rank['diagnostic'][0],0)]:
            info=[m for m in q['branch_matrix'] if m['tier']=='INFORMATIVE']
            fallback=[m for m in q['branch_matrix'] if m['tier']=='DEGRADED_FALLBACK']
            assert {m['branch_id'] for m in info}==({'LOCATED','BOUNDED_NEGATIVE'} if value else {'DATE_ONLY'})
            assert len(info)==1+value and len(q['branch_matrix'])==len(info)+len(fallback)
            assert min(m['gain'] for m in info)==value==q['min_informative_gain']
            assert all(m['gain']==value and m['remaining_cost']==4-value for m in info)
            assert len(fallback)==5 and {m['branch_id'] for m in fallback}=={'PARTIAL','WEAK_NEGATIVE','WRONG_OBJECT','CONFLICT','NO_REPLY'}
            assert all(m['gain']==0 and m['remaining_cost']==m['total_cost']==4 and
                       m['remaining_actions']==m['full_actions']==['L0','LN','T','R'] for m in fallback)
assert rows.keys()==verified.keys()
groups={}
for key in ('international','history','synthetic','chinese'):
    part=[r for r in rows.values() if r['pool']==key]
    opportunities=sum(r['eligible_facts']>=2 for r in part)
    assert opportunities==0
    groups[key]=dict(views=len(part), gate_pass=sum(r['eligibility'] for r in part),
                     t02_fixture=sum(r['fixture_calls'] for r in part),
                     distinct_fact_competitions=opportunities, rank_changed_choices=0,
                     rank_change_rate=None, visual_cues=sum(r['visual_cues'] for r in part),
                     distribution=dict(Counter(r['state'] for r in part)))
assert groups['international']['views']==5 and groups['international']['visual_cues']==0
metrics={}
for s in ('Main','B1','No-Gain-Ranker','Text-Only'):
    vals={v['name']:[v['numerator'],v['denominator']] for v in report['metrics']
          if v['pool']=='international' and v['strategy']==s}
    for key,pair in {'action_accuracy':[5,5], 'task_recall':[14,14],'weak_narrowing':[0,1],
                     'valid_ask':[0,5],'invalid_ask':[0,0],'real_reply_accuracy':[0,0]}.items():
        assert vals[key]==pair
    metrics[s]=vals
print(json.dumps(dict(mode="OFFLINE_DEVELOPMENT_ONLY", http=0, b2_unscored=len(b2),
                      formal_blockers=preflight['blockers'], eligible_unseen_groups=pool['eligible'],
                      reference_groups=pool['frozen']['groups'], real_pairs=0,
                      experiments=groups, table5=metrics, views=rows),indent=2,ensure_ascii=False))
