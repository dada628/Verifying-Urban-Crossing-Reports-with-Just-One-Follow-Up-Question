"""仅从磁盘核对公开快照。可选 --git 另读本地公开 Git 提交对象，无需联网。"""
from pathlib import Path
from datetime import datetime
from hashlib import sha256
from collections import Counter
import argparse
import html
import json
import re
import subprocess as sp
import sys

D=Path(__file__).resolve().parent
ROOT=D.parents[2] if len(D.parents)>2 else None
ANCHOR='08e5b0e827ba75a0b3ef3d924db257025627b4a55ca65e8e1e1c52567e9fa5c8'
BASE='b2df627ea482ebcf3a6eeeed438cd7582dd22f44'
SIZES={'R05':9,'R11':10,'R12':11,'R13':9,'R14':11,'R15':10,'R25':14,'R34':11,'R35':13}
HIST={'R05','R11','R13','R14','R15','R25'}
SELECTED={'R05':(0,2),'R11':(42,44),'R12':(0,2),'R13':(86,93),'R14':(0,1),'R15':(0,2),'R25':(22,528),'R35':(4,19)}
CODES={'R05':'test_backdating_both_clocks_cannot_publish_c4','R11':'test_repeated_action_cannot_inflate_matrix',
 'R12':'test_complete_winner_contract[east]','R13':'test_language_and_semantics',
 'R14':"ModuleNotFoundError: No module named 'backend.app.workflow'",'R15':'200 == 403','R35':"KeyError: 'works_scope'"}
def expect(ok,key):
    if not ok:raise ValueError(key)
def h(v):
    return sha256(v.encode('utf8')if isinstance(v,str)else v).hexdigest()
def read(n):return json.loads((D/n).read_bytes())
def git(*args):
    return sp.check_output(['git','-c','core.quotepath=false','-c','color.ui=false','-C',str(ROOT),*args])
SCREEN_FILES=['R13-七处误判.png', 'R13-否定语义.png', 'R13-建议下一步.png', 'R14-引导原文.png', 'R14-更正与撤回.png', 'R15-原始任务与建议.png', 'R15-改稿后重锁.png', 'R15-故障与复测.png', 'R25-修与验.png', 'R25-问与改.png', 'R35-修复与复测.png', 'R35-映射要求.png']

def sha_files():
    data=(D/'SHA256SUMS.txt').read_bytes()
    expect(h(data)==ANCHOR,'文件指纹清单已变更')
    names=set()
    for line in data.decode('utf8').splitlines():
        sha,name=line.split('  ',1)
        path=D/name
        expect(name not in names and not path.is_symlink() and path.resolve().is_relative_to(D) and path.is_file(),'成员异常 '+name)
        expect(h(path.read_bytes())==sha,'文件有变动 '+name)
        names.add(name)
    expected={'README.md','索引.json','前后指令.md','历史复跑.md','打开快照.html','replay.py',
              '首判锁定.md','动作顺序.md','反证撤回.md','三族兼容.md'}
    expected.update('会话/'+r+'.'+ext for r in SIZES for ext in ['json','md'])
    expected.update('实证/'+r+'-'+typ+'.json' for r in SELECTED for typ in ['代码','复跑','历史'])
    expected.update({'Codex截图/README.md','Codex截图/索引.json','.gitattributes'})
    expected.update('Codex截图/'+n for n in SCREEN_FILES)
    expect(names==expected,'清单与发布范围不符')
    return names
