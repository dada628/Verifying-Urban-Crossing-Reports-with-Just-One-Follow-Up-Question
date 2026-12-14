import os,sys,subprocess,json,zipfile,io,tempfile,ast,textwrap
from pathlib import Path
here=Path(__file__).resolve().parent
root=next((p for p in here.parents if (p/'.git').exists() and (p/'scripts/judge.py').exists()),None)
def dialogue(which,match):
 data=json.loads((here.parent/'协作记录'/(which+'.json')).read_text('utf8'))
 for m in data:
  for l in m['text'].splitlines():
   if match in l:
    print({'user':'参赛者 · 开发指令','final_answer':'助手 · 最终答复','commentary':'助手 · 进度原文'}[m['role']],m['utc'],'\n')
    print('\n'.join(textwrap.wrap(l.rstrip('\\'),width=56)))
    return
 raise ValueError(match)
def git(*cmd):
 if root is None:raise RuntimeError("请在含历史提交的原仓库内运行。脱机材料中可直接查看已保存的单元格输出。")
 return subprocess.check_output(['git',*cmd],cwd=root)
def test_source(name):
 s=git('show','f8b1f28:backend/tests/test_ranker.py').decode()
 node=next(x for x in ast.parse(s).body if getattr(x,'name',None)==name)
 print(ast.get_source_segment(s,node))
def changes(a,b):
 for path in ['backend/app/t02/validation.py','backend/app/ranker.py']:
  print('\n',path)
  for line in git('diff',a,b,'--',path).decode().splitlines():
   if line.startswith('+') and any(s in line for s in ['q_date','RESERVED_DIAGNOSTIC_ID','dict.fromkeys']):print(line)
def run_tests(rev,full=False):
 if not __debug__ or rev not in ('f8b1f28','d555b6c'):raise ValueError(rev)
 if root is None:raise RuntimeError('需要含两版提交的项目 Git 仓库')
 cmd=[str(root/'backend/.venv/Scripts/python.exe'),'-X','utf8','-m','pytest','-q','backend/tests/test_ranker.py','--tb=no']
 if not full:cmd+=['-k','reserved_diagnostic_id or repeated_action']
 with tempfile.TemporaryDirectory() as tmp:
  data=git('archive','--format=zip',rev,'--','backend','fixtures','scripts','rules')
  with zipfile.ZipFile(io.BytesIO(data)) as z:z.extractall(tmp)
  print(rev,'·', ' '.join(cmd[3:]),'\n')
  env={k:v for k,v in os.environ.items() if not k.upper().startswith(('OPENAI_','CROSSING_','PYTHON'))}
  r=subprocess.run(cmd,cwd=tmp,env=env,stdout=subprocess.PIPE,stderr=subprocess.STDOUT)
  txt=r.stdout.decode('utf8','replace')
  print('\n'.join(l for l in txt.splitlines() if l.startswith('FAILED') or 'passed' in l or 'failed' in l or 'ERROR' in l))
  assert r.returncode==int(rev=='f8b1f28')
  expected='2 failed' if rev=='f8b1f28' else '44 passed' if full else '2 passed'
  assert expected in txt, '结果数量有变，请查看本轮输出'
  logs=root/'artifacts'/'plan01-history'
  logs.mkdir(parents=True,exist_ok=True)
  with tempfile.NamedTemporaryFile(mode='w',encoding='utf8',prefix=rev+'-',suffix='.log',dir=logs,delete=False) as log:
   log.write(txt)

if __name__=='__main__':
 dialogue('R11','要求 Q2')
 dialogue('R11','定位候选能冒用')
 run_tests('f8b1f28')
 changes('f8b1f28','d555b6c')
 run_tests('d555b6c')
 dialogue('R12','第三类，Q2')
 run_tests('d555b6c',full=True)
