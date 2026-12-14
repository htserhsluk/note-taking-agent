// Run long model requests from the library page, which stays open during study.
const results = el("results");
const studyStatus = text => { el("studyStatus").textContent = text; };
const studyStorage = chrome.storage.local;
let busy = false;
let questions=[];
let generation = 0;
const studyLocal=API==="http://127.0.0.1:8000";
if(!studyLocal) el("study").hidden=true;
function invalidate(text="") {
  generation++;
  questions=[];
  el("question").value="";
  results.replaceChildren();
  studyStatus(text);
}

async function studyRequest(action,query,version) {
  const retention=Number(el("retention").value);
  const difficulty=el("difficulty").value;
  if(!studyLocal) throw new Error("Study requires the local gateway.");
  const jobs = [...selected];
  if (action !== "clear") {
    if (!jobs.length) throw new Error("Select one or more saved lectures below.");
    await request({type:"connect"});
  }
  const scope = await navigator.locks.request("frameleaf-study-key",async()=>{
    const {studyKey} = await studyStorage.get("studyKey");
    if (studyKey) return studyKey;
    const key = (crypto.randomUUID()+crypto.randomUUID()).replaceAll("-","");
    await studyStorage.set({studyKey:key});
    return key;
  });
  const body = {scope};
  if (action !== "clear") {
    const {auth}=await studyStorage.get("auth");
    if (!auth?.access_token) throw new Error("Connect Notion in the popup.");
    Object.assign(body,{notion_token:auth.access_token,jobs,query});
    if(action==="index") body.retention_days=retention;
    if(action==="ask") body.history=questions.slice(-4);
    if(action==="quiz") body.difficulty=difficulty;
    if(version!==generation) throw new Error("Selection changed.");
  }
  const res=await fetch(API+"/study/"+action,{method:"POST",cache:"no-store",
    headers:{"Content-Type":"application/json"},body:JSON.stringify(body),signal:AbortSignal.timeout(action==="index"?86400000:600000)});
  const data=await res.json();
  if (!res.ok) throw new Error(data.error?.message || "Study request failed.");
  return data;
}

function cite(parent,source) {
  const timed = Number.isInteger(source.seconds) && source.seconds>=0;
  const suffix = timed ? " · "+Math.floor(source.seconds/60)+":"+String(source.seconds%60).padStart(2,"0") : " · Notion";
  const link=add(parent,"a",source.title+suffix+" ↗");
  link.href=timed ? "https://www.youtube.com/watch?v="+encodeURIComponent(source.video)+"&t="+source.seconds+"s" : source.page;
  link.target="_blank";
  link.rel="noopener noreferrer";
}

async function deck(sources,quiz,version,generated) {
  const {studyProgress={}}=await studyStorage.get("studyProgress");
  const cards = generated?.length ? generated : makeCards(sources);
  for (const card of cards) {
    const bytes=new TextEncoder().encode(card.source.job+"\n"+card.source.text);
    card.id=Array.from(new Uint8Array(await crypto.subtle.digest("SHA-256",bytes))).join("-");
    card.due=studyProgress[card.id]?.due || 0;
  }
  if(version!==generation) return;
  const due=cards.filter(card=>quiz ? card.options.length>1 : card.due<=Date.now());
  due.sort((a,b)=>a.due-b.due);
  if (!due.length) {
    if (!quiz && cards.length) {
      const next=new Date(Math.min(...cards.map(c=>c.due)));
      studyStatus("Next review: "+next.toLocaleString());
    } else studyStatus("Index more passages to build this practice set.");
    return;
  }
  let index=0, score=0;
  function show() {
    if(version!==generation) return;
    results.replaceChildren();
    const card=due[index];
    if (!card) {
      studyStatus(quiz ? "Quiz complete · "+score+" of "+due.length+" correct" : "Review complete. Your next review is scheduled.");
      return;
    }
    studyStatus((quiz?"Question ":"Card ")+(index+1)+" of "+due.length);
    if(quiz && !generated?.length) add(results,"small","Using a fill-in-the-blank quiz for this selection.");
    add(results,"h3",card.prompt);
    function next() { index++; show(); }
    function reveal() {
      if(card.explanation) add(results,"strong","Evidence from the lecture");
      add(results,"p",card.source.text);
      cite(results,card.source);
      add(results,"div");
    }
    if (quiz) {
      for (const word of card.options) {
        const button=add(results,"button",word);
        button.className="option";
        button.onclick=()=>{
          for (const choice of results.querySelectorAll(".option")) {
            choice.disabled=true;
            if(choice.textContent===card.answer) choice.classList.add("correct");
          }
          if (word===card.answer) score++;
          else button.classList.add("wrong");
          add(results,"strong",word===card.answer?"Correct":"Answer: "+card.answer);
          reveal();
          add(results,"button","Next question").onclick=next;
        };
      }
    } else {
      const button=add(results,"button","Reveal answer");
      button.onclick=()=>{
        button.remove();
        reveal();
        for (const [label,known] of [["Again · 10 min",false],["Got it",true]]) {
          add(results,"button",label).onclick=async()=>{
            for(const btn of results.querySelectorAll("button")) btn.disabled=true;
            await navigator.locks.request("frameleaf-progress",async()=>{
              const {studyProgress:latest={}}=await studyStorage.get("studyProgress");
              if(version!==generation) return;
              latest[card.id]=schedule(latest[card.id],known,Date.now());
              await studyStorage.set({studyProgress:latest});
            });
            next();
          };
        }
      };
    }
  }
  show();
}

