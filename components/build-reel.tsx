"use client";

// A scripted, deterministic build animation of the example projects. It plays live at /reel and is recorded
// frame by frame (scripts/record-build-reel.mjs) into the looping landing-page video. Every pose is a pure
// function of the reel time, so a seek renders exactly the same frame as live playback.
//
// Each product is drawn like a sheet: the prompt as a drawing note, parts arriving in build order, then an
// exploded view with leader-line callouts and a title block that reports the compiled revision's own numbers.
import { Canvas, useThree } from "@react-three/fiber";
import { ContactShadows, useGLTF } from "@react-three/drei";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { Check } from "lucide-react";
import { DoubleSide, Mesh, PerspectiveCamera, Plane, Vector3 } from "three";
import { api, asset, type Detail, type Project } from "@/lib/api";
import { disposeFinish, finishFor, finishMaterial, projectUV, type Finish } from "@/lib/finish";
import { StudioEnvironment } from "@/components/studio";

type Vec3 = [number,number,number];
type Part = {id:string;name:string;color:string;finish:Finish;position:Vec3;rotation:Vec3;min:Vec3;max:Vec3;url:string;
  explode:Vec3};
type Step = {label:string;parts:string[];kind:"extrude"|"drop"|"screw"|"spin";start:number;length:number};
type Product = {key:string;title:string;prompt:string;parts:Part[];steps:Step[];center:Vec3;span:number;
  explodedCenter:Vec3;explodedSpan:number;size:Vec3;collisions:number;formats:string[];exploding:number;duration:number};

// Each entry names an example project and the order its parts are built in, by part ID prefix.
const SCRIPT=[
  {key:"drone",title:"Quadcopter",prompt:"A 220 mm quadcopter with carbon arms, a gimbal camera and a strapped battery",
    order:["bottom-plate","arm","standoff","board","motor","top-plate","screw","canopy","battery","strap","gimbal",
      "camera","lens","prop"]},
  {key:"sensor",title:"Environmental sensor",prompt:"A wall-mounted air quality sensor with a rechargeable battery",
    order:["base","board","sensor","battery","lid","screw"]},
  {key:"telescope",title:"Tabletop refractor",prompt:"An 80 mm refractor telescope on a tabletop tripod",
    order:["leg","head","tray","fork","tube","cradle","knobs","dew-shield","lens","focuser","finder","eyepiece"]},
  {key:"pi",title:"Raspberry Pi case",prompt:"A ventilated Raspberry Pi case with a removable lid",
    order:["base","board","lid","screw"]},
  {key:"organizer",title:"Desk organizer",prompt:"A desk tray with dividers for pens, cables and notes",order:["tray"]},
];
const TYPE=1.25, EXPLODE=1.1, HOLD=2.7, FADE=.35, W=1200, H=880, FOV=34;
const COLORS:Record<string,string>={base:"#44837e",lid:"#84c3ba"};

const clamp=(v:number)=>Math.max(0,Math.min(1,v));
const easeOut=(v:number)=>1-Math.pow(1-clamp(v),3);
const easeInOut=(v:number)=>{const x=clamp(v);return x<.5?4*x*x*x:1-Math.pow(-2*x+2,3)/2;};
const mix=(a:number,b:number,f:number)=>a+(b-a)*f;
const centerOf=(p:{min:Vec3;max:Vec3})=>[0,1,2].map(i=>(p.min[i]+p.max[i])/2) as Vec3;
const groupName=(name:string)=>name.replace(/\s*\d+$/,"").replace(/�/g,"-");

function bounds(parts:Part[],offset:(p:Part)=>Vec3) {
  const min=[0,1,2].map(i=>Math.min(...parts.map(p=>p.min[i]+offset(p)[i]))) as Vec3;
  const max=[0,1,2].map(i=>Math.max(...parts.map(p=>p.max[i]+offset(p)[i]))) as Vec3;
  return {min,max,center:[0,1,2].map(i=>(min[i]+max[i])/2) as Vec3,span:Math.max(...max.map((v,i)=>v-min[i]))};
}

