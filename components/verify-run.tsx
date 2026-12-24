"use client";

import { Canvas, useFrame } from "@react-three/fiber";
import { Html, Line, OrbitControls, useGLTF } from "@react-three/drei";
import { Suspense, useEffect, useMemo, useRef, useState } from "react";
import { Color, type Group, type Mesh, MeshStandardMaterial, Plane, Vector3 } from "three";
import { AlertTriangle, Check, CircleDashed, Clock, Pause, Play, RotateCcw, SkipForward, X } from "lucide-react";
import { api, asset, type Catalog, type EngineeringFinding, type Revision, type VerificationResult } from "@/lib/api";
import { housingBounds, visualMaterial, wireRoutes } from "@/components/scene";
import { boundsOf, type Bounds, DropScene, ElectricScene, Floor, StressScene, WaterScene } from "@/components/test-lab";

/*
  The Verify run: while a verification job runs it shows the job's live stage, then plays one 3D scene per family of
  checks as the results arrive, ticking each off in a checklist. Every number on screen comes from the revision's
  computed findings and test results. Motion is illustrative: these scenes show what each check measured on the real
  parts, not a physics simulation. Families with no check for this design are listed and skipped.
*/

type Key="fit"|"access"|"item"|"snap"|"drop"|"stress"|"water"|"heat"|"vib"|"print"|"wire"|"fw";
type Row={code:string;status:string;message:string;actual?:unknown;expected?:unknown;unit?:string|null;
  component_id?:string|null;scene?:Record<string,unknown>;result?:VerificationResult};
export type CheckGroup={key:Key;title:string;status:Status;rows:Row[];headline:string};
type Status="PASS"|"FAIL"|"WARNING"|"PENDING"|"NONE";

const FAMILIES:{key:Key;title:string;codes:RegExp;kinds:string[]}[]=[
  {key:"fit",title:"Fit and collisions",codes:/^CAD_(COMPONENT_COLLISION|FLOATING_PART|SOLIDS_COMPILED|INVALID_GEOMETRY)$/,
    kinds:["fit_no_interference","fit_clearance"]},
  {key:"access",title:"Openings and ports",codes:/^(CAD_PORT_ACCESS|CAD_DISPLAY_WINDOW|CAD_ASSEMBLY_INACCESSIBLE|ELEC_MISSING_PROGRAMMING_INTERFACE)$/,
    kinds:["access_opening"]},
  {key:"item",title:"Item path",codes:/^CAD_(ITEM_SLOT|ITEM_PASSAGE|BEAM_PATH|BIN_CAPACITY|COIN_SLOT|CAP_SEATED)$/,kinds:[]},
  {key:"snap",title:"Snap fits and flex",codes:/^$/,kinds:["snap_fit_strain","retention_lip","insertion_strain","beam_bending"]},
  {key:"drop",title:"Drop",codes:/^$/,kinds:["drop_energy"]},
  {key:"stress",title:"Load and stress",codes:/^$/,kinds:["static_stress","mass_limit"]},
  {key:"water",title:"Water and sealing",codes:/^$/,kinds:["ingress_protection","watertight"]},
  {key:"heat",title:"Heat",codes:/^$/,kinds:["thermal_rise","temperature_rating"]},
  {key:"vib",title:"Vibration and sunlight",codes:/^$/,kinds:["vibration_resonance","uv_resistance"]},
  {key:"print",title:"Size and printing",codes:/^(CAD_MESH_TOPOLOGY|MFG_(?!PROVIDER_CAPABILITY_UNKNOWN).*)$/,
    kinds:["extent_limit","wall_minimum"]},
  {key:"wire",title:"Wiring and power",codes:/^(SYS_PIN_\w+|SYS_WIRE_VOLTAGE|SYS_I2C_ADDRESSES|SYS_POWER_BUDGET|ELEC_(?!MISSING_PROGRAMMING_INTERFACE)\w+)$/,
    kinds:["power_budget"]},
  {key:"fw",title:"Firmware",codes:/^FW_\w+$/,kinds:[]},
];
const SECONDS:Record<Key,number>={fit:6,access:6,item:7,snap:5,drop:7,stress:6,water:6,heat:6,vib:6,print:6,wire:7,fw:7};

/** A failure wins; otherwise any measured pass passes the family, and rows the software cannot decide
 * (UNKNOWN, PHYSICAL_TEST_REQUIRED) are counted in its line instead. A family of only those needs a physical test. */
const worst=(rows:Row[]):Status=>{
  if(!rows.length)return "NONE";
  if(rows.some(row=>row.status==="FAIL"))return "FAIL";
  if(rows.some(row=>row.status==="WARNING"))return "WARNING";
  return rows.some(row=>row.status==="PASS")?"PASS":"PENDING";
};
const undecided=(rows:Row[])=>rows.filter(row=>!["PASS","FAIL","WARNING"].includes(row.status)).length;
const num=(value:unknown)=>typeof value==="number"?value:Number.NaN;
const fmt=(value:unknown,digits=1):string=>{
  if(Array.isArray(value))return value.map(item=>fmt(item,digits)).join(" × ");
  const n=num(value);
  return Number.isFinite(n)?(Math.abs(n)>=100||Number.isInteger(n)?n.toFixed(0):n.toFixed(digits)):String(value??"");
};

