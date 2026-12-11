// Public Web sync API, backup validation and sync scheduling state.
(function () {
  // Existing Node checks and the desktop protocol bridge load this entry point directly.
  if (typeof module === "object" && module.exports) {
    require("./sync-envelope.js");
    require("./sync-merge.js");
    require("./sync-providers.js");
  }
  const { SYNC_FORMAT, LAN_FORMAT, ENCRYPTED_FORMAT, MAX_BACKUP_BYTES,
    encryptPayload, decryptPayload } = window.VerbaSyncEnvelope;
  const { NATIVE_TABLES, normalizeSnapshot, normalizeWebRecords, wordContexts, ...merge } = window.VerbaSyncMerge;
  const providers = window.VerbaSyncProviders;
  const skills = window.VerbaVocabStudy;
  const core = window.VerbaVocabCore;

  function validateNativeArchive(study) {
    if (!core.isObject(study) || study.format !== "cet6-backup" || study.version !== 1) {
      throw new Error("桌面练习记录 study 格式无效。");
    }
    for (const field of NATIVE_TABLES) {
      if (field === "text_marks" && !(field in study)) continue;
      const rows = study[field];
      if (!Array.isArray(rows) || rows.some((row) => !core.isObject(row))) {
        throw new Error("桌面练习记录 study." + field + " 格式无效。");
      }
      if (field === "sessions") {
        if (rows.some((row) => !Number.isInteger(row.id) || row.id < 1 || typeof row.paper_key !== "string")) {
          throw new Error("桌面练习会话的编号或试卷格式无效。");
        }
      } else if (field !== "text_marks" && rows.some((row) => typeof row.uid !== "string" || !row.uid)) {
        throw new Error("桌面练习记录 study." + field + " 含无效题目标识。");
      }
    }
  }

  function validateBackupObject(raw) {
    if (raw?.format === "cet6-backup") raw = { format: LAN_FORMAT, study: raw, vocabulary: [] };
    else if (raw?.format === "cet-practice-qt-backup") raw = { ...raw, format: LAN_FORMAT };
    if (!core.isObject(raw) || ![SYNC_FORMAT, LAN_FORMAT].includes(raw.format)) throw new Error("无法识别学习档案格式。");
    let snap = raw.format === SYNC_FORMAT ? raw.snapshot : raw;
    if (!core.isObject(snap) || snap.format !== LAN_FORMAT || !Array.isArray(snap.vocabulary) || snap.vocabulary.length > 30000) {
      throw new Error("学习档案缺少有效的 snapshot 或 vocabulary。");
    }
    if (!("vocab_study" in snap) && "vocab_study" in raw) snap = { ...snap, vocab_study: raw.vocab_study };
    for (const [index, row] of snap.vocabulary.entries()) {
      if (!core.isObject(row) || !core.normalizeWord(row) || (row.meaning !== undefined && typeof row.meaning !== "string") ||
          ["stage", "due", "updated_at", "reviewed_at"].some((field) => field in row && !Number.isFinite(row[field])) ||
          ("book_id" in row && !core.validBookId(row.book_id)) ||
          ("contexts" in row && (!Array.isArray(row.contexts) || row.contexts.some((item) => wordContexts([item]).length !== 1)))) {
        throw new Error("vocabulary[" + index + "] 格式无效。");
      }
      skills.cardMistakes(row, true);
    }
    if (snap.study !== null) validateNativeArchive(snap.study);
    normalizeSnapshot(snap, true);
    normalizeWebRecords(raw.web_records, true);
    return raw;
  }

  function parseBackupJson(text) {
    if (new TextEncoder().encode(text).byteLength > MAX_BACKUP_BYTES) throw new Error("备份文件超过 32 MiB。");
    try { return JSON.parse(text.replace(/^\uFEFF/, "")); }
    catch { throw new Error("文件不是有效的 JSON。"); }
  }

  function parseBackup(text) {
    return validateBackupObject(parseBackupJson(text));
  }

  async function serializeBackupAsync(payload, passphrase = "") {
    if (!passphrase) return JSON.stringify(payload, null, 2);
    const envelope = await encryptPayload(payload, passphrase, MAX_BACKUP_BYTES);
    return JSON.stringify(envelope, null, 2);
  }

  async function parseBackupAsync(text, passphrase = "") {
    let raw = parseBackupJson(text);
    if (raw?.format === ENCRYPTED_FORMAT) raw = await decryptPayload(raw, passphrase, MAX_BACKUP_BYTES);
    return validateBackupObject(raw);
  }

  function trackChanges(cloud, before, after) {
    if (before !== after) cloud.revision = (cloud.revision || 0) + 1;
  }

  function markSynced(cloud, target, revision, at) {
    if (target) cloud.checkpoints = { ...cloud.checkpoints, [target]: { revision, at } };
  }

  function hasUnsynced(cloud, target) {
    return !!target && (cloud.revision || 0) > (cloud.checkpoints?.[target]?.revision || 0);
  }

  function createSyncGate(clock = () => Date.now(), cooldown = 30000) {
    let busy = false, last = -Infinity;
    return {
      get busy() { return busy; },
      delay: () => Math.max(0, cooldown - (clock() - last)),
      begin(automatic = false) {
        if (busy || (automatic && clock() - last < cooldown)) return false;
        busy = true;
        last = clock();
        return true;
      },
      finish() { busy = false; },
    };
  }

  function buildPayload(snapshot, webRecords, userLogin) {
    return {
      format: SYNC_FORMAT,
      lan_format: LAN_FORMAT,
      updated_at: Math.floor(Date.now() / 1000),
      client: "web",
      user: userLogin || "",
      version: "3.5.1",
      snapshot: normalizeSnapshot(snapshot),
      web_records: normalizeWebRecords(webRecords),
    };
  }

  window.VerbaSync = {
    SYNC_FORMAT, LAN_FORMAT, ENCRYPTED_FORMAT, encryptPayload, decryptPayload,
    ...providers, ...merge, normalizeSnapshot, normalizeWebRecords, wordContexts,
    parseBackup, serializeBackupAsync, parseBackupAsync, buildPayload,
    trackChanges, markSynced, hasUnsynced, createSyncGate,
  };
})();
