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
    print('PASS 同一核心清单 344 项，表 10 的 A 行来自本地克隆，同次运行记录两个累计时间')
    check(sha(D/'成片核对.json')=='3acc0c89634c042ccbc3f1331f0924dfdbee1cfeb6b49572bcaa4bd4ced26aa7','成片核对记录已变更')
    item=read(D/'成片核对.json')
    for file,h in item['attachment_hashes'].items():
        path=(ROOT/file).resolve()
        check(path.is_relative_to(ROOT) and sha(path)==h,file)
    for name,origin,times in [('B-源码包.json','zip',(162.844,178.828)),('C-公网.json','github',(237.719,266.609))]:
        spec=read(ROOT/'docs/技术报告/国赛交付'/name)
        check(spec['origin']==origin and spec['dependency_cache']=='empty' and spec['files']['review-code.sha256']==sha(core),name)
        check((spec['steps']['handoff'],spec['steps']['replay'])==times,name+'累计时间')
    print('PASS 表 10 的 B、C 两行与源码压缩包及公网克隆记录一致')
    vid=item['video']
    check(vid['width']==1920 and vid['height']==1080 and vid['frame_rate']==25 and vid['frame_count']==11501
        and vid['seconds']==460.12 and vid['decode_errors']==0,'媒体格式')
    runs=item['collaboration']['parts']
    check([(r['film_start'],r['source_start'],r['frames'],r['source_step']) for r in runs]==[(210.12,11.52,625,1),(235.12,14.,3375,1)],'协同段来源')
    check(min(r['minimum_correlation'] for r in runs)>=.94 and sum(r['frames'] for r in runs)==4000,'逐帧核对')
    check(item['speech']['n']==94==len((D.parent/'地图主片.srt').read_text('utf-8').strip().split('\n\n')),'字幕数量')
    check(item['collaboration']['film_sha256']==item['speech']['sha256']==vid['sha256'],'成片对应关系')
    print('PASS PDF、字幕、分镜、成片检测记录一致。视频 460.12 秒，协作 25 + 135 秒')
    check(vid['sha256']=='2c5d55ccd262a8a0f2ac5386c9c0a96504c392f7b5f6dfc951c51a9c396c20b1' and len(vid['chapters'])==19 and [vid['chapters'][i][0] for i in (8,9,14)]==[210,235,370],'成片版本或章节')
    def table(name):
        with (D/name).open(encoding='utf-8-sig',newline='') as fp:return list(csv.reader(fp))[1:]
    frames=table('协作画面对照.csv')
    check(len(frames)==4000,'协作帧数')
    for j,row in enumerate(frames):
        check(int(row[0])==5251+j and abs(float(row[1])-210.12-j*.04)<1e-6 and int(row[3])==(288+j if j<625 else 350+j-625) and float(row[-1])>=.94,'协作画面 '+str(j))
    speech=table('逐句同步.csv')
    srt=D.parent/'地图主片.srt'
    check(sha(srt)==item['speech']['srt_sha256'] and len(speech)==94,'字幕版本')
    for j,(chunk,row) in enumerate(zip(srt.read_text('utf-8-sig').strip().split('\n\n'),speech),1):
        idx,stamp,body=chunk.split('\n',2)
        check(idx==row[0]==str(j) and body==row[-1] and abs(int(row[5]))<=96 and float(row[6])>=.95,'第 '+idx+' 条字幕')
    mapping=table('第33至36轮提交映射.csv')
    for n,dev,web in [(33,5,1),(34,6,1),(35,8,1),(36,111,50)]:
        rows=[r for r in mapping if r[0]==str(n)]
        check(len({r[1] for r in rows if r[1]})==dev and len({r[3] for r in rows if r[3]})==web,'提交映射 '+str(n))
    check(len(table('命令复验.csv'))==11,'命令清单')
    print('PASS 94 段字幕、4,000 帧记录、四轮提交对照和 11 条命令记录')
    if movie:
        check(sha(movie)==vid['sha256'],'所选 MP4 与发布摘要不符')
        print('PASS 外部 MP4 字节与本次交付一致')
    else:print('未指定 MP4，仅检查检测记录与仓库附件，不代替播放。')
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('movie',nargs='?',type=Path)
    validate(p.parse_args().movie)
