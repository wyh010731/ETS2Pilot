/** Strict sequential reader for map-format 907 item boundaries.
 * Binary field layouts cross-checked against map-docs and truckermudgeon/maps.
 * Unknown types, invalid counts, truncated records and trailing bytes fail closed.
 */
export class Cursor {
  constructor(buffer){this.b=buffer;this.p=0;}
  need(n){if(!Number.isSafeInteger(n)||n<0||this.p+n>this.b.length)throw new Error(`Out of bounds at ${this.p}, requested ${n}`);}
  skip(n){this.need(n);this.p+=n;}
  u8(){this.need(1);return this.b.readUInt8(this.p++);}
  u16(){this.need(2);const n=this.b.readUInt16LE(this.p);this.p+=2;return n;}
  u32(){this.need(4);const n=this.b.readUInt32LE(this.p);this.p+=4;return n;}
  i32(){this.need(4);const n=this.b.readInt32LE(this.p);this.p+=4;return n;}
  u64(){this.need(8);const n=this.b.readBigUInt64LE(this.p);this.p+=8;return n;}
  count(){const n=this.u32();if(n>10000000)throw new Error(`Unreasonable count ${n} at ${this.p-4}`);return n;}
  array(size){const n=this.count();this.skip(n*size);return n;}
  string(){const n=this.u64();if(n>10000000n)throw new Error('String exceeds safety limit');const length=Number(n);this.need(length);const s=this.b.toString('utf8',this.p,this.p+length);this.p+=length;return s;}
  repeat(fn){const n=this.count();for(let i=0;i<n;i++)fn();return n;}
}

export const itemNames={1:'Terrain',2:'Building',3:'Road',4:'Prefab',5:'Model',6:'Company',7:'Service',8:'CutPlane',9:'Mover',
  11:'EnvironmentArea',12:'City',13:'Hinge',18:'MapOverlay',19:'Ferry',21:'Sound',22:'Garage',23:'CameraPoint',
  34:'Trigger',35:'FuelPump',36:'Sign',37:'BusStop',38:'TrafficArea',39:'BezierPatch',40:'Compound',41:'Trajectory',
  42:'MapArea',43:'FarModel',44:'Curve',45:'CameraPath',46:'Cutscene',47:'Hookup',48:'VisibilityArea',49:'Gate'};

function quad(c){
  c.skip(c.u16()*10);c.skip(c.u16()*4);c.skip(4);c.array(4);c.array(16);c.array(16);
}
function sign(c){
  c.skip(32);c.skip(c.u8()*24);
  if(c.string()==='')return;
  c.repeat(()=>{c.skip(8);const f=c.u8();if(f&1)c.skip(2);if(f&2)c.skip(8);});
  c.repeat(()=>{c.skip(12);c.repeat(()=>{const type=c.u16();c.skip(4);
    if(type===1)c.skip(1);else if(type>=2&&type<=4)c.skip(4);else if(type===5)c.string();else if(type===6)c.skip(8);else throw new Error(`Unknown sign attribute ${type}`);
  });});
}
function item(c,records,depth=0){
  if(depth>16)throw new Error('Compound nesting exceeds limit');
  const offset=c.p,type=c.u32(),id=c.u64().toString(16).padStart(16,'0');c.skip(45);
  const record={type,name:itemNames[type],uid:id,offset,depth};records.push(record);
  switch(type){
    case 1:
      c.skip(82);c.skip(2*(2+24+3*16+4));c.array(20);quad(c);quad(c);c.skip(32);break;
    case 2:c.skip(44);c.array(4);break;
    case 3:c.skip(212);break;
    case 4:{c.skip(16);c.array(8);const n=c.array(8);c.array(8);c.skip(10+n*12+8);break;}
    case 5:c.skip(24);c.array(8);c.skip(36);break;
    case 6:c.skip(32);c.array(12);break;
    case 7:case 35:c.skip(16);c.array(8);break;
    case 8:c.array(8);break;
    case 9:c.array(8);c.skip(40);c.array(4);c.array(8);break;
    case 11:c.skip(36);break;
    case 12:c.skip(24);break;
    case 13:c.skip(32);break;
    case 18:c.skip(16);break;
    case 19:c.skip(36);break;
    case 22:c.skip(28);c.array(8);break;
    case 23:c.array(8);c.skip(8);break;
    case 34:{
      c.array(8);const n=c.array(8);
      c.repeat(()=>{c.skip(8);const override=c.i32();if(override>=0){c.skip(override*4);c.repeat(()=>c.string());c.array(8);c.skip(8);}});
      if(n===1)c.skip(4);break;
    }
    case 36:sign(c);break;
    case 37:c.skip(24);break;
    case 38:c.array(8);c.array(8);c.skip(12);break;
    case 39:c.skip(16*12+4+8+4+3*11);c.array(20);quad(c);break;
    case 40:c.skip(8);c.repeat(()=>item(c,records,depth+1));c.array(56);break;
    case 41:c.array(8);c.skip(8);c.array(28);c.array(16);c.array(8);break;
    case 42:c.array(8);c.skip(4);break;
    case 43:c.skip(8);c.array(20);c.array(8);c.array(8);break;
    case 44:{c.skip(36);let mask=c.u32();while(mask){c.skip(76);c.array(4);c.skip(20);mask=(mask&(mask-1))>>>0;}break;}
    case 45:c.array(8);c.array(8);c.array(8);c.array(8);c.array(40);c.skip(4);break;
    case 46:c.array(8);c.skip(8);c.repeat(()=>{c.array(4);c.repeat(()=>c.string());c.array(8);c.skip(8);});break;
    case 47:c.string();c.skip(8);break;
    case 48:c.skip(16);c.array(8);break;
    case 49:c.skip(8);c.array(8);for(let i=0;i<2;i++){c.string();c.skip(4);}break;
    default:throw new Error(`Unsupported item type ${type} at ${offset}`);
  }
  record.byteLength=c.p-offset;
}

export function parseSector(buffer){
  const c=new Cursor(buffer),version=c.u32(),game=c.u64(),gameVersion=c.u32();
  if(version!==907||game!==0x750461n||gameVersion!==3)throw new Error('Requires euro2 map format 907/3');
  const records=[],itemCount=c.count();
  for(let i=0;i<itemCount;i++){
    try{item(c,records);}catch(e){throw new Error(`Item ${i}/${itemCount}: ${e.message}; context ${JSON.stringify(records.slice(-2))}`);}
  }
  const nodeTableOffset=c.p,nodeCount=c.count(),nodesOffset=c.p;c.skip(nodeCount*56);
  const visibilityCount=c.array(8);
  if(c.p!==buffer.length)throw new Error(`Trailing bytes: ${buffer.length-c.p}`);
  return {version,itemCount,records,nodeTableOffset,nodeCount,nodesOffset,visibilityCount,consumed:c.p};
}
