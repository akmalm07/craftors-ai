"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { ArrowRight } from "lucide-react";
import { api, type Detail, type Project } from "@/lib/api";
import { Brand } from "@/components/ui";
import { LegalLinks } from "@/components/legal";
import Viewport from "@/components/viewport";
import HeroReel from "@/components/hero-reel";

// The landing page is one drawing sheet: a zone-marked frame, the headline as the drawing note, the build video
// as View A and a title block filled from the quadcopter example's compiled revision.
const ORDER=["drone","telescope","sensor","pi","enclosure","organizer","stand"];
const ZONES=[1,2,3,4,5,6,7,8];
const ROWS=["A","B","C","D","E","F"];
const NOTES=[
  ["Describe the product in plain language.","Add sizes, loads, materials or the hardware it has to fit. Craftors asks when something is missing."],
  ["Every part is solid CAD in millimetres.","Plates, shells, brackets and imported hardware are modelled as real solids you can edit by dimension or by chat."],
  ["Fit is checked before a revision is published.","Parts are intersected against each other, hardware is checked against its housing, and engineering tests report what passes."],
  ["Every change is a new revision.","Earlier revisions stay open, so you can compare, roll back or branch a design."],
  ["Export what a printer or shop needs.","STEP, STL, 3MF, OBJ, GLB and DXF, a bill of materials, print settings and manufacturing documents."],
];
const revisionLetter=(index:number)=>String.fromCharCode(65+index);
const shortDate=(value:string)=>new Date(value).toLocaleDateString("en-US",{year:"numeric",month:"short",day:"numeric"});

