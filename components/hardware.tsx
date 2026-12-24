"use client";

import { useEffect, useState } from "react";
import { Background, Controls, Handle, MarkerType, Position, ReactFlow, type Node, type NodeProps } from "@xyflow/react";
import "@xyflow/react/dist/style.css";
import { Cable, CircuitBoard, Download, Move3D, Plus, Search, Trash2 } from "lucide-react";
import { api, docs, type Catalog, type Connection, type Operation, type Project, type Revision, type Vector } from "@/lib/api";
import { VectorFields } from "./properties";
import { ErrorNote } from "./ui";
import Viewport from "./viewport";

const defaultPosition=(key:string):Vector=>[key==="battery"?24:key==="sensor"?-23:0,0,5];
type WiringNode=Node<{label:string;inputs:string[];outputs:string[]},"wiring">;

function WiringCard({data}:NodeProps<WiringNode>){
  return <div className="wiring-node-card">
    {data.inputs.map((pin,index)=><Handle key={pin} id={pin} type="target" position={Position.Top}
      style={{left:`${100*(index+1)/(data.inputs.length+1)}%`}}/>)}
    <strong>{data.label}</strong>
    {data.outputs.map((pin,index)=><Handle key={pin} id={pin} type="source" position={Position.Bottom}
      style={{left:`${100*(index+1)/(data.outputs.length+1)}%`}}/>)}
  </div>;
}

const nodeTypes={wiring:WiringCard};

