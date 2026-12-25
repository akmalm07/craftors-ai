import { expect, test, type Page } from "@playwright/test";
import { readFile } from "node:fs/promises";

async function create(page:Page,name:string) {
  await page.goto("/projects");
  await page.getByRole("button",{name:"New project",exact:true}).click();
  await page.getByRole("textbox",{name:"Project name"}).fill(name);
  await page.getByRole("button",{name:"Create project",exact:true}).click();
  await expect(page.getByRole("heading",{name:"A blank assembly"})).toBeVisible();
}

async function prompt(page:Page,instruction:string) {
  await page.getByLabel("Design mode").selectOption("local");
  await page.getByRole("textbox",{name:"Message Craftors"}).fill(instruction);
  await page.getByRole("button",{name:"Send message",exact:true}).click();
  await expect(page.getByText(/Revision saved\./).last()).toBeVisible();
}

test("A, D, E, F · Generate, edit, reject invalid input, restore and export",async({page})=>{
  await create(page,"Acceptance phone stand");
  await prompt(page,"Create an adjustable desktop phone stand.");
  await expect(page.locator("canvas").first()).toBeVisible();
  await page.getByRole("button",{name:"Manual",exact:true}).click();
  await page.getByRole("button",{name:"Stand body",exact:true}).click();
  await expect(page.getByLabel("Width",{exact:true})).toHaveValue("80");
  await page.getByLabel("Width",{exact:true}).fill("100");
  await page.getByRole("button",{name:"Regenerate design"}).click();
  await expect(page.getByText("Revision saved",{exact:true})).toBeVisible();
  await expect(page.getByRole("button",{name:"Undo",exact:true})).toBeEnabled();
  await page.getByRole("button",{name:"Export",exact:true}).click();
  const modelDownload=page.waitForEvent("download");
  await page.getByRole("link",{name:"STL",exact:true}).click();
  const model=await readFile((await (await modelDownload).path())!);
  const xs=[];
  for(let face=0;face<model.readUInt32LE(80);face++)
    for(let vertex=0;vertex<3;vertex++)xs.push(model.readFloatLE(96+50*face+12*vertex));
  expect(Math.max(...xs)-Math.min(...xs)).toBeCloseTo(100,3);
  await page.getByRole("button",{name:"Export",exact:true}).click();
  await page.getByLabel("Width",{exact:true}).fill("5");
  await page.getByRole("button",{name:"Regenerate design"}).click();
  await expect(page.getByRole("alert").filter({hasText:"Width must be between"})).toBeVisible();
  await page.getByRole("button",{name:"Dismiss error"}).click();
  await page.getByRole("button",{name:"History",exact:true}).click();
  await page.getByRole("button",{name:"Compare",exact:true}).first().click();
  await expect(page.getByText("width: 80 → 100 mm",{exact:true})).toBeVisible();
  await page.getByRole("button",{name:"Close comparison",exact:true}).last().click();
  await page.getByRole("button",{name:"Restore",exact:true}).first().click();
  await expect(page.getByLabel("Width",{exact:true})).toHaveValue("80");

  await page.getByRole("button",{name:"Print setup",exact:true}).click();
  await expect(page.getByText("Watertight",{exact:true})).toBeVisible();
  await page.getByLabel("Orientation (°) X",{exact:true}).fill("90");
  await expect(page.getByText("Oriented size",{exact:true})).toBeVisible();
  const exported=page.waitForEvent("download");
  await page.getByRole("button",{name:"Export STL",exact:true}).click();
  const download=await exported;
  const bytes=await readFile((await download.path())!);
  const triangles=bytes.readUInt32LE(80);
  expect(triangles).toBeGreaterThan(10);
  expect(bytes.length).toBe(84+triangles*50);
  const z=[];
  for(let face=0;face<triangles;face++)for(let vertex=0;vertex<3;vertex++)z.push(bytes.readFloatLE(104+50*face+12*vertex));
  expect(Math.min(...z)).toBeCloseTo(0,4);
  await page.screenshot({path:"output/playwright/print-desktop.png"});
});

test("B · Build Pi enclosure with reference hardware and download solid STEP",async({page})=>{
  await create(page,"Acceptance Pi case");
  await prompt(page,"Build a Raspberry Pi enclosure with mounting holes, ventilation, and a removable lid.");
  await expect(page.getByRole("button",{name:"Raspberry Pi–style SBC",exact:true})).toBeVisible();
  await expect(page.getByRole("button",{name:"Removable lid",exact:true})).toBeVisible();
  await page.getByRole("button",{name:"Exploded view",exact:true}).click();
  await page.getByRole("button",{name:"Export",exact:true}).click();
  const choice=page.getByLabel("Target",{exact:true});
  await choice.selectOption("lid");
  const event=page.waitForEvent("download");
  await page.getByRole("link",{name:"STEP",exact:true}).click();
  const download=await event;
  const content=await readFile((await download.path())!,"utf8");
  expect(content.startsWith("ISO-10303-21;")).toBeTruthy();
  expect(content).toContain("MANIFOLD_SOLID_BREP");
  await page.getByRole("button",{name:"Export",exact:true}).click();
  await page.getByRole("button",{name:"Manual",exact:true}).click();
  await page.getByRole("button",{name:"Housing base",exact:true}).click();
  await expect(page.getByLabel("Width",{exact:true})).toBeVisible();
  await page.waitForTimeout(750);
  await page.screenshot({path:"output/playwright/builder-desktop.png"});
});