function plan(key:string,title:string,prompt:string,order:string[],detail:Detail):Product {
  const revision=detail.revision!;
  const materials=new Map(revision.design.graph.components.map(c=>[c.id,c.material]));
  const parts:Part[]=revision.manifest.components.map(c=>({id:c.id,name:c.name,color:COLORS[c.id]||c.color,
    finish:finishFor(materials.get(c.id),c.name,c.id),position:c.position as Vec3,rotation:c.rotation as Vec3,
    url:asset(detail.id,revision.id,c.id,"glb"),explode:[0,0,0],
    min:(c.world_bounds?.[0]??c.position) as Vec3,max:(c.world_bounds?.[1]??c.position) as Vec3}));
  const whole=bounds(parts,()=>[0,0,0]);
  const height=whole.max[2]-whole.min[2];
  // Exploded view: layers move apart in proportion to their height, off-axis parts move outward, fasteners lift
  // clear of what they hold. Tall products spread less so the view stays on the sheet.
  const k=Math.min(.95,whole.span/Math.max(height,1)*.42);
  for(const part of parts){
    const [cx,cy,cz]=centerOf(part);
    const lift=part.id.startsWith("screw")||part.id.startsWith("prop")?whole.span*.08:0;
    part.explode=[cx*.22,cy*.22,(cz-whole.min[2])*k+lift];
  }
  const exploded=bounds(parts,p=>p.explode);
  // Parts numbered "motor-1", "motor-2"… are one step; screws and propellers spin into place.
  const steps:Step[]=[];
  let clock=TYPE;
  for(const prefix of order){
    const group=parts.filter(p=>p.id===prefix||p.id.startsWith(prefix+"-"));
    if(!group.length)continue;
    const first=!steps.length;
    const kind:Step["kind"]=first?"extrude":prefix==="screw"?"screw":prefix==="prop"?"spin":"drop";
    const length=first?(parts.length===1?2.7:1.5):group.length>1?.95:.62;
    const label=group.length>1?`${groupName(group[0].name)}s ×${group.length}`:group[0].name;
    steps.push({label:label.replace(/�/g,"-"),parts:group.map(p=>p.id),kind,start:clock,length});
    clock+=length+.1;
  }
  const evidence=(revision.manifest as {geometry_evidence?:{collisions?:unknown[]}}).geometry_evidence;
  return {key,title,prompt,parts,steps,center:whole.center,span:whole.span,
    explodedCenter:exploded.center,explodedSpan:exploded.span,
    size:[0,1,2].map(i=>Math.round(whole.max[i]-whole.min[i])) as Vec3,
    collisions:evidence?.collisions?.length??0,formats:revision.manifest.exports.map(f=>f.toUpperCase()),exploding:clock+.25,duration:clock+.25+EXPLODE+HOLD};
}

/** Camera position and target for a reel time, in the Y-up scene. Shared by the 3D view and the callouts. */
function cameraPose(product:Product,t:number) {
  const f=product.parts.length>1?easeInOut((t-product.exploding)/EXPLODE):0;
  const c=product.center.map((v,i)=>mix(v,product.explodedCenter[i],f)) as Vec3;
  const span=mix(product.span,product.explodedSpan,f);
  const angle=.62+t*.16, distance=span*2.05;
  // Aim a little left of the product so it sits right of centre, clear of the parts list.
  const right=new Vector3(Math.cos(angle),0,-Math.sin(angle));
  const target=new Vector3(c[0],c[2]+span*.02,-c[1]).addScaledVector(right,-span*.16);
  const position=new Vector3(target.x+Math.sin(angle)*distance,target.y+distance*.58,target.z+Math.cos(angle)*distance);
  return {position,target};
}

