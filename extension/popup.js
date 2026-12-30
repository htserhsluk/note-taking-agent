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
  const row=add(item,"div","");
  row.className="stage";
  const status=add(row,"span",label(job));
  item.dataset.state=job.error ? "failed" : job.result ? "done" : "active";
  if(job.error || job.warnings?.length) status.className="warn";
  if(job.error && job.status==="DEAD_LETTERED")
    add(item,"p",problems[job.error.code] || "Check the video and service settings before retrying.");
  if(job.result) {
    const r=job.result;
    add(item,"p",r.frames_published+" of "+r.frames_requested+" frames saved");
    for(const w of job.warnings) add(item,"p",w.code==="VISION_UNAVAILABLE"?"Using lecture-only captions for remaining frames":w.code==="VISUAL_BUDGET"?"Selected frames from across the recording":(w.code==="LOW_QUALITY_OR_DUPLICATE"?"Skipped a blurry or similar frame":"Frame omitted")+(w.timestamp_sec!=null?" at "+w.timestamp_sec+"s":""));
    const link=add(item,"a","View in Notion ↗");
    link.href=r.notion_page_url;
    link.target="_blank";
    link.rel="noopener noreferrer";
  } else if(!job.error) {
    add(row,"span",(job.progress || 0)+"%");
    if(remaining(job)) add(item,"p",remaining(job));
    if(job.paused) add(item,"p","Open Library to resume or cancel.");
    const bar=add(item,"progress","");
    bar.max=100;
    bar.value=job.progress || 0;
    bar.setAttribute("aria-label","Job progress");
    bar.setAttribute("aria-valuetext",label(job));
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
  // Keep unchanged links focused even while other lectures progress.
  const list=el("list");
  const existing=new Map([...list.children].map(node=>[node.dataset.id,node]));
  jobs.forEach((job,index)=>{
    const id=job.job_id;
    const signature=JSON.stringify([job,label(job)]);
    let node=existing.get(id);
    existing.delete(id);
    if (node?.dataset.signature !== signature) {
      const next=card(job);
      next.dataset.id=id;
      next.dataset.signature=signature;
      node?.replaceWith(next);
      node=next;
    }
    if (list.children[index]!==node) list.insertBefore(node,list.children[index] || null);
  });
  for (const node of existing.values()) node.remove();
  el("recent").hidden=!jobs.length;
  return jobs;
}
function notify(e){el("notice").textContent=e.message;}
el("library").onclick=()=>chrome.tabs.create({url:chrome.runtime.getURL("library.html")});
el("settings").onclick=async()=>{
  el("panel").hidden=!el("panel").hidden;
  el("style").value=(await local.get("style")).style || "concise";
  el("regenerate").checked=!!(await local.get("regenerate")).regenerate;
  el("parent").value=(await local.get("parent")).parent || "";
  el("redirect").textContent=chrome.identity.getRedirectURL();
};
el("save").onclick=async()=>{
  const parent=el("parent").value.trim().replaceAll("-","");
  if(parent && !/^[a-f0-9]{32}$/i.test(parent)) return notify(new Error("Enter a valid Notion ID."));
  await local.set({parent,style:el("style").value,regenerate:el("regenerate").checked});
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
const power=el("power");
function displayPower(enabled){
  power.setAttribute("aria-checked",String(enabled));
  power.textContent=enabled?"On":"Off";
  document.body.classList.toggle("off",!enabled);
  el("offMessage").hidden=enabled;
  if(!enabled) el("panel").hidden=true;
  el("notice").textContent="";
}
power.onclick=async()=>{
  power.disabled=true;
  try {
    const enabled=power.getAttribute("aria-checked")!=="true";
    await local.set({enabled});
    displayPower(enabled);
  } catch(e){notify(e);}
  finally {power.disabled=false;}
};
chrome.storage.onChanged.addListener((changes,area)=>{
  if(area==="local" && changes.enabled) displayPower(changes.enabled.newValue!==false);
});
async function poll(){
  try {
    if(document.body.classList.contains("off")) return;
    const jobs=await render();
    await Promise.all(jobs.filter(j=>!j.result&&!j.error).map(j=>message({type:"poll",id:j.job_id})));
    if(el("notice").textContent.startsWith("Gateway offline"))el("notice").textContent="";
    await render();
  } catch(e){notify(e);}
  finally {setTimeout(poll,2200);}
}
local.get("enabled").then(({enabled})=>{
  displayPower(enabled!==false);
  power.disabled=false;
  poll();
}).catch(notify);