export default function Landing() {
  const router=useRouter();
  const [projects,setProjects]=useState<Project[]>([]);
  const [drawing,setDrawing]=useState<Detail|null>(null);
  const [history,setHistory]=useState<Detail|null>(null);
  const [preview,setPreview]=useState<Detail|null>(null);
  const [active,setActive]=useState("drone");
  const [previewError,setPreviewError]=useState("");
  const [prompt,setPrompt]=useState("");
  const stage=useRef<HTMLDivElement>(null);
  const [showModel,setShowModel]=useState(false);
  useEffect(()=>{
    if(!stage.current)return;
    const observer=new IntersectionObserver(([entry])=>setShowModel(entry.isIntersecting),{rootMargin:"160px 0px"});
    observer.observe(stage.current);
    return ()=>observer.disconnect();
  },[]);
  useEffect(()=>{
    let alive=true;
    api<Project[]>("/projects").then(async list=>{
      if(!alive)return;
      const examples=list.filter(p=>p.example&&p.example!=="stand").sort((a,b)=>{
        const rank=(p:Project)=>{const i=ORDER.indexOf(p.example!);return i<0?ORDER.length:i;};
        return rank(a)-rank(b);
      });
      setProjects(examples);
      const drone=examples.find(p=>p.example==="drone")??examples[0];
      const sensor=examples.find(p=>p.example==="sensor");
      if(drone)api<Detail>(`/projects/${drone.id}`).then(value=>{if(alive){setDrawing(value);setPreview(value);}}).catch(()=>{});
      if(sensor)api<Detail>(`/projects/${sensor.id}`).then(value=>{if(alive)setHistory(value);}).catch(()=>{});
    }).catch(()=>{});
    return ()=>{alive=false;};
  },[]);
  const selected=projects.find(p=>p.example===active);
  useEffect(()=>{
    if(!selected||preview?.id===selected.id)return;
    let alive=true;
    api<Detail>(`/projects/${selected.id}`).then(value=>{if(alive)setPreview(value);})
      .catch(()=>{if(alive)setPreviewError(selected.id);});
    return ()=>{alive=false;};
  },[selected,preview?.id]);
  const shown=preview&&preview.id===selected?.id?preview:null;
  const manifest=drawing?.revision?.manifest as (NonNullable<Detail["revision"]>["manifest"]&{geometry_evidence?:{collisions?:unknown[]}})|undefined;
  // Drawing convention: Rev A is the first issue. The table lists the newest revision first.
  const revisions=(history?.history??[]).map((rev,i)=>({...rev,letter:revisionLetter(i)})).reverse().slice(0,4);
  const drawingRev=drawing?.history?.length?revisionLetter(drawing.history.length-1):"—";
  const collisions=manifest?(manifest.geometry_evidence?.collisions?.length??0):null;
  return <div className="sheet-page">
    <div className="sheet">
      <div className="sheet-zones top" aria-hidden="true">{ZONES.map(z=><span key={z}>{z}</span>)}</div>
      <div className="sheet-zones side" aria-hidden="true">{ROWS.map(r=><span key={r}>{r}</span>)}</div>
      <header className="sheet-header">
        <Brand/>
        <nav aria-label="Main navigation"><a href="#notes">How it works</a><a href="#examples">Examples</a></nav>
        <Link href="/projects" className="sheet-button ghost">Open workspace <ArrowRight size={15}/></Link>
      </header>

      <main>
        <section className="sheet-hero" aria-labelledby="hero-title">
          <div className="sheet-copy">
            <h1 id="hero-title">Drawn, checked <b>and ready to make.</b></h1>
            <div className="sheet-dimension" aria-hidden="true"><span>one sentence</span></div>
            <p>Describe a product. Craftors models every part as solid CAD, checks how the parts fit, and exports
              files a printer or machine shop can use.</p>
            <form className="sheet-prompt" onSubmit={event=>{
              event.preventDefault();
              router.push(prompt.trim()?`/projects?prompt=${encodeURIComponent(prompt.trim())}`:"/projects");
            }}>
              <label htmlFor="hero-prompt">Describe your product</label>
              <div>
                <input id="hero-prompt" maxLength={3000} value={prompt} onChange={event=>setPrompt(event.target.value)}
                  placeholder="A tabletop refractor on a tripod with a finder scope"/>
                <button type="submit" className="sheet-button">Draw it <ArrowRight size={16}/></button>
              </div>
            </form>
            <Link className="sheet-link" href={drawing?`/projects/${drawing.id}`:"/projects"}>
              Open the quadcopter drawing <ArrowRight size={14}/></Link>
          </div>
          <figure className="sheet-view">
            <div className="sheet-view-frame"><HeroReel/></div>
            <figcaption><b>View A</b>Five products, each built from one sentence and recorded from the example projects.</figcaption>
          </figure>
          <dl className="title-block" aria-label="Quadcopter example, compiled revision">
            <div className="span-2"><dt>Title</dt><dd>{drawing?.name??"—"}</dd></div>
            <div><dt>Sheet</dt><dd>1 of 1</dd></div>
            <div><dt>Rev</dt><dd>{drawingRev}</dd></div>
            <div className="span-2"><dt>Checked</dt><dd>{manifest?`${manifest.components.length} parts · ${collisions} collisions`:"—"}</dd></div>
            <div><dt>Units</dt><dd>mm</dd></div>
            <div><dt>Formats</dt><dd>{manifest?manifest.exports.filter(f=>f!=="glb").map(f=>f.toUpperCase()).join(" · "):"—"}</dd></div>
          </dl>
        </section>

        <section className="sheet-notes" id="notes" aria-labelledby="notes-title">
          <h2 id="notes-title">General notes</h2>
          <ol>{NOTES.map(([title,copy],i)=><li key={title}><span className="balloon">{i+1}</span>
            <div><strong>{title}</strong><p>{copy}</p></div></li>)}</ol>
          <div className="revision-table">
            <table>
              <caption>Revisions of the environmental sensor example</caption>
              <thead><tr><th>Rev</th><th>Description</th><th>Date</th></tr></thead>
              <tbody>{revisions.length?revisions.map(rev=><tr key={rev.id}>
                <td><svg className="rev-mark" viewBox="0 0 28 24" role="img" aria-label={`Revision ${rev.letter}`}><path d="M14 2 26 22H2Z"/><text x="14" y="19">{rev.letter}</text></svg></td><td>{rev.instruction}</td><td>{shortDate(rev.created_at)}</td></tr>):
                <tr><td>—</td><td>Loading revisions</td><td/></tr>}</tbody>
            </table>
          </div>
        </section>

        <section className="sheet-examples" id="examples" aria-labelledby="examples-title">
          <h2 id="examples-title">Example drawings</h2>
          <p className="sheet-lede">Open any of these, turn it, take it apart, then copy it and change what you need.</p>
          <div className="examples-sheet">
            <div className="example-model" ref={stage}>
              {showModel&&(shown?.revision?<Viewport key={shown.id} hero grid project={shown.id} revision={shown.revision}/>:
                <div className="hero-scene-state" role="status">{selected&&previewError===selected.id?
                  "Preview unavailable":"Loading the selected drawing…"}</div>)}
              <span className="view-label">View B · {selected?.name??"Example"}</span>
            </div>
            <div className="parts-list">
              <table>
                <thead><tr><th>Item</th><th>Drawing</th></tr></thead>
                <tbody>{projects.map((project,i)=><tr key={project.id} aria-selected={project.example===active}>
                  <td>{String(i+1).padStart(2,"0")}</td>
                  <td><button onClick={()=>{setPreviewError("");setActive(project.example!);}} aria-pressed={project.example===active}>
                    <strong>{project.name}</strong><small>{project.description}</small></button></td>
                </tr>)}</tbody>
              </table>
              <Link className="sheet-button" href={selected?`/projects/${selected.id}`:"/projects"}>Open this drawing <ArrowRight size={16}/></Link>
            </div>
          </div>
        </section>
      </main>

      <footer className="sheet-footer">
        <Brand/>
        <LegalLinks className="site-footer-links"/>
        <Link href="/projects">Workspace <ArrowRight size={14}/></Link>
      </footer>
    </div>
  </div>;
}
