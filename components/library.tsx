"use client";

import { useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, BadgeCheck, GitCompareArrows, Library, Search, X } from "lucide-react";
import { ApiError, api, guest, json, type CompareSide, type LibraryComparison, type LibraryHit, type LimitDetail,
  type Project, type Session } from "@/lib/api";

const mm=(size:CompareSide["size_mm"])=>size?size.map(v=>Math.round(v)).join(" × ")+" mm":"—";
const ROWS:{key:keyof CompareSide;label:string;show:(side:CompareSide)=>string}[]=[
  {key:"size_mm",label:"Overall size",show:side=>mm(side.size_mm)},
  {key:"parts",label:"Parts",show:side=>`${side.parts} (${side.printed_parts} printed)`},
  {key:"materials",label:"Materials",show:side=>side.materials?.join(", ")||"—"},
  {key:"printed_material_g",label:"Printed material",show:side=>side.printed_material_g!=null?`${side.printed_material_g} g`:"—"},
  {key:"estimated_material_cost_usd",label:"Material cost",show:side=>side.estimated_material_cost_usd!=null?`$${side.estimated_material_cost_usd.toFixed(2)}`:"—"},
  {key:"tests_passed",label:"Computed checks",show:side=>side.tests?`${side.tests_passed} of ${side.tests} pass`:"Geometry checks only"},
  {key:"collisions",label:"Part collisions",show:side=>side.collisions==null?"—":String(side.collisions)},
  {key:"modules",label:"Engineering modules",show:side=>side.modules.length?String(side.modules.length):"None"},
  {key:"physical_tests_required",label:"Physical tests still needed",show:side=>String(side.physical_tests_required.length)},
];

/** Search published designs, compare two of them, and start a new project from one. */
export default function DesignLibrary({session,refreshSession,onError,onLimit}:{session:Session|null;
  refreshSession:()=>Promise<Session|null>;onError:(message:string)=>void;onLimit?:(limit:LimitDetail)=>void}) {
  const router=useRouter();
  const [query,setQuery]=useState("");
  const [hits,setHits]=useState<LibraryHit[]|null>(null);
  const [busy,setBusy]=useState(false);
  const [picked,setPicked]=useState<string[]>([]);
  const [comparison,setComparison]=useState<LibraryComparison|null>(null);
  async function lookup(event:React.FormEvent) {
    event.preventDefault();
    if(!query.trim()) return;
    setBusy(true);setPicked([]);setComparison(null);
    try {setHits(await api<LibraryHit[]>(`/library/search?q=${encodeURIComponent(query.trim())}&limit=8`));}
    catch(e){onError((e as Error).message);}
    finally{setBusy(false);}
  }
  async function use(revision:string,title:string) {
    setBusy(true);
    try {
      if(!session?.user) {await guest();await refreshSession();}
      const project=await api<Project>("/projects",json({name:`${title}`.slice(0,90),description:""}));
      await api(`/projects/${project.id}/jobs`,json({operations:[{tool:"use_library_design",revision_id:revision}]}));
      router.push(`/projects/${project.id}`);
    } catch(e){if(e instanceof ApiError&&e.limit&&onLimit)onLimit(e.limit);else onError((e as Error).message);}
    finally{setBusy(false);}
  }
  async function toggle(revision:string) {
    const next=picked.includes(revision)?picked.filter(id=>id!==revision):[...picked,revision].slice(-2);
    setPicked(next);
    setComparison(null);
    if(next.length===2){
      try{setComparison(await api<LibraryComparison>(`/library/compare?a=${next[0]}&b=${next[1]}`));}
      catch(e){onError((e as Error).message);}
    }
  }
  return <section className="project-section" aria-labelledby="library-heading">
    <h2 id="library-heading"><Library size={17}/> Design library</h2>
    <p className="library-intro">Start from a verified design and adapt it. Every library design compiles cleanly, has no
      colliding parts and passes its computed checks; each lists the physical tests it still needs.</p>
    <form className="project-controls" onSubmit={lookup}>
      <label className="search"><Search size={17}/><input aria-label="Search the design library" value={query} maxLength={500}
        placeholder="e.g. waterproof sensor box, AA battery box, shelf bracket" onChange={e=>setQuery(e.target.value)}/></label>
      <button className="button" disabled={busy||!query.trim()}>Search library</button>
    </form>
    {hits&&hits.length>0&&<p className="library-hint">Tick two designs to compare them.</p>}
    {comparison&&<div className="library-compare" data-testid="library-comparison">
      <div className="compare-head"><strong><GitCompareArrows size={15}/> Comparison</strong>
        <button className="icon-button" aria-label="Close comparison" onClick={()=>{setPicked([]);setComparison(null);}}><X size={15}/></button></div>
      <table><thead><tr><th scope="col">Property</th>
        {[comparison.a,comparison.b].map(side=><th scope="col" key={side.revision_id}>{side.title}</th>)}</tr></thead>
        <tbody>{ROWS.map(row=><tr key={row.key} className={comparison.differences.includes(row.key)?"differs":undefined}>
          <th scope="row">{row.label}</th>{[comparison.a,comparison.b].map(side=><td key={side.revision_id}>{row.show(side)}</td>)}</tr>)}
          <tr><th scope="row">Start here</th>{[comparison.a,comparison.b].map(side=><td key={side.revision_id}>
            <button className="button" disabled={busy} onClick={()=>void use(side.revision_id,side.title)}>Use this design</button></td>)}</tr>
        </tbody></table>
    </div>}
    {hits&&(hits.length===0?<div className="empty-projects"><p>No published designs match. Build one and it joins the library.</p></div>:
      <div className="project-list" data-testid="library-results">{hits.map(hit=><article className="project-row" key={hit.revision_id}>
        <label className="compare-pick"><input type="checkbox" checked={picked.includes(hit.revision_id)}
          aria-label={`Compare ${hit.title}`} onChange={()=>void toggle(hit.revision_id)}/></label>
        <div className="library-hit"><strong>{hit.title}</strong>
          <small>{hit.verified?<span className="verified"><BadgeCheck size={13}/> Verified</span>:hit.source?"Imported as published, not verified":"Not verified"}
            {hit.device?` · ${hit.device.name}`:""}{hit.materials?.length?` · ${hit.materials.join(", ")}`:""}
            {hit.printed_material_g?` · ${hit.printed_material_g} g printed`:""}
            {hit.unit_cost_usd?` · about $${hit.unit_cost_usd.toFixed(2)} material`:""}</small>
          {hit.source&&<small className="library-source">Open-source reference · <a href={hit.source.url} target="_blank"
            rel="noopener noreferrer">{hit.source.title}</a> · <a href={hit.source.license_url} target="_blank"
            rel="noopener noreferrer">{hit.source.license}</a> · {hit.source.copyright}</small>}</div>
        <div className="row-actions">
          <Link className="button" href={`/projects/${hit.project_id}`} aria-label={`Open ${hit.title}`}>Open</Link>
          <button className="button primary" disabled={busy} onClick={()=>void use(hit.revision_id,hit.title)}
            aria-label={`Use ${hit.title}`}>Use this design <ArrowRight size={15}/></button></div>
      </article>)}</div>)}
  </section>;
}
