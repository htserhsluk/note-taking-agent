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
