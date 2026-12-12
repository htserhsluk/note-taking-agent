const el = id => document.getElementById(id);
const local = chrome.storage.local;
const message = async data => {
  const reply=await chrome.runtime.sendMessage(data);
  if(reply.error) throw new Error(reply.error);
  return reply;
};
function add(parent,tag,text) {
  const node=document.createElement(tag);
  node.textContent=text;
  parent.append(node);
  return node;
}
function card(job) {
  const item=document.createElement("article");
  add(item,"strong",job.video_title || "YouTube · "+job.video_id);
  const status=add(item,"p",label(job));
  if(job.error || job.warnings?.length) status.className="warn";
  if(job.error && job.status==="DEAD_LETTERED")
    add(item,"p",problems[job.error.code] || "Check the video and service settings before retrying.");
  if(job.result) {
    const r=job.result;
    add(item,"p",r.frames_published+" of "+r.frames_requested+" frames saved");
    for(const w of job.warnings) add(item,"p","Frame omitted"+(w.timestamp_sec!=null?" at "+w.timestamp_sec+"s":""));
    const link=add(item,"a","View in Notion ↗");
    link.href=r.notion_page_url;
    link.target="_blank";
    link.rel="noopener noreferrer";
  } else if(!job.error) {
    const bar=add(item,"progress","");
    bar.max=100;
    bar.value=job.progress || 0;
    bar.setAttribute("aria-label","Job progress");
  }
  return item;
}
async function render(){
  const data=await local.get(null);
  const jobs=Object.keys(data).filter(k=>k.startsWith("job:")).map(k=>data[k]).sort((a,b)=>b.created-a.created);
  el("welcome").hidden=jobs.length>0 && !!data.auth;
  el("connect").hidden=!!data.auth;
  el("account").textContent=data.auth?"● Connected to Notion":"Notion disconnected";
  el("clear").hidden=!jobs.some(j=>j.result||j.error);
  el("list").replaceChildren(...jobs.map(card));
  return jobs;
}
function notify(e){el("notice").textContent=e.message;}
el("settings").onclick=async()=>{
  el("panel").hidden=!el("panel").hidden;
  el("parent").value=(await local.get("parent")).parent || "";
  el("redirect").textContent=chrome.identity.getRedirectURL();
};
el("save").onclick=async()=>{
  const parent=el("parent").value.trim().replaceAll("-","");
  if(parent && !/^[a-f0-9]{32}$/i.test(parent)) return notify(new Error("Enter a valid Notion ID."));
  await local.set({parent});
  el("notice").textContent="";
  el("panel").hidden=true;
};
el("disconnect").onclick=async()=>{await local.remove("auth");await render();};
el("clear").onclick=async()=>{
  const jobs=await render();
  await local.remove(jobs.filter(j=>j.result||j.error).map(j=>"job:"+j.job_id));
  await render();
};
el("connect").onclick=async()=>{
  try {await message({type:"connect"});el("notice").textContent="";await render();}
  catch(e){notify(e);}
};
async function poll(){
  try {
    const jobs=await render();
    await Promise.all(jobs.filter(j=>!j.result&&!j.error).map(j=>message({type:"poll",id:j.job_id})));
    if(el("notice").textContent.startsWith("Gateway offline"))el("notice").textContent="";
    await render();
  } catch(e){notify(e);}
  finally {setTimeout(poll,2200);}
}
poll();
