"use client";

import { useEffect, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowRight, Box, CircuitBoard, Copy, FolderOpen, Layers3, Plus, Search, Settings2, Trash2 } from "lucide-react";
import { motion } from "motion/react";
import { ApiError, api, guest, json, type Detail, type LimitDetail, type Project } from "@/lib/api";
import { LimitDialog } from "@/components/plans";
import { LegalLinks } from "@/components/legal";
import { Brand, ErrorNote, Loading, useSession } from "@/components/ui";
import Viewport from "@/components/viewport";
import DesignLibrary from "@/components/library";

/** A short project name from the user's first prompt, e.g. "Phone stand for my desk". */
function nameFrom(prompt:string) {
  const words=prompt.replace(/^(?:please\s+)?(?:(?:can|could) you\s+)?(?:make|design|build|create)(?:\s+me)?\s+/i,"")
    .replace(/^(?:an?|the)\s+/i,"").replace(/[^\p{L}\p{N}\s-]/gu," ").trim().split(/\s+/).slice(0,6).join(" ");
  return words?(words[0].toUpperCase()+words.slice(1)).slice(0,90):"Untitled prototype";
}

export default function Projects() {
  const router=useRouter();
  const {session, refreshSession}=useSession();
  const [projects,setProjects]=useState<Project[]>([]);
  const [feature,setFeature]=useState<Detail|null>(null);
  const [loading,setLoading]=useState(true);
  const [error,setError]=useState("");
  const [limit,setLimit]=useState<LimitDetail|null>(null);
  const report=(e:unknown)=>{if(e instanceof ApiError&&e.limit)setLimit(e.limit);else setError((e as Error).message);};
  const [form,setForm]=useState(false);
  const [name,setName]=useState("");
  const [seedPrompt,setSeedPrompt]=useState("");
  const [search,setSearch]=useState("");
  const [filter,setFilter]=useState("All");
  const [busy,setBusy]=useState(false);
  const [remove,setRemove]=useState<string|null>(null);
  async function refresh() {
    try {
      const items=await api<Project[]>("/projects");
      setProjects(items);
      const featured=items.find(p=>p.example==="sensor");
      if(featured) api<Detail>(`/projects/${featured.id}`).then(setFeature).catch(()=>{});
    } catch(e) {setError((e as Error).message);}
    finally{setLoading(false);}
  }
  useEffect(()=>{
    const existing=new URLSearchParams(window.location.search).get("prompt");
    if(existing){setSeedPrompt(existing);setName(nameFrom(existing));setForm(true);}
    void refresh();
  },[]);
  const create=async (event:React.FormEvent)=>{
    event.preventDefault();
    setError("");setBusy(true);
    try{
      if(!session?.user) {await guest();await refreshSession();}
      const p=await api<Project>("/projects",json({name,description:""}));
      router.push(`/projects/${p.id}${seedPrompt.trim()?`?start=1&prompt=${encodeURIComponent(seedPrompt.trim())}`:""}`);
    }catch(e){
      if(e instanceof ApiError&&e.limit)setLimit(e.limit);
      else setError((e as Error).message);
    }
    finally{setBusy(false);}
  };
  async function duplicate(id:string) {
    setError("");setBusy(true);
    try{if(!session?.user){await guest();await refreshSession();}
      const p=await api<Project>(`/projects/${id}/duplicate`,{method:"POST"});
      router.push(`/projects/${p.id}`);
    }catch(e){report(e);}
    finally{setBusy(false);}
  }
  async function deleteProject(id:string){
    setError("");setBusy(true);
    try{await api(`/projects/${id}`,{method:"DELETE"});setRemove(null);await refresh();}
    catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  const searched=projects.filter(p=>`${p.name} ${p.description}`.toLowerCase().includes(search.toLowerCase()));
  const owned=searched.filter(p=>!p.example);
  const examples=searched.filter(p=>p.example);
  return <div className="app-page">
    <header className="app-header"><Brand/><div className="app-header-links">
      <Link className="active" href="/projects"><FolderOpen size={16}/> Projects</Link>
      <Link href="/settings"><Settings2 size={16}/> Settings</Link></div></header>
    <main className="dashboard">
      <div className="page-heading"><div><h1>Projects</h1><p>Open an existing design or start building a physical prototype.</p></div>
        <button className="button primary" disabled={loading} onClick={()=>{setForm(true);setName("");}}><Plus size={17}/> New project</button></div>
      {error&&<ErrorNote error={error} onClose={()=>setError("")}/>}
      {limit&&<LimitDialog limit={limit} onClose={()=>setLimit(null)}/>}
      {form&&<motion.form initial={{opacity:0,y:-5}} animate={{opacity:1,y:0}} onSubmit={create} className="new-project">
        <label>Project name<input autoFocus value={name} onChange={e=>setName(e.target.value)} maxLength={100}
          placeholder="e.g. Desk-mounted sensor" required/></label>
        {seedPrompt&&<label>Starting prompt<textarea aria-label="Starting prompt" value={seedPrompt} onChange={e=>setSeedPrompt(e.target.value)}/></label>}
        <div><button className="button" type="button" onClick={()=>setForm(false)}>Cancel</button>
          <button className="button primary" disabled={busy||!name.trim()}>Create project <ArrowRight size={15}/></button></div>
      </motion.form>}
      <div className="project-controls">
        <label className="search"><Search size={17}/><input placeholder="Search projects" aria-label="Search projects" value={search} onChange={e=>setSearch(e.target.value)}/></label>
        <div className="segmented">{["All","Your projects","Examples"].map(tab=><button key={tab} aria-pressed={filter===tab} onClick={()=>setFilter(tab)}>{tab}</button>)}</div>
      </div>
      {loading?<Loading label="Loading projects"/>:<>
        {filter!=="Examples"&&<section className="project-section"><h2>Your projects <span>{owned.length}</span></h2>
          {owned.length===0?<div className="empty-projects"><FolderOpen size={28}/><p>{search?"No projects match your search.":"Your first design starts here."}</p>
            {!search&&<button className="button" onClick={()=>setForm(true)}><Plus size={15}/> Create a project</button>}</div>:
          <div className="project-list">{owned.map(p=><article className="project-row" key={p.id}>
            <Link href={`/projects/${p.id}`}><Box size={22}/><div><strong>{p.name}</strong><small>{p.head_id?"Saved design revision":"No CAD revision yet"} · {new Date(p.updated_at).toLocaleDateString()}</small></div></Link>
            {remove===p.id?<div className="row-actions"><button className="button" onClick={()=>setRemove(null)}>Keep project</button>
              <button className="button danger" disabled={busy} onClick={()=>void deleteProject(p.id)}>Delete project</button></div>:
            <div className="row-actions"><button className="icon-button" aria-label={`Duplicate ${p.name}`} title="Duplicate"
              disabled={busy} onClick={()=>void duplicate(p.id)}><Copy size={16}/></button>
              <button className="icon-button" aria-label={`Delete ${p.name}`} title="Delete" onClick={()=>setRemove(p.id)}><Trash2 size={16}/></button>
              <Link className="icon-button" aria-label={`Open ${p.name}`} href={`/projects/${p.id}`}><ArrowRight size={17}/></Link></div>}
          </article>)}</div>}
        </section>}
        <DesignLibrary session={session} refreshSession={refreshSession} onError={setError} onLimit={setLimit}/>
        {filter!=="Your projects"&&<section id="examples" className="project-section"><h2>Example projects <span>{examples.length}</span></h2>
          {feature?.revision&&examples.some(p=>p.id===feature.id)&&<div className="dashboard-feature">
            <div><CircuitBoard size={23}/><h3>{feature.name}</h3><p>{feature.description}</p>
              <Link className="button primary" href={`/projects/${feature.id}`}>Inspect assembly <ArrowRight size={15}/></Link></div>
            <div className="dashboard-model"><Viewport hero exploded grid project={feature.id} revision={feature.revision}/></div>
          </div>}
          <div className="project-list">{examples.map(p=><article className="project-row" key={p.id}>
            <Link href={`/projects/${p.id}`}><Layers3 size={21}/><div><strong>{p.name}</strong><small>{p.description}</small></div></Link>
            <div className="row-actions"><button aria-label={`Duplicate ${p.name}`} title="Duplicate" className="icon-button" disabled={busy}
              onClick={()=>void duplicate(p.id)}><Copy size={16}/></button>
              <Link className="icon-button" aria-label={`Open ${p.name}`} href={`/projects/${p.id}`}><ArrowRight size={17}/></Link></div>
          </article>)}</div>
        </section>}
      </>}
      <LegalLinks/>
    </main>
  </div>;
}

