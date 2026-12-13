"use client";

import { Canvas, useFrame } from "@react-three/fiber";
import { Html, Line, OrbitControls, useGLTF } from "@react-three/drei";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { Color, Group, InstancedMesh, Mesh, MeshStandardMaterial, Object3D, Vector3 } from "three";
import { Droplets, Flame, Hammer, MoveDown, Play, RotateCcw, X, Zap } from "lucide-react";
import { asset, type Revision, type VerificationResult } from "@/lib/api";

/*
  Animated visualizations of the physical tests, built from the revision's own compiled parts. The motion is
  illustrative; every number shown comes from the verifier's computed result for that test. These are not
  physical test results: the release still requires recorded physical tests.
*/

type Kind = "drop"|"stress"|"water"|"electricity"|"thermal";
const KINDS:{kind:Kind;label:string;Icon:typeof Play;tests:string[]}[]=[
  {kind:"drop",label:"Drop test",Icon:MoveDown,tests:["drop_energy"]},
  {kind:"stress",label:"Stress test",Icon:Hammer,tests:["static_stress"]},
  {kind:"water",label:"Water test",Icon:Droplets,tests:["ingress_protection"]},
  {kind:"electricity",label:"Electrical test",Icon:Zap,tests:["power_budget"]},
  {kind:"thermal",label:"Thermal test",Icon:Flame,tests:["thermal_rise","temperature_rating"]},
];
const BATTERIES=new Set(["cell-18650","battery","compact-battery"]);
const deg=Math.PI/180;

export type Bounds={min:Vector3;max:Vector3;center:Vector3;size:Vector3};

export function boundsOf(revision:Revision):Bounds {
  const min=new Vector3(Infinity,Infinity,Infinity), max=new Vector3(-Infinity,-Infinity,-Infinity);
  for(const part of revision.manifest.components){
    const [low,high]=part.world_bounds??[part.position,part.position];
    min.min(new Vector3(...low));max.max(new Vector3(...high));
  }
  if(!Number.isFinite(min.x)){min.set(-50,-50,0);max.set(50,50,30);}
  return {min,max,center:min.clone().add(max).multiplyScalar(.5),size:max.clone().sub(min)};
}

/** The revision's parts, placed as in the workspace. Units are millimeters, Z up. */
function Assembly({project,revision,tint,emissive,ghost}:{project:string;revision:Revision;
  tint?:(id:string)=>Color|null;emissive?:(id:string)=>number;ghost?:boolean}) {
  const printed=new Set(revision.design.graph.components.filter(part=>part.printable).map(part=>part.id));
  return <>{revision.manifest.components.map(part=><Part key={part.id} url={asset(project,revision.id,part.id,"glb")}
    color={part.color} position={part.position} rotation={part.rotation} tint={tint?.(part.id)??null}
    glow={emissive?.(part.id)??0} opacity={ghost&&printed.has(part.id)?0.22:1}/>)}</>;
}

function Part({url,color,position,rotation,tint,glow,opacity}:{url:string;color:string;position:[number,number,number];
  rotation:[number,number,number];tint:Color|null;glow:number;opacity:number}) {
  const {scene}=useGLTF(url);
  const material=useMemo(()=>new MeshStandardMaterial({color,roughness:.45,metalness:.1}),[color]);
  const clone=useMemo(()=>{
    const copy=scene.clone(true);
    copy.traverse(object=>{if(object instanceof Mesh) object.material=material;});
    return copy;
  },[scene,material]);
  useEffect(()=>{
    material.color.set(tint??new Color(color));
    material.emissive.set(tint??new Color(color));
    material.emissiveIntensity=glow;
    material.transparent=opacity<1;
    material.opacity=opacity;
    material.depthWrite=opacity>=1;
  },[material,tint,glow,color,opacity]);
  useEffect(()=>()=>material.dispose(),[material]);
  return <group position={position} rotation={[rotation[0]*deg,rotation[1]*deg,rotation[2]*deg,"ZYX"]}>
    <primitive object={clone} scale={1000} rotation-x={Math.PI/2}/>
  </group>;
}

export function Floor({z,size}:{z:number;size:number}) {
  return <mesh position={[0,0,z]} receiveShadow><boxGeometry args={[size,size,2]}/>
    <meshStandardMaterial color="#c9d1d8" roughness={.9}/></mesh>;
}

