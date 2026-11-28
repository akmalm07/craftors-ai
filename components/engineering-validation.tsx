"use client";

import { useEffect, useState } from "react";
import { api, json, type EngineeringReport, type Requirement, type Revision } from "@/lib/api";

type Props = {
  id: string;
  revision: Revision | null;
  report?: EngineeringReport | null;
  disabled: boolean;
  selectPart: (id: string) => void;
  prompt: (text: string) => void;
  changeProfile: (id: string) => void;
  resume?: () => void;
};

const labels: Record<string, string> = {
  NEEDS_REVISION: "Needs revision", PARTIALLY_VERIFIED: "Partially verified", COMPLETE: "Digital checks complete",
  PASS: "Passed", FAIL: "Failed", WARNING: "Warning", UNKNOWN: "Unverified",
  PHYSICAL_TEST_REQUIRED: "Physical test required", NOT_APPLICABLE: "Not applicable",
};

function measurement(value: unknown) {
  if (Array.isArray(value)) return value.join(" × ");
  return value === undefined || value === null ? "Unavailable" : String(value);
}

export function EngineeringValidation({id, revision, report, disabled, selectPart, prompt, changeProfile, resume}: Props) {
  const [category, setCategory] = useState("all");
  const [status, setStatus] = useState("all");
  const [profiles, setProfiles] = useState<{id:string;manufacturer:string;process:string;tier:string;material:string|null}[]>([]);
  const [profile, setProfile] = useState("");
  const [requirements, setRequirements] = useState<Requirement[]>([]);
  const [editing, setEditing] = useState<Requirement|null>(null);
  const [text, setText] = useState("");
  const [parameter, setParameter] = useState("");
  const [value, setValue] = useState("");
  const [comparison, setComparison] = useState("eq");
  const [requirementCategory, setRequirementCategory] = useState("functional");
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    api<typeof profiles>("/engineering/manufacturers").then(setProfiles).catch(e => setError(e.message));
  }, []);
  useEffect(() => {
    api<Requirement[]>(`/projects/${id}/requirements`).then(setRequirements).catch(e => setError(e.message));
  }, [id, revision?.id, report]);
  useEffect(() => setProfile(revision?.design.engineering?.profile_id || ""), [revision]);
  const counts = (report?.findings || []).reduce<Record<string, number>>((acc, entry) => {
    acc[entry.status] = (acc[entry.status] || 0) + 1;
    return acc;
  }, {});
  const findings = report?.findings.filter(f => (category === "all" || f.category === category) &&
                                                      (status === "all" || f.status === status)) || [];

  async function save() {
    setSaving(true);
    setError("");
    try {
      const numeric = ["width", "depth", "height", "wall"].includes(parameter);
      await api(`/projects/${id}/requirements`, json({
        text, category: numeric ? "dimension" : parameter === "material" ? "material" : parameter ? "manufacturing" : requirementCategory,
        parameter: parameter || null, value: parameter ? (numeric ? Number(value) : value) : null,
        comparison: numeric ? comparison : "eq",
        supersedes: editing?.id ?? null, source_message_id: editing?.source_message_id ?? null,
      }));
      setRequirements(await api<Requirement[]>(`/projects/${id}/requirements`));
      setText(""); setParameter(""); setValue(""); setEditing(null); setComparison("eq"); setRequirementCategory("functional");
    } catch (e) { setError((e as Error).message); }
    finally { setSaving(false); }
  }

  return <section className="engineering-validation" aria-label="Engineering validation">
    <div className="engineering-toolbar">
      <strong>{report ? labels[report.status] : "Engineering report pending"}</strong>
      {report && Object.entries(counts).map(([key, count]) =>
        <button className="button" aria-pressed={status === key} key={key} onClick={() => setStatus(status === key ? "all" : key)}>{count} {labels[key]?.toLowerCase()}</button>)}
      {report && <select aria-label="Engineering category" value={category} onChange={e => setCategory(e.target.value)}>
        {["all", "mechanical", "electronics", "firmware", "software", "manufacturing", "requirements"].map(key =>
          <option key={key} value={key}>{key === "all" ? "All categories" : key[0].toUpperCase() + key.slice(1)}</option>)}
      </select>}
      {revision?.manifest.engineering_report && <a className="button" href={`/api/projects/${id}/revisions/${revision.id}/prototype`}>Download prototype</a>}
      {resume && <button className="button" disabled={disabled} onClick={resume}>Resume task</button>}
    </div>
    {error && <p role="alert">{error}</p>}
    {report?.verification && report.verification.tests > 0 && <details className="engineering-finding" open
      data-testid="verification-summary">
      <summary>
        <span>{report.verification.failed ? "Failed" : report.verification.computational_checks_passed ? "Passed" : "Unverified"}</span>
        {" "}Verification tests: {report.verification.passed} of {report.verification.tests} passed
        {" "}({report.verification.ai_generated} AI-generated)
        {report.verification.iterations.length > 1 && ` after ${report.verification.iterations.length} design iterations`}
      </summary>
      <div className="engineering-detail">
        {report.verification.iterations.map(row => <p key={row.compile}>
          Iteration {row.compile}: {row.failed.length ? `failed ${row.failed.join(", ")}` : "all computed tests passed"}
        </p>)}
        {report.verification.physical_tests_required.length > 0 && <>
          <p>Before production, run these physical tests:</p>
          {report.verification.physical_tests_required.map(text => <p key={text}>{text}</p>)}
        </>}
      </div>
    </details>}
    {findings.map(f => <details className={`engineering-finding ${f.severity}`} key={f.id}>
      <summary><span>{labels[f.status]}</span> {f.message}</summary>
      <div className="engineering-detail">
        <p>{f.code}{f.manufacturer && ` · ${f.manufacturer} ${f.process || ""}`}</p>
        {(f.actual != null || f.expected != null) && <p>Measured {measurement(f.actual)} · Expected {measurement(f.expected)} {f.unit || ""}</p>}
        {f.evidence && <p>{f.evidence}</p>}
        {f.suggested_fixes?.map(fix => <p key={fix}>{fix}</p>)}
        <div className="engineering-toolbar">
          {f.component_id && revision?.manifest.components.some(p => p.id === f.component_id) &&
            <button className="button" onClick={() => selectPart(f.component_id!)}>Select component</button>}
          {f.source_url?.startsWith("https://") && <a className="button" href={f.source_url} target="_blank" rel="noreferrer">Official source</a>}
          <button className="button" disabled={disabled} onClick={() => prompt(`Explain finding ${f.id} (${f.code}) and cite its evidence. Keep the current design.`)}>Explain with AI</button>
          {f.status === "FAIL" && <button className="button" disabled={disabled} onClick={() => prompt(`Propose a revision for finding ${f.id} (${f.code}). Preserve confirmed requirements.`)}>Fix with AI</button>}
        </div>
      </div>
    </details>)}
    {revision?.manifest.checks.map((check, index) => <p className={check.severity} key={index}>{check.message}</p>)}
    <details className="engineering-finding">
      <summary>Manufacturer profile</summary>
      <div className="engineering-toolbar engineering-detail">
        <select aria-label="Manufacturer profile" value={profile} onChange={e => setProfile(e.target.value)} disabled={disabled}>
          <option value="">Select a profile</option>
          {profiles.map(row => <option value={row.id} key={row.id}>{row.manufacturer} · {row.process} · {row.tier}</option>)}
        </select>
        <button className="button" disabled={disabled || !profile || !revision || profile === revision.design.engineering?.profile_id}
          onClick={() => changeProfile(profile)}>Validate with profile</button>
      </div>
      {report?.compatibility?.map(result => <p key={result.profile_id}>{result.profile_id} · {labels[result.status]}</p>)}
    </details>
    <details className="engineering-finding">
      <summary>Project requirements</summary>
      <div className="engineering-detail">
        {requirements.map(row => <div className="engineering-toolbar" key={row.id}>
          <span>{row.status} · {row.text}</span>
          {row.status !== "superseded" && <button className="button" disabled={disabled} onClick={() => {
            setEditing(row); setText(row.text); setParameter(row.parameter || ""); setValue(String(row.value ?? ""));
            setComparison(row.comparison); setRequirementCategory(row.category);
          }}>{row.status === "confirmed" ? "Edit requirement" : "Review requirement"}</button>}
        </div>)}
        <form className="engineering-toolbar" onSubmit={event => {event.preventDefault(); void save();}}>
          <input aria-label="Requirement" placeholder="Enter a requirement" value={text} maxLength={500} required onChange={e => setText(e.target.value)} disabled={disabled}/>
          <select aria-label="Requirement parameter" value={parameter} onChange={e => setParameter(e.target.value)} disabled={disabled}>
            <option value="">Description only</option>
            {["width", "depth", "height", "wall", "material", "profile_id"].map(key => <option key={key} value={key}>{key}</option>)}
          </select>
          {!parameter && <select aria-label="Requirement category" value={requirementCategory}
            onChange={e => setRequirementCategory(e.target.value)} disabled={disabled}>
            {["functional", "dimension", "material", "budget", "manufacturing", "electrical", "firmware", "software",
              "performance", "battery", "decision", "rejected", "assumption", "issue"].map(key => <option key={key} value={key}>{key}</option>)}
          </select>}
          {["width", "depth", "height", "wall"].includes(parameter) && <select aria-label="Requirement comparison" value={comparison}
            onChange={e => setComparison(e.target.value)} disabled={disabled}>
            <option value="eq">Equals</option><option value="gte">At least</option><option value="lte">At most</option>
          </select>}
          {parameter && <input aria-label="Requirement value" placeholder="Required value" value={value} required onChange={e => setValue(e.target.value)} />}
          <button className="button" disabled={disabled || saving || !text.trim()}>{editing ? "Confirm replacement" : "Confirm requirement"}</button>
        </form>
      </div>
    </details>
  </section>;
}

