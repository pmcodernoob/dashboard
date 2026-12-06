"use strict";
const el = id => document.getElementById(id);
const keyButtons = Array.from(document.querySelectorAll("[data-key]"));
let state, first = true, refreshing, timer, fingerprint = "", mouseMode = false;
let gesture, previousPoint, pointerQueue = [], pointerBusy = false;
const tvDialog = el("tvDialog"), phoneDialog = el("phoneDialog"), surface = el("surface");
function toast(message) {
  clearTimeout(timer);
  el("toast").hidden = false;
  el("toast").textContent = message;
  timer = setTimeout(() => {el("toast").hidden = true;}, 4000);
}
async function api(path, data) {
  const options = {cache:"no-store",credentials:"same-origin"};
  if (data !== undefined) {
    options.method = "POST";
    options.headers = {"Content-Type":"application/json","X-CSRF-Token":state?.csrf || ""};
    options.body = JSON.stringify(data);
  }
  const response = await fetch("/api/" + path, options);
  const result = await response.json();
  if (!response.ok || result.ok === false) throw Error(result.error || "The bridge could not complete the request.");
  return result;
}
function setMode(mouse) {
  mouseMode = Boolean(mouse && state?.role === "mac" && state.pointerAvailable);
  el("swipe").setAttribute("aria-pressed", String(!mouseMode));
  el("mouse").setAttribute("aria-pressed", String(mouseMode));
  el("hint").textContent = mouseMode ? "Move across the pad to point. Click to select." : "Swipe to move focus. Tap to select.";
  gesture = previousPoint = null;
  pointerQueue = [];
}
function render() {
  const owner = state.role === "mac", guest = state.role === "guest", online = Boolean(state.tv?.connected && !guest);
  el("host").hidden = el("appearance").hidden = !owner;
  el("guest").hidden = !guest;
  if (guest) {
    const phonePairing = state.phonePairingAvailable;
    el("join").hidden = !phonePairing;
    el("guest-title").textContent = phonePairing ? "Pair this phone" : "Open Dashboard on your computer";
    el("guest-help").textContent = phonePairing
      ? "On your computer, open Phone access to get a one-time code."
      : "Close the old Dashboard launcher window, then reopen Dashboard on this computer. It opens a new, signed-in browser tab.";
  }
  el("board").hidden = guest;
  el("badge").textContent = online ? "TV connected" : (state.tv?.host ? "TV offline" : "TV unpaired");
  el("badge").classList.toggle("online",online);
  keyButtons.forEach(button => {button.disabled = !online;});
  const note = el("notice");
  note.hidden = online || guest;
  if (owner && !state.adbAvailable) note.textContent = "Android Platform Tools are missing. Follow the release installation steps, then reopen Dashboard.";
  else if (owner && !state.tv?.host) note.textContent = "Open Connection and enter your TV’s IP address to start using the remote.";
  else note.textContent = state.tv?.detail || "Wake the TV and reconnect from the computer.";
  el("mouse").hidden = !(owner && state.pointerAvailable);
  el("mouse").disabled = !online;
  if (mouseMode && (!online || !state.pointerAvailable)) setMode(false);
  const apps = state.apps || [];
  if (JSON.stringify(apps) !== fingerprint) {
    el("apps").replaceChildren();
    apps.forEach(app => {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = app.label;
      if (/^[a-z0-9]+$/.test(app.id)) button.classList.add("app-" + app.id);
      button.onclick = () => sendControl("app",{id:app.id},"Opening " + app.label + "…");
      el("apps").append(button);
    });
    fingerprint = JSON.stringify(apps);
  }
  Array.from(el("apps").children).forEach(button => {button.disabled = !online;});
  const phone = state.phone || {};
  el("linkInfo").hidden = el("disable").hidden = !phone.enabled;
  el("url").textContent = phone.url || "";
  el("code").textContent = phone.code || "Generate a new code";
  const minutes = Math.ceil((phone.expiresIn || 0) / 60);
  el("expiry").textContent = phone.code && minutes ? "Expires in " + minutes + (minutes === 1 ? " minute." : " minutes.") : "";
  el("enable").textContent = phone.enabled ? "New pairing code" : "Enable phone access";
}
function openTv() {
  el("tvHost").value = state?.tv?.host || "";
  el("tvPort").value = state?.tv?.port || 5555;
  tvDialog.showModal();
}
function refresh() {
  if (refreshing) return refreshing;
  refreshing = api("state").then(data => {
    state = data;
    render();
    if (first && state.role === "mac") {
      if (location.hash === "#phones") phoneDialog.showModal();
      else if (location.hash === "#connection" || (!state.tv?.host && state.adbAvailable)) openTv();
    }
    first = false;
  }).catch(() => {
    if (state) {state = {...state,tv:{...state.tv,connected:false}};render();}
    el("badge").textContent = "Bridge offline";
    el("badge").classList.remove("online");
    el("notice").hidden = false;
    el("notice").textContent = "Cannot reach the Dashboard. Reopen it on your computer.";
  }).finally(() => {refreshing = null;});
  return refreshing;
}
el("connection").onclick = openTv;
el("phones").onclick = () => {phoneDialog.showModal();refresh();};
document.querySelectorAll("[data-close]").forEach(button => {button.onclick = () => button.closest("dialog").close();});
function bindForm(id, work) {
  const form = el(id);
  form.onsubmit = async event => {
    event.preventDefault();
    const message = form.querySelector(".feedback"), submit = form.querySelector("button");
    submit.disabled = true;
    message.classList.remove("error");
    message.textContent = "Working…";
    try {message.textContent = await work(new FormData(form));}
    catch (error) {message.classList.add("error");message.textContent = error.message;}
    finally {submit.disabled = false;}
  };
}
bindForm("connect",async data => {
  await api("connect",{host:data.get("host").trim(),port:Number(data.get("port"))});
  await refresh();
  if (state?.tv?.connected) {tvDialog.close();toast("TV connected.");return "";}
  return state?.tv?.detail || "Approve the debugging prompt on the TV and connect again.";
});
bindForm("adbPair",async data => {
  const host = el("tvHost").value.trim();
  if (!host) throw Error("Enter the TV IP address above first.");
  await api("adb-pair",{host,port:Number(data.get("port")),code:data.get("code")});
  el("adbPair").reset();
  return "Paired. Enter the connection port above and choose Connect to TV.";
});
bindForm("join",async data => {await api("join",{code:data.get("code")});el("join").reset();await refresh();return "";});
async function changePhone(enabled) {
  el("enable").disabled = el("disable").disabled = true;
  el("phoneStatus").textContent = "Working…";
  try {await api("phone",{enabled});await refresh();el("phoneStatus").textContent = enabled ? "" : "Phone access turned off.";}
  catch (err) {el("phoneStatus").textContent = err.message;}
  finally {el("enable").disabled = el("disable").disabled = false;}
}
el("enable").onclick = () => changePhone(true);
el("disable").onclick = () => changePhone(false);
let commands = Promise.resolve(), pending = 0;
function sendControl(route, values, success) {
  if (!state?.tv?.connected || pending >= 5) return;
  const issued = Date.now();
  pending++;
  commands = commands.then(async () => {
    if (document.hidden || Date.now()-issued > 2000 || !state.tv?.connected) return;
    await api(route,values);
    if (success) toast(success);
  }).catch(e => {toast(e.message);refresh();}).finally(() => {pending--;});
}
function key(which) {
  const button = keyButtons.find(b => b.dataset.key === which);
  if (!button || button.disabled) return;
  button.classList.add("pressed");
  setTimeout(() => button.classList.remove("pressed"),120);
  sendControl("key",{key:which});
}
keyButtons.forEach(b => {b.disabled = true;b.onclick = () => key(b.dataset.key);});
document.addEventListener("keydown",event => {
  if (document.querySelector("dialog[open]") || state?.role === "guest" || !state?.tv?.connected ||
      event.altKey || event.ctrlKey || event.metaKey || event.target.closest("input,textarea,select,[contenteditable=true]")) return;
  if (event.key === "Enter" && event.target.closest("button,a,summary")) return;
  const action = {ArrowUp:"up",ArrowDown:"down",ArrowLeft:"left",ArrowRight:"right",Enter:"ok",Escape:"back"}[event.key];
  if (action) {event.preventDefault();key(action);}
});
el("swipe").onclick = () => setMode(false);
el("mouse").onclick = () => setMode(true);
async function flushPointer() {
  if (pointerBusy) return;
  pointerBusy = true;
  try {
    while (pointerQueue.length && mouseMode && !document.hidden && state?.tv?.connected) {
      const command = pointerQueue.shift();
      if (command.action === "move") {
        const limit = v => Math.max(-127,Math.min(127,Math.round(v)));
        command.x = limit(command.x);command.y = limit(command.y);
        if (!command.x && !command.y) continue;
      }
      await api("pointer",command);
    }
  } catch(e) {setMode(false);toast(e.message);}
  finally {pointerBusy = false;}
}
surface.addEventListener("pointerdown",e => {
  if (!state?.tv?.connected || gesture || e.button !== 0) return;
  gesture = {id:e.pointerId,x:e.clientX,y:e.clientY,max:0};
  previousPoint = {x:e.clientX,y:e.clientY};
  surface.setPointerCapture(e.pointerId);
  e.preventDefault();
});
surface.addEventListener("pointermove",e => {
  if (!state?.tv?.connected || (gesture && e.pointerId !== gesture.id)) return;
  if (gesture) gesture.max = Math.max(gesture.max,Math.hypot(e.clientX-gesture.x,e.clientY-gesture.y));
  if (mouseMode && (gesture || e.pointerType === "mouse") && previousPoint) {
    const x = e.clientX-previousPoint.x,y = e.clientY-previousPoint.y;
    const tail = pointerQueue[pointerQueue.length-1];
    if (tail?.action === "move") {tail.x += x;tail.y += y;}
    else pointerQueue.push({action:"move",x,y});
    flushPointer();
  }
  previousPoint = {x:e.clientX,y:e.clientY};
});
surface.addEventListener("pointerup",e => {
  if (gesture?.id !== e.pointerId) return;
  const dx = e.clientX-gesture.x,dy = e.clientY-gesture.y;
  const distance = Math.max(gesture.max,Math.hypot(dx,dy));
  gesture = null;
  previousPoint = e.pointerType === "mouse" ? {x:e.clientX,y:e.clientY} : null;
  if (mouseMode) {
    if (distance < 8 && pointerQueue.length < 8) {pointerQueue.push({action:"click"});flushPointer();}
  } else if (distance < 8) key("ok");
  else if (Math.max(Math.abs(dx),Math.abs(dy)) >= 18) key(Math.abs(dx) >= Math.abs(dy) ? (dx>0?"right":"left") : (dy>0?"down":"up"));
});
surface.addEventListener("pointercancel",() => {gesture = previousPoint = null;pointerQueue = [];});
surface.addEventListener("pointerleave",() => {if (!gesture) previousPoint = null;});
document.addEventListener("visibilitychange",() => {if (document.hidden) {gesture=previousPoint=null;pointerQueue=[];} else refresh();});
refresh();
setInterval(() => {if (!document.hidden) refresh();},7000);
