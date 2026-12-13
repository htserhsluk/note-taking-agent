const el = id => document.getElementById(id);
const selected = new Set();
let jobs = [];
let signature;
let pageStart = 1;
const state = j => j.result ? "ready" : j.error ? "error" : "active";
const notice = message => { el("notice").textContent = message; };

function add(parent,tag,text) {
  const node = document.createElement(tag);
  if (text) node.textContent = text;
  parent.append(node);
  return node;
}

async function request(data) {
  const reply = await chrome.runtime.sendMessage(data);
  if (reply.error) throw new Error(reply.error);
  return reply;
}

function updateSelection() {
  el("count").textContent = selected.size ? selected.size+" selected" : "Select saved notes to export";
  for (const id of ["markdown","pdf","zip"]) el(id).disabled = !selected.size;
}

function render() {
  const search = el("search").value.toLowerCase().trim();
  const filter = el("filter").value;
  const visible = jobs.filter(j => (filter==="all" || state(j)===filter) &&
    [j.video_title,j.video_id].join(" ").toLowerCase().includes(search));
  const saved = jobs.filter(j=>j.result);
  const minutes = Math.round(saved.reduce((n,j)=>n+(j.duration_sec||0),0)/60);
  el("stats").textContent = saved.length+" saved  ·  "+minutes+" minutes of video  ·  "+
    jobs.filter(j=>state(j)==="active").length+" in progress";
  const list = el("jobs");
  list.replaceChildren();
  if (!visible.length) add(list,"p",jobs.length ? "No matching videos." : "Click Take Notes on YouTube or add a playlist to begin.");
  for (const job of visible) {
    const card = add(list,"article");
    card.dataset.state = state(job);
    const title = job.video_title || job.video_id;
    const box = add(card,"input");
    box.type = "checkbox";
    box.disabled = !job.result;
    box.checked = selected.has(job.job_id);
    box.setAttribute("aria-label","Select "+title);
    box.onchange = () => {
      if (box.checked && selected.size>=20) {
        box.checked=false;
        return notice("Export up to 20 notes at a time.");
      }
      if (box.checked) selected.add(job.job_id);
      else selected.delete(job.job_id);
      updateSelection();
    };
    const info = add(card,"div");
    add(info,"strong",title);
    const details = [label(job),job.style || "concise"];
    if (job.result) details.push(job.result.frames_published+" frames");
    if (state(job)==="active") details.push((job.progress||0)+"%");
    add(info,"p",details.join("  ·  "));
    if (job.result) {
      const link=add(card,"a","Open in Notion ↗");
      link.href=job.result.notion_page_url;
      link.target="_blank";
      link.rel="noopener noreferrer";
    }
    if (job.error) {
      const retry=add(card,"button","Retry");
      retry.onclick=()=>act(retry,async()=>{
        await request({type:"submit",id:job.video_id});
        notice("Submitted using the current destination and style.");
      });
    }
  }
  updateSelection();
}

async function load() {
  const data = await chrome.storage.local.get(null);
  jobs = Object.entries(data).filter(([key])=>key.startsWith("job:"))
    .map(([,j])=>j).sort((a,b)=>b.created-a.created);
  const next=JSON.stringify(jobs);
  if (next===signature) return;
  signature=next;
  for (const key of selected) if (!jobs.some(j=>j.job_id===key && j.result)) {
    selected.delete(key);
    el("jobs").dispatchEvent(new Event("change"));
  }
  render();
}

async function poll() {
  try {
    await load();
    const pending=jobs.filter(j=>state(j)==="active");
    let failure;
    for (let i=0;i<pending.length;i+=5) {
      const results=await Promise.allSettled(pending.slice(i,i+5).map(j=>request({type:"poll",id:j.job_id})));
      failure ??= results.find(r=>r.status==="rejected");

    }
    await load();
    if (failure) notice(failure.reason.message);
  } catch (e) { notice(e.message); }
  finally { setTimeout(poll,4000); }
}

async function act(button,fn) {
  notice("");
  button.disabled=true;
  try { await fn(); }
  catch(e) { notice(e.message); }
  finally { button.disabled=false; }
}

async function preview(start) {
  el("choices").replaceChildren();
  el("batch").hidden=true;
  let url;
  try { url=new URL(el("playlist").value.trim()); } catch { /* Invalid input below. */ }
  const key=url?.searchParams.get("list");
  if (!url || !["youtube.com","www.youtube.com","m.youtube.com"].includes(url.hostname) ||
      !/^[\w-]{10,100}$/.test(key || "")) throw new Error("Paste a YouTube URL with a playlist ID.");
  let result;
  for(const id of ["playlist","preview","next"]) el(id).disabled=true;
  try { result=await request({type:"preview",key,start}); }
  finally { for(const id of ["playlist","preview","next"]) el(id).disabled=false; }
  pageStart=start;
  for (const video of result.videos) {
    const label=add(el("choices"),"label");
    const box=add(label,"input");
    box.type="checkbox";
    box.checked=true;
    box.value=video.id;
    label.append(" "+video.title);
  }
  el("batch").hidden=!result.videos.length && !result.more;
  el("next").hidden=!result.more;
  if (!result.videos.length) notice("No available videos in this batch.");
}

async function queue() {
  const checked=[...el("choices").querySelectorAll("input:checked")];
  if (!checked.length) return notice("Select at least one video.");
  let count=0;
  let reused=0;
  for (const box of checked) {
    const response=await request({type:"submit",id:box.value});
    if (response.reused) reused++;
    else count++;
    box.checked=false;
    notice((count+reused)+" of "+checked.length+" submitted. Keep this tab open.");
  }
  notice(count+" video"+(count===1?"":"s")+" queued"+(reused?" · "+reused+" reused":""));
  await load();
}

async function download(kind) {
  const jobs=[...selected];
  const result=await request({type:"export",jobs,archive:kind==="zip"});
  const text=result.notes?.join("\n\n---\n\n");
  if (kind==="pdf") {
    const paper=el("paper");
    paper.replaceChildren();
    for(const line of text.split("\n")){
      if(line.startsWith("## ")) add(paper,"h2",line.slice(3));
      else if(line.startsWith("# ")) add(paper,"h1",line.slice(2));
      else if(line.startsWith("- ")) add(paper,"li",line.slice(2));
      else if(line.startsWith("> ")) add(paper,"blockquote",line.slice(2));
      else if(line && line!=="---") add(paper,"p",line);
    }
    window.print();
    el("paper").replaceChildren();
    return;
  }
  const zip=kind==="zip";
  const payload=zip ? Uint8Array.from(atob(result.encoded),c=>c.charCodeAt(0)) : text;
  const a=document.createElement("a");
  a.href=URL.createObjectURL(new Blob([payload],{type:zip?"application/zip":"text/markdown"}));
  a.download="Frameleaf."+(zip?"zip":"md");
  a.click();
  setTimeout(()=>URL.revokeObjectURL(a.href),30000);
}

el("search").oninput=render;
el("filter").onchange=render;
el("import").onclick=()=>el("playlist").focus();
el("playlist").oninput=()=>{ el("choices").replaceChildren(); el("batch").hidden=true; };
el("preview").onclick=()=>act(el("preview"),()=>preview(1));
el("next").onclick=()=>act(el("next"),()=>preview(pageStart+50));
el("queue").onclick=()=>act(el("queue"),queue);
for (const id of ["markdown","pdf","zip"]) el(id).onclick=()=>act(el(id),()=>download(id));
poll();
