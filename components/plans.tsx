"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { Check, Clock, Gauge, Package, Sparkles, Wrench, X } from "lucide-react";
import { api, json, tokens, type AccountInfo, type Budget, type LimitDetail, type PlanInfo } from "@/lib/api";

/** Plan details as one line, e.g. "750k AI tokens a day · 100 projects". */
export function planSummary(plan:PlanInfo) {
  const allowance=`${tokens(plan.tokens)} AI tokens ${plan.daily?"a day":"in total"}`;
  const projects=`${plan.projects} project${plan.projects===1?"":"s"}`;
  return [allowance,projects,plan.prototypes_per_month?`${plan.prototypes_per_month} shipped prototypes a month`:""]
    .filter(Boolean).join(" · ");
}

export function untilReset(iso:string|null) {
  if(!iso) return "";
  const minutes=Math.max(0,Math.round((new Date(iso).getTime()-Date.now())/60000));
  return minutes>=60?`${Math.floor(minutes/60)} h ${minutes%60} min`:`${minutes} min`;
}

/** Remaining AI budget for the current plan. */
export function UsageMeter({budget,compact=false}:{budget:Budget;compact?:boolean}) {
  const total=budget.allowance+budget.finish_reserve;
  const used=Math.min(budget.used,total);
  const label=budget.phase==="build"?`${tokens(budget.build_left)} of ${tokens(budget.allowance)} tokens left`:
    budget.phase==="finish"?`Finishing reserve: ${tokens(budget.finish_left)} left`:"AI budget used";
  return <div className={`usage-meter ${budget.phase}${compact?" compact":""}`} title={budget.daily&&budget.resets_at?`Resets in ${untilReset(budget.resets_at)}`:undefined}>
    <div className="usage-label"><Gauge size={13}/><span>{label}</span>{!compact&&<small>{budget.plan_name}</small>}</div>
    <div className="usage-track" role="meter" aria-label="AI token budget used" aria-valuemin={0} aria-valuemax={total} aria-valuenow={used}>
      <span style={{width:`${(Math.min(budget.used,budget.allowance)/total)*100}%`}}/>
      <span className="reserve" style={{width:`${(Math.max(0,used-budget.allowance)/total)*100}%`}}/>
    </div>
  </div>;
}

/** The three paid plans, with the current one marked. */
export function PlanCards({plans,current,busy,onChoose}:{plans:PlanInfo[];current?:string;busy?:boolean;
  onChoose:(plan:PlanInfo)=>void}) {
  return <><div className="plan-cards">{plans.filter(plan=>plan.purchasable).map(plan=>
    <article key={plan.key} className={`plan-card${plan.key===current?" current":""}${plan.key==="pro"?" featured":""}`}>
      <header><strong>{plan.name}</strong><span><b>${plan.price_usd_month}</b>/month</span></header>
      <ul>
        <li><Check size={13}/>{tokens(plan.tokens)} AI tokens a day</li>
        <li><Check size={13}/>{tokens(plan.finish_tokens)} finishing reserve</li>
        <li><Check size={13}/>{plan.projects} projects</li>
        {plan.prototypes_per_month>0&&<li><Package size={13}/>{plan.prototypes_per_month} prototypes shipped to you each month</li>}
      </ul>
      <button className={`button${plan.key==="pro"?" primary":""}`} disabled={busy||plan.key===current}
        onClick={()=>onChoose(plan)}>{plan.key===current?"Current plan":`Choose ${plan.name}`}</button>
    </article>)}</div>
    <p className="legal-consent">Plans renew monthly until cancelled, and you can cancel any time in Settings. By subscribing you agree to
      the <Link href="/terms">Terms of Service</Link> and acknowledge the <Link href="/privacy">Privacy Policy</Link>.</p></>;
}

export async function startCheckout(plan:string) {
  const {url}=await api<{url:string}>("/billing/checkout",json({plan}));
  window.location.assign(url);
}

/** Shown when a plan limit stops a request: finish the product, wait for the reset, upgrade or sign up. */
export function LimitDialog({limit,onFinish,onClose}:{limit:LimitDetail;onFinish?:()=>void;onClose:()=>void}) {
  const [info,setInfo]=useState<AccountInfo|null>(null);
  const [busy,setBusy]=useState(false);
  const [error,setError]=useState("");
  useEffect(()=>{api<AccountInfo>("/account").then(setInfo).catch(()=>{});},[]);
  const budget=limit.budget||info?.account?.budget;
  async function upgrade(plan:PlanInfo) {
    setBusy(true);setError("");
    try{await startCheckout(plan.key);}catch(e){setError((e as Error).message);setBusy(false);}
  }
  return <div className="limit-backdrop" role="presentation" onClick={onClose}>
    <div className="limit-dialog" role="dialog" aria-modal="true" aria-labelledby="limit-title" onClick={e=>e.stopPropagation()}>
      <header><h2 id="limit-title">{limit.code==="guest_project_limit"?"Create an account to keep building":"Your AI budget is used up"}</h2>
        <button className="icon-button" aria-label="Close" onClick={onClose}><X size={17}/></button></header>
      <p>{limit.message}</p>
      {budget&&<UsageMeter budget={budget}/>}
      <div className="limit-options">
        {limit.options.includes("finish")&&onFinish&&<button className="limit-option" onClick={()=>{onClose();onFinish();}}>
          <Wrench size={18}/><span><strong>Finish my current product</strong>
            <small>Use the finishing reserve to make it pass its tests and reach a minimum working state. No new features.</small></span></button>}
        {limit.options.includes("wait")&&budget?.resets_at&&<div className="limit-option static">
          <Clock size={18}/><span><strong>Wait until tomorrow</strong>
            <small>Your daily tokens reset in {untilReset(budget.resets_at)} (midnight UTC).</small></span></div>}
        {limit.options.includes("create_account")&&<Link className="limit-option" href="/settings?mode=register">
          <Sparkles size={18}/><span><strong>Create a free account</strong>
            <small>Keep this project, get a daily AI allowance that resets every day, and build more projects.</small></span></Link>}
      </div>
      {limit.options.includes("upgrade")&&info&&<>
        <h3>Upgrade for a larger daily budget</h3>
        <PlanCards plans={info.plans} current={info.account?.plan} busy={busy} onChoose={plan=>void upgrade(plan)}/>
        {!info.integrations.billing&&<p className="limit-note">Payments are not connected on this server yet.</p>}
      </>}
      {error&&<p className="limit-error" role="alert">{error}</p>}
    </div>
  </div>;
}