function PartMesh({part,step,t,span,apart}:{part:Part;step:Step;t:number;span:number;apart:number}) {
  const {scene}=useGLTF(part.url);
  const clip=useMemo(()=>new Plane(new Vector3(0,-1,0),0),[]);
  const {object,materials}=useMemo(()=>{
    const clone=scene.clone(true);
    const materials:ReturnType<typeof finishMaterial>[]=[];
    clone.traverse(o=>{
      if(!(o instanceof Mesh))return;
      projectUV(o.geometry);
      o.material=finishMaterial({finish:part.finish,color:part.color,clipping:step.kind==="extrude"?[clip]:[]});
      materials.push(o.material);
    });
    return {object:clone,materials};
  },[scene,part.color,part.finish,step.kind,clip]);
  useEffect(()=>()=>materials.forEach(disposeFinish),[materials]);
  const progress=(t-step.start)/step.length;
  if(progress<=0)return null;
  const [x,y,z]=part.position;
  let lift=0, spin=0, scale=1;
  if(step.kind==="extrude"){
    clip.constant=part.min[2]+(part.max[2]-part.min[2]+.5)*easeInOut(progress);
    if(progress>=1)clip.constant=1e6;
  } else {
    // Grouped parts arrive one after another.
    const index=step.parts.indexOf(part.id);
    const local=step.parts.length>1?clamp(progress*1.35-index*.1):clamp(progress);
    if(local<=0)return null;
    if(step.kind==="drop"){
      lift=span*.5*(1-easeOut(local));
      scale=.96+.04*easeOut(local);
    } else if(step.kind==="screw"){
      lift=14*(1-easeOut(local));
      spin=(1-easeOut(local))*Math.PI*4;
    } else {
      lift=span*.3*(1-easeOut(local));
      spin=(1-easeOut(local))*Math.PI*9;
    }
  }
  const [ex,ey,ez]=part.explode;
  return <group position={[x+ex*apart,y+ey*apart,z+lift+ez*apart]} rotation={[part.rotation[0]*Math.PI/180,
    part.rotation[1]*Math.PI/180,part.rotation[2]*Math.PI/180+spin,"ZYX"]} scale={scale}>
    <primitive object={object} scale={1000} rotation-x={Math.PI/2}/>
  </group>;
}

function Slice({part,step,t}:{part:Part;step:Step;t:number}) {
  const progress=(t-step.start)/step.length;
  if(step.kind!=="extrude"||progress<=0||progress>=1)return null;
  const height=part.min[2]+(part.max[2]-part.min[2])*easeInOut(progress);
  const w=part.max[0]-part.min[0]+6, d=part.max[1]-part.min[1]+6;
  return <group position={[(part.min[0]+part.max[0])/2,(part.min[1]+part.max[1])/2,height]}>
    <mesh><planeGeometry args={[w,d]}/><meshBasicMaterial color="#1f4fd1" transparent opacity={.18} side={DoubleSide} depthWrite={false}/></mesh>
  </group>;
}

function Rig({product,t}:{product:Product;t:number}) {
  const {camera,invalidate}=useThree();
  useEffect(()=>{
    const {position,target}=cameraPose(product,t);
    camera.position.copy(position);
    camera.lookAt(target);
    invalidate();
  },[camera,product,t,invalidate]);
  return null;
}

function Stage({product,t}:{product:Product;t:number}) {
  const apart=product.parts.length>1?easeInOut((t-product.exploding)/EXPLODE):0;
  return <>
    <Rig product={product} t={t}/>
    <ContactShadows frames={Infinity} position-y={-.3} scale={product.span*3.4} resolution={1024} blur={2.8}
      far={product.span*1.2} opacity={.42} color="#0e1a2b"/>
    <group rotation-x={-Math.PI/2}>
      {product.steps.flatMap(step=>step.parts.map(id=>{
        const part=product.parts.find(p=>p.id===id)!;
        return <group key={id}><PartMesh part={part} step={step} t={t} span={product.span} apart={apart}/>
          <Slice part={part} step={step} t={t}/></group>;
      }))}
    </group>
  </>;
}

