"use client";

// A scripted, deterministic build animation of the example projects. It plays live at /reel and is recorded
// frame by frame (scripts/record-build-reel.mjs) into the looping landing-page video. Every pose is a pure
// function of the reel time, so a seek renders exactly the same frame as live playback.
import { Canvas, useThree } from "@react-three/fiber";
import { ContactShadows, useGLTF } from "@react-three/drei";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { Check, Sparkles } from "lucide-react";
import { DoubleSide, Mesh, Plane, Vector3 } from "three";
import { api, asset, type Detail, type Project } from "@/lib/api";
import { disposeFinish, finishFor, finishMaterial, projectUV, type Finish } from "@/lib/finish";
import { StudioEnvironment } from "@/components/studio";

type Part = {id:string;name:string;color:string;finish:Finish;position:[number,number,number];rotation:[number,number,number];
  min:[number,number,number];max:[number,number,number];url:string};
type Step = {label:string;parts:string[];kind:"extrude"|"drop"|"screw"|"spin";start:number;length:number};
type Product = {key:string;title:string;prompt:string;parts:Part[];steps:Step[];
  center:Vector3;span:number;duration:number};

// Each entry names an example project and the order its parts are built in, by part ID prefix.
const SCRIPT=[
  {key:"drone",title:"Quadcopter",prompt:"A 220 mm quadcopter with a camera pod and an underslung battery",
    order:["frame","board","motor","battery","canopy","camera","screw","prop"]},
  {key:"sensor",title:"Environmental sensor",prompt:"A wall-mounted air quality sensor with a rechargeable battery",
    order:["base","board","sensor","battery","lid","screw"]},
  {key:"telescope",title:"Tabletop refractor",prompt:"An 80 mm refractor telescope on a tabletop tripod",
    order:["leg","head","tray","fork","tube","cradle","knobs","dew-shield","lens","focuser","finder","eyepiece"]},
  {key:"pi",title:"Raspberry Pi case",prompt:"A ventilated Raspberry Pi case with a removable lid",
    order:["base","board","lid","screw"]},
  {key:"organizer",title:"Desk organizer",prompt:"A desk tray with dividers for pens, cables and notes",order:["tray"]},
];
const TYPE=1.25, VERIFY=1.7, FADE=.35;
const COLORS:Record<string,string>={base:"#44837e",lid:"#84c3ba"};

const clamp=(v:number)=>Math.max(0,Math.min(1,v));
const easeOut=(v:number)=>1-Math.pow(1-clamp(v),3);
const easeInOut=(v:number)=>{const x=clamp(v);return x<.5?4*x*x*x:1-Math.pow(-2*x+2,3)/2;};

function plan(key:string,title:string,prompt:string,order:string[],detail:Detail):Product {
  const revision=detail.revision!;
  const materials=new Map(revision.design.graph.components.map(c=>[c.id,c.material]));
  const parts:Part[]=revision.manifest.components.map(c=>({id:c.id,name:c.name,color:COLORS[c.id]||c.color,
    finish:finishFor(materials.get(c.id),c.name,c.id),
    position:c.position,rotation:c.rotation,url:asset(detail.id,revision.id,c.id,"glb"),
    min:(c.world_bounds?.[0]??c.position) as Part["min"],max:(c.world_bounds?.[1]??c.position) as Part["max"]}));
  // Parts numbered "motor-1", "motor-2"… are one step; screws and propellers spin into place.
  const steps:Step[]=[];
  let clock=TYPE;
  for(const prefix of order){
    const group=parts.filter(p=>p.id===prefix||p.id.startsWith(prefix+"-"));
    if(!group.length)continue;
    const first=!steps.length;
    const kind:Step["kind"]=first?"extrude":prefix==="screw"?"screw":prefix==="prop"?"spin":"drop";
    const length=first?(parts.length===1?2.7:1.6):group.length>1?1.05:.75;
    const label=group.length>1?`${group[0].name.replace(/\s*\d+$/,"")}s ×${group.length}`:group[0].name;
    steps.push({label:label.replace(/\uFFFD/g,"-"),parts:group.map(p=>p.id),kind,start:clock,length});
    clock+=length+.12;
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
  const {object,materials}=useMemo(()=>{
    const clone=scene.clone(true);
    const materials:ReturnType<typeof finishMaterial>[]=[];
    clone.traverse(o=>{
      if(!(o instanceof Mesh))return;
      projectUV(o.geometry);
      o.material=finishMaterial({finish:part.finish,color:part.color,clipping:step.kind==="extrude"?[clip]:[]});
      o.castShadow=true;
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
      lift=span*.55*(1-easeOut(local));
      scale=.96+.04*easeOut(local);
    } else if(step.kind==="screw"){
      lift=14*(1-easeOut(local));
      spin=(1-easeOut(local))*Math.PI*4;
    } else {
      lift=span*.3*(1-easeOut(local));
      spin=(1-easeOut(local))*Math.PI*9;
    }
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
    const distance=product.span*2.15;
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
    <ContactShadows frames={1} position-y={-.3} scale={product.span*3.2} resolution={1024} blur={2.6} far={product.span}
      opacity={.55} color="#000000"/>
    <gridHelper args={[product.span*6,36,"#3a4a4e","#222c2f"]} position-y={-.6}/>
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
      <StudioEnvironment intensity={.9}/>
      <hemisphereLight args={["#f3f6f7","#1d2426",.5]}/>
      <directionalLight position={[-95,180,125]} intensity={2.4} color="#fff7ee"/>
      <directionalLight position={[135,35,-70]} intensity={1.1} color="#dbe9ff"/>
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