test("C · Place hardware, inspect clearance, and export BOM",async({page})=>{
  await create(page,"Acceptance electronics");
  await prompt(page,"Create a two-part electronics enclosure.");
  await page.getByRole("button",{name:"Manual",exact:true}).click();
  await page.getByRole("button",{name:"Wiring & BOM",exact:true}).click();
  await page.getByRole("button",{name:"Li-ion pouch envelope Batteries",exact:true}).click();
  await page.getByRole("button",{name:"Add to assembly"}).click();
  await expect(page.getByRole("button",{name:"Add to assembly"})).toBeEnabled();
  await page.getByRole("button",{name:"Environmental sensor module Sensors",exact:true}).click();
  await page.getByRole("button",{name:"Add to assembly"}).click();
  await expect(page.getByRole("button",{name:"Add to assembly"})).toBeEnabled();
  await page.getByRole("button",{name:"Bill of materials",exact:true}).click();
  await expect(page.getByRole("cell",{name:"Environmental sensor module"})).toBeVisible();
  await expect(page.getByRole("cell",{name:"Li-ion pouch envelope"})).toBeVisible();
  const download=page.waitForEvent("download");
  await page.getByRole("link",{name:"BOM CSV"}).click();
  expect(await readFile((await (await download).path())!,"utf8")).toContain("Li-ion pouch envelope");
  await page.getByRole("button",{name:"Back to assembly",exact:true}).click();
  await page.getByRole("button",{name:"Li-ion pouch envelope",exact:true}).click();
  await page.getByLabel("Location (mm) X",{exact:true}).fill("75");
  await page.getByRole("button",{name:"Apply placement"}).click();
  await expect(page.getByText("Li-ion pouch envelope extends beyond",{exact:false})).toBeVisible();
});

test("Builder · share CAD and hardware, edit colors, attach parts, and play motion studies",async({page})=>{
  await create(page,"Motion and color");
  await prompt(page,"Design a desktop phone stand.");
  await page.getByRole("button",{name:"Manual",exact:true}).click();
  await page.getByLabel("Part color",{exact:true}).fill("#f3ad67");
  await page.getByRole("button",{name:"Apply color",exact:true}).click();
  await expect(page.getByRole("button",{name:"Reset color",exact:true})).toBeVisible();
  await expect(page.getByRole("button",{name:"Stand body",exact:true}).locator(".part-dot")).toHaveCSS("background-color","rgb(243, 173, 103)");
  await page.getByRole("button",{name:"Add hardware",exact:true}).click();
  await page.getByLabel("Catalog component",{exact:true}).selectOption("battery");
  await page.getByRole("button",{name:"Place hardware",exact:true}).click();
  await expect(page.getByRole("button",{name:"Li-ion pouch envelope",exact:true})).toBeVisible();
  await page.getByRole("button",{name:"Attach Li-ion pouch envelope to AI context",exact:true}).click();
  await expect(page.getByRole("button",{name:"AI",exact:true})).toHaveAttribute("aria-current","page");
  await expect(page.getByRole("button",{name:"Remove Li-ion pouch envelope from AI context",exact:true})).toBeVisible();
  await page.getByRole("button",{name:"Motion",exact:true}).click();
  await page.getByLabel("Study type",{exact:true}).selectOption("drop");
  await expect(page.getByText(/First contact: Ground plane · 0.13 s · 1.25 m\/s/)).toBeVisible();
  await page.getByRole("button",{name:"Save study",exact:true}).click();
  const path=`/api/projects/${page.url().split("/").pop()}`;
  await expect.poll(async()=>(await (await page.request.get(path)).json()).revision.design.motion_studies.length).toBe(1);
  await expect(page.getByRole("button",{name:"Verify",exact:true})).toBeEnabled();
  await expect(page.getByLabel("Study type",{exact:true})).toHaveValue("drop");
  await page.getByRole("button",{name:"Play study",exact:true}).click();
  await expect(page.getByLabel("Playback time",{exact:true})).not.toHaveText(/^0\.00 /);
  await page.getByRole("button",{name:"Reset study",exact:true}).click();
  await expect(page.getByLabel("Playback time",{exact:true})).toHaveText(/^0\.00 /);
  await page.getByLabel("Study type",{exact:true}).selectOption("animation");
  await page.getByLabel("Motion timeline",{exact:true}).fill("1");
  await expect(page.getByLabel("Playback time",{exact:true})).toHaveText("1.00 / 2.00 s");
  await page.screenshot({path:"output/playwright/motion-builder.png"});
  await page.getByRole("button",{name:"Add keyframe",exact:true}).click();
  await expect(page.getByLabel("Keyframe",{exact:true})).toHaveValue("2");
  await page.getByRole("button",{name:"Verify",exact:true}).click();
  await expect(page.getByRole("region",{name:"Engineering validation"})).toBeVisible();
  await expect(page.getByText("Checks complete",{exact:true})).toBeVisible();
  await page.setViewportSize({width:390,height:844});
  await expect(page.getByRole("button",{name:"Verify",exact:true})).toBeVisible();
  await page.screenshot({path:"output/playwright/builder-mobile-teal.png"});
});

