// Physically based surface finishes for rendered parts. Each manufacturing material gets the look it has in
// hand: satin or glossy plastic, grainy sintered nylon, brushed aluminium, polished steel, solder-masked boards
// and clear glass. Textures are generated procedurally at load time, so no image assets ship with the app.
// These finishes are a visual approximation for previews. They do not change geometry or engineering data.
import { BufferAttribute, BufferGeometry, CanvasTexture, Color, DoubleSide, MeshPhysicalMaterial, RepeatWrapping,
  SRGBColorSpace, type Plane, type Texture } from "three";

export type Finish = "carbon"|"satin"|"gloss"|"matte"|"sintered"|"rubber"|"resin"|"glass"|"brushed"|"polished"|"pcb"|"wrap";

const textures=new Map<string,Texture>();

function canvasTexture(key:string,size:number,draw:(c:CanvasRenderingContext2D,size:number)=>void,color=false) {
  const cached=textures.get(key);
  if(cached)return cached;
  const canvas=document.createElement("canvas");
  canvas.width=canvas.height=size;
  draw(canvas.getContext("2d")!,size);
  const texture=new CanvasTexture(canvas);
  texture.wrapS=texture.wrapT=RepeatWrapping;
  texture.anisotropy=4;
  if(color)texture.colorSpace=SRGBColorSpace;
  textures.set(key,texture);
  return texture;
}

// A seeded generator keeps every texture identical between page loads and recorded frames.
function random(seed:number){return()=>{seed=(seed*16807)%2147483647;return(seed-1)/2147483646;};}

const grain=(key:string,strength:number,speck:number)=>canvasTexture(key,256,(c,s)=>{
  const image=c.createImageData(s,s), next=random(key.length*7919+speck);
  for(let i=0;i<s*s;i++){
    const v=128+(next()-.5)*strength*255+(next()<speck?(next()-.5)*160:0);
    image.data.set([v,v,v,255],i*4);
  }
  c.putImageData(image,0,0);
});

// Printed layer lines: rounded ridges, one per layer, with a slight extrusion wobble. On vertical walls they
// run horizontally like a real FDM print; on flat tops the same pattern reads as the top-skin raster.
const layers=()=>canvasTexture("layers",256,(c,s)=>{
  const image=c.createImageData(s,s), next=random(11), count=8, wobble=Array.from({length:count},()=>next()*.25);
  for(let y=0;y<s;y++){
    const phase=(y/s)*count, row=Math.floor(phase), f=phase-row;
    for(let x=0;x<s;x++){
      const ridge=Math.sin(Math.PI*f)**.6, jitter=(next()-.5)*.12;
      const v=Math.round(255*Math.max(0,Math.min(1,.18+.78*ridge-wobble[row]*.4+jitter)));
      image.data.set([v,v,v,255],(y*s+x)*4);
    }
  }
  c.putImageData(image,0,0);
});

// A 2x2 twill weave: tows cross over two and under two, stepping one tow per row. Each tow is shaded across its
// width so the weave catches light like real carbon under clear resin. Drawn light so the part colour tints it.
const twill=()=>canvasTexture("twill",256,(c,s)=>{
  const tows=8, w=s/tows;
  for(let row=0;row<tows;row++)for(let col=0;col<tows;col++){
    const warp=((col+row)%4)<2;
    const shade=c.createLinearGradient(col*w,row*w,warp?col*w+w:col*w,warp?row*w:row*w+w);
    const [a,b]=warp?["#9aa0a6","#f2f4f6"]:["#c9ced2","#6f757b"];
    shade.addColorStop(0,a);shade.addColorStop(.5,b);shade.addColorStop(1,a);
    c.fillStyle=shade;c.fillRect(col*w,row*w,w,w);
    c.strokeStyle="rgba(0,0,0,.25)";c.lineWidth=1;c.strokeRect(col*w+.5,row*w+.5,w-1,w-1);
  }
},true);

