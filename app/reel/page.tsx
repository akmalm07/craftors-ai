import type { Metadata } from "next";
import ReelPlayer from "./player";

export const metadata: Metadata = {title:"Build reel — Craftors.ai", robots:{index:false,follow:false}};

// Source of the landing-page video. Recorded by scripts/record-build-reel.mjs with ?capture=1.
export default async function Reel({searchParams}:{searchParams:Promise<{capture?:string}>}) {
  const {capture}=await searchParams;
  return <ReelPlayer capture={capture==="1"}/>;
}
