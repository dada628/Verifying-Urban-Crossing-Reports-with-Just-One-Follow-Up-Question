"""只读检查冲刺 01 材料。可选参数为本机离线复演产生的 judge-* 目录。"""
from pathlib import Path
from hashlib import sha256
from collections import Counter
import json
import re
import sys
from zipfile import ZipFile

BASE = Path(__file__).resolve().parent


def read(p):
    return json.loads(p.read_text(encoding="utf-8-sig"))


def dialogue():
    counts = Counter()
    for i in (5,11,12,13,14,15,17,18):
        tag = f'R{i:02d}'
        rows = read(BASE/'协作记录'/(tag+'.json'))
        old = BASE.parent/'ai-evolution'/'原始摘录'/(tag+'.md')
        archived = []
        if old.exists():
            archived = re.findall(r'SHA-256 ' + chr(96) + r'([a-f0-9]{64})',old.read_text(encoding='utf8'))
        assert rows[0]['role']=='user' and rows[-1]['role']=='final_answer'
        assert all(i['utc']<j['utc'] for i,j in zip(rows,rows[1:]))
        for msg in rows:
            assert msg['role'] in ('commentary','final_answer','user') and msg['text'].strip()
            assert re.fullmatch(r'[a-f0-9]{64}',msg['source_sha256'])
            counts[msg['role']]+=1
            if not msg['verified_in_prior_index']:
                assert tag=='R12' and msg['text'].strip()=='继续上个任务'
                assert sha256(msg['text'].encode()).hexdigest()==msg['source_sha256']
        recorded=[r['source_sha256'] for r in rows if r['verified_in_prior_index']]
        if old.exists():
            assert recorded==archived,tag
            counts['prior']+=len(recorded)
    assert (counts['user'],counts['commentary'],counts['final_answer'])==(9,67,8)
    print('PASS 8 轮公开消息',dict(counts),'prior 为可回查的历史摘要条数')


def trial(path):
    report=read(path/'dev/report.json')
    assert len(report['runs'])==len(set(v['run_id'] for v in report['runs']))==45
    assert all(not v['network_calls'] for v in report['runs'])
    cards=report['cards']
    assert len(cards)==45 and all(c['status']==('SKIPPED' if c['strategy']=='B2' else 'PASS') for c in cards)
    assert all(s['code']==0 for s in read(path/'timing.json')['steps'])
    rows=[]
    for v in report['runs']:
        if v['strategy']!='Main':
            continue
        key=v['case_id']
        obj={e['field']:json.loads(e['payload']) for e in v['pre_rank']}
        ranking=obj['ranking']
        scores=ranking['scores']
        candidates=obj['candidate_set']
        gate=v['gate']
        check=obj['candidate_validation']
        assert gate['input_fingerprint']==v['input_fingerprint']
        assert gate['asked_count']==0 and v['network_calls']==0
        assert check['fixture_calls']==int(gate['reason']=='ELIGIBLE')
        assert len(scores)==len(candidates)==sum(e['code']=='ACCEPTED' for e in check['checks'])
        assert all(c['question_id']!='q_date' for c in candidates)
        if scores:
            assert ranking['winner']=='q_location' and v['guarded']['state']=='ASK'
            m=scores[0]['branch_matrix']
            assert len(m)==7 and scores[0]['min_informative_gain']==1
            for b in m:
                useful=b['tier']=='INFORMATIVE'
                assert b['gain']==int(useful) and b['remaining_cost']==4-int(useful)
                assert b['remaining_actions']==(['L0','T','R'] if useful else ['L0','LN','T','R'])
        else:
            assert ranking['winner'] is None and gate['reason']!='ELIGIBLE'
        card=next(c for c in cards if c['case_id']==key and c['strategy']=='Main')
        rows.append(dict(case=key,gate=gate['reason'],t02=check['fixture_calls'],accepted=len(scores),
                         decision=v['guarded']['state'],cost=v['total_cost'],fingerprint=v['input_fingerprint'],
                         denominator=card['denominator'],reply_exclusion=card['reply_exclusion']))
    assert len(rows)==9 and sum(v['t02'] for v in rows)==2
    assert len([v for v in rows if v['denominator']=='international'])==5
    assert all(not c['reply_event'] for c in cards)
    for width in [1440,390]:
        files=path/f'offline-{width}'
        for p in files.glob('*/receipt.json'):
            r=read(p)
            assert r['status']=='PASS' and not r['network_calls']
            assert r['sse_consistency'] and r['sqlite_consistency'] and r['export_consistency']
        assert len(list(files.glob('*/receipt.json')))==4
        changes=read(files/'5598799-drill/sandbox.json')
        s,t=[r['state'] for r in changes[:2]]
        assert s['workflow_id']==t['workflow_id'] and s['asked_count']==t['asked_count']==1
        assert s['total_cost']==3 and t['total_cost']==4 and t['withdrawn_action_ids']==[s['priority_id']]
        assert 'LN' not in s['pending_actions'] and 'LN' in t['pending_actions']
        assert changes[-1]['state']['total_cost']==4
    return sorted(rows,key=lambda r:r['case'])


def main():
    if not __debug__:
        raise SystemExit('请关闭 Python 优化选项')
    dialogue()
    for filename,expected in [('f8b1f28-pair','2 failed'),('d555b6c-pair','2 passed'),('d555b6c-all','44 passed')]:
        assert expected in (BASE/'验收'/(filename+'.log')).read_text('utf8')
    print('PASS 历史版本失败与修复回执')
    index=BASE/'SHA256SUMS.txt'
    if index.exists():
        entries=index.read_text(encoding='utf8').splitlines()
        for row in entries:
            digest,name=row.split('  ',1)
            path=(BASE/name).resolve()
            assert path.is_relative_to(BASE) and sha256(path.read_bytes()).hexdigest()==digest,name
        print('PASS 分发包文件摘要',len(entries))
    for folder in sys.argv[1:]:
        actual=trial(Path(folder))
        assert actual==read(BASE/'验收/开发九视图.json')
        print('PASS 新复演与九视图档案一致，双视口回退与原始任务一致')


if __name__=='__main__':
    main()