// Long, fine streaks in one direction, like a part finished on a belt sander.
const brushed=()=>canvasTexture("brushed",512,(c,s)=>{
  c.fillStyle="#8a8a8a";c.fillRect(0,0,s,s);
  const next=random(41);
  for(let i=0;i<2600;i++){
    const y=next()*s, v=Math.round(90+next()*110);
    c.strokeStyle=`rgba(${v},${v},${v},${.18+next()*.3})`;
    c.lineWidth=.6+next()*1.1;
    c.beginPath();c.moveTo(next()*s-s*.5,y);c.lineTo(next()*s+s*.5,y+(next()-.5)*2);c.stroke();
  }
});

// Copper traces, vias and pads under a green solder mask, drawn light so the part colour shows through.
const circuit=()=>canvasTexture("circuit",512,(c,s)=>{
  c.fillStyle="#ffffff";c.fillRect(0,0,s,s);
  const next=random(97);
  c.lineCap="round";
  for(let i=0;i<70;i++){
    let x=Math.round(next()*16)*32, y=Math.round(next()*16)*32;
    c.strokeStyle=next()<.5?"#cfe3d5":"#b9d6c3";c.lineWidth=next()<.3?7:3;
    c.beginPath();c.moveTo(x,y);
    for(let j=0;j<3;j++){
      const step=(1+Math.floor(next()*4))*32;
      if(next()<.5)x+=next()<.5?step:-step;else y+=next()<.5?step:-step;
      if(next()<.35){x+=16;y+=16;}
      c.lineTo(x,y);
    }
    c.stroke();
    c.fillStyle="#e9d9a8";c.beginPath();c.arc(x,y,5.5,0,Math.PI*2);c.fill();
  }
  for(let i=0;i<14;i++){
    c.fillStyle="#efe2b4";
    const x=next()*s, y=next()*s;
    for(let k=0;k<6;k++)c.fillRect(x+k*11,y,6,12);
  }
},true);

/** Repeat every texture over this many millimetres of surface. */
// Printed finishes tile the layer pattern at 0.5 mm per layer (8 layers per 4 mm tile), a common print height.
const TILE:Partial<Record<Finish,number>>={carbon:12,brushed:40,pcb:45,sintered:10,satin:4,gloss:4,matte:4,rubber:18,wrap:40};

export function finishFor(material:string|undefined,name="",id=""):Finish {
  const label=`${name} ${id}`.toLowerCase();
  if(/\blens|glass|window|visor\b/.test(label))return "glass";
  if(/^screw|\bscrew\b|\bbolt\b|\bnut\b/.test(label))return "polished";
  switch(material){
    case "Aluminum": return "brushed";
    case "Carbon Fiber": return "carbon";
    case "Stainless Steel": return "polished";
    case "PCB": return "pcb";
    case "PA12": return "sintered";
    case "TPU": return "rubber";
    case "Resin": return "resin";
    case "PETG": return "gloss";
    case "ABS": return "matte";
    case "Hardware": return "wrap";
    default: return "satin";
  }
}

/** Box-projected texture coordinates in millimetres, added once per geometry so tiled textures have scale. */
const projected=new WeakSet<BufferGeometry>();

export function projectUV(geometry:BufferGeometry,unitsPerMm=.001) {
  if(projected.has(geometry))return;
  projected.add(geometry);
  const position=geometry.getAttribute("position"), normal=geometry.getAttribute("normal");
  if(!position)return;
  const uv=new Float32Array(position.count*2);
  for(let i=0;i<position.count;i++){
    const x=position.getX(i)/unitsPerMm, y=position.getY(i)/unitsPerMm, z=position.getZ(i)/unitsPerMm;
    const nx=Math.abs(normal?.getX(i)??0), ny=Math.abs(normal?.getY(i)??1), nz=Math.abs(normal?.getZ(i)??0);
    const [u,v]=nx>=ny&&nx>=nz?[z,y]:ny>=nz?[x,z]:[x,y];
    uv[i*2]=u;uv[i*2+1]=v;
  }
  geometry.setAttribute("uv",new BufferAttribute(uv,2));
}

