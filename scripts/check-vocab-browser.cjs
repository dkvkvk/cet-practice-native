// Run with Playwright installed. Set PLAYWRIGHT_ENGINE=webkit or point PLAYWRIGHT_CHROMIUM_EXECUTABLE to an installed Chromium browser.
const assert = require("node:assert/strict");
const { createHash } = require("node:crypto");
const { createServer } = require("node:http");
const { readFile, mkdir } = require("node:fs/promises");
const { join, resolve } = require("node:path");
const { chromium, webkit } = require("playwright");

const root = resolve(__dirname, "..");
const webRoot = process.env.VERBA_WEB_ROOT ? resolve(process.env.VERBA_WEB_ROOT) : join(root, "web");
const files = {
  ".html": "text/html", ".js": "text/javascript", ".json": "application/json",
  ".css": "text/css", ".tsv": "text/plain", ".svg": "image/svg+xml", ".png": "image/png",
  ".webmanifest": "application/manifest+json",
  ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".gif": "image/gif", ".webp": "image/webp", ".m4a": "audio/mp4",
};
const sourceRows = [
  { name: "echo", trans: ["回声"], usphone: "ˈekoʊ", ukphone: "ˈekəʊ", rawTestMarker: "never-sync-raw" },
  ...Array.from({ length: 20 }, (_, i) => ({ name: "word" + (i + 1), trans: ["模拟词条"] })),
];

async function assistantFixture(request, response) {
  let buffer = "";
  for await (const chunk of request) buffer += chunk;
  const body = JSON.parse(buffer);
  const system = body.messages[0].content;
  const prompt = body.messages.at(-1).content;
  assert.equal(body.stream, true);
  response.writeHead(200, { "Content-Type": "text/event-stream; charset=utf-8", "Cache-Control": "no-cache" });
  const frame = (content) => "data: " + JSON.stringify({ choices: [{ delta: { content } }] }) + "\r\n\r\n";
  if (prompt.includes("参考答案】")) {
    assert.match(system, /干扰项逐项排雷/);
    response.write(frame("### 词汇语法\n\n第一段解释"));
    const wait = setTimeout(() => response.end(frame("不应显示的后续片段") + "data: [DONE]\n\n"), 8000);
    response.on("close", () => clearTimeout(wait));
    return;
  }
  if (prompt.includes("评分要点】")) {
    assert.match(system, /四级 15 分制/);
    assert.match(prompt, /Students shouldn't waste food/);
    response.write(frame("### 切题度\n\n符合要求。\n\n"));
    response.end(frame("### 润色版本\n\nStudents can reduce food waste.") + "data: [DONE]\n\n");
    return;
  }
  assert.match(system, /语境核心义/);
  assert.match(prompt, /An echo filled the library/);
  const markdown = "词 | 义\n--- | ---\necho | 回声\n\n```text\n<script>not HTML</script>\n```";
  const encoded = Buffer.from(frame(markdown));
  const split = encoded.indexOf(Buffer.from("回")) + 1;
  response.write(encoded.subarray(0, split));
  response.end(Buffer.concat([encoded.subarray(split), Buffer.from("data: [DONE]\n\n")]));
}

async function storageFixture(request, response, url, saved) {
  const method = request.method;
  const origin = request.headers.origin;
  const headers = { "Content-Type": "application/json", "Access-Control-Allow-Origin": origin || "*",
    "Access-Control-Allow-Methods": "GET, PUT, POST, OPTIONS, PROPFIND",
    "Access-Control-Allow-Headers": "Authorization, Content-Type, If-Match, Depth",
    "Access-Control-Expose-Headers": "ETag" };
  const json = (status, data = null) => response.writeHead(status, headers).end(data === null ? undefined : JSON.stringify(data));
  if (method === "OPTIONS") return json(204);
  const key = url.pathname;
  const gitee = key.startsWith("/mock-sync/gitee/");
  const dav = key.startsWith("/mock-sync/webdav/");
  if (dav && request.headers.authorization !== "Basic " + Buffer.from("student:dav-password").toString("base64")) return json(401);
  if (!gitee && !dav && request.headers.authorization !== "Bearer http-secret") return json(401);
  if (method === "PROPFIND") return json(207);
  if (gitee && method === "GET" && url.searchParams.get("access_token") !== "gitee-secret") return json(401);
  if (key.endsWith("/user")) return json(200, { login: "student" });
  const previous = saved.get(key);
  if (previous) headers.ETag = previous.etag;
  if (method === "GET") {
    if (!previous) return json(404);
    return gitee ? json(200, { sha: previous.etag, content: Buffer.from(JSON.stringify(previous.data)).toString("base64") })
      : json(200, previous.data);
  }
  let body = "";
  for await (const part of request) body += part;
  const value = JSON.parse(body);
  if (gitee) {
    if (value.branch !== "master" || value.access_token !== "gitee-secret") return json(403);
    if (previous ? method !== "PUT" || value.sha !== previous.etag : method !== "POST") return json(409);
  } else if (previous && request.headers["if-match"] !== previous.etag) {
    return json(412);
  }
  const data = gitee ? JSON.parse(Buffer.from(value.content, "base64")) : value;
  saved.set(key, { data, etag: `"r${++storageFixture.revision}"` });
  return json(204);
}
storageFixture.revision = 0;

function server() {
  const site = createServer(async (request, response) => {
    const pathname = new URL(request.url, "http://127.0.0.1").pathname;
    if (pathname === "/mock-model/v1/chat/completions" && request.method === "POST") {
      await assistantFixture(request, response).catch((error) => {
        console.error(error);
        if (!response.headersSent) response.writeHead(500);
        response.end();
      });
      return;
    }
    if (pathname.startsWith("/mock-sync/")) {
      await storageFixture(request, response, new URL(request.url, "http://127.0.0.1"), site.syncFiles).catch((error) => {
        console.error(error);
        if (!response.headersSent) response.writeHead(500);
        response.end();
      });
      return;
    }
    const topLevel = /^\/[a-z0-9.-]+\.(html|js|css|json|tsv|svg|png|webmanifest)$/i.test(pathname);
    const content = /^\/content\/(?:(?:papers|images|dicts|audio)\/)?[a-z0-9_-]+\.(json|png|jpe?g|gif|webp|m4a)$/i.test(pathname);
    if (pathname !== "/" && !topLevel && !content) {
      response.writeHead(404).end();
      return;
    }
    const filename = pathname === "/" ? "index.html" : pathname.slice(1);
    try {
      const fixture = site.listeningFixture;
      const fixtureAudio = fixture && filename.startsWith("content/audio/");
      let data = fixtureAudio ? fixture.wav : await readFile(filename === "words.tsv" && !process.env.VERBA_WEB_ROOT
        ? join(root, "qt_desktop/assets/words.tsv") : join(webRoot, filename));
      if (fixture && filename === "assets-config.js") {
        data = "window.VerbaAssetsConfig = " + JSON.stringify({ papers: false, listening: fixture.mode }) + ";";
      }
      if (fixture && filename === "listening-manifest.json") {
        const manifest = JSON.parse(data);
        manifest.defaultBase = fixture.defaultBase || "";
        for (const track of Object.values(manifest.tracks)) {
          Object.assign(track, { bytes: fixture.wav.length, sha256: fixture.sha256, duration: 6 });
        }
        data = JSON.stringify(manifest);
      }
      if (site.nextDeployment && filename === "sw.js") {
        data = data.toString().replace(/^const SHELL_REVISION = .*$/m, 'const SHELL_REVISION = "next-test-build";');
      }
      if (site.nextDeployment && filename === "index.html") {
        data = data.toString().replace("</head>", '<meta name="shell-test-build" content="next"></head>');
      }
      const mime = files[filename.slice(filename.lastIndexOf("."))];
      if (mime === "audio/mp4") {
        const audioType = fixtureAudio ? "audio/wav" : mime;
        const range = /^bytes=(\d+)-(\d*)$/.exec(request.headers.range || "");
        if (range) {
          const start = Number(range[1]), end = range[2] ? Math.min(Number(range[2]), data.length - 1) : data.length - 1;
          if (start > end) { response.writeHead(416, { "Content-Range": "bytes */" + data.length }).end(); return; }
          response.writeHead(206, { "Content-Type": audioType, "Content-Range": `bytes ${start}-${end}/${data.length}`,
            "Content-Length": end - start + 1, "Accept-Ranges": "bytes" }).end(data.subarray(start, end + 1));
          return;
        }
        response.writeHead(200, { "Content-Type": audioType, "Content-Length": data.length, "Accept-Ranges": "bytes" }).end(data);
        return;
      }
      response.writeHead(200, { "Content-Type": mime === "image/png" ? mime : mime + "; charset=utf-8" }).end(data);
    } catch {
      response.writeHead(404).end();
    }
  });
  site.syncFiles = new Map();
  return site;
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

async function navigate(page, name, useMobile) {
  if (useMobile) await page.locator("#menu-toggle").click();
  await page.locator(".nav-item").filter({ hasText: name }).click();
  if (useMobile) {
    // The new page renders before the sidebar finishes sliding out.
    await page.waitForFunction(() => document.getElementById("sidebar").getBoundingClientRect().right <= 0.5);
  }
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
  const nav = (name) => navigate(page, name, useMobile);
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
    await mode("重练本轮错词").click();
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
    const spellingCalendar = '[aria-labelledby="spelling-title"] .spelling-heatmap li';
    assert.equal(await page.locator(spellingCalendar).count(), 14);
    await mode("近 30 天").click();
    assert.equal(await page.locator(spellingCalendar).count(), 30);
    assert.match(await page.locator(".spelling-mistakes").innerText(), /C\s+1 次/);
    await checkLayout(page, [spellingCalendar, "[data-spelling-days]"]);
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
    await result.getByRole("button", { name: "删除" }).click();
    await page.locator("dialog.quick-dialog").getByRole("button", { name: "确认", exact: true }).click();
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

async function checkVersion28(browser, base, viewport, useMobile) {
  const context = await browser.newContext({ viewport, isMobile: useMobile, hasTouch: useMobile });
  const page = await context.newPage();
  page.setDefaultTimeout(8500);
  const nav = (name) => navigate(page, name, useMobile);
  try {
    await context.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ contentType: "text/css", body: "" }));
    await page.addInitScript(() => {
      const key = "verba_folio_web_state_v1";
      if (localStorage.getItem(key)) return;
      const today = new Date();
      const day = [today.getFullYear(), today.getMonth() + 1, today.getDate()]
        .map((part) => String(part).padStart(2, "0")).join("-");
      localStorage.setItem(key, JSON.stringify({
        starterVocabLoaded: true, starterPhonesVersion: 1, onboardingVersion: 999,
        snapshot: {
          vocabulary: [
            { term: "echo", meaning: "回声", contexts: [
              { paper_key: "first", uid: "q1", title: "第一套", sentence: "We heard deep ECHOES. They filled the hall." },
              { paper_key: "second", uid: "q2", title: "第二套", sentence: "An echo lingered." },
            ] },
            { term: "bell", meaning: "钟", contexts: [
              { paper_key: "second", uid: "q3", title: "第二套", sentence: "The bell rang." },
            ] },
          ],
          vocab_study: { daily_stats: { [day]: { desktop: { words: 7 } } } },
        },
      }));
    });
    await page.goto(base + "?page=vocab");
    await page.getByRole("button", { name: "生词本管理", exact: true }).click();
    await page.locator("#vocab-library-search").press("?");
    const shortcuts = page.locator("#shortcuts");
    assert.equal(await shortcuts.isVisible(), false);
    await page.locator("#vocab-library-search").fill("");
    await page.getByLabel("真题卷面").selectOption("first");
    assert.equal(await page.locator("#vocab-library-results li strong").textContent(), "echo");
    await page.getByRole("button", { name: "专练本卷生词" }).click();
    await page.getByText("本轮 0 / 1 · 0 次错按").waitFor();
    await page.getByRole("button", { name: "默写模式", exact: true }).click();
    const field = page.locator("#vocab-input");
    const cloze = page.locator("#vocab-cloze");
    await cloze.waitFor();
    assert.match(await cloze.innerText(), /________/);
    assert.doesNotMatch(await cloze.innerText(), /ECHOES/);
    await page.evaluate(() => window.scrollTo(0, 0));
    const bounds = await field.boundingBox();
    assert.ok(bounds.y >= 0 && bounds.y + bounds.height <= viewport.height, JSON.stringify(bounds));
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth), viewport.width);
    await field.focus();
    await cloze.evaluate((node) => { window.clozeSlot = node.querySelector(".vocab-cloze-slot"); });
    await page.keyboard.down("Tab");
    await cloze.locator("mark").waitFor();
    assert.match(await cloze.innerText(), /ECHOES/);
    assert.deepEqual(await field.boundingBox(), bounds);
    await page.keyboard.up("Tab");
    assert.equal(await cloze.locator("mark").isVisible(), false);
    await page.keyboard.insertText("e");
    assert.equal(await cloze.evaluate((node) => node.querySelector(".vocab-cloze-slot") === window.clozeSlot), true);
    await page.keyboard.insertText("cho");
    await cloze.locator("mark").waitFor();
    await page.getByRole("heading", { name: "本轮结算" }).waitFor();
    await page.locator("#vocab-options summary").click();
    await page.getByRole("checkbox", { name: "默写时显示真题挖空例句" }).uncheck();
    await page.locator("#vocab-daily-goal").fill("45");
    await page.locator("#vocab-daily-goal").press("Tab");
    await page.locator("#vocab-options summary").click();
    await page.getByRole("button", { name: "重新开始本轮" }).click();
    assert.equal(await cloze.isVisible(), false);
    await field.press("Escape");
    await page.keyboard.press("?");
    await shortcuts.waitFor();
    await page.keyboard.press("Escape");
    assert.equal(await shortcuts.isVisible(), false);
    if (useMobile) await page.locator("#menu-toggle").click();
    await page.getByRole("button", { name: "快捷键", exact: true }).click();
    await shortcuts.waitFor();
    await shortcuts.getByRole("button", { name: "关闭" }).click();
    await nav("今日日课");
    assert.equal(await page.locator(".daily-goal-card label").textContent(), "今日已拼 8 / 45 词 · 连续 1 天");

    await nav("研习案台");
    await checkListening(page);

    await page.waitForFunction(() => navigator.serviceWorker.controller);
    const manifest = await page.evaluate(async () => (await fetch("./manifest.webmanifest")).json());
    assert.equal(manifest.display, "standalone");
    await context.setOffline(true);
    await page.goto(base + "?page=vocab");
    await page.getByRole("heading", { name: "拾词温故" }).waitFor();
    await page.getByRole("button", { name: "默写模式", exact: true }).click();
    await page.locator("#vocab-paper").selectOption("first");
    assert.equal(await cloze.isVisible(), false);
    console.log(viewport.width + "×" + viewport.height + ": cloze, paper practice, daily goal, shortcuts, listening and offline reload passed");
  } finally {
    await context.close();
  }
}

