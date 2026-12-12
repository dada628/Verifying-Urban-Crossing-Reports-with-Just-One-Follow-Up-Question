"""Execute shipped TypeScript and independently measure every vertex using haversine."""
import json, math, subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
RULES=json.loads((ROOT/"rules/action_costs.json").read_bytes())
RUN="""
import {geometry,zone} from './frontend/app/geography.ts'
import {readFileSync} from 'node:fs'
const {pins,rules}=JSON.parse(readFileSync(0,'utf8'))
const get=(p,r=rules)=>geometry(p,r)
const sets=pins.map(p=>get(p))
const reverse=p=>({lat:p.lon,lon:p.lat})
let blocked=0
for(const run of [()=>get({lat:NaN,lon:12}),()=>get({lat:1,lon:190}),()=>get(reverse(pins[1])),
    ()=>get(pins[0],{...rules,actions:rules.actions.slice(1)}),
    ()=>get(pins[0],{...rules,actions:rules.actions.map(a=>a.id==='LN'?{...a,max_m:3}:a)})]){
  try{ run() }catch{ blocked++ }
}
console.log(JSON.stringify({sets,blocked,distances:[4.999,5,5.001,29.999,30,30.001].map(x=>zone(x,sets[0]))}))
"""

def distance(p,q):
    a,b=map(math.radians,(p["lat"],q[0]))
    h=math.sin((a-b)/2)**2+math.cos(a)*math.cos(b)*math.sin(math.radians(p["lon"]-q[1])/2)**2
    return 12742000*math.asin(math.sqrt(h))


def verify():
    pins=[dict(lat=51.4809798,lon=-0.1384786),dict(lat=31.23456,lon=121.45678),dict(lat=-67,lon=30)]
    raw=subprocess.check_output(["node","--experimental-strip-types","--input-type=module","-e",RUN],
          cwd=ROOT,input=json.dumps(dict(pins=pins,rules=RULES)).encode())
    data=json.loads(raw)
    assert data["blocked"]==5
    assert data["distances"]==["L0","L0","LN","LN","LN",None]
    for p,g in zip(pins,data["sets"],strict=True):
        assert g["center"]==[p["lat"],p["lon"]]
        for name,r in [("inner",5),("outer",30),("east",30),("eastPin",5),("quadrant",30)]:
            vertices=g[name]
            assert len(vertices)>=17
            error=max(abs(distance(p,q)-r) for q in vertices)
            assert error<0.001
            if name in ("east","eastPin","quadrant"):
                assert all(q[1]>=p["lon"]-1e-9 for q in vertices)
            if name=="quadrant":
                assert all(q[0]>=p["lat"]-1e-8 for q in vertices)
            print("PASS",p["lat"],name,len(vertices),"vertices max radial error (m)",format(error,".3g"))
    print("PASS substitutions rejected",data["blocked"],"boundary classes",data["distances"])


if __name__=="__main__":
    if not __debug__:
        raise SystemExit("assertions required")
    verify()
