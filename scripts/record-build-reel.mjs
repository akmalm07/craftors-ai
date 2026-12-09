// Renders /reel?capture=1 frame by frame and encodes the looping landing video.
// Usage: node scripts/record-build-reel.mjs [baseUrl]   (needs the web app, API and seeded examples)
// Set FFMPEG to the ffmpeg executable when it is not on PATH. Frames are kept in output/build-reel-frames.
import { chromium } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { mkdirSync, rmSync } from "node:fs";
import path from "node:path";

const base=process.argv[2]||"http://localhost:3000";
const FPS=30, W=1200, H=880;
const FFMPEG=process.env.FFMPEG||"ffmpeg";
const frames=path.resolve("output/build-reel-frames");
rmSync(frames,{recursive:true,force:true});mkdirSync(frames,{recursive:true});
const browser=await chromium.launch({args:["--use-angle=swiftshader","--enable-unsafe-swiftshader","--ignore-gpu-blocklist"]});
const page=await browser.newPage({viewport:{width:W,height:H},deviceScaleFactor:1});
await page.goto(`${base}/reel?capture=1`);
await page.waitForFunction(()=>!!window.__reel,null,{timeout:120000});
const duration=await page.evaluate(()=>window.__reel.duration);
const count=Math.round(duration*FPS);
const root=page.locator(".reel-root");
for(let i=0;i<count;i++){
  await page.evaluate(t=>window.__reel.seek(t),i/FPS);
  await root.screenshot({path:path.join(frames,`f${String(i).padStart(5,"0")}.png`)});
  if(i%60===0)console.log(`frame ${i}/${count}`);
}
await page.evaluate(t=>window.__reel.seek(t),9.6);
await root.screenshot({path:"public/media/build-reel-poster.jpg",type:"jpeg",quality:82});
await browser.close();
const input=["-y","-framerate",String(FPS),"-i",path.join(frames,"f%05d.png")];
execFileSync(FFMPEG,[...input,"-c:v","libx264","-preset","slow","-crf","25","-pix_fmt","yuv420p","-movflags","+faststart",
  "-an","public/media/build-reel.mp4"],{stdio:"inherit"});
execFileSync(FFMPEG,[...input,"-c:v","libvpx-vp9","-b:v","0","-crf","38","-row-mt","1","-deadline","good","-an",
  "public/media/build-reel.webm"],{stdio:"inherit"});
console.log(`Encoded ${count} frames (${duration.toFixed(1)} s).`);
