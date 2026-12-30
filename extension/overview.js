const alertsBox=el("alerts");
chrome.storage.local.get("alerts").then(data=>{alertsBox.checked=!!data.alerts;});
chrome.storage.onChanged.addListener((changes,area)=>{
  if(area==="local" && changes.alerts) alertsBox.checked=!!changes.alerts.newValue;
});
alertsBox.onchange=async()=>{
  alertsBox.disabled=true;
  try {
    const enabled=alertsBox.checked && await chrome.permissions.request({permissions:["notifications"]});
    alertsBox.checked=(await request({type:"alerts",enabled})).enabled;
    notice(alertsBox.checked?"Alerts on. Lecture titles stay private.":"Completion alerts are off.");
  } catch(e){
    alertsBox.checked=!!(await chrome.storage.local.get("alerts")).alerts;
    notice(e.message);
  } finally {alertsBox.disabled=false;}
};

function showInsights(data){
  el("completed").textContent=data.completed;
  el("failed").textContent=data.failed;
  const seconds=data.median_seconds;
  el("median").textContent=seconds==null?"—":seconds<60?seconds+"s":Math.floor(seconds/60)+"m "+seconds%60+"s";
  el("speed").textContent=data.speed==null?"—":data.speed+"×";
  const resources=el("resources");
  resources.replaceChildren();
  const sample=data.resources;
  el("capacity").textContent=sample ?
    (sample.capacity<sample.slots?"High load · ":"")+"Worker capacity "+sample.capacity+"/"+sample.slots :
    "Waiting for resource data";
  if(sample){
    for(const [key,name] of [["cpu","CPU"],["memory","Memory"],["gpu","GPU"],["vram","GPU memory"]]){
      const group=add(resources,"div");
      const value=sample[key];
      add(group,"span",name);
      add(group,"b",value==null?"N/A":value+"%");
      const meter=add(group,"meter");
      meter.max=100;
      meter.value=value??0;
      meter.setAttribute("aria-label",name);
      if(value==null) meter.hidden=true;
    }
  }
  el("sampleNote").textContent="Up to 100 recent jobs on this gateway · "+data.samples+" timed completions · Docker environment";
  el("insights").hidden=false;
}

async function refreshOverview(){
  try {if(!document.body.classList.contains("off")) showInsights(await request({type:"insights"}));}
  catch {el("insights").hidden=true;}
  finally {setTimeout(refreshOverview,15000);}
}
refreshOverview();
