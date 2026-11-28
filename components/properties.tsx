"use client";

import { useEffect, useState } from "react";
import { Box, Cable, ChevronDown, Move3D, SlidersHorizontal, Trash2 } from "lucide-react";
import { type Component, type Operation, type Revision, type Vector, materials } from "@/lib/api";

export function Properties({revision,selected,disabled,units,apply}:{revision:Revision|null;selected:string|null;disabled:boolean;
  units:string;apply:(...operations:Operation[])=>void}) {
  const [values,setValues]=useState<Record<string,string>>({});
  const part=revision?.design.graph.components.find(p=>p.id===selected);
  const [shape,setShape]=useState("box");
  const [purpose,setPurpose]=useState("Create part");
  const [featureSize,setFeatureSize]=useState<Vector>([12,12,12]);
  const [featureAt,setFeatureAt]=useState<Vector>([0,0,0]);
  const [customName,setCustomName]=useState("New part");
  const factor=units==="in"?25.4:1;
  useEffect(()=>{
    setValues(Object.fromEntries((revision?.design.parameters||[]).map(p=>[p.key,String(+((p.value/factor).toFixed(4)))])));
  },[revision,factor]);
  return <div className="property-content">
    <div className="panel-section-title"><SlidersHorizontal size={16}/> Design parameters</div>
    {!revision&&<p className="panel-help">Generate a design or add a primitive to begin.</p>}
    {!!revision?.design.parameters.length&&<form className="compact-form" onSubmit={event=>{
      event.preventDefault();
      const changed=Object.fromEntries(revision.design.parameters.filter(p=>Number(values[p.key])!==Number((p.value/factor).toFixed(4)))
        .map(p=>[p.key,Number(values[p.key])*factor]));
      if(Object.keys(changed).length) apply({tool:"set_dimensions",parameters:changed});
    }}>
      {revision.design.parameters.map(p=><label className="property-row" key={p.key}><span>{p.label}</span>
        <div className="unit-input"><input aria-label={p.label} type="number" step="any" min=".001" max="1000" value={values[p.key]??""} required
          onChange={e=>setValues({...values,[p.key]:e.target.value})}/><span>{units}</span></div>
      </label>)}
      <button className="button primary full" disabled={disabled}>Regenerate design</button>
    </form>}
    {revision&&["sensor","pi","enclosure"].includes(revision.design.family)&&<details className="property-detail">
      <summary><Cable size={15}/> Enclosure features <ChevronDown size={13}/></summary>
      <div className="compact-form">
        <label className="property-row"><span>Ventilation</span><input type="checkbox" checked={revision.design.ventilation} disabled={disabled}
          onChange={e=>apply({tool:"set_enclosure_options",ventilation:e.target.checked})}/></label>
        <label className="property-row"><span>Mounting bosses</span><input type="checkbox" checked={revision.design.mounts} disabled={disabled}
          onChange={e=>apply({tool:"add_mounting_holes",enabled:e.target.checked})}/></label>
        <label className="property-row"><span>Connector opening</span><select aria-label="Connector opening" value={revision.design.connector_side} disabled={disabled}
          onChange={e=>apply({tool:"set_enclosure_options",connector_side:e.target.value})}>
          <option value="none">None</option><option value="left">Left</option><option value="right">Right</option></select></label>
      </div>
    </details>}
    {part&&<Placement key={part.id+revision?.id} part={part} disabled={disabled} units={units} apply={apply}
      displayColor={revision?.manifest.components.find(item=>item.id===part.id)?.color}/>}
    <details className="property-detail">
      <summary><Box size={16}/> Create or modify solid <ChevronDown size={13}/></summary>
      <form className="compact-form" onSubmit={e=>{
        e.preventDefault();
        const feature={operation:shape,dimensions:featureSize,at:featureAt,radius:Math.max(.05,featureSize[0]/2),amount:Math.max(.05,featureSize[0]),
          combine:purpose==="Cut from selection"?"difference":purpose==="Intersect selection"?"intersection":"union"};
        if(purpose==="Create part") apply({tool:"create_primitive",component_id:`part-${crypto.randomUUID().slice(0,8)}`,name:customName,feature});
        else if(selected) apply({tool:"apply_boolean_operation",component_id:selected,feature});
      }}>
        <label>Operation<select aria-label="Solid operation" value={purpose} onChange={e=>{setPurpose(e.target.value);setShape("box");}}>
          {["Create part","Join selection","Cut from selection","Intersect selection"].map(action=><option key={action}>{action}</option>)}</select></label>
        <label>Feature<select aria-label="Solid feature" value={shape} onChange={e=>setShape(e.target.value)}>
          {(purpose==="Create part"?["box","cylinder","sphere","cone"]:["box","cylinder","sphere","cone","fillet","chamfer","shell"]).map(kind=><option key={kind}>{kind}</option>)}</select></label>
        {purpose==="Create part"&&<label>Part name<input maxLength={100} value={customName} onChange={e=>setCustomName(e.target.value)} required/></label>}
        <VectorFields label="Size / amount (mm)" values={featureSize} change={setFeatureSize} minimum={.05}/>
        <VectorFields label="Feature origin (mm)" values={featureAt} change={setFeatureAt}/>
        <button className="button full" disabled={disabled||(purpose!=="Create part"&&!selected)}>Apply feature</button>
      </form>
    </details>
    {revision&&<details className="property-detail"><summary>Specification <ChevronDown size={13}/></summary>
      <p className="panel-help">{revision.design.description}</p>
      <ul className="spec-notes">{[...revision.design.requirements,...revision.design.assumptions].map((item,index)=><li key={index}>{item}</li>)}</ul>
    </details>}
  </div>;
}