test("AI presents successive CAD frames in the viewport",async({page})=>{
  await create(page,"Live CAD preview");
  const modes=page.getByRole("navigation",{name:"Project workspaces"});
  await expect(modes.getByRole("button")).toHaveText(["AI","Manual"]);
  const meshes=new Set<string>();
  page.on("response",response=>{
    if(response.ok()&&response.url().includes("/drafts/")&&response.url().endsWith(".glb"))meshes.add(response.url());
  });
  await page.evaluate(()=>{
    const history:string[]=[];
    document.querySelector("main")?.setAttribute("data-preview-history","[]");
    new MutationObserver(()=>{
      const annotation=document.querySelector('[aria-label="Live draft"] strong')?.textContent;
      if(annotation&&history.at(-1)!==annotation){
        history.push(annotation);
        document.querySelector("main")?.setAttribute("data-preview-history",JSON.stringify(history));
      }
    }).observe(document.body,{subtree:true,childList:true,characterData:true});
  });
  await page.getByLabel("Design mode").selectOption("local");
  await page.getByRole("textbox",{name:"Message Craftors"}).fill("Build a two-part electronics enclosure.");
  await page.getByRole("button",{name:"Send message",exact:true}).click();
  const draft=page.getByRole("status",{name:"Live draft"});
  await expect(page.getByRole("button",{name:"Verify",exact:true})).toBeEnabled();
  await expect(draft).toHaveCount(0);
  const history=JSON.parse(await page.locator("main").getAttribute("data-preview-history")??"[]");
  expect(history.slice(0,2)).toEqual(["Added part · Housing base","Added part · Removable lid"]);
  expect(meshes.size).toBeGreaterThanOrEqual(2);
});

test("Landing and mobile · autoplaying build video, examples in 3D, and enter a project",async({page})=>{
  await page.goto("/");
  await expect(page.getByRole("heading",{level:1})).toHaveText(/Drawn, checked\s*and ready to make\./);
  const video=page.locator("video.hero-video");
  await expect(video).toBeVisible();
  await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>v.muted&&v.loop&&!v.paused&&v.readyState>=2)).toBe(true);
  for(const file of ["/media/build-reel.mp4","/media/build-reel.webm","/media/build-reel-poster.jpg"])
    expect((await page.request.get(file)).ok()).toBe(true);
  await page.getByRole("button",{name:"Pause animation"}).click();
  await expect.poll(()=>video.evaluate((v:HTMLVideoElement)=>v.paused)).toBe(true);
  await page.getByRole("button",{name:"Play animation"}).click();
  await page.screenshot({path:"output/playwright/landing-desktop.png"});
  await page.locator("#examples").scrollIntoViewIfNeeded();
  await expect(page.locator(".example-model canvas")).toBeVisible();
  await page.getByRole("button",{name:/Tabletop Refractor/}).click();
  await expect(page.locator(".example-model .view-label")).toContainText("Tabletop Refractor");
  await expect(page.locator(".title-block")).toContainText(/\d+ parts · 0 collisions/);
  await page.setViewportSize({width:390,height:844});
  await page.evaluate(()=>window.scrollTo(0,0));
  await page.waitForTimeout(600);
  await page.screenshot({path:"output/playwright/landing-mobile.png"});
  await expect(page.locator("body")).toHaveJSProperty("scrollWidth",390);
  await page.getByRole("link",{name:"Open the quadcopter drawing"}).click();
  await expect(page.getByText("Example project. Make a copy to edit its design.")).toBeVisible();
  await expect(page.locator("canvas")).toBeVisible();
  await page.screenshot({path:"output/playwright/builder-mobile.png"});
});

test("Account · register a guest, save preferences, and sign back in",async({page})=>{
  await page.goto("/settings");
  await page.getByRole("button",{name:"Continue as guest"}).click();
  await expect(page.getByText("Guest workspace started.",{exact:true})).toBeVisible();
  await page.getByRole("button",{name:"Create account",exact:true}).click();
  const email=`maker-${Date.now()}@example.test`;
  await page.getByLabel("Email",{exact:true}).fill(email);
  await page.getByLabel("Password",{exact:true}).fill("acceptance-password");
  await page.getByRole("button",{name:"Create account",exact:true}).last().click();
  await expect(page.getByText(email,{exact:true})).toBeVisible();
  await page.getByLabel("Display units").selectOption("in");
  await page.getByRole("button",{name:"Save preferences"}).click();
  await expect(page.getByText("Preferences saved.",{exact:true})).toBeVisible();
  await page.getByRole("button",{name:"Sign out"}).click();
  await page.getByRole("button",{name:"Sign in",exact:true}).first().click();
  await page.getByLabel("Password",{exact:true}).fill("acceptance-password");
  await page.getByRole("button",{name:"Sign in",exact:true}).last().click();
  await expect(page.getByText(email,{exact:true})).toBeVisible();
  await expect(page.getByLabel("Display units")).toHaveValue("in");
});

test("Engineering validation · confirm requirements, check a manufacturer, and download a package", async ({page}) => {
  await create(page, "Engineering validation");
  const panel=page.getByRole("region", {name:"Engineering validation"});
  await panel.getByText("Project requirements", {exact:true}).click();
  await panel.getByRole("textbox", {name:"Requirement",exact:true}).fill("Prototype budget below $75");
  await panel.getByRole("combobox", {name:"Requirement category"}).selectOption("budget");
  await panel.getByRole("button", {name:"Confirm requirement",exact:true}).click();
  await expect(panel.getByText("confirmed · Prototype budget below $75")).toBeVisible();
  await panel.getByText("Project requirements", {exact:true}).click();
  await prompt(page, "Design a phone stand.");
  await panel.getByText("Manufacturer profile", {exact:true}).click();
  await panel.getByRole("combobox", {name:"Manufacturer profile"}).selectOption("protolabs-mjf");
  await panel.getByRole("button", {name:"Validate with profile"}).click();
  await expect(panel.getByText("Needs revision", {exact:true})).toBeVisible();
  const material=panel.getByText("The part material differs from the material covered by this profile.").first();
  await material.click();
  await expect(panel.getByRole("link", {name:"Official source"}).first())
    .toHaveAttribute("href", "https://www.protolabs.com/help-center/basic-design-guidelines/");
  const download=page.waitForEvent("download");
  await panel.getByRole("link", {name:"Download prototype"}).click();
  expect((await download).suggestedFilename()).toBe("craftors-prototype.zip");
  await page.screenshot({path:"output/playwright/engineering-validation.png"});
});