function listeningWav() {
  const samples = 6 * 8000;
  const wav = Buffer.alloc(44 + samples * 2);
  wav.write("RIFF", 0);
  wav.writeUInt32LE(wav.length - 8, 4);
  wav.write("WAVEfmt ", 8);
  wav.writeUInt32LE(16, 16);
  wav.writeUInt16LE(1, 20);
  wav.writeUInt16LE(1, 22);
  wav.writeUInt32LE(8000, 24);
  wav.writeUInt32LE(16000, 28);
  wav.writeUInt16LE(2, 32);
  wav.writeUInt16LE(16, 34);
  wav.write("data", 36);
  wav.writeUInt32LE(samples * 2, 40);
  return wav;
}

async function checkListening(page) {
  const wav = listeningWav();
  const player = page.locator(".listening-panel audio");
  await page.locator('.listening-panel input[type="file"]').setInputFiles({ name: "listening.wav", mimeType: "audio/wav", buffer: wav });
  await page.locator("[data-seek='3']:enabled").waitFor();
  await page.getByLabel("听力播放速度").selectOption("1.25");
  assert.equal(await player.evaluate((audio) => audio.playbackRate), 1.25);
  await page.getByRole("button", { name: "快进 3 秒" }).click();
  assert.ok(Math.abs(await player.evaluate((audio) => audio.currentTime) - 3) < 0.05);
  await page.getByRole("button", { name: "快退 3 秒" }).click();
  await page.getByRole("button", { name: "设 A 点" }).click();
  await player.evaluate((audio) => { audio.currentTime = 0.6; });
  await page.getByRole("button", { name: "设 B 点" }).click();
  assert.ok(await player.evaluate((audio) => audio.currentTime) < 0.05);
  await player.evaluate((audio) => {
    audio.loopRewinds = 0;
    audio.addEventListener("seeked", () => { if (!audio.paused && audio.currentTime < 0.1) audio.loopRewinds += 1; });
    return audio.play();
  });
  await page.waitForFunction(() => document.querySelector("audio").loopRewinds > 0);
  await page.getByRole("button", { name: "清除复读" }).click();
  await page.waitForFunction(() => document.querySelector("audio").currentTime > 0.7);
}

async function checkShellUpdate(browser, base, site) {
  const context = await browser.newContext();
  const page = await context.newPage();
  page.setDefaultTimeout(8500);
  try {
    await context.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ contentType: "text/css", body: "" }));
    await page.goto(base + "?page=today");
    await page.waitForFunction(() => navigator.serviceWorker.controller);
    assert.equal(await page.locator("#update-notice").isVisible(), false);
    site.nextDeployment = true;
    await page.evaluate(async () => (await navigator.serviceWorker.getRegistration()).update());
    await page.waitForFunction(() => {
      Promise.all([caches.keys(), navigator.serviceWorker.getRegistration()]).then(([allKeys, registration]) => {
        const keys = allKeys.filter((key) => key.startsWith("verba-folio-shell:"));
        const controller = navigator.serviceWorker.controller;
        window.nextShellReady = controller?.state === "activated" && controller === registration?.active &&
          keys.length === 1 && keys[0].endsWith(":next-test-build");
      });
      return window.nextShellReady;
    });
    await page.locator("#update-notice").waitFor();
    await page.getByRole("button", { name: "稍后", exact: true }).click();
    await page.locator("#update-notice").waitFor({ state: "hidden" });
    await context.setOffline(true);
    await page.reload();
    assert.equal(await page.locator('meta[name="shell-test-build"]').getAttribute("content"), "next");
    console.log("PWA: loaded the updated shell offline and removed the previous cache");
  } finally {
    site.nextDeployment = false;
    await context.close();
  }
}

async function checkVersion29(browser, base, viewport, useMobile) {
  const context = await browser.newContext({ viewport, isMobile: useMobile, hasTouch: useMobile });
  const page = await context.newPage();
  page.setDefaultTimeout(8500);
  const nav = (name) => navigate(page, name, useMobile);
  const button = (name) => page.getByRole("button", { name, exact: true });
  const paper = {
    id: "listening-hall", title: "测试试卷", level: "cet6",
    passages: [{ title: "Hall", text: "They heard an echo. The hall was quiet." }],
    questions: [
      { stem: "What did they hear?", options: ["An echo", "A bell"], answer: "A" },
      { stem: "How was the hall?", options: ["Quiet", "Loud"], answer: "A" },
    ],
  };
  const stored = () => page.evaluate(() => JSON.parse(localStorage.getItem("verba_folio_web_state_v1")));
  const upload = (id, name, value) => page.locator(id).setInputFiles({ name, mimeType: "application/json",
    buffer: Buffer.from(JSON.stringify(value)) });
  try {
    await context.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ contentType: "text/css", body: "" }));
    await page.emulateMedia({ colorScheme: "dark" });
    await page.goto(base + "?page=workbench");
    assert.equal(await page.locator("html").getAttribute("data-theme"), "dark");
    await upload("#import-paper-input", "invalid.json", { ...paper, questions: [] });
    await page.getByText(/导入失败.*questions/).waitFor();
    await upload("#import-paper-input", "paper.json", paper);
    await page.getByText("They heard an echo. The hall was quiet.", { exact: false }).waitFor();
    assert.equal(await page.locator("#paper-picker").inputValue(), "custom-listening-hall");

    const passage = page.locator("#passage-area");
    await passage.scrollIntoViewIfNeeded();
    await passage.evaluate((element) => {
      const node = element.firstChild;
      const offset = node.data.indexOf("echo");
      const range = document.createRange();
      range.setStart(node, offset);
      range.setEnd(node, offset + 4);
      const selection = getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
      element.dispatchEvent(new MouseEvent("dblclick", { bubbles: true }));
    });
    const collector = page.locator("#workbench-collector");
    await collector.waitFor();
    await collector.getByRole("textbox", { name: "中文释义" }).fill("回声");
    await collector.getByRole("button", { name: "收入生词本" }).click();
    await collector.waitFor({ state: "hidden" });
    const echo = (await stored()).snapshot.vocabulary.find((entry) => entry.term === "echo");
    assert.equal(echo.meaning, "回声");
    assert.equal(echo.contexts[0].sentence, "They heard an echo.");
    assert.equal(echo.contexts[0].paper_key, "custom-listening-hall");

    await button("模拟计时").click();
    await page.locator("#mock-minutes").fill("1");
    await button("开始").click();
    await page.locator("#paper-question-1 .option-btn").first().click();
    await button("暂停").click();
    assert.equal(await page.locator("#paper-question-2 .option-btn").last().isDisabled(), true);
    await button("继续").click();
    await page.locator("#paper-question-2 .option-btn").last().click();
    await button("交卷").click();
    const report = page.locator("#mock-report");
    await report.waitFor();
    assert.match(await report.innerText(), /正确率 50%/);
    assert.equal(await report.getByRole("link").getAttribute("href"), "#paper-question-2");
    await button("将错题加入重练").click();
    await page.locator("[data-redo-option='A']").click();
    await page.getByText("回答正确", { exact: true }).waitFor();
    await button("标记为已掌握").click();
    assert.match(await page.locator("#page-root").innerText(), /攻克率 100%/);
    await button("返回错题拾遗").click();
    await page.locator("#mistake-kind").selectOption("wrong");
    await page.locator("#mistake-paper").selectOption("custom-listening-hall");
    await page.locator("#mistake-query").fill("hall");
    await page.locator("#mistake-pending").uncheck();
    await button("恢复").click();
    await page.getByText("待攻克", { exact: true }).waitFor();
    const [exportedMistakes] = await Promise.all([page.waitForEvent("download"), button("导出 Markdown").click()]);
    assert.match(await readFile(await exportedMistakes.path(), "utf8"), /How was the hall/);
    await checkLayout(page, [".mistake-filters input", ".mistake-filters select"]);

    const theme = page.locator(useMobile ? ".mobile-bar [data-theme-toggle]" : ".sidebar [data-theme-toggle]");
    await theme.click();
    assert.equal(await page.locator("html").getAttribute("data-theme"), "light");
    await theme.click();
    assert.equal(await page.locator("html").getAttribute("data-theme"), "dark");
    await nav("学情析微");
    await page.getByRole("heading", { name: "每日目标达成日历" }).waitFor();
    await button("目标近 30 天").click();
    assert.equal(await page.locator(".goal-calendar li").count(), 30);
    await nav("云端互通");
    await checkLayout(page, ["#cloud-mode", "#cloud-token", "#export-json-btn"]);
    const [download] = await Promise.all([page.waitForEvent("download"), page.locator("#export-json-btn").click()]);
    assert.match(download.suggestedFilename(), /^verba-folio-backup-\d{4}-\d{2}-\d{2}\.json$/);
    const backup = JSON.parse(await readFile(await download.path(), "utf8"));
    assert.equal(backup.snapshot.vocab_study.settings.theme_mode.value, "dark");
    assert.equal(backup.web_records.mastery.find((row) => row.uid.endsWith(":2")).resolved, false);
    const before = await stored();
    await upload("#import-json-input", "broken.json", { ...backup, snapshot: { vocabulary: [null] } });
    await page.locator("#cloud-status-line").filter({ hasText: /导入失败.*snapshot/ }).waitFor();
    assert.deepEqual((await stored()).snapshot, before.snapshot);
    backup.snapshot.vocabulary.push({ term: "imported", meaning: "导入", due: 0, stage: 0 });
    await upload("#import-json-input", "desktop.json", backup);
    await page.locator("#cloud-status-line").filter({ hasText: /已合并导入备份/ }).waitFor();
    assert.ok((await stored()).snapshot.vocabulary.some((row) => row.term === "imported"));
    await page.goto(base + "?page=workbench");
    assert.equal(await page.locator("#paper-picker").inputValue(), "custom-listening-hall");
    await button("删除本卷").click();
    await page.locator("dialog.quick-dialog").getByRole("button", { name: "确认", exact: true }).click();
    await page.locator('#paper-picker option[value="custom-listening-hall"]').waitFor({ state: "detached" });
    assert.ok((await stored()).snapshot.vocabulary.some((row) => row.term === "echo"));
    await checkLayout(page, ["#paper-picker", "#import-paper-btn", ".mobile-bar [data-theme-toggle]"]);
    console.log(viewport.width + "×" + viewport.height + ": selection capture, custom papers, mock review, mistake replay, theme and backups passed");
  } finally {
    await context.close();
  }
}

async function checkReadingContrast(page, selectors) {
  const ratios = await page.evaluate((selectors) => {
    const luminance = (color) => color.match(/[\d.]+/g).slice(0, 3).map((channel) => {
      const value = Number(channel) / 255;
      return value <= 0.04045 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
    }).reduce((sum, value, index) => sum + value * [0.2126, 0.7152, 0.0722][index], 0);
    return selectors.map((selector) => {
      const node = document.querySelector(selector);
      const text = luminance(getComputedStyle(node).color);
      let surface = node;
      while (getComputedStyle(surface).backgroundColor === "rgba(0, 0, 0, 0)") surface = surface.parentElement;
      const background = luminance(getComputedStyle(surface).backgroundColor);
      return (Math.max(text, background) + 0.05) / (Math.min(text, background) + 0.05);
    });
  }, selectors);
  assert.ok(ratios.every((ratio) => ratio >= 4.5), JSON.stringify(selectors.map((selector, i) => [selector, ratios[i]])));
}