def verify_messages(index,turns,with_git):
    expect(index['base']==BASE and set(turns)==set(SIZES)==set(index['titles']),'轮次范围')
    expect([w['round']for w in index['rounds']]==list(SIZES),'轮次顺序')
    entries={};last=None;prior=0
    for item in index['rounds']:
        rnd=item['round'];rows=turns[rnd];n=SIZES[rnd]
        word=(D/'会话'/(rnd+'.md')).read_text('utf8')
        expect(len(rows)==n==item['messages']==item['original_sha256_rechecked'],rnd+' 消息数')
        expect(item['r31_rechecked']==(n if rnd in HIST else 0),rnd+' 重合条数')
        roles=Counter()
        for j,row in enumerate(rows):
            ident=f'{rnd}-{j:02}';stamp=datetime.fromisoformat(row['utc'])
            expect(set(row)=={'id','role','text','utc','source','source_sha256','public_sha256','path_edits'},ident+' 字段')
            expect(row['id']==ident and row['utc'].endswith('Z') and (last is None or stamp>last),ident+' 顺序')
            last=stamp
            kind='user'if j==0 or ident in ('R12-05','R35-06')else 'final_answer'if j==n-1 else 'commentary'
            expect(row['role']==kind,ident+' 署名')
            expect(row['source']==('pasted' if j==0 and rnd in ('R13','R14','R15','R35') else 'visible'),ident+' 来源')
            roles[kind]+=1
            txt=row['text']
            if j==0:expect(('第'+str(int(rnd[1:]))+'轮')in txt[:125],ident+' 开始提问')
            if kind=='user' and j:expect(txt.strip()=={'R12-05':'继续上个任务','R35-06':'继续任务'}[ident],ident+' 续接')
            expect(h(txt)==row['public_sha256']and re.fullmatch('[a-f0-9]{64}',row['source_sha256']),ident+' 正文摘要')
            expect((row['path_edits']>0)==(kind=='final_answer')==(row['source_sha256']!=h(txt)),ident+' 脱敏边界')
            expect('## '+ident+'\n'in word and '<p>'+html.escape(txt.strip(),quote=False).replace('\r\n','\n').replace('\n','<br>\n')+'</p>'in word,ident+' 阅读版')
            entries[ident]=row
        expect(roles==item['by_role'] and sum(q['path_edits']for q in rows)==item['path_edits'],rnd+' 汇总')
        if with_git and rnd in HIST:
            old=json.loads(git('show',BASE+':docs/开发记录/国一冲刺8轮/第31轮/公开消息/'+rnd+'.json'))
            expect(len(old)==n,rnd+' 旧版条数')
            for x,y in zip(old,rows):
                expect(x['sha256_utf8']==y['source_sha256']and all(x[k]==y[k] for k in ['role','source','utc','text']),y['id']+' 历史差异')
                prior+=1
    expect(Counter(x['role']for x in entries.values())==Counter(user=11,commentary=78,final_answer=9),'角色合计')
    expect(sum(x['path_edits']for x in entries.values())==477,'路径脱敏计数')
    if with_git:expect(prior==63,'历史正文')
    return entries
def check_pairs(index,entries):
    pairs=index['pairs']
    expect(set(pairs)=={'11','12','13','14','34'},'指令对照缺少轮次')
    for key,x in pairs.items():
        r='R'+key;i=r+'-'+f'{SIZES[r]-1:02}';j=f'R{int(key)+1}-00'
        expect(i==x['prior'] and j==x['later'],'建议发送顺序 '+key)
        left,right=entries[i],entries[j]
        fence=chr(96)*3
        block=left['text'].rsplit(fence+'text\n',1)[1].rsplit('\n'+fence,1)[0]
        posted=right['text']
        expect(left['role']=='final_answer' and right['role']=='user','指令角色')
        expect(len(block)==x['size']and len(posted)==x['later_size']and h(block)==x['prior_sha']and h(posted)==x['later_sha'],'指令摘要 '+key)
        expect(x['same']==(block==posted)==(key!='11'),'对照类型 '+key)
        if key=='11':
            expect(posted.count('\\\n')==34 and posted.endswith('\n'),'换行格式')
            posted=posted.replace('\\\n','\n').removesuffix('\n')
        expect(block==posted,'采纳内容与建议不符 '+key)
    allmarks=0
    expect([q['key']for q in index['chains']]==['order','lock','restore','family'],'功能清单')
    for chain in index['chains']:
        present=chain['steps'];roles=[];refs=[]
        md=(D/(chain['name']+'.md')).read_text('utf8')
        for node in present:
            k=node['id'];m=entries[k];q=node['quote']
            expect(k[:3] in chain['rounds'] and m['role']==node['role']and k not in ('R12-05','R35-06'),k+' 角色或范围')
            expect(m['text'][node['start']:node['stop']]==q and m['text'].count(q)==1 and h(q)==node['quote_sha256'],k+' 引文')
            expect('会话/'+k[:3]+'.md#'+k.lower() in md and q.replace('\n','<br>') in md,k+' 引文回跳')
            refs.append(m['utc']);roles.append(m['role']);allmarks+=1
        expect(refs==sorted(refs) and set(roles)=={'user','commentary','final_answer'},chain['key']+' 证据角色或时序')
        expect(len(set(v['id']for v in present if v['role']=='user'))>=2,chain['key']+' 缺提问或后续要求')
        expect(any({pairs[str(z)]['prior'],pairs[str(z)]['later']}<=set(v['id'] for v in present) for z in chain['pairs']),chain['key']+' 未连接实际发送')
        expect(set(chain['checks'])<=SELECTED.keys() and chain['checks'],chain['key']+' 缺复跑')
    expect(allmarks==27,'原话定位数量')