function headline(key:Key,rows:Row[]):string {
  const failed=rows.find(row=>row.status==="FAIL");
  if(failed)return failed.message;
  const pick=(code:string)=>rows.find(row=>row.code===code);
  const count=`${rows.filter(row=>row.status==="PASS").length} of ${rows.length} checks passed`;
  switch(key){
    case "fit":{const solids=pick("CAD_SOLIDS_COMPILED");return solids?`${fmt(solids.actual)} solid part${num(solids.actual)===1?"":"s"}, no overlaps`:count;}
    case "access":{const port=pick("CAD_PORT_ACCESS");
      return port?`USB port ${fmt(port.actual)} mm inside the opening (limit 6 mm)`:count;}
    case "item":{const bin=pick("CAD_BIN_CAPACITY"),passes=rows.filter(row=>row.code==="CAD_ITEM_PASSAGE");
      return `${passes.length} item path${passes.length===1?"":"s"} clear${bin?`, bin ${fmt(bin.actual)} cm³`:""}`;}
    case "wire":{const power=rows.filter(row=>row.code==="SYS_POWER_BUDGET"&&Number.isFinite(num(row.actual)));
      const volts=pick("SYS_WIRE_VOLTAGE");
      return [volts&&Number.isFinite(num(volts.actual))?`${fmt(volts.actual)} wires at matching voltage`:"",
        ...power.map(row=>`${fmt(row.actual)} of ${fmt(row.expected)} mA`)].filter(Boolean).join(" · ")||count;}
    case "fw":{const tests=pick("FW_LOGIC_TESTS"),build=pick("FW_TARGET_BUILD");
      return [tests?`${fmt(tests.actual)} logic tests passed`:"",
        build&&Number.isFinite(num(build.actual))?`image ${(num(build.actual)/1024).toFixed(0)} of ${(num(build.expected)/1024).toFixed(0)} KB`:""]
        .filter(Boolean).join(" · ")||count;}
    default:{const test=rows.find(row=>row.result);return test?.result?.message??count;}
  }
}

export function checkGroups(revision:Revision):CheckGroup[] {
  const findings:EngineeringFinding[]=revision.manifest.engineering_report?.findings??[];
  const tests=(revision.manifest.verification??[]).filter(test=>test.status!=="NOT_APPLICABLE");
  return FAMILIES.map(family=>{
    const fromTests:Row[]=tests.filter(test=>family.kinds.includes(test.kind)).map(test=>({code:test.kind,status:test.status,
      message:test.message,actual:test.actual,expected:test.expected,unit:test.unit,component_id:test.component_id,result:test}));
    const fromFindings:Row[]=findings.filter(finding=>family.codes.test(finding.code)).map(finding=>({code:finding.code,
      status:finding.status,message:finding.message,actual:finding.actual,expected:finding.expected,unit:finding.unit,
      component_id:finding.component_id,scene:(finding as EngineeringFinding&{scene?:Record<string,unknown>}).scene}));
    const rows=[...fromTests,...fromFindings];
    const open=undecided(rows), status=worst(rows);
    const line=rows.length?headline(family.key,rows):"Not part of this design";
    return {key:family.key,title:family.title,rows,status,
      headline:status==="PASS"&&open?`${line} · ${open} to check by hand`:line};
  });
}

/* ---------------------------------------------------------------------------------------------------------------- */
/* Parts as the workspace draws them: display models with their own finishes, CAD parts in their colour.             */

type Look={tint?:Color|null;opacity?:number;glow?:number;clip?:Plane[]};
function Model({project,revision,id,look}:{project:string;revision:Revision;id:string;look:Look}) {
  const part=revision.manifest.components.find(item=>item.id===id)!;
  const {scene}=useGLTF(asset(project,revision.id,part.id,part.visual?"visual":"glb"));
  const object=useMemo(()=>scene.clone(true),[scene]);
  const {tint=null,opacity=1,glow=0,clip=[]}=look;
  useEffect(()=>{
    const made:MeshStandardMaterial[]=[];
    object.traverse(node=>{
      const mesh=node as Mesh;
      if(!mesh.isMesh)return;
      const base=part.visual?visualMaterial(mesh.name||mesh.parent?.name||"",{emissive:0,wire:false,clipping:clip})
        :new MeshStandardMaterial({color:part.color,roughness:.5,metalness:.05,clippingPlanes:clip});
      if(tint){base.color.copy(tint);}
      if(tint||glow){base.emissive=(tint??base.color).clone();base.emissiveIntensity=glow;}
      base.transparent=opacity<1;base.opacity=opacity;base.depthWrite=opacity>=1;
      mesh.material=base;made.push(base);
    });
    return ()=>made.forEach(material=>material.dispose());
  },[object,part.visual,part.color,tint,opacity,glow,clip]);
  const r=part.rotation.map(v=>v*Math.PI/180) as [number,number,number];
  return <group position={part.position} rotation={[r[0],r[1],r[2],"ZYX"]}>
    <primitive object={object} scale={1000} rotation-x={Math.PI/2}/></group>;
}

function Parts({project,revision,look}:{project:string;revision:Revision;look:(id:string)=>Look|null}) {
  return <>{revision.manifest.components.map(part=>{const value=look(part.id);
    return value?<Model key={part.id} project={project} revision={revision} id={part.id} look={value}/>:null;})}</>;
}

const hardwareIds=(revision:Revision)=>new Set(revision.design.graph.components.filter(part=>part.shape==="hardware").map(part=>part.id));
/** The largest non-hardware part: the housing that the other scenes look through. */
function housingId(revision:Revision) {
  const hardware=hardwareIds(revision);
  const volume=(bounds?:[number[],number[]])=>bounds?bounds[1].reduce((v,hi,i)=>v*(hi-bounds[0][i]),1):0;
  return revision.manifest.components.filter(part=>!hardware.has(part.id))
    .sort((a,b)=>volume(b.world_bounds)-volume(a.world_bounds))[0]?.id;
}
/** Printed parts see-through, hardware solid, so the checked hardware shows inside its housing. */
const ghost=(revision:Revision,opacity=.18)=>{const hardware=hardwareIds(revision);
  return (id:string):Look=>hardware.has(id)?{}:{opacity};};