async function checkVersion30Part1(browser, base, viewport, useMobile) {
  const context = await browser.newContext({ viewport, isMobile: useMobile, hasTouch: useMobile, acceptDownloads: true });
  try {
    const page = await context.newPage();
    const failures = [];
    page.on("pageerror", (error) => failures.push(error.message));
    await page.addInitScript(({ base }) => {
      const key = "verba_folio_web_state_v1";
      if (localStorage.getItem(key)) return;
      localStorage.setItem(key, JSON.stringify({
        starterVocabLoaded: true, starterPhonesVersion: 1, onboardingVersion: 999,
        ai: { baseUrl: base + "mock-model/v1", apiKey: "browser-fixture", model: "fixture",
          activeThread: "global", threads: { global: [{ role: "user", content: "旧会话" }] } },
        snapshot: { vocabulary: [{ term: "echo", meaning: "回声", usphone: "ˈekoʊ", contexts: [
          { paper_key: "cet6-2025-12-sample", uid: "cet6-2025-12-sample::reading::46", sentence: "An echo filled the library." },
        ] }] },
      }));
    }, { base });
    await page.goto(base + "?page=workbench");
    const button = (name) => page.getByRole("button", { name, exact: true });
    const click = (id) => page.locator(id).click();
    const aiPrompt = () => page.locator("#ai-prompt-input").inputValue();
    const download = async (name) => {
      const [file] = await Promise.all([page.waitForEvent("download"), button(name).click()]);
      return readFile(await file.path(), "utf8");
    };
    if (useMobile) await page.locator(".mobile-bar [data-theme-toggle]").click();
    else await page.locator(".sidebar [data-theme-toggle]").click();
    if (await page.locator("html").getAttribute("data-theme") !== "dark") {
      if (useMobile) await page.locator(".mobile-bar [data-theme-toggle]").click();
      else await page.locator(".sidebar [data-theme-toggle]").click();
    }
    assert.equal(await page.locator("html").getAttribute("data-theme"), "dark");
    const firstQuestion = page.locator(".question-box").first();
    await firstQuestion.locator('[data-letter="A"]').click();
    await firstQuestion.getByRole("button", { name: "AI 析错" }).click();
    assert.equal(await page.locator("#ai-mode-select").inputValue(), "options");
    assert.match(await aiPrompt(), /参考答案】\nB/);
    assert.match(await aiPrompt(), /我的选择】\nA/);
    assert.match(await aiPrompt(), /Public libraries/);
    await click("#send-ai-btn");
    await page.locator("#ai-live-reply").getByText("词汇语法").waitFor();
    await click("#stop-ai-btn");
    await page.locator("#chat-log").getByText("〔已停止生成〕").waitFor();
    await checkLayout(page, ["#ai-thread", "#ai-mode-select", "#chat-log", "#ai-prompt-input"]);
    assert.match(await download("导出对话"), /参考答案/);
    await page.locator("#ai-thread").selectOption("general");
    await page.locator("#chat-log").getByText("旧会话").waitFor();
    assert.equal(await page.locator("#chat-log").getByText("已停止生成", { exact: false }).count(), 0);
    await button("清空当前会话").click();
    await page.locator("dialog.quick-dialog").getByRole("button", { name: "确认", exact: true }).click();
    await page.locator("#chat-log .chat-msg").first().waitFor({ state: "detached" });

    await navigate(page, "错题拾遗", useMobile);
    await button("拆长难句").first().click();
    assert.equal(await page.locator("#ai-mode-select").inputValue(), "sentence");
    assert.match(await aiPrompt(), /参考答案】\nB/);

    await navigate(page, "拾词温故", useMobile);
    await button("AI 辨析").click();
    assert.equal(await page.locator("#ai-mode-select").inputValue(), "vocabulary");
    assert.match(await aiPrompt(), /音标】\n美 ˈekoʊ/);
    assert.match(await aiPrompt(), /真题例句】\nAn echo filled the library/);
    await click("#send-ai-btn");
    await page.locator("#chat-log table").waitFor();
    assert.equal(await page.locator("#chat-log pre code").textContent(), "<script>not HTML</script>");
    assert.equal(await page.locator("#chat-log script").count(), 0);
    await checkLayout(page, ["#chat-log", ".markdown-table", ".chat-msg pre", "#ai-prompt-input"]);
    await checkReadingContrast(page, [".chat-msg.user", ".chat-msg.assistant", ".markdown th", ".markdown pre code"]);

    await navigate(page, "研习案台", useMobile);
    await page.locator("#paper-picker").selectOption("cet4-2025-12-sample");
    await click("#workshop-toggle");
    await click("#workshop-clock");
    await page.locator("#workshop-clock").getByText("暂停", { exact: true }).waitFor();
    await click("#workshop-clock");
    assert.equal(await page.locator("#workshop-clock").textContent(), "继续");
    const editor = page.locator("#workshop-draft");
    await editor.fill("Students shouldn't waste food.");
    assert.match(await page.locator("#workshop-count").textContent(), /^4 词 · 推荐 120–180/);
    await page.locator(".workshop-rubric input").first().check();
    await click("#workshop-grade");
    await page.locator("#chat-log").getByText("润色版本", { exact: true }).waitFor();
    await page.locator("#send-ai-btn:enabled").waitFor();
    await click("#ai-workshop-back");
    await page.locator("#workshop-feedback").getByText("Students can reduce food waste.").waitFor();
    assert.ok((await page.locator(".workshop-task details:not(.writing-reference)").textContent()).includes("Food waste"));
    await page.locator(".writing-reference summary").click();
    assert.match(await page.locator(".writing-reference").innerText(), /In addition/);
    assert.equal(await page.locator("#workshop-progress").getAttribute("aria-label"), "推荐词数进度");
    await checkLayout(page, [".workshop-grid", "#workshop-draft", "#workshop-feedback", "#workshop-grade", "#workshop-export"]);
    await checkReadingContrast(page, ["#workshop-draft", "#workshop-feedback p", ".workshop-task details:not(.writing-reference)"]);
    const archive = await download("导出 Markdown");
    assert.match(archive, /\[x\] 切题并完成题目要求/);
    assert.match(archive, /Students shouldn't waste food\./);
    assert.match(archive, /参考范文 \/ 译文[\s\S]*AI 精批/);
    await page.reload();
    if (!(await editor.isVisible())) await click("#workshop-toggle");
    assert.equal(await editor.inputValue(), "Students shouldn't waste food.");
    assert.ok(await page.locator(".workshop-rubric input").first().isChecked());
    assert.match(await page.locator("#workshop-feedback").textContent(), /Students can reduce food waste/);

    await page.locator("#paper-picker").selectOption("cet6-2025-12-sample");
    await click("#workshop-toggle");
    await editor.fill("Public libraries. 公共图书馆");
    assert.match(await page.locator("#workshop-count").textContent(), /2 词 · 21 字符/);
    assert.ok(await page.getByText("译文自然流畅", { exact: true }).isVisible());
    await checkLayout(page, ["#workshop-task", ".workshop-grid", "#workshop-count", "#workshop-feedback"]);
    assert.deepEqual(failures, []);
    console.log(viewport.width + "×" + viewport.height + ": Assistant context, mock SSE, stop, dark Markdown, workshop drafts, rubric, feedback and export passed");
  } finally {
    await context.close();
  }
}

async function checkVersion30Sprint(browser, base, viewport, useMobile) {
  const context = await browser.newContext({ viewport, isMobile: useMobile, hasTouch: useMobile });
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(9000);
    const failures = [];
    page.on("pageerror", (error) => failures.push(error.message));
    await context.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ contentType: "text/css", body: "" }));
    await page.addInitScript(stubSpeech);
    await page.addInitScript(() => {
      const key = "verba_folio_web_state_v1";
      if (!localStorage.getItem(key)) localStorage.setItem(key, JSON.stringify({
        onboardingVersion: 999, starterVocabLoaded: true, starterPhonesVersion: 1,
        snapshot: {
          vocabulary: [{ term: "echo", meaning: "个人释义", stage: 3, due: Date.now() / 1000 + 86400 }],
          vocab_study: { settings: { theme_mode: { value: "light", at: 10 }, ambient_sound: { value: "rain", at: 10 } } },
        },
      }));
      window.ambientStarts = 0;
      window.ambientStopped = 0;
      class Context {
        state = "running";
        currentTime = 1;
        destination = {};
        createBuffer(_channels, frames) { const data = new Float32Array(frames); return { getChannelData: () => data }; }
        createBiquadFilter() { return { frequency: { value: 0 }, Q: { value: 0 }, connect() {}, disconnect() {} }; }
        createGain() {
          return { gain: { cancelAndHoldAtTime() {}, linearRampToValueAtTime() {}, setValueAtTime() {} }, connect() {}, disconnect() {} };
        }
        createBufferSource() { return { start() { if (this.loop) window.ambientStarts++; },
          stop() { if (this.loop) window.ambientStopped++; }, connect() {}, disconnect() {} }; }
      }
      window.AudioContext = Context;
    });
    const select = (id) => page.locator(id);
    const button = (name) => page.getByRole("button", { name, exact: true });
    const nav = (name) => navigate(page, name, useMobile);
    const input = select("#command-query");
    const open = async (query, key = "Control+k") => {
      await page.keyboard.press(key);
      await select("#commands").waitFor();
      await input.fill(query);
    };
    const run = async (query) => { await open(query); await input.press("Enter"); await select("#commands").waitFor({ state: "hidden" }); };
    const step = (i) => select('[data-step="' + i + '"]');
    await page.goto(base + "?page=today");
    assert.equal(await page.evaluate(() => ambientStarts), 0);
    const exam = await page.evaluate(() => {
      const day = new Date();
      day.setDate(day.getDate() + 5);
      return VerbaVocabStudy.localDay(day);
    });
    await select("#sprint-target").selectOption("kaoyan2");
    assert.equal(await select("[data-date-label]").innerText(), "选择年 / 月 / 日");
    await select("#sprint-date").fill(exam);
    await select("#sprint-date").press("Tab");
    assert.match(await select("#sprint-countdown").textContent(), /还有 5 天/);
    await page.reload();
    assert.equal(await select("#sprint-target").inputValue(), "kaoyan2");
    assert.equal(await select("#sprint-date").inputValue(), exam);
    assert.match(await select("[data-date-label]").innerText(), /^\d{4} 年 \d{1,2} 月 \d{1,2} 日$/);
    assert.match(await select("#sprint-countdown").textContent(), /还有 5 天/);
    assert.equal(await step(0).getAttribute("data-done"), "true");
    assert.equal(await step(1).getAttribute("data-done"), "true");
    assert.equal(await step(2).getAttribute("data-done"), "false");

    await select("#sprint-target").focus();
    await open("页面不存在", "Meta+k");
    assert.ok(await select("#command-empty").isVisible());
    await input.press("Escape");
    await select("#commands").waitFor({ state: "hidden" });
    await page.waitForFunction(() => document.activeElement.id === "sprint-target");

    await run("切换主题");
    assert.equal(await page.locator("html").getAttribute("data-theme"), "dark");
    await open("白噪音");
    await input.press("ArrowDown");
    await input.press("ArrowUp");
    await checkLayout(page, ["#commands", "#command-query", "#command-results"]);
    await input.press("Escape");
    await select("#commands").waitFor({ state: "hidden" });
    await run("林间微风");
    await page.waitForFunction(() => ambientStarts === 1);
    const ambientButton = select(useMobile ? ".mobile-bar [data-ambient]" : ".sidebar [data-ambient]");
    await ambientButton.click();
    assert.equal(await select("#ambient-preset").inputValue(), "wind");
    await select("#ambient-volume").evaluate((node) => {
      node.value = "64";
      node.dispatchEvent(new Event("input", { bubbles: true }));
    });
    assert.equal(await select("#ambient-level").textContent(), "64%");
    await checkLayout(page, ["#ambient-dialog", "#ambient-preset", "#ambient-volume"]);
    await select("#ambient-dialog").getByRole("button", { name: "关闭" }).click();
    await page.reload();
    assert.equal(await page.evaluate(() => ambientStarts), 0);
    await ambientButton.click();
    assert.equal(await select("#ambient-preset").inputValue(), "wind");
    assert.equal(await select("#ambient-volume").inputValue(), "64");
    assert.equal(await select("#ambient-toggle").textContent(), "开始播放");
    await select("#ambient-toggle").click();
    await page.waitForFunction(() => ambientStarts === 1);
    await select("#ambient-toggle").click();
    assert.equal(await page.evaluate(() => ambientStopped), 1);
    await select("#ambient-dialog").getByRole("button", { name: "关闭" }).click();

    await run("六级精读样卷");
    assert.equal(await select("#paper-picker").inputValue(), "cet6-2025-12-sample");
    await select("#workshop-toggle").click();
    await select("#workshop-draft").fill("Libraries offer readers a welcoming place to learn.");
    await button("完成练习").click();
    await nav("今日日课");
    assert.equal(await step(2).getAttribute("data-done"), "true");
    await run("echo");
    assert.equal(await select("#vocab-library-search").inputValue(), "echo");
    await page.keyboard.press("Control+k");
    await select("#commands").waitFor({ state: "hidden" });
    await select(useMobile ? ".mobile-bar [data-commands]" : ".sidebar [data-commands]").click();
    await input.fill("研习案台");
    await input.press("Enter");
    await select("#commands").waitFor({ state: "hidden" });
    const custom = { id: "offline-sprint", level: "cet6", title: "冲刺离线词卷",
      passage: "An echo filled the quiet room.", questions: [
        { q_no: 1, stem: "What was heard?", options: ["An echo", "A bell"], answer: "A" },
      ] };
    await select("#import-paper-input").setInputFiles({ name: "sprint.json", mimeType: "application/json",
      buffer: Buffer.from(JSON.stringify(custom)) });
    await page.waitForFunction(() => document.getElementById("paper-picker").value === "custom-offline-sprint");
    await select("#paper-picker").selectOption("cet6-2025-12-sample");
    await run("offline-sprint");
    assert.equal(await select("#paper-picker").inputValue(), "custom-offline-sprint");
    await select(".option-btn[data-letter='B']").click();
    await nav("今日日课");
    assert.equal(await step(1).getAttribute("data-done"), "false");
    await run("冲刺离线词卷");

    const cached = await page.evaluate(async () => (await VerbaDicts.importFile(new File([JSON.stringify([
      { name: "echo", trans: ["缓存释义"], usphone: "ˈekoʊ", ukphone: "ˈekəʊ" },
    ])], "offline-sprint.json", { type: "application/json" }))).cached);
    assert.equal(cached, true);
    await context.setOffline(true);
    const outside = [];
    page.on("request", (request) => { if (!request.url().startsWith(base)) outside.push(request.url()); });
    await select("#passage-area").scrollIntoViewIfNeeded();
    await select("#passage-area").evaluate((element) => {
      const range = document.createRange();
      const node = element.firstChild;
      const start = node.textContent.indexOf("echo");
      range.setStart(node, start);
      range.setEnd(node, start + 4);
      const selection = window.getSelection();
      selection.removeAllRanges();
      selection.addRange(range);
    });
    const collector = select("#workbench-collector");
    await collector.waitFor();
    await collector.getByText("美 /ˈekoʊ/ · 英 /ˈekəʊ/").waitFor();
    assert.equal(await collector.locator("input").inputValue(), "个人释义");
    await collector.getByRole("button", { name: "朗读试听" }).click();
    assert.deepEqual(await page.evaluate(() => spoken.at(-1)), { text: "echo", lang: "en-US" });
    assert.deepEqual(outside, []);
    await checkLayout(page, ["#workbench-collector", "#workbench-collector button", ".mobile-bar"]);
    await collector.getByRole("button", { name: "收入生词本" }).click();
    await nav("学情析微");
    await select("#readiness-title").waitFor();
    assert.match(await select(".readiness-grid").textContent(), /写译沉淀篇数\s*1/);
    await checkLayout(page, [".readiness-grid", "#readiness-title"]);
    assert.deepEqual(failures, []);
    console.log(viewport.width + "×" + viewport.height + ": sprint checklist, command routing, silent refresh, ambient controls and offline word lookup passed");
  } finally {
    await context.close();
  }
}

