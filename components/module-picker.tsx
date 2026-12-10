"use client";

import { useEffect, useMemo, useState } from "react";
import { BadgeCheck, Plus, Search } from "lucide-react";
import { api, type ModuleEntry, type Operation, type Part, type Vector } from "@/lib/api";

/** Faces a module can sit on. Rotation turns the module's outward -Z to the face's outward normal. */
const FACES = {
  floor: {label: "Underside", rotation: [0, 0, 0]},
  top: {label: "Top", rotation: [180, 0, 0]},
  left: {label: "Left wall (−X)", rotation: [0, 90, 0]},
  right: {label: "Right wall (+X)", rotation: [0, -90, 0]},
  front: {label: "Front wall (−Y)", rotation: [-90, 0, 0]},
  back: {label: "Back wall (+Y)", rotation: [90, 0, 0]},
} as const;
type Face = keyof typeof FACES;

/** The point on a face, offset by (u, v) along that face, in assembly millimeters. */
export function facePoint(bounds:[Vector,Vector], face:Face, u:number, v:number):Vector {
  const [lo, hi] = bounds;
  const c = lo.map((value, i) => (value + hi[i]) / 2) as Vector;
  const point: Record<Face, Vector> = {
    floor: [c[0] + u, c[1] + v, lo[2]], top: [c[0] + u, c[1] + v, hi[2]],
    left: [lo[0], c[1] + u, c[2] + v], right: [hi[0], c[1] + u, c[2] + v],
    front: [c[0] + u, lo[1], c[2] + v], back: [c[0] + u, hi[1], c[2] + v],
  };
  return point[face].map(value => Math.round(value * 100) / 100) as Vector;
}

/** Search the verified module library and add a module to a part of the current design. */
export function ModulePicker({parts,disabled,apply,printable}:{parts:Part[];disabled:boolean;
  apply:(operation:Operation)=>void;printable:Set<string>}) {
  const [query,setQuery]=useState("");
  const [results,setResults]=useState<ModuleEntry[]>([]);
  const [chosen,setChosen]=useState<ModuleEntry|null>(null);
  const hosts=useMemo(()=>parts.filter(part=>printable.has(part.id)&&part.world_bounds),[parts,printable]);
  const [host,setHost]=useState("");
  const [face,setFace]=useState<Face>("floor");
  const [u,setU]=useState(0);
  const [v,setV]=useState(0);
  const [status,setStatus]=useState("");
  useEffect(()=>{if(!host&&hosts.length)setHost(hosts[0].id);},[hosts,host]);
  useEffect(()=>{
    let active=true;
    const timer=setTimeout(()=>{
      api<ModuleEntry[]>(`/modules?q=${encodeURIComponent(query.trim())}&limit=8`)
        .then(rows=>{if(active){
          setResults(rows);setStatus(rows.length?"":"No modules match.");
          // A choice from an earlier search never carries over to results that no longer show it.
          setChosen(previous=>previous&&rows.some(row=>row.id===previous.id)?previous:null);
        }})
        .catch(error=>{if(active)setStatus((error as Error).message);});
    },200);
    return()=>{active=false;clearTimeout(timer);};
  },[query]);
  const target=hosts.find(part=>part.id===host);
  function add(event:React.FormEvent){
    event.preventDefault();
    if(!chosen||disabled) return;
    if(chosen.cuts_host&&!target){setStatus("Choose the part this module attaches to.");return;}
    const bounds=target?.world_bounds??[[0,0,0],[0,0,0]] as [Vector,Vector];
    apply({tool:"add_module",module_id:chosen.id,component_id:chosen.cuts_host?target!.id:null,
      position:facePoint(bounds,face,u,v),rotation:FACES[face].rotation});
  }
  return <form className="builder-catalog module-picker" onSubmit={add} aria-label="Add an engineering module">
    <label className="search"><Search size={14}/><input aria-label="Search modules" value={query} maxLength={200}
      placeholder="battery door, M3 insert, USB-C port…" onChange={event=>setQuery(event.target.value)}/></label>
    <ul className="module-results" role="listbox" aria-label="Modules">
      {results.map(row=><li key={row.id}><button type="button" role="option" aria-selected={chosen?.id===row.id}
        onClick={()=>setChosen(row)}><strong>{row.title}</strong>
        <small>{row.verified&&<><BadgeCheck size={12}/> Verified · </>}{row.summary}</small></button></li>)}
    </ul>
    {chosen&&<>
      {chosen.cuts_host&&<label>Attach to<select aria-label="Host part" value={host} onChange={event=>setHost(event.target.value)}>
        {hosts.map(part=><option key={part.id} value={part.id}>{part.name}</option>)}</select></label>}
      <label>Face<select aria-label="Face" value={face} onChange={event=>setFace(event.target.value as Face)}>
        {(Object.keys(FACES) as Face[]).map(key=><option key={key} value={key}>{FACES[key].label}</option>)}</select></label>
      <div className="module-offsets">
        <label>Offset along face (mm)<input type="number" step={1} value={u} aria-label="Offset along face"
          onChange={event=>setU(Number(event.target.value))}/></label>
        <label>Offset across face (mm)<input type="number" step={1} value={v} aria-label="Offset across face"
          onChange={event=>setV(Number(event.target.value))}/></label>
      </div>
      <p className="module-note">Needs a host wall of at least {chosen.host_wall_min_mm} mm. Its checks
        ({chosen.tests.length?chosen.tests.map(test=>test.title).join("; "):"geometry and design rules"}) run with the next build.</p>
    </>}
    {status&&<p role="status">{status}</p>}
    <button className="button full" disabled={disabled||!chosen}><Plus size={14}/>
      {chosen?`Add ${chosen.title}`:"Choose a module"}</button>
  </form>;
}
