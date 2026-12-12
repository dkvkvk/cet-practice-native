const test = require("node:test");
const assert = require("node:assert/strict");
global.window = globalThis;
for (const id of ["vocab-core","vocab-study","sync","writing"]) require("../web/"+id+".js");
const guide = require("../web/writing-guide.json");
const tasks = require("../web/writing-tasks.json");
const vector = require("../android_native/app/src/test/resources/writing-vector.json");

test("shared offline assets include all historical tasks",()=>{
  assert.equal(tasks.length,491);
  assert.deepEqual(tasks,require("../qt_desktop/assets/writing-tasks.json"));
  assert.deepEqual(guide,require("../qt_desktop/assets/writing-guide.json"));
  assert.equal(new Set(guide.phrases.map(p=>p.group)).size,7);
  assert.ok(tasks.every(t=>t.exam&&t.prompt&&t.paper_key&&t.uid));
});
test("studio checks, goals and revision differences",()=>{
  const report=Writing.check("good good good,word. End.",{exam:"cet6"},guide);
  assert.equal(report.n,5);
  assert.equal(report.notes.length,4);
  assert.deepEqual(report.target,[150,200]);
  assert.deepEqual(Writing.check("",{exam:"cet4"},guide).target,[120,180]);
  assert.deepEqual(Writing.check("",{exam:"kaoyan",taskType:"small"},guide).target,[100,100]);
  assert.deepEqual(Writing.check("",{type:"translation",reference:"a b c d e"},guide).target,[4,6]);
  assert.deepEqual(Writing.diff("We read","We write"),[["","We"],["-","read"],["+","write"]]);
});
test("studio vector survives LWW with an old draft and encrypted export",async()=>{
  const {passphrase,envelope,payload}=vector;
  assert.deepEqual(await VerbaSync.decryptPayload(envelope,passphrase),payload);
  const old={uid:"custom-demo",paper_key:"custom",type:"writing",draft:"old",updated_at:1,rubric_checks:[],ai_feedback:""};
  const merged=VerbaSync.mergeState(payload.snapshot,{compositions:[old]},payload);
  const result=VerbaSync.buildPayload(merged.snapshot,merged.web_records,"");
  const decoded=await VerbaSync.decryptPayload(await VerbaSync.encryptPayload(result,passphrase),passphrase);
  assert.deepEqual(decoded.web_records.compositions,payload.web_records.compositions);
});
