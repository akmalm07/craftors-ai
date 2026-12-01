"use client";

import { useEffect, useMemo, useState } from "react";
import { CheckCircle2, CircleDashed, CircleX, Download, FileText, Lock, ShieldCheck } from "lucide-react";
import { api, json, type ProductionRelease, type Revision } from "@/lib/api";

const today=()=>new Date().toISOString().slice(0,10);
const later=(days:number)=>new Date(Date.now()+days*864e5).toISOString().slice(0,10);
const icons={PASS:CheckCircle2,FAIL:CircleX,PENDING:CircleDashed,NOT_APPLICABLE:CircleDashed} as const;

type Form={quantity:number;scrap:number;currency:string;tax:number;delivery:string;buyer:string;buyerAddress:string;
  shipTo:string;printer:string;printerAddress:string;parts:string;partsAddress:string;ndaKind:"mutual"|"one_way";
  law:string;prices:Record<string,string>;numbers:Record<string,{mpn:string;manufacturer:string;datasheet:string;alternate:string}>};

/** Production release workflow: documents, document tests, physical results, approval and NDA-gated packages. */
export function Production({project,revision,disabled}:{project:string;revision:Revision|null;disabled:boolean}) {
  const [releases,setReleases]=useState<ProductionRelease[]>([]);
  const [busy,setBusy]=useState("");
  const [error,setError]=useState("");
  const [form,setForm]=useState<Form>({quantity:100,scrap:5,currency:"USD",tax:0,delivery:later(45),buyer:"",buyerAddress:"",
    shipTo:"",printer:"",printerAddress:"",parts:"",partsAddress:"",ndaKind:"mutual",law:"State of Delaware, USA",
    prices:{},numbers:{}});
  const [results,setResults]=useState<Record<string,"PASS"|"FAIL"|"">>({});
  const [tester,setTester]=useState("");
  const [approver,setApprover]=useState("");
  const [signer,setSigner]=useState<Record<string,string>>({});
  const current=releases.find(row=>row.status!=="superseded")??null;
  useEffect(()=>{
    api<ProductionRelease[]>(`/projects/${project}/production`).then(setReleases).catch(()=>setReleases([]));
  },[project,revision?.id]);
  const update=(release:ProductionRelease)=>setReleases(old=>[release,...old.filter(row=>row.id!==release.id)
    .map(row=>row.status!=="superseded"&&release.status!=="superseded"?{...row,status:"superseded" as const}:row)]);
  async function act(label:string,work:()=>Promise<ProductionRelease>) {
    setBusy(label);setError("");
    try{update(await work());}
    catch(e){setError((e as Error).message);}
    finally{setBusy("");}
  }
  const inputs=()=>({
    build_quantity:form.quantity,scrap_percent:form.scrap,currency:form.currency,tax_percent:form.tax,
    delivery_date:form.delivery,buyer:{name:form.buyer,address:form.buyerAddress},ship_to:form.shipTo||form.buyerAddress,
    suppliers:[{id:"printing",name:form.printer,address:form.printerAddress,kind:"printing"},
      ...(form.parts?[{id:"electronics",name:form.parts,address:form.partsAddress,kind:"electronics"}]:[])],
    unit_prices:Object.fromEntries(Object.entries(form.prices).filter(([,v])=>v!=="").map(([k,v])=>[k,Number(v)])),
    part_numbers:Object.fromEntries(Object.entries(form.numbers).filter(([,v])=>v.mpn&&v.manufacturer&&v.datasheet)
      .map(([k,v])=>[k,{mpn:v.mpn,manufacturer:v.manufacturer,datasheet:v.datasheet,alternates:v.alternate?[v.alternate]:[]}])),
    nda:{kind:form.ndaKind,governing_law:form.law,term_years:3,effective_date:today()},
  });
  const unpriced=useMemo(()=>current?.tests.find(row=>row.id==="B7")?.message.match(/CR-\w+-[\w-]+/g)??[],[current]);
  const unsourced=useMemo(()=>current?.tests.find(row=>row.id==="B4")?.message.match(/CR-\w+-[\w-]+/g)??[],[current]);
  const groups=useMemo(()=>{
    const map=new Map<string,ProductionRelease["tests"]>();
    current?.tests.forEach(row=>map.set(row.group,[...(map.get(row.group)??[]),row]));
    return [...map.entries()];
  },[current]);
  if(!revision) return <p className="panel-help">Build a revision to generate production documents.</p>;
  const set=(key:keyof Form)=>(event:React.ChangeEvent<HTMLInputElement|HTMLSelectElement>)=>
    setForm({...form,[key]:event.target.type==="number"?Number(event.target.value):event.target.value});
  const key=(number:string)=>number.split("-").slice(2).join("-").toLowerCase();
  return <div className="production" data-testid="production-panel">
    {error&&<p className="production-error" role="alert">{error}</p>}
    <form className="production-form" onSubmit={event=>{event.preventDefault();void act("Generating documents",()=>
      api<ProductionRelease>(`/projects/${project}/revisions/${revision.id}/production`,json(inputs())));}}>
      <fieldset><legend>Order</legend>
        <label>Build quantity<input type="number" min={1} max={100000} value={form.quantity} onChange={set("quantity")} required/></label>
        <label>Scrap %<input type="number" min={0} max={50} step="0.5" value={form.scrap} onChange={set("scrap")}/></label>
        <label>Currency<select value={form.currency} onChange={set("currency")}>{["USD","EUR","GBP","CAD","AUD","JPY"].map(c=><option key={c}>{c}</option>)}</select></label>
        <label>Tax %<input type="number" min={0} max={30} step="0.01" value={form.tax} onChange={set("tax")}/></label>
        <label>Deliver by<input type="date" value={form.delivery} onChange={set("delivery")} required/></label></fieldset>
      <fieldset><legend>Buyer</legend>
        <label>Company<input value={form.buyer} onChange={set("buyer")} required maxLength={300}/></label>
        <label>Buyer address<input value={form.buyerAddress} onChange={set("buyerAddress")} required maxLength={300}/></label>
        <label>Ship to<input value={form.shipTo} onChange={set("shipTo")} placeholder="Same as address" maxLength={300}/></label></fieldset>
      <fieldset><legend>Suppliers</legend>
        <label>Printing supplier<input value={form.printer} onChange={set("printer")} required maxLength={300}/></label>
        <label>Printing supplier address<input value={form.printerAddress} onChange={set("printerAddress")} required maxLength={300}/></label>
        <label>Electronics supplier<input value={form.parts} onChange={set("parts")} placeholder="Optional" maxLength={300}/></label>
        <label>Electronics supplier address<input value={form.partsAddress} onChange={set("partsAddress")} required={!!form.parts} maxLength={300}/></label></fieldset>
      <fieldset><legend>NDA</legend>
        <label>Type<select value={form.ndaKind} onChange={set("ndaKind")}><option value="mutual">Mutual</option><option value="one_way">One-way</option></select></label>
        <label>Governing law<input value={form.law} onChange={set("law")} maxLength={300}/></label></fieldset>
      {(unpriced.length>0||unsourced.length>0)&&<fieldset><legend>Missing data from the last run</legend>
        {unpriced.map(number=><label key={`p-${number}`}>{number} unit price<input type="number" min={0} step="0.01"
          value={form.prices[key(number)]??""} onChange={e=>setForm({...form,prices:{...form.prices,[key(number)]:e.target.value}})}/></label>)}
        {unsourced.map(number=><div className="part-number" key={`n-${number}`}><span>{number}</span>
          {(["manufacturer","mpn","datasheet","alternate"] as const).map(field=><input key={field} aria-label={`${number} ${field}`}
            placeholder={field==="datasheet"?"https://…":field} value={form.numbers[key(number)]?.[field]??""}
            onChange={e=>setForm({...form,numbers:{...form.numbers,[key(number)]:{
              ...(form.numbers[key(number)]??{mpn:"",manufacturer:"",datasheet:"",alternate:""}),[field]:e.target.value}}})}/>)}</div>)}
      </fieldset>}
      <button className="button primary" disabled={disabled||!!busy}>{busy==="Generating documents"?"Generating…":current?"Regenerate documents":"Generate production documents"}</button>
    </form>
    {current&&<section className="production-release" aria-label="Production release">
      <header><strong>Release {current.id.slice(0,8)}</strong>
        <span className={`release-status ${current.status}`}>{current.status}</span>
        <span>{current.counts.PASS} passed · {current.counts.FAIL} failed · {current.counts.PENDING} pending · {current.counts.NOT_APPLICABLE} n/a</span></header>
      <div className="production-columns">
        <div className="production-tests" data-testid="production-tests">{groups.map(([group,rows])=><details key={group} open={rows.some(row=>row.status==="FAIL")}>
          <summary>{group} <span>{rows.filter(row=>row.status==="PASS").length}/{rows.length}</span></summary>
          {rows.map(row=>{const Icon=icons[row.status as keyof typeof icons]??CircleDashed;return <div key={row.id} className={`production-test ${row.status.toLowerCase()}`}>
            <Icon size={14}/><b>{row.id}</b><span>{row.title}</span><p>{row.message}</p></div>;})}
        </details>)}</div>
        <div className="production-docs"><h4><FileText size={14}/> Documents</h4>
          {current.documents.filter(row=>!row.path.startsWith("cad/")&&!row.path.endsWith(".json")).map(row=>
            <a key={row.path} href={`/api/production/${current.id}/files/${row.path}`} target="_blank" rel="noreferrer">{row.path}</a>)}
          <details><summary>CAD files ({current.documents.filter(row=>row.path.startsWith("cad/")).length})</summary>
            {current.documents.filter(row=>row.path.startsWith("cad/")).map(row=>
              <a key={row.path} href={`/api/production/${current.id}/files/${row.path}`}>{row.path}</a>)}</details>
        </div>
      </div>
      {current.status==="draft"&&<details className="production-physical"><summary>Physical test results ({current.physical.length}/{current.physical_required.length})</summary>
        <label>Tester<input value={tester} onChange={e=>setTester(e.target.value)} maxLength={300}/></label>
        {current.physical_required.map(row=>{const done=current.physical.find(item=>item.id===row.id);return <div key={row.id} className="physical-row">
          <span title={row.method}>{row.characteristic}<small>{row.acceptance} · n={row.sample_size}{row.destructive?" · destructive":""}</small></span>
          <select aria-label={`${row.characteristic} result`} value={results[row.id]??done?.result??""}
            onChange={e=>setResults({...results,[row.id]:e.target.value as "PASS"|"FAIL"})}>
            <option value="">Not run</option><option value="PASS">Pass</option><option value="FAIL">Fail</option></select></div>;})}
        <button className="button" disabled={!!busy||!tester||!Object.values(results).some(Boolean)} onClick={()=>void act("Recording results",()=>
          api<ProductionRelease>(`/production/${current.id}/physical`,json({results:Object.entries(results).filter(([,v])=>v)
            .map(([id,result])=>({id,result,tester,date:today()}))})))}>Record results</button>
      </details>}
      {current.status==="draft"&&<div className="production-approve">
        <label>Approver<input value={approver} onChange={e=>setApprover(e.target.value)} maxLength={300}/></label>
        <button className="button primary" disabled={!!busy||!approver} onClick={()=>void act("Approving",async()=>{
          const response=await fetch(`/api/production/${current.id}/release`,json({approver}));
          const body=await response.json();
          if(!response.ok){const detail=body.detail;throw new Error(typeof detail==="string"?detail:
            [detail.message,...(detail.failing??[]),detail.physical_missing?.length?`Physical results missing: ${detail.physical_missing.length}`:""].filter(Boolean).join(" · "));}
          return body;
        })}><ShieldCheck size={15}/> Approve for production</button></div>}
      {current.status==="released"&&<div className="production-suppliers">{current.inputs.suppliers.map(supplier=>{
        const signed=current.signatures.find(row=>row.supplier_id===supplier.id);
        return <div key={supplier.id} className="supplier-row"><strong>{supplier.name}</strong>
          {signed?<a className="button" href={`/api/production/${current.id}/package/${supplier.id}`}><Download size={14}/> Supplier package</a>:<>
            <input aria-label={`${supplier.name} NDA signed by`} placeholder="NDA signed by" value={signer[supplier.id]??""}
              onChange={e=>setSigner({...signer,[supplier.id]:e.target.value})} maxLength={300}/>
            <button className="button" disabled={!!busy||!signer[supplier.id]} onClick={()=>void act("Recording signature",()=>
              api<ProductionRelease>(`/production/${current.id}/signatures`,json({supplier_id:supplier.id,signed_by:signer[supplier.id],date:today()})))}>
              <Lock size={14}/> Record signed NDA</button></>}</div>;})}</div>}
    </section>}
  </div>;
}