export function Hardware({project,revision,disabled,apply}:{project:Project;revision:Revision|null;disabled:boolean;
  apply:(...operations:Operation[])=>void}) {
  const [catalog,setCatalog]=useState<Catalog[]>([]);
  const [error,setError]=useState("");
  const [search,setSearch]=useState("");
  const [selection,setSelection]=useState("battery");
  const [pinA,setPinA]=useState("");
  const [pinB,setPinB]=useState("");
  const [partA,setPartA]=useState("");
  const [partB,setPartB]=useState("");
  const [tab,setTab]=useState<"diagram"|"board"|"bom"|"placement">("diagram");
  const [location,setLocation]=useState<Vector>(defaultPosition("battery"));
  const [rotation,setRotation]=useState<Vector>([0,0,0]);
  useEffect(()=>{api<Catalog[]>("/catalog").then(setCatalog).catch(e=>setError(e.message));},[]);
  const [boardView,setBoardView]=useState<"board"|"schematic">("board");
  const entry=catalog.find(item=>item.id===selection);
  const board=revision?.manifest.engineering_report?.builds?.pcb;
  const boardFile=(name:string)=>`/api/projects/${project.id}/revisions/${revision?.id}/pcb/${name}`;
  const view=tab==="board"&&!board?.files?.length?"diagram":tab;
  const hardware=revision?.design.graph.components.filter(part=>part.catalog_id)??[];
  const pinned=hardware.filter(part=>Object.keys(catalog.find(item=>item.id===part.catalog_id)?.pins||{}).length>0);
  const connections=revision?.design.graph.connections??[];
  const pinMap=(key:string)=>Object.keys(catalog.find(item=>item.id===pinned.find(part=>part.id===key)?.catalog_id)?.pins||{});
  const nodes:WiringNode[]=pinned.map((part,i)=>({id:part.id,type:"wiring",
    position:{x:45+(i%2)*235,y:46+Math.floor(i/2)*124},
    data:{label:part.name,
      inputs:Array.from(new Set(connections.filter(wire=>wire.component_b===part.id).map(wire=>wire.pin_b))),
      outputs:Array.from(new Set(connections.filter(wire=>wire.component_a===part.id).map(wire=>wire.pin_a))),
    }}));
  const edges=connections.map((wire,index)=>({id:String(index),source:wire.component_a,target:wire.component_b,
    sourceHandle:wire.pin_a,targetHandle:wire.pin_b,label:`${wire.pin_a} → ${wire.pin_b}`,
    style:{stroke:"#1f4fd1",strokeWidth:1.6},labelStyle:{fill:"#0e1a2b",fontSize:9},
    labelBgPadding:[4,3] as [number,number],labelBgStyle:{fill:"#f3f4f1"},markerEnd:{type:MarkerType.ArrowClosed,color:"#1f4fd1"}}));
  const saveWire=(next:Connection[])=>apply({tool:"create_assembly",connections:next});
  function selectPart(key:string){
    setSelection(key);setLocation(defaultPosition(key));setRotation([0,0,0]);
  }
  function place(key:string,position:Vector,angles:Vector){
    apply({tool:"place_hardware_component",catalog_id:key,position,rotation:angles});
  }
  return <div className="hardware-layout">
    <aside className="hardware-catalog">
      <h2><CircuitBoard size={18}/> Component catalog</h2>
      {error&&<ErrorNote error={error}/>}
      <label className="search"><Search size={15}/><input placeholder="Search hardware" aria-label="Search hardware"
        value={search} onChange={e=>setSearch(e.target.value)}/></label>
      <div className="catalog-list">{catalog.filter(item=>`${item.name} ${item.category}`.toLowerCase().includes(search.toLowerCase())).map(item=>
        <button key={item.id} aria-pressed={selection===item.id} onClick={()=>selectPart(item.id)}
          draggable={!disabled} onDragStart={event=>{
            event.dataTransfer.setData("application/x-craftors-component",item.id);
            event.dataTransfer.effectAllowed="copy";
            setTab("placement");
          }}>
          <span className="part-dot" style={{background:item.color}}/><span><strong>{item.name}</strong><small>{item.category}</small></span>
        </button>)}</div>
      {entry&&<div className="catalog-detail"><strong>{entry.name}</strong><span>{entry.dimensions.join(" × ")} mm</span>
        <p>{entry.provenance}</p><p>{entry.mounting_points.length} mounting points{entry.connectors.length>0&&` · ${entry.connectors.map(c=>c.label).join(", ")}`}</p>
        {Object.keys(entry.pins).length>0&&<p>{Object.entries(entry.pins).map(([pin,voltage])=>voltage===null?pin:`${pin} ${voltage} V`).join(" · ")}</p>}
        <button className="button primary full" disabled={disabled} onClick={()=>place(entry.id,location,rotation)}>
          <Plus size={15}/> Add to assembly</button></div>}
    </aside>
    <section className="hardware-main">
      <div className="mode-header"><div className="segmented">
        <button aria-pressed={view==="diagram"} onClick={()=>setTab("diagram")}><Cable size={15}/> Wiring</button>
        {!!board?.files?.length&&<button aria-pressed={view==="board"} onClick={()=>setTab("board")}><CircuitBoard size={15}/> Circuit board</button>}
        <button aria-pressed={view==="placement"} onClick={()=>setTab("placement")}><Move3D size={15}/> Placement</button>
        <button aria-pressed={view==="bom"} onClick={()=>setTab("bom")}>Bill of materials</button></div>
      {revision&&<a href={docs(project.id,revision.id,"csv")} className="button"><Download size={15}/> BOM CSV</a>}</div>
      {view==="board"&&board?<>
        <div className="pcb-toolbar">
          <div className="segmented">
            <button aria-pressed={boardView==="board"} onClick={()=>setBoardView("board")}>Layout</button>
            <button aria-pressed={boardView==="schematic"} onClick={()=>setBoardView("schematic")}>Schematic</button></div>
          <span>{board.size_mm?.join(" × ")} mm · {board.layers} layers · {board.parts} parts · {board.vias} {board.vias===1?"via":"vias"}</span>
        </div>
        <p className={`pcb-status ${board.fabrication?board.kicad_checked?"ready":"review":"failed"}`} role="status">
          {!board.fabrication?"A board check failed, so the fabrication files are withheld. See the failed findings in Verify.":
            board.kicad_checked?"KiCad's electrical and design rule checks report no errors. Build and test one board before ordering more.":
            "Our geometric checks pass, but KiCad's own checks have not run. Open the project in KiCad and run both before you order."}</p>
        <div className="pcb-canvas"><img src={boardFile(`${boardView}.svg`)} alt={boardView==="board"?
          "Carrier board seen from the component side. Top copper is red, bottom copper is blue.":"Carrier board schematic"}/></div>
        <div className="pcb-downloads">
          {board.fabrication&&<a className="button primary" href={boardFile("fabrication.zip")}><Download size={15}/> Gerbers and drills</a>}
          <a className="button" href={boardFile("carrier.kicad_pro")}>KiCad project</a>
          <a className="button" href={boardFile("carrier.kicad_sch")}>KiCad schematic</a>
          <a className="button" href={boardFile("carrier.kicad_pcb")}>KiCad board</a>
          <a className="button" href={boardFile("cables.csv")}>Cable list</a>
          <a className="button" href={boardFile("assembly.csv")}>Assembly list</a>
        </div>
      </>:view==="diagram"?<>
        <div className="wiring-canvas" aria-label="Wiring diagram">
          {nodes.length?<ReactFlow key={revision?.id} nodeTypes={nodeTypes} defaultNodes={nodes} defaultEdges={edges} fitView fitViewOptions={{padding:.25}}
            nodesConnectable={false} colorMode="dark" minZoom={.3}>
            <Background color="#c3c8cc" gap={20}/><Controls showInteractive={false}/>
          </ReactFlow>:<div className="wiring-empty"><Cable size={28}/><p>Add a catalog component with pins to start wiring.</p></div>}
        </div>
        <form className="wire-form" onSubmit={e=>{e.preventDefault();saveWire([...connections,
          {component_a:partA,pin_a:pinA,component_b:partB,pin_b:pinB}]);}}>
          <label>From component<select value={partA} onChange={e=>{setPartA(e.target.value);setPinA("");}} required>
            <option value="">Choose component</option>{pinned.map(part=><option key={part.id} value={part.id}>{part.name}</option>)}</select></label>
          <label>From pin<select value={pinA} onChange={e=>setPinA(e.target.value)} required>
            <option value="">Pin</option>{pinMap(partA).map(pin=><option key={pin}>{pin}</option>)}</select></label>
          <label>To component<select value={partB} onChange={e=>{setPartB(e.target.value);setPinB("");}} required>
            <option value="">Choose component</option>{pinned.map(part=><option key={part.id} value={part.id}>{part.name}</option>)}</select></label>
          <label>To pin<select value={pinB} onChange={e=>setPinB(e.target.value)} required>
            <option value="">Pin</option>{pinMap(partB).map(pin=><option key={pin}>{pin}</option>)}</select></label>
          <button className="button primary" disabled={disabled||!pinA||!pinB}><Plus size={15}/> Connect pins</button>
        </form>
        {connections.length>0&&<div className="wire-list">{connections.map((wire,index)=><div key={index}>
          <span>{hardware.find(p=>p.id===wire.component_a)?.name} · {wire.pin_a} → {hardware.find(p=>p.id===wire.component_b)?.name} · {wire.pin_b}</span>
          <button className="icon-button" aria-label="Remove connection" disabled={disabled} onClick={()=>saveWire(connections.filter((_,i)=>i!==index))}><Trash2 size={15}/></button>
        </div>)}</div>}
      </>:view==="placement"?<>
        <div className="hardware-placement-scene" onDragOver={event=>{
          if(!disabled && event.dataTransfer.types.includes("application/x-craftors-component")){
            event.preventDefault();event.dataTransfer.dropEffect="copy";
          }
        }} onDrop={event=>{
          const key=event.dataTransfer.getData("application/x-craftors-component");
          if(disabled||!catalog.some(item=>item.id===key))return;
          event.preventDefault();
          selectPart(key);
          place(key,key===selection?location:defaultPosition(key),key===selection?rotation:[0,0,0]);
        }}>
          {revision?.manifest.components.length?<Viewport project={project.id} revision={revision} grid/>:
            <div className="wiring-empty"><Move3D size={28}/><p>Drop a catalog component to start an assembly.</p></div>}
          <p className="drop-hint">Drop a catalog part to place it at the specified or default coordinates.</p>
        </div>
        <form className="compact-form hardware-placement-form" onSubmit={event=>{
          event.preventDefault();if(entry)place(entry.id,location,rotation);
        }}>
          <VectorFields label="New part location (mm)" values={location} change={setLocation}/>
          <VectorFields label="New part rotation (°)" values={rotation} change={setRotation}/>
          <button className="button primary" disabled={disabled||!entry}><Plus size={15}/> Place {entry?.name||"component"}</button>
        </form>
      </>:<div className="table-scroll"><table><thead><tr><th>Component</th><th>Material</th><th>Qty</th><th>Source</th></tr></thead>
        <tbody>{revision?.manifest.bom.map(row=><tr key={row.part}><td>{row.part}</td><td>{row.material}</td><td>{row.quantity}</td><td>{row.provenance}</td></tr>)}</tbody>
      </table></div>}
    </section>
  </div>;
}