async function study(action) {
  if (busy) return;
  if (action==="clear" && !confirm("Delete this browser’s entire local study index and review schedule? Your Notion pages stay intact.")) return;
  if (["search","ask"].includes(action) && !el("question").value.trim()) return studyStatus("Enter a topic or question.");
  busy=true;
  const version=++generation;
  const query=el("question").value.trim();
  if(action!=="ask" || !questions.length) {
    questions=[];
    results.replaceChildren();
  }
  studyStatus(action==="index" && Number(el("retention").value) ? "Indexing transcripts locally. Keep this tab open during transcription." : "Working locally…");
  const selection=[...selected].join();
  try {
    const data=await studyRequest(action==="cards" ? "review" : action,query,version);
    if (action==="clear") {
      await navigator.locks.request("frameleaf-progress",async()=>{
        await studyStorage.set({studyProgress:{},studyReset:crypto.randomUUID()});
      });
      return studyStatus("Study data cleared.");
    }
    if (version!==generation) return;
    if (action==="index") return studyStatus(data.count+" passages indexed. Search, ask or practice below.");
    if (selection!==[...selected].join()) return studyStatus("Selection changed. Try again.");
    if (["cards","quiz"].includes(action)) return await deck(data.sources,action==="quiz",version,data.questions);
    if (action==="ask") {
      questions.push(query);
      add(results,"strong",query);
      add(results,"h3",data.answer);
    }
    studyStatus(data.sources.length ? "Supporting passages" : "No matches. Check your selection and refresh the index.");
    for (const source of data.sources) {
      const item=add(results,"section");
      cite(item,source);
      if(action!=="ask" || data.answer!==source.text) add(item,"p",source.text);
    }
  } catch(e) { if(version===generation) studyStatus(e.message); }
  finally { busy=false; }
}

el("resetChat").onclick=()=>invalidate();
el("study").onclick=()=>{
  el("desk").hidden=!el("desk").hidden;
  el("study").setAttribute("aria-expanded",String(!el("desk").hidden));
};
el("question").onkeydown=e=>{if(e.key==="Enter") study("ask");};
for (const [id,action] of Object.entries({indexNotes:"index",find:"search",ask:"ask",quiz:"quiz",cards:"cards",forget:"clear"}))
  el(id).onclick=()=>study(action);
el("jobs").addEventListener("change",()=>invalidate());
chrome.storage.onChanged.addListener(changes=>{
  if(changes.studyReset) invalidate("Study data cleared.");
  if(changes.auth?.oldValue && changes.auth.oldValue.access_token!==changes.auth.newValue?.access_token)
    invalidate(changes.auth.newValue ? "Connection changed. Please retry." : "Disconnected from Notion.");
});
