// Renders /reel?capture=1 frame by frame and encodes the looping landing video.
// Usage: node scripts/record-build-reel.mjs [baseUrl]   (needs the web app, API and seeded examples)
// Set FFMPEG to the ffmpeg executable when it is not on PATH. Frames are kept in output/build-reel-frames.
// Delete that folder (or set FRESH=1) after changing the reel, or stale frames are reused.
import { chromium } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { existsSync, mkdirSync, rmSync } from "node:fs";
import path from "node:path";

// Frames already on disk are kept so an interrupted run resumes; set FRESH=1 to start over. The software renderer
// slowly leaks memory, so the browser is restarted every BATCH frames.
const base=process.argv[2]||"http://localhost:3000";
const FPS=30, W=1200, H=880, BATCH=300;
const FFMPEG=process.env.FFMPEG||"ffmpeg";
const frames=path.resolve("output/build-reel-frames");
if(process.env.FRESH==="1")rmSync(frames,{recursive:true,force:true});
mkdirSync(frames,{recursive:true});
const frame=i=>path.join(frames,`f${String(i).padStart(5,"0")}.png`);

async function open() {
  const browser=await chromium.launch({args:["--use-angle=swiftshader","--enable-unsafe-swiftshader","--ignore-gpu-blocklist"]});
  const page=await browser.newPage({viewport:{width:W,height:H},deviceScaleFactor:1});
  await page.goto(`${base}/reel?capture=1`);
  await page.waitForFunction(()=>!!window.__reel,null,{timeout:120000});
  // The first seek of a session renders before the environment map is ready.
  for(const t of [0.5,1])await page.evaluate(t=>window.__reel.seek(t),t);
  return {browser,page,root:page.locator(".reel-root")};
}

let session=await open();
const duration=await session.page.evaluate(()=>window.__reel.duration);
const count=Math.round(duration*FPS);
let rendered=0;
for(let i=0;i<count;i++){
  if(existsSync(frame(i)))continue;
  if(rendered>0&&rendered%BATCH===0){await session.browser.close();session=await open();}
  await session.page.evaluate(t=>window.__reel.seek(t),i/FPS);
  await session.root.screenshot({path:frame(i)});
  rendered++;
  if(i%60===0)console.log(`frame ${i}/${count}`);
}
await session.page.evaluate(t=>window.__reel.seek(t),15.2);
await session.page.evaluate(t=>window.__reel.seek(t),15.3);
await session.root.screenshot({path:"public/media/build-reel-poster.jpg",type:"jpeg",quality:82});
await session.browser.close();
const input=["-y","-framerate",String(FPS),"-i",path.join(frames,"f%05d.png")];
execFileSync(FFMPEG,[...input,"-c:v","libx264","-preset","slow","-crf","25","-pix_fmt","yuv420p","-movflags","+faststart",
  "-an","public/media/build-reel.mp4"],{stdio:"inherit"});
execFileSync(FFMPEG,[...input,"-c:v","libvpx-vp9","-b:v","0","-crf","46","-row-mt","1","-deadline","good","-an",
  "public/media/build-reel.webm"],{stdio:"inherit"});
console.log(`Encoded ${count} frames (${duration.toFixed(1)} s).`);