async function checkVersion31(browser, base, viewport, useMobile) {
  const context = await browser.newContext({ viewport, isMobile: useMobile, hasTouch: useMobile, acceptDownloads: true });
  try {
    const page = await context.newPage();
    page.setDefaultTimeout(9000);
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    await context.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ contentType: "text/css", body: "" }));
    await page.addInitScript(stubSpeech);
    await page.addInitScript(() => {
      const key = "verba_folio_web_state_v1";
      if (!localStorage.getItem(key)) localStorage.setItem(key, JSON.stringify({
        onboardingVersion: 999, starterVocabLoaded: true, starterPhonesVersion: 1,
        activePaperKey: "custom-v31-reading",
        customPapers: [{ id: "v31-reading", title: "精读验证", level: "cet6",
          passage: "An echo follows a quiet step. <img> stays in the original.",
          transcript: "Listen for the quiet step.",
          questions: [{ q_no: 1, stem: "What follows?", options: ["An echo", "A bell"], answer: "A" }] }],
        snapshot: { vocabulary: [
          { term: "echo", meaning: "回音", stage: 1, contexts: [{ paper_key: "custom-v31-reading", title: "精读验证", uid: "custom-v31-reading:1", sentence: "An echo follows a quiet step." }] },
          { term: "lesson", meaning: "课程", stage: 1, due: 0 },
          { term: "desk", meaning: "桌面", stage: 1, due: 0 },
          { term: "bell", meaning: "铃声", stage: 1, due: 0 },
        ], vocab_study: { settings: { theme_mode: { value: "dark", at: 10 } } } },
      }));
      window.focusSounds = { ambient: 0, stopped: 0, tones: 0 };
      const node = () => ({ connect() {}, disconnect() {} });
      const param = () => ({ value: 0, cancelAndHoldAtTime() {}, setValueAtTime() {}, linearRampToValueAtTime() {} });
      window.AudioContext = class {
        state = "running";
        currentTime = 1;
        destination = {};
        createBuffer(_channels, length) { const data = new Float32Array(length); return { getChannelData: () => data }; }
        createBiquadFilter() { return { ...node(), frequency: param(), Q: param() }; }
        createGain() { return { ...node(), gain: param() }; }
        createBufferSource() { return { ...node(), start() { if (this.loop) focusSounds.ambient++; },
          stop() { if (this.loop) focusSounds.stopped++; } }; }
        createOscillator() { return { ...node(), frequency: param(), start() { focusSounds.tones++; }, stop() {} }; }
      };
    });
    const select = (id) => page.locator(id);
    const button = (name) => page.getByRole("button", { name, exact: true });
    const nav = (name) => navigate(page, name, useMobile);
    const stored = () => page.evaluate(() => JSON.parse(localStorage.getItem("verba_folio_web_state_v1")));
    const on = (attribute) => select((useMobile ? ".mobile-bar" : ".sidebar") + " [" + attribute + "]");
    const clock = select("#focus-dialog");
    await page.clock.install();
    await page.goto(base + "?page=today");

    await on("data-ambient").click();
    await select("#ambient-preset").selectOption("rain");
    await select("#ambient-dialog").getByRole("button", { name: "关闭" }).click();
    await page.keyboard.press("Control+k");
    await select("#command-query").fill("番茄专注钟");
    await select("#command-query").press("Enter");
    await clock.waitFor();
    assert.equal(await page.locator("html").getAttribute("data-theme"), "dark");
    await checkLayout(page, ["#focus-dialog", "#focus-start", "#focus-minutes", "#focus-break"]);
    await select('[data-focus-preset="45/10"]').click();
    assert.equal(await select("#focus-time").textContent(), "45:00");
    assert.equal(await select("#focus-break").inputValue(), "10");
    await select("#focus-minutes").fill("5");
    await select("#focus-minutes").press("Tab");
    await select("#focus-start").click();
    await page.clock.fastForward(10000);
    await select("#focus-start").click();
    const paused = await select("#focus-time").textContent();
    await page.clock.fastForward(15000);
    assert.equal(await select("#focus-time").textContent(), paused);
    await select("#focus-start").click();
    await page.clock.fastForward(5 * 60000);
    await clock.getByText("休息", { exact: true }).waitFor();
    assert.deepEqual(await page.evaluate(() => focusSounds), { ambient: 1, stopped: 1, tones: 2 });
    assert.equal(await page.evaluate(() => VerbaVocabStudy.dailySummary(
      VerbaVocabStudy.normalize(JSON.parse(localStorage.getItem("verba_folio_web_state_v1")).snapshot.vocab_study), 1).focus_minutes), 5);
    await clock.getByRole("button", { name: "关闭" }).click();
    assert.match(await select("#today-focus").textContent(), /今日专注 5 分钟.*近 14 天 5 分钟.*近 30 天 5 分钟/);

    await nav("拾词温故");
    await button("选义速刷").click();
    assert.equal(await select("[data-quick-grade]").count(), 4);
    await select("#quick-listen").check();
    assert.equal(await select(".quick-vocab .vocab-word").textContent(), "听发音，选择词义");
    await page.waitForFunction(() => spoken.some((entry) => entry.text === "echo"));
    const correct = select("[data-quick-grade]").filter({ hasText: "回音" });
    if (useMobile) await correct.click();
    else await page.keyboard.press(String(Number(await correct.getAttribute("data-quick-grade")) + 1));
    assert.equal((await stored()).snapshot.vocabulary.find((row) => row.term === "echo").stage, 2);
    const incorrect = select("[data-quick-grade]").filter({ hasNotText: "课程" }).first();
    await incorrect.click();
    assert.match(await select(".quick-feedback").textContent(), /已记入错词/);
    assert.equal((await stored()).snapshot.vocabulary.find((row) => row.term === "lesson").wrong_count, 1);
    await button("闪卡速刷").click();
    assert.equal(await select("[data-quick-grade]").count(), 0);
    if (useMobile) await select("#quick-flip").click();
    else await page.keyboard.press("Space");
    await select("[data-quick-grade]").first().waitFor();
    const forgotten = await select(".quick-flip .vocab-word").textContent();
    if (useMobile) await select('[data-quick-grade="2"]').click();
    else await page.keyboard.press("3");
    assert.equal((await stored()).snapshot.vocabulary.find((row) => row.term === forgotten).stage, 0);
    await checkLayout(page, [".quick-vocab", ".quick-choices", ".mobile-bar"]);

    await nav("研习案台");
    const chooseText = async (element, value) => {
      await select(element).scrollIntoViewIfNeeded();
      await select(element).evaluate((source, text) => {
        const walk = document.createTreeWalker(source, NodeFilter.SHOW_TEXT);
        while (walk.nextNode()) {
          const node = walk.currentNode;
          const start = node.data.indexOf(text);
          if (start < 0) continue;
          const range = document.createRange();
          range.setStart(node, start);
          range.setEnd(node, start + text.length);
          const selection = window.getSelection();
          selection.removeAllRanges();
          selection.addRange(range);
          return;
        }
        throw new Error("No text to select: " + text);
      }, value);
      await select("#workbench-collector").waitFor();
    };
    await chooseText("#passage-area", "echo");
    await button("附带札记").click();
    await select("#highlight-color").selectOption("green");
    await select("#highlight-note").fill("复盘这句 <img>");
    await button("保存标注").click();
    await select('#passage-area mark[data-highlight-color="green"]').waitFor();
    await select("summary").filter({ hasText: "听力原文" }).first().click();
    await chooseText('[data-highlight-target="transcript"]', "quiet");
    await select('[data-mark-color="blue"]').click();
    await select('[data-highlight-target="transcript"] mark[data-highlight-color="blue"]').waitFor();
    await page.goto(base + "?page=workbench");
    assert.match(await select("#highlight-list").textContent(), /复盘这句 <img>/);
    assert.equal(await select("#highlight-list img").count(), 0);
    await select("#passage-area mark").click();
    assert.equal(await select("#highlight-color").inputValue(), "green");
    await select("#highlight-color").selectOption("yellow");
    await select("#highlight-note").fill("修改后的札记");
    await checkLayout(page, ["#highlight-editor", "#highlight-color", "#highlight-note"]);
    await button("保存标注").click();
    await select('#passage-area mark[data-highlight-color="yellow"]').waitFor();
    const [file] = await Promise.all([page.waitForEvent("download"), button("导出精读笔记").click()]);
    const contents = await readFile(await file.path(), "utf8");
    assert.match(contents, /修改后的札记/);
    assert.match(contents, /听力原文 · 蓝色/);
    await select("#passage-area mark").click();
    await button("删除标注").click();
    await select("#passage-area mark").waitFor({ state: "detached" });
    assert.equal((await stored()).webRecords.highlights.find((row) => row.target === "passage").deleted, true);
    await page.reload();
    assert.equal(await select("#passage-area mark").count(), 0);
    await checkLayout(page, ["#highlight-list", "#export-highlights", "#passage-area", ".mobile-bar"]);
    assert.deepEqual(errors, []);
    console.log(viewport.width + "×" + viewport.height + ": focus timer, ambient fade, quick SRS reviews and highlight notes passed");
  } finally {
    await context.close();
  }
}