/** Leader-line callouts for the exploded view, projected with the same camera pose as the 3D view. */
function Callouts({product,t}:{product:Product;t:number}) {
  const show=clamp((t-product.exploding-EXPLODE*.7)/.35);
  const labels=useMemo(()=>{
    if(product.parts.length<2)return [];
    const camera=new PerspectiveCamera(FOV,W/H,.5,20000);
    const {position,target}=cameraPose(product,product.exploding+EXPLODE+HOLD*.5);
    camera.position.copy(position);camera.lookAt(target);camera.updateMatrixWorld();
    const groups=product.steps.filter(step=>step.kind!=="screw");
    const pick=groups.length<=6?groups:Array.from({length:6},(_,i)=>groups[Math.round(i*(groups.length-1)/5)]);
    const anchors=pick.map(step=>{
      const item=product.steps.indexOf(step)+1;
      const part=product.parts.find(p=>p.id===step.parts[0])!;
      const c=centerOf(part).map((v,i)=>v+part.explode[i]);
      const v=new Vector3(c[0],c[2],-c[1]).project(camera);
      return {item,label:groupName(step.label.replace(/\s×\d+$/,"").replace(/s$/,"")),x:(v.x+1)/2*W,y:(1-v.y)/2*H};
    }).sort((a,b)=>a.y-b.y);
    // Stack balloons in a right-hand column at least 50 px apart, keeping their vertical order.
    let last=-Infinity;
    const placed=anchors.map(a=>{const y=Math.max(a.y,last+50,240);last=y;return {...a,ly:y};});
    // Then push back up from the bottom limit so the column never runs into the title block.
    let next=H-250+50;
    for(let i=placed.length-1;i>=0;i--){placed[i].ly=Math.min(placed[i].ly,next-50);next=placed[i].ly;}
    return placed;
  },[product]);
  if(!labels.length||show<=0)return null;
  // Balloons carry the parts-list item number, so the callouts and the list read as one drawing.
  const column=W-330;
  return <svg className="reel-callouts" viewBox={`0 0 ${W} ${H}`} style={{opacity:show}} aria-hidden="true">
    {labels.map(l=><g key={l.item}>
      <circle className="dot" cx={l.x} cy={l.y} r={3.5}/>
      <polyline points={`${l.x},${l.y} ${Math.max(l.x+24,column-56)},${l.ly} ${column-18},${l.ly}`}/>
      <circle className="balloon" cx={column} cy={l.ly} r={17}/>
      <text className="number" x={column} y={l.ly+7}>{l.item}</text>
      <text x={column+28} y={l.ly+7}>{l.label}</text>
    </g>)}
  </svg>;
}

/** Plan and elevation envelope with the compiled overall dimensions, drawn to one scale. */
function Envelope({product}:{product:Product}) {
  const [w,d,h]=product.size;
  const scale=96/Math.max(w,d,h);
  const pw=w*scale, pd=d*scale, ph=h*scale, base=128, ex=150;
  return <svg className="reel-envelope" viewBox="0 0 300 184" aria-hidden="true">
    <rect x={14} y={base-pd} width={pw} height={pd}/>
    <line x1={14} y1={base-pd-10} x2={14+pw} y2={base-pd-10}/>
    <line x1={14} y1={base-pd-15} x2={14} y2={base-pd-5}/><line x1={14+pw} y1={base-pd-15} x2={14+pw} y2={base-pd-5}/>
    <text x={14+pw/2} y={base-pd-16}>{w}</text>
    <rect x={ex} y={base-ph} width={pd} height={ph}/>
    <line x1={ex+pd+10} y1={base-ph} x2={ex+pd+10} y2={base}/>
    <line x1={ex+pd+5} y1={base-ph} x2={ex+pd+15} y2={base-ph}/><line x1={ex+pd+5} y1={base} x2={ex+pd+15} y2={base}/>
    <text x={ex+pd+18} y={base-ph/2+5} className="side">{h}</text>
    <line x1={ex} y1={base+9} x2={ex+pd} y2={base+9}/>
    <line x1={ex} y1={base+4} x2={ex} y2={base+14}/><line x1={ex+pd} y1={base+4} x2={ex+pd} y2={base+14}/>
    <text x={ex+pd/2} y={base+27}>{d}</text>
    <text className="label" x={14} y={178}>PLAN</text>
    <text className="label" x={ex} y={178}>SIDE · mm</text>
  </svg>;
}

function Preload({urls,onReady}:{urls:string[];onReady:()=>void}) {
  useGLTF(urls);
  useEffect(()=>{onReady();},[onReady]);
  return null;
}

declare global {
  interface Window {__reel?:{duration:number;seek:(t:number)=>Promise<void>}}
}

