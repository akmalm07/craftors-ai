"use client";

import {useCallback, useEffect, useMemo, useRef, useState} from "react";
import {Pause, Play, RotateCcw} from "lucide-react";
import {playbackFor} from "@/lib/motion-study";
import type {MotionKeyframe, MotionPose, MotionStudy, Operation, Part, Vector} from "@/lib/api";
import {VectorFields} from "./properties";

const origin:MotionKeyframe={seconds:0,offset:[0,0,0],rotation:[0,0,0]};

export function MotionWorkspace({part,parts,studies,disabled,onPose,apply}:{
  part?:Part;parts:Part[];studies:MotionStudy[];disabled:boolean;
  onPose:(pose:MotionPose|null)=>void;apply:(op:Operation)=>void;
}) {
  const [kind,setKind]=useState<MotionStudy["kind"]>(studies.at(-1)?.kind??"animation");
  const [draft,setDraft]=useState<MotionStudy|null>(null);
  const [time,setTime]=useState(0);
  const [frameIndex,setFrameIndex]=useState<number|null>(null);
  const [playing,setPlaying]=useState(false);
  const [preview,setPreview]=useState(false);
  const timeRef=useRef(0);
  const seek=useCallback((value:number)=>{timeRef.current=value;setTime(value);},[]);
  const study=useMemo(()=>{
    if (!part) return null;
    if (draft?.kind===kind) return draft;
    const saved=studies.find(item=>item.kind===kind);
    if (saved) return saved;
    if (kind==="drop") return {kind,component_id:part.id,height_mm:80,restitution:.3} satisfies MotionStudy;
    return {kind,component_id:part.id,keyframes:[origin,{seconds:2,offset:[0,0,30],rotation:[0,0,90]}]} satisfies MotionStudy;
  },[draft,kind,part,studies]);
  const playback=useMemo(()=>study?playbackFor(study,parts):null,[study,parts]);
  const track=typeof playback==="string"?null:playback;
  const duration=track?.duration??0;

  useEffect(()=>{
    if (!playing||!duration) return;
    let frame=0;
    let start:number|undefined;
    const initial=timeRef.current>=duration?0:timeRef.current;
    seek(initial);
    const advance=(timestamp:number)=>{
      start??=timestamp;
      const next=Math.min(duration,initial+(timestamp-start)/1000);
      seek(next);
      if (next<duration) frame=requestAnimationFrame(advance);
      else setPlaying(false);
    };
    frame=requestAnimationFrame(advance);
    return ()=>cancelAnimationFrame(frame);
  },[playing,duration,seek]);
  useEffect(()=>{
    onPose(preview&&track?track.pose(Math.min(time,duration)):null);
  },[preview,track,time,duration,onPose]);
  useEffect(()=>()=>onPose(null),[onPose]);

  if (!part || !study) return <p className="panel-help">Select a CAD or hardware part to create a motion study.</p>;
  const index=study.kind==="animation"?(frameIndex??study.keyframes.length-1):0;
  const selectedFrame=study.kind==="animation"?study.keyframes[index]:null;
  function update(value:MotionStudy) {
    setDraft(value);
    setPlaying(false);
    seek(0);
    setPreview(false);
  }
  function updateKeyframe(values:Partial<MotionKeyframe>) {
    if (study?.kind!=="animation" || !selectedFrame) return;
    update({...study,keyframes:study.keyframes.map((frame,i)=>i===index?{...frame,...values}:frame)});
  }
  return <form className="motion-workbench" onSubmit={e=>{
    e.preventDefault();
    if (study!=null) apply({tool:"set_motion_study",motion:study});
  }}>
    <div className="motion-heading"><strong>{part.name}</strong>
      <label className="motion-type">Study <select aria-label="Study type" value={kind} onChange={e=>{
        setKind(e.target.value as MotionStudy["kind"]);setPlaying(false);seek(0);setPreview(false);setDraft(null);setFrameIndex(null);
      }}><option value="animation">Keyframe animation</option><option value="drop">Gravity drop</option></select></label>
      <button className="button" disabled={disabled||!!(study.kind==="animation"&&!track)}>Save study</button>
    </div>
    {study.kind==="animation"&&selectedFrame&&<div className="motion-keyframes">
      <label>Keyframe <select aria-label="Keyframe" value={index} onChange={e=>setFrameIndex(Number(e.target.value))}>
        {study.keyframes.map((frame,i)=><option key={i} value={i}>{i+1} · {Number.isFinite(frame.seconds)?frame.seconds.toFixed(2):"—"} s</option>)}
      </select></label>
      <button type="button" className="button" disabled={study.keyframes.length>=12||!track||study.keyframes.at(-1)!.seconds>=30}
        onClick={()=>{
          const last=study.keyframes.at(-1)!;
          update({...study,keyframes:[...study.keyframes,{...last,seconds:Math.min(30,last.seconds+1)}]});
          setFrameIndex(study.keyframes.length);
        }}>Add keyframe</button>
      <button type="button" className="button" disabled={index===0||study.keyframes.length<=2} onClick={()=>{
        update({...study,keyframes:study.keyframes.filter((_,i)=>i!==index)});
        setFrameIndex(Math.max(0,index-1));
      }}>Remove keyframe</button>
    </div>}
    <div className="motion-inputs">
      {study.kind==="animation"&&selectedFrame?<><VectorFields label="Offset (mm)" values={selectedFrame.offset} change={(offset:Vector)=>updateKeyframe({offset})}/>
        <VectorFields label="Rotation (°)" values={selectedFrame.rotation} change={(rotation:Vector)=>updateKeyframe({rotation})}/>
        <label>Time (s)<input type="number" required disabled={index===0}
          min={(study.keyframes[index-1]?.seconds??0)+.001} max={study.keyframes[index+1]?study.keyframes[index+1].seconds-.001:30} step="any"
          value={Number.isFinite(selectedFrame.seconds)?selectedFrame.seconds:""} onChange={e=>updateKeyframe({seconds:e.target.valueAsNumber})}/></label></>:
        study.kind==="drop"&&<><label>Lift (mm)<input type="number" required min={1} max={1000} step="any"
          value={Number.isFinite(study.height_mm)?study.height_mm:""} onChange={e=>update({...study,height_mm:e.target.valueAsNumber})}/></label>
          <label>Restitution<input type="number" required min={0} max={.9} step="any"
            value={Number.isFinite(study.restitution)?study.restitution:""} onChange={e=>update({...study,restitution:e.target.valueAsNumber})}/></label>
          <span className="motion-note">Gravity 9.81 m/s². Fixed obstacles and bounding-box contacts.</span></>}
    </div>
    <div className="motion-transport">
      <button type="button" className="icon-button" disabled={!track} title={playing?"Pause":"Play study"}
        aria-label={playing?"Pause":"Play study"} onClick={()=>{setPreview(true);setPlaying(value=>!value);}}>{playing?<Pause size={17}/>:<Play size={17}/>}</button>
      <button type="button" className="icon-button" disabled={!preview} title="Reset study" aria-label="Reset study"
        onClick={()=>{setPlaying(false);seek(0);setPreview(false);}}><RotateCcw size={16}/></button>
      <input type="range" aria-label="Motion timeline" min={0} max={duration||1} step=".01" disabled={!track}
        value={Math.min(time,duration)} onChange={e=>{setPreview(true);setPlaying(false);seek(e.target.valueAsNumber);}}/>
      <output aria-label="Playback time">{Math.min(time,duration).toFixed(2)} / {duration.toFixed(2)} s</output>
    </div>
    {typeof playback==="string"?<p className="motion-note">{playback}</p>:
      <p className="motion-note">{track?.contact
        ? `First contact: ${track.contact.name} · ${track.contact.seconds.toFixed(2)} s · ${track.contact.speed.toFixed(2)} m/s. Preview uses rigid bounds and excludes stress and deformation.`
        : "Keyframe playback previews motion through the assembly. Check fit and clearance separately with Verify."}</p>}
  </form>;
}
