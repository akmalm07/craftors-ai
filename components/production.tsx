"use client";

import { useEffect, useMemo, useState } from "react";
import { CheckCircle2, CircleDashed, CircleX, Download, FileText, Lock, ShieldCheck } from "lucide-react";
import { api, json, type Confidence, type ProductionRelease, type Revision } from "@/lib/api";

/** How much evidence stands behind this release, area by area. */
function ConfidencePanel({report,release}:{report:Confidence;release:string}) {
  return <section className={`confidence confidence-${report.level.toLowerCase().replace(" ","-")}`} data-testid="release-confidence"
    aria-label="Release confidence">
    <header><ShieldCheck size={16}/><strong>Confidence: {report.level}</strong><span>{report.score} / 100</span>
      <a href={`/api/production/${release}/files/release/confidence.pdf`} target="_blank" rel="noreferrer">Report PDF</a></header>
    <p>{report.summary}</p>
    <ul className="confidence-areas">{report.areas.map(area=><li key={area.key} className={area.status.toLowerCase()}>
      <span className="confidence-bar" aria-hidden="true"><i style={{width:`${Math.round(area.credit*100)}%`}}/></span>
      <b>{area.title}</b><small>{area.points} of {area.weight}</small><p title={area.meaning}>{area.detail}</p></li>)}</ul>
    {report.blockers.length>0&&<div className="confidence-list blockers"><h5>Blocking</h5>
      <ul>{report.blockers.map(row=><li key={row}>{row}</li>)}</ul></div>}
    {report.next_steps.length>0&&<div className="confidence-list"><h5>Before production</h5>
      <ul>{report.next_steps.map(row=><li key={row}>{row}</li>)}</ul></div>}
    <small className="confidence-basis">{report.basis}</small>
  </section>;
}

const today=()=>new Date().toISOString().slice(0,10);
const later=(days:number)=>new Date(Date.now()+days*864e5).toISOString().slice(0,10);
const icons={PASS:CheckCircle2,FAIL:CircleX,PENDING:CircleDashed,NOT_APPLICABLE:CircleDashed} as const;

type Form={quantity:number;scrap:number;currency:string;tax:number;delivery:string;buyer:string;buyerAddress:string;
  shipTo:string;printer:string;printerAddress:string;parts:string;partsAddress:string;ndaKind:"mutual"|"one_way";
  law:string;effectiveDate:string;prices:Record<string,string>;numbers:Record<string,{mpn:string;manufacturer:string;datasheet:string;alternate:string}>};
type Purpose = "first_article" | "production";
type Signers = {customer: string; supplier: string; date: string};