const OK=new Color("#1d9e75"),BAD=new Color("#e24b4a"),AMBER=new Color("#ef9f27");

function useClock(seconds:number,running:boolean) {
  const clock=useRef(0);
  useFrame((_,dt)=>{if(running)clock.current=(clock.current+dt/seconds)%1;});
  return clock;
}
const ease=(t:number)=>t<=0?0:t>=1?1:1-(1-t)**3;
function Label({at,children,tone}:{at:[number,number,number]|Vector3;children:React.ReactNode;tone?:"ok"|"bad"}) {
  return <Html position={at instanceof Vector3?at.toArray():at} center className={`lab-label verify-label ${tone??""}`}>{children}</Html>;
}

type Props={project:string;revision:Revision;bounds:Bounds;group:CheckGroup;running:boolean};

/** Parts fly in from an exploded layout in assembly order; overlapping parts pulse red. */
function FitScene({project,revision,bounds,group,running}:Props) {
  const clock=useClock(SECONDS.fit,running);
  const order=revision.manifest.components.map(part=>part.id);
  const bad=new Set(group.rows.filter(row=>row.status==="FAIL"&&row.component_id).map(row=>row.component_id!));
  const refs=useRef(new Map<string,Group>());
  const [pulse,setPulse]=useState(0);
  const [landed,setLanded]=useState(false);
  const shell=housingId(revision);
  useFrame(()=>{
    const t=clock.current;
    order.forEach((id,index)=>{
      const node=refs.current.get(id),part=revision.manifest.components[index];
      if(!node||!part.world_bounds)return;
      const center=new Vector3(...part.world_bounds[0]).add(new Vector3(...part.world_bounds[1])).multiplyScalar(.5);
      const away=center.sub(bounds.center);if(away.lengthSq()<1)away.set(0,0,1);
      away.normalize().multiplyScalar(Math.max(bounds.size.x,bounds.size.y,bounds.size.z)*.9);
      const start=index/order.length*.45, local=ease((t-start)/.3);
      node.position.copy(away.multiplyScalar(1-local));
    });
    setPulse(t>.75?Math.sin(t*40)**2:0);
    setLanded(t>.78);
  });
  return <>
    <Floor z={bounds.min.z-1} size={Math.max(bounds.size.x,bounds.size.y)*4}/>
    {revision.manifest.components.map(part=><group key={part.id} ref={node=>{if(node)refs.current.set(part.id,node);}}>
      <Model project={project} revision={revision} id={part.id}
        look={bad.has(part.id)?{tint:BAD,glow:.6*pulse}:part.id===shell&&!landed?{opacity:.25}:{}}/></group>)}
    <Label at={[bounds.center.x,bounds.center.y,bounds.max.z+bounds.size.z*.35]} tone={group.status==="FAIL"?"bad":"ok"}>{group.headline}</Label>
  </>;
}

/** A plug travels into each port and a sight line checks each window, at the positions the geometry check used. */
function AccessScene({project,revision,bounds,group,running}:Props) {
  const clock=useClock(SECONDS.access,running);
  const openings=group.rows.filter(row=>Array.isArray(row.scene?.opening));
  const probes=useRef<(Group|null)[]>([]);
  useFrame(()=>{
    openings.forEach((row,index)=>{
      const node=probes.current[index];if(!node)return;
      const at=new Vector3(...(row.scene!.opening as number[])),normal=new Vector3(...(row.scene!.normal as number[]));
      const depth=Number(row.scene!.depth??0),stop=row.status==="FAIL"?-4:depth;
      const travel=ease(clock.current/.7);
      node.position.copy(at.clone().addScaledVector(normal,60*(1-travel)-stop*travel));
    });
  });
  const look=ghost(revision,.22);
  return <>
    <Floor z={bounds.min.z-1} size={Math.max(bounds.size.x,bounds.size.y)*4}/>
    <Parts project={project} revision={revision} look={look}/>
    {openings.map((row,index)=>{
      const at=new Vector3(...(row.scene!.opening as number[])),normal=new Vector3(...(row.scene!.normal as number[]));
      const tone=row.status==="FAIL"?"bad":"ok";
      if(row.scene!.probe==="usb"){
        // A USB plug: overmould behind a metal tongue, travelling along the opening's normal.
        const along=normal.x!==0?"x":"y";
        const body:[number,number,number]=along==="x"?[18,10,7]:[10,18,7], tongue:[number,number,number]=along==="x"?[8,7.5,2.6]:[7.5,8,2.6];
        return <group key={index}>
          <group ref={node=>{probes.current[index]=node;}}>
            <mesh position={normal.clone().multiplyScalar(13).toArray()}><boxGeometry args={body}/>
              <meshStandardMaterial color="#2b2f33" roughness={.6}/></mesh>
            <mesh position={normal.clone().multiplyScalar(2).toArray()}><boxGeometry args={tongue}/>
              <meshStandardMaterial color="#c8ccd0" metalness={.85} roughness={.3}/></mesh>
          </group>
          <Label at={at.clone().addScaledVector(normal,30).add(new Vector3(0,0,16))} tone={tone}>
            USB · {fmt(row.actual)} mm inside the wall (limit 6 mm)</Label>
        </group>;
      }
      // A window: lines of sight from an eye in front of it to the opening's corners.
      const size=(row.scene!.size as number[])??[20,20];
      const eye=at.clone().addScaledVector(normal,Math.max(80,bounds.size.z));
      const side=new Vector3(normal.y!==0?1:0,normal.x!==0?1:0,0);
      const corners=[[-1,-1],[1,-1],[1,1],[-1,1]].map(([u,v])=>at.clone().addScaledVector(side,u*size[0]/2).add(new Vector3(0,0,v*size[1]/2)));
      const reveal=ease(clock.current/.6);
      return <group key={index}>
        {corners.map((corner,c)=><Line key={c} points={[eye.toArray(),eye.clone().lerp(corner,reveal).toArray()]}
          color={tone==="bad"?"#e24b4a":"#1d9e75"} lineWidth={1.5} dashed dashSize={3} gapSize={2}/>)}
        <Line points={[...corners,corners[0]].map(point=>point.toArray())} color={tone==="bad"?"#e24b4a":"#1d9e75"} lineWidth={2.5}/>
        <Label at={eye.clone().add(new Vector3(0,0,14))} tone={tone}>Window clears the screen by {fmt(row.actual)} mm a side</Label>
      </group>;
    })}
    {!openings.length&&<Label at={[bounds.center.x,bounds.center.y,bounds.max.z+20]} tone={group.status==="FAIL"?"bad":"ok"}>{group.headline}</Label>}
  </>;
}

