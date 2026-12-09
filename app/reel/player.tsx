"use client";

import dynamic from "next/dynamic";

const BuildReel=dynamic(()=>import("@/components/build-reel"),{ssr:false});
export default function ReelPlayer({capture}:{capture:boolean}) {
  return <main className="reel-page"><BuildReel capture={capture}/></main>;
}
