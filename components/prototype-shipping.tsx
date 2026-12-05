"use client";

import { useState } from "react";
import { Package } from "lucide-react";
import { ApiError, api, json, type Budget, type LimitDetail } from "@/lib/api";

const FIELDS:[keyof Address,string,string][] = [["name","Full name","name"],["line1","Address","address-line1"],
  ["line2","Apartment, suite (optional)","address-line2"],["city","City","address-level2"],["region","State","address-level1"],
  ["postal_code","ZIP code","postal-code"]];
type Address = {name:string;line1:string;line2:string;city:string;region:string;postal_code:string;country:string};

/** Studio plan: ship a printed prototype of the current revision to the customer. */
export function PrototypeShipping({project,revisionId,budget,disabled,onLimit,onShipped}:{project:string;revisionId:string;
  budget:Budget|null;disabled:boolean;onLimit:(limit:LimitDetail)=>void;onShipped:()=>void}) {
  const [open,setOpen]=useState(false);
  const [address,setAddress]=useState<Address>({name:"",line1:"",line2:"",city:"",region:"",postal_code:"",country:"US"});
  const [busy,setBusy]=useState(false);
  const [message,setMessage]=useState("");
  const included=(budget?.prototypes_per_month||0)>0;
  async function submit(event:React.FormEvent){
    event.preventDefault();
    setBusy(true);setMessage("");
    try{
      await api(`/projects/${project}/shipments`,json({revision_id:revisionId,address}));
      setMessage("Prototype requested. We'll text tracking when it ships.");setOpen(false);onShipped();
    }catch(e){
      if(e instanceof ApiError&&e.limit)onLimit(e.limit);else setMessage((e as Error).message);
    }finally{setBusy(false);}
  }
  return <section className="settings-section shipping-form" aria-labelledby="ship-heading">
    <h3 id="ship-heading"><Package size={16}/> Ship me a prototype</h3>
    <p className="muted">{included?`${budget?.prototypes_left} of ${budget?.prototypes_per_month} printed prototypes left this month, shipped to your door.`:
      "The Studio plan includes three printed prototypes shipped to you every month."}</p>
    {!open?<div><button className="button" disabled={disabled||busy} onClick={()=>included?setOpen(true):onLimit({
        code:"plan_required",message:"Shipped prototypes are included with the Studio plan.",options:["upgrade"]})}>
      {included?"Request a prototype":"See the Studio plan"}</button></div>:
      <form onSubmit={submit}><div className="grid">{FIELDS.map(([key,label,auto])=>
        <label key={key}>{label}<input value={address[key]} autoComplete={`shipping ${auto}`} required={key!=="line2"} maxLength={key==="postal_code"?16:120}
          onChange={e=>setAddress({...address,[key]:e.target.value})}/></label>)}</div>
        <div className="inline-form"><button className="button primary" disabled={busy}>Request shipment</button>
          <button type="button" className="button" onClick={()=>setOpen(false)}>Cancel</button></div></form>}
    {message&&<p role="status">{message}</p>}
  </section>;
}