/** Each item falls along the path the passage check swept, breaks its beam, and lands in the bin, which fills. */
function ItemScene({project,revision,bounds,group,running}:Props) {
  const clock=useClock(SECONDS.item,running);
  const paths=group.rows.filter(row=>row.code==="CAD_ITEM_PASSAGE"&&row.scene);
  const beams=group.rows.filter(row=>row.code==="CAD_BEAM_PATH"&&Array.isArray(row.scene?.beam));
  const bin=group.rows.find(row=>row.code==="CAD_BIN_CAPACITY"&&Array.isArray(row.scene?.bin));
  const coins=useRef<(Mesh|null)[]>([]);
  const fill=useRef<Mesh>(null);
  const [lit,setLit]=useState<number[]>([]);
  useFrame(()=>{
    const hits:number[]=[];
    paths.forEach((row,index)=>{
      const coin=coins.current[index];if(!coin)return;
      const s=row.scene as {x:number;width:number;top:number;bottom:number};
      const start=index/Math.max(1,paths.length)*.5, local=Math.min(1,Math.max(0,(clock.current-start)/.45));
      // Free fall from above the slot; a failed passage stops where the sweep first met solid geometry.
      const end=row.status==="FAIL"?s.top-s.width:s.bottom+s.width/2;
      const z=s.top+s.width-(s.top+s.width-end)*local*local;
      coin.position.set(s.x,0,z);coin.visible=local>0&&local<1||row.status==="FAIL"&&local>0;
      beams.forEach((beam,b)=>{const line=beam.scene!.beam as number[][];
        if(Math.abs(line[0][0]-s.x)<1&&Math.abs(z-line[0][2])<s.width/2&&coin.visible)hits.push(b);});
    });
    setLit(old=>old.length===hits.length&&old.every((v,i)=>v===hits[i])?old:hits);
    if(fill.current&&bin){
      const [lo,hi]=bin.scene!.bin as number[][];
      const level=Math.max(.001,(hi[2]-lo[2])*.5*ease(clock.current));
      fill.current.scale.set(hi[0]-lo[0],hi[1]-lo[1],level);fill.current.position.set((lo[0]+hi[0])/2,(lo[1]+hi[1])/2,lo[2]+level/2);
    }
  });
  return <>
    <Floor z={bounds.min.z-1} size={Math.max(bounds.size.x,bounds.size.y)*4}/>
    <Parts project={project} revision={revision} look={ghost(revision,.2)}/>
    {paths.map((row,index)=>{const s=row.scene as {width:number;thickness:number};
      // On edge in its slot: faces along x, so it crosses the beam that runs along y.
      return <mesh key={index} ref={node=>{coins.current[index]=node;}} rotation-z={Math.PI/2}>
        <cylinderGeometry args={[s.width/2,s.width/2,s.thickness,40]}/>
        <meshStandardMaterial color={row.status==="FAIL"?"#e24b4a":"#d8b04f"} metalness={.35} roughness={.35}
          emissive="#5a4210" emissiveIntensity={.35}/></mesh>;})}
    {beams.map((beam,index)=>{const line=beam.scene!.beam as number[][];
      return <Line key={index} points={line as [number,number,number][]} color={lit.includes(index)?"#ffd166":"#e24b4a"}
        lineWidth={lit.includes(index)?6:2.5}/>;})}
    {bin&&<mesh ref={fill}><boxGeometry args={[1,1,1]}/><meshStandardMaterial color="#c9a34a" transparent opacity={.45} depthWrite={false}/></mesh>}
    <Label at={[bounds.center.x,bounds.center.y,bounds.max.z+bounds.size.z*.3]} tone={group.status==="FAIL"?"bad":"ok"}>{group.headline}</Label>
  </>;
}

