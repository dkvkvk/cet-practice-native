// IndexedDB holds the original dictionary JSON, independently of the synchronized study data.
(function () {
  "use strict";

  const core = window.VerbaVocabCore;
  const STORE = "books";
  const CATALOG_KEY = "verba-folio-dicts-catalog";
  let opening;
  let catalogRequest;

  function database() {
    if (!opening) {
      opening = new Promise((resolve, reject) => {
        const request = indexedDB.open("verba-folio-dictionaries", 1);
        request.onupgradeneeded = () => request.result.createObjectStore(STORE);
        request.onsuccess = () => {
          const db = request.result;
          db.onversionchange = () => { db.close(); opening = null; };
          resolve(db);
        };
        request.onerror = () => reject(request.error);
      }).catch((error) => {
        opening = null;
        throw error;
      });
    }
    return opening;
  }

  async function access(mode, action) {
    const db = await database();
    return new Promise((resolve, reject) => {
      const transaction = db.transaction(STORE, mode);
      const request = action(transaction.objectStore(STORE));
      transaction.oncomplete = () => resolve(request.result);
      transaction.onabort = () => reject(transaction.error || request.error || new Error("词书缓存已中断。"));
    });
  }

  function validate(raw, bookId) {
    return core.dictionaryWords(JSON.parse(raw.replace(/^\uFEFF/, "")), bookId);
  }

  async function fetchText(url) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 12000);
    try {
      const response = await fetch(url, { signal: controller.signal, credentials: "omit" });
      if (!response.ok) throw new Error("HTTP " + response.status);
      if (Number(response.headers.get("Content-Length")) > core.MAX_DICT_BYTES) {
        throw new Error("词书文件超过 12 MiB。");
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8", { fatal: true });
      const parts = [];
      let size = 0;
      while (true) {
        const result = await reader.read();
        if (result.done) break;
        size += result.value.byteLength;
        if (size > core.MAX_DICT_BYTES) {
          controller.abort();
          throw new Error("词书文件超过 12 MiB。");
        }
        parts.push(decoder.decode(result.value, { stream: true }));
      }
      parts.push(decoder.decode());
      return parts.join("");
    } finally {
      clearTimeout(timeout);
    }
  }

  function catalog() {
    if (!catalogRequest) {
      catalogRequest = fetchText("./dicts-catalog.json").then((raw) => {
        const index = parseCatalog(raw);
        try { localStorage.setItem(CATALOG_KEY, raw); } catch {}
        return index;
      }).catch((error) => {
        catalogRequest = null;
        try {
          const cached = localStorage.getItem(CATALOG_KEY);
          if (cached) return parseCatalog(cached);
        } catch {}
        throw error;
      });
    }
    return catalogRequest;
  }

  function parseCatalog(raw) {
    const rows = raw.length <= 32768 ? JSON.parse(raw) : null;
    if (!Array.isArray(rows) || !rows.length || rows.length > 64 || rows.some((row) =>
      !core.isObject(row) || !core.validBookId(row.id) || typeof row.name !== "string" || typeof row.category !== "string" ||
      typeof row.description !== "string" || !Number.isInteger(row.length) || row.length < 1 || row.length > core.MAX_WORDS ||
      typeof row.url !== "string" || !row.url.startsWith("https://"))) {
      throw new Error("精选词库目录格式无效。");
    }
    return rows;
  }

  async function store(id, raw, words) {
    try {
      await access("readwrite", (books) => books.put(raw, id));
      return { words, cached: true };
    } catch {
      return { words, cached: false };
    }
  }

  async function openBook(book, mirror = "", replace = false) {
    if (!core.validBookId(book.id)) throw new Error("词书编号无效。");
    if (!replace) {
      try {
        const raw = await access("readonly", (books) => books.get(book.id));
        if (typeof raw === "string") return { words: validate(raw, book.id), cached: true };
      } catch {
        // A bad cache should not prevent downloading a new copy.
      }
    }
    if (!book.url) throw new Error("本地词书需在此设备重新导入原始 JSON。");
    let failure;
    for (const url of core.sourceUrls(book, mirror)) {
      try {
        const raw = await fetchText(url);
        return await store(book.id, raw, validate(raw, book.id));
      } catch (error) {
        failure = error;
      }
    }
    throw new Error("无法下载词书。请检查连接、镜像地址或导入本地 JSON。" +
      (failure && failure.name !== "AbortError" ? failure.message : ""));
  }

  async function importFile(file) {
    if (file.size > core.MAX_DICT_BYTES) throw new Error("词书文件超过 12 MiB。");
    const raw = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
    const words = validate(raw);
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(core.canonicalBook(words)));
    const id = "local-" + Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
    const book = {
      id, name: core.textField(file.name.replace(/\.json$/i, ""), 120) || "本地词书",
      length: words.length, category: "本地词书",
    };
    words.forEach((entry) => { entry.book_id = id; });
    return { book, ...(await store(id, raw, words)) };
  }

  function cachedIds() {
    return access("readonly", (books) => books.getAllKeys()).catch(() => []);
  }

  window.VerbaDicts = { catalog, openBook, importFile, cachedIds };
})();