export default function BuildReel({capture=false}:{capture?:boolean}) {
  const [products,setProducts]=useState<Product[]>([]);
  const [ready,setReady]=useState(false);
  const [time,setTime]=useState(0);
  const [seeks,setSeeks]=useState(0);
  const [error,setError]=useState("");
  const settle=useRef<(()=>void)|null>(null);
  useEffect(()=>{
    let alive=true;
    api<Project[]>("/projects").then(async list=>{
      const built=await Promise.all(SCRIPT.map(async item=>{
        const project=list.find(p=>p.example===item.key);
        if(!project)throw new Error(`Example ${item.key} is not seeded.`);
        return plan(item.key,item.title,item.prompt,item.order,await api<Detail>(`/projects/${project.id}`));
      }));
      if(alive)setProducts(built);
    }).catch(e=>{if(alive)setError((e as Error).message);});
    return ()=>{alive=false;};
  },[]);
  const total=products.reduce((sum,p)=>sum+p.duration,0);
  useEffect(()=>{
    if(!ready||!total)return;
    if(capture){
      window.__reel={duration:total,seek:t=>new Promise(resolve=>{settle.current=resolve;setTime(t);setSeeks(n=>n+1);})};
      return;
    }
    let frame=0;const start=performance.now();
    const tick=()=>{setTime(((performance.now()-start)/1000)%total);frame=requestAnimationFrame(tick);};
    frame=requestAnimationFrame(tick);
    return ()=>cancelAnimationFrame(frame);
  },[ready,total,capture]);
  useEffect(()=>{
    if(!settle.current)return;
    const done=settle.current;settle.current=null;
    // Three frames: React commits, the canvas renders, the contact shadow and environment catch up.
    requestAnimationFrame(()=>requestAnimationFrame(()=>requestAnimationFrame(()=>done())));
  },[time,seeks]);
  let offset=0, index=0;
  while(index<products.length-1&&time>=offset+products[index].duration){offset+=products[index].duration;index++;}
  const product=products[index];
  const t=time-offset;
  const fade=product?Math.min(clamp(t/FADE),clamp((product.duration-t)/FADE)):0;
  const typed=product?product.prompt.slice(0,Math.round(product.prompt.length*clamp((t-.1)/(TYPE-.35)))):"";
  const done=product?product.steps.filter(s=>t>=s.start+s.length).length:0;
  const checked=product&&t>=product.exploding+EXPLODE*.6;
  // The parts list shows a window of five rows that follows the build.
  const first=product?Math.max(0,Math.min(done-2,product.steps.length-5)):0;
  return <div className="reel-root" data-ready={ready&&products.length>0}>
    {error&&<p className="reel-error">{error}</p>}
    {products.length>0&&<Canvas className="reel-canvas" frameloop="demand" dpr={capture?1:[1,1.6]}
      gl={{antialias:true,alpha:true,localClippingEnabled:true,preserveDrawingBuffer:capture}}
      camera={{fov:FOV,near:.5,far:20000}}>
      <StudioEnvironment intensity={1.15}/>
      <hemisphereLight args={["#f6f8fa","#8a96a3",.7]}/>
      <directionalLight position={[-95,180,125]} intensity={2.2} color="#fff8f0"/>
      <directionalLight position={[135,35,-70]} intensity={1} color="#dfe9ff"/>
      <Suspense fallback={null}>
        <Preload urls={products.flatMap(p=>p.parts.map(part=>part.url))} onReady={()=>setReady(true)}/>
        {ready&&product&&<Stage key={product.key} product={product} t={t}/>}
      </Suspense>
    </Canvas>}
    {product&&<div className="reel-curtain" style={{opacity:1-fade}}/>}
    {product&&<div className="reel-overlay" style={{opacity:fade}}>
      <h2 className="reel-head">{product.title}</h2>
      <div className="reel-note"><b>Note</b><p>{typed}<i className="reel-caret" data-on={t<TYPE+.3}/></p></div>
      <Envelope product={product}/>
      <Callouts product={product} t={t}/>
      <table className="reel-parts">
        <thead><tr><th>Item</th><th>Part</th></tr></thead>
        <tbody>{product.steps.slice(first,first+5).map((step,i)=>{
          const n=first+i, state=n<done?"done":t>=step.start?"active":"waiting";
          return <tr key={step.label} data-state={state}><td>{String(n+1).padStart(2,"0")}</td>
            <td>{step.label}{state==="done"&&<Check size={18}/>}</td></tr>;
        })}</tbody>
      </table>
      <dl className="reel-title-block" data-on={!!checked}>
        <div><dt>Sheet</dt><dd>{index+1} of {products.length}</dd></div>
        <div><dt>Parts</dt><dd>{product.parts.length}</dd></div>
        <div><dt>Collisions</dt><dd>{product.collisions}</dd></div>
        <div className="wide"><dt>Formats</dt><dd>{product.formats.filter(f=>f!=="GLB").slice(0,4).join(" · ")}</dd></div>
        <div><dt>Units</dt><dd>mm</dd></div>
      </dl>
    </div>}
  </div>;
}
