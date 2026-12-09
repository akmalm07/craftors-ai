"use client";

// A scripted, deterministic build animation of the example projects. It plays live at /reel and is recorded
// frame by frame (scripts/record-build-reel.mjs) into the looping landing-page video. Every pose is a pure
// function of the reel time, so a seek renders exactly the same frame as live playback.
import { Canvas, useThree } from "@react-three/fiber";
import { useGLTF } from "@react-three/drei";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { Check, Sparkles } from "lucide-react";
import { Color, DoubleSide, Mesh, MeshStandardMaterial, Plane, Vector3 } from "three";
import { api, asset, type Detail, type Project } from "@/lib/api";

type Part = {id:string;name:string;color:string;position:[number,number,number];rotation:[number,number,number];
  min:[number,number,number];max:[number,number,number];url:string};
type Step = {label:string;parts:string[];kind:"extrude"|"drop"|"screw";start:number;length:number};
type Product = {key:string;title:string;prompt:string;parts:Part[];steps:Step[];
  center:Vector3;span:number;duration:number};

const SCRIPT=[
  {key:"sensor",title:"Environmental sensor",prompt:"A wall-mounted air quality sensor with a rechargeable battery"},
  {key:"stand",title:"Phone stand",prompt:"A phone stand that holds my phone at 70°"},
  {key:"pi",title:"Raspberry Pi case",prompt:"A ventilated Raspberry Pi case with a removable lid"},
  {key:"organizer",title:"Desk organizer",prompt:"A desk tray with dividers for pens, cables and notes"},
];
const TYPE=1.25, VERIFY=1.7, FADE=.35;
const ORDER=["base","stand","tray","board","sensor","battery","lid","screw"];
const COLORS:Record<string,string>={base:"#44837e",lid:"#84c3ba"};

const clamp=(v:number)=>Math.max(0,Math.min(1,v));
const easeOut=(v:number)=>1-Math.pow(1-clamp(v),3);
const easeInOut=(v:number)=>{const x=clamp(v);return x<.5?4*x*x*x:1-Math.pow(-2*x+2,3)/2;};

function plan(key:string,title:string,prompt:string,detail:Detail):Product {
  const revision=detail.revision!;
  const parts:Part[]=revision.manifest.components.map(c=>({id:c.id,name:c.name,color:COLORS[c.id]||c.color,
    position:c.position,rotation:c.rotation,url:asset(detail.id,revision.id,c.id,"glb"),
    min:(c.world_bounds?.[0]??c.position) as Part["min"],max:(c.world_bounds?.[1]??c.position) as Part["max"]}));
  const rank=(p:Part)=>{const i=ORDER.findIndex(prefix=>p.id.startsWith(prefix));return i<0?ORDER.length:i;};
  const sorted=[...parts].sort((a,b)=>rank(a)-rank(b));
  const steps:Step[]=[];
  let clock=TYPE;
  const screws=sorted.filter(p=>p.id.startsWith("screw"));
  for(const part of sorted.filter(p=>!p.id.startsWith("screw"))){
    const first=!steps.length;
    const length=first?(parts.length===1?2.7:1.6):.75;
    steps.push({label:part.name.replace(/�/g,"-"),parts:[part.id],kind:first?"extrude":"drop",start:clock,length});
    clock+=length+.12;
  }
  if(screws.length){
    steps.push({label:`${screws[0].name.replace(/\s*\d+$/,"")}s ×${screws.length}`,parts:screws.map(s=>s.id),
      kind:"screw",start:clock,length:1.05});
    clock+=1.17;
  }
  const min=[0,1,2].map(i=>Math.min(...parts.map(p=>p.min[i])));
  const max=[0,1,2].map(i=>Math.max(...parts.map(p=>p.max[i])));
  // Z-up millimetres to the Y-up scene: (x, y, z) -> (x, z, -y).
  const center=new Vector3((min[0]+max[0])/2,(min[2]+max[2])/2,-(min[1]+max[1])/2);
  const span=Math.max(...max.map((v,i)=>v-min[i]));
  return {key,title,prompt,parts,steps,center,span,duration:clock+VERIFY};
}

function PartMesh({part,step,t,span}:{part:Part;step:Step;t:number;span:number}) {
  const {scene}=useGLTF(part.url);
  const clip=useMemo(()=>new Plane(new Vector3(0,-1,0),0),[]);
  const object=useMemo(()=>{
    const clone=scene.clone(true);
    clone.traverse(o=>{
      if(!(o instanceof Mesh))return;
      o.material=new MeshStandardMaterial({color:new Color(part.color),roughness:.42,metalness:.12,
        clippingPlanes:step.kind==="extrude"?[clip]:[],clipShadows:true,side:DoubleSide});
    });
    return clone;
  },[scene,part.color,step.kind,clip]);
  const progress=(t-step.start)/step.length;
  if(progress<=0)return null;
  const [x,y,z]=part.position;
  let lift=0, spin=0, scale=1;
  if(step.kind==="extrude"){
    clip.constant=part.min[2]+(part.max[2]-part.min[2]+.5)*easeInOut(progress);
    if(progress>=1)clip.constant=1e6;
  } else if(step.kind==="drop"){
    lift=span*.55*(1-easeOut(progress));
    scale=.96+.04*easeOut(progress);
  } else {
    const index=step.parts.indexOf(part.id);
    const local=clamp(progress*1.35-index*.1);
    lift=14*(1-easeOut(local));
    spin=(1-easeOut(local))*Math.PI*4;
    if(local<=0)return null;
  }
  return <group position={[x,y,z+lift]} rotation={[part.rotation[0]*Math.PI/180,part.rotation[1]*Math.PI/180,
    part.rotation[2]*Math.PI/180+spin,"ZYX"]} scale={scale}>
    <primitive object={object} scale={1000} rotation-x={Math.PI/2}/>
  </group>;
}