/** Free fall from the test height onto a corner, with a damped bounce. Time is slowed 3× for visibility. */
export function DropScene({project,revision,bounds,result,running}:SceneProps) {
  const group=useRef<Group>(null);
  const flash=useRef<Mesh>(null);
  const real=Number(result?.drop_height_mm ?? 1220);
  const span=Math.max(bounds.size.x,bounds.size.y);
  // The scene shortens tall drops so the part stays legible. The label and results use the real height.
  const height=Math.min(real,span*3.5);
  const clock=useRef(0);
  const restitution=result?.status==="PASS"?0.28:0.45;
  useFrame((_,dt)=>{
    if(!group.current||!running)return;
    clock.current+=dt/3;
    const fall=Math.sqrt(2*height/9810);
    let t=clock.current, z=height;
    let impact=false;
    if(t<fall){z=height-0.5*9810*t*t;}
    else{
      let v=9810*fall*restitution, local=t-fall, bounce=0;
      while(bounce<4){
        const hop=2*v/9810;
        if(local<hop){z=v*local-0.5*9810*local*local;break;}
        local-=hop;v*=restitution;bounce++;
      }
      if(bounce>=4)z=0;
      impact=t-fall<0.04;
    }
    if(t>fall*3.2)clock.current=0;
    group.current.position.z=Math.max(0,z);
    group.current.rotation.set(35*deg,-20*deg,0);
    if(flash.current){
      const material=flash.current.material as MeshStandardMaterial;
      material.opacity=impact?0.85:Math.max(0,material.opacity-dt*2);
      flash.current.scale.setScalar(1+(1-material.opacity)*2);
    }
  });
  return <>
    <Floor z={-bounds.size.z*0.6-1} size={span*6}/>
    <Line points={[[span*1.6,0,-bounds.size.z*0.6],[span*1.6,0,height]]} color="#1f4fd1" lineWidth={1.5} dashed/>
    <Html position={[span*1.6,0,height]} center className="lab-label">{(real/1000).toFixed(2)} m drop{height<real?" (height shortened)":""}</Html>
    <group ref={group}><group position={[-bounds.center.x,-bounds.center.y,-bounds.center.z]}>
      <Assembly project={project} revision={revision}/></group></group>
    <mesh ref={flash} position={[0,0,-bounds.size.z*0.6+1]}><ringGeometry args={[span*0.25,span*0.32,48]}/>
      <meshStandardMaterial color="#ffd166" emissive="#ffd166" transparent opacity={0}/></mesh>
  </>;
}

/** A press descends on the lid center; parts tint by utilization (stress / allowable). */
export function StressScene({project,revision,bounds,result,running}:SceneProps) {
  const press=useRef<Group>(null);
  const body=useRef<Group>(null);
  const clock=useRef(0);
  const [loaded,setLoaded]=useState(0);
  const safety=Number(result?.actual ?? 3);
  const utilization=Math.min(1.2,1/Math.max(safety,0.01));
  const deflection=Number(result?.deflection_mm ?? 0.5);
  const target=String(result?.component_id ?? "lid");
  useFrame((_,dt)=>{
    if(!running)return;
    clock.current=(clock.current+dt/4)%1;
    const phase=clock.current<.5?clock.current*2:2-clock.current*2;
    const top=bounds.max.z+40;
    if(press.current) press.current.position.z=top-(top-bounds.max.z)*Math.min(1,phase*1.4);
    const load=Math.max(0,(phase-0.7)/0.3);
    if(body.current) body.current.scale.z=1-Math.min(0.08,deflection*20/Math.max(bounds.size.z,1))*load;
    setLoaded(load);
  });
  const tint=(id:string)=>id===target?new Color().setHSL(0.33-0.33*Math.min(1,utilization*loaded),0.85,0.5):null;
  return <>
    <Floor z={bounds.min.z-1} size={Math.max(bounds.size.x,bounds.size.y)*4}/>
    <group ref={body}><Assembly project={project} revision={revision} tint={tint}
      emissive={id=>id===target?0.35*loaded:0}/></group>
    <group ref={press}>
      <mesh position={[bounds.center.x,bounds.center.y,8]} rotation-x={Math.PI/2}><cylinderGeometry args={[7.5,7.5,16,32]}/>
        <meshStandardMaterial color="#9aa6ad" metalness={.7} roughness={.3}/></mesh>
      <mesh position={[bounds.center.x,bounds.center.y,30]} rotation-x={Math.PI/2}><cylinderGeometry args={[3,3,30,16]}/>
        <meshStandardMaterial color="#6d7a81" metalness={.6}/></mesh>
    </group>
    {/* Beside the part rather than above the press, so the camera framing never clips it. */}
    <Html position={[bounds.max.x+Math.max(20,bounds.size.x*0.35),bounds.center.y,bounds.max.z]} center className="lab-label">
      {Number(result?.load_n ?? 50).toFixed(0)} N · {Number(result?.stress_mpa ?? 0).toFixed(1)} MPa</Html>
  </>;
}

