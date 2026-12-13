"use client";

import { Canvas, type ThreeEvent, useFrame, useThree } from "@react-three/fiber";
import { AdaptiveDpr, GizmoHelper, GizmoViewport, Html, Line, OrbitControls, OrthographicCamera, PerspectiveCamera, TransformControls, useGLTF } from "@react-three/drei";
import { Component, type ReactNode, Suspense, useCallback, useDeferredValue, useEffect, useMemo, useRef, useState } from "react";
import { useReducedMotion } from "motion/react";
import { CatmullRomCurve3, Color, DoubleSide, Group, MathUtils, Mesh, MeshPhysicalMaterial, type Object3D, Plane, Spherical,
  TubeGeometry, Vector3 } from "three";
import { type OrbitControls as OrbitControlsImpl } from "three-stdlib";
import { asset, type Connection, type MotionPose, type PinAnchor, type PreviewPart, type Revision, type Vector } from "@/lib/api";
import { lifted, surfaceOf, surfacePath } from "@/lib/measure";
import { disposeFinish, type Finish, finishFor, finishMaterial, projectUV } from "@/lib/finish";
import { StudioEnvironment } from "@/components/studio";

type SceneProps = {
  project:string;revision:Revision|null;draftParts?:PreviewPart[];draftKey?:string;onDraftReady?:(url:string)=>void;
  hero?:boolean;exploded?:boolean;wire?:boolean;section?:boolean;orthographic?:boolean;
  view?:string;reset?:number;grid?:boolean;selected?:string|null;hidden?:string[];measure?:boolean;gizmo?:boolean;
  printPart?:string;orientation?:Vector;bed?:Vector;allParts?:boolean;
  motionPose?:MotionPose|null;
  measurePoints?:MeasurePick[];layer?:LayerCut|null;wiring?:boolean;
  onSelect?:(id:string)=>void;onMeasure?:(pick:MeasurePick)=>void;onMeasureResult?:(result:MeasureResult|null)=>void;
  onMove?:(id:string, position:Vector)=>void;
};
/** A picked point on a part, in viewer world coordinates (millimetres). */
export type MeasurePick={part:string;point:Vector};
export type MeasureResult={surface:number;straight:number;onSurface:boolean;points:number};
/** A cut through the assembly along one axis, in assembly millimetres. Everything beyond the cut is hidden. */
export type LayerCut={axis:"x"|"y"|"z";value:number;flip:boolean;xray:boolean};
type Internal={register:(id:string,object:Object3D|null)=>void;clipping:Plane[];hardware:Set<string>};

const degrees=(values:Vector)=>values.map(MathUtils.degToRad) as Vector;
const zero:Vector=[0,0,0];
const modelUsers=new Map<string,number>();

// Display models of catalog electronics name each node finish__label__rrggbb (craftors/visuals.py).
const VISUAL_FINISH:Record<string,Partial<MeshPhysicalMaterial>>={
  pcb:{roughness:.5,clearcoat:.35,clearcoatRoughness:.4},metal:{metalness:.9,roughness:.32},gold:{metalness:1,roughness:.24},
  plastic:{roughness:.58},glass:{roughness:.06,clearcoat:1,clearcoatRoughness:.04},
};
export function visualMaterial(name:string,{emissive,wire,clipping}:{emissive:number;wire:boolean;clipping:Plane[]}) {
  const [finish,,hex]=name.split("__");
  const color=new Color(/^[0-9a-f]{6}$/i.test(hex||"")?`#${hex}`:"#8a8f94");
  return new MeshPhysicalMaterial({color,side:DoubleSide,wireframe:wire,clippingPlanes:clipping,clipShadows:true,
    ...(VISUAL_FINISH[finish]??VISUAL_FINISH.plastic),...(emissive?{emissive:color,emissiveIntensity:emissive}:{})});
}

