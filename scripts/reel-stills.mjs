// Renders a few stills of /reel?capture=1 for review. Usage: node scripts/reel-stills.mjs outDir t1 t2 ...
import { chromium } from "@playwright/test";
import { mkdirSync } from "node:fs";
import path from "node:path";
const [out,...times]=process.argv.slice(2);
mkdirSync(out,{recursive:true});
const browser=await chromium.launch({args:["--use-angle=swiftshader","--enable-unsafe-swiftshader","--ignore-gpu-blocklist"]});
const page=await browser.newPage({viewport:{width:1200,height:880},deviceScaleFactor:1});
page.on("console",m=>{if(m.type()==="error")console.log("console:",m.text());});
await page.goto("http://localhost:3000/reel?capture=1");
await page.waitForFunction(()=>!!window.__reel,null,{timeout:180000});
console.log("duration",await page.evaluate(()=>window.__reel.duration));
for(const t of times){
  await page.evaluate(t=>window.__reel.seek(t),Number(t)-.04);
  await page.evaluate(t=>window.__reel.seek(t),Number(t));
  await page.locator(".reel-root").screenshot({path:path.join(out,`t${t}.png`)});
}
await browser.close();
