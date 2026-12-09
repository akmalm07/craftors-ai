"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { ArrowDown, ArrowDownRight, ArrowRight, Box, Boxes, Braces, ChevronRight, CircuitBoard, Command, Crosshair,
  Layers3, MousePointer2, Printer, ScanLine, Sparkles } from "lucide-react";
import { AnimatePresence, motion, MotionConfig } from "motion/react";
import { api, type Detail, type Project } from "@/lib/api";
import { Brand } from "@/components/ui";
import { LegalLinks } from "@/components/legal";
import Viewport from "@/components/viewport";

const examples = [
  {key:"sensor", label:"Environmental sensor", suffix:"Electronics assembly", Icon:CircuitBoard},
  {key:"stand", label:"Adjustable phone stand", suffix:"Parametric design", Icon:Box},
  {key:"pi", label:"Raspberry Pi enclosure", suffix:"Mechanical fit", Icon:Boxes},
  {key:"enclosure", label:"Electronics enclosure", suffix:"Removable lid", Icon:Layers3},
  {key:"organizer", label:"Modular desk organizer", suffix:"Print preparation", Icon:Printer},
];

export default function Landing() {
  const router=useRouter();
  const [projects,setProjects]=useState<Project[]>([]);
  const [hero,setHero]=useState<Detail|null>(null);
  const [preview,setPreview]=useState<Detail|null>(null);
  const [previewError,setPreviewError]=useState("");
  const [active,setActive]=useState("sensor");
  const [exploded,setExploded]=useState(true);
  const [step,setStep]=useState("Assembly");
  const [prompt,setPrompt]=useState("");
  const [error,setError]=useState(false);
  const exampleStage=useRef<HTMLDivElement>(null);
  const [showExample,setShowExample]=useState(false);
  useEffect(()=>{
    if(!exampleStage.current)return;
    const observer=new IntersectionObserver(([entry])=>setShowExample(entry.isIntersecting),{rootMargin:"130px 0px"});
    observer.observe(exampleStage.current);
    return ()=>observer.disconnect();
  },[]);
  useEffect(()=>{
    let alive=true;
    api<Project[]>("/projects").then(async list=>{
      if(!alive) return;
      setProjects(list);
      const featured=list.find(p=>p.example==="sensor");
      if(featured){
        const value=await api<Detail>(`/projects/${featured.id}`);
        if(alive) {setHero(value);setPreview(value);}
      } else if(alive) setError(true);
    }).catch(()=>{if(alive)setError(true);});
    return ()=>{alive=false;};
  },[]);
  useEffect(()=>{
    const target=projects.find(p=>p.example===active);
    if(!target || active==="sensor") return;
    let alive=true;
    api<Detail>(`/projects/${target.id}`).then(value=>{if(alive)setPreview(value);})
      .catch(()=>{if(alive)setPreviewError(target.id);});
    return ()=>{alive=false;};
  },[active,projects]);
  const example=projects.find(p=>p.example===active);
  const shown=active==="sensor"?hero:preview?.id===example?.id?preview:null;
  const featured=hero?.revision;
  const productId=hero?.id;
  const useStep=(next:string)=>{
    setStep(next);
    if(next==="Specification"||next==="Solid model") setExploded(false);
    if(next==="Assembly") setExploded(true);
  };
  return <MotionConfig reducedMotion="user">
    <div className="landing">
      <header className="site-header">
        <div className="nav-shell">
          <Brand/>
          <nav aria-label="Main navigation">
            <a href="#workflow">Workflow</a><a href="#examples">Examples</a><a href="#capabilities">Capabilities</a>
          </nav>
          <Link href="/projects" className="button nav-button">Open workspace <ArrowRight size={15}/></Link>
        </div>
      </header>
      <main>
        <section className="hero" aria-labelledby="hero-title">
          <div className="hero-field" aria-hidden="true"><div className="hero-orbit"/></div>
          <div className="hero-inner">
            <motion.div className="hero-copy" initial={{opacity:.7,y:12}} animate={{opacity:1,y:0}} transition={{duration:.65}}>
              <h1 id="hero-title">Think it.<br/><span>Then build it.</span></h1>
              <p>Turn an idea into a physical prototype with AI, editable CAD, and real hardware in one workspace.</p>
              <form className="hero-prompt" onSubmit={event=>{
                event.preventDefault();
                router.push(prompt.trim()? `/projects?prompt=${encodeURIComponent(prompt.trim())}`:"/projects");
              }}>
                <Sparkles size={19} className="prompt-symbol"/>
                <input aria-label="Describe your product idea" maxLength={3000} value={prompt} onChange={event=>setPrompt(event.target.value)}
                  placeholder="Describe what you want to make…"/>
                <button type="submit" className="button primary"><span>Start building</span><ArrowRight size={17}/></button>
              </form>
              <div className="hero-example-link">
                <Link href={productId?`/projects/${productId}`:"/projects#examples"}><span><Box size={15}/></span> Explore a real prototype <ChevronRight size={13}/></Link>
              </div>
            </motion.div>
            <div className="hero-preview">
              <div className="preview-frame">
                <div className="preview-corner corner-tl"/><div className="preview-corner corner-tr"/>
                <div className="preview-corner corner-bl"/><div className="preview-corner corner-br"/>
                <div className="preview-top">
                  <div className="preview-title"><div className="preview-led"/><span>ENVIRONMENTAL SENSOR</span></div>
                  <span className="preview-axis">CAD / ISO</span>
                </div>
                <div className="hero-scene">
                  {featured&&productId?<Viewport project={productId} revision={featured} hero exploded={exploded} grid={true} wire={step==="Solid model"}/>: 
                    <div className="hero-scene-state">{error?"Examples will appear once the engineering service is ready.":"Loading the CAD assembly…"}</div>}
                </div>
                {featured&&<AnimatePresence mode="wait">
                  <motion.div className="hero-readout" key={step} initial={{opacity:0,y:5}} animate={{opacity:1,y:0}}
                    exit={{opacity:0,y:4}} transition={{duration:.17}}>
                    {step==="Specification"?<><Braces size={14}/><span>{featured.design.parameters.slice(0,3).map(p=>p.value).join(" × ")} mm</span></>:
                      step==="Solid model"?<><ScanLine size={14}/><span>{featured.manifest.engine.split("-").slice(0,2).join(" ").replace("cadquery","CadQuery")}</span></>:
                      <><Layers3 size={14}/><span>{featured.manifest.components.length} assembly components</span></>}
                  </motion.div>
                </AnimatePresence>}
                <div className="preview-bottom">
                  <span><MousePointer2 size={13}/> Drag or use arrow keys</span>
                  <button onClick={()=>{setStep("Assembly");setExploded(!exploded);}} aria-pressed={exploded} disabled={!featured}>
                    <Layers3 size={15}/> {exploded?"Exploded":"Assembled"}
                  </button>
                </div>
              </div>
              <div className="preview-modes" aria-label="Prototype views">
                {["Specification","Solid model","Assembly"].map((state,index)=>{
                  const Icon=[Braces,Box,Layers3][index];
                  return <button key={state} aria-pressed={step===state} onClick={()=>useStep(state)} disabled={!featured}>
                    <Icon size={14}/>{state}</button>;
                })}
              </div>
            </div>
          </div>
        </section>
        <div className="capability-bar" id="capabilities">
          <div><Sparkles/><span>AI design builder</span></div>
          <div><Box/><span>Parametric CAD</span></div>
          <div><CircuitBoard/><span>Hardware assemblies</span></div>
          <div><Printer/><span>Print preparation</span></div>
        </div>

        <section className="landing-section workflow" id="workflow">
          <div className="section-intro">
            <h2>From a sentence to<br/>something you can hold.</h2>
            <p>Keep the prompt, parts, and engineering decisions in one project. Change a dimension or move a component and generate a new revision from the same design.</p>
          </div>
          <div className="workflow-rail">
            {[
              {Icon:Command,title:"Describe the product",copy:"Start with a plain-language request. Add dimensions, constraints, or the hardware you want to fit."},
              {Icon:Crosshair,title:"Inspect and refine",copy:"Open the generated solids, edit parameters, and check component placement before committing to a revision."},
              {Icon:ArrowDownRight,title:"Prepare and export",copy:"Orient printable parts, review mesh checks, and download STEP, STL, 3MF, or a bill of materials."},
            ].map(({Icon,title,copy})=><motion.article key={title} initial={{opacity:.74,y:13}} whileInView={{opacity:1,y:0}} viewport={{once:true,amount:.25}} transition={{duration:.4}}>
              <span className="step-icon"><Icon size={21}/></span><h3>{title}</h3><p>{copy}</p>
            </motion.article>)}
          </div>
          <a className="scroll-link" href="#examples">Browse editable examples <ArrowDown size={15}/></a>
        </section>

        <section className="landing-section examples-section" id="examples">
          <div className="section-intro">
            <h2>Open a working design.</h2>
            <p>Explore the assembly and design history, then make a copy to try your own changes.</p>
          </div>
          <div className="examples-browser">
            <div className="example-art" ref={exampleStage}>
              {showExample&&(shown?.revision?<Viewport key={shown.id} hero grid project={shown.id} revision={shown.revision}
                exploded={active==="sensor"||active==="pi"||active==="enclosure"}/>:
                <div className="hero-scene-state" role="status">{!example||previewError===example.id?
                  "Preview unavailable":"Loading the selected CAD model…"}</div>)}
            </div>
            <div className="example-selector">
              {examples.map(({key,label,suffix,Icon})=><button key={key} aria-pressed={key===active} onClick={()=>{setPreviewError("");setActive(key);}}>
                <Icon size={20}/><span><strong>{label}</strong><small>{suffix}</small></span><ChevronRight size={18}/>
              </button>)}
              <Link className="button primary" href={example?`/projects/${example.id}`:"/projects"}>Open this design<ArrowRight size={16}/></Link>
            </div>
          </div>
        </section>
      </main>
      <footer className="site-footer"><Brand/><LegalLinks className="site-footer-links"/><Link href="/projects">Workspace <ArrowRight size={15}/></Link></footer>
    </div>
  </MotionConfig>;
}