async function checkVersion32(browser, base, site, viewport, useMobile) {
  const context = await browser.newContext({ viewport, isMobile: useMobile, hasTouch: useMobile });
  const page = await context.newPage();
  page.setDefaultTimeout(8500);
  const nav = (name) => navigate(page, name, useMobile);
  const find = (selector) => page.locator(selector);
  const badge = find(useMobile ? "#mobile-sync-badge" : "#sync-badge");
  const tag = String(viewport.width);
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  try {
    await context.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ contentType: "text/css", body: "" }));
    await context.route("https://gitee.com/api/v5/**", async (route) => {
      const url = new URL(route.request().url());
      const result = await route.fetch({ url: base + "mock-sync/gitee" + url.pathname + url.search });
      await route.fulfill({ response: result });
    });
    await page.addInitScript(() => {
      const key = "verba_folio_web_state_v1";
      if (!localStorage.getItem(key)) localStorage.setItem(key, JSON.stringify({
        onboardingVersion: 99, starterVocabLoaded: true, starterPhonesVersion: 1,
        snapshot: { vocabulary: [{ term: "echo", meaning: "回声" }] },
      }));
    });
    await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
    await page.goto(base + "?page=sync");
    await page.waitForFunction(() => navigator.serviceWorker.controller);
    for (const [mode, path, secret] of [
      ["webdav", `/mock-sync/webdav/${tag}/`, "dav-password"],
      ["gitee_repo", `/mock-sync/gitee/api/v5/repos/student/study-${tag}/contents/notes/folio.json`, "gitee-secret"],
      ["custom_http", `/mock-sync/http/${tag}`, "http-secret"],
    ]) {
      await find("#cloud-mode").selectOption(mode);
      assert.equal(await find("#cloud-token").inputValue(), "");
      await find("#cloud-token").fill(secret);
      if (mode === "gitee_repo") {
        await find("#cloud-repo").fill("student/study-" + tag);
        await find("#cloud-path").fill("notes/folio.json");
      } else {
        await find("#cloud-url").fill(new URL(path, base).href);
        if (mode === "webdav") await find("#cloud-username").fill("student");
      }
      await find("#cloud-verify-btn").click();
      await find("#cloud-status-line").filter({ hasText: "连接验证成功" }).waitFor();
      await find("#cloud-sync-btn").click();
      await find("#cloud-status-line").filter({ hasText: "双向互通完成" }).waitFor();
      const target = mode === "webdav" ? path + "verba-folio-sync.json" : path;
      const uploaded = site.syncFiles.get(target).data;
      assert.equal(uploaded.version, "3.8.0");
      assert.doesNotMatch(JSON.stringify(uploaded), /dav-password|gitee-secret|http-secret/);

      await nav("书斋设置");
      const scale = find("#settings-reading-scale");
      await scale.selectOption(await scale.inputValue() === "large" ? "compact" : "large");
      await badge.filter({ hasText: "有未同步变更" }).waitFor();
      assert.equal(await badge.evaluate((el) => el.classList.contains("sync-pending")), true);
      await find(useMobile ? "#quick-sync-btn" : "#sidebar [data-quick-sync]").click();
      await find("#cloud-status-line").filter({ hasText: "双向互通完成" }).waitFor();
      assert.equal(await badge.evaluate((el) => el.classList.contains("sync-pending")), false);
      assert.notEqual(site.syncFiles.get(target).data.snapshot.vocab_study.settings.reading_scale.value,
        uploaded.snapshot.vocab_study?.settings?.reading_scale?.value);
    }

    await nav("研习案台");
    const sizes = [];
    for (const value of ["compact", "normal", "large"]) {
      await find("#workbench-reading-scale").selectOption(value);
      sizes.push(await find("#passage-area").evaluate((node) => [parseFloat(getComputedStyle(node).fontSize), parseFloat(getComputedStyle(node).lineHeight)]));
    }
    assert.ok(sizes[0].every((value, i) => value < sizes[1][i] && sizes[1][i] < sizes[2][i]));
    await find("#page-root [data-zen-toggle]").click();
    await find("#sidebar").waitFor({ state: "hidden" });
    await find("#zen-toolbar").waitFor();
    await checkLayout(page, ["#zen-toolbar", "#workbench-reading-scale", "#passage-area", ".question-box"]);
    await page.goto(base + "?page=workbench");
    assert.equal(await find("#workbench-reading-scale").inputValue(), "large");
    await find("#zen-toolbar").waitFor();
    await page.keyboard.press("Control+Shift+Z");
    await find("#zen-toolbar").waitFor({ state: "hidden" });
    await page.emulateMedia({ media: "print" });
    assert.equal(await find("#sidebar").isVisible(), false);
    assert.equal(await find("#paper-picker").isVisible(), false);
    assert.equal(await find(".option-btn").first().isVisible(), true);
    assert.match(await find(".question-box .print-only").first().innerText(), /答案/);
    await page.emulateMedia({ media: "screen" });

    for (const [attribute, dialog, first] of [["data-commands", "#commands", "#command-query"],
      ["data-focus", "#focus-dialog", "#focus-start"], ["data-ambient", "#ambient-dialog", "#ambient-preset"]]) {
      const trigger = find(`${useMobile ? ".mobile-bar" : "#sidebar"} [${attribute}]`);
      await trigger.click();
      assert.equal(await find(first).evaluate((el) => el === document.activeElement), true);
      await page.keyboard.press("Escape");
      await find(dialog).waitFor({ state: "hidden" });
      await page.waitForFunction((selector) => document.querySelector(selector) === document.activeElement,
        `${useMobile ? ".mobile-bar" : "#sidebar"} [${attribute}]`);
    }
    const marked = await find("#passage-area").evaluate((el) => {
      el.scrollIntoView({ block: "start" });
      const range = document.createRange();
      const node = el.firstChild;
      range.setStart(node, 3);
      range.setEnd(node, 16);
      getSelection().removeAllRanges();
      getSelection().addRange(range);
      return range.toString();
    });
    assert.ok(marked.length > 0);
    const annotate = find("[data-highlight-note]");
    await annotate.click();
    assert.equal(await find("#highlight-note").evaluate((el) => el === document.activeElement), true);
    await page.keyboard.type("1 ? 2");
    assert.equal(await find("#highlight-note").inputValue(), "1 ? 2");
    await page.keyboard.press("Escape");
    await page.waitForFunction(() => document.querySelector("[data-highlight-note]") === document.activeElement);
    await page.keyboard.press("Escape");

    await context.setOffline(true);
    await badge.filter({ hasText: "离线模式 · 本地可用" }).waitFor();
    await context.setOffline(false);
    await badge.filter({ hasNotText: "离线模式" }).waitFor();

    await nav("拾词温故");
    await find('[data-vocab-mode="quick-flash"]').click();
    await find("#quick-flip").click();
    await find('[data-quick-grade="2"]').click();
    const primary = find("[data-vocab-report-primary]");
    assert.equal(await primary.innerText(), "重练本轮错词");
    await page.keyboard.press("Enter");
    assert.equal(await find(".quick-flip .vocab-word").innerText(), "echo");
    await find("#page-root [data-zen-toggle]").click();
    await checkLayout(page, ["#zen-toolbar", ".quick-vocab", ".quick-choices"]);
    assert.deepEqual(errors, []);
    console.log(viewport.width + "×" + viewport.height + ": three cloud transports, pending sync, reading scale, Zen, print, offline, focus and Enter passed");
  } finally {
    await context.close();
  }
}

async function checkVersion33(browser, base, viewport, useMobile) {
  const context = await browser.newContext({ viewport, isMobile: useMobile, hasTouch: useMobile, serviceWorkers: "block" });
  const page = await context.newPage();
  page.setDefaultTimeout(8500);
  const nav = (name) => navigate(page, name, useMobile);
  const find = (selector) => page.locator(selector);
  const errors = [], dialogs = [], transfers = [];
  const badge = find(useMobile ? "#mobile-sync-badge" : "#sync-badge");
  const stored = () => page.evaluate(() => JSON.parse(localStorage.getItem("verba_folio_web_state_v1")));
  let failing = false, remote = { format: "verba-folio-sync-1",
    snapshot: { format: "cet-lan-snapshot-1", study: null, vocabulary: [{ term: "remote fixture", meaning: "远端" }] },
    web_records: {} };
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("dialog", async (dialog) => { dialogs.push(dialog.message()); await dialog.accept(); });
  try {
    await context.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ contentType: "text/css", body: "" }));
    await context.route(base + "mock-sync/v33", async (route) => {
      const req = route.request();
      transfers.push(req.method());
      if (failing) return route.fulfill({ status: 403 });
      if (req.method() === "GET") return route.fulfill({ json: remote, headers: { ETag: '"revision"' } });
      assert.equal(req.headers()["if-match"], '"revision"');
      remote = req.postDataJSON();
      return route.fulfill({ status: 204 });
    });
    await page.addInitScript(() => {
      const key = "verba_folio_web_state_v1";
      if (!localStorage.getItem(key)) localStorage.setItem(key, JSON.stringify({
        onboardingVersion: 99, starterVocabLoaded: true, starterPhonesVersion: 1,
        snapshot: { vocabulary: [{ term: "echo", meaning: "回声" }] },
      }));
      window.localReads = [];
      Object.defineProperty(window, "speechSynthesis", { value: {
        getVoices: () => [{ lang: "en-US", localService: true }],
        speak: (utterance) => window.localReads.push([utterance.text, utterance.rate]),
        cancel() {},
      } });
      Object.defineProperty(window, "SpeechSynthesisUtterance", { value: class { constructor(text) { this.text = text; } } });
    });
    await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
    await page.goto(base + "?page=workbench");
    await page.getByRole("button", { name: "逐句听写", exact: true }).click();
    await find("[data-rate]").selectOption("1.25");
    await find("[data-line-play]").click();
    assert.deepEqual(await page.evaluate(() => window.localReads), [["Good evening.", 1.25]]);
    await page.getByRole("textbox", { name: "逐句听写输入" }).fill("Good");
    await page.getByRole("button", { name: "核对本句", exact: true }).click();
    assert.match(await find("[data-line-result]").innerText(), /准确率 50%/);
    await find('[data-diff="missing"]').click();
    const card = (await stored()).snapshot.vocabulary.find((row) => row.term === "evening");
    assert.equal(card.contexts[0].sentence, "Good evening.");
    assert.equal(card.contexts[0].paper_key, "cet6-2025-12-sample");
    await find("[data-line-next]").click();
    assert.equal(await page.getByRole("textbox", { name: "逐句听写输入" }).inputValue(), "");
    await checkLayout(page, [".listening-panel", ".listening-dictation", "[data-line-play]"]);

    await nav("云端互通");
    await find("#cloud-mode").selectOption("custom_http");
    await find("#cloud-url").fill(base + "mock-sync/v33");
    const before = await stored();
    await find("#cloud-preview-btn").click();
    await find("#cloud-preview-summary").filter({ hasText: "合并到本地" }).waitFor();
    assert.match(await find("#cloud-preview-summary").innerText(), /词卡 · 新增 1 · 更新 0/);
    assert.deepEqual(await stored(), before);
    assert.deepEqual(transfers, ["GET"]);
    await find("#cloud-cancel-btn").click();
    assert.deepEqual(await stored(), before);
    await find("#cloud-preview-btn").click();
    await find("#cloud-confirm-btn").click();
    await find("#cloud-status-line").filter({ hasText: "双向互通完成" }).waitFor();
    assert.deepEqual(transfers, ["GET", "GET", "GET", "PUT"]);
    assert.ok((await stored()).snapshot.vocabulary.some((row) => row.term === "remote fixture"));
    await checkLayout(page, [".form-grid", "#cloud-auto-sync"]);

    failing = true;
    await page.clock.install();
    await find("#cloud-auto-sync").check();
    await page.evaluate(() => {
      for (let i = 0; i < 5; i++) document.dispatchEvent(new Event("visibilitychange"));
    });
    assert.equal(transfers.length, 4);
    await page.clock.fastForward(32000);
    await badge.filter({ hasText: "自动同步未完成" }).waitFor();
    assert.equal(transfers.length, 5);
    assert.equal(dialogs.length, 0);
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await page.clock.fastForward(1000);
    assert.equal(transfers.length, 5);
    await find("#cloud-auto-sync").uncheck();
    assert.equal(Object.hasOwn(remote, "autoSync"), false);

    await nav("拾词温故");
    await find("#vocab-library-open").click();
    await find('[data-action="edit"][data-vocab-card="echo"]').click();
    await find('[data-tag-preset="高频"]').click();
    await find("#vocab-edit-tags").fill("高频, speaking practice");
    await find("#vocab-edit-save").click();
    await find("#vocab-library-tag").selectOption("高频");
    assert.equal(await find("#vocab-library-results li").count(), 1);
    await find("#vocab-select-filtered").check();
    await find("#vocab-batch-tag").fill("写作亮点");
    await find("#vocab-batch-apply").click();
    const tagged = (await stored()).snapshot.vocabulary.find((row) => row.term === "echo");
    assert.deepEqual(tagged.tags, ["speaking practice", "写作亮点", "高频"]);
    const [download] = await Promise.all([page.waitForEvent("download"), find("#vocab-batch-export").click()]);
    assert.match(await readFile(await download.path(), "utf8"), /speaking_practice 写作亮点 高频/);
    await checkLayout(page, [".vocab-batch", ".vocab-tag-edit", "#vocab-library-results"]);
    await find("#vocab-tag-quick").click();
    assert.equal(await find(".quick-vocab .vocab-word").innerText(), "echo");
    await find("#vocab-library-open").click();
    await find("#vocab-select-filtered").setChecked(true);
    await find("#vocab-batch-delete").click();
    const confirmation = page.getByRole("dialog", { name: "批量删除词卡" });
    assert.match(await confirmation.innerText(), /删除选中的/);
    await confirmation.getByRole("button", { name: "取消", exact: true }).click();
    await confirmation.waitFor({ state: "detached" });
    assert.equal((await stored()).snapshot.vocabulary.some((row) => row.term === "echo"), true);
    await find("#vocab-batch-delete").click();
    await confirmation.getByRole("button", { name: "确认", exact: true }).click();
    await find("#vocab-library-results li").filter({ hasText: "echo" }).waitFor({ state: "detached" });
    assert.deepEqual(dialogs, []);
    assert.equal((await stored()).snapshot.vocabulary.some((row) => row.term === "echo"), false);
    assert.equal((await stored()).snapshot.vocabulary.some((row) => row.term === "evening"), true);

    const largeBook = Array.from({ length: 4200 }, (_, index) => ({
      term: "fixture" + String(index).padStart(4, "0"), meaning: "分页词",
    }));
    await find("#vocab-library-file").setInputFiles({
      name: "large-book.json", mimeType: "application/json", buffer: Buffer.from(JSON.stringify(largeBook)),
    });
    await find("#vocab-library-count").filter({ hasText: "共 4202 词" }).waitFor();
    assert.equal(await find("#vocab-library-results li").count(), 30);
    await find("#vocab-library-next").click();
    await find("#vocab-library-count").filter({ hasText: "第 2 /" }).waitFor();
    await find("#vocab-library-search").fill("fixture419");
    await page.clock.fastForward(200);
    await find("#vocab-library-count").filter({ hasText: "共 10 词" }).waitFor();
    assert.equal(await find("#vocab-library-results li").count(), 10);
    assert.deepEqual(errors, []);
    console.log(viewport.width + "×" + viewport.height + ": sentence dictation, read-only sync preview, silent cooldown, tags and batch operations passed");
  } finally {
    await context.close();
  }
}

