// Run with Playwright installed. Optionally set PLAYWRIGHT_CHROMIUM_EXECUTABLE to an installed browser.
const assert = require("node:assert/strict");
const { createServer } = require("node:http");
const { readFile, mkdir } = require("node:fs/promises");
const { join, resolve } = require("node:path");
const { chromium } = require("playwright");

const root = resolve(__dirname, "..");
const files = {
  ".html": "text/html", ".js": "text/javascript", ".json": "application/json",
  ".css": "text/css", ".tsv": "text/plain",
};
const sourceRows = [
  { name: "echo", trans: ["回声"], usphone: "ˈekoʊ", ukphone: "ˈekəʊ", rawTestMarker: "never-sync-raw" },
  ...Array.from({ length: 20 }, (_, i) => ({ name: "word" + (i + 1), trans: ["模拟词条"] })),
];

function server() {
  return createServer(async (request, response) => {
    const pathname = new URL(request.url, "http://127.0.0.1").pathname;
    if (pathname !== "/" && !/^\/[a-z0-9.-]+\.(html|js|css|json|tsv)$/i.test(pathname)) {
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

async function run(browser, base, useMobile) {
  const viewport = useMobile ? { width: 360, height: 780 } : { width: 1366, height: 850 };
  const context = await browser.newContext({ viewport, ...(useMobile ? { isMobile: true, hasTouch: true } : {}) });
  const page = await context.newPage();
  page.setDefaultTimeout(8500);
  const errors = [];
  const mode = (name) => page.getByRole("button", { name, exact: true });
  const chooseBook = () => page.locator("#vocab-book-select").selectOption("CET4_T");
  const sheet = () => page.locator("#vocab-directory");
  const field = page.getByRole("textbox", { name: "拼写输入" });
  const report = page.getByRole("heading", { name: "本章结算" });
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
    await field.focus();
    await page.keyboard.insertText("全");
    await page.getByText("请切换至英文输入法").waitFor();
    assert.match(await page.locator("#vocab-typing-progress").innerText(), /0 次错按/);
    await page.keyboard.type("ex");
    await page.locator(".vocab-slot.slot-wrong").waitFor();
    await page.getByText("请重新输入整词").waitFor();
    assert.equal(await page.locator(".slot-typed").count(), 0);
    await page.keyboard.type("echo");
    await page.getByText("拼写正确", { exact: true }).waitFor();
    await page.getByText("本轮 1 / 20 · 1 次错按").waitFor();
    for (let remaining = 19; remaining > 0; remaining -= 1) await mode("跳过").click();
    await report.waitFor();
    assert.match(await page.locator(".vocab-report-metrics").innerText(), /83%/);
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
    await page.locator("#vocab-mask").selectOption("hideVowel");
    assert.deepEqual(await slots(), ["_", "c", "h", "_"]);
    await page.locator("#vocab-mask").selectOption("hideConsonant");
    assert.deepEqual(await slots(), ["e", "_", "_", "o"]);
    await page.locator("#vocab-mask").selectOption("randomHide");
    assert.equal((await slots()).filter((letter) => letter === "_").length, 2);
    await field.focus();
    await page.keyboard.down("Tab");
    await page.locator("#vocab-peek-original").waitFor();
    assert.equal(await page.locator("#vocab-peek-original").innerText(), "echo");
    await page.keyboard.up("Tab");
    await page.locator("#vocab-peek-original").waitFor({ state: "hidden" });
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
      await page.screenshot({ path: join(process.env.VERBA_BROWSER_SCREENSHOTS, useMobile ? "mobile.png" : "desktop.png"), fullPage: true });
    }
    await mode("精选词库").click();
    await ready("#vocab-book-load");
    await page.locator("#vocab-local-file").setInputFiles({
      name: "本地测试.json", mimeType: "application/json",
      buffer: Buffer.from("\ufeff" + JSON.stringify([{ name: "local echo", trans: ["本地"] }])),
    });
    await page.getByText("本地测试", { exact: true }).waitFor();
    assert.equal(fetched, 1);
    await nav("学情析微");
    await page.getByText("近 7 天词汇拼写").waitFor();
    assert.match(await page.locator("#page-root").innerText(), /拼对 2 词/);
    await nav("云端互通");
    await page.locator("#cloud-token").fill("isolated-mock-token");
    await page.locator("#cloud-sync-btn").click();
    await page.getByText("双向互通完成", { exact: false }).first().waitFor();
    assert.equal(latestUpload.format, "verba-folio-sync-1");
    assert.ok(!JSON.stringify(latestUpload).includes("never-sync-raw"));
    const progress = latestUpload.snapshot.vocab_study.book_progress;
    assert.ok(progress.CET4_T.learned.includes("desktoplearned"));
    assert.equal(Object.values(progress.CET4_T.wrong.echo).reduce((sum, row) => sum + row.count, 0), 2);
    assert.ok(Object.keys(progress).some((key) => key.startsWith("local-")));
    const saved = await page.evaluate(() => localStorage.getItem("verba_folio_web_state_v1"));
    assert.ok(!saved.includes("never-sync-raw"));
    await page.goto(base + "?page=vocab");
    await mode("精选词库").click();
    await ready("#vocab-book-load");
    await chooseBook();
    await page.getByText("本机可用", { exact: false }).waitFor();
    await mode("打开词书").click();
    await page.getByText("本章已学 1 / 20 词").waitFor();
    assert.equal(fetched, 1, "opening after reload did not reuse the IndexedDB cache");
    await mode("练本章错词").click();
    await page.getByText("本轮 0 / 1 · 0 次错按").waitFor();
    assert.deepEqual(errors, [], "browser reported console/page errors");
    console.log((useMobile ? "Mobile 360×780" : "Desktop 1366×850") + ": layout, IndexedDB, IME, masks, audio fallback, stats and mocked cloud sync passed");
  } finally {
    await context.close();
  }
}

async function main() {
  const site = server();
  let browser;
  try {
    await new Promise((ready, fail) => { site.once("error", fail); site.listen(0, "127.0.0.1", ready); });
    browser = await chromium.launch({ headless: true, executablePath: process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined });
    const base = "http://127.0.0.1:" + site.address().port + "/";
    await run(browser, base, false);
    await run(browser, base, true);
  } finally {
    if (browser) await browser.close();
    if (site.listening) await new Promise((resolve) => site.close(resolve));
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