/** Production release workflow: documents, document tests, physical results, approval and NDA-gated packages. */
export function Production({project,revision,disabled}:{project:string;revision:Revision|null;disabled:boolean}) {
  const [releases,setReleases]=useState<ProductionRelease[]>([]);
  const [busy,setBusy]=useState("");
  const [error,setError]=useState("");
  const [purpose,setPurpose]=useState<Purpose>("first_article");
  const [form,setForm]=useState<Form>({quantity:3,scrap:5,currency:"USD",tax:0,delivery:later(45),buyer:"",buyerAddress:"",
    shipTo:"",printer:"",printerAddress:"",parts:"",partsAddress:"",ndaKind:"mutual",law:"",effectiveDate:today(),
    prices:{},numbers:{}});
  const [results,setResults]=useState<Record<string,"PASS"|"FAIL"|"">>({});
  const [tester,setTester]=useState("");
  const [approver,setApprover]=useState("");
  const [signers,setSigners]=useState<Record<string,Signers>>({});
  const firstArticle = purpose === "first_article";
  const current = releases.find(row => row.revision_id === revision?.id && row.status !== "superseded" &&
    (row.inputs.purpose ?? "production") === purpose) ?? null;
  useEffect(()=>{
    let active = true;
    setReleases([]);
    api<ProductionRelease[]>(`/projects/${project}/production`).then(rows => { if (active) setReleases(rows); })
      .catch(e => { if (active) setError((e as Error).message); });
    return () => { active = false; };
  },[project,revision?.id]);
  const update=(release:ProductionRelease)=>setReleases(old=>[release,...old.filter(row=>row.id!==release.id)
    .map(row=>(row.inputs.purpose??"production")===(release.inputs.purpose??"production")
      ?{...row,status:"superseded" as const}:row)]);
  async function act(label:string,work:()=>Promise<ProductionRelease>) {
    setBusy(label);setError("");
    try{update(await work());}
    catch(e){setError((e as Error).message);}
    finally{setBusy("");}
  }
  const inputs=()=>({
    purpose,build_quantity:form.quantity,scrap_percent:firstArticle?0:form.scrap,currency:form.currency,tax_percent:form.tax,
    delivery_date:form.delivery,buyer:{name:form.buyer,address:form.buyerAddress},ship_to:form.shipTo||form.buyerAddress,
    suppliers:[{id:"printing",name:form.printer,address:form.printerAddress,kind:"printing"},
      ...(!firstArticle&&form.parts?[{id:"electronics",name:form.parts,address:form.partsAddress,kind:"electronics"}]:[])],
    unit_prices:Object.fromEntries(Object.entries(form.prices).filter(([,v])=>v!=="").map(([k,v])=>[k,Number(v)])),
    part_numbers:Object.fromEntries(Object.entries(form.numbers).filter(([,v])=>v.mpn&&v.manufacturer&&v.datasheet)
      .map(([k,v])=>[k,{mpn:v.mpn,manufacturer:v.manufacturer,datasheet:v.datasheet,alternates:v.alternate?[v.alternate]:[]}])),
    nda:{kind:form.ndaKind,governing_law:form.law,term_years:3,effective_date:form.effectiveDate},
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
  const ready = current && (firstArticle || current.status === "released") && current.counts.FAIL === 0 &&
    !current.tests.some(row => row.id !== "N4" && row.status === "PENDING");
  return <section className="production" aria-label="Production documents" data-testid="production-panel">
    {error&&<p className="production-error" role="alert">{error}</p>}
    <div className="production-mode">
      <label>Package purpose<select value={purpose} disabled={!!busy} onChange={event=>{
        const next = event.target.value as Purpose;
        setPurpose(next);
        setError("");
        setForm(old=>({...old,quantity:next==="first_article"?3:100}));
      }}><option value="first_article">Quote and first articles</option><option value="production">Production release</option></select></label>
      <p>{firstArticle ? "Prepare CAD, drawings and an inspection plan for a quote or sample build." :
        "Prepare purchase orders and manufacturing documents for approval after physical testing."}</p>
    </div>
    <form className="production-form" onSubmit={event=>{event.preventDefault();void act("Generating documents",()=>
      api<ProductionRelease>(`/projects/${project}/revisions/${revision.id}/production`,json(inputs())));}}>
      <fieldset><legend>{firstArticle ? "Samples" : "Order"}</legend>
        <label>{firstArticle ? "Samples per part" : "Build quantity"}<input type="number" min={1} max={100000} value={form.quantity} onChange={set("quantity")} required/></label>
        {!firstArticle&&<>
        <label>Scrap %<input type="number" min={0} max={50} step="0.5" value={form.scrap} onChange={set("scrap")}/></label>
        <label>Currency<select value={form.currency} onChange={set("currency")}>{["USD","EUR","GBP","CAD","AUD","JPY"].map(c=><option key={c}>{c}</option>)}</select></label>
        <label>Tax %<input type="number" min={0} max={30} step="0.01" value={form.tax} onChange={set("tax")}/></label></>}
        <label>Deliver by<input type="date" value={form.delivery} onChange={set("delivery")} required/></label></fieldset>
      <fieldset><legend>Customer (NDA party A)</legend>
        <label>Customer legal name<input value={form.buyer} onChange={set("buyer")} required maxLength={300}/></label>
        <label>Customer legal address<input value={form.buyerAddress} onChange={set("buyerAddress")} required maxLength={300}/></label>
        {!firstArticle&&<label>Ship to<input value={form.shipTo} onChange={set("shipTo")} placeholder="Same as address" maxLength={300}/></label>}</fieldset>
      <fieldset><legend>Manufacturer (NDA party B)</legend>
        <label>Printing supplier legal name<input value={form.printer} onChange={set("printer")} required maxLength={300}/></label>
        <label>Printing supplier address<input value={form.printerAddress} onChange={set("printerAddress")} required maxLength={300}/></label>
        {!firstArticle&&<>
        <label>Electronics supplier<input value={form.parts} onChange={set("parts")} placeholder="Optional" maxLength={300}/></label>
        <label>Electronics supplier address<input value={form.partsAddress} onChange={set("partsAddress")} required={!!form.parts} maxLength={300}/></label></>}</fieldset>
      <fieldset><legend>NDA</legend>
        <label>Type<select value={form.ndaKind} onChange={set("ndaKind")}><option value="mutual">Mutual</option><option value="one_way">One-way</option></select></label>
        <label>Effective date<input type="date" value={form.effectiveDate} onChange={set("effectiveDate")} required/></label>
        <label>Governing law<input value={form.law} onChange={set("law")} maxLength={300} required/></label></fieldset>
      {(unpriced.length>0||unsourced.length>0)&&<fieldset><legend>Missing data from the last run</legend>
        {unpriced.map(number=><label key={`p-${number}`}>{number} unit price<input type="number" min={0} step="0.01"
          value={form.prices[key(number)]??""} onChange={e=>setForm({...form,prices:{...form.prices,[key(number)]:e.target.value}})}/></label>)}
        {unsourced.map(number=><div className="part-number" key={`n-${number}`}><span>{number}</span>
          {(["manufacturer","mpn","datasheet","alternate"] as const).map(field=><input key={field} aria-label={`${number} ${field}`}
            placeholder={field==="datasheet"?"https://…":field} value={form.numbers[key(number)]?.[field]??""}
            onChange={e=>setForm({...form,numbers:{...form.numbers,[key(number)]:{
              ...(form.numbers[key(number)]??{mpn:"",manufacturer:"",datasheet:"",alternate:""}),[field]:e.target.value}}})}/>)}</div>)}
      </fieldset>}
      <button className="button primary" disabled={disabled||!!busy}>{busy==="Generating documents"?"Generating…":
        firstArticle ? (current ? "Regenerate first-article package" : "Generate first-article package") :
        current ? "Regenerate documents" : "Generate production documents"}</button>
    </form>
    {current&&<section className="production-release" aria-label="Production release">
      <header><strong>{firstArticle ? "First-article package" : "Release"} {current.id.slice(0,8)}</strong>
        {!firstArticle&&<span className={`release-status ${current.status}`}>{current.status}</span>}
        <span>{current.counts.PASS} passed · {current.counts.FAIL} failed · {current.counts.PENDING} pending · {current.counts.NOT_APPLICABLE} n/a</span></header>
      {current.confidence&&<ConfidencePanel report={current.confidence} release={current.id}/>}
      <div className="production-columns">
        <div className="production-tests" data-testid="production-tests">{groups.map(([group,rows])=><details key={group} open={rows.some(row=>row.status==="FAIL")}>
          <summary>{group} <span>{rows.filter(row=>row.status==="PASS").length}/{rows.length}</span></summary>
          {rows.map(row=>{const Icon=icons[row.status as keyof typeof icons]??CircleDashed;return <div key={row.id} className={`production-test ${row.status.toLowerCase()}`}>
            <Icon size={14}/><b>{row.id}</b><span>{row.title}</span><p>{row.message}</p></div>;})}
        </details>)}</div>
        <div className="production-docs"><h4><FileText size={14}/> Documents</h4>
          {current.documents.filter(row=>row.kind!=="cad"&&row.kind!=="nda"&&!row.path.endsWith(".json")).map(row=>
            <a key={row.path} href={`/api/production/${current.id}/files/${row.path}`} target="_blank" rel="noreferrer">
              {row.path==="first-article/first-article.pdf"?"First-article request and inspection plan":row.path}</a>)}
          <details><summary>CAD files ({current.documents.filter(row=>row.path.startsWith("cad/")).length})</summary>
            {current.documents.filter(row=>row.path.startsWith("cad/")).map(row=>
              <a key={row.path} href={`/api/production/${current.id}/files/${row.path}`}>{row.path}</a>)}</details>
        </div>
      </div>
      {!firstArticle&&current.status==="draft"&&<details className="production-physical"><summary>Physical test results ({current.physical.length}/{current.physical_required.length})</summary>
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
      {!firstArticle&&current.status==="draft"&&<div className="production-approve">
        <label>Approver<input value={approver} onChange={e=>setApprover(e.target.value)} maxLength={300}/></label>
        <button className="button primary" disabled={!!busy||!approver} onClick={()=>void act("Approving",async()=>{
          const response=await fetch(`/api/production/${current.id}/release`,json({approver}));
          const body=await response.json();
          if(!response.ok){const detail=body.detail;throw new Error(typeof detail==="string"?detail:
            [detail.message,...(detail.failing??[]),detail.physical_missing?.length?`Physical results missing: ${detail.physical_missing.length}`:""].filter(Boolean).join(" · "));}
          return body;
        })}><ShieldCheck size={15}/> Approve for production</button></div>}
      {ready&&<section className="production-suppliers" aria-label="Manufacturer handoff"><h4>Manufacturer handoff</h4>
        <p>Have both parties sign the NDA outside Craftors and keep the executed copy. Record both names here to unlock the ZIP.</p>
        {current.inputs.suppliers.map(supplier=>{
        const nda=current.documents.find(row=>row.kind==="nda"&&row.supplier===supplier.id&&row.path.endsWith(".pdf"));
        if (!nda) return null;
        const signed=current.signatures.find(row=>row.supplier_id===supplier.id);
        const formKey=`${current.id}:${supplier.id}`;
        const names=signers[formKey]??{customer:"",supplier:"",date:today()};
        const changeSigner=(field:keyof Signers,value:string)=>setSigners(old=>({...old,[formKey]:{...names,[field]:value}}));
        return <div key={supplier.id} className="supplier-handoff">
          <div className="supplier-row"><strong>{current.inputs.buyer.name} and {supplier.name}</strong>
            <a className="button" href={`/api/production/${current.id}/files/${nda.path}`}><FileText size={14}/> Download NDA PDF</a>
            {signed&&<a className="button primary" href={`/api/production/${current.id}/package/${supplier.id}`}>
              <Download size={14}/> {firstArticle ? "Download first-article ZIP" : "Download supplier package"}</a>}
          </div>
          {signed?<p>Signatures recorded for {signed.customer_signed_by} and {signed.signed_by} on {signed.date}.</p>:
            <div className="supplier-row supplier-signers">
              <label>Customer signer<input value={names.customer} onChange={e=>changeSigner("customer",e.target.value)} maxLength={300}/></label>
              <label>Supplier signer<input value={names.supplier} onChange={e=>changeSigner("supplier",e.target.value)} maxLength={300}/></label>
              <label>Date last signed<input type="date" value={names.date} onChange={e=>changeSigner("date",e.target.value)}/></label>
              <button className="button" disabled={!!busy||!names.customer.trim()||!names.supplier.trim()||!names.date}
                onClick={()=>void act("Recording signatures",()=>api<ProductionRelease>(`/production/${current.id}/signatures`,
                  json({supplier_id:supplier.id,signed_by:names.supplier,customer_signed_by:names.customer,
                    date:names.date,nda_sha256:nda.sha256})))}><Lock size={14}/> Record both signatures</button>
            </div>}
        </div>;})}</section>}
    </section>}
  </section>;
}
