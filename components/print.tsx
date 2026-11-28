"use client";

import { useEffect, useState } from "react";
import { Download, Printer, RotateCcw, ScanLine } from "lucide-react";
import { api, json, materials, type PrintSettings, type Project, type Revision, type Statistics } from "@/lib/api";
import { VectorFields } from "./properties";
import { ErrorNote, Loading } from "./ui";
import Viewport from "./viewport";

const initial:PrintSettings={orientation:[0,0,0],bed:[220,220,250],material:"PLA",layer:.2,infill:20,nozzle:.4,wall:1.2};

export function PrintWorkspace({project,revision,selected}:{project:Project;revision:Revision|null;selected:string|null}) {
  const available=revision?.design.graph.components.filter(p=>p.printable)??[];
  const [id,setId]=useState(available.some(p=>p.id===selected)?selected!:available[0]?.id||"");
  const part=available.find(p=>p.id===id);
  const [settings,setSettings]=useState<PrintSettings>({...initial,material:part?.material||"PLA"});
  const [stats,setStats]=useState<Statistics|null>(null);
  const [reported,setReported]=useState("");
  const [loading,setLoading]=useState(false);
  const [error,setError]=useState("");
  const [exporting,setExporting]=useState(false);
  const path=revision&&part?`/projects/${project.id}/revisions/${revision.id}/print/${id}`:"";
  const inputKey=JSON.stringify(settings);
  const valid=settings.orientation.every(value=>Number.isFinite(value)&&Math.abs(value)<=360)
    && settings.bed.every(value=>Number.isFinite(value)&&value>=1&&value<=1000)
    && settings.layer>=.05&&settings.layer<=1&&settings.infill>=0&&settings.infill<=100
    && settings.nozzle>=.15&&settings.nozzle<=2&&settings.wall>=.3&&settings.wall<=10;
  const designWall=part&&["base","lid","stand","tray"].includes(part.shape)
    ?revision?.design.parameters.find(p=>p.key==="wall")?.value:undefined;
  useEffect(()=>{
    if(!path||!valid) {setLoading(false);return;}
    const controller=new AbortController();
    const timer=window.setTimeout(()=>{
      setLoading(true);setError("");
      api<Statistics>(path,{...json(settings),signal:controller.signal}).then(value=>{
        if(!controller.signal.aborted){setStats(value);setReported(inputKey);}
      }).catch(e=>{if(!controller.signal.aborted)setError(e.message);})
        .finally(()=>{if(!controller.signal.aborted)setLoading(false);});
    },500);
    return ()=>{window.clearTimeout(timer);controller.abort();};
  },[path,inputKey,valid]); // inputKey includes every engineering setting

  async function download(format:string){
    setExporting(true);setError("");
    try{
      const response=await fetch(`/api${path}?download=${format}`,json(settings));
      if(!response.ok){const value=await response.json();throw new Error(value.detail||"Export failed.");}
      const browserUrl=URL.createObjectURL(await response.blob());
      const link=document.createElement("a");link.href=browserUrl;link.download=`${id}.${format}`;link.click();
      window.setTimeout(()=>URL.revokeObjectURL(browserUrl),2000);
    }catch(e){setError((e as Error).message);}finally{setExporting(false);}
  }

  if(!revision||!available.length) return <div className="workspace-empty"><Printer size={33}/><h2>No printable parts yet</h2>
    <p>Generate a solid component or import a CAD part to prepare it for printing.</p></div>;
  return <div className="print-layout">
    <section className="print-viewport">
      <div className="mode-header"><div><Printer size={17}/> Build plate</div>
        <button className="button" onClick={()=>setSettings({...settings,orientation:[0,0,0]})}><RotateCcw size={15}/> Reset orientation</button></div>
      <div className="print-canvas"><Viewport project={project.id} revision={revision} printPart={id}
        orientation={valid?settings.orientation:initial.orientation} bed={valid?settings.bed:initial.bed}/>
        <div className="viewport-caption">BED · {settings.bed.join(" × ")} mm</div></div>
      <div className="print-results">
        {error&&<ErrorNote error={error}/>}
        {!valid&&<p className="panel-help" role="status">Enter complete settings within the supported ranges to analyze or export.</p>}
        {loading&&<Loading label="Analyzing mesh"/>}
        {stats&&reported===inputKey&&<><div className="panel-section-title"><ScanLine size={16}/> Printability checks</div>
          <dl className="result-grid">
            <div><dt>Build volume</dt><dd>{stats.bed_fit?"Fits the bed":"Outside bed"}</dd></div>
            <div><dt>Mesh</dt><dd>{stats.watertight?"Watertight":"Open surface"}</dd></div>
            <div><dt>Non-manifold edges</dt><dd>{stats.non_manifold_edges}</dd></div>
            <div><dt>Overhang area</dt><dd>{stats.overhang_pct}%</dd></div>
            <div><dt>Solid volume</dt><dd>{stats.volume_mm3??"—"} mm³</dd></div>
            <div><dt>Estimated solid mass</dt><dd>{stats.solid_mass_g??"—"} g</dd></div>
            <div><dt>Estimated material</dt><dd>{stats.material_g??"—"} g</dd></div>
            <div><dt>Tolerance starting point</dt><dd>{stats.tolerance_mm} mm</dd></div>
            <div><dt>Oriented size</dt><dd>{stats.bounds.join(" × ")} mm</dd></div>
          </dl><p className="panel-help">Geometric estimates from the oriented mesh. Verify fit and wall settings in your slicer.</p></>}
        {designWall!==undefined&&<p className="panel-help">Template wall setting {designWall} mm. {designWall<settings.nozzle*2?"Below two nozzle widths.":""}</p>}
      </div>
    </section>
    <aside className="print-settings compact-form">
      <h2>Print setup</h2>
      <label>Printable component<select value={id} onChange={e=>{
        setId(e.target.value);setStats(null);
        setSettings({...settings,material:available.find(p=>p.id===e.target.value)?.material||"PLA"});
      }}>{available.map(p=><option key={p.id} value={p.id}>{p.name}</option>)}</select></label>
      <VectorFields label="Printer bed (mm)" values={settings.bed} change={bed=>setSettings({...settings,bed})} minimum={1}/>
      <VectorFields label="Orientation (°)" values={settings.orientation} change={orientation=>setSettings({...settings,orientation})}/>
      <label>Material<select value={settings.material} onChange={e=>setSettings({...settings,material:e.target.value})}>
        {Array.from(new Set([settings.material,...materials])).map(m=><option key={m}>{m}</option>)}</select></label>
      {(["layer","infill","nozzle","wall"] as const).map(key=><label className="property-row" key={key}>
        <span>{{layer:"Layer height (mm)",infill:"Infill (%)",nozzle:"Nozzle (mm)",wall:"Wall setting (mm)"}[key]}</span>
        <input type="number" step="any" min="0" value={Number.isNaN(settings[key])?"":settings[key]} onChange={e=>setSettings({...settings,[key]:e.target.valueAsNumber})}/>
      </label>)}
      <div className="split-buttons">
        <button className="button primary" onClick={()=>void download("stl")} disabled={exporting||!valid}><Download size={15}/> Export STL</button>
        <button className="button" onClick={()=>void download("3mf")} disabled={exporting||!valid}>3MF</button>
      </div>
    </aside>
  </div>;
}