def verify_evidence(index,with_git):
    result={}
    expect(index['checks'].keys()==SELECTED.keys(),'历史试验范围')
    linked={}
    for r,values in SELECTED.items():
        check=index['checks'][r];n,t=values
        expect((check['before'],check['after'],check['failures'])==(n,t,t-n),r+' 对照表')
        path='实证/'+r+'-'
        orig=read(path+'历史.json');runs=read(path+'复跑.json');patch=read(path+'代码.json')
        result[r]=dict(history=orig,reruns=runs,code=patch)
        expect([s['name']for s in orig]==check['history'] and len(runs)==2,r+' 记录数')
        expect(h(patch['diff'])==patch['diff_sha256'] and all('diff --git a/'+p in patch['diff']for p in check['paths']),r+' 修改范围')
        for key in ['old','new']:
            expect(re.fullmatch('[a-f0-9]{40}',check[key]),r+' 提交')
        for rec in orig:
            src=rec['source']
            if r=='R35':
                expect(src.get('path') is None and h(rec['record'])==src['sha256'],r+' 原始日志')
            elif with_git:
                if src['path'] not in linked:
                    data=git('show',BASE+':'+src['path']);linked[src['path']]=(h(data),json.loads(data))
                sha,full=linked[src['path']]
                expect(sha==src['sha256']and rec['record']==(full if r=='R25'else full[rec['name']]),r+' 历史来源')
        if r=='R35':
            expect('15 failed, 4 passed'in orig[0]['record'] and 'invalid choice' in orig[1]['record'] and '19 passed'in orig[2]['record'],'R35 原始输出')
        elif r!='R25':
            expect(orig[0]['record']['exit_code']==1 and all(v['record']['exit_code']==0 for v in orig[1:]),r+' 原始退出码')
            expect(str(t-n)+' failed'in orig[0]['record']['output'],r+' 原始失败')
        for j,log in enumerate(runs):
            v=log['receipt'];raw=log['output'];outcome=t if j else n
            expect(log['stage']==['修复前','修复后'][j] and v['round']==r and h(raw)==log['output_sha256'],r+' 复跑输出')
            expect(v['version']==check[['old','new'][j]]and v['test']==check['script']and v['filter']==check['where']and v['source_sha256']==check['test_sha256'],r+' 试验不对等')
            expect(v['ok'] and (v['passed'],v['failed'])==(outcome,t-outcome)and v['expected']==[t-outcome,outcome],r+' 数量')
            expect(v['exit_code']==(0 if j or r=='R25'else 1),r+' 本次退出码')
            if r=='R25':
                z=json.loads(raw)
                expect(z==orig[j]['record']and len(z['rows'])==528 and z['counts']['omissions_rejected']==127,r+' 历史与复跑不符')
                expect(sum(x[-1]=='valid'for x in z['rows'])==outcome and z['alias_winner']is None and z['alias_state']=='WAIT',r+' 探针')
                expect(z['input_fingerprint']==orig[0]['record']['input_fingerprint'] and z['candidate_sha256']==orig[0]['record']['candidate_sha256'] and [row[:2] for row in z['rows']]==[row[:2] for row in orig[0]['record']['rows']],r+' 输入发生改变')
            else:
                def count(label):
                    matches=re.findall(r'(\d+) '+label+r'\b',raw)
                    return int(matches[-1]) if matches else 0
                expect((count('passed'),count('failed'))==(outcome,t-outcome),r+' 复算')
                expect(re.findall(r'^FAILED (.+?)(?: - .*)?$',raw,re.M)==v['failed_cases']and len(v['failed_cases'])==t-outcome,r+' 失败清单')
                if not j:expect(CODES[r]in raw,r+' 故障不符')
            if with_git:
                if v['prior_test_sha256'] is None:
                    expect(r=='R35'and not j and not git('ls-tree',v['version'],'--',v['test']),r+' 测试来源')
                else:expect(h(git('show',v['version']+':'+v['test']))==v['prior_test_sha256'],r+' 测试摘要')
                if v['recovered_t02']:
                    same=git('show',v['version']+':docs/开发记录/24轮/第10轮/提示词.md').replace(b'\r\n',b'\n')
                    expect(h(same[12737:13964])==v['recovered_t02'],r+' 同版本 T02')
        if with_git:
            expect(h(git('show',check['new']+':'+check['script']))==check['test_sha256'],r+' 同组测试')
            args=['diff','--no-ext-diff','--no-textconv','--no-color','--ignore-cr-at-eol','--full-index','--no-renames','--unified=3',check['old'],check['new'],'--',*check['paths']]
            expect(['git',*args]==patch['command']and git(*args)==patch['diff'].encode('utf8'),r+' 代码差异不符')
            git('merge-base','--is-ancestor',check['old'],check['new'])
            git('merge-base','--is-ancestor',check['new'],BASE)
        print('PASS',r,f'{n}/{t} → {t}/{t}',check['name'])
    return result
