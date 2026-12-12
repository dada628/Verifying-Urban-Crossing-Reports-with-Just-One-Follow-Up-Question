export function canonical(x:unknown):string {
  if (Array.isArray(x)) return "["+x.map(canonical).join(",")+"]";
  if (x && typeof x==="object") return "{"+Object.entries(x).sort(([a],[b])=>a<b?-1:1)
    .map(([k,v])=>JSON.stringify(k)+":"+canonical(v)).join(",")+"}";
  return JSON.stringify(x);
}
export async function digest(value:unknown) {
  const bytes=new TextEncoder().encode(canonical(value));
  return "sha256:"+Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes)))
    .map(b=>b.toString(16).padStart(2,"0")).join("");
}