async function checkVersion34(browser, base, viewport, useMobile) {
  const context = await browser.newContext({ viewport, isMobile: useMobile, hasTouch: useMobile, serviceWorkers: "block" });
  const page = await context.newPage();
  page.setDefaultTimeout(8500);
  const nav = (name) => navigate(page, name, useMobile);
  const find = (selector) => page.locator(selector);
  const errors = [];
  const phrase = "  研习口令🔒";
  let wire, writes = 0;
  page.on("pageerror", (error) => errors.push(error.message));
  try {
    await context.route("https://fonts.googleapis.com/**", (route) => route.fulfill({ contentType: "text/css", body: "" }));
    await context.route(base + "mock-sync/v34", (route) => {
      if (route.request().method() === "GET") {
        return wire ? route.fulfill({ json: wire, headers: { ETag: '"v34"' } }) : route.fulfill({ status: 404 });
      }
      assert.equal(route.request().method(), "PUT");
      if (wire) assert.equal(route.request().headers()["if-match"], '"v34"');
      wire = route.request().postDataJSON();
      writes++;
      return route.fulfill({ status: 204 });
    });
    await page.addInitScript(() => {
      const key = "verba_folio_web_state_v1";
      const day = new Date(), pad = (value) => String(value).padStart(2, "0");
      const date = day.getFullYear() + "-" + pad(day.getMonth() + 1) + "-" + pad(day.getDate());
      if (!localStorage.getItem(key)) localStorage.setItem(key, JSON.stringify({
        onboardingVersion: 99, starterVocabLoaded: true, starterPhonesVersion: 1,
        snapshot: { vocabulary: [{ term: "from", meaning: "来自" }], vocab_study: {
          daily_stats: { [date]: { e2e: { words: 8, reviews: 4, focus_minutes: 25, missed_F: 2 } } },
        } },
      }));
    });
    await page.emulateMedia({ colorScheme: "dark", reducedMotion: "reduce" });
    await page.goto(base + "?page=workbench");
    await find("#build-paper-btn").click();
    const builder = find(".paper-builder");
    assert.equal(await builder.locator("[data-save]").isDisabled(), true);
    await builder.locator('[name="title"]').fill("研习 <试卷>");
    await builder.locator('[name="level"]').selectOption("cet4");
    await builder.locator("summary").click();
    await builder.locator('[name="source"]').fill("Passage: We heard a bell.\nTranscript: The bell woke us.\n1. What was heard?\nA) A bell\nB、A phone\n答案：A\n解析：听力原文。");
    await builder.locator("[data-parse]").click();
    assert.equal(await builder.locator('textarea[name="stem"]').inputValue(), "What was heard?");
    assert.equal(await builder.locator('textarea[name="transcript"]').inputValue(), "The bell woke us.");
    await builder.locator('[data-add="writing"]').click();
    await builder.locator('[data-kind="writing"] [name="prompt"]').fill("Write a note.");
    await builder.locator('[data-add="translation"]').click();
    await builder.locator('[data-kind="translation"] [data-remove]').click();
    await checkLayout(page, [".paper-builder"]);
    const [json] = await Promise.all([page.waitForEvent("download"), builder.locator("[data-export]").click()]);
    const exported = JSON.parse(await readFile(await json.path(), "utf8"));
    assert.equal(exported.questions[0].answer, "A");
    assert.equal(exported.tasks[0].type, "writing");
    await builder.locator("[data-save]").click();
    await builder.waitFor({ state: "detached" });
    assert.equal(await find("#paper-picker").inputValue(), "custom-" + exported.id);
    await find(".option-btn").filter({ hasText: "A bell" }).click();
    await page.reload();
    assert.equal(await find("#paper-picker").inputValue(), "custom-" + exported.id);

    await page.evaluate(async () => VerbaDicts.importFile(new File([JSON.stringify([{ term: "form", meaning: "形态" }])], "shape-book.json")));
    await nav("拾词温故");
    await find("#vocab-library-open").click();
    await find('[data-action="edit"][data-vocab-card="from"]').click();
    const similar = find("#vocab-editor-similar");
    await similar.getByRole("button", { name: "form · 形态" }).click();
    assert.match(await similar.innerText(), /from · 来自\s+form · 形态/);
    await checkLayout(page, ["#vocab-editor-similar"]);
    await similar.getByRole("button", { name: "AI 辨析这组词" }).click();
    assert.match(await page.getByRole("textbox").last().inputValue(), /from · 来自\nform · 形态/);

    await nav("学情析微");
    assert.match(await find(".period-report-grid").innerText(), /词汇练习量\s+8\s+↑ \+8/);
    await find('[data-review-days="30"]').click();
    assert.equal(await find('[data-review-days="30"]').getAttribute("aria-pressed"), "true");
    const [markdown] = await Promise.all([page.waitForEvent("download"), find("#period-report-export").click()]);
    const report = await readFile(await markdown.path(), "utf8");
    assert.match(report, /本月复盘/);
    assert.match(report, /F · 2 次/);
    await checkLayout(page, [".period-report-grid", "#period-report-export"]);

    await nav("云端互通");
    await find("#cloud-mode").selectOption("custom_http");
    await find("#cloud-url").fill(base + "mock-sync/v34");
    await find("#cloud-passphrase").fill(phrase);
    await find("#cloud-sync-btn").click();
    await find("#cloud-status-line").filter({ hasText: "双向互通完成" }).waitFor();
    assert.equal(wire.format, "verba-folio-encrypted-1");
    assert.doesNotMatch(JSON.stringify(wire), /"from"|来自|研习口令/);
    await page.goto(base + "?page=sync");
    assert.equal(await find("#cloud-passphrase").inputValue(), phrase);
    const localBefore = await page.evaluate(() => JSON.parse(localStorage.verba_folio_web_state_v1).snapshot);
    await find("#cloud-preview-btn").click();
    await find("#cloud-preview-summary").filter({ hasText: "合并到本地" }).waitFor();
    assert.equal(writes, 1);
    await find("#cloud-cancel-btn").click();
    await find("#cloud-passphrase").fill("wrong");
    await find("#cloud-push-btn").click();
    await find("#cloud-status-line").filter({ hasText: "同步口令错误" }).waitFor();
    assert.equal(writes, 1);
    const saved = await page.evaluate(() => JSON.parse(localStorage.verba_folio_web_state_v1));
    assert.deepEqual(saved.snapshot, localBefore);
    assert.equal(saved.cloud.passphrases.custom_http, phrase);
    const [backup] = await Promise.all([page.waitForEvent("download"), find("#export-json-btn").click()]);
    assert.doesNotMatch(await readFile(await backup.path(), "utf8"), /passphrase|研习口令/);
    await checkLayout(page, ["#cloud-passphrase"]);
    assert.deepEqual(errors, []);
    console.log(viewport.width + "×" + viewport.height + ": paper builder, cached similar terms, period Markdown and encrypted sync passed");
  } finally {
    await context.close();
  }
}

async function checkStorageRecovery(browser, base) {
  const context = await browser.newContext({ viewport: { width: 1366, height: 900 } });
  try {
    const page = await context.newPage();
    const errors = [];
    page.on("pageerror", (error) => errors.push(error.message));
    page.on("console", (message) => { if (message.type() === "error") errors.push(message.text()); });
    await page.goto(base + "?page=workbench");
    await page.locator("#workshop-toggle").click();
    const draft = page.locator("#workshop-draft");
    await draft.waitFor();
    const key = "verba_folio_web_state_v1";
    await page.evaluate((key) => {
      const write = Storage.prototype.setItem;
      window.blockStudyStorage = true;
      window.studyWrites = 0;
      Storage.prototype.setItem = function (name, value) {
        if (name === key) {
          window.studyWrites++;
          if (window.blockStudyStorage) throw new DOMException("test quota", "QuotaExceededError");
        }
        return write.call(this, name, value);
      };
    }, key);
    await draft.evaluate((input) => {
      for (const value of ["A", "A student", "A student writes a draft."]) {
        input.value = value;
        input.dispatchEvent(new Event("input", { bubbles: true }));
      }
    });
    const warning = page.locator("#storage-warning");
    await warning.waitFor({ state: "visible" });
    assert.match(await warning.innerText(), /存储空间已满/);
    assert.equal(await page.evaluate(() => window.studyWrites), 1);
    assert.equal(await draft.inputValue(), "A student writes a draft.");

    await page.evaluate(() => { window.blockStudyStorage = false; });
    const other = await context.newPage();
    await other.goto(base + "?page=today");
    await other.evaluate((key) => {
      const state = JSON.parse(localStorage.getItem(key));
      state.snapshot.vocabulary.push({ term: "external-card", meaning: "来自另一标签页" });
      localStorage.setItem(key, JSON.stringify(state));
    }, key);
    await warning.getByRole("button", { name: "重试保存" }).click();
    await warning.waitFor({ state: "hidden" });
    const saved = await page.evaluate((key) => JSON.parse(localStorage.getItem(key)), key);
    assert.ok(saved.webRecords.compositions.some((row) => row.draft === "A student writes a draft."));
    assert.ok(saved.snapshot.vocabulary.some((row) => row.term === "external-card"));

    await page.route("**/mock-sync/storage-preview", (route) => route.fulfill({ json: {
      format: "verba-folio-sync-1", snapshot: { format: "cet-lan-snapshot-1", study: null, vocabulary: [] },
    } }));
    await page.getByRole("button", { name: "云端互通", exact: true }).click();
    await page.locator("#cloud-mode").selectOption("custom_http");
    await page.locator("#cloud-url").fill(base + "mock-sync/storage-preview");
    await page.locator("#cloud-preview-btn").click();
    const confirm = page.locator("#cloud-confirm-btn");
    await confirm.waitFor();
    await other.evaluate((key) => {
      const state = JSON.parse(localStorage.getItem(key));
      state.snapshot.vocabulary.push({ term: "newer-card", meaning: "预览后新增" });
      localStorage.setItem(key, JSON.stringify(state));
    }, key);
    // A storage event must run before testing whether the preview was invalidated.
    await page.bringToFront();
    await page.evaluate(() => new Promise(requestAnimationFrame));
    await confirm.click();
    await page.locator("#cloud-status-line").filter({ hasText: "请重新预览" }).waitFor();

    assert.deepEqual(errors, []);
    console.log("Storage: coalesced typing, recovered from quota failure, preserved another tab's update and invalidated a stale preview");
  } finally {
    await context.close();
  }
}

