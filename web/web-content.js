(function (root) {
  "use strict";

  const paperId = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/;
  const examIds = new Set(["cet4", "cet6", "kaoyan"]);
  const imagePath = /^\.\/content\/images\/[\w.-]+\.(?:png|jpe?g|gif|webp)$/i;
  const validEntry = (row) => row && paperId.test(row.paper_key || "") && examIds.has(row.exam) && typeof row.title === "string";

  function create({ enabled, revision, fetchAsset = (path) => fetch(path, { signal: AbortSignal.timeout(12000) }), cache = async () =>
    root.caches?.open("verba-folio-content:" + new URL("./", location.href).href) } = {}) {
    const catalog = new Map();
    const loaded = new Map();
    const legacy = new Map();
    const pending = new Map();
    let index;

    async function request(path, validate, cachedOnly = false) {
      const storage = await cache().catch(() => null);
      let response = await storage?.match(path).catch(() => null);
      if (!response && !cachedOnly && root.navigator?.onLine !== false) response = await fetchAsset(path);
      if (!response?.ok) throw new Error("素材尚未缓存或网络不可用。");
      const data = await response.clone().json();
      if (!validate(data)) {
        await storage?.delete(path).catch(() => {});
        throw new Error("素材格式有误。");
      }
      if (!cachedOnly) await storage?.put(path, response).catch(() => {});
      return data;
    }

    function loadIndex() {
      if (!enabled) return Promise.resolve([]);
      index ||= request("./content/papers-index.json", (data) =>
        Array.isArray(data) && data.every((row) => validEntry(row) && Number.isInteger(row.count))).then((rows) => {
        for (const row of rows) catalog.set(row.paper_key, { ...row, online: true, questions: [] });
        return rows;
      }).catch(() => { index = null; return []; });
      return index;
    }

    function loadPaper(key, cachedOnly = false) {
      if (loaded.has(key)) return Promise.resolve(loaded.get(key));
      if (!catalog.has(key)) return Promise.reject(new Error("找不到这套真题。"));
      if (!cachedOnly && pending.has(key)) return pending.get(key);
      const path = "./content/papers/" + key + ".json";
      const valid = (data) =>
        validEntry(data) && data.paper_key === key && typeof data.passage === "string" &&
        Array.isArray(data.questions) && Array.isArray(data.tasks);
      const readPaper = () => revision
        ? request(path + "?v=" + encodeURIComponent(revision), (data) => valid(data) && Array.isArray(data.sections), cachedOnly)
        : request(path, valid, cachedOnly);
      const job = (revision ? readPaper().catch(() => request(path, valid, true)) : readPaper()).then((paper) => {
        if (cachedOnly && revision && !paper.sections) {
          if (!loaded.has(key)) legacy.set(key, { ...paper, online: true });
          return paper;
        }
        legacy.delete(key);
        loaded.set(key, paper);
        if (!cachedOnly) {
          const images = [...(paper.images || []), ...paper.tasks.flatMap((task) => task.images || [])];
          for (const path of new Set(images.filter((image) => imagePath.test(image)))) {
            cache().catch(() => null).then(async (storage) => {
              if (!storage || root.navigator?.onLine === false || await storage.match(path)) return;
              const response = await fetchAsset(path);
              if (response.ok) await storage.put(path, response);
            }).catch(() => {});
          }
        }
        return paper;
      }).finally(() => { if (!cachedOnly) pending.delete(key); });
      if (!cachedOnly) pending.set(key, job);
      return job;
    }

    const get = (key) => loaded.get(key) || legacy.get(key) || catalog.get(key);
    return { loadIndex, loadPaper, entries: () => [...catalog.keys()].map(get), get };
  }

  function imagesMarkup(images, escapeHtml, alt = "真题附图") {
    return (images || []).filter((path) => imagePath.test(path)).map((path) =>
      `<img class="paper-image" src="${escapeHtml(path)}" alt="${alt}" decoding="async">`).join("");
  }

  root.VerbaWebContent = { create, imagesMarkup };
})(typeof window === "undefined" ? globalThis : window);