function CachedMesh({url,color,finish,selected,wire,clipping,visual,xray,onClick,onReady,register}:{url:string;color:string;finish:Finish;selected:boolean;wire:boolean;
  clipping:Plane[];visual:boolean;xray:boolean;onClick:(event:ThreeEvent<MouseEvent>)=>void;onReady?:(url:string)=>void;register?:(object:Object3D|null)=>void}) {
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
  // One clone per model for the life of the mesh: swapping the primitive's object (on selection, x-ray or a section
  // change) leaves react-three-fiber's click handling on the old object, and the part stops responding to clicks.
  const clone=useMemo(()=>scene.clone(true),[scene]);
  const variant=useMemo(()=>{
    const materials:MeshPhysicalMaterial[]=[];
    clone.traverse(object=>{
      if (!(object instanceof Mesh)) return;
      let material:MeshPhysicalMaterial;
      if(visual) material=visualMaterial(object.name||object.parent?.name||"",{emissive:selected?.22:0,wire,clipping});
      else {
        projectUV(object.geometry);
        material=finishMaterial({finish,color,emissive:selected?.22:0,wireframe:wire,clipping});
      }
      if(xray) Object.assign(material,{transparent:true,opacity:.16,depthWrite:false,transmission:0});
      object.material=material;
      materials.push(material);
    });
    return {clone,materials};
  },[clone,color,finish,selected,wire,clipping,visual,xray]);
  useEffect(()=>()=>variant.materials.forEach(disposeFinish),[variant]);
  useEffect(()=>{register?.(clone);return ()=>register?.(null);},[register,clone]);
  return <primitive object={clone} scale={1000} rotation-x={Math.PI/2} onClick={onClick}/>;
}

