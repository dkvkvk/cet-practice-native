// IndexedDB holds the original dictionary JSON, independently of the synchronized study data.
(function () {
  "use strict";

  const core = window.VerbaVocabCore;
  const STORE = "books";
  const CATALOG_KEY = "verba-folio-dicts-catalog";
  const SHA256_ROUND = new Uint32Array([
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5,
    0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174,
    0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967,
    0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85,
    0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3,
    0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
  ]);
  let opening;
  let catalogRequest;
  const recentIndexes = new Map();
  let recentSize = 0;

  function dropIndex(id) {
    recentSize -= recentIndexes.get(id)?.raw.length || 0;
    recentIndexes.delete(id);
  }

  function indexBook(id, raw, words) {
    const saved = recentIndexes.get(id);
    const index = saved?.raw === raw ? saved : { raw, rows: words || validate(raw, id) };
    dropIndex(id);
    recentIndexes.set(id, index);
    recentSize += raw.length;
    while (recentIndexes.size > 12 || recentSize > 12 * 1024 * 1024) {
      dropIndex(recentIndexes.keys().next().value);
    }
    return index;
  }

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

  async function fetchText(url, onProgress = () => {}) {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 12000);
    try {
      const response = await fetch(url, { signal: controller.signal, credentials: "omit" });
      if (!response.ok) throw new Error("HTTP " + response.status);
      const total = Number(response.headers.get("Content-Length")) || 0;
      if (total > core.MAX_DICT_BYTES) {
        throw new Error("词书文件超过 12 MiB。");
      }
      const reader = response.body.getReader();
      const decoder = new TextDecoder("utf-8", { fatal: true });
      const parts = [];
      let size = 0;
      let nextProgress = 0;
      while (true) {
        const result = await reader.read();
        if (result.done) break;
        size += result.value.byteLength;
        if (size > core.MAX_DICT_BYTES) {
          controller.abort();
          throw new Error("词书文件超过 12 MiB。");
        }
        parts.push(decoder.decode(result.value, { stream: true }));
        if (size >= nextProgress) {
          onProgress(size, total);
          nextProgress = size + 64 * 1024;
        }
      }
      parts.push(decoder.decode());
      onProgress(size, total || size);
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
        const cached = cachedCatalog();
        if (cached.length) return cached;
        throw error;
      });
    }
    return catalogRequest;
  }

  function cachedCatalog() {
    try {
      const cached = localStorage.getItem(CATALOG_KEY);
      if (cached) return parseCatalog(cached);
    } catch {}
    return [];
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
      indexBook(id, raw, words);
      return { words, cached: true };
    } catch {
      return { words, cached: false };
    }
  }

  async function loadCached(id) {
    if (!core.validBookId(id)) throw new Error("词书编号无效。");
    const raw = await access("readonly", (books) => books.get(id));
    return typeof raw === "string" ? { words: indexBook(id, raw).rows, cached: true } : null;
  }

  const LEXICAL_FIELDS = ["meaning", "usphone", "ukphone"];

  function fillWord(result, row) {
    if (row) for (const field of LEXICAL_FIELDS) if (!result[field] && row[field]) result[field] = row[field];
    return result;
  }

  async function similarCachedTerms(term) {
    const ids = await access("readonly", (books) => books.getAllKeys());
    const matches = await Promise.all(ids.filter(core.validBookId).map(async (id) => {
      try {
        const raw = await access("readonly", (books) => books.get(id));
        if (typeof raw !== "string") return [];
        const index = indexBook(id, raw);
        index.shape ||= core.shapeIndex(index.rows);
        return core.similarWords(term, index.shape);
      }
      catch { return []; }
    }));
    return core.similarWords(term, matches.flat());
  }

  async function lookupCachedTerm(term, result = { term }) {
    const key = core.wordKey(term);
    const ids = await access("readonly", (books) => books.getAllKeys());
    for (const id of ids) {
      if (LEXICAL_FIELDS.every((field) => result[field])) break;
      try {
        if (!core.validBookId(id)) continue;
        const raw = await access("readonly", (books) => books.get(id));
        if (typeof raw !== "string") continue;
        const index = indexBook(id, raw);
        index.words ||= new Map(index.rows.map((row) => [core.wordKey(row.term), row]));
        fillWord(result, index.words.get(key));
      } catch { /* A stale cached book can be skipped. */ }
    }
    return LEXICAL_FIELDS.some((field) => result[field]) ? result : null;
  }

  async function lookupLocalTerm(term, vocabulary, onPersonal = () => {}, findCached = lookupCachedTerm) {
    const key = core.wordKey(term);
    const personal = vocabulary.find((row) => core.wordKey(row.term) === key);
    const result = fillWord({ term }, personal);
    if (personal) onPersonal(result);
    if (LEXICAL_FIELDS.every((field) => result[field])) return result;
    try {
      return fillWord(result, await findCached(term, { ...result }));
    } catch {
      return result;
    }
  }

  async function openBook(book, mirror = "", replace = false, onProgress = () => {}) {
    if (!core.validBookId(book.id)) throw new Error("词书编号无效。");
    const { directory, single } = core.parseMirror(mirror);
    if (!replace && !single) {
      try {
        const found = await loadCached(book.id);
        if (found) return found;
      } catch {
        // A bad cache should not prevent downloading a new copy.
      }
    }
    if (!book.url) throw new Error("本地词书需在此设备重新导入原始 JSON。");
    let failure;
    const urls = single ? [single] : [
      ...(directory ? core.sourceUrls(book, directory) : []),
      ...(window.VerbaAssetsConfig?.dicts ? ["./content/dicts/" + encodeURIComponent(book.id) + ".json"] : []),
      ...core.sourceUrls(book, ""),
    ];
    for (const [index, url] of [...new Set(urls)].entries()) {
      try {
        const progress = (bytes, total) => onProgress({ bytes, total, source: index + 1 });
        progress(0, 0);
        const raw = await fetchText(url, progress);
        return await store(book.id, raw, validate(raw, book.id));
      } catch (error) {
        failure = error;
      }
    }
    throw new Error("无法下载词书。请检查连接、镜像地址或导入本地 JSON。" +
      (failure && failure.name !== "AbortError" ? failure.message : ""));
  }

  function sha256Fallback(bytes) {
    const padded = new Uint8Array(Math.ceil((bytes.length + 9) / 64) * 64);
    padded.set(bytes);
    padded[bytes.length] = 0x80;
    const data = new DataView(padded.buffer);
    const bitLength = bytes.length * 8;
    data.setUint32(padded.length - 8, Math.floor(bitLength / 0x100000000));
    data.setUint32(padded.length - 4, bitLength);
    const hash = new Uint32Array([0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a,
      0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19]);
    const words = new Uint32Array(64);
    const rotate = (word, shift) => (word >>> shift) | (word << (32 - shift));
    for (let block = 0; block < padded.length; block += 64) {
      for (let i = 0; i < 16; i += 1) words[i] = data.getUint32(block + i * 4);
      for (let i = 16; i < 64; i += 1) {
        const x = words[i - 15], y = words[i - 2];
        const sigmaX = rotate(x, 7) ^ rotate(x, 18) ^ (x >>> 3);
        const sigmaY = rotate(y, 17) ^ rotate(y, 19) ^ (y >>> 10);
        words[i] = words[i - 16] + sigmaX + words[i - 7] + sigmaY;
      }
      let [a, b, c, d, e, f, g, h] = hash;
      for (let i = 0; i < 64; i += 1) {
        const sumE = rotate(e, 6) ^ rotate(e, 11) ^ rotate(e, 25);
        const sumA = rotate(a, 2) ^ rotate(a, 13) ^ rotate(a, 22);
        const choose = (e & f) ^ (~e & g);
        const majority = (a & b) ^ (a & c) ^ (b & c);
        const first = (h + sumE + choose + SHA256_ROUND[i] + words[i]) >>> 0;
        const second = (sumA + majority) >>> 0;
        h = g; g = f; f = e; e = (d + first) >>> 0;
        d = c; c = b; b = a; a = (first + second) >>> 0;
      }
      const state = [a, b, c, d, e, f, g, h];
      for (let i = 0; i < state.length; i += 1) hash[i] += state[i];
    }
    return Array.from(hash, (word) => word.toString(16).padStart(8, "0")).join("");
  }

  async function localBookId(words, subtle = window.crypto && window.crypto.subtle) {
    const bytes = new TextEncoder().encode(core.canonicalBook(words));
    if (!subtle) return "local-" + sha256Fallback(bytes);
    const digest = await subtle.digest("SHA-256", bytes);
    return "local-" + Array.from(new Uint8Array(digest), (byte) => byte.toString(16).padStart(2, "0")).join("");
  }

  async function importFile(file) {
    if (file.size > core.MAX_DICT_BYTES) throw new Error("词书文件超过 12 MiB。");
    const raw = new TextDecoder("utf-8", { fatal: true }).decode(await file.arrayBuffer());
    const words = validate(raw);
    const id = await localBookId(words);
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

  window.VerbaDicts = { catalog, cachedCatalog, openBook, loadCached, importFile, cachedIds, localBookId, similarCachedTerms, lookupCachedTerm, lookupLocalTerm };
})();