/** IPX4–X6 spray or IPX7 immersion. Droplets bounce off a sealed shell; on a failed rating some enter and pool. */
export function WaterScene({project,revision,bounds,result,running}:SceneProps) {
  const drops=useRef<InstancedMesh>(null);
  const water=useRef<Mesh>(null);
  const count=360;
  const code=String(result?.ip_code ?? "IP44");
  const immersion=code==="IP67";
  const leaks=result?.status==="FAIL";
  const state=useMemo(()=>Array.from({length:count},(_,i)=>({p:new Vector3(0,0,-1e5),v:new Vector3(),age:1.6-i/count*1.6,inside:false})),[]);
  const dummy=useMemo(()=>new Object3D(),[]);
  const clock=useRef(0);
  const reset=(drop:typeof state[number])=>{
    // Spray falls over an area larger than the part, so water strikes the top and runs down every side.
    drop.p.set(bounds.center.x+(Math.random()-.5)*bounds.size.x*1.5,bounds.center.y+(Math.random()-.5)*bounds.size.y*1.5,
      bounds.max.z+bounds.size.z*0.8+Math.random()*bounds.size.z);
    drop.v.set((Math.random()-.5)*120,(Math.random()-.5)*120,-250);
    drop.age=0;drop.inside=false;
  };
  useFrame((_,dt)=>{
    if(!running)return;
    clock.current+=dt;
    if(water.current){
      const level=immersion?Math.min(1,(clock.current%8)/4):0;
      water.current.scale.z=Math.max(0.001,level*(bounds.size.z+40));
      water.current.position.z=bounds.min.z+water.current.scale.z/2;
    }
    if(!drops.current)return;
    const color=new Color();
    state.forEach((drop,index)=>{
      if(immersion){dummy.scale.setScalar(0);dummy.updateMatrix();drops.current!.setMatrixAt(index,dummy.matrix);return;}
      drop.age+=dt;
      if(drop.age>1.6)reset(drop);
      drop.v.z-=2000*dt;
      drop.p.addScaledVector(drop.v,dt);
      const inside=drop.p.x<bounds.max.x&&drop.p.x>bounds.min.x&&drop.p.y<bounds.max.y&&drop.p.y>bounds.min.y&&
        drop.p.z<bounds.max.z&&drop.p.z>bounds.min.z;
      if(inside&&!drop.inside){
        if(leaks&&index%6===0){drop.inside=true;drop.v.multiplyScalar(.1);}
        else{
          // Reflect off the face with the smallest penetration, losing most of the energy as splash.
          const depths=[bounds.max.x-drop.p.x,drop.p.x-bounds.min.x,bounds.max.y-drop.p.y,drop.p.y-bounds.min.y,
            bounds.max.z-drop.p.z];
          const face=depths.indexOf(Math.min(...depths));
          const axis=(["x","x","y","y","z"] as const)[face], sign=[1,-1,1,-1,1][face];
          drop.p[axis]=(sign>0?bounds.max:bounds.min)[axis]+sign*0.5;
          drop.v[axis]=sign*Math.abs(drop.v[axis])*.3;
          drop.v.multiplyScalar(.6);
        }
      }
      if(!drop.inside&&drop.p.z<bounds.min.z){drop.p.z=bounds.min.z;drop.v.set(0,0,0);}
      if(drop.inside&&drop.p.z<bounds.min.z+3){drop.p.z=bounds.min.z+3;drop.v.set(0,0,0);}
      dummy.position.copy(drop.p);dummy.scale.setScalar(drop.inside?1.6:1);dummy.updateMatrix();
      drops.current!.setMatrixAt(index,dummy.matrix);
      drops.current!.setColorAt(index,color.set(drop.inside?"#ff5d5d":"#7cc7ff"));
    });
    drops.current.instanceMatrix.needsUpdate=true;
    if(drops.current.instanceColor)drops.current.instanceColor.needsUpdate=true;
  });
  return <>
    <Floor z={bounds.min.z-1} size={Math.max(bounds.size.x,bounds.size.y)*4}/>
    <Assembly project={project} revision={revision}/>
    <instancedMesh ref={drops} args={[undefined,undefined,count]} frustumCulled={false}>
      <sphereGeometry args={[Math.max(1.5,Math.max(bounds.size.x,bounds.size.y)/90),8,8]}/>
      <meshStandardMaterial color="#7cc7ff" transparent opacity={.85}/></instancedMesh>
    <mesh ref={water} position={[bounds.center.x,bounds.center.y,bounds.min.z]}>
      <boxGeometry args={[bounds.size.x*2.2,bounds.size.y*2.2,1]}/>
      <meshStandardMaterial color="#2f8fd8" transparent opacity={immersion?.35:0} depthWrite={false}/></mesh>
    <Html position={[bounds.center.x,bounds.center.y,bounds.max.z+bounds.size.z*1.4]} center className="lab-label">
      {immersion?"IPX7 immersion, 1 m for 30 min":`${code} water spray`}</Html>
  </>;
}

