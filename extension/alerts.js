// Chrome wakes the worker even when the popup and Library are closed.
const alarmName="frameleaf-completions";

async function syncAlarm(){
  await trusted;
  const {alerts}=await store.get("alerts");
  if(!alerts || !await chrome.permissions.contains({permissions:["notifications"]})){
    await chrome.alarms.clear(alarmName);
    if(alerts) await store.set({alerts:false});
    return;
  }
  if(!await chrome.alarms.get(alarmName)){
    await chrome.alarms.create(alarmName,{periodInMinutes:1});
  }
}

async function checkPending(){
  await trusted;
  const data=await store.get(null);
  if(!data.alerts) return;
  const jobs=Object.entries(data).filter(([key,j])=>
    key.startsWith("job:") && !j.result && !j.error && !j.paused && j.status!=="CANCELLED");
  for(let i=0;i<jobs.length;i+=5){
    await Promise.allSettled(jobs.slice(i,i+5).map(([,job])=>
      updateJob({type:"poll",id:job.job_id})));
  }
}

async function announce(changes){
  const finished=Object.entries(changes).filter(([key,change])=>
    key.startsWith("job:") && completion(change.oldValue,change.newValue));
  if(!finished.length || !(await store.get("alerts")).alerts) return;
  if(!await chrome.permissions.contains({permissions:["notifications"]})) return;
  for(const [key] of finished){
    await chrome.notifications.create(key,{
      type:"basic",iconUrl:chrome.runtime.getURL("icon.png"),
      title:"Frameleaf · Notes ready",message:"Open your Library to view the completed lecture."
    });
  }
}

chrome.runtime.onStartup.addListener(syncAlarm);
chrome.runtime.onInstalled.addListener(syncAlarm);
chrome.permissions.onRemoved.addListener(syncAlarm);
chrome.alarms.onAlarm.addListener(alarm=>{
  if(alarm.name===alarmName) checkPending().catch(()=>{});
});
chrome.storage.onChanged.addListener((changes,area)=>{
  if(area==="local") announce(changes).catch(()=>{});
});