/** Utilisation of the flexing part as a colour ramp, with a bending wobble scaled by the computed deflection. */
function FlexScene({project,revision,bounds,group,running}:Props) {
  const clock=useClock(SECONDS.snap,running);
  const row=group.rows.find(item=>item.status==="FAIL")??group.rows[0];
  const target=row?.component_id??"";
  const ratio=Number.isFinite(num(row?.actual))&&Number.isFinite(num(row?.expected))&&num(row?.expected)!==0
    ?num(row?.actual)/num(row?.expected):row?.status==="FAIL"?1.2:.6;
  const body=useRef<Group>(null);
  const [load,setLoad]=useState(0);
  useFrame(()=>{const t=Math.sin(clock.current*Math.PI);setLoad(t);if(body.current)body.current.rotation.y=-.04*t*Math.min(1.5,ratio);});
  const tint=new Color().lerpColors(OK,ratio>1?BAD:AMBER,Math.min(1,ratio*load));
  return <>
    <Floor z={bounds.min.z-1} size={Math.max(bounds.size.x,bounds.size.y)*4}/>
    <Parts project={project} revision={revision} look={id=>id===target?null:{opacity:target?.35:1}}/>
    {target&&<group ref={body}><Model project={project} revision={revision} id={target} look={{tint,glow:.3*load}}/></group>}
    <Label at={[bounds.max.x+20,bounds.center.y,bounds.max.z]} tone={group.status==="FAIL"?"bad":"ok"}>
      {row?`${fmt(row.actual)}${row.unit?` ${row.unit}`:""} of ${fmt(row.expected)}${row.unit?` ${row.unit}`:""} allowed`:group.headline}</Label>
  </>;
}

/** The assembly shakes through a sweep up to the computed resonance; sunlight ages the outer surface. */
function EnvironmentScene({project,revision,bounds,group,running}:Props) {
  const clock=useClock(SECONDS.vib,running);
  const body=useRef<Group>(null);
  const vib=group.rows.find(row=>row.code==="vibration_resonance");
  const uv=group.rows.find(row=>row.code==="uv_resistance");
  const [age,setAge]=useState(0);
  useFrame(()=>{
    const t=clock.current;
    if(body.current&&vib){const f=4+30*t;body.current.position.x=Math.sin(t*f*Math.PI*2)*Math.min(3,bounds.size.x*.02)*(1-t*.3);}
    if(uv)setAge(t);
  });
  const shell=housingId(revision);
  return <>
    <Floor z={bounds.min.z-1} size={Math.max(bounds.size.x,bounds.size.y)*4}/>
    {uv&&<directionalLight position={[bounds.max.x*3,-bounds.max.y*3,bounds.max.z*6]} intensity={1.2+1.5*age} color="#ffd27a"/>}
    <group ref={body}><Parts project={project} revision={revision}
      look={id=>id===shell&&uv?{tint:new Color("#ffffff").lerp(new Color(uv.status==="FAIL"?"#d9c28a":"#eef0ec"),age),opacity:1}:{}}/></group>
    {vib&&<Label at={[bounds.center.x,bounds.center.y,bounds.max.z+bounds.size.z*.35]} tone={vib.status==="FAIL"?"bad":"ok"}>
      First resonance {fmt(vib.actual)} {vib.unit??"Hz"} · needs {String(vib.expected??"")}</Label>}
    {uv&&<Label at={[bounds.center.x,bounds.center.y,bounds.min.z-bounds.size.z*.25]} tone={uv.status==="FAIL"?"bad":"ok"}>{uv.message}</Label>}
  </>;
}

/** The printed parts grow layer by layer; calipers show the real extents and the thinnest wall. */
function PrintScene({project,revision,bounds,group,running}:Props) {
  const clock=useClock(SECONDS.print,running);
  const plane=useMemo(()=>new Plane(new Vector3(0,0,-1),bounds.min.z),[bounds]);
  const clip=useMemo(()=>[plane],[plane]);
  const printed=new Set(revision.design.graph.components.filter(part=>part.printable).map(part=>part.id));
  useFrame(()=>{plane.constant=bounds.min.z+bounds.size.z*ease(clock.current/.75)+.01;});
  const wall=group.rows.find(row=>row.code==="wall_minimum"), extent=group.rows.find(row=>row.code==="extent_limit");
  const {min,max,size}=bounds, z=min.z-2;
  return <>
    <mesh position={[bounds.center.x,bounds.center.y,min.z-1.5]}><boxGeometry args={[size.x*1.6,size.y*1.6,2]}/>
      <meshStandardMaterial color="#2c3136" roughness={.8}/></mesh>
    <Parts project={project} revision={revision} look={id=>printed.has(id)?{clip}:null}/>
    <Line points={[[min.x,min.y-8,z],[max.x,min.y-8,z]]} color="#1f4fd1" lineWidth={2}/>
    <Line points={[[max.x+8,min.y,z],[max.x+8,max.y,z]]} color="#1f4fd1" lineWidth={2}/>
    <Line points={[[min.x-8,max.y+8,min.z],[min.x-8,max.y+8,max.z]]} color="#1f4fd1" lineWidth={2}/>
    <Label at={[bounds.center.x,min.y-16,z]}>{size.x.toFixed(1)} mm</Label>
    <Label at={[max.x+20,bounds.center.y,z]}>{size.y.toFixed(1)} mm</Label>
    <Label at={[min.x-20,max.y+8,bounds.center.z]}>{size.z.toFixed(1)} mm</Label>
    {(wall||extent)&&<Label at={[bounds.center.x,bounds.center.y,max.z+size.z*.3]} tone={group.status==="FAIL"?"bad":"ok"}>
      {[wall&&`Thinnest wall ${fmt(wall.actual)} mm (min ${fmt(wall.expected)} mm)`,extent&&`Size ${fmt(extent.actual)} mm (max ${fmt(extent.expected)} mm)`]
        .filter(Boolean).join(" · ")}</Label>}
  </>;
}

