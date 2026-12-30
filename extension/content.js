const button = document.createElement("button");
button.type = "button";
button.textContent = "Take Notes";
button.style.cssText = "align-self:center;display:inline-flex;vertical-align:middle;align-items:center;white-space:nowrap;cursor:pointer;background:#dfffab;color:#1b3323;border:none;border-radius:18px;font:600 13px Arial;padding:8px 14px;margin:0 6px;line-height:1.2";
button.onclick = async event => {
  if (!event.isTrusted) return;
  const id = video(location.href);
  if (!id || button.disabled) return;
  button.disabled = true;
  button.textContent = "Connecting…";
  try {
    const reply = await chrome.runtime.sendMessage({type:"submit",id});
    button.textContent = reply.error || (reply.reused ? "Already saved or queued · Open Frameleaf" : "Queued · Open Frameleaf");
  } catch {
    button.textContent = "Reload this tab";
  } finally {
    setTimeout(() => { button.textContent = "Take Notes"; button.disabled = false; },3500);
  }
};
function mount() {
  if (!video(location.href)) return button.remove();
  const controls = document.querySelector("#movie_player .ytp-right-controls");
  if (controls && button.parentElement !== controls) controls.prepend(button);
}
const observer=new MutationObserver(mount);
let revision=0;
async function refreshPower(){
  const current=++revision;
  const reply=await chrome.runtime.sendMessage({type:"power"}).catch(()=>null);
  if(current!==revision) return;
  observer.disconnect();
  document.removeEventListener("yt-navigate-finish",mount);
  if(!reply?.enabled) return button.remove();
  document.addEventListener("yt-navigate-finish",mount);
  observer.observe(document.body,{childList:true,subtree:true});
  mount();
}
chrome.runtime.onMessage.addListener(msg=>{
  if(msg.type==="powerChanged") refreshPower();
});
window.addEventListener("pageshow",event=>{if(event.persisted) refreshPower();});
refreshPower();
