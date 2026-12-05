"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { ArrowRight, BadgeCheck, Library, Search } from "lucide-react";
import { ApiError, api, guest, json, type LibraryHit, type LimitDetail, type Project, type Session } from "@/lib/api";

/** Search published designs and start a new project from a verified one. */
export default function DesignLibrary({session,refreshSession,onError,onLimit}:{session:Session|null;
  refreshSession:()=>Promise<Session|null>;onError:(message:string)=>void;onLimit?:(limit:LimitDetail)=>void}) {
  const router=useRouter();
  const [query,setQuery]=useState("");
  const [hits,setHits]=useState<LibraryHit[]|null>(null);
  const [busy,setBusy]=useState(false);
  async function lookup(event:React.FormEvent) {
    event.preventDefault();
    if(!query.trim()) return;
    setBusy(true);
    try {setHits(await api<LibraryHit[]>(`/library/search?q=${encodeURIComponent(query.trim())}&limit=6`));}
    catch(e){onError((e as Error).message);}
    finally{setBusy(false);}
  }
  async function start(hit:LibraryHit) {
    setBusy(true);
    try {
      if(!session?.user) {await guest();await refreshSession();}
      const project=await api<Project>("/projects",json({name:`${hit.title}`.slice(0,90)+" variant",description:""}));
      await api(`/projects/${project.id}/jobs`,json({operations:[{tool:"use_library_design",revision_id:hit.revision_id}]}));
      router.push(`/projects/${project.id}`);
    } catch(e){if(e instanceof ApiError&&e.limit&&onLimit)onLimit(e.limit);else onError((e as Error).message);}
    finally{setBusy(false);}
  }
  return <section className="project-section" aria-labelledby="library-heading">
    <h2 id="library-heading"><Library size={17}/> Design library</h2>
    <p className="library-intro">Find a verified design and adapt it. Reusing a verified design keeps its tests and lowers production cost.</p>
    <form className="project-controls" onSubmit={lookup}>
      <label className="search"><Search size={17}/><input aria-label="Search the design library" value={query} maxLength={500}
        placeholder="e.g. waterproof ESP32 enclosure" onChange={e=>setQuery(e.target.value)}/></label>
      <button className="button" disabled={busy||!query.trim()}>Search library</button>
    </form>
    {hits&&(hits.length===0?<div className="empty-projects"><p>No published designs match. Build one and it joins the library.</p></div>:
      <div className="project-list" data-testid="library-results">{hits.map(hit=><article className="project-row" key={hit.revision_id}>
        <div className="library-hit"><strong>{hit.title}</strong>
          <small>{hit.verified?<span className="verified"><BadgeCheck size={13}/> Verified</span>:hit.source?"Imported as published, not verified":"Not verified"}
            {hit.device?` · ${hit.device.name}`:""}{hit.hardware?.length?` · ${hit.hardware.join(", ")}`:""}
            {hit.unit_cost_usd?` · about $${hit.unit_cost_usd.toFixed(2)} material`:""}</small>
          {hit.source&&<small className="library-source">Open-source reference · <a href={hit.source.url} target="_blank"
            rel="noopener noreferrer">{hit.source.title}</a> · <a href={hit.source.license_url} target="_blank"
            rel="noopener noreferrer">{hit.source.license}</a> · {hit.source.copyright}</small>}</div>
        <div className="row-actions"><button className="button" disabled={busy} onClick={()=>void start(hit)}
          aria-label={`Start from ${hit.title}`}>Start from this design <ArrowRight size={15}/></button></div>
      </article>)}</div>)}
  </section>;
}