/** Current pulses along every wire; each end shows its pin's catalog voltage; a mismatched wire is red. */
function WireScene({project,revision,bounds,group,running}:Props) {
  const clock=useClock(SECONDS.wire,running);
  const [catalog,setCatalog]=useState<Catalog[]>([]);
  useEffect(()=>{api<Catalog[]>("/catalog").then(setCatalog).catch(()=>setCatalog([]));},[]);
  const parts=revision.manifest.components;
  const housing=useMemo(()=>housingBounds(parts as never,hardwareIds(revision)),[parts,revision]);
  const routes=useMemo(()=>wireRoutes(parts,revision.design.graph.connections,housing),[parts,revision,housing]);
  const kind=new Map(revision.design.graph.components.map(part=>[part.id,part.catalog_id]));
  const volts=(part:string,pin:string)=>{const value=catalog.find(item=>item.id===kind.get(part))?.pins?.[pin];
    return typeof value==="number"?`${value} V`:null;};
  const mismatch=group.rows.filter(row=>row.code==="SYS_WIRE_VOLTAGE"&&row.status==="FAIL").map(row=>row.message);
  const wrong=(a:string,b:string)=>mismatch.some(text=>text.includes(a)&&text.includes(b));
  const pulses=useRef<(Mesh|null)[]>([]);
  useFrame(()=>{routes.forEach((route,index)=>{const node=pulses.current[index];
    if(node)node.position.copy(route.curve.getPoint((clock.current*2+index*.137)%1));});});
  const budget=group.rows.filter(row=>row.code==="SYS_POWER_BUDGET"&&Number.isFinite(num(row.actual)));
  // One wire at a time is called out, mismatched wires first, about two a second.
  const badKey=(route:typeof routes[number])=>wrong(`${route.a.part}.${route.a.pin}`,`${route.b.part}.${route.b.pin}`);
  const order=useMemo(()=>[...routes].sort((x,y)=>Number(badKey(y))-Number(badKey(x))),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [routes,mismatch.join()]);
  const [focus,setFocus]=useState(0);
  useFrame(()=>{const next=Math.floor(clock.current*SECONDS.wire/.6)%Math.max(1,order.length);setFocus(old=>old===next?old:next);});
  const name=new Map(parts.map(part=>[part.id,part.name]));
  if(!routes.length)return <ElectricScene project={project} revision={revision} bounds={bounds} running={running}
    result={group.rows.find(row=>row.result)?.result}/>;
  const called=order[focus];
  return <>
    <Floor z={bounds.min.z-1} size={Math.max(bounds.size.x,bounds.size.y)*4}/>
    <Parts project={project} revision={revision} look={ghost(revision,.15)}/>
    {routes.map((route,index)=>{const bad=badKey(route),on=route===called;
      return <group key={route.index}>
        <Line points={route.curve.getPoints(48).map(point=>point.toArray())} color={bad?"#e24b4a":route.color}
          lineWidth={on?5:bad?4:2} transparent opacity={on||bad?1:.55}/>
        <mesh ref={node=>{pulses.current[index]=node;}}><sphereGeometry args={[1.3,10,10]}/>
          <meshStandardMaterial color="#fff3b0" emissive="#ffd166" emissiveIntensity={2}/></mesh>
      </group>;})}
    {called&&<Label at={called.middle} tone={badKey(called)?"bad":undefined}>
      {name.get(called.a.part)} {called.a.pin.toUpperCase()}{volts(called.a.part,called.a.pin)?` (${volts(called.a.part,called.a.pin)})`:""}
      {" → "}{name.get(called.b.part)} {called.b.pin.toUpperCase()}{volts(called.b.part,called.b.pin)?` (${volts(called.b.part,called.b.pin)})`:""}</Label>}
    {budget.length>0&&<Html fullscreen className="verify-overlay"><div className="verify-meter">
      {budget.map((row,index)=>{const share=Math.min(1.2,num(row.actual)/num(row.expected));
        return <div key={index}><span>{index===0?"USB supply":"3.3 V rail"} {fmt(row.actual)} / {fmt(row.expected)} mA</span>
          <b><i style={{width:`${Math.min(100,share*100)}%`,background:share>1?"#e24b4a":share>.8?"#ef9f27":"#1d9e75"}}/></b></div>;})}
    </div></Html>}
  </>;
}

