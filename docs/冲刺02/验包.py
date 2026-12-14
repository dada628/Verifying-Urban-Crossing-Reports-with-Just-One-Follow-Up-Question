"""独立比较本地候选包与两代源文件。对替回旧稿和意外多装一份 PDF 作内存反例。"""
from hashlib import sha256
from pathlib import Path
from zipfile import ZipFile
import io
import re
import sys
from 打包 import check_files, report, old

if not __debug__:
    raise RuntimeError("请启用断言")


def load(path):
    with ZipFile(path) as z:
        assert z.testzip() is None and len(set(z.namelist()))==len(z.namelist())
        return {n:z.read(n) for n in z.namelist()}


def main(new, original):
    assert sha256(original.read_bytes()).hexdigest()=='11078954b882af5a6eff3450e6bed94afd595b92153ca8ff9376312f626715d8'
    prev, files=load(original),load(new)
    check_files(files)
    hashes={row[66:]:row[:64] for row in files['SHA256SUMS.txt'].decode('utf8').splitlines()}
    assert hashes=={k:sha256(v).hexdigest() for k,v in files.items() if k!='SHA256SUMS.txt'}
    assert {n for n in files.keys() & prev.keys() if prev[n]!=files[n]}=={
        'README.md','SHA256SUMS.txt','打开这里.html','技术报告.docx','技术报告.pdf'}
    assert {n for n in prev if n.startswith(('视频/','复算/','复演/','协作记录/'))}<=files.keys()
    assert files['离线复演.zip']==prev['离线复演.zip']
    assert files['视频/只补问一句-演示.mp4']==(old/'视频/只补问一句-演示.mp4').read_bytes()
    pattern=re.compile(rb'(?i)(?:[cd]:[\\/]+(?:users|wechat)|wxid_[a-z0-9_]+|sk-[a-z0-9_-]{18,}|Bearer [a-z0-9._-]{18,})')
    nested = load(io.BytesIO(files['离线复演.zip']))
    for name,body in list(nested.items())+list(files.items()):
        assert not name.endswith(('.env','.sqlite','.sqlite3','.db','.key','.pem'))
        if name.endswith(('.md','.srt','.log','.html','.py','.json','.ipynb','.txt','.example','.ts','.tsx')):
            assert not pattern.search(body), name
    print("PASS",len(files),"files,",len(hashes),"digests,",len(nested),"runtime entries, path/key pattern checks")
    for ext in ('pdf','docx'):
        key='技术报告.'+ext
        assert files[key]==(report/('只补问一句-技术报告-冲刺02.'+ext)).read_bytes()
        assert prev[key]==(report/('只补问一句-技术报告-冲刺01.'+ext)).read_bytes()
        try:
            check_files({**files,key:prev[key]})
        except ValueError as e:
            assert key in str(e)
            print('PASS reject old',ext)
        else:
            raise AssertionError(key)
    try:
        check_files({**files,'旧稿.pdf':prev['技术报告.pdf']})
    except AssertionError:
        print("PASS reject second PDF")
    else:
        raise AssertionError("second PDF accepted")
    print('PASS old package unchanged, archive',sha256(new.read_bytes()).hexdigest())


if __name__=='__main__':
    main(Path(sys.argv[1]),Path(sys.argv[2]))
