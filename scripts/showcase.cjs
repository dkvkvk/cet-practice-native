// Run after generating single papers. Intercept only static requests in a clean context.
const { chromium } = require("playwright");
const path = require("node:path");
const fs = require("node:fs");
const assert = require("node:assert/strict");
const essay = "A student who finishes a laboratory class at nine often has a simple problem: where can she find a quiet desk and a warm meal?\n\nI propose that our university turn the unused dining room beside the library into an evening study space. It already has tables, lighting and a nearby kitchen. With a small budget, the university could add power outlets and offer a simple supper until ten.\n\nOne practical step would be to run a four-week trial before the final examinations. Student volunteers could record attendance and collect suggestions.";
(async()=>{
  const browser = await chromium.launch({executablePath:process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE});
  try {
    const page = await browser.newPage({viewport:{width:1440,height:900},colorScheme:"light",serviceWorkers:"block"});
    const errors=[];
    page.on("pageerror",e=>errors.push(e.message));
    page.setDefaultTimeout(9000);
    await page.route("**/*",route=>{
      const url=new URL(route.request().url());
      if(url.host!=="localhost")return route.abort();
      if(url.pathname==="/assets-config.js")return route.fulfill({contentType:"text/javascript",body:"window.VerbaAssetsConfig = {papers:true,listening:''};"});
      const base=url.pathname.startsWith("/content/")?process.env.VERBA_FIXTURES||"web":"web";
      const file=path.resolve(base,"."+(url.pathname==="/"?"/index.html":url.pathname));
      if(!file.startsWith(path.resolve(base)+path.sep)||!fs.existsSync(file))return route.fulfill({status:404});
      return route.fulfill({path:file});
    });
    await page.addInitScript(()=>{
      const key="verba_folio_web_state_v1";
      // Disposable local activity for a legible analytics preview. No signed-in profile.
      const now=Math.floor(Date.now()/1000);
      const vocabulary="outline draft library schedule proposal essay contrast revise clinic campus student volunteer reading course art history access plan culture transport argument club chapter life class lab book progress material service".split(" ").map((term,i)=>({
        term,meaning:"",stage:i%7,reviewed_at:i%7?now-86400:0,due:now+(i*i%7)*86400,updated_at:now
      }));
      const attempts=Array.from({length:25},(_,i)=>({uid:"preview-"+i,chosen:"A",answer:i%5?"A":"B",is_correct:i%5?1:0,submitted_at:now-i}));
      if(!localStorage.getItem(key))localStorage.setItem(key,JSON.stringify({onboardingVersion:99,preset:"oxford",exam:"cet4",snapshot:{vocabulary},webRecords:{attempts}}));
    });
    const open=async route=>page.goto("http://localhost/?page="+route);
    const shot=async name=>{
      await page.evaluate(()=>document.fonts.ready);
      await page.screenshot({path:"docs/screenshots/web-"+name+".png"});
    };
    await open("studio");
    await page.locator(".ws-list button").first().click();
    const editor=page.locator("#ws-editor");
    await editor.fill(essay);
    await editor.evaluate(el=>{el.blur();el.scrollTop=0;});
    await page.locator("#ws-bank summary").click();
    await page.evaluate(()=>window.scrollTo(0,0));
    await shot("writing-studio");
    await page.locator("#ws-version").click();
    await editor.evaluate(el=>el.setSelectionRange(0,0));
    await page.locator("#ws-phrases button").first().click();
    assert.ok((await editor.inputValue()).startsWith("In recent years, "));
    await page.locator("#ws-version").click();
    await page.locator("#ws-finish").click();
    for(const [i,n] of ["3","2","2","3","2"].entries())await page.locator(".ws-score").nth(i).selectOption(n);
    await page.locator("#ws-rate").click();
    assert.match(await page.locator("#ws-history").textContent(),/12/);
    assert.ok(await page.locator("#ws-diff ins").count());
    await page.reload();
    await page.locator(".ws-list button").first().click();
    assert.equal(await editor.inputValue(),"In recent years, "+essay);
    await open("analytics");
    await page.locator("#srs-forecast-title").waitFor();
    await shot("vocab-analytics");
    await open("workbench");
    await page.locator("#exam-select").selectOption("cet6");
    await page.locator("#paper-picker").selectOption("2025-12-1");
    await page.locator('[data-paper-section="cloze"]').click();
    await page.locator('#paper-question-26 [data-letter="A"]').waitFor();
    await page.evaluate(()=>window.scrollTo(0,0));
    await shot("reading-section");
    for(const [width,height,scheme] of [[390,844,"dark"],[768,1024,"light"],[1366,900,"dark"]]){
      await page.setViewportSize({width,height});
      await page.emulateMedia({colorScheme:scheme});
      await open("studio");
      await page.locator("#ws-new").click();
      await page.locator("#ws-form textarea").fill("Write about a campus library.");
      await page.locator("#ws-form button").click();
      await editor.fill("A library opens a window.");
      await page.locator("#ws-start").click();
      await page.waitForFunction(()=>document.querySelector("#ws-time").textContent==="29:59");
      await page.locator("#ws-start").click();
      await page.locator("#ws-reset").click();
      assert.equal(await page.locator("#ws-time").textContent(),"30:00");
      await page.locator("#ws-finish").click();
      assert.ok(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth));
      await page.locator("#ws-back").click();
      await page.locator(".ws-bar select").first().selectOption("kaoyan");
      await page.locator(".ws-bar select").nth(1).selectOption("writing");
      await page.locator(".ws-list button").nth(1).click();
      await page.locator(".ws img").first().click();
      await page.waitForFunction(()=>document.querySelector("dialog[open] img")?.naturalWidth>0);
      await page.keyboard.press("Escape");
    }
    assert.deepEqual(errors,[]);
  } finally {await browser.close();}
})().catch(e=>{console.error(e);process.exitCode=1;});