async function checkBackupPassphraseDialog(browser, base) {
  const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
  try {
    const page = await context.newPage();
    const nativeDialogs = [];
    page.on("dialog", (dialog) => { nativeDialogs.push(dialog.type()); return dialog.dismiss(); });
    await page.goto(base + "?page=sync");
    const exportButton = page.locator("#export-encrypted-json-btn");
    await exportButton.click();
    const exportDialog = page.getByRole("dialog", { name: "加密导出备份" });
    await exportDialog.waitFor();
    await checkLayout(page, ["dialog.quick-dialog", "dialog.quick-dialog input"]);
    assert.ok(await exportDialog.locator("input").evaluate((field) => field === document.activeElement));
    await page.keyboard.press("Escape");
    await exportDialog.waitFor({ state: "hidden" });
    assert.ok(await exportButton.evaluate((button) => button === document.activeElement));
    await exportButton.click();
    await exportDialog.getByLabel("备份口令").fill(" test phrase ");
    const [download] = await Promise.all([
      page.waitForEvent("download"),
      exportDialog.getByRole("button", { name: "加密导出" }).click(),
    ]);
    const bytes = await readFile(await download.path());
    const backup = JSON.parse(bytes);
    assert.equal(backup.format, "verba-folio-encrypted-1");
    const load = () => page.locator("#import-json-input").setInputFiles({
      name: "encrypted.json", mimeType: "application/json", buffer: bytes,
    });
    await load();
    const importDialog = page.getByRole("dialog", { name: "解密学习备份" });
    await importDialog.getByRole("button", { name: "取消" }).click();
    await page.locator("#cloud-status-line").filter({ hasText: "已取消备份导入" }).waitFor();
    await load();
    await importDialog.getByLabel("备份口令").fill(" test phrase ");
    await importDialog.getByRole("button", { name: "解密并导入" }).click();
    await page.locator("#cloud-status-line").filter({ hasText: "已合并导入备份" }).waitFor();
    assert.deepEqual(nativeDialogs, []);
    console.log("Backup: app dialogs support focused keyboard entry, cancel and encrypted export/import");
  } finally {
    await context.close();
  }
}

async function checkDirectAssets(browser, base) {
  const index = JSON.parse(await readFile(join(webRoot, "content/papers-index.json"), "utf8"));
  assert.deepEqual([...new Set(index.map((row) => row.exam))].sort(), ["cet4", "cet6", "kaoyan"]);
  const reading = index.find((row) => row.paper_key === "2025-12-1");
  let illustrated;
  for (const row of index.filter(({ exam }) => exam === "kaoyan")) {
    const paper = JSON.parse(await readFile(join(webRoot, "content/papers", row.paper_key + ".json"), "utf8"));
    const task = paper.tasks.find((entry) => entry.images?.length);
    if (task) { illustrated = { paper, task }; break; }
  }
  assert.ok(reading && illustrated);
  const viewport = { width: 390, height: 844 };
  const context = await browser.newContext({ viewport, locale: "zh-CN", colorScheme: "light" });
  await context.route("**/*", (route) => {
    const request = route.request();
    if (request.resourceType() === "media" && !request.url().startsWith(base)) {
      return route.fulfill({ body: "Unavailable external recording", contentType: "audio/mp4" });
    }
    return route.continue();
  });
  const page = await context.newPage();
  page.setDefaultTimeout(10000);
  const errors = [], requestedPapers = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text() + " " + message.location().url);
  });
  page.on("request", (request) => {
    if (request.url().includes("/content/papers/")) requestedPapers.push(new URL(request.url()).pathname);
  });
  try {
    await page.goto(base + "?page=today");
    const open = page.locator(`[data-paper="${reading.paper_key}"]`);
    await open.waitFor();
    assert.deepEqual(requestedPapers, [], "catalog must not request paper bodies");
    const screenshots = process.env.VERBA_SCREENSHOTS;
    if (screenshots) {
      await mkdir(screenshots, { recursive: true });
      await page.locator(".sprint-card").first().screenshot({ path: join(screenshots, "date-zh-light-390x844.png") });
      await page.emulateMedia({ colorScheme: "dark" });
      await page.locator("#sprint-date").fill("2026-12-19");
      assert.equal(await page.locator("[data-date-label]").innerText(), "2026 年 12 月 19 日");
      await page.locator(".sprint-card").first().screenshot({ path: join(screenshots, "date-zh-dark-390x844.png") });
      await page.emulateMedia({ colorScheme: "light" });
    }
    await open.click();
    await page.locator('[data-paper-section="listening"]').click();
    const audio = page.locator(".listening-panel audio");
    await audio.waitFor({ state: "attached" });
    const mode = await page.evaluate(() => window.VerbaAssetsConfig.listening);
    if (mode === "same-origin") {
      await page.waitForFunction(() => document.querySelector(".listening-panel audio")?.readyState >= 1);
      assert.match(await audio.getAttribute("src"), /content\/audio\/cet6-2025-12-set1\.m4a$/);
      assert.ok(await audio.evaluate((element) => element.duration > 600 && element.seekable.length > 0));
      await audio.evaluate((element) => { element.muted = true; return element.play(); });
      await page.waitForFunction(() => document.querySelector(".listening-panel audio").currentTime > 0);
      await audio.evaluate((element) => { element.pause(); element.currentTime = 300; });
      await page.waitForFunction(() => {
        const element = document.querySelector(".listening-panel audio");
        return !element.seeking && element.currentTime === 300;
      });
      await page.locator("[data-rate]").selectOption("1.25");
      assert.equal(await audio.evaluate((element) => element.playbackRate), 1.25);
    }
    assert.equal(await page.locator(".listening-panel textarea[aria-label='逐句听写输入']").count(), 1);
    assert.doesNotMatch(await page.locator(".listening-panel").innerText(), /镜像|自定义|cet[46]\//);
    if (screenshots) {
      await page.locator(".listening-panel").screenshot({ path: join(screenshots, "online-listening-light-390x844.png") });
      await page.emulateMedia({ colorScheme: "dark" });
      await page.locator(".listening-panel").screenshot({ path: join(screenshots, "online-listening-dark-390x844.png") });
      await page.emulateMedia({ colorScheme: "light" });
    }
    if (mode === "same-origin") {
      await page.locator("[data-audio-cache]").click();
      await page.locator("[data-audio-cache]").filter({ hasText: "已离线缓存" }).waitFor();
    }
    await page.locator(".option-btn").first().click();
    assert.match(await page.locator(".question-box").first().innerText(), /已作答/);
    assert.deepEqual(requestedPapers, ["/content/papers/" + reading.paper_key + ".json"]);

    await page.locator("#paper-picker").selectOption(illustrated.paper.paper_key);
    await page.locator(`[data-paper-section="${illustrated.task.type}"]`).click();
    await page.locator("#workshop-task").selectOption(illustrated.task.uid);
    await page.waitForFunction(() => document.querySelector(".paper-image")?.naturalWidth > 0);
    await page.evaluate(() => navigator.serviceWorker.ready);
    await page.waitForFunction(() => navigator.serviceWorker.controller);
    await page.waitForFunction(async () => {
      const image = document.querySelector(".paper-image");
      return !!await caches.match(image.src);
    });
    const dictionaries = await page.evaluate(async () => {
      if (!window.VerbaAssetsConfig.dicts) return [];
      const catalog = await window.VerbaDicts.catalog();
      return Promise.all(catalog.map(async (book) => {
        let transferred = 0;
        const result = await window.VerbaDicts.openBook(book, "", false, ({ bytes }) => { transferred = bytes; });
        if (!result.cached || !result.words.length || !transferred) throw Error("Dictionary not cached: " + book.id);
        return book.id;
      }));
    });
    if (await page.evaluate(() => window.VerbaAssetsConfig.dicts)) assert.equal(dictionaries.length, 12);
    await page.evaluate(() => history.replaceState(null, "", location.pathname));
    await context.setOffline(true);
    await page.reload({ waitUntil: "domcontentloaded" });
    await page.locator(`[data-paper-section="${illustrated.task.type}"]`).click();
    await page.locator("#workshop-task").selectOption(illustrated.task.uid);
    await page.waitForFunction(() => document.querySelector(".paper-image")?.naturalWidth > 0);
    assert.equal(await page.evaluate(async (ids) => {
      const results = await Promise.all(ids.map((id) => window.VerbaDicts.loadCached(id)));
      return results.filter((book) => book?.words.length).length;
    }, dictionaries), dictionaries.length);
    if (mode === "same-origin") {
      await page.locator("#paper-picker").selectOption(reading.paper_key);
      await page.locator('[data-paper-section="listening"]').click();
      await audio.waitFor();
      assert.match(await audio.getAttribute("src"), /^blob:/);
      await audio.evaluate((element) => { element.muted = true; return element.play(); });
      await page.waitForFunction(() => document.querySelector(".listening-panel audio")?.currentTime > 0);
    }
    assert.equal(await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth), 0);
    assert.deepEqual(errors, [], "direct assets produced console or page errors");
    console.log(`Direct assets: ${index.length} papers, ${mode} listening, offline paper, image and ${dictionaries.length} dictionaries passed`);
  } finally {
    await context.close();
  }
}

async function checkSections(browser, base) {
  const context = await browser.newContext({ viewport: { width: 1366, height: 900 }, reducedMotion: "reduce" });
  const page = await context.newPage();
  const errors = [];
  page.on("pageerror", (error) => errors.push(error.message));
  try {
    await page.goto(base + "?page=workbench");
    await page.locator("#paper-picker").selectOption("2025-12-1");
    const tab = (id) => page.locator(`[data-paper-section="${id}"]`);
    const question = (n) => page.locator("#paper-question-" + n);
    const active = async (id) => assert.equal(await tab(id).getAttribute("aria-pressed"), "true");
    await tab("writing").click();
    const draft = page.locator("#workshop-draft");
    await draft.fill("A draft that survives changing sections.");
    await page.locator("#workshop-complete").click();
    assert.match(await tab("writing").innerText(), /✓/);
    await page.locator("[data-section-step='1']").click();
    await active("listening");
    await question(20).evaluate((node) => node.scrollIntoView({ block: "center" }));
    const shelf = await page.locator("#workbench-listening").evaluate((node) => ({
      position: getComputedStyle(node).position, top: node.getBoundingClientRect().top,
    }));
    assert.equal(shelf.position, "sticky");
    assert.ok(Math.abs(shelf.top - 12) <= 1, JSON.stringify(shelf));
    await tab("cloze").click();
    assert.equal(await page.locator(".question-box").count(), 10);
    assert.match(await tab("cloze").innerText(), /0\/10/);
    const bank = page.locator(".shared-bank");
    assert.match(await bank.locator("legend").innerText(), /A–O/);
    await question(26).locator('[data-letter="A"]').click();
    assert.match(await tab("cloze").innerText(), /1\/10/);
    assert.match(await bank.locator('[data-letter="A"]').innerText(), /26/);
    assert.equal(await bank.locator('[data-letter="A"]').isDisabled(), true);
    assert.equal(await question(27).locator('[data-letter="A"]').isDisabled(), true);
    await question(34).getByRole("button", { name: "第 34 题" }).click();
    const target = page.locator("[data-bank-target]");
    assert.match(await target.inputValue(), /:34$/);
    await bank.locator('[data-letter="B"]').click();
    assert.match(await bank.locator('[data-letter="B"]').innerText(), /34/);
    assert.match(await tab("cloze").innerText(), /2\/10/);
    const layout = await question(34).locator(".option-grid").evaluate((grid) => {
      const first = grid.firstElementChild;
      return { columns: getComputedStyle(grid).gridTemplateColumns.split(" ").length,
        reduction: 1 - grid.offsetHeight / (grid.children.length * (first.offsetHeight + 4)) };
    });
    assert.ok(layout.columns >= 3 && layout.reduction >= 0.70, JSON.stringify(layout));
    await tab("matching").click();
    assert.equal(await page.locator(".question-box").count(), 10);
    assert.equal(await question(36).locator(".option-grid").evaluate((grid) =>
      new Set([...grid.children].map((item) => item.offsetTop)).size), 1);
    assert.match(await question(36).locator(".option-btn").first().innerText(), /^A$/);
    await question(36).locator('[data-letter="A"]').click();
    assert.match(await page.locator('.shared-bank [data-letter="A"]').innerText(), /36/);
    assert.equal(await question(37).locator('[data-letter="A"]').isEnabled(), true);
    await tab("reading1").click();
    assert.equal(await page.locator(".question-box").count(), 5);
    const firstPassage = await page.locator("#passage-area").innerText();
    await tab("reading2").click();
    assert.equal(await page.locator(".question-box").count(), 5);
    assert.notEqual(await page.locator("#passage-area").innerText(), firstPassage);
    await tab("writing").click();
    assert.equal(await draft.inputValue(), "A draft that survives changing sections.");
    await tab("cloze").click();
    await page.reload({ waitUntil: "domcontentloaded" });
    await tab("cloze").waitFor();
    await active("cloze");

    const highlighted = await page.locator("#passage-area").evaluate((node) => {
      const range = document.createRange();
      range.setStart(node.firstChild, 0);
      range.setEnd(node.firstChild, 16);
      getSelection().removeAllRanges();
      getSelection().addRange(range);
      return range.toString();
    });
    await page.locator("#grab-selection-btn").click();
    await page.locator('[data-mark-color="yellow"]').click();
    await tab("reading2").click();
    await navigate(page, "错题拾遗", false);
    await page.locator("#mistake-paper").selectOption("2025-12-1");
    await page.getByRole("button", { name: "查看原题" }).first().click();
    await question(26).waitFor();
    await active("cloze");
    assert.match(await question(26).innerText(), /已作答/);
    await tab("reading2").click();
    await navigate(page, "错题拾遗", false);
    await page.locator('[data-mistakes-tab="phrases"]').click();
    await page.locator("[data-phrase-open]").first().click();
    await page.locator("#passage-area mark").filter({ hasText: highlighted }).waitFor();
    await active("cloze");
    await tab("reading2").click();
    await page.keyboard.press("Control+k");
    await page.locator("#command-query").fill("2025-12-1:cloze:34");
    await page.locator("#command-results [role=option]").first().click();
    await question(34).waitFor();
    await active("cloze");
    await page.getByRole("button", { name: "展开整卷" }).click();
    assert.equal(await page.locator(".question-box").count(), 55);
    await page.getByRole("button", { name: "返回分题" }).click();
    await active("cloze");
    assert.equal(await page.locator(".question-box").count(), 10);
    await tab("cloze").click();
    await page.evaluate(() => window.dispatchEvent(new Event("beforeprint")));
    assert.equal(await page.locator(".question-box").count(), 55);
    await page.evaluate(() => window.dispatchEvent(new Event("afterprint")));
    assert.equal(await page.locator(".question-box").count(), 10);
    await page.locator("#paper-picker").selectOption("2026-kaoyan-1");
    await tab("reading1-text_4").click();
    assert.equal(await page.locator(".question-box").count(), 5);
    assert.match(await page.locator("#passage-area").innerText(), /Tom Swetnam/);
    assert.deepEqual(errors, []);
    console.log("Workbench sections: compact options, reserved words, progress, drafts, navigation, highlights and print passed");
  } finally { await context.close(); }
}