// One tiled copy per finish is shared by every material using it, so each texture uploads to the GPU once.
const tiles=new Map<string,Texture>();
function tiled(texture:Texture,finish:Finish){
  const key=`${finish}:${texture.uuid}`;
  const cached=tiles.get(key);
  if(cached)return cached;
  const copy=texture.clone();
  const tile=TILE[finish]??30;
  copy.repeat.set(1/tile,1/tile);
  copy.needsUpdate=true;
  tiles.set(key,copy);
  return copy;
}

export type FinishOptions={finish:Finish;color:string;clipping?:Plane[];emissive?:number;wireframe?:boolean};

/** A physically based material for one finish. The caller owns and disposes it. */
export function finishMaterial({finish,color,clipping=[],emissive=0,wireframe=false}:FinishOptions) {
  const base=new Color(color);
  const material=new MeshPhysicalMaterial({color:base,roughness:.5,metalness:0,clippingPlanes:clipping,
    clipShadows:true,side:DoubleSide,wireframe,envMapIntensity:1,
    ...(emissive?{emissive:base,emissiveIntensity:emissive}:{})});
  switch(finish){
    case "carbon":
      Object.assign(material,{roughness:.38,metalness:.15,clearcoat:1,clearcoatRoughness:.08});
      material.map=tiled(twill(),finish);material.bumpMap=material.map;material.bumpScale=.8;break;
    case "satin":
      Object.assign(material,{roughness:.48,clearcoat:.2,clearcoatRoughness:.45});
      material.bumpMap=tiled(layers(),finish);material.bumpScale=2.2;break;
    case "gloss":
      Object.assign(material,{roughness:.2,clearcoat:.8,clearcoatRoughness:.14,sheen:.2});
      material.bumpMap=tiled(layers(),finish);material.bumpScale=1.6;break;
    case "matte":
      Object.assign(material,{roughness:.66});
      material.bumpMap=tiled(layers(),finish);material.bumpScale=2.4;break;
    case "sintered":
      Object.assign(material,{roughness:.88});
      material.bumpMap=tiled(grain("sintered",.7,.06),finish);material.bumpScale=3;
      material.roughnessMap=material.bumpMap;break;
    case "rubber":
      Object.assign(material,{roughness:.78,sheen:.6,sheenRoughness:.6,sheenColor:new Color("#ffffff")});break;
    case "resin":
      Object.assign(material,{roughness:.12,clearcoat:1,clearcoatRoughness:.05});break;
    case "glass":
      Object.assign(material,{roughness:.04,metalness:0,transmission:1,thickness:3,ior:1.52,clearcoat:1,
        attenuationColor:base,attenuationDistance:18,envMapIntensity:1.6});
      material.color=new Color("#ffffff");break;
    case "brushed":
      Object.assign(material,{metalness:1,roughness:.34,envMapIntensity:1.25,clearcoat:.35,clearcoatRoughness:.2});
      material.roughnessMap=tiled(brushed(),finish);
      material.bumpMap=material.roughnessMap;material.bumpScale=.6;break;
    case "polished":
      Object.assign(material,{metalness:1,roughness:.16,envMapIntensity:1.4});
      material.color=base.clone().lerp(new Color("#d7dade"),.75);break;
    case "pcb":
      Object.assign(material,{roughness:.3,clearcoat:.8,clearcoatRoughness:.18});
      material.map=tiled(circuit(),finish);break;
    case "wrap":
      Object.assign(material,{roughness:.32,clearcoat:.6,clearcoatRoughness:.25});break;
  }
  return material;
}

/** Dispose a finish material. Its textures are shared across materials and stay cached. */
export function disposeFinish(material:MeshPhysicalMaterial){
  material.dispose();
}
