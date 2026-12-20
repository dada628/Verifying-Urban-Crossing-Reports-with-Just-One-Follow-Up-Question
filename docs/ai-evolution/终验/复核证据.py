"""Python 3.12 标准库，离线核对本次公开协作记录、视频元数据和源码清单。"""
from pathlib import Path
from hashlib import sha256
from collections import Counter
from datetime import datetime
import csv, json, argparse, re
D=Path(__file__).resolve().parent
ROOT=D.parents[2]
RAW=ROOT/'docs/开发记录/国一冲刺8轮/第31轮/公开消息'
CHAIN_MAP=[
  ('后续评论为何不能提前出现',[(5,0,'未来评论与地图变更隔离'),(5,3,'重算过清单的倒填时间'),(15,0,'先独立首判、后锁定原稿、再揭晓历史'),(15,6,'锁判前没有再核对首次审计记录')],['b013af3','7229172']),
  ('同一张清单换序后为何被误拒',[(11,0,'重复动作计费、动作成本篡改、伪造收益'),(11,7,'重复动作会导致矩阵校验异常'),(25,0,'修复动作顺序归一化缺陷并扩展三类生产问句族'),(25,2,'我会保留矩阵对最终结果的严格校验，在生成矩阵前统一动作顺序，并记录原始输入。'),(25,4,'原探针复测已从 22/528 提升到 528/528')],['8b38c23','1160b35']),
  ('认错路口后怎样恢复搜寻',[(13,0,'禁止升级为完整范围否定'),(13,5,'把“没能找到”当成找到'),(14,0,'原始依据、新增反证、恢复动作、恢复成本及撤回原因'),(14,3,'后恢复到 4。模拟发问只消耗一次预算')],['0ffd380','5f29145']),
  ('地图销毁后谁还在读旧位置',[(28,0,'切案后和旧请求迟到时'),(28,8,'地图销毁后仍在读取中心点的回调')],['be090ff','9067374']),
]
def check(value,key):
    if not value:raise ValueError(key)
def read(p):return json.loads(p.read_bytes())
def sha(p):
    with p.open('rb') as f:
        import hashlib
        return hashlib.file_digest(f,'sha256').hexdigest()
def build():
    rolls={n:read(RAW/f'R{n:02}.json') for n in [5,11,13,14,15,25,28]}
    leaves=[]
    for n,rows in rolls.items():
        ts=[datetime.fromisoformat(z['utc']) for z in rows]
        check(ts==sorted(ts) and len(set(ts))==len(rows),n)
        roles=[r['role'] for r in rows]
        check(roles==['user']+['commentary']*(len(rows)-2)+['final_answer'],n)
        for i,r in enumerate(rows):
            h=sha256(r['text'].encode('utf8')).hexdigest()
            leaves.append(dict(round=n,index=i,role=r['role'],utc=r['utc'],public_utf8_sha256=h,
                            same_text_digest=h==r['sha256_utf8'],legacy_comparison=r['matched']))
    check(len(leaves)==76 and sum(r['same_text_digest'] for r in leaves)==69,'消息数或文本版本')
    check(all(r['same_text_digest']==(r['role']!='final_answer') for r in leaves),'脱敏范围')
    check(Counter(r['legacy_comparison'] for r in leaves)==Counter({True:73,None:3}),'早期摘录口径')
    rows=list(csv.DictReader((ROOT/'commit-map.csv').open(encoding='utf-8-sig')))
    groups=[]
    for title,q,points in CHAIN_MAP:
        marks=[]
        for n,i,phrase in q:
            t=rolls[n][i]
            check(phrase in t['text'],f'R{n:02} [{i}] 未匹配')
            marks.append([n,i,t['role'],phrase])
        commits=[]
        for prefix in points:
            matches=[x for x in rows if x['source_commit'].startswith(prefix)]
            check(len(matches)==1 and int(matches[0]['visible_changes'])>0,prefix)
            commits.append([prefix,matches[0]['review_commit']])
        groups.append(dict(subject=title,anchors=marks,commits=commits))
    return dict(notes='行号从 0 起。公开文本摘要对脱敏后正文重算。历史核对标记沿用摘录记录，未比对者保留 null。',chains=groups,messages=leaves)
def validate(movie=None):
    check(read(D/'消息索引.json')==build(),'公开对话、引文、顺序或提交映射不匹配')
    print('PASS 7 轮 76 条公开消息，4 组修改过程，历史映射 8 项')
    record=read(D/'E13.json')
    trial=record['trial']
    check(trial['origin']=='local' and trial['dependency_cache']=='empty' and trial['states']==['L0,LN,T,R','L0,T,R','L0,LN,T,R'],'E13 实验条件')
    t=trial['steps']
    check(sorted(t.values())==list(t.values()) and t['handoff']==114.031 and t['replay']==141.281,'表 10')
    check(t['locked']<t['B'] and t['export']<t['judges']<t['replay']<600,'复验顺序')
    core=ROOT/'review-code.sha256'
    check(sha(core)==trial['files']['review-code.sha256']==record['core_sha256'],'版本清单')
    entries=core.read_text('utf-8').splitlines()
    check(len(entries)==344,'核心清单行数')
    for line in entries:
        h,key=line.split('  ',1)
        path=(ROOT/key).resolve()
        check(path.is_relative_to(ROOT) and sha(path)==h,'文件有变动 '+key)
    print('PASS 同一核心清单 344 项，表 10 的两次计时均来自本地克隆后的同一次运行')
    item=read(D/'成片核对.json')
    for file,h in item['attachment_hashes'].items():
        path=(ROOT/file).resolve()
        check(path.is_relative_to(ROOT) and sha(path)==h,file)
    vid=item['video']
    check(vid['width']==1920 and vid['height']==1080 and vid['frame_rate']==25 and vid['frame_count']==10750
        and vid['seconds']==430 and vid['decode_errors']==0,'媒体格式')
    runs=item['collaboration']['parts']
    check([(r['film_start'],r['source_start'],r['frames'],r['source_step']) for r in runs]==[(180,11.52,625,1),(205,14.,3375,1)],'协同段来源')
    check(min(r['minimum_correlation'] for r in runs)>=.94 and sum(r['frames'] for r in runs)==4000,'逐帧核对')
    check(item['speech']['n']==len((D.parent/'地图主片.srt').read_text('utf-8').strip().split('\n\n')),'字幕数量')
    check(item['collaboration']['film_sha256']==item['speech']['sha256']==vid['sha256'],'成片对应关系')
    print('PASS PDF、字幕、分镜、成片检测记录一致。视频 430 秒，协作 25 + 135 秒')
    if movie:
        check(sha(movie)==vid['sha256'],'所选 MP4 与发布摘要不符')
        print('PASS 外部 MP4 字节与本次交付一致')
    else:print('未指定 MP4，仅检查检测记录与仓库附件，不代替播放。')
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('movie',nargs='?',type=Path)
    validate(p.parse_args().movie)
