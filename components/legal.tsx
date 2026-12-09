import Link from "next/link";
import { ArrowLeft } from "lucide-react";
import { Brand } from "@/components/ui";
import { LEGAL } from "@/lib/legal";

export function LegalPage({title,summary,sections}:{title:string;summary:string;
  sections:{id:string;heading:string;body:React.ReactNode}[]}) {
  return <div className="app-page">
    <header className="app-header"><Brand/><Link className="button" href="/projects"><ArrowLeft size={15}/> Workspace</Link></header>
    <main className="legal-page">
      <div className="page-heading"><div><h1>{title}</h1><p>Last updated {LEGAL.updated}</p></div></div>
      <p className="legal-summary">{summary}</p>
      <nav className="legal-toc" aria-label="Contents"><ol>{sections.map(s=><li key={s.id}><a href={`#${s.id}`}>{s.heading}</a></li>)}</ol></nav>
      {sections.map((s,i)=><section key={s.id} id={s.id} className="legal-section"><h2>{i+1}. {s.heading}</h2>{s.body}</section>)}
      <LegalLinks/>
    </main>
  </div>;
}

export function LegalLinks({className="legal-links"}:{className?:string}) {
  return <nav className={className} aria-label="Legal">
    <Link href="/terms">Terms of Service</Link><Link href="/privacy">Privacy Policy</Link>
    <a href={`mailto:${LEGAL.email}`}>Contact</a>
  </nav>;
}
