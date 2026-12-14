const test = require("node:test");
const assert = require("node:assert/strict");
const {video, label, callback} = require("../extension/common.js");

test("watch navigation reads the current URL", () => {
  for (const id of ["dQw4w9WgXcQ", "abcdefghijk"])
    assert.equal(video("https://www.youtube.com/watch?v="+id+"&t=10"),id);
  assert.equal(video("https://www.youtube.com/feed"),null);
  assert.equal(video("https://www.youtube.com/watch?v=bad"),null);
});
test("terminal states have distinct labels", () => {
  assert.match(label({status:"COMPLETED_WITH_WARNINGS"}),/warning/i);
  assert.match(label({status:"DEAD_LETTERED"}),/retry/i);
  assert.match(label({status:"FAILED",error:{code:"UNKNOWN_DURATION"}}),/duration/);
  assert.match(label({status:"PUBLISHING",retry_at:Date.now()/1000+20}),/waiting/i);
});
test("OAuth state and redirect are verified",()=>{
  const redirect="https://id.chromiumapp.org/";
  assert.equal(callback(redirect+"?code=123&state=abc",redirect,"abc"),"123");
  assert.throws(()=>callback(redirect+"?code=123&state=x",redirect,"abc"));
  assert.throws(()=>callback("https://evil.com/?code=123&state=abc",redirect,"abc"));
});

const {schedule, makeCards} = require("../extension/review.js");
test("review intervals and lapse",()=>{
  const first=schedule(null,true,0);
  assert.equal(first.due,86400000);
  assert.equal(schedule(first,true,0).due,3*86400000);
  assert.equal(schedule(first,false,0).due,600000);
});
test("quiz choices cannot include words visible in the blank",()=>{
  const cards=makeCards([{text:"Rotation preserves length."},{text:"Determinants measure area."},{text:"Matrices transform coordinates."}]);
  assert.equal(cards.length,3);
  for (const card of cards) {
    assert.ok(card.prompt.includes("____"));
    assert.ok(!card.prompt.includes(card.answer));
    assert.equal(card.options.length,3);
    assert.ok(card.options.includes(card.answer));
  }
});

test("identical blanks cannot have conflicting scored answers",()=>{
  const cards=makeCards([{text:"Mercury is a planet."},{text:"Jupiter is a planet."},{text:"Rotation preserves length."}]);
  for (const card of cards.filter(c=>c.prompt.includes("planet"))) {
    assert.deepEqual(card.options,[]);
  }
});

test("queue controls distinguish paused, interrupted and cancelled jobs",()=>{
  assert.match(label({status:"TRANSCRIBING",paused:true}),/Paused/);
  assert.match(label({status:"SUMMARIZING",paused:true,recovery:"NETWORK"}),/Interrupted/);
  assert.match(label({status:"CANCELLED"}),/Cancelled/);
});
