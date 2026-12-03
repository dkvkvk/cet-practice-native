// Run with Playwright installed. Set PLAYWRIGHT_ENGINE=webkit or point PLAYWRIGHT_CHROMIUM_EXECUTABLE to an installed Chromium browser.
const assert = require("node:assert/strict");
const { createServer } = require("node:http");
const { readFile, mkdir } = require("node:fs/promises");
const { join, resolve } = require("node:path");
const { chromium, webkit } = require("playwright");

const root = resolve(__dirname, "..");
const files = {
  ".html": "text/html", ".js": "text/javascript", ".json": "application/json",
  ".css": "text/css", ".tsv": "text/plain", ".svg": "image/svg+xml",
};
const sourceRows = [
  { name: "echo", trans: ["回声"], usphone: "ˈekoʊ", ukphone: "ˈekəʊ", rawTestMarker: "never-sync-raw" },
  ...Array.from({ length: 20 }, (_, i) => ({ name: "word" + (i + 1), trans: ["模拟词条"] })),
];

function server() {
  return createServer(async (request, response) => {
    const pathname = new URL(request.url, "http://127.0.0.1").pathname;
    if (pathname !== "/" && !/^\/[a-z0-9.-]+\.(html|js|css|json|tsv|svg)$/i.test(pathname)) {
      response.writeHead(404).end();
      return;
    }
    const filename = pathname === "/" ? "index.html" : pathname.slice(1);
    try {
      const data = await readFile(filename === "words.tsv" ? join(root, "qt_desktop/assets/words.tsv") : join(root, "web", filename));
      response.writeHead(200, { "Content-Type": files[filename.slice(filename.lastIndexOf("."))] + "; charset=utf-8" }).end(data);
    } catch {
      response.writeHead(404).end();
    }
  });
}

async function checkLayout(page, selectors) {
  const layout = await page.evaluate((selectors) => {
    const width = document.documentElement.clientWidth;
    const nodes = selectors.flatMap((selector) => Array.from(document.querySelectorAll(selector)));
    const visible = nodes.map((node) => ({ node, box: node.getBoundingClientRect() }))
      .filter(({ box }) => box.width && box.height);
    const issues = visible.flatMap(({ node, box }) => {
      const name = node.id || node.textContent.trim().slice(0, 30);
      if (box.left < -1 || box.right > width + 1) return [name + " overflows horizontally"];
      if (node.closest("dialog") && (box.top < 0 || box.bottom > window.innerHeight)) return [name + " exceeds viewport"];
      if (node.matches("dialog, .vocab-sheet-list") && node.scrollWidth > node.clientWidth + 1) return [name + " scrolls horizontally"];
      if (node.tagName === "BUTTON" && box.top >= 0 && box.bottom <= window.innerHeight) {
        const hit = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
        if (!node.contains(hit) && !node.disabled) return [name + " is covered"];
      }
      return [];
    });
    return { issues, width, scrollWidth: document.documentElement.scrollWidth };
  }, selectors);
  assert.deepEqual(layout.issues, []);
  assert.ok(layout.scrollWidth <= layout.width + 1, "document scrolls horizontally: " + JSON.stringify(layout));
}

function stubSpeech() {
  const now = performance.now.bind(performance);
  window.simulatedIdle = 0;
  performance.now = () => now() + window.simulatedIdle;
  window.played = [];
  window.spoken = [];
  window.Audio = class {
    play() {
      window.played.push({ url: this.src, loop: this.loop });
      return Promise.reject(new Error("Simulated offline audio"));
    }
    pause() {}
    removeAttribute() {}
    load() {}
  };
  window.SpeechSynthesisUtterance = class { constructor(text) { this.text = text; } };
  Object.defineProperty(window, "speechSynthesis", { configurable: true, value: {
    getVoices: () => [{ lang: "en-GB", localService: true }, { lang: "en-US", localService: true }],
    speak: ({ text, lang }) => window.spoken.push({ text, lang }),
    cancel() {},
  } });
}