/** Current flows from the power source to each load; pulse rate follows current. Loads glow by dissipation. */
export function ElectricScene({project,revision,bounds,result,running,heat}:SceneProps&{heat?:boolean}) {
  const parts=revision.design.graph.components.filter(part=>part.shape==="hardware"&&part.catalog_id!=="m3-screw");
  const source=parts.find(part=>BATTERIES.has(part.catalog_id||""))??parts.find(part=>part.catalog_id==="tp4056-charger")??parts[0];
  const loads=parts.filter(part=>part!==source);
  const wires=revision.design.graph.connections;
  const lines=wires.length?wires.map(wire=>{
    const a=parts.find(part=>part.id===wire.component_a), b=parts.find(part=>part.id===wire.component_b);
    return a&&b?[a,b] as const:null;
  }).filter(Boolean) as (readonly [typeof parts[number],typeof parts[number]])[]:loads.map(load=>[source,load] as const);
  const pulses=useRef<Group>(null);
  const clock=useRef(0);
  const [phase,setPhase]=useState(0);
  const average=Number(result?.average_ma ?? 100);
  useFrame((_,dt)=>{
    if(!running)return;
    clock.current+=dt*(0.4+Math.min(2,average/200));
    setPhase(clock.current%1);
  });
  const top=(part:typeof parts[number])=>new Vector3(part.position[0],part.position[1],part.position[2]+part.dimensions[2]+2);
  const rise=Number(result?.rise_c ?? 0);
  const tint=(id:string)=>{
    if(heat) return new Color().setHSL(Math.max(0,0.6-0.6*Math.min(1,rise/25)),0.9,0.5);
    return parts.some(part=>part.id===id)?new Color("#f4c95d"):null;
  };
  return <>
    <Floor z={bounds.min.z-1} size={Math.max(bounds.size.x,bounds.size.y)*4}/>
    <Assembly project={project} revision={revision} tint={tint} ghost={!heat}
      emissive={id=>heat?0.25+0.4*Math.min(1,rise/25):parts.some(part=>part.id===id)?0.3+0.3*Math.sin(phase*Math.PI*2)**2:0}/>
    {!heat&&<group ref={pulses}>{lines.map(([a,b],index)=>{
      const start=top(a), end=top(b);
      const point=start.clone().lerp(end,(phase+index*0.13)%1);
      return <group key={index}>
        <Line points={[start.toArray(),end.toArray()]} color="#f4c95d" lineWidth={2}/>
        <mesh position={point}><sphereGeometry args={[2.2,12,12]}/>
          <meshStandardMaterial color="#fff3b0" emissive="#ffd166" emissiveIntensity={2}/></mesh>
      </group>;
    })}</group>}
  </>;
}

export type SceneProps={project:string;revision:Revision;bounds:Bounds;result:VerificationResult|undefined;running:boolean};

