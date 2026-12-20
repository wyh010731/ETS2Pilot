/** Common validated binary primitives for Road/Prefab decoding. */
export const uid = (b, p) => b.readBigUInt64LE(p).toString(16).padStart(16, '0');
export function validItemHeader(b,p,end){
  if(p<20||p+57>end)return false;
  for(let i=0;i<5;i++){
    const min=b.readFloatLE(p+12+i*4),max=b.readFloatLE(p+32+i*4);
    if(!Number.isFinite(min)||!Number.isFinite(max)||min>max||Math.max(Math.abs(min),Math.abs(max))>1e7)return false;
  }
  return true;
}

export function readNode(b, p) {
  return { uid: uid(b, p), position: [8, 12, 16].map(o => b.readInt32LE(p + o) / 256),
    rotation: [20, 24, 28, 32].map(o => b.readFloatLE(p + o)),
    backward: uid(b, p + 36), forward: uid(b, p + 44), flags: b.readUInt32LE(p + 52) };
}