test("Device case · build a verified iPhone 18 case instead of a box",async({page})=>{
  await create(page,"iPhone 18 case");
  await prompt(page,"Make an iPhone 18 case");
  await expect(page.getByText(/has not published a base iPhone 18/).last()).toBeVisible();
  await expect(page.getByRole("button",{name:/iPhone 18 Pro case/}).first()).toBeVisible();
  await expect(page.getByRole("button",{name:/iPhone 18 Pro reference body/}).first()).toBeVisible();
  const summary=page.getByTestId("verification-summary");
  await expect(summary).toContainText(/Verification tests: (\d+) of \1 passed/);
  await expect(summary).toContainText("Drop-test production samples");
  await page.getByRole("button",{name:"Export",exact:true}).click();
  const exported=page.waitForEvent("download");
  await page.getByRole("link",{name:"STL",exact:true}).click();
  const bytes=await readFile((await (await exported).path())!);
  const ys=[];
  for(let face=0;face<bytes.readUInt32LE(80);face++)for(let vertex=0;vertex<3;vertex++)ys.push(bytes.readFloatLE(100+50*face+12*vertex));
  expect(Math.max(...ys)-Math.min(...ys)).toBeGreaterThan(150);
  await page.screenshot({path:"output/playwright/device-case.png"});
});

test("Electronics · fitted enclosure with environmental verification",async({page})=>{
  await create(page,"Nano enclosure");
  await prompt(page,"enclosure for an Arduino Nano with an OLED display and a relay");
  await expect(page.getByRole("button",{name:/Arduino Nano/}).first()).toBeVisible();
  await expect(page.getByRole("button",{name:/relay module/}).first()).toBeVisible();
  const summary=page.getByTestId("verification-summary");
  await expect(summary).toContainText(/Verification tests: (\d+) of \1 passed/);
  await page.screenshot({path:"output/playwright/electronics-enclosure.png"});
});

test("Library · find a verified design and start a variant from it",async({page})=>{
  await create(page,"Library source case");
  await prompt(page,"Make an iPhone 17 Pro case");
  await page.goto("/projects");
  await page.getByLabel("Search the design library").fill("iphone 17 pro case");
  await page.getByRole("button",{name:"Search library",exact:true}).click();
  const results=page.getByTestId("library-results");
  await expect(results).toContainText("iPhone 17 Pro case");
  await expect(results).toContainText("Verified");
  // A guest has one project. Starting a second asks for a free account, which keeps the first project.
  await results.getByRole("button",{name:/Use iPhone 17 Pro case/}).first().click();
  const limit=page.getByRole("dialog");
  await expect(limit).toContainText("Create an account to keep building");
  await limit.getByRole("link",{name:/Create a free account/}).click();
  await page.getByLabel("Email",{exact:true}).fill(`library-${Date.now()}@example.test`);
  await page.getByLabel("Password",{exact:true}).fill("acceptance-password");
  await page.getByRole("button",{name:"Create account",exact:true}).last().click();
  await expect(page.getByRole("heading",{name:"Plan and usage"})).toBeVisible();
  await expect(page.getByRole("meter",{name:"AI token budget used"}).first()).toBeVisible();
  await page.goto("/projects");
  await expect(page.getByText("Library source case").first()).toBeVisible();
  await page.getByLabel("Search the design library").fill("iphone 17 pro case");
  await page.getByRole("button",{name:"Search library",exact:true}).click();
  await page.getByTestId("library-results").getByRole("button",{name:/Use iPhone 17 Pro case/}).first().click();
  await expect(page.getByRole("button",{name:/iPhone 17 Pro case/}).first()).toBeVisible({timeout:60000});
  await expect(page.getByTestId("verification-summary")).toContainText(/Verification tests: (\d+) of \1 passed/);
});