def verify_photos(index,entries,page):
    import base64
    import struct
    records=read('Codex截图/索引.json')
    payload=json.loads(page.split('<script id="photos" type="application/json">',1)[1].split('</script>',1)[0])
    expect(payload['shots']==records,'离线阅读页的截图索引有差异')
    keys={c['key']:set(c['rounds']) for c in index['chains']}
    expected={'order':2,'lock':3,'restore':5,'family':2}
    expect(Counter(x['chain'] for x in records)==Counter(expected),'截图组数')
    expect(len(set(x['sha256'] for x in records))==len(records),'重复截图')
    expect({x['file'] for x in records}==set(payload['png'])==set(SCREEN_FILES),'截图范围')
    md=(D/'Codex截图/README.md').read_text('utf8')
    grouped={k:set() for k in keys}
    buckets={k:set() for k in keys}
    seen=0
    for shot in records:
        k=shot['chain']
        f=shot['file']
        raw=(D/'Codex截图'/f).read_bytes()
        expect(raw[:8]==b'\x89PNG\r\n\x1a\n' and len(raw)==shot['bytes'] and h(raw)==shot['sha256'],f+' 图片摘要')
        expect(struct.unpack('>II',raw[16:24])==(shot['width'],shot['height']),f+' 尺寸')
        expect(base64.b64decode(payload['png'][f],validate=True)==raw,f+' 离线图不同')
        expect('!['+shot['title']+']('+f+')' in md and shot['caption'] in md,f+' 图片说明')
        expect(shot['refs'],f+' 空图注')
        times=[]
        for anchor in shot['refs']:
            ident=anchor['id']
            m=entries[ident]
            excerpt=anchor['text'];text=m['text']
            expect(ident.startswith(f[:3]+'-') and ident[:3] in keys[k] and ident not in ('R12-05','R35-06'),f+' 跨功能引用')
            expect(m['utc']==anchor['utc'] and m['role']==anchor['role'] and anchor['source_sha256']==m['source_sha256'],ident+' 消息身份')
            expect(excerpt and text.count(excerpt)==1 and text.index(excerpt)==anchor['start'],ident+' 截图引文')
            expect('../会话/'+ident[:3]+'.md#'+ident.lower() in md,ident+' 原文链接')
            if shot['lines']:
                a,b=shot['lines']
                lines=text.splitlines()
                block='\n'.join(lines[a-1:b])
                expect(m['source']=='pasted' and 0<a<=b<=len(lines) and excerpt in block and h(block)==shot['excerpt_sha256'],ident+' 附件行号')
            else:
                expect(shot['excerpt_sha256'] is None,ident+' 图片类型')
            times.append(m['utc']);seen+=1;grouped[k].add(m['role']);buckets[k].add(ident)
        expect(times==sorted(times),f+' 时间次序')
    expect(seen==24,'截图消息定位数')
    for key,roles in grouped.items():
        expect({'user','commentary'}<=roles,key+' 缺少提问或 AI 回应')
    for key,ids in {'order':['R25-00','R25-02','R25-04'],'lock':['R15-00','R15-03','R15-06','R15-07'],
                    'restore':['R13-00','R13-05','R13-08','R14-00','R14-02','R14-03'],'family':['R35-00','R35-03','R35-04']}.items():
        expect(set(ids)<=buckets[key],key+' 缺关键修复消息')
    print('PASS 12 张 Codex 原窗口截图，24 处消息定位，4 份长提问附件所示行号，离线图与 PNG 一致')

def run(with_git=False):
    names=sha_files()
    if with_git:
        expect(ROOT and (ROOT/'.git').exists(),'--git 需要完整公开评审克隆')
        git('merge-base','--is-ancestor',BASE,'HEAD')
    index=read('索引.json')
    turns={r:read('会话/'+r+'.json')for r in SIZES}
    entries=verify_messages(index,turns,with_git)
    check_pairs(index,entries)
    print('PASS 9 轮 98 条消息，4 条功能链，27 处引文，5 组跨轮指令对照')
    source=verify_evidence(index,with_git)
    page=(D/'打开快照.html').read_text('utf8')
    obj=json.loads(page.split('<script id="records" type="application/json">',1)[1].split('</script>',1)[0])
    expect(obj==dict(index=index,turns=turns,evidence=source),'离线阅读页与公开数据不一致')
    verify_photos(index,entries,page)
    print('PASS 离线阅读页与结构化原文、复跑、代码差异一致，核对',len(names),'份文件')
    if with_git:print('PASS 本地 Git 核对 63 条早期正文与摘要、8 组代码差异及公开归档')
if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--git',action='store_true',help='另核对本地公开 Git 记录，无网络请求')
    try:
        run(parser.parse_args().git)
    except Exception as exc:
        print('FAIL',exc,file=sys.stderr)
        sys.exit(1)
