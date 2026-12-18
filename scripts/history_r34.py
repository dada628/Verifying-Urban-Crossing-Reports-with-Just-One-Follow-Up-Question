"""Run original browser suites serially. R18 uses its pre-existing local audit database."""
from pathlib import Path
import subprocess
import sys

from r20 import services


def run(out, number, name, *options):
    arg = '--shots' if number <= 16 else '--out'
    with (out/f'{number}.log').open('w',encoding='utf8') as log:
        result = subprocess.run([sys.executable,'-X','utf8','scripts/'+name+'.py',arg,
                                 str(out/str(number)),*options], stdout=log,stderr=subprocess.STDOUT)
    print(number,result.returncode,flush=True)
    return result.returncode


if __name__ == "__main__":
    output = Path(sys.argv[1])
    output.mkdir(parents=True,exist_ok=False)
    selected = set(map(int,sys.argv[2:])) or {*range(4,17),18,19,25,28}
    codes = []
    if min(selected)<17:
        with services("offline"):
            for i in sorted(selected):
                if i in range(4,17):
                    codes.append(run(output,i,"browser_m1" if i==4 else f"browser_r{i:02}"))
    for number,name,flags in [(28,"verify_r28",["--history"]),(25,"browser_r25",["--prior"]),
                              (18,"verify_r18",[]),(19,"verify_r19",["--reuse-build","--ui-only"])]:
        if number in selected:
            codes.append(run(output,number,name,*flags))
    raise SystemExit(int(not codes or any(codes)))