test("Library · compare two products, use one, add a module in Manual mode and check it",async({page})=>{
  test.setTimeout(200000);
  await page.goto("/projects");
  await page.getByLabel("Search the design library").fill("shelf bracket");
  await page.getByRole("button",{name:"Search library",exact:true}).click();
  const results=page.getByTestId("library-results");
  await expect(results).toContainText("shelf bracket");
  const picks=results.getByRole("checkbox",{name:/Compare/});
  await picks.nth(0).check();
  await picks.nth(1).check();
  const table=page.getByTestId("library-comparison");
  await expect(table).toContainText("Overall size");
  await expect(table).toContainText("Physical tests still needed");
  await page.screenshot({path:"output/playwright/library-compare.png"});
  await table.getByRole("button",{name:"Use this design"}).first().click();
  await expect(page.getByText(/Revision saved|Checks complete/).first()).toBeVisible({timeout:90000});
  await page.getByRole("button",{name:"Manual",exact:true}).click();
  await page.getByRole("button",{name:"Add module",exact:true}).first().click();
  const picker=page.getByRole("form",{name:"Add an engineering module"});
  await picker.getByLabel("Search modules").fill("keyhole slot");
  await picker.getByRole("option",{name:/Keyhole slot/}).first().click();
  await expect(picker).toContainText("Needs a host wall");
  await picker.getByLabel("Face",{exact:true}).selectOption({label:"Front wall (−Y)"});  // The bracket's wall plate.
  await picker.getByRole("button",{name:/^Add Keyhole slot/}).click();
  // A keyhole is cut into the host, so the saved design records the module rather than a new part.
  const id=page.url().split("/projects/")[1].split(/[?#]/)[0];
  await expect.poll(async()=>(await (await page.request.get(`/api/projects/${id}`)).json())
    .revision.design.module_uses.map((use:{module_id:string})=>use.module_id).join(),{timeout:90000}).toContain("keyhole-");
  await page.getByRole("button",{name:"Verify"}).click();
  await expect(page.getByText("Checks complete")).toBeVisible({timeout:90000});
  await page.screenshot({path:"output/playwright/library-module.png"});
});

test("Test lab · animated physical tests open only from the Test button",async({page})=>{
  await create(page,"Test lab enclosure");
  await prompt(page,"IP54 enclosure for an Arduino Nano with an OLED display");
  await expect(page.getByRole("dialog",{name:"Physical test simulations"})).toHaveCount(0);
  await page.getByRole("button",{name:"Test",exact:true}).click();
  const lab=page.getByRole("dialog",{name:"Physical test simulations"});
  await expect(lab).toBeVisible();
  await expect(lab.getByRole("button",{name:/Drop test/})).toBeDisabled();
  for(const name of ["Stress test","Water test","Electrical test","Thermal test"]){
    await lab.getByRole("button",{name}).click();
    await expect(lab.getByTestId("test-lab-result")).toContainText("Computed check passed");
    await expect(lab.locator("canvas")).toBeVisible();
  }
  await lab.getByRole("button",{name:"Water test"}).click();
  await page.waitForTimeout(1500);
  await page.screenshot({path:"output/playwright/test-lab-water.png"});
  await lab.getByRole("button",{name:"Close test lab"}).click();
  await expect(lab).toHaveCount(0);
});

test("Production · generate, test, approve and release documents",async({page})=>{
  test.setTimeout(220000);
  await create(page,"Production enclosure");
  await prompt(page,"enclosure for an Arduino Nano with an OLED display");
  await page.getByRole("button",{name:"Production",exact:true}).click();
  const panel=page.getByTestId("production-panel");
  await panel.getByLabel("Package purpose").selectOption("production");
  await panel.getByLabel("Customer legal name").fill("Acme Devices LLC");
  await panel.getByLabel("Customer legal address").fill("1 Main St, Springfield");
  await panel.getByLabel("Printing supplier legal name").fill("Print Farm Inc");
  await panel.getByLabel("Printing supplier address").fill("2 Mill Rd, Springfield");
  await panel.getByLabel("Electronics supplier",{exact:true}).fill("Parts Distributor Co");
  await panel.getByLabel("Electronics supplier address").fill("3 Dock St, Springfield");
  await panel.getByLabel("Governing law").fill("State of Delaware, USA");
  await panel.getByRole("button",{name:"Generate production documents"}).click();
  await expect(panel.getByTestId("production-tests")).toBeVisible({timeout:120000});
  // Component prices are not in the catalog: the BOM test fails until the buyer enters them.
  await expect(panel.getByText(/B7/).first()).toBeVisible();
  for(const field of await panel.getByLabel(/unit price/).all()) await field.fill("1.25");
  await panel.getByRole("button",{name:"Regenerate documents"}).click();
  await expect(panel.getByText(/0 failed/)).toBeVisible({timeout:120000});
  // Computed evidence alone earns at most moderate confidence: physical tests and approval are pending.
  const confidence=panel.getByTestId("release-confidence");
  await expect(confidence).toContainText("Confidence: Moderate");
  await expect(confidence).toContainText("Physical test evidence");
  await panel.getByText(/Physical test results/).click();
  await panel.getByLabel("Tester").fill("QA Lab");
  for(const select of await panel.getByLabel(/ result$/).all()) await select.selectOption("PASS");
  await panel.getByRole("button",{name:"Record results"}).click();
  await expect(panel.getByText(/Physical test results \((\d+)\/\1\)/)).toBeVisible({timeout:120000});
  await panel.getByLabel("Approver").fill("Jordan Lee");
  await panel.getByRole("button",{name:/Approve for production/}).click();
  await expect(panel.locator(".release-status")).toHaveText("released",{timeout:120000});
  await expect(panel.getByTestId("release-confidence")).toContainText("Confidence: High");
  await panel.getByLabel("Customer signer").first().fill("Alex Taylor");
  await panel.getByLabel("Supplier signer").first().fill("Sam Ortiz");
  await panel.getByRole("button",{name:"Record both signatures"}).first().click();
  await expect(panel.getByRole("link",{name:"Download supplier package"})).toBeVisible();
  await page.screenshot({path:"output/playwright/production-release.png"});
});

test("Production · hand off first articles under the customer's NDA",async({page})=>{
  await create(page,"Manufacturer handoff");
  await prompt(page,"Build a desktop phone stand");
  await page.getByRole("button",{name:"Production",exact:true}).click();
  const panel=page.getByTestId("production-panel");
  await expect(panel.getByLabel("Package purpose")).toHaveValue("first_article");
  await expect(panel.getByLabel("Samples per part")).toHaveValue("3");
  await panel.getByLabel("Customer legal name").fill("Jamie Morgan");
  await panel.getByLabel("Customer legal address").fill("1 Main St, Springfield");
  await panel.getByLabel("Printing supplier legal name").fill("Print Farm Inc");
  await panel.getByLabel("Printing supplier address").fill("2 Mill Rd, Springfield");
  await panel.getByLabel("Governing law").fill("State of Delaware, USA");
  await panel.getByRole("button",{name:"Generate first-article package"}).click();
  const handoff=panel.getByRole("region",{name:"Manufacturer handoff"});
  await expect(handoff.getByText("Jamie Morgan and Print Farm Inc")).toBeVisible({timeout:80000});
  await expect(handoff.getByRole("link",{name:"Download first-article ZIP"})).toHaveCount(0);
  const agreement=await handoff.getByRole("link",{name:"Download NDA PDF"}).getAttribute("href");
  expect(agreement).toBeTruthy();
  expect((await page.request.get(agreement!)).headers()["content-type"]).toContain("application/pdf");
  await handoff.getByLabel("Customer signer").fill("Jamie Morgan");
  await expect(handoff.getByRole("button",{name:"Record both signatures"})).toBeDisabled();
  await handoff.getByLabel("Supplier signer").fill("Sam Ortiz");
  await handoff.getByRole("button",{name:"Record both signatures"}).click();
  const zip=handoff.getByRole("link",{name:"Download first-article ZIP"});
  await expect(zip).toBeVisible();
  const [download]=await Promise.all([page.waitForEvent("download"),zip.click()]);
  expect(download.suggestedFilename()).toMatch(/^printing-first-article-.*\.zip$/);
  await download.saveAs("output/playwright/first-article.zip");
  await page.setViewportSize({width:390,height:844});
  await expect(zip).toBeVisible();
  expect(await panel.evaluate(element=>element.scrollWidth-element.clientWidth)).toBeLessThan(2);
  await zip.scrollIntoViewIfNeeded();
  await page.screenshot({path:"output/playwright/manufacturer-handoff-mobile.png"});
});

test("Inside view · measure along the surface, cut through layers and show the wiring",async({page})=>{
  // A synthesized product also compiles its firmware, which takes minutes rather than seconds.
  test.setTimeout(720_000);
  await create(page,"Plant waterer inside view");
  await page.getByLabel("Design mode").selectOption("local");
  await page.getByRole("textbox",{name:"Message Craftors"}).fill("An automatic plant watering system that waters my plant when the soil is dry, with a display.");
  await page.getByRole("button",{name:"Send message",exact:true}).click();
  await expect(page.getByText(/Revision saved\./).last()).toBeVisible({timeout:660_000});
  const canvas=page.locator(".viewport-shell canvas");
  const caption=page.locator(".viewport-caption");
  await expect(canvas).toBeVisible();

  // Wiring: every wire is drawn in 3D and names both of its ends on hover.
  const wiring=page.getByRole("button",{name:"Show wiring"});
  await wiring.click();
  await expect(caption).toContainText(/\d+ wires/);
  const wires=Number((await caption.textContent())!.match(/(\d+) wires/)![1]);
  expect(wires).toBeGreaterThan(5);
  await page.screenshot({path:"output/playwright/inside-wiring.png"});
  await wiring.click();
  await expect(caption).not.toContainText(/wires/);

  // Layers: each axis cuts the model and lists the parts at the cut.
  await page.getByRole("button",{name:"Layer view"}).click();
  const panel=page.getByRole("group",{name:"Layer view"});
  const slider=panel.getByRole("slider",{name:"Cut position"});
  const value=page.getByTestId("layer-value"), contents=page.getByTestId("layer-contents");
  for(const axis of ["Height","Width","Depth"]){
    await panel.getByRole("button",{name:axis,exact:true}).click();
    await expect(panel.getByRole("button",{name:axis,exact:true})).toHaveAttribute("aria-pressed","true");
    await slider.fill("0");
    await expect(value).toHaveText("0.00 mm");
    // Parts can stand apart (a pump outside the enclosure), so a cut may fall in a gap; some cut must meet parts.
    let met=false;
    for(const fraction of ["0.5","0.35","0.65","0.2","0.8"]){
      await slider.fill(fraction);
      await expect(value).not.toHaveText("0.00 mm");
      if(!/Nothing/.test((await contents.textContent())||"")){met=true;break;}
    }
    expect(met).toBe(true);
    await expect(contents).toContainText(/At this cut\S/);
  }
  await panel.getByRole("button",{name:"Height",exact:true}).click();
  await slider.fill("0.3");
  await panel.getByLabel("See-through housing").check();
  await page.screenshot({path:"output/playwright/inside-layers.png"});
  await panel.getByLabel("Keep the other side").check();
  await expect(panel.getByLabel("Keep the other side")).toBeChecked();
  await page.getByRole("button",{name:"Layer view"}).click();
  await expect(panel).toBeHidden();

  // Measuring: select a part first (clicks must still reach the model), then place points on the model.
  // Isolating the shell leaves it alone in view, so every point lands on one part.
  await page.getByRole("button",{name:"Enclosure shell",exact:true}).click();
  await page.getByRole("button",{name:"Isolate selection"}).click();
  await page.getByRole("button",{name:"Measure along the surface"}).click();
  await expect(caption).toContainText("Click a point on the model");
  const box=(await canvas.boundingBox())!;
  const readout=page.getByTestId("measure-readout");
  const place=async(x:number,y:number)=>page.mouse.click(box.x+box.width*x,box.y+box.height*y);
  // Points on empty background place nothing, so walk a grid until two land on the model.
  const grid=[.5,.42,.58,.34,.66].flatMap(y=>[.5,.42,.58,.34,.66,.26,.74].map(x=>[x,y]));
  for(const [x,y] of grid){
    await place(x,y);
    await page.waitForTimeout(150);
    if(/2 points/.test((await readout.textContent())||""))break;
  }
  await expect(readout).toContainText("2 points");
  await expect(readout).not.toContainText("not on one surface");
  const [surface,straight]=((await readout.textContent())!.match(/Along surface ([\d.]+) mm · straight ([\d.]+) mm/)||[]).slice(1).map(Number);
  expect(straight).toBeGreaterThan(0);
  expect(surface).toBeGreaterThanOrEqual(straight-.01);
  await page.screenshot({path:"output/playwright/inside-measure.png"});
  await page.keyboard.press("Backspace");
  await expect(readout).toContainText("Click the next point");
  await page.keyboard.press("Escape");
  await expect(readout).toBeHidden();

  // Circuit board: the same product carries a routed board with previews and downloads.
  await page.getByRole("button",{name:"Manual",exact:true}).click();
  await page.getByRole("button",{name:"Wiring & BOM"}).click();
  await page.getByRole("button",{name:"Circuit board"}).click();
  const preview=page.locator(".pcb-canvas img");
  const loaded=()=>preview.evaluate((image:HTMLImageElement)=>image.complete&&image.naturalWidth>0);
  await expect.poll(loaded).toBe(true);
  await expect(page.locator(".pcb-status")).toContainText(/KiCad/);
  await page.screenshot({path:"output/playwright/circuit-board.png"});
  await page.getByRole("button",{name:"Schematic",exact:true}).click();
  await expect(preview).toHaveAttribute("src",/schematic\.svg$/);
  await expect.poll(loaded).toBe(true);
  const fabrication=page.waitForEvent("download");
  await page.getByRole("link",{name:"Gerbers and drills"}).click();
  expect((await fabrication).suggestedFilename()).toBe("fabrication.zip");
  await page.setViewportSize({width:375,height:812});
  expect(await page.locator(".hardware-layout").evaluate(element=>element.scrollWidth-element.clientWidth)).toBeLessThan(2);
});

test("Undo · Ctrl+Z and Ctrl+Shift+Z step through view changes and revisions on one timeline",async({page})=>{
  test.setTimeout(180_000);
  await create(page,"Undo timeline stand");
  await prompt(page,"Create an adjustable desktop phone stand.");
  await page.getByRole("button",{name:"Manual",exact:true}).click();
  await page.getByRole("button",{name:"Stand body",exact:true}).click();
  await page.getByLabel("Width",{exact:true}).fill("100");
  await page.getByRole("button",{name:"Regenerate design"}).click();
  // The first build already shows "Revision saved"; the form is enabled again only once this edit has finished.
  await expect(page.getByRole("button",{name:"Regenerate design"})).toBeEnabled();
  await expect(page.getByText("Revision saved",{exact:true})).toBeVisible();
  await expect(page.getByLabel("Width",{exact:true})).toHaveValue("100");
  // Three view changes after the edit: open the layer view, drag the cut (one step however long), hide the part.
  await page.getByRole("button",{name:"Layer view",exact:true}).click();
  const slider=page.getByRole("slider",{name:"Cut position"});
  await slider.focus();
  for(let i=0;i<6;i++) await slider.press("ArrowRight");
  const moved=await slider.inputValue();
  expect(Number(moved)).toBeGreaterThan(0.6);
  await page.waitForTimeout(600);
  await page.getByRole("button",{name:"Hide Stand body"}).click();
  await page.keyboard.press("Control+z");
  await expect(page.getByRole("button",{name:"Hide Stand body"})).toBeVisible();
  // Focus on the slider must not block the shortcut.
  await slider.focus();
  await page.keyboard.press("Control+z");
  await expect(slider).toHaveValue("0.6");
  await page.keyboard.press("Control+z");
  await expect(page.getByRole("group",{name:"Layer view"})).toHaveCount(0);
  // Next back is the design edit itself.
  await page.keyboard.press("Control+z");
  await expect(page.getByLabel("Width",{exact:true})).toHaveValue("80");
  // Redo walks forward through the same steps, with either shortcut.
  await page.keyboard.press("Control+Shift+z");
  await expect(page.getByLabel("Width",{exact:true})).toHaveValue("100");
  await page.keyboard.press("Control+y");
  await expect(page.getByRole("group",{name:"Layer view"})).toBeVisible();
  await page.keyboard.press("Control+Shift+z");
  await expect(page.getByRole("slider",{name:"Cut position"})).toHaveValue(moved);
  await page.keyboard.press("Control+Shift+z");
  await expect(page.getByRole("button",{name:"Show Stand body"})).toBeVisible();
  await expect(page.getByRole("button",{name:"Redo",exact:true})).toBeDisabled();
  // Typing in a text field keeps the browser's own undo.
  const box=page.getByLabel("Width",{exact:true});
  await box.fill("120");
  await box.press("Control+z");
  await expect(page.getByRole("button",{name:"Show Stand body"})).toBeVisible();
  await expect(page.getByRole("button",{name:"Redo",exact:true})).toBeDisabled();
});

test("Undo steps · One interaction is one step at any speed, and quick separate actions stay separate",async({page})=>{
  test.setTimeout(180_000);
  await create(page,"Undo interaction stand");
  await prompt(page,"Create an adjustable desktop phone stand.");
  await page.getByRole("button",{name:"Layer view",exact:true}).click();
  const slider=page.getByRole("slider",{name:"Cut position"});
  const undo=()=>page.keyboard.press("Control+z");
  // Key presses on one slider with long pauses between them are one step.
  await slider.focus();
  for(let i=0;i<3;i++){await slider.press("ArrowRight");await page.waitForTimeout(700);}
  await expect(slider).toHaveValue("0.615");
  await undo();
  await expect(slider).toHaveValue("0.6");
  // A pointer drag with long pauses is one step.
  const box=(await slider.boundingBox())!;
  const drag=(fraction:number)=>page.mouse.move(box.x+box.width*fraction,box.y+box.height/2,{steps:3});
  await drag(.3);
  await page.mouse.down();
  await page.waitForTimeout(700);
  await drag(.4);
  await page.waitForTimeout(700);
  await drag(.2);
  await page.mouse.up();
  const first=await slider.inputValue();
  expect(Number(first)).toBeLessThan(.3);
  // A second drag straight after it is another step, and Ctrl+Z works right after the release.
  await drag(.7);
  await page.mouse.down();
  await drag(.8);
  await page.mouse.up();
  await undo();
  await expect(slider).toHaveValue(first);
  await undo();
  await expect(slider).toHaveValue("0.6");
  // Ctrl+Z during a drag goes back to its start; the rest of the drag is one new step.
  await drag(.3);
  await page.mouse.down();
  await drag(.4);
  await expect(slider).not.toHaveValue("0.6");
  await undo();
  await expect(slider).toHaveValue("0.6");
  await drag(.8);
  await page.waitForTimeout(700);
  await drag(.9);
  await page.mouse.up();
  expect(Number(await slider.inputValue())).toBeGreaterThan(.8);
  await undo();
  await expect(slider).toHaveValue("0.6");
  // Two clicks in quick succession, dispatched together, are two steps.
  await page.evaluate(()=>{for(const text of ["Keep the other side","See-through housing"])
    [...document.querySelectorAll("label")].find(label=>label.textContent?.includes(text))!.querySelector("input")!.click();});
  const flip=page.getByLabel("Keep the other side"), xray=page.getByLabel("See-through housing");
  await expect(flip).toBeChecked();
  await expect(xray).toBeChecked();
  await undo();
  await expect(xray).not.toBeChecked();
  await expect(flip).toBeChecked();
  await undo();
  await expect(flip).not.toBeChecked();
  await expect(page.getByRole("group",{name:"Layer view"})).toBeVisible();
  // The layer view itself is the first step.
  await undo();
  await expect(page.getByRole("group",{name:"Layer view"})).toHaveCount(0);
});

test("Verify run · Verify plays a 3D scene per check family from the real results",async({page})=>{
  test.setTimeout(240_000);
  await create(page,"Verify run stand");
  await prompt(page,"Create an adjustable desktop phone stand.");
  await page.getByRole("button",{name:"Verify",exact:true}).click();
  const run=page.getByRole("dialog",{name:"Verification run"});
  await expect(run).toBeVisible();
  // A stand verifies in about a second, so the run may already be playing; it ends on a summary.
  await expect(run.getByTestId("verify-stage")).toContainText(/Showing 1 of|Running|Compiling|Starting/,{timeout:60_000});
  await expect(run.getByTestId("verify-stage")).toContainText("Finished: 3 passed, 0 failed",{timeout:120_000});
  // Replay plays the results again, one family at a time, each ticked as its scene starts.
  await run.getByRole("button",{name:"Replay from the start"}).click();
  await expect(run.getByTestId("verify-stage")).toContainText("Showing 1 of 3: Fit and collisions");
  await expect(run.getByTestId("verify-print")).toHaveAttribute("data-status","WAIT");
  await expect(run.getByTestId("verify-scene")).toHaveAttribute("data-scene","fit");
  await expect(run.getByTestId("verify-fit")).toHaveAttribute("data-status","PASS");
  await expect(run.getByTestId("verify-fit")).toContainText("1 solid part, no overlaps");
  await expect(run.locator("canvas")).toBeVisible();
  await page.screenshot({path:"output/playwright/verify-run-fit.png"});
  // Families with no check for a stand are listed but skipped.
  await expect(run.getByTestId("verify-item")).toHaveAttribute("data-status","NONE");
  await expect(run.getByTestId("verify-fw")).toHaveAttribute("data-status","NONE");
  // Next steps to the following family; clicking a row jumps to it.
  await run.getByRole("button",{name:"Next check"}).click();
  await expect(run.getByTestId("verify-scene")).not.toHaveAttribute("data-scene","fit");
  await page.screenshot({path:"output/playwright/verify-run-next.png"});
  await run.getByTestId("verify-fit").getByRole("button").click();
  await expect(run.getByTestId("verify-scene")).toHaveAttribute("data-scene","fit");
  await page.keyboard.press("Escape");
  await expect(run).toHaveCount(0);
});
