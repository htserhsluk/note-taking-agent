function video(href) {
  const url = new URL(href);
  const id = url.searchParams.get("v");
  return url.pathname === "/watch" && /^[\w-]{11}$/.test(id || "") ? id : null;
}

const steps = {
  QUEUED: "Queued", TRANSCRIBING: "Transcribing", SUMMARIZING: "Summarizing",
  EXTRACTING_FRAMES: "Extracting frames", PUBLISHING: "Publishing", COMPLETED: "Done"
};
const problems = {
  UNKNOWN_DURATION: "The recording duration is unavailable.",
  NOTION_401: "Reconnect your Notion account.",
  NOTION_403: "Share your destination with Frameleaf.",
  NOTION_404: "Check the destination and page access.",
  NO_SPEECH: "No speech found in this video.",
  LIVE_VIDEO: "Live videos are unsupported.",
  VIDEO_UNAVAILABLE: "Video unavailable. Check its visibility.",
  CHECK_NOTION_BEFORE_REPLAY: "Check Notion before trying again."
};
function label(job) {
  if(job.status==="CANCELLED") return "Cancelled";
  if(job.paused) return (job.recovery?"Interrupted":"Paused")+" · "+steps[job.status];
  if (job.retry_at > Date.now()/1000) return "Waiting to retry · " + steps[job.status];
  if (job.status === "COMPLETED_WITH_WARNINGS") return "Done with warnings";
  if (job.status === "DEAD_LETTERED") return "Retry limit reached";
  if (job.status === "FAILED") return "Failed · " + (problems[job.error?.code] || "Check your setup.");
  return steps[job.status] || "Checking progress";
}
function callback(href, redirect, state) {
  const url = new URL(href);
  if (url.origin + url.pathname !== redirect || url.searchParams.get("state") !== state ||
      !url.searchParams.get("code")) throw new Error("Notion sign-in was cancelled or invalid.");
  return url.searchParams.get("code");
}
if (typeof module !== "undefined") module.exports = {video,label,callback};