function VisualPart({part:incoming,props,index,scale,internal}:{part:PreviewPart;props:SceneProps;index:number;scale:number;internal:Internal}) {
  const deferred=useDeferredValue(incoming);
  const part=props.draftParts?deferred:incoming;
  const {hero,exploded,selected,wire,gizmo,printPart,orientation,onSelect,onMeasure,onMove}=props;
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
  const visual=!part.draftUrl&&!!part.visual;
  const url=part.draftUrl??asset(props.project,props.revision?.id??"",part.id,visual?"visual":"glb");
  const register=useCallback((object:Object3D|null)=>internal.register(id,object),[internal,id]);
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
      selected={isSelected&&!hero} wire={!!wire} clipping={internal.clipping} visual={visual} register={register}
      xray={(!!props.layer?.xray||(!!props.wiring&&!exploded&&!printPart))&&!internal.hardware.has(id)}
      onClick={event=>{
        event.stopPropagation();
        if (props.measure) onMeasure?.({part:id,point:[event.point.x,event.point.y,event.point.z]});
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
      <planeGeometry args={[w,d]}/><meshStandardMaterial color="#d8dee3" transparent opacity={.85}/>
    </mesh>
    <gridHelper args={[Math.max(w,d),Math.max(6,Math.round(Math.max(w,d)/10)),"#8d9aa6","#c3cbd2"]}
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
  const registry=useRef(new Map<string,Object3D>());
  const sectionPlane=useMemo(()=>new Plane(new Vector3(0,0,-1),0),[]);
  const layerPlane=useMemo(()=>new Plane(new Vector3(0,-1,0),0),[]);
  const layerOn=!!props.layer&&!printPart;
  const internal=useMemo<Internal>(()=>({
    register:(id,object)=>{if(object)registry.current.set(id,object);else registry.current.delete(id);},
    clipping:[...(props.section?[sectionPlane]:[]),...(layerOn?[layerPlane]:[])],
    hardware:new Set((revision?.design.graph.components??[]).filter(c=>c.shape==="hardware").map(c=>c.id)),
  }),[props.section,layerOn,sectionPlane,layerPlane,revision]);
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
      {!printPart && grid && <gridHelper args={[span*5,44,"#a9b4bf","#cfd6dc"]} position-y={exploded?-span*.102:-.25}/>}
      {printPart && bed && <Plate bed={bed}/>}
      <Suspense fallback={<Html center><span className="scene-loader">Loading CAD geometry</span></Html>}>
        <group position-y={printHeight} rotation-x={-Math.PI/2}>
          {visible.map((part,index)=><VisualPart key={part.id} part={part} index={index} props={props} scale={span} internal={internal}/>)}
          {props.wiring&&!exploded&&!printPart&&!props.draftParts&&<Wiring parts={visible} connections={revision?.design.graph.connections??[]}
            clipping={internal.clipping} housing={housingBounds(visible,internal.hardware)}/>}
        </group>
      </Suspense>
      <LayerPlane plane={layerPlane} layer={props.layer??null}/>
      {props.measure&&!!props.measurePoints?.length&&<Measurement picks={props.measurePoints} registry={registry} span={span}
        onResult={props.onMeasureResult}/>}
      <OrbitControls ref={controls} makeDefault regress enableDamping dampingFactor={.09} rotateSpeed={.66}
        enablePan={!hero} zoomToCursor={!hero} minDistance={hero?span*.60:span*.05} maxDistance={span*6} />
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



/** Moves the shared cut plane without rebuilding materials. Assembly axes map to viewer axes: x to x, y to -z, z to y. */
function LayerPlane({plane,layer}:{plane:Plane;layer:LayerCut|null}) {
  const invalidate=useThree(state=>state.invalidate);
  useEffect(()=>{
    if(!layer)return;
    const keep=layer.flip?-1:1;  // Keep the side at or below the cut, or above it when flipped.
    const normal=layer.axis==="x"?new Vector3(-1,0,0):layer.axis==="z"?new Vector3(0,-1,0):new Vector3(0,0,1);
    plane.set(normal.multiplyScalar(keep),keep*layer.value);
    invalidate();
  },[plane,layer,invalidate]);
  return null;
}

/** Surface paths between consecutive picks, drawn on the parts; straight chords are shown faint for comparison. */
function Measurement({picks,registry,span,onResult}:{picks:MeasurePick[];registry:React.RefObject<Map<string,Object3D>>;span:number;
  onResult?:(result:MeasureResult|null)=>void}) {
  const result=useMemo(()=>{
    const surfaces=new Map<string,ReturnType<typeof surfaceOf>>();
    const surface=(id:string)=>{
      if(!surfaces.has(id)){const object=registry.current.get(id);surfaces.set(id,object?surfaceOf(object):null);}
      return surfaces.get(id)!;
    };
    const points=picks.map(pick=>new Vector3(...pick.point));
    const paths:Vector3[][]=[];
    let length=0, straight=0, onSurface=true;
    for(let i=1;i<picks.length;i++){
      const [a,b]=[points[i-1],points[i]];
      straight+=a.distanceTo(b);
      const body=picks[i-1].part===picks[i].part?surface(picks[i].part):null;
      if(!body){paths.push([a,b]);length+=a.distanceTo(b);onSurface=false;continue;}
      const path=surfacePath(body,a,b);
      length+=path.length;onSurface&&=path.onSurface;
      paths.push(lifted(body,path.points,Math.max(.12,span*.0015)));
    }
    return {points,paths,summary:picks.length>1?{surface:length,straight,onSurface,points:picks.length}:null};
  },[picks,registry,span]);
  useEffect(()=>{onResult?.(result.summary);},[result,onResult]);
  useEffect(()=>()=>onResult?.(null),[onResult]);
  const radius=Math.max(.5,span*.007);
  return <group>
    {result.points.map((point,i)=><mesh key={i} position={point} renderOrder={10}>
      <sphereGeometry args={[radius,18,12]}/><meshBasicMaterial color="#ff6b1a" depthTest={false}/></mesh>)}
    {result.paths.map((path,i)=><Line key={`s${i}`} points={path} color="#ff6b1a" lineWidth={3.2}/>)}
    {result.points.slice(1).map((point,i)=><Line key={`c${i}`} points={[result.points[i],point]} color="#5b6670"
      lineWidth={1} dashed dashSize={span*.012} gapSize={span*.008} transparent opacity={.55} depthTest={false}/>)}
  </group>;
}

// Jumper colours by net, following common practice: black ground, red 5 V, orange 3.3 V, blue SDA, yellow SCL.
export function wireColor(pins:string[]) {
  if(pins.includes("gnd"))return "#1b1b1b";
  if(pins.includes("vin"))return "#d6312b";
  if(pins.some(pin=>["v3v3","vcc","positive"].includes(pin)))return "#f08a24";
  if(pins.includes("sda"))return "#2f7ff0";
  if(pins.includes("scl"))return "#e6c414";
  return "#24a865";
}

/** The inside of the largest non-electronic part (the housing), shrunk by a wall, so wires route within it. */
export function housingBounds(parts:PreviewPart[],hardware:Set<string>):[Vector3,Vector3]|null {
  const shells=parts.filter(part=>!hardware.has(part.id)&&part.world_bounds);
  if(!shells.length)return null;
  const volume=(part:PreviewPart)=>part.world_bounds![1].reduce((v,hi,i)=>v*(hi-part.world_bounds![0][i]),1);
  const [lo,hi]=shells.reduce((a,b)=>volume(b)>volume(a)?b:a).world_bounds!;
  return [new Vector3(...lo).addScalar(3),new Vector3(...hi).subScalar(3)];
}

/** Each connection as a jumper wire from pin to pin, leaving each pin along its own direction and staying inside the
 * housing between them. Routes are illustrative: they show what connects to what, not a measured harness path. */
export type WireRoute={index:number;label:string;color:string;curve:CatmullRomCurve3;middle:Vector3;
  a:{part:string;pin:string};b:{part:string;pin:string}};
/** Pin-to-pin routes for every connection whose two pins have stored anchors (revisions compiled at craftors-13+). */
export function wireRoutes(parts:Pick<PreviewPart,"id"|"name"|"pins">[],connections:Connection[],
  housing:[Vector3,Vector3]|null):WireRoute[] {
    const byId=new Map(parts.map(part=>[part.id,part]));
    const used=new Map<string,number>();
    const take=(part:string,pin:string):PinAnchor|null=>{
      const anchors=byId.get(part)?.pins?.[pin];
      if(!anchors?.length)return null;
      const key=`${part}:${pin}`, index=used.get(key)??0;
      used.set(key,index+1);
      return anchors[index%anchors.length];
    };
    return connections.flatMap((connection,index)=>{
      const a=take(connection.component_a,connection.pin_a), b=take(connection.component_b,connection.pin_b);
      if(!a||!b)return [];
      const start=new Vector3(...a.p), end=new Vector3(...b.p);
      const reach=Math.min(10,Math.max(3,start.distanceTo(end)*.12));
      const inside=(point:Vector3)=>housing?point.clamp(housing[0],housing[1]):point;
      const out=inside(start.clone().addScaledVector(new Vector3(...a.d),reach));
      const into=inside(end.clone().addScaledVector(new Vector3(...b.d),reach));
      const middle=inside(out.clone().add(into).multiplyScalar(.5).setZ(Math.max(out.z,into.z)+3));
      const curve=new CatmullRomCurve3([start,out,middle,into,end],false,"centripetal");
      const label=`${byId.get(connection.component_a)?.name??connection.component_a} ${connection.pin_a.toUpperCase()} → `+
        `${byId.get(connection.component_b)?.name??connection.component_b} ${connection.pin_b.toUpperCase()}`;
      return [{index,label,color:wireColor([connection.pin_a,connection.pin_b]),curve,middle:curve.getPoint(.5),
        a:{part:connection.component_a,pin:connection.pin_a},b:{part:connection.component_b,pin:connection.pin_b}}];
    });
}

function Wiring({parts,connections,clipping,housing}:{parts:PreviewPart[];connections:Connection[];clipping:Plane[];
  housing:[Vector3,Vector3]|null}) {
  const [hover,setHover]=useState<number|null>(null);
  const wires=useMemo(()=>wireRoutes(parts,connections,housing)
    .map(route=>({...route,geometry:new TubeGeometry(route.curve,64,.55,8,false)})),
  // eslint-disable-next-line react-hooks/exhaustive-deps
  [parts,connections]);  // housing is derived from parts on every render.
  useEffect(()=>()=>wires.forEach(wire=>wire.geometry.dispose()),[wires]);
  return <group name="wiring" userData={{wires:wires.length}}>
    {wires.map(wire=><mesh key={wire.index} geometry={wire.geometry}
      onPointerOver={event=>{event.stopPropagation();setHover(wire.index);}} onPointerOut={()=>setHover(null)}>
      <meshPhysicalMaterial color={wire.color} roughness={.42} clearcoat={.4} clippingPlanes={clipping}
        emissive={wire.color} emissiveIntensity={hover===wire.index?.45:0}/>
    </mesh>)}
    {wires.filter(wire=>wire.index===hover).map(wire=><Html key="label" position={wire.middle} center>
      <span className="wire-label">{wire.label}</span></Html>)}
  </group>;
}
