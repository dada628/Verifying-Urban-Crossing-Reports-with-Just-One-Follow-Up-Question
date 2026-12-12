/** Spherical direct geodesic. Lat/lon throughout, bearings clockwise from north. */
export type Point=[number,number];
export type Coordinates={lat:number;lon:number};
type Rules={actions:readonly {id:string;max_m?:number}[]};
const rad=Math.PI/180;
const radius=6371000;

export function validPin(p:Coordinates){
  return Number.isFinite(p?.lat)&&Number.isFinite(p?.lon)&&Math.abs(p.lat)<85&&Math.abs(p.lon)<=180;
}

export function geometry(pin:Coordinates,rules:Rules){
  const limit=(id:string)=>{
    const rows=rules.actions.filter(a=>a.id===id);
    const value=rows[0]?.max_m;
    if(rows.length!==1||!value||!Number.isFinite(value)||value<=0)throw Error("INVALID_RADIUS");
    return value;
  };
  const near=limit("L0"),far=limit("LN");
  if(!validPin(pin)||near>=far)throw Error("INVALID_GEOMETRY");
  const {lat,lon}=pin,center:Point=[lat,lon];
  function arc(metres:number,end=360){
    const a=lat*rad,d=metres/radius;
    return Array.from({length:end/3+1},(_,i):Point=>{
      const b=rad*i*3;
      const phi=Math.asin(Math.sin(a)*Math.cos(d)+Math.cos(a)*Math.sin(d)*Math.cos(b));
      const dl=Math.atan2(Math.sin(b)*Math.sin(d)*Math.cos(a),Math.cos(d)-Math.sin(a)*Math.sin(phi));
      return [phi/rad,lon+dl/rad];
    });
  }
  const inner=arc(near),outer=arc(far);
  return {center,near,far,inner,outer,east:arc(far,180),eastPin:arc(near,180),quadrant:arc(far,90),
    eastRing:arc(far,180).concat(arc(near,180).reverse()),
    focus:arc(far,90).concat(arc(near,90).reverse()),aim:arc(far*.55,45).at(-1)!};
}

export type Area=ReturnType<typeof geometry>;
export const zone=(distance:number,g:Area)=>
  distance>=0&&distance<=g.far ? distance<=g.near?"L0":"LN" : null;

// Tangent-plane metres for the local SVG. The small viewport never uses latitude degrees as metres.
export function local(g:Area,p:Point):Point {
  return [(p[1]-g.center[1])*rad*radius*Math.cos(g.center[0]*rad),(g.center[0]-p[0])*rad*radius];
}
