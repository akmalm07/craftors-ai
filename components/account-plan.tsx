"use client";

import { useCallback, useEffect, useState } from "react";
import { CreditCard, MailCheck, Package, Phone } from "lucide-react";
import { api, json, type AccountInfo, type PlanInfo } from "@/lib/api";
import { PlanCards, UsageMeter, planSummary, startCheckout, untilReset } from "@/components/plans";

type Shipment = {id:string;project_id:string;status:string;month:string;tracking:string|null;created_at:string;city:string};

/** Plan, AI budget, billing, verification and shipments for a signed-up account. */
export function AccountPlan({onNotice,onError}:{onNotice:(text:string)=>void;onError:(text:string)=>void}) {
  const [info,setInfo]=useState<AccountInfo|null>(null);
  const [busy,setBusy]=useState(false);
  const [phone,setPhone]=useState("");
  const [code,setCode]=useState("");
  const [codeSent,setCodeSent]=useState(false);
  const [shipments,setShipments]=useState<Shipment[]>([]);
  const load=useCallback(async()=>{
    const next=await api<AccountInfo>("/account");
    setInfo(next);
    if(next.account?.email) setShipments(await api<Shipment[]>("/account/shipments").catch(()=>[]));
  },[]);
  useEffect(()=>{void load().catch(e=>onError((e as Error).message));},[load,onError]);
  async function run(action:()=>Promise<unknown>,success?:string){
    setBusy(true);
    try{await action();await load();if(success)onNotice(success);}
    catch(e){onError((e as Error).message);}finally{setBusy(false);}
  }
  const account=info?.account;
  if(!info||!account) return null;
  const plan=info.plans.find(item=>item.key===account.plan) as PlanInfo|undefined;
  const budget=account.budget;
  return <section className="settings-section account-plan" aria-labelledby="plan-heading">
    <h2 id="plan-heading"><CreditCard size={20}/> Plan and usage</h2>
    <div className="plan-head">
      <div><strong>{plan?.name||account.plan}</strong>{plan&&<p>{planSummary(plan)}</p>}
        {account.plan_status==="past_due"&&<p className="warning-text">Your last payment failed. Update your card to keep this plan.</p>}
        {account.plan_renews_at&&<p className="muted">Renews {new Date(account.plan_renews_at).toLocaleDateString()}</p>}</div>
      {account.billing_portal&&<button className="button" disabled={busy}
        onClick={()=>void run(async()=>{const {url}=await api<{url:string}>("/billing/portal",{method:"POST"});window.location.assign(url);})}>
        Manage billing</button>}
    </div>
    <UsageMeter budget={budget}/>
    {budget.daily&&budget.resets_at&&<p className="muted">Daily tokens reset in {untilReset(budget.resets_at)} (midnight UTC).
      {budget.phase!=="build"&&" Until then, the finishing reserve can bring your current product to a working state."}</p>}
    {account.email&&<>
      <PlanCards plans={info.plans} current={account.plan} busy={busy}
        onChoose={choice=>void run(()=>startCheckout(choice.key))}/>
      {!info.integrations.billing&&<p className="muted">Payments are not connected on this server yet.</p>}
    </>}
    {account.email&&!account.email_verified&&<div className="settings-row"><div><strong><MailCheck size={15}/> Verify your email</strong>
      <p>Verification protects account recovery and plan notices.</p></div>
      <button className="button" disabled={busy} onClick={()=>void run(()=>api("/auth/email/verify/request",{method:"POST"}),
        "Verification email sent. Check your inbox.")}>Send verification email</button></div>}
    {account.email&&<div className="settings-row"><div><strong><Phone size={15}/> Text message updates</strong>
      <p>{account.phone_verified?`Verified: ${account.phone}`:"Add a phone number for shipment and billing alerts."}</p></div>
      <form className="inline-form" onSubmit={e=>{e.preventDefault();void run(async()=>{
        if(!codeSent){await api("/account/phone",json({phone:phone.trim()}));setCodeSent(true);}
        else{await api("/account/phone/verify",json({code:code.trim()}));setCodeSent(false);setCode("");}
      },codeSent?"Phone number verified.":"Verification code sent.");}}>
        {!codeSent?<label>Phone (international format)<input value={phone} onChange={e=>setPhone(e.target.value)} placeholder="+15555550100"
          pattern="^\+[1-9]\d{7,14}$" required autoComplete="tel"/></label>:
          <label>6-digit code<input value={code} onChange={e=>setCode(e.target.value)} inputMode="numeric" pattern="^\d{6}$" required
            autoComplete="one-time-code"/></label>}
        <button className="button" disabled={busy}>{codeSent?"Verify":"Send code"}</button>
      </form></div>}
    {budget.prototypes_per_month>0&&<div className="shipments"><strong><Package size={15}/> Prototype shipments</strong>
      <span>{budget.prototypes_left} of {budget.prototypes_per_month} left this month. Request one from a project&apos;s Production tab.</span>
      {shipments.map(row=><span key={row.id}>{new Date(row.created_at).toLocaleDateString()} · {row.city} · {row.status}
        {row.tracking?` · ${row.tracking}`:""}</span>)}</div>}
  </section>;
}
