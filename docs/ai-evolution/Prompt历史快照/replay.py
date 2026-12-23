"""复跑八组公开代码。只在选定的本地 Git 提交导出中调用测试，不联网取样，不切换分支。"""
from pathlib import Path
import argparse, hashlib, io, json, os, re, subprocess as sp, sys, tempfile, zipfile
ROOT = Path(__file__).resolve().parents[3] if Path(__file__).parent.name=='Prompt历史快照' else Path.cwd()
# 主动复测始终使用同一版测试程序。R35 公开提交合并了测试和实现，故先把新测试单独放入旧代码副本。
PAIRS = [
    ('R05','9aba49a4','e8dd25be','test_cutoffs','backdating_both or unknown_capture',2,0),
    ('R11','23f9c26b','3e65b964','test_ranker','',2,42),
    ('R12','29308b60','7530cee3','test_m3','',2,0),
    ('R13','bb864747','4cbb1f3d','test_t03','',7,86),
    ('R14','f83671d','b0cda6d','test_workflow','progress_then_retract',1,0),
    ('R15','9f03ebe5','2042919e','test_disclosure','rehashed or noop',2,0),
    ('R25','e2b36f0','0bf5e495','probe','',506,22),
    ('R35','f23d222','2d16245a','test_r35_strategies','fixed_order or strategy_drill or alias_rejected',15,4),
]
PINNED = {
    "R05": [
        "9aba49a4dbc9ee3f890c8048c5efbc3026607314",
        "e8dd25be5b98f0502acbd7974306e604eaae396f",
        "d480b920d499916ebb718e885b9ec3f56cfa19188992591cf2043ca1fcae271e"
    ],
    "R11": [
        "23f9c26b579a0c9ec2cdac1fa7683106a5be9621",
        "3e65b96434d7b194f88264cd3af920c009e799c5",
        "66150e11327e3a1fbc679f9b2bf12dc6592a6597077870f23d085afe6bed5049"
    ],
    "R12": [
        "29308b608181bd0028b0f47ee2134138e9888319",
        "7530cee36ebdaa6114be5fcdf70fadbbb0c9bcfd",
        "6f06dcf2c0f16c573f6e69ce066ebae73b880424af5014bd7b7662a361251192"
    ],
    "R13": [
        "bb8647474ef923ce633116efc1e74500219202d0",
        "4cbb1f3d9dd068c1435a0f18105385050bd590d3",
        "7c4c88837082b8ba635d3e8af6bb9c16d9768023d657046e6e8f189c965d9fbf"
    ],
    "R14": [
        "f83671dc065fa0265129c4f10389e7a6714add55",
        "b0cda6da4c4ed6067dba84d62eb5718b2e92ed71",
        "d0be09f28dca7ecfb78d831a8e9fa73ea31c3be81b4eb16ad3cdb80e3a5c599e"
    ],
    "R15": [
        "9f03ebe501a80d13857df32c65c4a33f45b5964c",
        "2042919edf5bc3caba2a24944c18d14fefbf89d1",
        "20b7904531cc19caf14348702705d2c833e3eb1a2f6d2728e143fcfc313d700b"
    ],
    "R25": [
        "e2b36f08e3c39df8f91f192ccb4712ea88546ee4",
        "0bf5e495f2e09f06f942fa041b647779472a5d17",
        "98dad23faf610e1bc5a609cba5f2cef8af9da285bedb3b68577a64f3679f47ea"
    ],
    "R35": [
        "f23d222a01f01cba7fd57e60348f82e5b331caf8",
        "2d16245a30217c038718aaffe5bfd8b6dc36884f",
        "30e9627e94e72ceddbe0625e24b69a89018eff4efe7c3a78939be7780a160d28"
    ]
}

def digest(b):
    return hashlib.sha256(b).hexdigest()
def git(root,*args):
    return sp.check_output(['git','-C',str(root),*args])
def env():
    keep = {'ALLUSERSPROFILE','APPDATA','SYSTEMROOT','PATH','PATHEXT','COMSPEC','LOCALAPPDATA','TEMP','TMP','HOME','USERPROFILE','WINDIR','LANG','LC_ALL'}
    return {**{k:v for k,v in os.environ.items() if k.upper() in keep},
            'PYTHONDONTWRITEBYTECODE':'1','PYTHONUTF8':'1','PYTEST_DISABLE_PLUGIN_AUTOLOAD':'1','NO_COLOR':'1',
            'CROSSING_MODEL_MODE':'offline'}