/** The controller's pins light one by one as the firmware's pin map is matched against the design. */
function FirmwareScene({project,revision,bounds,group,running}:Props) {
  const clock=useClock(SECONDS.fw,running);
  const agreement=group.rows.find(row=>row.code==="FW_PIN_AGREEMENT");
  const map=agreement&&typeof agreement.actual==="object"&&agreement.actual?Object.entries(agreement.actual as Record<string,number>):[];
  const controller=revision.manifest.components.find(part=>Object.keys(part.pins??{}).some(pin=>/^gpio\d+$/.test(pin)));
  const tests=group.rows.find(row=>row.code==="FW_LOGIC_TESTS"),build=group.rows.find(row=>row.code==="FW_TARGET_BUILD");
  const steps=["FW_GENERATED","FW_SOURCE_CHECK","FW_LOGIC_TESTS","FW_TARGET_BUILD","FW_PIN_AGREEMENT"]
    .map(code=>group.rows.find(row=>row.code===code)).filter(Boolean) as Row[];
  const [t,setT]=useState(0);
  useFrame(()=>setT(clock.current));
  const partName=new Map(revision.manifest.components.map(part=>[part.id,part.name]));
  const names:Record<string,string>={FW_GENERATED:"Source generated",FW_SOURCE_CHECK:"main.cpp compiles",
    FW_LOGIC_TESTS:`${fmt(tests?.actual)} logic tests run on the computer`,FW_TARGET_BUILD:"ESP32 image built with PlatformIO",
    FW_PIN_AGREEMENT:"config.h pins match the wiring"};
  return <>
    <Floor z={bounds.min.z-1} size={Math.max(bounds.size.x,bounds.size.y)*4}/>
    <Parts project={project} revision={revision} look={id=>id===controller?.id?{}:{opacity:.15}}/>
    {controller&&map.map(([part,gpio],index)=>{const anchor=controller.pins?.[`gpio${gpio}`]?.[0];
      if(!anchor)return null;const on=t>.55+index/map.length*.4;
      // The newest pin to light is the one called out.
      const latest=on&&!(t>.55+(index+1)/map.length*.4&&index+1<map.length);
      return <group key={part}>
        <mesh position={anchor.p}><sphereGeometry args={[latest?2.2:1.6,12,12]}/>
          <meshStandardMaterial color={on?"#1d9e75":"#888780"} emissive={on?"#1d9e75":"#000000"} emissiveIntensity={on?1.2:0}/></mesh>
        {latest&&<Label at={new Vector3(...anchor.p).add(new Vector3(0,0,10))} tone="ok">
          GPIO{gpio} → {partName.get(part)??part}</Label>}
      </group>;})}
    <Html fullscreen className="verify-overlay"><div className="verify-steps">
      <ol>{steps.map((row,index)=>{const shown=t>index/steps.length*.6;
        return <li key={row.code} className={shown?row.status.toLowerCase():"waiting"}>
          {shown?row.status==="PASS"?"✓":"✕":"·"} {names[row.code]??row.code}
          {row.code==="FW_TARGET_BUILD"&&shown&&Number.isFinite(num(build?.actual))?
            ` (${(num(build?.actual)/1024).toFixed(0)} of ${(num(build?.expected)/1024).toFixed(0)} KB flash)`:""}</li>;})}</ol>
    </div></Html>
  </>;
}

/** While the job runs: the assembly turns slowly under a scanning plane. */
function ScanScene({project,revision,bounds,running}:Omit<Props,"group">) {
  const clock=useClock(4,running);
  const body=useRef<Group>(null);
  const scan=useRef<Mesh>(null);
  useFrame(()=>{
    if(body.current)body.current.rotation.z=clock.current*Math.PI*2*.25;
    if(scan.current)scan.current.position.z=bounds.min.z+bounds.size.z*(.5-.5*Math.cos(clock.current*Math.PI*2));
  });
  return <>
    <Floor z={bounds.min.z-1} size={Math.max(bounds.size.x,bounds.size.y)*4}/>
    <group ref={body} position={[bounds.center.x,bounds.center.y,0]}><group position={[-bounds.center.x,-bounds.center.y,0]}>
      <Parts project={project} revision={revision} look={()=>({})}/></group></group>
    <mesh ref={scan} position={[bounds.center.x,bounds.center.y,bounds.min.z]}>
      <boxGeometry args={[bounds.size.x*1.5,bounds.size.y*1.5,.4]}/>
      <meshStandardMaterial color="#2f7ff0" emissive="#2f7ff0" emissiveIntensity={.8} transparent opacity={.25} depthWrite={false}/></mesh>
  </>;
}

/* ---------------------------------------------------------------------------------------------------------------- */

const ICON={PASS:Check,FAIL:AlertTriangle,WARNING:AlertTriangle,PENDING:Clock,NONE:CircleDashed};
const WORD={PASS:"Passed",FAIL:"Failed",WARNING:"Warning",PENDING:"Needs a physical test",NONE:"Not part of this design"};