export function VectorFields({label,values,change,minimum,step="any"}:{label:string;values:Vector;change:(values:Vector)=>void;minimum?:number;step?:number|"any"}) {
  return <fieldset className="vector-fields"><legend>{label}</legend><div>{(["X","Y","Z"] as const).map((axis,index)=>
    <label key={axis}><span>{axis}</span><input type="number" step={step} min={minimum} aria-label={`${label} ${axis}`}
      value={Number.isNaN(values[index])?"":values[index]} required onChange={e=>{
        const next=[...values] as Vector;next[index]=e.target.valueAsNumber;change(next);
      }}/></label>)}</div></fieldset>;
}

export function Placement({part,disabled,apply,units="mm",displayColor}:{part:Component;disabled:boolean;apply:(...operations:Operation[])=>void;
  units?:string;displayColor?:string}) {
  const factor=units==="in"?25.4:1;
  const [location,setLocation]=useState(part.position.map(value=>+(value/factor).toFixed(4)) as Vector);
  const [rotation,setRotation]=useState(part.rotation);
  const [material,setMaterial]=useState(part.material);
  const existingColor=part.color||displayColor||"#68c5b9";
  const [color,setColor]=useState(existingColor);
  const [remove,setRemove]=useState(false);
  return <form className="compact-form placement" onSubmit={e=>{
    e.preventDefault();
    apply({tool:"modify_component",component_id:part.id,position:location.map(value=>+(value*factor).toFixed(4)),rotation,material});
  }}>
    <div className="panel-section-title"><Move3D size={16}/> {part.name}</div>
    <VectorFields label={`Location (${units})`} values={location} change={setLocation}/>
    <VectorFields label="Rotation (°)" values={rotation} change={setRotation}/>
    <label className="property-row"><span>Material</span><select value={material} onChange={e=>setMaterial(e.target.value)}>
      {Array.from(new Set([part.material,...materials])).map(option=><option key={option}>{option}</option>)}</select></label>
    <div className="property-row color-row"><label>Part color <input type="color" aria-label="Part color" value={color}
      disabled={disabled} onChange={e=>setColor(e.target.value)}/></label>
      <button type="button" className="button" disabled={disabled||color===existingColor}
        onClick={()=>apply({tool:"set_part_color",component_id:part.id,color})}>Apply color</button>
      {part.color&&<button type="button" className="button" disabled={disabled}
        onClick={()=>apply({tool:"set_part_color",component_id:part.id})}>Reset color</button>}
    </div>
    <div className="split-buttons"><button className="button" disabled={disabled}>Apply placement</button>
      <button type="button" className="icon-button" aria-label="Remove component" title="Remove component" disabled={disabled}
        onClick={()=>setRemove(!remove)}><Trash2 size={15}/></button></div>
    {remove&&<button type="button" className="button danger" disabled={disabled} onClick={()=>apply({tool:"delete_component",component_id:part.id})}>Remove {part.name}</button>}
  </form>;
}

