"use client";

import { Canvas, type ThreeEvent, useFrame, useThree } from "@react-three/fiber";
import { AdaptiveDpr, GizmoHelper, GizmoViewport, Html, OrbitControls, OrthographicCamera, PerspectiveCamera, TransformControls, useGLTF } from "@react-three/drei";
import { Component, type ReactNode, Suspense, useCallback, useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import { useReducedMotion } from "motion/react";
import { Group, MathUtils, Mesh, type MeshPhysicalMaterial, Plane, Spherical, Vector3 } from "three";
import { type OrbitControls as OrbitControlsImpl } from "three-stdlib";
import { asset, type MotionPose, type PreviewPart, type Revision, type Vector } from "@/lib/api";
import { disposeFinish, type Finish, finishFor, finishMaterial, projectUV } from "@/lib/finish";
import { StudioEnvironment } from "@/components/studio";

type SceneProps = {
  project:string;revision:Revision|null;draftParts?:PreviewPart[];draftKey?:string;onDraftReady?:(url:string)=>void;
  hero?:boolean;exploded?:boolean;wire?:boolean;section?:boolean;orthographic?:boolean;
  view?:string;reset?:number;grid?:boolean;selected?:string|null;hidden?:string[];measure?:boolean;gizmo?:boolean;
  printPart?:string;orientation?:Vector;bed?:Vector;allParts?:boolean;
  motionPose?:MotionPose|null;
  onSelect?:(id:string)=>void;onMeasure?:(point:Vector)=>void;onMove?:(id:string, position:Vector)=>void;
};

const degrees=(values:Vector)=>values.map(MathUtils.degToRad) as Vector;
const zero:Vector=[0,0,0];
const modelUsers=new Map<string,number>();

function CachedMesh({url,color,finish,selected,wire,section,onClick,onReady}:{url:string;color:string;finish:Finish;selected:boolean;wire:boolean;
  section:boolean;onClick:(event:ThreeEvent<MouseEvent>)=>void;onReady?:(url:string)=>void}) {
  const {scene}=useGLTF(url);
  useEffect(()=>{onReady?.(url);},[onReady,url]);
  useEffect(()=>{
    modelUsers.set(url,(modelUsers.get(url)||0)+1);
    return ()=>{
      modelUsers.set(url,(modelUsers.get(url)||1)-1);
      window.setTimeout(()=>{
        if(modelUsers.get(url)!==0)return;
        modelUsers.delete(url);
        useGLTF.clear(url);
        scene.traverse(object=>{
          if(object instanceof Mesh){
            object.geometry.dispose();
            const materials=Array.isArray(object.material)?object.material:[object.material];
            materials.forEach(material=>material.dispose());
          }
        });
      },250);
    };
  },[scene,url]);
  const clipping=useMemo(()=>new Plane(new Vector3(0,0,-1),0),[]);
  const variant=useMemo(()=>{
    const clone=scene.clone(true);
    const materials:MeshPhysicalMaterial[]=[];
    clone.traverse(object=>{
      if (!(object instanceof Mesh)) return;
      projectUV(object.geometry);
      const material=finishMaterial({finish,color,emissive:selected?.22:0,wireframe:wire,clipping:section?[clipping]:[]});
      object.material=material;
      materials.push(material);
    });
    return {clone,materials};
  },[scene,color,finish,selected,wire,section,clipping]);
  useEffect(()=>()=>variant.materials.forEach(disposeFinish),[variant]);
  return <primitive object={variant.clone} scale={1000} rotation-x={Math.PI/2} onClick={onClick}/>;
}

function VisualPart({part:incoming,props,index,scale}:{part:PreviewPart;props:SceneProps;index:number;scale:number}) {
  const deferred=useDeferredValue(incoming);
  const part=props.draftParts?deferred:incoming;
  const {hero,exploded,selected,wire,section,gizmo,printPart,orientation,onSelect,onMeasure,onMove}=props;
  const reduced=useReducedMotion();
  const invalidate=useThree(state=>state.invalidate);
  const group=useRef<Group>(null);
  const reveal=useRef<Group>(null);
  const animation=useRef(1);
  const [dragging,setDragging]=useState(false);
  const id=part.id;
  const preview=props.motionPose?.part===id?props.motionPose:null;
  const color=hero&&id==="base"?"#44837e":hero&&id==="lid"?"#84c3ba":part.color;
  const isSelected=selected===id;
  const isScrew=id.startsWith("screw-");
  const isLayer=id==="lid";
  const isBase=id==="base";
  const url=part.draftUrl??asset(props.project,props.revision?.id??"",part.id,"glb");
  const material=props.revision?.design.graph.components.find(c=>c.id===id)?.material;
  const finish=finishFor(material,part.name,id);
  const target=useMemo(()=>{
    if(printPart) return new Vector3(0,0,0);
    const [x,y,z]=part.position;
    if (!exploded) return new Vector3(x,y,z);
    if(isLayer) return new Vector3(x,y,z+scale*.40);
    if(isBase) return new Vector3(x,y,z-scale*.10);
    if(isScrew) return new Vector3(x*1.08,y*1.08,z+scale*.53+(index%2)*3);
    return new Vector3(x*1.15,y*1.15,z+scale*(id==="sensor"?.27:.15));
  },[printPart,part.position,exploded,isLayer,isBase,isScrew,scale,index,id]);
  useFrame((_state,dt)=>{
    if(reveal.current && animation.current<1){
      animation.current=Math.min(1,animation.current+dt/.42);
      const remaining=Math.pow(1-animation.current,3);
      reveal.current.scale.setScalar(1-.075*remaining);
      reveal.current.position.z=11*remaining;
      if(animation.current<1)invalidate();
    }
    if (!group.current||dragging) return;
    if(preview) group.current.position.set(target.x+preview.offset[0],target.y+preview.offset[1],target.z+preview.offset[2]);
    else if(reduced) group.current.position.copy(target);
    else if(group.current.position.distanceTo(target)>.01){
      group.current.position.lerp(target,1-Math.exp(-8*Math.min(dt,.04)));
      invalidate();
    }
    else group.current.position.copy(target);
  });
  useEffect(()=>invalidate(),[target,preview,invalidate]);
  const revealDraft=useCallback((node:Group|null)=>{
    reveal.current=node;
    if(node&&part.draftUrl&&!reduced){
      animation.current=0;
      node.position.z=11;
      node.scale.setScalar(.925);
      invalidate();
    }
  },[part.draftUrl,reduced,invalidate]);
  const rotation=degrees(printPart ? orientation||zero : part.rotation.map((value,i)=>value+(preview?.rotation[i]??0)) as Vector);
  const geometry=<group key={url} ref={revealDraft}>
    <CachedMesh url={url} color={color} finish={finish} onReady={part.draftUrl?props.onDraftReady:undefined}
      selected={isSelected&&!hero} wire={!!wire} section={!!section}
      onClick={event=>{
        event.stopPropagation();
        if (props.measure) onMeasure?.([event.point.x,-event.point.z,event.point.y]);
        else onSelect?.(id);
      }}/></group>;
  const object=<group ref={group} position={part.position} rotation={[...rotation,"ZYX"]}>
    {props.draftParts?<Suspense fallback={null}>{geometry}</Suspense>:geometry}
  </group>;
  if (!hero && gizmo && isSelected && !exploded && !printPart && !preview) return <TransformControls
    size={0.75} mode="translate" space="local" onMouseDown={()=>setDragging(true)} onMouseUp={()=>{
      setDragging(false);
      if (group.current) {
        const position=group.current.position.toArray() as Vector;
        if(position.some((value,i)=>Math.abs(value-part.position[i])>.01)) onMove?.(id,position);
      }
    }}>{object}</TransformControls>;
  return object;
}

function Rig({controls,span,center,hero,view,reset,exploded,print}:{controls:React.RefObject<OrbitControlsImpl|null>;span:number;center:Vector;
  hero:boolean;view:string;reset:number;exploded:boolean;print:boolean}) {
  const {camera,invalidate,size}=useThree();
  const motion=useRef(true);
  const reduced=useReducedMotion();
  const [x,y,z]=center;
  const target=useMemo(()=>new Vector3(print||hero?0:x,print?0:hero?span*.08:exploded?z+span*.13:z,print||hero?0:-y),
    [x,y,z,hero,span,exploded,print]);
  const narrow=Math.max(1,.94*size.height/Math.max(1,size.width));
  const destination=useMemo(()=>{
    const direction=view==="Top"?[0,2.12,0.001]:view==="Front"?[0,.04,2.1]:view==="Right"?[2.1,.04,0]:
      hero?[1.34,.98,1.51]:exploded?[1.38,1.10,1.70]:[1.12,.91,1.44];
    const margin=hero||print||exploded?1:1.13;
    return new Vector3(...direction as Vector).multiplyScalar(span*narrow*margin).add(target);
  },[view,span,target,hero,exploded,print,narrow]);
  useEffect(()=>{motion.current=true;invalidate();},[destination,reset,camera,invalidate]);
  useFrame((_state,dt)=>{
    if(!controls.current || !motion.current) return;
    const ratio=reduced?1:1-Math.exp(-9*Math.min(dt,.04));
    camera.position.lerp(destination,ratio);
    controls.current.target.lerp(target,ratio);
    controls.current.update();
    if(camera.position.distanceTo(destination)<0.05) motion.current=false;
    else invalidate();
  });
  useEffect(()=>{
    const control=controls.current;
    if(!control) return;
    const pause=()=>{motion.current=false;};
    control.addEventListener("start",pause);
    return ()=>control.removeEventListener("start",pause);
  },[controls,camera]);
  return null;
}

function Plate({bed}:{bed:Vector}) {
  const [w,d]=bed;
  return <group position={[0,-.25,0]}>
    <mesh rotation-x={-Math.PI/2}>
      <planeGeometry args={[w,d]}/><meshStandardMaterial color="#23383e" transparent opacity={.78}/>
    </mesh>
    <gridHelper args={[Math.max(w,d),Math.max(6,Math.round(Math.max(w,d)/10)),"#719097","#3b525a"]}
      scale={[w/Math.max(w,d),1,d/Math.max(w,d)]} position-y={.1}/>
  </group>;
}

class SceneBoundary extends Component<{children:ReactNode; resetKey?:string}, {failed:boolean;resetKey?:string}> {
  state:{failed:boolean;resetKey?:string}={failed:false};
  static getDerivedStateFromError(){return {failed:true};}
  static getDerivedStateFromProps(props:{resetKey?:string},state:{resetKey?:string}){
    return props.resetKey!==state.resetKey?{failed:false,resetKey:props.resetKey}:null;
  }
  render(){return this.state.failed?<div className="scene-fallback">The 3D preview could not load. CAD downloads are still available.</div>:this.props.children;}
}

export default function Scene(props:SceneProps) {
  const {revision,hero,hidden,printPart,orientation,bed,orthographic,view,reset,grid,exploded}=props;
  const controls=useRef<OrbitControlsImpl>(null);
  const parts=props.draftParts??revision?.manifest.components??[];
  const visible=useMemo(()=>parts.filter(p=>printPart?p.id===printPart:!hidden?.includes(p.id)),[parts,printPart,hidden]);
  const {center,extent}=useMemo(()=>{
    if (!visible.length) return {center:zero,extent:0};
    const boxes=visible.map(part=>part.world_bounds??[
      part.position.map((value,i)=>i===2?value:value-part.stats.bounds[i]/2),
      part.position.map((value,i)=>value+part.stats.bounds[i]/(i===2?1:2)),
    ]);
    const minimum=[0,1,2].map(i=>Math.min(...boxes.map(box=>box[0][i])));
    const maximum=[0,1,2].map(i=>Math.max(...boxes.map(box=>box[1][i])));
    return {center:minimum.map((value,i)=>(value+maximum[i])/2) as Vector,
      extent:Math.max(...maximum.map((value,i)=>value-minimum[i]))};
  },[visible]);
  const span=Math.max(50,(props.motionPose?.reach??0)*1.2,...(printPart && bed?bed.slice(0,2):[]),...parts.flatMap(p=>p.stats.bounds.map((size,i)=>
    Math.abs(p.position[i])*.65+size)),hero||printPart?0:extent);
  const printHeight=useMemo(()=>{
    if (!printPart) return 0;
    // The preview uses a rotated bounding box. The exported mesh is placed using the exact rotated vertices.
    const part=visible[0];
    if (!part) return 0;
    const [w,d,h]=part.stats.bounds;
    const rot=degrees(orientation||zero);
    const shape=new Vector3(0,0,0);
    const corners=[-w/2,w/2].flatMap(x=>[-d/2,d/2].flatMap(y=>[0,h].map(z=>{
      const point=shape.set(x,y,z);
      point.applyAxisAngle(new Vector3(1,0,0),rot[0]).applyAxisAngle(new Vector3(0,1,0),rot[1]).applyAxisAngle(new Vector3(0,0,1),rot[2]);
      return point.z;
    })));
    return -Math.min(...corners);
  },[printPart,visible,orientation]);
  return <SceneBoundary resetKey={props.draftKey??revision?.id}>
    <Canvas frameloop="demand" dpr={[1,hero?1.55:1.5]} performance={{min:.7,debounce:240}}
      gl={{alpha:true,antialias:true,localClippingEnabled:true}}
      camera={{position:[span,span,span],fov:38,near:.1,far:20000}}
      fallback={<div className="scene-fallback">WebGL is unavailable in this browser.</div>}
      role="region" tabIndex={0} aria-keyshortcuts="ArrowLeft ArrowRight ArrowUp ArrowDown"
      aria-label={hero?"Interactive CAD model. Use arrow keys to orbit.":"Interactive CAD viewport. Use arrow keys to orbit."}
      onKeyDown={event=>{
        const orbit=controls.current;
        if(!orbit||!["ArrowLeft","ArrowRight","ArrowUp","ArrowDown"].includes(event.key))return;
        event.preventDefault();
        const position=orbit.object.position;
        const spherical=new Spherical().setFromVector3(position.clone().sub(orbit.target));
        if(event.key==="ArrowLeft")spherical.theta-=.18;
        if(event.key==="ArrowRight")spherical.theta+=.18;
        if(event.key==="ArrowUp")spherical.phi-=.18;
        if(event.key==="ArrowDown")spherical.phi+=.18;
        spherical.phi=MathUtils.clamp(spherical.phi,.07,Math.PI-.07);
        orbit.dispatchEvent({type:"start",target:orbit});
        position.setFromSpherical(spherical).add(orbit.target);
        orbit.update();
      }}>
      {orthographic?<FittedOrthographic span={span} exploded={!!exploded}/>:
        <PerspectiveCamera makeDefault position={[span,span,span]} fov={hero?38:39} near={.1} far={20000}/>}
      <AdaptiveDpr/>
      <StudioEnvironment intensity={.9}/>
      <hemisphereLight args={["#f3f6f7","#1d2426",.6]}/>
      <directionalLight position={[-95,180,125]} intensity={2.4} color="#fff7ee"/>
      <directionalLight position={[135,35,-70]} intensity={1.1} color="#dbe9ff"/>
      {!printPart && grid && <gridHelper args={[span*5,44,"#546c73","#2a3b42"]} position-y={exploded?-span*.102:-.25}/>}
      {printPart && bed && <Plate bed={bed}/>}
      <Suspense fallback={<Html center><span className="scene-loader">Loading CAD geometry</span></Html>}>
        <group position-y={printHeight} rotation-x={-Math.PI/2}>
          {visible.map((part,index)=><VisualPart key={part.id} part={part} index={index} props={props} scale={span}/>)}
        </group>
      </Suspense>
      <OrbitControls ref={controls} makeDefault regress enableDamping dampingFactor={.09} rotateSpeed={.66}
        enablePan={!hero} minDistance={span*.60} maxDistance={span*6} />
      <Rig controls={controls} hero={!!hero} span={span} center={center} view={view||"Isometric"} reset={reset||0} exploded={!!exploded} print={!!printPart}/>
      {!hero&&<GizmoHelper alignment="bottom-right" margin={[62,62]}>
        <GizmoViewport labels={["X","Z","−Y"]} axisColors={["#ed9a8d","#8db9ec","#80e2b4"]} labelColor="#081215"/>
      </GizmoHelper>}
    </Canvas>
  </SceneBoundary>;
}

function FittedOrthographic({span,exploded}:{span:number;exploded:boolean}) {
  const {width,height}=useThree(state=>state.size);
  const zoom=Math.max(50,Math.min(width,height))/(span*(exploded?1.65:1.24));
  return <OrthographicCamera makeDefault position={[span,span,span]} zoom={zoom} near={.1} far={20000}/>;
}