export function VerifyRun({project,revision,stage,running,failed,onClose}:{project:string;revision:Revision;
  stage:string|null;running:boolean;failed:string|null;onClose:()=>void}) {
  const groups=useMemo(()=>checkGroups(revision),[revision]);
  const playable=groups.filter(group=>group.status!=="NONE");
  const [index,setIndex]=useState(0);
  const [paused,setPaused]=useState(false);
  const [done,setDone]=useState(false);
  const [seen,setSeen]=useState<Set<Key>>(new Set());
  const bounds=useMemo(()=>boundsOf(revision),[revision]);
  const current=running?null:playable[index]??null;
  // A new result set (the verified revision arrives) restarts the run from the first family.
  useEffect(()=>{setIndex(0);setDone(false);setSeen(new Set());},[revision.id,running]);
  useEffect(()=>{if(current)setSeen(old=>old.has(current.key)?old:new Set(old).add(current.key));},[current]);
  useEffect(()=>{
    if(running||paused||!current||done)return;
    const timer=window.setTimeout(()=>{if(index+1<playable.length)setIndex(index+1);else setDone(true);},SECONDS[current.key]*1000);
    return ()=>window.clearTimeout(timer);
  },[running,paused,current,index,playable.length,done]);
  // Escape closes from anywhere. The listener is attached once and reads the latest onClose through a ref.
  const closeRef=useRef(onClose);
  useEffect(()=>{closeRef.current=onClose;});
  useEffect(()=>{
    const close=(event:KeyboardEvent)=>{if(event.key==="Escape")closeRef.current();};
    window.addEventListener("keydown",close);
    return ()=>window.removeEventListener("keydown",close);
  },[]);
  const span=Math.max(bounds.size.x,bounds.size.y,bounds.size.z,60);
  const drop=current?.key==="drop";
  const dropHeight=Math.min(Number(current?.rows.find(row=>row.result)?.result?.drop_height_mm??1220),Math.max(bounds.size.x,bounds.size.y)*3.5);
  const camera:[number,number,number]=drop?[dropHeight*.9,-dropHeight*1.3,dropHeight*.7]
    :[bounds.center.x+span*1.35,bounds.center.y-span*1.8,bounds.center.z+span*1.15];
  const props=current?{project,revision,bounds,group:current,running:!paused}:null;
  const result=current?.rows.find(row=>row.result)?.result;
  const tested={project,revision,bounds,result,running:!paused};
  const counts=playable.reduce<Record<string,number>>((acc,group)=>{acc[group.status]=(acc[group.status]??0)+1;return acc;},{});
  return <div className="test-lab verify-run" role="dialog" aria-modal="true" aria-label="Verification run"
    onKeyDown={event=>{if(event.key==="Escape"){event.stopPropagation();onClose();}}}>
    <header><h2>Verification run</h2>
      <span className="verify-stage" data-testid="verify-stage">{failed?`Verification stopped: ${failed}`:running?`${stage??"Starting"}…`:
        done?`Finished: ${counts.PASS??0} passed, ${counts.FAIL??0} failed, ${counts.PENDING??0} need a physical test`
        :current?`Showing ${index+1} of ${playable.length}: ${current.title}`:"No checks recorded for this revision"}</span>
      <div className="test-lab-actions">
        <button className="icon-button" aria-label={paused?"Play":"Pause"} disabled={running} onClick={()=>setPaused(!paused)}>
          {paused?<Play size={15}/>:<Pause size={15}/>}</button>
        <button className="icon-button" aria-label="Next check" disabled={running||index+1>=playable.length}
          onClick={()=>{setIndex(index+1);setDone(false);}}><SkipForward size={15}/></button>
        <button className="icon-button" aria-label="Replay from the start" disabled={running}
          onClick={()=>{setIndex(0);setDone(false);setSeen(new Set());setPaused(false);}}><RotateCcw size={15}/></button>
        <button className="icon-button" aria-label="Close verification run" onClick={onClose}><X size={17}/></button>
      </div></header>
    <div className="test-lab-stage" data-testid="verify-scene" data-scene={running?"scan":current?.key??"none"}>
      {(running||current)&&<Canvas key={running?"scan":`${current!.key}-${revision.id}`} gl={{localClippingEnabled:true}}
        camera={{position:camera,up:[0,0,1],fov:40,near:1,far:200000}}>
        <color attach="background" args={["#e3e8ec"]}/>
        <hemisphereLight args={["#e8f6f8","#1d2a2e",1.2]}/>
        <directionalLight position={[300,-200,900]} intensity={2.4}/>
        <Suspense fallback={<Html center className="lab-label">Loading parts</Html>}>
          {running&&<ScanScene project={project} revision={revision} bounds={bounds} running/>}
          {props&&current?.key==="fit"&&<FitScene {...props}/>}
          {props&&current?.key==="access"&&<AccessScene {...props}/>}
          {props&&current?.key==="item"&&<ItemScene {...props}/>}
          {props&&current?.key==="snap"&&<FlexScene {...props}/>}
          {props&&current?.key==="drop"&&<DropScene {...tested}/>}
          {props&&current?.key==="stress"&&<StressScene {...tested}/>}
          {props&&current?.key==="water"&&<WaterScene {...tested}/>}
          {props&&current?.key==="heat"&&<ElectricScene {...tested} heat/>}
          {props&&current?.key==="vib"&&<EnvironmentScene {...props}/>}
          {props&&current?.key==="print"&&<PrintScene {...props}/>}
          {props&&current?.key==="wire"&&<WireScene {...props}/>}
          {props&&current?.key==="fw"&&<FirmwareScene {...props}/>}
        </Suspense>
        <OrbitControls makeDefault target={[0,0,0].map((_,i)=>drop?[0,0,dropHeight/3][i]:bounds.center.toArray()[i]) as [number,number,number]}
          minDistance={span*.5} maxDistance={span*30}/>
      </Canvas>}
      {!running&&!current&&<p className="test-lab-empty">This revision has no recorded checks. Press Verify to run them.</p>}
    </div>
    <aside className="test-lab-result verify-list" aria-label="Checks">
      <ol>{groups.map(group=>{
        const shown=!running&&(seen.has(group.key)||done||group.status==="NONE");
        const status:Status|"WAIT"=running?(group.key===current?.key?"WAIT":"WAIT"):shown?group.status:"WAIT";
        const Icon=status==="WAIT"?CircleDashed:ICON[status];
        return <li key={group.key} className={`verify-item ${status.toLowerCase()} ${group.key===current?.key?"current":""}`}
          data-testid={`verify-${group.key}`} data-status={status}>
          <button disabled={running||group.status==="NONE"} onClick={()=>{const at=playable.findIndex(item=>item.key===group.key);
            if(at>=0){setIndex(at);setDone(false);setPaused(false);}}}>
            <Icon size={15} aria-hidden/><span><strong>{group.title}</strong>
              <small>{status==="WAIT"?(running?"Waiting for results":"Queued"):status==="NONE"?WORD.NONE:`${WORD[status]} · ${group.headline}`}</small></span>
          </button></li>;})}</ol>
      <small>Scenes show what each check measured on your parts; the motion is illustrative. Values come from the computed
        checks of this revision. Physical tests of printed samples are still required before release.</small>
    </aside>
  </div>;
}