def execute(root,record,side,rawdir):
    tag,old,new,test,where,lost,passed=record
    rev=git(root,'rev-parse',side+'^{commit}').strip().decode()
    before,after,pinned=PINNED[tag]
    if rev!=(before if side==old else after):
        raise ValueError('不是指定的公开代码版本')
    check='scripts/paper_replay.py' if test=='probe' else 'backend/tests/'+test+'.py'
    source=git(root,'show',new+':'+check)
    if digest(source)!=pinned:raise ValueError('测试文件版本不符')
    with tempfile.TemporaryDirectory(prefix='crosscheck-') as work:
        base=Path(work)
        parts=git(root,'ls-tree','-d','--name-only',rev,'--','backend','rules','fixtures','scripts','references','archive','frontend/src').decode().splitlines()
        if not {'backend','fixtures','scripts'}.issubset(parts):
            raise ValueError('公开源码不完整')
        # 早期提交没有完整的换行属性。只约束这一次归档，保留冻结文件的原始字节。
        archive=git(root,'-c','core.autocrlf=false','-c','core.eol=lf','archive','--format=zip',rev,'--',*parts)
        with zipfile.ZipFile(io.BytesIO(archive)) as z:
            if any(not (base/k).resolve().is_relative_to(base) for k in z.namelist()):
                raise ValueError('归档路径异常')
            z.extractall(base)
        recovered=None
        runtime=base/'backend/app/t02/template.txt'
        if runtime.parent.is_dir() and not runtime.exists():
            # 评审副本早期提交缺少独立 txt。只从该提交自己的第 10 轮记录还原，内容不同便停止。
            raw=git(root,'show',rev+':docs/开发记录/24轮/第10轮/提示词.md').replace(b'\r\n',b'\n')
            original=raw[12737:12737+1227]
            recovered=digest(original)
            if recovered!='c49983100d0b093e29df59e7375688c538c21643d250916ee12ed3751b5342e1':
                raise ValueError('第 10 轮模板不匹配')
            runtime.write_bytes(original)
        file=base/check
        prior=digest(file.read_bytes()) if file.exists() else None
        file.write_bytes(source)
        args=(['-I','-X','utf8',check,'--probe'] if test=='probe' else
              ['-X','utf8','-m','pytest','-p','no:cacheprovider','-q',check,'--tb=short']+(['-k',where] if where else []))
        result=sp.run([sys.executable,'-B',*args],cwd=base,capture_output=True,env=env(),timeout=210)
        out=(result.stdout+result.stderr).decode('utf8','replace').replace(str(base),'<test>').replace(base.as_posix(),'<test>').replace(str(Path.home()),'<user>').replace(str(Path(sys.executable).resolve()),'<python>')
        out=out.replace(str(base).replace('\\','\\\\'),'<test>')
        if rawdir:
            (rawdir/(tag+'-'+side+'.txt')).write_bytes(out.encode())
        if test=='probe':
            obj=json.loads(out)
            rows=obj['rows']
            count=sum(row[-1]=='valid' for row in rows)
            red=len(rows)-count
            passed_count=count
            ok=(result.returncode==0 and obj['counts']['omissions_rejected']==127 and len(rows)==528 and
                obj['alias_state']=='WAIT' and obj['alias_winner'] is None)
            history_path='docs/开发记录/国一冲刺8轮/第25轮/运行/ide-'+('before' if old==side else 'after')+'.json'
            snapshot=git(root,'show','b2df627ea482ebcf3a6eeeed438cd7582dd22f44:'+history_path)
            ok=ok and obj==json.loads(snapshot)
            extra=dict(input_fingerprint=obj['input_fingerprint'],candidate_sha256=obj['candidate_sha256'],
                       inputs_sha256=digest(json.dumps([q[0] for q in rows],separators=(',',':')).encode()),
                       omissions_rejected=obj['counts']['omissions_rejected'])
        else:
            def find(s):
                nums=re.findall(r'(\d+) '+s+r'\b',out)
                return int(nums[-1]) if nums else 0
            red,passed_count=find('failed'),find('passed')
            ok=(result.returncode==(1 if old==side else 0) and not re.search(r'\d+ (?:errors?|xfailed|xpassed|skipped)\b',out))
            extra=dict(failed_cases=re.findall(r'^FAILED (.+?)(?: - .*)?$',out,re.M))
            if len(extra['failed_cases'])!=red:ok=False
            if old==side:
                clues={'R05':['test_backdating_both_clocks_cannot_publish_c4','test_unknown_capture_time_is_pending'],
                       'R11':['test_reserved_diagnostic_id_is_never_a_winner','test_repeated_action_cannot_inflate_matrix'],
                       'R12':['test_complete_winner_contract[around]','test_complete_winner_contract[east]'],
                       'R13':['test_language_and_semantics','DATE_ONLY','UNKNOWN'],
                       'R14':["ModuleNotFoundError: No module named 'backend.app.workflow'"],
                       'R15':['test_rehashed_revision_requires_original_journal','test_noop_id_cannot_be_repurposed','200 == 403'],
                       'R35':["KeyError: 'works_scope'",'UNREVIEWED_QUESTION']}
                ok=ok and all(z in out for z in clues[tag])
        want=(lost,passed) if old==side else (0,lost+passed)
        ok=ok and (red,passed_count)==want
        return dict(round=tag,version=rev,recovered_t02=recovered,test=check,filter=where,source_sha256=digest(source),prior_test_sha256=prior,
                    exit_code=result.returncode,failed=red,passed=passed_count,expected=list(want),ok=ok,**extra)
def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--repo',type=Path,default=ROOT)
    p.add_argument('--only',nargs='+',choices=[r[0] for r in PAIRS])
    p.add_argument('--output',type=Path)
    p.add_argument('--logs',type=Path,help='本机原始复跑输出，公开前需另行检查')
    a=p.parse_args()
    if a.logs:a.logs.mkdir(exist_ok=True,parents=True)
    rows=[]
    for record in PAIRS:
        if a.only and record[0] not in a.only:continue
        for side in record[1:3]:
            v=execute(a.repo,record,side,a.logs)
            print(v['round'],side,'failed',v['failed'],'passed',v['passed'],'matches' if v['ok'] else 'DIFF',flush=True)
            rows.append(v)
            if a.output:a.output.write_bytes((json.dumps(rows,ensure_ascii=False,indent=2)+'\n').encode())
        for k in ['source_sha256','input_fingerprint','candidate_sha256','inputs_sha256']:
            if rows[-2].get(k)!=rows[-1].get(k):
                raise ValueError('试验前后输入不一致 '+k)
    if not all(v['ok'] for v in rows):sys.exit(1)
if __name__=='__main__': main()
