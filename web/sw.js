/* Pages stamps SHELL_REVISION with a digest of the deployed assets. */
const SHELL_REVISION = "web-assets-brand-icon-dev";
const scope = self.registration.scope;
const cachePrefix = "verba-folio-shell:" + scope + ":";
const cacheName = cachePrefix + SHELL_REVISION;
const contentCache = "verba-folio-content:" + scope;
const shellFiles = [
  "index.html", "styles-tokens.css", "styles-base.css", "styles.css", "styles-responsive.css",
  "app-icon-32.png", "manifest.webmanifest", "app-icon-192.png", "app-icon-512.png",
  "sample-papers.js", "paper.schema.json", "vocab-core.js", "study-tools.js", "paper-builder.js", "vocab-study.js", "dicts-store.js", "dicts-catalog.json",
  "writing.js", "writing-guide.json", "writing-tasks.json", "assets-config.js", "web-content.js", "date-field.js", "listening-manifest.json",
  "vocab-audio.js", "ambient-audio.js", "experience.js", "focus-timer.js", "palette.js", "listening.js", "assistant.js",
  "sync-envelope.js", "sync-merge.js", "sync-providers.js", "sync.js", "sync-page.js", "state-storage.js",
  "highlights.js", "word-collector.js", "vocab-library.js", "vocab-quick.js", "workbench-reading.js", "workbench-writing.js", "workbench-page.js",
  "vocab-sheets.js", "vocab-books.js", "vocab-typing.js", "vocab-page.js", "guide.js",
  "app-appearance.js", "app-router.js", "app-review.js", "app-analytics.js", "app-assistant.js", "app.js",
];
const urlFor = (path) => new URL(path, scope).href;
const shellUrls = new Set([...shellFiles, "words.tsv"].map(urlFor));

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(cacheName);
    await cache.addAll(shellFiles.map((path) => new Request(urlFor(path), { cache: "reload" })));
    // Local copies of web/ may omit the starter list shipped by Pages.
    try {
      await cache.add(new Request(urlFor("words.tsv"), { cache: "reload" }));
    } catch { /* The shell also works with an empty vocabulary. */ }
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const keys = await caches.keys();
    await Promise.all(keys.filter((key) => key.startsWith(cachePrefix) && key !== cacheName)
      .map((key) => caches.delete(key)));
    await self.clients.claim();
  })());
});

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET" || request.headers.has("Range")) return;
  const url = new URL(request.url);
  const contentRoot = urlFor("content/");
  if (url.href.startsWith(contentRoot) && !url.href.startsWith(urlFor("content/audio/"))) {
    event.respondWith((async () => {
      const cache = await caches.open(contentCache).catch(() => null);
      const cached = await cache?.match(request).catch(() => null);
      if (cached) return cached;
      const response = await fetch(request);
      if (response.ok && response.status === 200) await cache?.put(request, response.clone()).catch(() => {});
      return response;
    })());
    return;
  }
  url.search = "";
  const navigation = request.mode === "navigate" && (url.href === scope || url.href === urlFor("index.html"));
  if (!navigation && !shellUrls.has(url.href)) return;
  // Serve the current shell while checking for an entire new build in the background.
  if (navigation) event.waitUntil(self.registration.update().catch(() => {}));
  event.respondWith((async () => {
    return (await caches.match(navigation ? urlFor("index.html") : url.href, { cacheName })) || fetch(request);
  })());
});
