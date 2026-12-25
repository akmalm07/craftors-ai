"use client";

import Link from "next/link";
import { useParams, useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { Factory, FlaskConical, ArrowLeft, ArrowRight, ArrowUp, Box, Check, ChevronDown, ChevronLeft, ChevronRight, ChevronsUpDown,
  Circle, CircleAlert, CircuitBoard, Copy, Download, Eye, EyeOff, Focus, GitCompareArrows, Grid3X3, History, Layers3,
  LoaderCircle, Maximize, Move, PanelBottomClose, PanelLeftClose, PanelRightClose, Printer, Redo2, RotateCcw, Ruler,
  Cable, Clapperboard, Paperclip, ScanLine, Settings2, ShieldCheck, Slice, Sparkles, Square, Undo2, Upload, X } from "lucide-react";
import { motion, MotionConfig } from "motion/react";
import { ApiError, api, asset, docs, guest, json, terminal, type AccountInfo, type Budget, type LimitDetail, type Detail, type Draft, type Job, type MotionPose, type Operation,
  type PreviewPart, type Project, type Revision, type Vector } from "@/lib/api";
import { Brand, ErrorNote, Loading, useSession } from "@/components/ui";
import { Properties } from "@/components/properties";
import { Hardware } from "@/components/hardware";
import { PrintWorkspace } from "@/components/print";
import { EngineeringValidation } from "@/components/engineering-validation";
import { BuilderCatalog } from "@/components/builder-catalog";
import { ModulePicker } from "@/components/module-picker";
import { MotionWorkspace } from "@/components/motion-study";
import Viewport from "@/components/viewport";
import type { LayerCut, MeasurePick, MeasureResult } from "@/components/scene";
import { Production } from "@/components/production";
import { LimitDialog, UsageMeter } from "@/components/plans";
import { PrototypeShipping } from "@/components/prototype-shipping";
import dynamic from "next/dynamic";
const TestLab=dynamic(()=>import("@/components/test-lab").then(module=>module.TestLab),{ssr:false});
const VerifyRun=dynamic(()=>import("@/components/verify-run").then(module=>module.VerifyRun),{ssr:false});

type WorkspaceMode="AI"|"Manual";
type ManualTool="model"|"wiring"|"print";
type DraftPlayback={jobId:string;draft:Draft;base:Revision|null;shown:number;finished:boolean};
const previewUrl=(project:string,playback:DraftPlayback,frame:number)=>
  `/api/projects/${project}/drafts/${playback.jobId}/${playback.draft.token}/${frame}.glb`;
const stages:Record<string,string>={UNDERSTANDING:"Reading your brief",RESEARCHING:"Checking project context",PLANNING:"Planning CAD features",
  GENERATING_MECHANICAL:"Preparing geometry",GENERATING_ELECTRONICS:"Preparing hardware",ASSEMBLING:"Compiling CAD parts",
  GENERATING_SOFTWARE:"Building firmware and software",FINAL_VALIDATION:"Running engineering checks",
  "Repairing design":"Repairing failed tests",VERIFYING_PROPOSAL:"Verifying the proposed change"};
const viewportTools=[
  {key:"grid",label:"Toggle grid",Icon:Grid3X3},{key:"wire",label:"Wireframe",Icon:ScanLine},{key:"section",label:"Section view",Icon:Square},
  {key:"exploded",label:"Exploded view",Icon:Layers3},{key:"layers",label:"Layer view",Icon:Slice},{key:"wiring",label:"Show wiring",Icon:Cable},
  {key:"measure",label:"Measure along the surface",Icon:Ruler},{key:"gizmo",label:"Move component",Icon:Move},
] as const;
const AXES:{key:LayerCut["axis"];label:string}[]=[{key:"z",label:"Height"},{key:"x",label:"Width"},{key:"y",label:"Depth"}];
const suggestions=[
  ["Design a phone stand","Design a desktop smartphone stand with an adjustable width."],
  ["Build a Pi enclosure","Design a Raspberry Pi enclosure with ventilation, mounting holes, and a removable lid."],
  ["Model a desk organizer","Design a modular desktop organizer with separate compartments."],
];
type Flags=Record<(typeof viewportTools)[number]["key"],boolean>;
type Difference={parameters:{key:string;before:{value:number}|null;after:{value:number}|null}[];components:{key:string;before:unknown;after:unknown}[]};

export default function Workspace() {
  const {id}=useParams<{id:string}>();
  const router=useRouter();
  const {session,refreshSession}=useSession();
  const [data,setData]=useState<Detail|null>(null);
  const [error,setError]=useState("");
  const [loading,setLoading]=useState(true);
  const [busy,setBusy]=useState(false);
  const [workspaceMode,setWorkspaceMode]=useState<WorkspaceMode>("AI");
  const [manualTool,setManualTool]=useState<ManualTool>("model");
  const [left,setLeft]=useState<"Parts"|"History">("Parts");
  const [layout,setLayout]=useState({left:true,right:true,bottom:true});
  const [bottom,setBottom]=useState<"Validation"|"Motion"|"Activity"|"Production">("Validation");
  const [job,setJob]=useState<Job|null>(null);
  const [budget,setBudget]=useState<Budget|null>(null);
  const [limit,setLimit]=useState<LimitDetail|null>(null);
  const loadBudget=useCallback(()=>{
    api<AccountInfo>("/account").then(info=>setBudget(info.account?.budget||null)).catch(()=>{});
  },[]);
  useEffect(()=>{loadBudget();},[loadBudget]);
  const [playback,setPlayback]=useState<DraftPlayback|null>(null);
  const [readyDraft,setReadyDraft]=useState("");
  const [selected,setSelected]=useState<string|null>(null);
  const [attached,setAttached]=useState<string[]>([]);
  const [catalogOpen,setCatalogOpen]=useState(false);
  const [modulesOpen,setModulesOpen]=useState(false);
  const [motionPose,setMotionPose]=useState<MotionPose|null>(null);
  const [testLab,setTestLab]=useState(false);
  // starting: Verify pressed, job not seen yet; running: the job is active; done: its results are the revision shown.
  const [verifyRun,setVerifyRun]=useState<"starting"|"running"|"done"|null>(null);
  const [hidden,setHidden]=useState<string[]>([]);
  const [isolate,setIsolate]=useState(false);
  const [camera,setCamera]=useState("Isometric");
  const [orthographic,setOrthographic]=useState(false);
  const [reset,setReset]=useState(0);
  const [flags,setFlags]=useState<Flags>({grid:true,wire:false,section:false,exploded:false,layers:false,wiring:false,measure:false,gizmo:false});
  const [cut,setCut]=useState<{axis:LayerCut["axis"];fraction:number;flip:boolean;xray:boolean}>({axis:"z",fraction:.6,flip:false,xray:false});
  const [measureResult,setMeasureResult]=useState<MeasureResult|null>(null);
  const viewKey=`${flags.exploded}:${flags.measure}`;
  // An undo step restores its own points, so it must not be cleared here.
  useEffect(()=>{if(!applying.current)setPoints([]);setMeasureResult(null);},[viewKey]);
  const [points,setPoints]=useState<MeasurePick[]>([]);
  const [prompt,setPrompt]=useState("");
  const [mode,setMode]=useState<"local"|"provider">("local");
  const [modeTouched,setModeTouched]=useState(false);
  const [compareId,setCompareId]=useState<string|null>(null);
  const [comparison,setComparison]=useState<{revision:Revision;diff:Difference}|null>(null);
  const [exportPart,setExportPart]=useState("assembly");
  const [exportOpen,setExportOpen]=useState(false);
  const [editingName,setEditingName]=useState(false);
  const [name,setName]=useState("");
  const viewport=useRef<HTMLDivElement>(null);
  const input=useRef<HTMLInputElement>(null);
  const chat=useRef<HTMLDivElement>(null);
  const revision=data?.revision||null;
  const savedRevision=useRef<Revision|null>(null);
  const parts=revision?.manifest.components??[];
  const selectedPart=parts.find(part=>part.id===selected);
  const studies=useMemo(()=>revision?.design.motion_studies?.filter(study=>study.component_id===selected)??[],[revision,selected]);
  const waitingApproval=job?.status==="awaiting_approval" && !!job.approval;
  const hasActive=!!job&&!terminal(job.status);
  const disabled=Boolean(data?.example||busy||hasActive||playback);
  const stage=job&&(stages[job.stage]??job.stage);
  useEffect(()=>{
    // begin() marks itself busy in the same update that opens the run, and stores the queued job before it clears busy,
    // so "not busy and nothing active" means the job never started (an error or a locked revision) or has finished.
    if(verifyRun==="starting"&&hasActive)setVerifyRun("running");
    else if(verifyRun==="starting"&&!busy)setVerifyRun("done");
    else if(verifyRun==="running"&&!hasActive&&!loading)setVerifyRun("done");
  },[verifyRun,hasActive,loading,busy]);
  const units=session?.user?.settings.units||"mm";
  const provider=session?.providers.find(provider=>provider.name===(session.user?.settings.provider||session.default_provider));

  const refresh=useCallback(async()=>{
    try{
      const latest=await api<Detail>(`/projects/${id}`);
      savedRevision.current=latest.revision;
      setData(latest);
      setJob(latest.active_job||latest.latest_job||null);
      setSelected(old=>latest.revision?.manifest.components.some(part=>part.id===old)?old:latest.revision?.manifest.components[0]?.id||null);
      setAttached(old=>old.filter(key=>latest.revision?.manifest.components.some(part=>part.id===key)));
      setExportPart(old=>old==="assembly"||latest.revision?.manifest.components.some(part=>part.id===old)?old:"assembly");
    }catch(e){setError((e as Error).message);}
    finally{setLoading(false);}
  },[id]);
  useEffect(()=>{
    const query=new URLSearchParams(window.location.search);
    setPrompt(query.get("prompt")||"");
    const next=query.get("tab");
    const tool=query.get("tool");
    if(query.get("mode")==="manual"||next==="hardware"||next==="print"){
      setWorkspaceMode("Manual");
      setManualTool(tool==="wiring"||next==="hardware"?"wiring":tool==="print"||next==="print"?"print":"model");
    }
    void refresh();
  },[refresh]);
  useEffect(()=>{
    if(provider?.configured&&!modeTouched)setMode("provider");
  },[provider?.configured,modeTouched]);
  const jobId=job?.id;
  const watching=!!job&&hasActive&&job.status!=="awaiting_approval";
  useEffect(()=>{
    if(!jobId||!watching)return;
    let alive=true;
    let latest:Job|null=null;
    let lastStream=performance.now();
    let polling=false;
    const stream=new EventSource(`/api/jobs/${jobId}/events`);
    const update=(next:Job)=>{
      if(!alive)return;
      const nextEvent=next.events.at(-1)?.at??"";
      const latestEvent=latest?.events.at(-1)?.at??"";
      if(latest&&nextEvent<latestEvent)return;
      if(latest&&nextEvent===latestEvent&&latest.draft?.token===next.draft?.token
        &&(next.draft?.frames.length??0)<=(latest.draft?.frames.length??0))return;
      latest=next;
      const base=savedRevision.current;
      setPlayback(current=>{
        if(!next.draft || next.status==="failed" || next.status==="cancelled") return null;
        const same=current?.jobId===next.id&&current.draft.token===next.draft.token;
        return {jobId:next.id,draft:next.draft,base:same?current.base:base,
          shown:same?current.shown:1,finished:next.status==="completed"};
      });
      if(!terminal(next.status)){
        if(next.status==="awaiting_approval"){stream.close();window.clearInterval(timer);}
        setJob(next);return;
      }
      stream.close();
      window.clearInterval(timer);
      if(next.status==="failed")setError(next.error||"The design could not be compiled.");
      if(next.status==="completed"&&next.revision_id)setCompareId(null);
      void refresh().then(()=>{
        if(alive)setJob(current=>current?.id===next.id&&!terminal(current.status)?next:current);
        loadBudget();
      });
    };
    const timer=window.setInterval(()=>{
      if(polling||performance.now()-lastStream<850)return;
      polling=true;
      api<Job>(`/jobs/${jobId}`).then(update).catch(()=>{}).finally(()=>{polling=false;});
    },750);
    stream.onmessage=e=>{lastStream=performance.now();try{update(JSON.parse(e.data));}catch{}};
    stream.onerror=()=>{stream.close();lastStream=0;};
    return ()=>{alive=false;stream.close();window.clearInterval(timer);};
  },[jobId,watching,refresh,loadBudget]);
  useEffect(()=>{
    if(!playback)return;
    const remaining=playback.draft.frames.length-playback.shown;
    const frame=playback.draft.frames[playback.shown-1];
    const ready=frame.removed||readyDraft===previewUrl(id,playback,frame.sequence);
    if(remaining>0){
      const wait=ready?420:1700;
      const timer=window.setTimeout(()=>setPlayback(current=>current===playback?{...playback,shown:playback.shown+1}:current),wait);
      return ()=>window.clearTimeout(timer);
    }
    if(playback.finished&&job?.revision_id===revision?.id){
      const timer=window.setTimeout(()=>setPlayback(current=>current===playback?null:current),ready?430:1700);
      return ()=>window.clearTimeout(timer);
    }
  },[playback,readyDraft,id,job?.revision_id,revision?.id]);
  useEffect(()=>{if(chat.current)chat.current.scrollTop=chat.current.scrollHeight;},[data?.messages.length,job?.stage,workspaceMode]);
  useEffect(()=>{
    if(!compareId||!revision||compareId===revision.id){setComparison(null);return;}
    let alive=true;
    Promise.all([
      api<Revision>(`/projects/${id}/revisions/${compareId}`),
      api<Difference>(`/projects/${id}/compare?a=${compareId}&b=${revision.id}`),
    ]).then(([r,diff])=>{if(alive)setComparison({revision:r,diff});}).catch(e=>{if(alive)setError(e.message);});
    return ()=>{alive=false;};
  },[compareId,revision,id]);

  async function begin(operations:Operation[],overridePrompt="",profileId?:string,verify=false){
    if(disabled)return;
    setError("");setBusy(true);
    try{
      const result=await api<Job>(`/projects/${id}/jobs`,json({
        operations,prompt:overridePrompt,mode:overridePrompt?mode:"local",base_revision:revision?.id||null,
        profile_id:profileId,verify,context_parts:overridePrompt?attached:[],
      }));
      setPlayback(null);
      setCompareId(null);
      setJob(result);
      if(overridePrompt){setPrompt("");setAttached([]);await refresh();}
    }catch(e){
      if(e instanceof ApiError&&e.limit){setLimit(e.limit);loadBudget();}
      else setError((e as Error).message);
    }
    finally{setBusy(false);}
  }
  /** Spend the finishing reserve on making the current design pass its tests. */
  async function finishProduct(){
    if(disabled||!revision)return;
    setError("");setBusy(true);
    try{
      setJob(await api<Job>(`/projects/${id}/jobs`,json({finish:true,base_revision:revision.id})));
      await refresh();
    }catch(e){
      if(e instanceof ApiError&&e.limit)setLimit(e.limit);
      else setError((e as Error).message);
    }finally{setBusy(false);}
  }
  const apply=(...operations:Operation[])=>{void begin(operations);};
  // A prompt handed over from the landing page or the new-project form starts building once, on an empty project.
  const autostarted=useRef(false);
  useEffect(()=>{
    if(autostarted.current||loading||!data) return;
    const query=new URLSearchParams(window.location.search);
    const seed=query.get("prompt")?.trim();
    if(query.get("start")!=="1"||!seed) return;
    autostarted.current=true;
    window.history.replaceState(null,"",window.location.pathname);
    if(!data.revision&&!data.active_job) void begin([],seed);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  },[loading,data]);
  function attachPart(part:string) {
    setAttached(previous=>previous.includes(part)||previous.length>=12?previous:[...previous,part]);
    changeMode("AI");
    setLayout(previous=>({...previous,right:true}));
  }
  async function decide(approve:boolean) {
    if (!job?.approval) return;
    setError("");setBusy(true);
    try {
      setJob(await api<Job>(`/jobs/${job.id}/approval`,json({proposal_id:job.approval.id,approve})));
      if (!approve) await refresh();
    } catch (error) {setError((error as Error).message);}
    finally {setBusy(false);}
  }
  async function filePicked(file:File){
    if(disabled)return;
    setError("");setBusy(true);
    try{setJob(await api<Job>(`/projects/${id}/import?filename=${encodeURIComponent(file.name)}`,{
      method:"POST",body:file,headers:{"Content-Type":"application/octet-stream"},
    }));}catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  async function copy(){
    setBusy(true);setError("");
    try{
      if(!session?.user){await guest();await refreshSession();}
      const target=await api<Project>(`/projects/${id}/duplicate`,{method:"POST"});
      router.push(`/projects/${target.id}`);
    }catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  async function restore(target:string){
    if(disabled||!revision||target===revision.id)return false;
    setBusy(true);setError("");
    try{
      await api(`/projects/${id}/revisions/${target}/restore`,{method:"POST"});
      setCompareId(null);
      await refresh();
      return true;
    }catch(e){setError((e as Error).message);return false;}finally{setBusy(false);}
  }
  /* One undo timeline for every change in the workspace: design revisions (builds, edits, restores) and view
     changes (hidden parts, isolate, view toggles, the layer cut and measuring points). Ctrl+Z undoes the most
     recent change of either kind; Ctrl+Shift+Z or Ctrl+Y redoes it. All view changes from one interaction are one
     step, however long it takes: an interaction runs from a press, click or key to the next one, so a whole drag or
     a held key is one step. Consecutive key presses that move the same slider also count as one interaction. */
  const view={hidden,isolate,flags,cut,points};
  type View=typeof view;
  type Step={kind:"view";state:View}|{kind:"revision";id:string};
  const [past,setPast]=useState<Step[]>([]);
  const [future,setFuture]=useState<Step[]>([]);
  const latest=useRef<View|null>(null);
  const recorded=useRef(false);  // The current interaction already has its undo step.
  const nudging=useRef<EventTarget|null>(null);  // The slider the current interaction moves by keyboard.
  const applying=useRef(false);
  const lastRevision=useRef<string|null>(null);
  const revisionMove=useRef(false);
  const historyKey=JSON.stringify(view);
  useEffect(()=>{
    const before=latest.current;
    latest.current=view;
    if(applying.current){applying.current=false;return;}
    if(before===null||JSON.stringify(before)===historyKey||recorded.current)return;
    recorded.current=true;
    setPast(old=>[...old.slice(-199),{kind:"view",state:before}]);setFuture([]);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  },[historyKey]);
  useEffect(()=>{
    function start(slider:EventTarget|null=null){nudging.current=slider;recorded.current=false;}
    function press(e:PointerEvent){if(e.isPrimary)start();}
    // Keyboard and assistive-technology clicks have no pointer press before them.
    function click(e:MouseEvent){if(e.detail===0)start();}
    function key(e:KeyboardEvent){
      if(e.repeat||["Control","Shift","Alt","Meta"].includes(e.key))return;
      const slider=e.target instanceof HTMLInputElement&&e.target.type==="range"&&
        /^(Arrow(Left|Right|Up|Down)|Page(Up|Down)|Home|End)$/.test(e.key)?e.target:null;
      if(!slider||slider!==nudging.current)start(slider);
    }
    // Capture on window, so an interaction starts before any handler changes the view.
    window.addEventListener("pointerdown",press,true);
    window.addEventListener("click",click,true);
    window.addEventListener("keydown",key,true);
    return ()=>{
      window.removeEventListener("pointerdown",press,true);
      window.removeEventListener("click",click,true);
      window.removeEventListener("keydown",key,true);
    };
  },[]);
  useEffect(()=>{
    const current=revision?.id??null, before=lastRevision.current;
    lastRevision.current=current;
    recorded.current=false;  // View changes after a revision belong after it on the timeline.
    if(revisionMove.current){revisionMove.current=false;return;}
    if(before&&current&&before!==current){setPast(old=>[...old.slice(-199),{kind:"revision",id:before}]);setFuture([]);}
  },[revision?.id]);
  function applyView(state:View){
    applying.current=JSON.stringify(state)!==historyKey;  // No re-render, no effect to clear the flag.
    recorded.current=false;  // A drag that continues after Ctrl+Z records a new step.
    setHidden(state.hidden);setIsolate(state.isolate);setFlags(state.flags);setCut(state.cut);setPoints(state.points);
  }
  async function step(direction:"undo"|"redo"){
    const from=direction==="undo"?past:future, setFrom=direction==="undo"?setPast:setFuture,
          setTo=direction==="undo"?setFuture:setPast;
    let next=from[from.length-1];
    // With nothing recorded yet (for example after a reload), undo steps back to the parent revision.
    if(!next&&direction==="undo"&&revision?.parent_id)next={kind:"revision",id:revision.parent_id};
    if(!next)return;
    if(next.kind==="view"){
      setTo(old=>[...old,{kind:"view",state:view}]);setFrom(old=>old.slice(0,-1));applyView(next.state);return;
    }
    if(disabled||!revision)return;
    const here=revision.id;
    revisionMove.current=true;
    if(await restore(next.id)){setTo(old=>[...old,{kind:"revision",id:here}]);setFrom(old=>old.slice(0,-1));}
    else revisionMove.current=false;
  }
  const canUndo=past.length>0||Boolean(revision?.parent_id);
  const canRedo=future.length>0;
  const undoBlocked=(direction:"undo"|"redo")=>{
    const next=(direction==="undo"?past:future).at(-1)??(direction==="undo"&&revision?.parent_id?{kind:"revision"}:null);
    return !next||(next.kind==="revision"&&disabled);
  };
  useEffect(()=>{
    function shortcut(e:KeyboardEvent){
      const target=e.target as HTMLElement;
      const typing=target.tagName==="TEXTAREA"||target.tagName==="SELECT"||target.isContentEditable||
        (target.tagName==="INPUT"&&!["range","checkbox","radio","button"].includes((target as HTMLInputElement).type));
      if(typing)return;  // Text fields keep their own undo.
      const key=e.key.toLowerCase();
      if((e.ctrlKey||e.metaKey)&&!e.altKey&&(key==="z"||key==="y")){
        e.preventDefault();
        void step(key==="y"||e.shiftKey?"redo":"undo");
        return;
      }
      if(e.key==="Escape"){setExportOpen(false);setPoints([]);setFlags(old=>({...old,measure:false,gizmo:false}));}
      if(e.key==="Backspace"&&flags.measure&&points.length){e.preventDefault();setPoints(old=>old.slice(0,-1));}
      if(e.key==="0"){setCamera("Isometric");setReset(n=>n+1);}
    }
    window.addEventListener("keydown",shortcut);
    return ()=>window.removeEventListener("keydown",shortcut);
  });
  function changeMode(next:WorkspaceMode, tool:ManualTool="model"){
    setWorkspaceMode(next);
    setManualTool(tool);
    setLayout(old=>({...old,right:true}));
    const url=new URL(window.location.href);
    url.searchParams.delete("tab");
    if(next==="Manual")url.searchParams.set("mode","manual");else url.searchParams.delete("mode");
    if(next==="Manual"&&tool!=="model")url.searchParams.set("tool",tool);else url.searchParams.delete("tool");
    window.history.replaceState(window.history.state,"",url);
  }
  async function saveName(e:React.FormEvent){
    e.preventDefault();
    try{await api(`/projects/${id}`,json({name,description:data?.description||""},"PATCH"));setEditingName(false);await refresh();}
    catch(error){setError((error as Error).message);}
  }
  const frame=playback?.draft.frames[playback.shown-1];
  const draftParts=useMemo(()=>{
    if(!playback)return undefined;
    const current=new Map<string,PreviewPart>((playback.base?.manifest.components??[]).map(part=>[part.id,part]));
    for(const frame of playback.draft.frames.slice(0,playback.shown)){
      if(frame.removed)current.delete(frame.part.id);
      else current.set(frame.part.id,{...frame.part,draftUrl:previewUrl(id,playback,frame.sequence)});
    }
    return [...current.values()];
  },[id,playback]);
  const visibleParts=draftParts??parts;
  const hiddenParts=draftParts?[]:isolate&&selected?parts.filter(part=>part.id!==selected).map(part=>part.id):hidden;
  const formats=exportPart==="assembly"?revision?.manifest.exports:parts.find(part=>part.id===exportPart)?.formats;
  const scale=units==="in"?25.4:1;
  const length=(mm:number)=>`${(mm/scale).toFixed(2)} ${units}`;
  // Layer view: the cut runs across the visible parts' combined bounds, in assembly millimetres.
  const shown=visibleParts.filter(part=>!hiddenParts.includes(part.id)&&part.world_bounds);
  const axisIndex={x:0,y:1,z:2}[cut.axis];
  const span=shown.length?[Math.min(...shown.map(part=>part.world_bounds![0][axisIndex])),Math.max(...shown.map(part=>part.world_bounds![1][axisIndex]))]:[0,0];
  const cutValue=span[0]+(span[1]-span[0])*cut.fraction;
  const layer:LayerCut|null=flags.layers&&!draftParts&&shown.length?{axis:cut.axis,value:cutValue,flip:cut.flip,xray:cut.xray}:null;
  const atCut=layer?shown.filter(part=>part.world_bounds![0][axisIndex]<=cutValue&&part.world_bounds![1][axisIndex]>=cutValue):[];
  const hasPins=parts.some(part=>part.pins&&Object.keys(part.pins).length);
  const connections=revision?.design.graph.connections??[];
  const displayedReport=(job?.status==="failed" || (job?.status==="completed" && !job.revision_id)) && job.report
    && (!job.report.verified_revision_id || job.report.verified_revision_id===revision?.id)?job.report:revision?.manifest.engineering_report;
  if(loading)return <div className="workspace-root"><header className="workspace-header"><Brand/></header><Loading/></div>;
  if(!data)return <div className="workspace-root"><header className="workspace-header"><Brand/><Link className="button" href="/projects">Projects</Link></header><ErrorNote error={error||"Project unavailable."}/></div>;
  return <MotionConfig reducedMotion="user"><div className="workspace-root">
    <header className="workspace-header">
      <div className="workspace-identity"><Brand compact/><span className="header-divider"/>
        <Link href="/projects" className="icon-button" aria-label="Back to projects" title="Back to projects"><ArrowLeft size={17}/></Link>
        {editingName?<form className="rename-form" onSubmit={saveName}><input aria-label="Project name" value={name} onChange={e=>setName(e.target.value)} maxLength={100} required autoFocus/>
          <button className="icon-button" aria-label="Save project name"><Check size={17}/></button></form>:
          <button className="project-title" disabled={!!data.example} title="Rename project" onClick={()=>{setEditingName(true);setName(data.name);}}>{data.name}</button>}
        {data.example&&<span className="example-label">Example</span>}
      </div>
      <nav className="workspace-tabs" aria-label="Project workspaces">
        {([{name:"AI",Icon:Sparkles},{name:"Manual",Icon:Settings2}] as const).map(({name,Icon})=>
          <button key={name} aria-current={workspaceMode===name?"page":undefined} onClick={()=>changeMode(name)}><Icon size={17}/><span>{name}</span></button>)}
      </nav>
      <div className="workspace-actions">
        {data.example&&<button className="button" onClick={()=>void copy()} disabled={busy}><Copy size={15}/> {data.example?.startsWith("lib:")?"Use this design":"Make a copy"}</button>}
        <button className="button primary verify-button" disabled={disabled||!revision} onClick={()=>{
          if(manualTool!=="model")changeMode("Manual");setBottom("Validation");setLayout(old=>({...old,bottom:true}));
          setVerifyRun("starting");void begin([],"",undefined,true);
        }} title={revision?"Run engineering checks for the saved revision":"Build a revision to verify"}><ShieldCheck size={17}/> Verify</button>
        <button className="button" disabled={!revision||!revision.manifest.verification?.length} onClick={()=>setTestLab(true)}
          title={revision?.manifest.verification?.length?"Watch simulations of the physical tests":"Build a verified revision to test"}>
          <FlaskConical size={16}/> Test</button>
        {testLab&&revision&&<TestLab project={id} revision={revision} onClose={()=>setTestLab(false)}/>}
        {verifyRun&&revision&&<VerifyRun project={id} revision={revision} stage={stage||null}
          running={verifyRun!=="done"} failed={verifyRun!=="done"?null:job?.status==="failed"?(job.error||"the checks could not run"):error||null}
          onClose={()=>setVerifyRun(null)}/>}
        {revision&&<div className="export-control"><button className="button" aria-expanded={exportOpen} onClick={()=>setExportOpen(!exportOpen)}>
          <Download size={15}/> Export <ChevronDown size={13}/></button>
          {exportOpen&&<div className="export-menu">
            <label>Target<select aria-label="Target" value={exportPart} onChange={e=>setExportPart(e.target.value)}>
              <option value="assembly">Assembly</option>{parts.map(part=><option key={part.id} value={part.id}>{part.name}</option>)}</select></label>
            <div className="export-formats">{formats?.map(format=><a className="button" key={format}
                href={asset(id,revision.id,exportPart,format,true)}>{format.toUpperCase()}</a>)}</div>
            <a href={docs(id,revision.id,"json")}>Product specification <Download size={13}/></a>
            <a href={docs(id,revision.id,"csv")}>Bill of materials <Download size={13}/></a>
          </div>}</div>}
        <Link href="/settings" className="icon-button" aria-label="Settings" title="Settings"><Settings2 size={18}/></Link>
      </div>
    </header>
    {error&&<ErrorNote error={error} onClose={()=>setError("")}/>}
    {data.example&&<div className="example-banner"><Box size={14}/><span>Example project. Make a copy to edit its design.</span>
      <button onClick={()=>void copy()} disabled={busy}>Make a copy <ArrowRight size={13}/></button></div>}
    {waitingApproval&&job.approval&&<div className="approval-backdrop">
      <section className="approval-panel" role="dialog" aria-modal="true" aria-labelledby="approval-title" aria-describedby="approval-text">
        <h2 id="approval-title"><ShieldCheck size={19}/> Replace your manual edits?</h2>
        <p id="approval-text">This AI change would overwrite values you set by hand.</p>
        <ul>{job.approval.parts.map(part=><li key={part.id}><strong>{part.name}</strong>
          {part.changes.map(change=><span key={change}>{change}</span>)}</li>)}</ul>
        {job.approval.summary&&<details><summary>About the whole change</summary><p>{job.approval.summary}</p></details>}
        <p className="approval-note">Keeping your edits discards this AI change. If you allow it, you can still undo it.</p>
        <div className="approval-actions"><button className="button" autoFocus disabled={busy} onClick={()=>void decide(false)}>Keep my edits</button>
          <button className="button primary" disabled={busy} onClick={()=>void decide(true)}>Allow change</button></div>
      </section>
    </div>}

    {workspaceMode==="Manual"&&manualTool!=="model"&&<div className="manual-tool-back">
      <button className="button" onClick={()=>changeMode("Manual")}><ArrowLeft size={14}/> Back to assembly</button>
      <span>{manualTool==="wiring"?"Wiring & BOM":"Print setup"}</span>
    </div>}
    {workspaceMode==="Manual"&&manualTool==="wiring"?<Hardware project={data} revision={revision} disabled={disabled} apply={apply}/>:
      workspaceMode==="Manual"&&manualTool==="print"?<PrintWorkspace key={revision?.id||"empty"} project={data} revision={revision} selected={selected}/>:
      <div className={`builder-layout ${layout.left?"":"hide-left"} ${layout.right?"":"hide-right"}`}>
        <aside className="builder-left">
          <div className="panel-tabs">
            {layout.left&&<><button aria-pressed={left==="Parts"} onClick={()=>setLeft("Parts")}><Layers3 size={15}/> Parts</button>
              <button aria-pressed={left==="History"} onClick={()=>setLeft("History")}><History size={15}/> History</button></>}
            <button className="icon-button collapse-button" title={layout.left?"Collapse project panel":"Open project panel"}
              aria-label={layout.left?"Collapse project panel":"Open project panel"} onClick={()=>setLayout({...layout,left:!layout.left})}>
              {layout.left?<PanelLeftClose size={16}/>:<ChevronRight size={16}/>}</button>
          </div>
          {layout.left&&(left==="Parts"?<>
            <div className="tree-header"><ChevronsUpDown size={13}/> {draftParts?"Draft assembly":"Assembly"} <span>{visibleParts.length}</span></div>
            <div className="part-tree">
              {visibleParts.map(part=><div key={part.id} className={`tree-row ${selected===part.id?"selected":""}`}>
                <button className="part-name" aria-pressed={selected===part.id} onClick={()=>setSelected(part.id)}>
                  <span className="part-dot" style={{background:part.color}}/>{part.name}</button>
                {!data.example&&<button className="icon-button part-context" aria-label={`Attach ${part.name} to AI context`}
                  title={`Attach ${part.name} to AI context`} aria-pressed={attached.includes(part.id)} disabled={disabled}
                  onClick={()=>{setSelected(part.id);attachPart(part.id);}}><Paperclip size={14}/></button>}
                <button className="icon-button" aria-label={`${hidden.includes(part.id)?"Show":"Hide"} ${part.name}`}
                  onClick={()=>setHidden(old=>old.includes(part.id)?old.filter(key=>key!==part.id):[...old,part.id])}>
                  {hidden.includes(part.id)?<EyeOff size={14}/>:<Eye size={14}/>}</button>
              </div>)}
              {!visibleParts.length&&<p className="panel-help">CAD and catalog hardware share this assembly.</p>}
            </div>
            <div className="tree-actions">
              {workspaceMode==="Manual"&&<><button className="button full" disabled={disabled&&!catalogOpen} aria-expanded={catalogOpen}
                onClick={()=>setCatalogOpen(open=>!open)}><CircuitBoard size={14}/> Add hardware</button>
              {catalogOpen&&<BuilderCatalog parts={parts} disabled={disabled} apply={apply}/>}
              <button className="button full" disabled={(disabled&&!modulesOpen)||!revision} aria-expanded={modulesOpen}
                onClick={()=>setModulesOpen(open=>!open)}><Layers3 size={14}/> Add module</button>
              {modulesOpen&&revision&&<ModulePicker parts={parts} disabled={disabled} apply={apply}
                printable={new Set(revision.design.graph.components.filter(part=>part.printable!==false).map(part=>part.id))}/>}
              <button className="button full" disabled={disabled} onClick={()=>input.current?.click()}><Upload size={14}/> Import CAD</button>
              <input ref={input} type="file" accept=".step,.stp,.stl,.obj" hidden onChange={e=>{
                const file=e.target.files?.[0];if(file)void filePicked(file);e.target.value="";
              }}/></>}
              <button className="button full" disabled={!selected} aria-pressed={isolate} onClick={()=>setIsolate(!isolate)}>
                <Focus size={14}/>{isolate?"Show all parts":"Isolate selection"}</button>
            </div>
          </>:<div className="history-list">
            {data.history.length===0&&<p className="panel-help">Saved designs will appear here.</p>}
            {data.history.map((r,i)=><div className={`history-item ${r.id===revision?.id?"current":""}`} key={r.id}>
              <div><span>{r.id===revision?.id?"Current revision":`Revision ${data.history.length-i}`}</span>
                <small>{new Date(r.created_at).toLocaleString()}</small></div>
              <strong>{r.instruction}</strong>
              <small>{r.provider==="manual"?"Edited by you":r.provider==="local"?"Typed command":r.model||r.provider}{typeof r.usage.input_tokens==="number"&&` · ${r.usage.input_tokens+(r.usage.output_tokens||0)} tokens`}</small>
              {r.id!==revision?.id&&<div className="split-buttons">
                <button className="button" onClick={()=>setCompareId(compareId===r.id?null:r.id)}>{compareId===r.id?"Close comparison":"Compare"}</button>
                <button className="button" disabled={disabled} onClick={()=>void restore(r.id)}>Restore</button>
              </div>}
            </div>)}
          </div>)}
        </aside>
        <main className="builder-center">
          <div className="viewport-shell" ref={viewport}>
            <div className="viewport-toolbar">
              <select aria-label="Camera preset" value={camera} onChange={e=>setCamera(e.target.value)}>
                {["Isometric","Top","Front","Right"].map(view=><option key={view}>{view}</option>)}</select>
              <button className="icon-button" title="Toggle orthographic camera" aria-label="Orthographic camera" aria-pressed={orthographic}
                onClick={()=>setOrthographic(!orthographic)}><Box size={16}/></button>
              <span className="toolbar-divider"/>
              {viewportTools.map(({key,label,Icon})=><button key={key} className="icon-button" aria-label={label} title={label}
                aria-pressed={flags[key]} disabled={key==="gizmo"&&disabled} onClick={()=>{
                  if(key==="measure")setPoints([]);
                  setFlags(old=>({...old,[key]:!old[key],...(key==="measure"?{gizmo:false}:key==="gizmo"?{measure:false,exploded:false}:{})}));
                }}><Icon size={16}/></button>)}
              <span className="toolbar-divider"/>
              <button className="icon-button" aria-label="Reset view" title="Reset view" onClick={()=>{setCamera("Isometric");setReset(n=>n+1);}}><RotateCcw size={16}/></button>
              <button className="icon-button" aria-label="Fullscreen viewport" title="Fullscreen viewport" onClick={()=>{
                if(document.fullscreenElement)void document.exitFullscreen();else void viewport.current?.requestFullscreen().catch(()=>setError("Fullscreen is unavailable in this browser."));
              }}><Maximize size={16}/></button>
            </div>
            {comparison&&revision&&!draftParts?<div className="comparison-view">
              <div><span>Earlier revision</span><Viewport project={id} revision={comparison.revision} grid/></div>
              <div><span>Current revision</span><Viewport project={id} revision={revision} grid/></div>
              <aside><GitCompareArrows size={15}/>
                {comparison.diff.parameters.map(p=><span key={p.key}>{p.key}: {p.before?.value??"—"} → {p.after?.value??"—"} mm</span>)}
                <span>{comparison.diff.components.length} component changes</span>
                <button className="button" onClick={()=>setCompareId(null)}>Close comparison</button>
              </aside>
            </div>:<><Viewport project={id} revision={playback?playback.base:revision}
              draftParts={draftParts} draftKey={playback?.draft.token} onDraftReady={setReadyDraft} {...flags}
              {...(draftParts?{exploded:false,gizmo:false,measure:false}:null)} layer={layer} measurePoints={points}
              onMeasureResult={setMeasureResult}
              view={camera} orthographic={orthographic} reset={reset} selected={selected} hidden={hiddenParts}
              motionPose={draftParts?null:motionPose} onSelect={setSelected}
              onMeasure={pick=>setPoints(old=>[...old.slice(-11),pick])}
              onMove={(part,position)=>{
                if(!revision)return;
                const stored=revision.design.graph.components.find(item=>item.id===part);
                const previous=parts.find(item=>item.id===part);
                if(stored&&previous)apply({tool:"modify_component",component_id:part,
                  position:position.map((value,i)=>+(value+stored.position[i]-previous.position[i]).toFixed(4))});
              }}/>
              {!visibleParts.length&&<div className="workspace-empty"><div className="empty-model-icon"><Box size={39} strokeWidth={1.1}/></div>
              <h2>{hasActive?"Building your design":"A blank assembly"}</h2>
              <p>{hasActive?job?.plan_summary||stage:"Describe your prototype with AI, or start in Manual with a solid or a hardware part."}</p></div>}</>}
            {frame&&<div className="build-preview" role="status" aria-label="Live draft">
              <span><Circle size={8} fill="currentColor"/> Live draft</span>
              <strong>{frame.action} · {frame.part.name}</strong>
            </div>}
            {layer&&<div className="layer-panel" role="group" aria-label="Layer view">
              <div className="layer-axes">{AXES.map(axis=><button key={axis.key} aria-pressed={cut.axis===axis.key}
                onClick={()=>setCut(old=>({...old,axis:axis.key}))}>{axis.label}</button>)}</div>
              <label><span>Cut at <strong data-testid="layer-value">{length(cutValue-span[0])}</strong> of {length(span[1]-span[0])}</span>
                <input type="range" min={0} max={1} step={.005} value={cut.fraction} aria-label="Cut position"
                  onChange={e=>setCut(old=>({...old,fraction:+e.target.value}))}/></label>
              <div className="layer-options">
                <label><input type="checkbox" checked={cut.flip} onChange={e=>setCut(old=>({...old,flip:e.target.checked}))}/> Keep the other side</label>
                <label><input type="checkbox" checked={cut.xray} onChange={e=>setCut(old=>({...old,xray:e.target.checked}))}/> See-through housing</label>
              </div>
              <p data-testid="layer-contents"><span>At this cut</span>{atCut.length?atCut.map(part=>part.name).join(", "):"Nothing"}</p>
            </div>}
            <div className="viewport-caption">{visibleParts.length>0?`${visibleParts.length} PART${visibleParts.length===1?"":"S"} · ${units.toUpperCase()}`:"ASSEMBLY ORIGIN"}
              {!draftParts&&flags.measure&&<span data-testid="measure-readout"> · {measureResult?
                `Along surface ${length(measureResult.surface)} · straight ${length(measureResult.straight)} · ${measureResult.points} points`+
                (measureResult.onSurface?"":" · part of the path is not on one surface"):
                points.length===1?"Click the next point":"Click a point on the model"}</span>}
              {!draftParts&&flags.wiring&&<span> · {flags.exploded?"Wiring hides in the exploded view":!connections.length?"No wiring in this design":
                hasPins?`${connections.length} wires`:"Rebuild this revision to show wires in 3D"}</span>}
            </div>
          </div>
          <div className="builder-bottom">
            <div className="panel-tabs">
              <button aria-pressed={bottom==="Validation"&&layout.bottom} onClick={()=>{setBottom("Validation");setLayout({...layout,bottom:true});}}><ScanLine size={15}/> Validation</button>
              <button aria-pressed={bottom==="Motion"&&layout.bottom} onClick={()=>{
                setBottom("Motion");setLayout({...layout,bottom:true});setCompareId(null);
                setFlags(old=>({...old,gizmo:false,exploded:false,measure:false}));
              }}><Clapperboard size={15}/> Motion</button>
              <button aria-pressed={bottom==="Activity"&&layout.bottom} onClick={()=>{setBottom("Activity");setLayout({...layout,bottom:true});}}><History size={15}/> Activity</button>
              <button aria-pressed={bottom==="Production"&&layout.bottom} onClick={()=>{setBottom("Production");setLayout({...layout,bottom:true});}}><Factory size={15}/> Production</button>
              <span className="bottom-status" role="status">{waitingApproval?"Awaiting approval":playback?"Playing build preview":hasActive?<><LoaderCircle size={14} className="spin"/>{stage}</>:
                revision?<><Circle size={8} fill="currentColor"/> {displayedReport?.verified_revision_id?"Checks complete":"Revision saved"}</>:"No revision"}</span>
              <button className="icon-button" aria-label={layout.bottom?"Collapse status panel":"Open status panel"} onClick={()=>setLayout({...layout,bottom:!layout.bottom})}><PanelBottomClose size={16}/></button>
            </div>
            {layout.bottom&&<div className={`status-rows ${bottom==="Validation"?"engineering-panel":
              bottom==="Motion"?"motion-panel":bottom==="Production"?"production-panel":""}`}>
              {bottom==="Validation"?draftParts?<p className="panel-help">Engineering checks appear with the saved revision.</p>:<EngineeringValidation id={id} revision={revision}
                report={displayedReport}
                disabled={disabled} selectPart={part=>{setSelected(part);setHidden(old=>old.filter(item=>item!==part));}}
                prompt={text=>{changeMode("AI");setPrompt(text);setMode("provider");setModeTouched(true);}}
                changeProfile={profile=>void begin([], "", profile)}
                resume={job && (job.status==="failed" || (job.status==="cancelled" && job.stage!=="AI proposal declined")) ? ()=> {
                  api<Job>(`/jobs/${job.id}/resume`,{method:"POST"}).then(setJob).catch(e=>setError(e.message));
                } : undefined}/>:bottom==="Motion"?
                <MotionWorkspace key={`${revision?.id??"empty"}:${selected??""}`} part={selectedPart} parts={parts}
                  studies={studies} disabled={disabled} onPose={setMotionPose} apply={apply}/>:bottom==="Production"?
                <><Production project={id} revision={revision} disabled={disabled||!!data.example}/>
                  {revision&&!data.example&&<PrototypeShipping project={id} revisionId={revision.id} budget={budget}
                    disabled={disabled} onLimit={setLimit} onShipped={loadBudget}/>}</>:
                job?.events.map((event,index)=><div key={index}><span className="event-time">{new Date(event.at).toLocaleTimeString()}</span><span>{event.stage}{event.message&&` · ${event.message}`}</span></div>)||<p>New engineering jobs appear here.</p>}
            </div>}
          </div>
        </main>
        <aside className="builder-right">
          <div className="panel-tabs">
            <button className="icon-button" title={layout.right?"Collapse editing panel":"Open editing panel"} aria-label={layout.right?"Collapse editing panel":"Open editing panel"}
              onClick={()=>setLayout({...layout,right:!layout.right})}>{layout.right?<PanelRightClose size={16}/>:<ChevronLeft size={16}/>}</button>
            {layout.right&&<span className="editor-title">{workspaceMode==="AI"?<Sparkles size={15}/>:<Settings2 size={15}/>}
              {workspaceMode==="AI"?"Craftors chat":"Assembly tools"}</span>}
          </div>
          {layout.right&&(workspaceMode==="Manual"?<>
            <div className="manual-tools">
              <button className="button" onClick={()=>changeMode("Manual","wiring")}><CircuitBoard size={15}/> Wiring & BOM</button>
              <button className="button" onClick={()=>changeMode("Manual","print")}><Printer size={15}/> Print setup</button>
            </div>
            <Properties revision={revision} selected={selected} disabled={disabled} units={units} apply={apply}/>
          </>:
            <div className="builder-chat">
              <div className="chat-thread" ref={chat}>
                <div className="chat-welcome"><span><Sparkles size={19}/></span><h3>What are we building?</h3>
                  <p>Describe a product or request a change to the current assembly.</p></div>
                {!data.messages.length&&!disabled&&<div className="chat-suggestions">{suggestions.map(([label,suggested])=>
                  <button key={label} onClick={()=>setPrompt(suggested)}>{label}<ArrowRight size={14}/></button>)}</div>}
                {data.messages.map(message=><motion.div initial={{opacity:.75,y:4}} animate={{opacity:1,y:0}}
                  className={`chat-message ${message.role}`} key={message.id}>
                  <strong>{message.role==="user"?"You":"Craftors"}</strong><p>{message.content}</p></motion.div>)}
                {!waitingApproval&&(hasActive||playback)&&<div className="chat-message" role="status">
                  <strong><LoaderCircle size={14} className="spin"/> {frame?frame.action:stage}</strong>
                  {(frame||job?.plan_summary)&&<p>{frame?.part.name||job?.plan_summary}</p>}</div>}
              </div>
              {budget&&mode==="provider"&&<UsageMeter budget={budget} compact/>}
              {limit&&<LimitDialog limit={limit} onFinish={revision?()=>void finishProduct():undefined} onClose={()=>setLimit(null)}/>}
              <form className="chat-compose" onSubmit={e=>{e.preventDefault();
                if(mode==="local"&&/^(?:show (?:the )?)?exploded view[.!]?$/i.test(prompt.trim())&&parts.length){setFlags(old=>({...old,exploded:true}));setPrompt("");return;}
                if(prompt.trim())void begin([],prompt.trim());}}>
                {(selectedPart||attached.length>0)&&<div className="context-parts">
                  {attached.map(part=>{const item=parts.find(candidate=>candidate.id===part);return item&&
                    <button type="button" key={part} className="context-chip" aria-label={`Remove ${item.name} from AI context`}
                      onClick={()=>setAttached(items=>items.filter(key=>key!==part))}><span style={{background:item.color}}/>{item.name}<X size={13}/></button>;
                  })}
                  {selectedPart&&!attached.includes(selectedPart.id)&&<button type="button" className="button" disabled={disabled||attached.length>=12}
                    onClick={()=>attachPart(selectedPart.id)}><Paperclip size={14}/> Attach selected</button>}
                </div>}
                <textarea aria-label="Message Craftors" placeholder={data.example?"Make a copy to start editing":"Ask Craftors to design or modify…"}
                  rows={3} value={prompt} onChange={e=>setPrompt(e.target.value)} maxLength={3000} disabled={!!data.example}
                  onKeyDown={e=>{if((e.ctrlKey||e.metaKey)&&e.key==="Enter")e.currentTarget.form?.requestSubmit();}}/>
                <div className="compose-actions"><select aria-label="Design mode" value={mode} onChange={e=>{setMode(e.target.value as typeof mode);setModeTouched(true);}}>
                  <option value="local">Local commands</option><option value="provider">AI provider{provider?.configured?"":" · Unconfigured"}</option></select>
                  {hasActive&&!waitingApproval?<button type="button" className="button" onClick={()=>{
                    if(job)api<Job>(`/jobs/${job.id}/cancel`,{method:"POST"}).then(next=>{setPlayback(null);setJob(next);void refresh();})
                      .catch(e=>setError(e.message));
                  }}>Cancel</button>:<button className="icon-button send-button" aria-label="Send message" disabled={disabled||!prompt.trim()}><ArrowUp size={19}/></button>}</div>
              </form>
            </div>)}
        </aside>
      </div>}
    <footer className="workspace-footer"><span><Circle size={8} fill="currentColor"/> {hasActive?stage:"Engineering workspace"}</span>
      {hasActive&&!waitingApproval&&workspaceMode==="Manual"&&<button className="button" onClick={()=>{if(job)api<Job>(`/jobs/${job.id}/cancel`,{method:"POST"}).then(next=>{setPlayback(null);setJob(next);void refresh();}).catch(e=>setError(e.message));}}>Cancel job</button>}
      <div>
        <button className="icon-button" aria-label="Undo" title="Undo the last change (Ctrl+Z)" disabled={!canUndo||undoBlocked("undo")}
          onClick={()=>void step("undo")}><Undo2 size={15}/></button>
        <button className="icon-button" aria-label="Redo" title="Redo (Ctrl+Shift+Z or Ctrl+Y)" disabled={!canRedo||undoBlocked("redo")}
          onClick={()=>void step("redo")}><Redo2 size={15}/></button>
        <span>{units.toUpperCase()}</span>
      </div>
    </footer>
  </div></MotionConfig>;
}

