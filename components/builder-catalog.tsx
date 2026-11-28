"use client";

import {useEffect, useState} from "react";
import {Plus} from "lucide-react";
import {api, type Catalog, type Operation, type Part} from "@/lib/api";

export function BuilderCatalog({disabled,parts,apply}:{
  disabled:boolean;parts:Part[];apply:(operation:Operation)=>void;
}) {
  const [catalog,setCatalog]=useState<Catalog[]>([]);
  const [selected,setSelected]=useState("");
  const [status,setStatus]=useState("Loading components…");
  useEffect(()=>{
    let active=true;
    api<Catalog[]>("/catalog").then(items=>{
      if (active) {setCatalog(items);setStatus("");}
    }).catch(error=>{if (active) setStatus(error.message);});
    return ()=>{active=false;};
  },[]);
  const entry=catalog.find(item=>item.id===selected);
  return <form className="builder-catalog" onSubmit={event=>{
    event.preventDefault();
    if (!entry || disabled) return;
    const maxX=Math.max(0,...parts.map(part=>part.world_bounds?.[1][0]??part.position[0]+part.stats.bounds[0]/2));
    apply({tool:"place_hardware_component",catalog_id:entry.id,position:[parts.length?Math.min(1950,maxX+entry.dimensions[0]/2+12):0,0,0]});
  }}>
    <label>Catalog component<select aria-label="Catalog component" value={selected} onChange={event=>setSelected(event.target.value)} required>
      <option value="" disabled>Choose a component</option>
      {catalog.map(item=><option key={item.id} value={item.id}>{item.name}</option>)}
    </select></label>
    {status&&<p role="status">{status}</p>}
    {entry&&<p>{entry.dimensions.join(" × ")} mm · {entry.category}</p>}
    <button className="button full" disabled={disabled||!entry}><Plus size={14}/> Place hardware</button>
  </form>;
}