function Rig({bounds,kind}:{bounds:Bounds;kind:Kind}) {
  const span=Math.max(bounds.size.x,bounds.size.y,bounds.size.z,60);
  const height=kind==="drop"?Math.max(bounds.size.x,bounds.size.y)*3.5:0;
  return <OrbitControls makeDefault target={[0,0,kind==="drop"?height/3:bounds.center.z]}
    minDistance={span*0.6} maxDistance={span*30}/>;
}

export function TestLab({project,revision,onClose}:{project:string;revision:Revision;onClose:()=>void}) {
  const results=revision.manifest.verification??[];
  const available=KINDS.map(entry=>({...entry,result:results.find(row=>entry.tests.includes(row.kind)&&row.status!=="NOT_APPLICABLE")}));
  const [kind,setKind]=useState<Kind>(available.find(entry=>entry.result)?.kind??"drop");
  const [running,setRunning]=useState(true);
  const [run,setRun]=useState(0);
  const bounds=useMemo(()=>boundsOf(revision),[revision]);
  const active=available.find(entry=>entry.kind===kind)!;
  const span=Math.max(bounds.size.x,bounds.size.y,bounds.size.z,60);
  const dropHeight=Math.min(Number(available.find(entry=>entry.kind==="drop")?.result?.drop_height_mm??1220),
    Math.max(bounds.size.x,bounds.size.y)*3.5);
  const camera:[number,number,number]=kind==="drop"?[dropHeight*0.9,-dropHeight*1.3,dropHeight*0.7]:[bounds.center.x+span*1.4,bounds.center.y-span*1.9,bounds.center.z+span*1.3];
  const props={project,revision,bounds,result:active.result,running};
  useEffect(()=>{
    const close=(event:KeyboardEvent)=>{if(event.key==="Escape")onClose();};
    window.addEventListener("keydown",close);
    return ()=>window.removeEventListener("keydown",close);
  },[onClose]);
  return <div className="test-lab" role="dialog" aria-modal="true" aria-label="Physical test simulations">
    <header><h2>Test lab</h2>
      <nav aria-label="Test type">{available.map(({kind:value,label,Icon,result})=>
        <button key={value} aria-pressed={kind===value} disabled={!result} onClick={()=>{setKind(value);setRun(run+1);setRunning(true);}}
          title={result?label:`${label}: not applicable to this design`}><Icon size={15}/> {label}</button>)}</nav>
      <div className="test-lab-actions">
        <button className="icon-button" aria-label={running?"Pause simulation":"Play simulation"} onClick={()=>setRunning(!running)}>
          {running?<span aria-hidden>❚❚</span>:<Play size={15}/>}</button>
        <button className="icon-button" aria-label="Restart simulation" onClick={()=>setRun(run+1)}><RotateCcw size={15}/></button>
        <button className="icon-button" aria-label="Close test lab" onClick={onClose}><X size={17}/></button>
      </div></header>
    <div className="test-lab-stage" data-testid="test-lab-stage" data-kind={kind}>
      {active.result?<Canvas key={`${kind}-${run}`} camera={{position:camera,up:[0,0,1],fov:40,near:1,far:200000}}>
        <color attach="background" args={["#e3e8ec"]}/>
        <hemisphereLight args={["#e8f6f8","#1d2a2e",1.2]}/>
        <directionalLight position={[300,-200,900]} intensity={2.4}/>
        <Suspense fallback={<Html center className="lab-label">Loading parts</Html>}>
          {kind==="drop"&&<DropScene {...props}/>}
          {kind==="stress"&&<StressScene {...props}/>}
          {kind==="water"&&<WaterScene {...props}/>}
          {kind==="electricity"&&<ElectricScene {...props}/>}
          {kind==="thermal"&&<ElectricScene {...props} heat/>}
        </Suspense>
        <Rig bounds={bounds} kind={kind}/>
      </Canvas>:<p className="test-lab-empty">This test does not apply to this design.</p>}
    </div>
    {active.result&&<aside className={`test-lab-result ${active.result.status.toLowerCase()}`} data-testid="test-lab-result">
      <strong>{active.result.status==="PASS"?"Computed check passed":active.result.status==="FAIL"?"Computed check failed":"Not verified"}</strong>
      <span>{active.result.title}</span>
      <p>{active.result.message}</p>
      <small>Animation is illustrative. Values come from the computed {active.result.kind.replace(/_/g," ")} check.
        Physical testing of production samples is still required before release.</small>
    </aside>}
  </div>;
}