async function run(browser, base, viewport, useMobile = false) {
  const context = await browser.newContext({ viewport, ...(useMobile ? { isMobile: true, hasTouch: true } : {}) });
  const page = await context.newPage();
  page.setDefaultTimeout(8500);
  const errors = [];
  const mode = (name) => page.getByRole("button", { name, exact: true });
  const chooseBook = () => page.locator("#vocab-book-select").selectOption("CET4_T");
  const sheet = () => page.locator("#vocab-directory");
  const field = page.getByRole("textbox", { name: "拼写输入" });
  const checkFirstScreen = async () => {
    await page.evaluate(() => window.scrollTo(0, 0));
    const box = await field.boundingBox();
    assert.ok(box && box.y >= 0 && box.y + box.height <= viewport.height, JSON.stringify(box));
  };
  const report = page.getByRole("heading", { name: "本章结算" });
  const storedDevice = () => page.evaluate(() => localStorage.getItem("verba_folio_device_id_v1"));
  const ready = (button) => page.locator(button + ":enabled").waitFor();
  const nav = async (name) => {
    if (useMobile) await page.locator("#menu-toggle").click();
    await page.locator(".nav-item").filter({ hasText: name }).click();
  };
  const day = new Date();
  const localDate = day.getFullYear() + "-" + String(day.getMonth() + 1).padStart(2, "0") + "-" + String(day.getDate()).padStart(2, "0");
  let remote = {
    format: "verba-folio-sync-1",
    client: "desktop",
    snapshot: {
      format: "cet-lan-snapshot-1", study: null,
      vocabulary: [{ term: "echo", meaning: "回声", usphone: "ˈekoʊ", stage: 2, due: 0, updated_at: 1 }],
      vocab_study: {
        book_progress: { CET4_T: { learned: ["desktoplearned"], wrong: { echo: { desktop: { count: 1, letters: { "c>x": 1 } } } } } },
        daily_stats: { [localDate]: { desktop: { words: 1, keystrokes: 4, errors: 1, elapsed_ms: 1000 } } },
      },
    },
  };
  let fetched = 0;
  const mirrorRequests = [];
  let latestUpload = null;
  try {
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("console", (message) => { if (message.type() === "error") errors.push(message.text()); });
    await page.addInitScript(stubSpeech);
    await context.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ contentType: "text/css", body: "" }));
    await context.route("https://raw.githubusercontent.com/**", (route) => {
      fetched += 1;
      return route.fulfill({ json: sourceRows, headers: { "access-control-allow-origin": "*" } });
    });
    await context.route("https://mirror.example/**", (route) => {
      const url = new URL(route.request().url());
      mirrorRequests.push(url.pathname);
      const word = url.pathname.endsWith("only.JSON") ? "temporary mirror" : "directory mirror";
      return route.fulfill({ json: [{ name: word, trans: ["镜像测试"] }], headers: { "access-control-allow-origin": "*" } });
    });
    await context.route("https://api.github.com/**", (route) => {
      const path = new URL(route.request().url()).pathname;
      const headers = { "access-control-allow-origin": "*" };
      const file = () => ({ "verba-folio-sync.json": { content: JSON.stringify(remote) } });
      if (path === "/user") return route.fulfill({ json: { login: "mock-user" }, headers });
      if (path === "/gists") return route.fulfill({ json: [{ id: "test-gist", files: file() }], headers });
      assert.equal(path, "/gists/test-gist");
      if (route.request().method() === "PATCH") {
        latestUpload = JSON.parse(route.request().postDataJSON().files["verba-folio-sync.json"].content);
        remote = latestUpload;
      }
      return route.fulfill({ json: { id: "test-gist", files: file() }, headers });
    });

    await page.goto(base + "?page=vocab");
    await page.locator("#reveal-word-btn").waitFor();
    const device = await storedDevice();
    assert.match(device, /^[a-z0-9-]{1,32}$/);
    assert.match(await page.locator(".vocab-phones").innerText(), /əˌkɑməˈdeɪʃən/);
    assert.equal(await mode("闪卡回忆").getAttribute("aria-pressed"), "true");
    assert.equal(fetched, 0, "dictionary downloaded before opening");
    await checkLayout(page, [".vocab-add .input-control", ".vocab-modes button", "#vocab-directory-open"]);
    await mode("精选词库").click();
    await ready("#vocab-book-load");
    assert.equal(await sheet().locator("option").count(), 12);
    assert.equal(fetched, 0, "opening directory eagerly fetched a dictionary");
    await checkLayout(page, ["#vocab-directory", "#vocab-book-select", ".vocab-directory-actions button"]);
    await chooseBook();
    await mode("打开词书").click();
    await page.getByText("本章已学 0 / 20 词").waitFor();
    assert.equal(fetched, 1);
    await page.getByText("ˈekoʊ", { exact: false }).first().waitFor();
    assert.match(await page.locator(".vocab-phones").innerText(), /ˈekəʊ/);
    await page.locator("#vocab-next").click();
    await page.getByText("本章已学 0 / 1 词").waitFor();
    await page.locator("#vocab-prev").click();
    await mode("整章收入生词本").click();
    await mode("拼写练习").click();
    await field.waitFor();
    await checkLayout(page, ["#vocab-input", ".vocab-modes button", "#vocab-chapter-input"]);
    await checkFirstScreen();
    await field.focus();
    await page.keyboard.insertText("ec");
    assert.equal(await field.inputValue(), "ec");
    assert.equal(await page.locator(".slot-typed").count(), 2);
    if (useMobile) {
      await field.evaluate((input) => input.dispatchEvent(new InputEvent("beforeinput", {
        inputType: "deleteContentBackward", bubbles: true, cancelable: true,
      })));
    } else await page.keyboard.press("Backspace");
    assert.equal(await field.inputValue(), "e");
    await field.evaluate((input) => {
      input.value = "";
      input.dispatchEvent(new InputEvent("input", { inputType: "deleteContentBackward", bubbles: true }));
    });
    assert.equal(await page.locator(".slot-typed").count(), 0);
    await field.evaluate((input) => {
      input.dispatchEvent(new CompositionEvent("compositionstart"));
      input.dispatchEvent(new CompositionEvent("compositionend", { data: "e" }));
      input.dispatchEvent(new InputEvent("beforeinput", { data: "e", inputType: "insertText", cancelable: true }));
    });
    assert.equal(await field.inputValue(), "e");
    assert.equal(await page.locator(".slot-wrong").count(), 0);
    await mode("重新开始本轮").click();
    await field.focus();
    await page.keyboard.insertText("e全");
    await page.getByText("请切换至英文输入法").waitFor();
    assert.match(await page.locator("#vocab-typing-progress").innerText(), /0 次错按/);
    await page.keyboard.type("ex");
    await page.locator(".vocab-slot.slot-wrong").waitFor();
    await page.getByText("请重新输入整词").waitFor();
    assert.equal(await page.locator(".slot-typed").count(), 0);
    await page.evaluate(() => {
      window.dispatchEvent(new Event("blur"));
      window.simulatedIdle += 600000;
      window.dispatchEvent(new Event("focus"));
      Object.defineProperty(document, "hidden", { configurable: true, value: true });
      document.dispatchEvent(new Event("visibilitychange"));
      window.simulatedIdle += 600000;
      delete document.hidden;
      document.dispatchEvent(new Event("visibilitychange"));
    });
    const feedback = await field.evaluate((input) => {
      input.dispatchEvent(new CompositionEvent("compositionstart"));
      input.dispatchEvent(new CompositionEvent("compositionend", { data: "echo" }));
      return document.querySelector("#vocab-feedback").textContent;
    });
    assert.equal(feedback, "拼写正确");
    await page.getByText("本轮 1 / 20 · 1 次错按").waitFor();
    for (let remaining = 19; remaining > 0; remaining -= 1) await mode("跳过").click();
    await report.waitFor();
    assert.match(await page.locator(".vocab-report-metrics").innerText(), /83%/);
    assert.match(await page.locator(".vocab-report-metrics").innerText(), /0 分/);
    assert.match(await page.locator(".vocab-errors").innerText(), /echo[\s\S]*c → x ×1/);
    await checkLayout(page, [".vocab-report-metrics", "#vocab-retry", "#vocab-dictate"]);
    await mode("仅用本章错词重练").click();
    await page.getByText("本轮 0 / 1 · 0 次错按").waitFor();
    await page.keyboard.type("echo");
    await report.waitFor();
    await mode("整章进入默写模式").click();
    await page.getByText("本轮 0 / 20 · 0 次错按").waitFor();
    const slots = () => page.locator(".vocab-slot").allTextContents();
    assert.deepEqual(await slots(), ["_", "_", "_", "_"]);
    assert.equal(await page.locator("#vocab-typing-phones").isVisible(), false);
    if (useMobile) {
      await page.locator("#vocab-peek-button").tap();
      assert.deepEqual(await slots(), ["_", "_", "_", "_"]);
    }
    await page.locator("#vocab-options summary").click();
    await page.getByRole("checkbox", { name: "全隐藏默写时显示美英音标" }).check();
    await page.locator("#vocab-sound-style").selectOption("soft");
    await page.locator("#vocab-sound-volume").fill("35");
    await page.locator("#vocab-sound-volume").press("Tab");
    assert.equal(await page.locator("#vocab-typing-phones").isVisible(), true);
    await page.locator("#vocab-options summary").click();
    await checkFirstScreen();
    await mode("本轮词表").click();
    const wordList = page.locator("#vocab-wordlist");
    assert.equal(await wordList.locator("li strong").first().textContent(), "••••••");
    await checkLayout(page, ["#vocab-wordlist", "#vocab-wordlist .vocab-sheet-list", "[data-wl-jump='1']"]);
    await wordList.locator("[data-wl-jump='1']").click();
    await page.getByText("本轮 1 / 20 · 0 次错按").waitFor();
    await mode("本轮词表").click();
    await wordList.locator("[data-wl-jump='0']").click();
    await checkFirstScreen();
    await page.locator("#vocab-mask").selectOption("hideVowel");
    assert.deepEqual(await slots(), ["_", "c", "h", "_"]);
    await page.locator("#vocab-mask").selectOption("hideConsonant");
    assert.deepEqual(await slots(), ["e", "_", "_", "o"]);
    await page.locator("#vocab-mask").selectOption("randomHide");
    assert.equal((await slots()).filter((letter) => letter === "_").length, 2);
    await field.focus();
    await page.keyboard.down("Tab");
    assert.deepEqual(await slots(), ["e", "c", "h", "o"]);
    await page.keyboard.up("Tab");
    assert.equal((await slots()).filter((letter) => letter === "_").length, 2);
    await page.keyboard.press("Control+v");
    assert.equal(await mode("拼写练习").getAttribute("aria-pressed"), "true");
    await page.keyboard.press("Control+v");
    assert.equal(await mode("默写模式").getAttribute("aria-pressed"), "true");
    await page.locator("#vocab-accent").selectOption("uk");
    await field.focus();
    await page.keyboard.press("Control+j");
    await page.waitForFunction(() => window.spoken.length === 1);
    assert.deepEqual(await page.evaluate(() => window.spoken[0]), { text: "echo", lang: "en-GB" });
    assert.equal(new URL(await page.evaluate(() => window.played[0].url)).searchParams.get("type"), "1");
    await page.locator("#vocab-peek-button").scrollIntoViewIfNeeded();
    await checkLayout(page, ["#vocab-speak", "#vocab-peek-button", "#vocab-collect", "#vocab-skip", "#ask-word-ai"]);
    assert.equal(await page.locator("#toast").isVisible(), false, "toast covers exercise controls");
    if (process.env.VERBA_BROWSER_SCREENSHOTS) {
      await mkdir(process.env.VERBA_BROWSER_SCREENSHOTS, { recursive: true });
      await page.screenshot({ path: join(process.env.VERBA_BROWSER_SCREENSHOTS, viewport.width + ".png"), fullPage: true });
    }
    await mode("精选词库").click();
    await ready("#vocab-book-load");
    await page.evaluate(() => Object.defineProperty(crypto, "subtle", { value: undefined, configurable: true }));
    await page.locator("#vocab-local-file").setInputFiles({
      name: "本地测试.json", mimeType: "application/json",
      buffer: Buffer.from("\ufeff" + JSON.stringify([{ name: "local echo", trans: ["本地"] }])),
    });
    await page.getByText("本地测试", { exact: true }).waitFor();
    assert.equal(fetched, 1);
    await nav("学情析微");
    await page.getByRole("heading", { name: "词汇拼写" }).waitFor();
    assert.equal(await page.locator(".spelling-heatmap li").count(), 14);
    await mode("近 30 天").click();
    assert.equal(await page.locator(".spelling-heatmap li").count(), 30);
    assert.match(await page.locator(".spelling-mistakes").innerText(), /C\s+1 次/);
    await checkLayout(page, [".spelling-heatmap li", "[data-spelling-days]"]);
    assert.match(await page.locator("#page-root").innerText(), /拼对 2 词/);
    await nav("云端互通");
    await page.locator("#cloud-token").fill("isolated-mock-token");
    await page.locator("#cloud-sync-btn").click();
    await page.getByText("双向互通完成", { exact: false }).first().waitFor();
    assert.equal(latestUpload.format, "verba-folio-sync-1");
    assert.ok(!JSON.stringify(latestUpload).includes("never-sync-raw"));
    const progress = latestUpload.snapshot.vocab_study.book_progress;
    assert.equal(latestUpload.snapshot.vocab_study.settings.dictation_show_phonetics.value, true);
    assert.equal(latestUpload.snapshot.vocab_study.settings.key_sound_style.value, "soft");
    assert.equal(latestUpload.snapshot.vocab_study.settings.key_sound_volume.value, 35);
    const today = Object.values(latestUpload.snapshot.vocab_study.daily_stats[localDate]);
    assert.ok(today.reduce((ms, record) => ms + (record.elapsed_ms || 0), 0) < 20000);
    assert.ok(progress.CET4_T.learned.includes("desktoplearned"));
    assert.equal(Object.values(progress.CET4_T.wrong.echo).reduce((sum, row) => sum + row.count, 0), 2);
    assert.ok(Object.keys(progress).some((key) => key.startsWith("local-")));
    const saved = await page.evaluate(() => localStorage.getItem("verba_folio_web_state_v1"));
    assert.ok(!saved.includes("never-sync-raw"));
    await page.goto(base + "?page=vocab");
    await page.getByText("本地测试", { exact: true }).waitFor();
    assert.equal(await storedDevice(), device);
    await mode("精选词库").click();
    await ready("#vocab-book-load");
    await chooseBook();
    await page.getByText("本机可用", { exact: false }).waitFor();
    await mode("打开词书").click();
    await page.getByText("本章已学 1 / 20 词").waitFor();
    await page.locator("#vocab-next").click();
    await page.getByText("本章已学 0 / 1 词").waitFor();
    await page.reload();
    await page.getByText("本章已学 0 / 1 词").waitFor();
    assert.equal(await page.locator("#vocab-chapter-input").inputValue(), "2");
    assert.equal(fetched, 1, "opening after reload did not reuse the IndexedDB cache");
    await page.locator("#vocab-prev").click();
    await mode("练本章错词").click();
    await page.getByText("本轮 0 / 1 · 0 次错按").waitFor();

    await mode("返回生词本").click();
    await mode("生词本管理").click();
    const search = page.getByRole("searchbox", { name: "搜索生词本" });
    await search.fill("回声");
    const result = page.locator("#vocab-library-results li").filter({ hasText: "echo" });
    await result.waitFor();
    assert.match(await result.innerText(), /错 \d+ 次 · 下次复习/);
    await checkLayout(page, ["#vocab-library-search", "#vocab-edit-term", "#vocab-edit-meaning", "#vocab-library-import"]);
    await result.getByRole("button", { name: "编辑" }).click();
    await page.locator("#vocab-edit-term").fill("echo revised");
    await page.locator("#vocab-edit-meaning").fill("新释义");
    await mode("保存修改").click();
    await search.fill("新释义");
    await result.waitFor();
    assert.match(await result.innerText(), /echo revised/);
    await page.locator("#vocab-edit-term").fill("personal custom");
    await mode("新增词条").click();
    await search.fill("personal custom");
    await page.locator("#vocab-library-results li").filter({ hasText: "personal custom" }).waitFor();
    await page.locator("#vocab-library-file").setInputFiles({ name: "qa.csv", mimeType: "text/csv",
      buffer: Buffer.from('batch,"导入,释义"\n') });
    await page.getByText("新增 1 个词", { exact: false }).waitFor();
    await search.fill("导入,释义");
    await page.locator("#vocab-library-results li").filter({ hasText: "batch" }).waitFor();
    const download = page.waitForEvent("download");
    await mode("导出 TSV").click();
    const stream = await (await download).createReadStream();
    const chunks = [];
    for await (const chunk of stream) chunks.push(chunk);
    assert.match(Buffer.concat(chunks).toString("utf8"), /batch\t导入,释义/);
    await search.fill("echo revised");
    page.once("dialog", (dialog) => dialog.accept());
    await result.getByRole("button", { name: "删除" }).click();
    await page.getByText("没有匹配的词条。", { exact: true }).waitFor();
    await mode("返回练习").click();
    await field.waitFor();
    for (let remaining = 20; remaining > 0; remaining -= 1) await mode("跳过").click();
    await mode("继续下一轮").click();
    await page.getByText("本轮 0 / 20 · 0 次错按").waitFor();

    await mode("精选词库").click();
    await ready("#vocab-book-load");
    await page.locator("#vocab-book-select").selectOption("CET6_T");
    await sheet().locator("summary").click();
    await page.locator("#vocab-mirror").fill("https://mirror.example/books");
    await mode("保存镜像地址").click();
    await page.locator("#vocab-mirror").fill("https://mirror.example/only.JSON?v=2");
    await mode("保存镜像地址").click();
    assert.equal(await page.evaluate(() => localStorage.getItem("verba-folio-dictionary-mirror")), "https://mirror.example/books");
    await mode("打开词书").click();
    await page.getByRole("button", { name: "返回生词本", exact: true }).waitFor();
    await mode("闪卡回忆").click();
    await page.getByText("temporary mirror", { exact: true }).waitFor();
    await mode("精选词库").click();
    await ready("#vocab-book-load");
    await page.locator("#vocab-book-select").selectOption("KaoYan_3_T");
    assert.equal(await page.locator("#vocab-mirror").inputValue(), "https://mirror.example/books");
    await mode("打开词书").click();
    await page.getByText("directory mirror", { exact: true }).waitFor();
    assert.deepEqual(mirrorRequests, ["/only.JSON", "/books/KaoYan_3_T.json"]);
    await page.evaluate(() => {
      const key = "verba_folio_web_state_v1";
      const saved = JSON.parse(localStorage.getItem(key));
      saved.snapshot.vocab_study.settings.active_book.value = "uncached-book";
      localStorage.setItem(key, JSON.stringify(saved));
    });
    await page.reload();
    await page.getByText("上次使用的词书在本机尚未缓存，已打开生词本。").waitFor();
    assert.equal(fetched, 1);
    await mode("生词本管理").click();
    await mode("错词集中营").click();
    const errorBook = page.locator("#vocab-errorbook");
    const echo = errorBook.locator("li").filter({ has: page.getByText("echo", { exact: true }) });
    await checkLayout(page, ["#vocab-errorbook", "#vocab-errorbook .vocab-sheet-list", "#vocab-errorbook-start", "[data-eb-toggle='0']"]);
    await echo.getByRole("button", { name: "移出 echo", exact: true }).click();
    await echo.getByText("已攻克", { exact: true }).waitFor();
    await echo.getByRole("button", { name: "恢复 echo", exact: true }).click();
    await mode("开始专练错词").click();
    await checkFirstScreen();
    await field.focus();
    await page.keyboard.type("echo");
    await page.waitForFunction(() => document.querySelector("#vocab-typing-progress").textContent.includes("连续无错 1/2") &&
      document.querySelector("#vocab-input").value === "");
    await page.keyboard.type("echo");
    await page.waitForFunction(() => JSON.parse(localStorage.getItem("verba_folio_web_state_v1")).snapshot.vocab_study.cleared.echo.value);
    await mode("错词集中营").click();
    await echo.getByText("已攻克", { exact: true }).waitFor();
    assert.deepEqual(errors, [], "browser reported console/page errors");
    console.log(viewport.width + "×" + viewport.height + ": layout, word list, error practice, offline restore, spelling and cloud sync passed");
  } finally {
    await context.close();
  }
}

async function main() {
  const site = server();
  let browser;
  try {
    await new Promise((ready, fail) => { site.once("error", fail); site.listen(0, "127.0.0.1", ready); });
    const engine = process.env.PLAYWRIGHT_ENGINE === "webkit" ? webkit : chromium;
    browser = await engine.launch({ headless: true,
      executablePath: engine === chromium ? process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined : undefined });
    const base = "http://127.0.0.1:" + site.address().port + "/";
    await run(browser, base, { width: 1366, height: 850 });
    await run(browser, base, { width: 360, height: 780 }, true);
    await run(browser, base, { width: 375, height: 780 }, true);
  } finally {
    if (browser) await browser.close();
    if (site.listening) await new Promise((resolve) => site.close(resolve));
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