function Slice({part,step,t}:{part:Part;step:Step;t:number}) {
  const progress=(t-step.start)/step.length;
  if(step.kind!=="extrude"||progress<=0||progress>=1)return null;
  const height=part.min[2]+(part.max[2]-part.min[2])*easeInOut(progress);
  const w=part.max[0]-part.min[0]+6, d=part.max[1]-part.min[1]+6;
  return <group position={[(part.min[0]+part.max[0])/2,(part.min[1]+part.max[1])/2,height]}>
    <mesh><planeGeometry args={[w,d]}/><meshBasicMaterial color="#7de8d6" transparent opacity={.16} side={DoubleSide} depthWrite={false}/></mesh>
  </group>;
}

function Rig({product,t}:{product:Product;t:number}) {
  const {camera,invalidate}=useThree();
  useEffect(()=>{
    const angle=.62+t*.16;
    const distance=product.span*2.45;
    const target=product.center.clone().add(new Vector3(0,product.span*.02,0));
    camera.position.set(target.x+Math.sin(angle)*distance,target.y+distance*.62,target.z+Math.cos(angle)*distance);
    camera.lookAt(target);
    invalidate();
  },[camera,product,t,invalidate]);
  return null;
}

function Stage({product,t}:{product:Product;t:number}) {
  return <>
    <Rig product={product} t={t}/>
    <gridHelper args={[product.span*6,48,"#4f676e","#26363c"]} position-y={product.center.y-(product.span/2)-.4}/>
    <group rotation-x={-Math.PI/2}>
      {product.steps.flatMap(step=>step.parts.map(id=>{
        const part=product.parts.find(p=>p.id===id)!;
        return <group key={id}><PartMesh part={part} step={step} t={t} span={product.span}/><Slice part={part} step={step} t={t}/></group>;
      }))}
    </group>
  </>;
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
        return plan(item.key,item.title,item.prompt,await api<Detail>(`/projects/${project.id}`));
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
    requestAnimationFrame(()=>requestAnimationFrame(()=>done()));
  },[time,seeks]);
  let offset=0, index=0;
  while(index<products.length-1&&time>=offset+products[index].duration){offset+=products[index].duration;index++;}
  const product=products[index];
  const t=time-offset;
  const fade=product?Math.min(clamp(t/FADE),clamp((product.duration-t)/FADE)):0;
  const typed=product?product.prompt.slice(0,Math.round(product.prompt.length*clamp((t-.1)/(TYPE-.35)))):"";
  const done=product?product.steps.filter(s=>t>=s.start+s.length).length:0;
  const verified=product&&t>=product.duration-VERIFY+.1;
  return <div className="reel-root" data-ready={ready&&products.length>0}>
    {error&&<p className="reel-error">{error}</p>}
    {products.length>0&&<Canvas className="reel-canvas" frameloop="demand" dpr={capture?1:[1,1.6]}
      gl={{antialias:true,localClippingEnabled:true,preserveDrawingBuffer:capture}} camera={{fov:34,near:.5,far:20000}}>
      <ambientLight intensity={.55} color="#edf7f6"/>
      <hemisphereLight args={["#f3f9fa","#243439",1.25]}/>
      <directionalLight position={[-95,180,125]} intensity={3.2} color="#f4fbfc"/>
      <directionalLight position={[135,35,-70]} intensity={1.7} color="#d0e8e5"/>
      <Suspense fallback={null}>
        <Preload urls={products.flatMap(p=>p.parts.map(part=>part.url))} onReady={()=>setReady(true)}/>
        {ready&&product&&<Stage key={product.key} product={product} t={t}/>}
      </Suspense>
    </Canvas>}
    {product&&<div className="reel-curtain" style={{opacity:1-fade}}/>}
    {product&&<div className="reel-overlay" style={{opacity:fade}}>
      <div className="reel-head"><span>{String(index+1).padStart(2,"0")} / {String(products.length).padStart(2,"0")}</span>{product.title}</div>
      <div className="reel-prompt"><Sparkles size={18}/><span>{typed}<i className="reel-caret" data-on={t<TYPE+.3}/></span></div>
      <ol className="reel-steps">{product.steps.map((step,i)=>{
        const state=i<done?"done":t>=step.start?"active":"waiting";
        return <li key={step.label} data-state={state}>{state==="done"?<Check size={13}/>:<b/>}{step.label}</li>;
      })}</ol>
      <div className="reel-badge" data-on={!!verified}><Check size={15}/>Ready to print · STEP · STL · 3MF</div>
    </div>}
  </div>;
}
