importScripts("config.js","common.js");
const store = chrome.storage.local;
const trusted = store.setAccessLevel({accessLevel:"TRUSTED_CONTEXTS"});
async function request(path, body) {
  let res;
  try {
    res = await fetch(API+path, {
      method: body ? "POST" : "GET", cache:"no-store",
      headers: {"Content-Type":"application/json"},
      body: body && JSON.stringify(body), signal:AbortSignal.timeout(30000)
    });
  } catch { throw new Error("Gateway offline. Check your connection."); }
  const data = await res.json();
  if (!res.ok) throw new Error(data.error?.message || "Request failed.");
  return data;
}
async function authorize(refresh) {
  let body;
  if (refresh) body = {refresh_token:refresh};
  else {
    const {client_id,redirect_uri} = await request("/oauth/config");
    const redirect = chrome.identity.getRedirectURL();
    if (redirect !== redirect_uri) throw new Error("Check the Notion redirect URL in settings.");
    const state = crypto.randomUUID();
    const params = new URLSearchParams({client_id, redirect_uri, response_type:"code", owner:"user", state});
    const href = await chrome.identity.launchWebAuthFlow({
      interactive:true, url:"https://api.notion.com/v1/oauth/authorize?"+params
    });
    body = {code:callback(href,redirect,state)};
  }
  const auth = await request("/oauth/token",body);
  auth.expires = auth.expires_in ? Date.now()+auth.expires_in*1000 : null;
  await store.set({auth});
  return auth;
}
let pending;
async function account() {
  await trusted;
  const {auth} = await store.get("auth");
  if (auth && (!auth.expires || auth.expires > Date.now()+60000)) return auth;
  pending ??= authorize(auth?.refresh_token).finally(()=>{pending=null;});
  return pending;
}
// Serialize local writes only. Network requests for unrelated jobs stay parallel.
async function saveJobs(jobs,style) {
  return navigator.locks.request("queue-storage",async()=>{
    const created=Date.now();
    await store.set(Object.fromEntries(jobs.map((job,i)=>[
      "job:"+job.job_id,{...job,style,created:created-i}
    ])));
  });
}
async function handle(msg,sender) {
  await trusted;
  const {enabled=true}=await store.get("enabled");
  if(msg.type==="power") return {enabled};
  if(!enabled) throw new Error("Frameleaf is off. Turn it on from the toolbar.");
  const library=sender.url===chrome.runtime.getURL("library.html");
  if (msg.type === "submit") {
    if ((!library && sender.origin !== "https://www.youtube.com") || !/^[\w-]{11}$/.test(msg.id)) throw new Error("Refresh YouTube.");
    const auth = await account();
    const {parent,regenerate,style="concise"} = await store.get(["parent","regenerate","style"]);
    const job = await request("/jobs",{
      youtube_url:"https://www.youtube.com/watch?v="+msg.id,
      style,recover:true,regenerate:!!regenerate,notion_token:auth.access_token,notion_parent_id:parent || undefined
    });
    await saveJobs([job],style);
    return {ok:true,reused:job.reused};
  }
  if (library && msg.type==="batch") {
    const auth=await account();
    const {parent,regenerate,style="concise"}=await store.get(["parent","regenerate","style"]);
    const {jobs}=await request("/jobs/batch", {
      videos:msg.videos,style,recover:true,regenerate:!!regenerate,
      notion_token:auth.access_token,notion_parent_id:parent || undefined
    });
    await saveJobs(jobs,style);
    return {count:jobs.length,reused:jobs.filter(j=>j.reused).length};
  }
  if (library && msg.type==="insights") return request("/insights");
  if (library && msg.type==="alerts") {
    const enabled=!!msg.enabled && await chrome.permissions.contains({permissions:["notifications"]});
    await store.set({alerts:enabled});
    await syncAlarm();
    return {enabled};
  }
  if (library && msg.type==="preview")
    return request("/playlist?key="+encodeURIComponent(msg.key)+"&start="+msg.start);
  if (library && msg.type==="export") {
    const auth=await account();
    const res=await fetch(API+"/export",{
      method:"POST",headers:{"Content-Type":"application/json"},cache:"no-store",
      body:JSON.stringify({jobs:msg.jobs,archive:msg.archive,notion_token:auth.access_token}),
      signal:AbortSignal.timeout(120000)
    });
    if (!res.ok) throw new Error((await res.json()).error?.message || "Export failed.");
    if (!msg.archive) return res.json();
    const bytes=new Uint8Array(await res.arrayBuffer());
    let encoded="";
    for(let i=0;i<bytes.length;i+=24576)
      encoded+=btoa(String.fromCharCode(...bytes.subarray(i,i+24576)));
    return {encoded};
  }
  if (!library && sender.url !== chrome.runtime.getURL("popup.html")) throw new Error("Unsupported action.");
  if (msg.type==="connect") {await account(); return {ok:true};}
  if (msg.type==="poll" || (library && msg.type==="control")) {
    return updateJob(msg);
  }
  throw new Error("Unsupported action.");
}
async function updateJob(msg){
  return navigator.locks.request("queue:"+msg.id,async()=>{
    const key="job:"+msg.id;
    const saved=(await store.get(key))[key];
    if (!saved) return {};
    const path="/jobs/"+encodeURIComponent(msg.id);
    const status=msg.type==="control"
      ? await request(path+"/control",{action:msg.action,control_key:saved.control_key})
      : await request(path);
    return navigator.locks.request("queue-storage",async()=>{
      const latest=(await store.get(key))[key];
      if (!latest) return {};
      const job={...latest,...status};
      await store.set({[key]:job});
      return {job};
    });
  });
}
chrome.runtime.onMessage.addListener((msg,sender,reply)=>{
  handle(msg,sender).then(reply).catch(err=>reply({error:err.message}));
  return true;
});

importScripts("alerts.js");
