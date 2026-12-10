"use client";

import { useEffect, useRef, useState } from "react";
import { Pause, Play } from "lucide-react";
import { useReducedMotion } from "motion/react";

// The landing video, recorded from /reel by scripts/record-build-reel.mjs. It autoplays muted and loops, like a
// GIF, unless the visitor prefers reduced motion; either way they can pause or play it.
export default function HeroReel() {
  const video=useRef<HTMLVideoElement>(null);
  const reduced=useReducedMotion();
  const [playing,setPlaying]=useState(false);
  useEffect(()=>{
    const element=video.current;
    if(!element)return;
    // Autoplay can begin before hydration, so read the element's real state instead of waiting for "play".
    if(reduced)element.pause();
    else element.play().then(()=>setPlaying(true)).catch(()=>setPlaying(!element.paused));
    setPlaying(!element.paused);
  },[reduced]);
  return <>
    <video ref={video} className="hero-video" muted loop playsInline preload="auto" autoPlay={!reduced}
      poster="/media/build-reel-poster.jpg" aria-label="Animation of Craftors building five products part by part, then showing each as an exploded view"
      onPlay={()=>setPlaying(true)} onPause={()=>setPlaying(false)}>
      <source src="/media/build-reel.mp4" type="video/mp4"/>
      <source src="/media/build-reel.webm" type="video/webm"/>
    </video>
    <button className="reel-toggle" aria-label={playing?"Pause animation":"Play animation"}
      onClick={()=>{const element=video.current;if(!element)return;if(element.paused)void element.play();else element.pause();}}>
      {playing?<Pause size={14}/>:<Play size={14}/>}
    </button>
  </>;
}