async function checkListeningSources(browser, base, site) {
  const wav = listeningWav();
  site.listeningFixture = { wav, sha256: createHash("sha256").update(wav).digest("hex"),
    mode: "same-origin", defaultBase: "https://primary.example/" };
  const context = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const page = await context.newPage();
  const errors = [], attempted = [];
  let slowRequest, primaryAvailable = false;
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text() + " " + message.location().url);
  });
  await context.route("https://primary.example/**", (route) => {
    attempted.push("slow");
    if (primaryAvailable) return route.fulfill({ body: wav, contentType: "audio/wav",
      headers: { "Access-Control-Allow-Origin": "*" } });
    return new Promise((resolve) => { slowRequest = () => route.abort().catch(() => {}).finally(resolve); });
  });
  await context.route("https://*.cors.example/**", (route) => {
    const request = route.request();
    if (new URL(request.url()).hostname === "deny.cors.example" && request.resourceType() === "fetch") {
      return route.abort("failed"); // Simulate a browser rejecting body access while native media can stream the file.
    }
    return route.fulfill({ body: wav, contentType: "audio/wav", headers: { "Access-Control-Allow-Origin": "*" } });
  });
  page.on("request", (request) => {
    if (request.resourceType() === "media" && request.url().startsWith(base + "content/audio/")) attempted.push("same-origin");
  });
  const openAdvanced = async () => {
    await page.goto(base + "?page=settings");
    assert.equal(await page.locator("#settings-audio-base").isVisible(), false);
    await page.locator("#settings-advanced summary").click();
  };
  try {
    await page.clock.install();
    await page.goto(base + "?page=workbench");
    const status = page.locator("[data-media-status]");
    const audio = page.locator(".listening-panel audio");
    await status.filter({ hasText: "正在加载听力…" }).waitFor();
    await page.waitForFunction(() => document.querySelector("audio")?.currentSrc?.startsWith("https://primary.example/"));
    await page.clock.fastForward(7600);
    await audio.waitFor();
    assert.equal(await status.innerText(), "");
    assert.equal(await page.locator("[data-audio-open]").isVisible(), false);
    assert.deepEqual(attempted, ["slow", "same-origin"]);
    await audio.evaluate((element) => { element.muted = true; return element.play(); });
    await page.waitForFunction(() => JSON.parse(localStorage.getItem("verba-listening-preferred-node"))?.id === "same-origin");
    await page.locator("[data-audio-cache]").click();
    await page.locator("[data-audio-cache]").filter({ hasText: "已离线缓存" }).waitFor();
    assert.equal(await page.evaluate(async () => (await caches.keys()).filter((key) => key.startsWith("verba-folio-listening:")).length), 1);
    await page.locator("#paper-picker").selectOption("cet4-2025-12-sample");
    await audio.waitFor();
    assert.deepEqual(attempted, ["slow", "same-origin", "same-origin"]);

    await page.evaluate(() => navigator.serviceWorker.ready);
    await page.waitForFunction(() => navigator.serviceWorker.controller);
    await context.setOffline(true);
    await page.reload({ waitUntil: "domcontentloaded" });
    await status.filter({ hasText: "当前离线" }).waitFor();
    assert.equal(await page.locator("[data-audio-retry]").isVisible(), true);
    assert.equal(await page.locator("[data-audio-open]").isVisible(), true);
    assert.equal(await audio.isVisible(), false);
    await page.locator("#paper-picker").selectOption("cet6-2025-12-sample");
    await audio.waitFor();
    assert.match(await audio.getAttribute("src"), /^blob:/);
    await audio.evaluate((element) => { element.muted = true; return element.play(); });
    await page.waitForFunction(() => document.querySelector(".listening-panel audio")?.currentTime > 0);

    await openAdvanced();
    const usage = page.locator("#settings-audio-usage");
    await usage.filter({ hasText: "已缓存 1 套听力" }).waitFor();
    await page.locator("#settings-audio-clear").click();
    await usage.filter({ hasText: "已缓存 0 套听力" }).waitFor();
    await page.locator("#settings-audio-mirrors").fill("https://proxy.example/?url={url}\nhttps://other.example/");
    await page.locator("#settings-audio-save").click();
    assert.deepEqual(await page.evaluate(() => JSON.parse(localStorage.getItem("verba-listening-source")).mirrors),
      ["https://proxy.example/?url={url}", "https://other.example/"]);

    await context.setOffline(false);
    primaryAvailable = true;
    await page.goto(base + "?page=workbench");
    await audio.waitFor();
    assert.match(await audio.getAttribute("src"), /^https:\/\/primary\.example\//);
    assert.equal(await status.innerText(), "");
    await openAdvanced();
    await page.locator("#settings-audio-base").fill("https://deny.cors.example/");
    await page.locator("#settings-audio-save").click();
    await page.goto(base + "?page=workbench");
    await audio.waitFor();
    assert.match(await audio.getAttribute("src"), /^https:\/\/deny\.cors\.example\//);
    await audio.evaluate((element) => { element.muted = true; return element.play(); });
    await page.locator("[data-audio-cache]").click();
    await page.locator("[data-cache-note]").filter({ hasText: "可继续在线播放" }).waitFor();
    assert.equal(await audio.evaluate((element) => element.paused), false);

    await openAdvanced();
    await page.locator("#settings-audio-base").fill("https://allow.cors.example/");
    await page.locator("#settings-audio-save").click();
    await page.goto(base + "?page=workbench");
    await page.waitForFunction(() => {
      const element = document.querySelector(".listening-panel audio");
      return element?.currentSrc.startsWith("https://allow.cors.example/") && element.readyState >= 1;
    });
    await page.locator("[data-audio-cache]").click();
    await page.locator("[data-audio-cache]").filter({ hasText: "已离线缓存" }).waitFor();

    const invalidMedia = (route) => route.fulfill({ body: "Unavailable recording", contentType: "audio/wav" });
    await context.route(base + "content/audio/**", invalidMedia);
    await context.route("https://primary.example/**", invalidMedia);
    await context.route("https://bad.cors.example/**", invalidMedia);
    await context.route("https://github.com/dkvkvk/verba-folio/releases/**", invalidMedia);
    await openAdvanced();
    await page.locator("#settings-audio-base").fill("https://bad.cors.example/");
    await page.locator("#settings-audio-mirrors").fill("");
    await page.locator("#settings-audio-save").click();
    await page.goto(base + "?page=workbench");
    await page.locator("#paper-picker").selectOption("cet4-2025-12-sample");
    await status.filter({ hasText: "当前网络较慢" }).waitFor();
    assert.equal(await page.locator("[data-audio-retry]").isVisible(), true);
    assert.equal(await page.locator("[data-audio-open]").isVisible(), true);
    assert.equal(await audio.isVisible(), false);
    assert.deepEqual(errors.filter((error) => !(error.includes("deny.cors.example") && error.includes("net::ERR_FAILED"))), []);
    console.log("Listening sources: timed failover, node memory, CORS fallback, offline playback, cache controls and exhaustion passed");
  } finally {
    await slowRequest?.();
    await context.close();
    site.listeningFixture = null;
  }
}

async function checkPublicListeningSources(browser, base, site) {
  const wav = listeningWav();
  site.listeningFixture = { wav, sha256: createHash("sha256").update(wav).digest("hex"), mode: "release" };
  const context = await browser.newContext();
  const page = await context.newPage();
  const nodes = [];
  try {
    await context.route("**/*", (route) => {
      const request = route.request();
      if (request.resourceType() !== "media") return route.continue();
      const host = new URL(request.url()).hostname;
      nodes.push(host);
      return route.fulfill({ contentType: "audio/wav", body: host === "github.com" ? wav : "Unavailable recording" });
    });
    await page.goto(base + "?page=workbench");
    const audio = page.locator(".listening-panel audio");
    await audio.waitFor();
    assert.deepEqual(nodes, ["gh-proxy.com", "ghfast.top", "github.com"]);
    assert.equal(await page.locator("[data-media-status]").innerText(), "");
    assert.equal(await page.locator("[data-audio-open]").isVisible(), false);
    assert.equal(await page.evaluate(() => localStorage.getItem("verba-listening-source")), null);
    console.log("Listening sources: public release plays after default mirrors with zero configuration");
  } finally {
    await context.close();
    site.listeningFixture = null;
  }
}

async function main() {
  const site = server();
  let browser;
  try {
    await new Promise((ready, fail) => { site.once("error", fail); site.listen(0, "127.0.0.1", ready); });
    const engine = process.env.PLAYWRIGHT_ENGINE === "webkit" ? webkit : chromium;
    browser = await engine.launch({ headless: true,
      channel: engine === chromium ? process.env.PLAYWRIGHT_CHROMIUM_CHANNEL : undefined,
      executablePath: engine === chromium ? process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE || undefined : undefined });
    const base = "http://127.0.0.1:" + site.address().port + "/";
    if (process.argv.includes("--direct-assets")) {
      await checkDirectAssets(browser, base);
      await checkSections(browser, base);
      return;
    }
    if (process.argv.includes("--listening-sources")) {
      await checkListeningSources(browser, base, site);
      await checkPublicListeningSources(browser, base, site);
      return;
    }
    await run(browser, base, { width: 1366, height: 850 });
    await run(browser, base, { width: 360, height: 780 }, true);
    await run(browser, base, { width: 375, height: 780 }, true);
    await checkVersion28(browser, base, { width: 1366, height: 850 }, false);
    await checkVersion28(browser, base, { width: 360, height: 780 }, true);
    await checkVersion28(browser, base, { width: 375, height: 780 }, true);
    await checkShellUpdate(browser, base, site);
    await checkVersion29(browser, base, { width: 1366, height: 850 }, false);
    await checkVersion29(browser, base, { width: 360, height: 780 }, true);
    await checkVersion30Part1(browser, base, { width: 1366, height: 850 }, false);
    await checkVersion30Part1(browser, base, { width: 360, height: 780 }, true);
    await checkVersion30Sprint(browser, base, { width: 1366, height: 850 }, false);
    await checkVersion30Sprint(browser, base, { width: 360, height: 780 }, true);
    await checkVersion31(browser, base, { width: 1366, height: 850 }, false);
    await checkVersion31(browser, base, { width: 360, height: 780 }, true);
    await checkVersion32(browser, base, site, { width: 1366, height: 850 }, false);
    await checkVersion32(browser, base, site, { width: 360, height: 780 }, true);
    await checkVersion33(browser, base, { width: 1366, height: 850 }, false);
    await checkVersion33(browser, base, { width: 360, height: 780 }, true);
    await checkVersion34(browser, base, { width: 1366, height: 850 }, false);
    await checkVersion34(browser, base, { width: 360, height: 780 }, true);
    await checkStorageRecovery(browser, base);
    await checkBackupPassphraseDialog(browser, base);
    await checkListeningSources(browser, base, site);
    await checkPublicListeningSources(browser, base, site);
  } finally {
    if (browser) await browser.close();
    if (site.listening) await new Promise((resolve) => site.close(resolve));
  }
}

main().catch((error) => { console.error(error); process.exitCode = 1; });
