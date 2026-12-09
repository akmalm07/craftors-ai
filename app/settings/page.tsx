"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ArrowLeft, Check, KeyRound, Settings2, Trash2, UserRound } from "lucide-react";
import { api, defaults, guest, json, type Account, type AccountInfo, type Preferences } from "@/lib/api";
import { AccountPlan } from "@/components/account-plan";
import { Brand, ErrorNote, Loading, useSession } from "@/components/ui";
import { LegalLinks } from "@/components/legal";

export default function Settings() {
  const {session,sessionError,refreshSession}=useSession();
  const [preferences,setPreferences]=useState<Preferences>(defaults);
  const [mode,setMode]=useState<"login"|"register">("login");
  const [email,setEmail]=useState("");
  const [password,setPassword]=useState("");
  const [busy,setBusy]=useState(false);
  const [notice,setNotice]=useState("");
  const [error,setError]=useState("");
  const [flow,setFlow]=useState<"form"|"forgot"|"reset">("form");
  const [token,setToken]=useState("");
  const [google,setGoogle]=useState(false);
  const [erase,setErase]=useState("");
  useEffect(()=>{if(session)setPreferences({...defaults,provider:session.default_provider,...session.user?.settings});},[session]);
  useEffect(()=>{
    // Links from emails and redirects from Google or checkout land here.
    const query=new URLSearchParams(window.location.search);
    if(query.get("mode")==="register")setMode("register");
    if(query.get("reset")){setToken(query.get("reset")||"");setFlow("reset");}
    if(query.get("verify"))void api("/auth/email/verify",json({token:query.get("verify")}))
      .then(()=>setNotice("Email verified.")).catch(e=>setError((e as Error).message));
    if(query.get("auth")==="google_failed")setError("Google sign-in did not complete. Try again.");
    if(query.get("billing")==="success")setNotice("Thanks! Your plan will update as soon as the payment is confirmed.");
    if(query.get("billing")==="cancelled")setNotice("Checkout was cancelled. Your plan has not changed.");
    if([...query.keys()].length)window.history.replaceState(null,"","/settings");
    api<AccountInfo>("/account").then(info=>setGoogle(info.integrations.google)).catch(()=>{});
  },[]);
  async function run(action:()=>Promise<unknown>,success:string){
    setBusy(true);setNotice("");setError("");
    try{await action();await refreshSession();setNotice(success);setPassword("");}
    catch(e){setError((e as Error).message);}finally{setBusy(false);}
  }
  const configured=session?.providers.find(provider=>provider.name===preferences.provider);
  return <div className="app-page">
    <header className="app-header"><Brand/><Link className="button" href="/projects"><ArrowLeft size={15}/> Projects</Link></header>
    <main className="settings-page">
      <div className="page-heading"><div><h1>Settings</h1><p>Manage your Craftors account and workspace defaults.</p></div></div>
      {(error||sessionError)&&<ErrorNote error={error||sessionError} onClose={()=>setError("")}/>}
      {notice&&<p className="success-note" role="status"><Check size={16}/>{notice}</p>}
      {!session&&!sessionError&&<Loading label="Loading account"/>}
      <section className="settings-section"><h2><UserRound size={20}/> Account</h2>
        {session?.user?.email?<div className="settings-row"><div><strong>{session.user.email}</strong><p>Signed in to your Craftors account.</p></div>
          <button className="button" disabled={busy} onClick={()=>void run(()=>api("/auth/logout",{method:"POST"}),"Signed out.")}>Sign out</button></div>:
        <><p>{session?.user?"This browser has a guest workspace. Create an account to keep these projects when you sign in elsewhere.":"Sign in to a saved workspace or start a guest workspace."}</p>
          <div className="segmented"><button aria-pressed={mode==="login"} onClick={()=>setMode("login")}>Sign in</button>
            <button aria-pressed={mode==="register"} onClick={()=>setMode("register")}>Create account</button></div>
          {google&&<a className="button" href="/api/auth/google/start">Continue with Google</a>}
          {flow==="forgot"&&<form className="settings-form" onSubmit={e=>{e.preventDefault();void run(()=>api("/auth/password/forgot",json({email})),
            "If that email has an account, a reset link is on its way.");}}>
            <label>Email<input type="email" value={email} onChange={e=>setEmail(e.target.value)} required autoComplete="email"/></label>
            <button className="button primary" disabled={busy}>Send reset link</button>
            <button type="button" className="text-button" onClick={()=>setFlow("form")}>Back to sign in</button></form>}
          {flow==="reset"&&<form className="settings-form" onSubmit={e=>{e.preventDefault();void run(async()=>{
            await api<Account>("/auth/password/reset",json({token,password}));setFlow("form");},"Password updated. You are signed in.");}}>
            <label>New password<input type="password" value={password} minLength={10} maxLength={128} onChange={e=>setPassword(e.target.value)}
              autoComplete="new-password" required/></label>
            <button className="button primary" disabled={busy}>Set new password</button></form>}
          {flow==="form"&&<form className="settings-form" onSubmit={e=>{e.preventDefault();void run(()=>api<Account>(`/auth/${mode}`,json({email,password})),
            mode==="register"?"Account created.":"Signed in.");}}>
            <label>Email<input type="email" value={email} onChange={e=>setEmail(e.target.value)} required autoComplete="email"/></label>
            <label>Password<input type="password" value={password} minLength={10} maxLength={128} onChange={e=>setPassword(e.target.value)}
              autoComplete={mode==="register"?"new-password":"current-password"} required/></label>
            <button className="button primary" disabled={busy}>{mode==="login"?"Sign in":"Create account"}</button>
            {mode==="register"&&<p className="legal-consent">By creating an account you agree to the <Link href="/terms">Terms of Service</Link> and
              acknowledge the <Link href="/privacy">Privacy Policy</Link>.</p>}
            {!session?.user&&<button type="button" className="button" disabled={busy||!session} onClick={()=>void run(guest,"Guest workspace started.")}>Continue as guest</button>}
            {mode==="login"&&<button type="button" className="text-button" onClick={()=>setFlow("forgot")}>Forgot password?</button>}
          </form>}</>}
      </section>
      {session?.user&&<AccountPlan key={session.user.id+(session.user.plan||"")} onNotice={setNotice} onError={setError}/>}
      <form onSubmit={e=>{e.preventDefault();void run(async()=>{if(!session?.user)await guest();
        await api("/settings",json({...preferences,model:preferences.model?.trim()||null},"PATCH"));},"Preferences saved.");}}>
        <section className="settings-section"><h2><KeyRound size={20}/> AI provider</h2>
          <p>Provider credentials are configured on the server.</p>
          <div className="settings-form">
            <label>Provider<select value={preferences.provider} onChange={e=>setPreferences({...preferences,provider:e.target.value,model:null})}>
              {["openai","anthropic","gemini","compatible"].map(p=><option key={p} value={p}>{{
                openai:"OpenAI",anthropic:"Anthropic",gemini:"Google Gemini",compatible:"OpenAI-compatible"}[p]}</option>)}</select></label>
            <label>Model preference<input value={preferences.model||""} placeholder={configured?.model||"Server default"}
              onChange={e=>setPreferences({...preferences,model:e.target.value})}/></label>
          </div>
          <p className={configured?.configured?"provider-on":"muted"}>{configured?.configured?"Server credentials configured":"Server credentials unavailable. Local design commands remain available."}</p>
        </section>
        <section className="settings-section"><h2><Settings2 size={20}/> Workspace</h2>
          <div className="settings-form"><label>Display units<select value={preferences.units}
            onChange={e=>setPreferences({...preferences,units:e.target.value as Preferences["units"]})}><option value="mm">Millimeters</option><option value="in">Inches</option></select></label>
            <label>Appearance<select value={preferences.appearance} onChange={e=>setPreferences({...preferences,appearance:e.target.value as Preferences["appearance"]})}>
              <option value="graphite">Graphite</option><option value="high-contrast">High contrast</option></select></label>
            <button className="button primary" disabled={busy}>Save preferences</button></div>
        </section>
      </form>
      {session?.user&&<section className="settings-section danger-zone"><h2><Trash2 size={20}/> Delete {session.user.email?"account":"guest workspace"}</h2>
        <p>Permanently deletes {session.user.email?"your account and ":""}every project, revision, upload and generated file. This cannot be undone.
          Cancel any paid subscription first. Download designs you want to keep before deleting.</p>
        <form className="settings-form" onSubmit={e=>{e.preventDefault();void run(async()=>{
          await api("/account",json({confirm:"DELETE"},"DELETE"));setErase("");},"Deleted. Your data has been erased.");}}>
          <label>Type DELETE to confirm<input value={erase} onChange={e=>setErase(e.target.value)} autoComplete="off"/></label>
          <button className="button danger" disabled={busy||erase!=="DELETE"}>Delete permanently</button></form>
      </section>}
      <LegalLinks/>
    </main>
  </div>;
}

