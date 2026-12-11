// Sync wire constants, serialization and authenticated encryption.
(function () {
  const SYNC_FORMAT = "verba-folio-sync-1";
  const LAN_FORMAT = "cet-lan-snapshot-1";
  const MAX_CLOUD_BYTES = 9 * 1024 * 1024;
  const MAX_BACKUP_BYTES = 32 * 1024 * 1024;
  const skills = window.VerbaVocabStudy;
  const core = window.VerbaVocabCore;

  function serializeForCloud(payload, maxBytes = MAX_CLOUD_BYTES) {
    const study = payload.snapshot && payload.snapshot.vocab_study;
    if (study) skills.checkSyncStudy(study);
    for (const row of payload.snapshot?.vocabulary || []) if (Object.hasOwn(row, "tags")) core.normalizeTags(row.tags, true);
    const text = JSON.stringify(payload);
    if (new TextEncoder().encode(text).byteLength > maxBytes) {
      throw new Error(maxBytes === MAX_CLOUD_BYTES ? "云端同步文件超过 9 MiB，请使用文件备份。" : "备份文件超过 32 MiB。");
    }
    return text;
  }

  function bytesToBase64(bytes) {
    let binary = "";
    const chunk = 0x8000;
    for (let i = 0; i < bytes.length; i += chunk) {
      binary += String.fromCharCode(...bytes.subarray(i, i + chunk));
    }
    return btoa(binary);
  }

  function utf8ToBase64(text) { return bytesToBase64(new TextEncoder().encode(text)); }

  function base64ToBytes(b64) {
    const clean = (b64 || "").replace(/\s+/g, "");
    const binary = atob(clean);
    const bytes = new Uint8Array(binary.length);
    for (let i = 0; i < binary.length; i++) {
      bytes[i] = binary.charCodeAt(i);
    }
    return bytes;
  }

  function base64ToUtf8(b64) { return new TextDecoder("utf-8").decode(base64ToBytes(b64)); }

  const ENCRYPTED_FORMAT = "verba-folio-encrypted-1";
  const KDF = "PBKDF2-SHA256", ITERATIONS = 210000, CIPHER = "AES-256-GCM";

  function requireCrypto() {
    if (!globalThis.crypto?.subtle || !globalThis.crypto?.getRandomValues) {
      throw new Error("当前环境不支持 Web Crypto。请使用 HTTPS 或本机安全页面进行加密同步。");
    }
    return globalThis.crypto;
  }

  async function syncKey(crypto, passphrase, salt) {
    const key = await crypto.subtle.importKey("raw", new TextEncoder().encode(passphrase), "PBKDF2", false, ["deriveKey"]);
    return crypto.subtle.deriveKey({ name: "PBKDF2", hash: "SHA-256", salt, iterations: ITERATIONS },
      key, { name: "AES-GCM", length: 256 }, false, ["encrypt", "decrypt"]);
  }

  async function encryptPayload(payload, passphrase, maxBytes = MAX_CLOUD_BYTES) {
    if (!passphrase) return payload;
    const crypto = requireCrypto();
    const salt = crypto.getRandomValues(new Uint8Array(16));
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const key = await syncKey(crypto, passphrase, salt);
    const data = new TextEncoder().encode(serializeForCloud(payload, maxBytes));
    const encrypted = await crypto.subtle.encrypt({ name: "AES-GCM", iv, tagLength: 128 }, key, data);
    const envelope = { format: ENCRYPTED_FORMAT, version: 1, kdf: KDF, iterations: ITERATIONS,
      salt: bytesToBase64(salt), cipher: CIPHER, iv: bytesToBase64(iv), ciphertext: bytesToBase64(new Uint8Array(encrypted)) };
    serializeForCloud(envelope, maxBytes);
    return envelope;
  }

  async function decryptPayload(payload, passphrase, maxBytes = MAX_CLOUD_BYTES) {
    if (payload?.format !== ENCRYPTED_FORMAT) return payload;
    if (!passphrase) throw new Error("云端档案已加密，请填写同步口令。");
    const crypto = requireCrypto();
    const invalid = () => new Error("云端加密信封格式无效或版本不受支持。");
    if (payload.version !== 1 || payload.kdf !== KDF || payload.iterations !== ITERATIONS || payload.cipher !== CIPHER) throw invalid();
    const decode = (base64, max) => {
      if (typeof base64 !== "string" || base64.length > max || !/^[A-Za-z0-9+/]+={0,2}$/.test(base64) || base64.length % 4) throw invalid();
      const bytes = base64ToBytes(base64);
      if (bytesToBase64(bytes) !== base64) throw invalid();
      return bytes;
    };
    const salt = decode(payload.salt, 24);
    const iv = decode(payload.iv, 16);
    const ciphertext = decode(payload.ciphertext, maxBytes);
    if (salt.length !== 16 || iv.length !== 12 || ciphertext.length < 16) throw invalid();
    const key = await syncKey(crypto, passphrase, salt);
    let clear;
    try { clear = await crypto.subtle.decrypt({ name: "AES-GCM", iv, tagLength: 128 }, key, ciphertext); }
    catch { throw new Error("同步口令错误，或云端加密档案已损坏。"); }
    let decoded;
    try { decoded = parseRemoteJSON(new TextDecoder("utf-8", { fatal: true }).decode(clear)); }
    catch { throw invalid(); }
    if (!decoded || decoded.format === ENCRYPTED_FORMAT) throw invalid();
    return decoded;
  }

  function parseRemoteJSON(text) {
    if (!text.trim()) return null;
    let data;
    try { data = JSON.parse(text); } catch { throw new Error("云端同步文件不是有效的 JSON。"); }
    if (!core.isObject(data)) throw new Error("云端同步数据格式无效。");
    return data;
  }

  window.VerbaSyncEnvelope = {
    SYNC_FORMAT, LAN_FORMAT, ENCRYPTED_FORMAT, MAX_BACKUP_BYTES,
    serializeForCloud, utf8ToBase64, base64ToUtf8, parseRemoteJSON,
    requireCrypto, encryptPayload, decryptPayload,
  };
})();
