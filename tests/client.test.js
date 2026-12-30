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

test("a delayed poll preserves the control key from resubmission",async()=>{
  const vm=require("node:vm");
  const fs=require("node:fs");
  const data={"job:legacy":{job_id:"legacy"},auth:{access_token:"test"}};
  const store={
    setAccessLevel:async()=>{},
    get:async()=>structuredClone(data),
    set:async patch=>Object.assign(data,patch)
  };
  let release,started;
  const waiting=new Promise(resolve=>{started=resolve;});
  const delayed=new Promise(resolve=>{release=resolve;});
  const locks=new Map();
  const context={
    chrome:{storage:{local:store},runtime:{getURL:x=>x,onMessage:{addListener(){}}}},
    navigator:{locks:{request(name,fn){
      const task=(locks.get(name)||Promise.resolve()).then(fn);
      locks.set(name,task);
      return task;
    }}},
    importScripts(){}, API:"", AbortSignal,
    fetch:async path=>{
      if(path==="/jobs/legacy"){started();await delayed;}
      return {ok:true,json:async()=>path==="/jobs/legacy"?{status:"QUEUED"}:{job_id:"legacy",control_key:"key",reused:true}};
    }
  };
  vm.runInNewContext(fs.readFileSync(require.resolve("../extension/background.js"),"utf8"),context);
  const sender={url:"library.html"};
  const poll=context.handle({type:"poll",id:"legacy"},sender);
  await waiting;
  const submit=context.handle({type:"submit",id:"abcdefghijk"},sender);
  await new Promise(resolve=>setImmediate(resolve));
  release();
  await Promise.all([poll,submit]);
  assert.equal(data["job:legacy"].control_key,"key");
});

test("completion alerts require a fresh terminal transition",()=>{
  const {completion,remaining}=require("../extension/common.js");
  const pending={status:"SUMMARIZING"};
  const done={status:"COMPLETED"};
  assert.ok(completion(pending,done));
  assert.ok(completion(pending,{status:"COMPLETED_WITH_WARNINGS"}));
  assert.ok(!completion(done,done));
  assert.ok(!completion(pending,{status:"CANCELLED"}));
  assert.ok(!completion(pending,pending));
  assert.match(remaining({eta_seconds:125}),/3 min/);
  assert.match(remaining({stalled:true}),/progress/i);
  assert.equal(remaining({paused:true,eta_seconds:120}),"");
});

test("closed Library polls only active jobs and announces without private metadata",async()=>{
  const sent=[], polls=[];
  const data={alerts:true,"job:1":{job_id:"1"},"job:2":{paused:true},
    "job:3":{status:"CANCELLED"},"job:4":{result:{}}};
  const listener={addListener(){}};
  let alarm;
  const context={
    chrome:{runtime:{onStartup:listener,onInstalled:listener,getURL:path=>path},
      alarms:{onAlarm:listener,clear:()=>{alarm=null;},create:()=>{alarm=true;},get:()=>alarm},
      storage:{onChanged:listener},permissions:{onRemoved:listener,contains:async()=>true},
      notifications:{create:(id,options)=>sent.push(options)}},
    completion:require("../extension/common.js").completion,trusted:Promise.resolve(),
    store:{get:async()=>data},updateJob:async msg=>polls.push(msg.id)
  };
  require("node:vm").runInNewContext(require("node:fs").readFileSync("extension/alerts.js","utf8"),context);
  await context.syncAlarm();
  assert.ok(alarm);
  await context.checkPending();
  assert.deepEqual(polls,["1"]);
  const changes={"job:1":{oldValue:{status:"PUBLISHING"},
    newValue:{status:"COMPLETED",video_title:"private",control_key:"private"}}};
  await context.announce(changes);
  assert.equal(sent.length,1);
  assert.ok(!JSON.stringify(sent).includes("private"));
  data.enabled=false;
  await context.syncAlarm();
  await context.checkPending();
  await context.announce(changes);
  assert.equal(alarm,null);
  assert.equal(data.alerts,true);
  assert.equal(polls.length,1);
  assert.equal(sent.length,1);
  data.enabled=true;
  await context.syncAlarm();
  assert.ok(alarm);
  data.alerts=false;
  await context.syncAlarm();
  await context.announce(changes);
  await context.checkPending();
  assert.equal(sent.length,1);
  assert.equal(polls.length,1);
  assert.equal(alarm,null);
});
