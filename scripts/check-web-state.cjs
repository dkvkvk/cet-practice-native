const assert = require("node:assert/strict");
const test = require("node:test");
const { readFileSync, readdirSync } = require("node:fs");
const { join } = require("node:path");

global.window = globalThis;
for (const file of ["vocab-core", "vocab-study", "sync-envelope", "sync-merge", "sync-providers", "sync", "state-storage"]) {
  require("../web/" + file + ".js");
}

function state(vocabulary = []) {
  return {
    snapshot: VerbaSync.normalizeSnapshot({ vocabulary }),
    webRecords: VerbaSync.normalizeWebRecords(),
    customPapers: [],
  };
}

test("independent sync layers share canonical encoding and archive formats", async () => {
  const envelope = VerbaSyncEnvelope;
  const merge = VerbaSyncMerge;
  const providers = VerbaSyncProviders;
  const records = state([{ term: "folio", meaning: "素笺 🌿" }]);
  const payload = VerbaSync.buildPayload(records.snapshot, records.webRecords);
  assert.equal(envelope.base64ToUtf8(envelope.utf8ToBase64("素笺 🌿")), "素笺 🌿");
  assert.equal(envelope.parseRemoteJSON(" "), null);
  assert.throws(() => envelope.parseRemoteJSON("[]"), /格式无效/);
  assert.deepEqual(merge.mergeState({}, {}, payload).snapshot, records.snapshot);
  assert.throws(() => merge.mergeState({}, {}, { format: envelope.ENCRYPTED_FORMAT }), /先解密/);
  const encrypted = await envelope.encryptPayload(payload, "test-only passphrase");
  assert.deepEqual(await envelope.decryptPayload(encrypted, "test-only passphrase"), payload);
  assert.equal(providers.remoteEndpoint({ mode: "webdav", url: "https://store.example/dav/" }),
    "https://store.example/dav/verba-folio-sync.json");
  assert.throws(() => providers.remoteEndpoint({ mode: "custom_http", url: "http://store.example" }));
  assert.deepEqual(VerbaSync.parseBackup(JSON.stringify(payload)), payload);
});

test("storage writer groups typing changes, supports a synchronous flush and retains failed work for retry", async () => {
  const writes = [];
  let latest = "";
  let blocked = false;
  const writer = VerbaStateStorage.createWriter(() => {
    if (blocked) throw new DOMException("test quota", "QuotaExceededError");
    writes.push(latest);
  }, 5);
  for (const value of ["d", "dr", "dra", "draft"]) {
    latest = value;
    writer.schedule();
  }
  assert.equal(writer.pending, true);
  await new Promise((resolve) => setTimeout(resolve, 30));
  assert.deepEqual(writes, ["draft"]);

  latest = "updated";
  writer.schedule();
  blocked = true;
  assert.throws(() => writer.flush(), { name: "QuotaExceededError" });
  assert.equal(writer.pending, true);
  blocked = false;
  writer.flush();
  writer.flush();
  assert.equal(writer.pending, false);
  assert.deepEqual(writes, ["draft", "updated"]);
});

test("storage reconciliation preserves disjoint edits, deletions and cross-tab study progress", () => {
  const recent = { term: "fig", meaning: "无花果", updated_at: 1 };
  const before = state([recent, { term: "pear", meaning: "梨" }]);
  const local = structuredClone(before);
  const other = structuredClone(before);
  local.snapshot.vocabulary.pop();
  local.snapshot.vocabulary.push({ term: "berry", meaning: "浆果" });
  other.snapshot.vocabulary.push({ term: "quince", meaning: "榅桲" });
  other.snapshot.vocabulary[0].meaning = "无花果树";
  other.snapshot.vocabulary[0].updated_at = 2;
  local.webRecords.attempts.push({ uid: "paper::q1", chosen: "A", is_correct: true, submitted_at: 1 });
  other.webRecords.notes.push({ paper_key: "paper", note: "阅读笔记", updated_at: 1 });
  local.customPapers.push({ paper_key: "local-paper" });
  other.customPapers.push({ paper_key: "other-paper" });
  const result = VerbaStateStorage.reconcile(local, before, other);
  assert.deepEqual(result, { changed: true, conflict: false });
  assert.deepEqual(local.snapshot.vocabulary.map((row) => row.term).sort(), ["berry", "fig", "quince"]);
  assert.equal(local.snapshot.vocabulary[0].meaning, "无花果树");
  assert.equal(local.webRecords.attempts.length, 1);
  assert.equal(local.webRecords.notes.length, 1);
  assert.deepEqual(local.customPapers.map((paper) => paper.paper_key).sort(), ["local-paper", "other-paper"]);
});

test("same-record changes are surfaced and use existing LWW ordering", () => {
  const before = state([{ term: "folio", meaning: "卷", updated_at: 1 }]);
  const local = structuredClone(before);
  const other = structuredClone(before);
  Object.assign(local.snapshot.vocabulary[0], { meaning: "页", updated_at: 2 });
  Object.assign(other.snapshot.vocabulary[0], { meaning: "册", updated_at: 3 });
  assert.deepEqual(VerbaStateStorage.reconcile(local, before, other), { changed: true, conflict: true });
  assert.equal(local.snapshot.vocabulary[0].meaning, "册");
});

test("simultaneous updates to the same device counter are flagged without changing the sync protocol", () => {
  const before = state();
  const study = VerbaVocabStudy;
  before.snapshot.vocab_study = study.normalize({});
  const day = "2026-12-10";
  study.record(before.snapshot.vocab_study, "test-device", study.PERSONAL_BOOK, null, false, "", { words: 3 }, day);
  const local = structuredClone(before);
  const other = structuredClone(before);
  for (const page of [local, other]) {
    study.record(page.snapshot.vocab_study, "test-device", study.PERSONAL_BOOK, null, false, "", { words: 1 }, day);
  }
  assert.equal(VerbaStateStorage.reconcile(local, before, other).conflict, true);
  assert.equal(local.snapshot.vocab_study.daily_stats[day]["test-device"].words, 4);
});

test("all checked-in static assets are listed in the offline shell", () => {
  const web = join(__dirname, "../web");
  const worker = readFileSync(join(web, "sw.js"), "utf8");
  assert.match(worker, /^const SHELL_REVISION = "[\w.-]+-dev";$/m);
  const list = worker.match(/const shellFiles = \[([^\]]+)\]/)[1];
  const assets = readdirSync(web).filter((file) => /\.(html|js|css|json|svg|png|webmanifest)$/.test(file) && file !== "sw.js");
  for (const file of assets) assert.ok(list.includes(JSON.stringify(file)), `cache list omits ${file}`);
  assert.doesNotMatch(list, /content\//);
});
