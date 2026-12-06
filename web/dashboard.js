"use strict";

const byId = id => document.getElementById(id);
const sameValue = (a, b) => JSON.stringify(a) === JSON.stringify(b);
const has = (object, key) => Object.prototype.hasOwnProperty.call(object, key);
const home = payload => api("home", payload);
let device = null;
let model = null;
let draft = {};
let group = "";
let target = "";
let reading = false;
let writing = false;
let refreshTask = null;
let confirmAction = "";
let editSession = 0;

const presets = {
  compact: {columns: 7, rows_below_dock: 2, dock_row: true, always_show_names: false},
  glass: {columns: 5, rows_below_dock: 0, dock_band: true, dock_glass: true, dock_row: true},
  large: {columns: 3, rows_below_dock: 0, dock_row: true, always_show_names: true}
};
const appNames = {
  "com.google.android.youtube.tv": "YouTube",
  "com.netflix.ninja": "Netflix",
  "com.amazon.amazonvideo.livingroom": "Prime Video",
  "in.startv.hotstar": "JioHotstar",
  "com.sonyliv": "Sony LIV",
  "com.apple.atve.androidtv.appletv": "Apple TV",
  "com.google.android.youtube.tvmusic": "YouTube Music"
};
function appLabel(app) {
  return app.label && app.label !== app.package ? app.label : appNames[app.package] || app.package;
}

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

async function api(path, data) {
  const options = {cache: "no-store", credentials: "same-origin"};
  if (data !== undefined) {
    options.method = "POST";
    options.headers = {"Content-Type": "application/json", "X-CSRF-Token": device?.csrf || ""};
    options.body = JSON.stringify(data);
  }
  const response = await fetch("/api/" + path, options);
  const result = await response.json();
  if (!response.ok || result.ok === false) throw Error(result.error || "The TV could not complete this action.");
  return result;
}

function message(text, error = false) {
  byId("status").textContent = text;
  byId("status").classList.toggle("error", error);
}

function connected() {
  return Boolean(device?.tv?.connected && device?.role === "mac");
}

function effective(field) {
  if (has(draft, field.key)) return draft[field.key] === null ? field.default : draft[field.key];
  return model.values[field.key];
}

function updateDraft(field, value) {
  if (value === null ? !has(model.overrides, field.key) : sameValue(value, model.values[field.key])) {
    delete draft[field.key];
  } else {
    draft[field.key] = value;
  }
  updateActions();
  drawPreview();
}

function updateActions() {
  const count = Object.keys(draft).length;
  byId("presets").inert = reading || writing;
  byId("fields").inert = reading || writing;
  byId("changes").textContent = count ? count + (count === 1 ? " pending change" : " pending changes") : "No pending changes";
  byId("apply").disabled = !count || !connected() || writing || reading;
  byId("discard").disabled = !count || writing || reading;
  byId("reload").disabled = !connected() || writing || reading;
  byId("undo").hidden = !model?.canUndo;
  byId("undo").disabled = Boolean(count || writing || reading || !connected());
}

function drawPreview() {
  const usable = Boolean(model?.supported);
  byId("tv-content").hidden = !usable;
  byId("preview-empty").hidden = usable;
  if (!usable) return;
  const values = Object.fromEntries(model.fields.map(field => [field.key, effective(field)]));
  const now = new Date();
  const format = {hour: "numeric", minute: "2-digit"};
  if (String(values.clock_format).startsWith("12")) format.hour12 = true;
  if (String(values.clock_format).startsWith("24")) format.hour12 = false;
  byId("preview-clock").textContent = now.toLocaleTimeString(undefined, format);
  const greeting = now.getHours() < 12 ? "Good morning" : now.getHours() < 18 ? "Good afternoon" : "Good evening";
  byId("preview-greeting").textContent = greeting + (values.greeting_name ? ", " + values.greeting_name : "");
  byId("preview-greeting").hidden = values.show_greeting === false;
  byId("preview-date").textContent = now.toLocaleDateString(undefined, {weekday:"short",month:"short",day:"numeric"});
  byId("preview-date").parentElement.classList.toggle("stack-date", values.date_below_clock === true);
  const dock = byId("preview-dock");
  const row = byId("preview-row");
  const packages = Array.isArray(values.dock_apps) ? values.dock_apps : [];
  const count = Math.max(1, Math.min(12, Number(values.columns ?? values.grid_columns ?? values.dock_columns) || packages.length || 5));
  const labels = new Map((model.apps || []).map(app => [app.package, appLabel(app)]));
  for (const custom of Array.isArray(values.app_labels) ? values.app_labels : []) {
    const split = custom.indexOf("=");
    if (split > 0) labels.set(custom.slice(0, split), custom.slice(split + 1));
  }
  const art = byId("tv-preview").querySelector(".screen-art");
  art.hidden = values.wallpaper === false;
  art.style.opacity = String(1 - (Number(values.wallpaper_dim) || 0) / 100);
  byId("tv-preview").style.backgroundColor = /^#[0-9a-f]{6}$/i.test(values.background_color) ? values.background_color : "";
  dock.classList.toggle("band", Boolean(values.dock_band && values.dock_row));
  dock.classList.toggle("glass", Boolean(values.dock_glass && values.dock_band && values.dock_row));
  dock.style.setProperty("--count", String(count));
  row.style.setProperty("--count", String(count));
  dock.replaceChildren();
  row.replaceChildren();
  for (let i = 0; i < count; i++) {
    const text = values.always_show_names && packages[i] ? labels.get(packages[i]) || appNames[packages[i]] || packages[i].split(".").pop() : "";
    const tile = element("span", text || "•");
    dock.append(tile);
    for (let j = 0; j < Math.min(3, Number(values.rows_below_dock) || 0); j++) row.append(element("span"));
  }
  row.hidden = !Number(values.rows_below_dock);
  const menu = byId("preview-menu");
  menu.replaceChildren();
  const buttons = values.top_menu ? 1 : 1 + Number(values.show_inputs_pill !== false) + Number(values.show_network_pill !== false);
  for (let n = 0; n < buttons; n++) menu.append(element("i"));
}

function newButton(label, action, className) {
  const btn = element("button", label, className);
  btn.type = "button";
  btn.addEventListener("click", action);
  return btn;
}

function renderPackages(field, holder) {
  const packages = Array.isArray(effective(field)) ? [...effective(field)] : [];
  const list = element("ol", undefined, "package-list");
  const apps = model.apps || [];
  const byPackage = new Map(apps.map(app => [app.package, appLabel(app)]));
  let dragFrom = null;
  const set = next => {
    updateDraft(field, next);
    renderFields();
  };
  const move = (from, to) => {
    if (from === null || from === to) return;
    const next = [...packages];
    next.splice(to, 0, next.splice(from, 1)[0]);
    set(next);
  };
  packages.forEach((pkg, index) => {
    const line = element("li");
    line.draggable = true;
    const label = byPackage.get(pkg) || pkg;
    const title = element("span", byPackage.get(pkg) || appNames[pkg] || label);
    title.title = pkg;
    line.append(title);
    for (const [symbol, description, offset] of [["↑", "Move up", -1], ["↓", "Move down", 1]]) {
      const button = newButton(symbol, () => move(index, index + offset));
      button.setAttribute("aria-label", description + " " + label);
      button.disabled = index + offset < 0 || index + offset >= packages.length;
      line.append(button);
    }
    const remove = newButton("×", () => set(packages.filter((unused, i) => i !== index)));
    remove.setAttribute("aria-label", "Remove " + label);
    line.append(remove);
    line.ondragstart = event => { dragFrom = index; event.dataTransfer.setData("text/plain", pkg); };
    line.ondragover = event => { if (dragFrom !== null) event.preventDefault(); };
    line.ondrop = event => { event.preventDefault(); move(dragFrom, index); };
    line.ondragend = () => { dragFrom = null; };
    list.append(line);
  });
  const controls = element("div", undefined, "add-row");
  const input = element("input");
  input.name = field.key;
  input.id = "field-" + field.key;
  input.placeholder = "Choose or type an app package";
  input.autocomplete = "off";
  input.spellcheck = false;
  const choices = element("datalist");
  choices.id = "choices-" + field.key;
  input.setAttribute("list", choices.id);
  for (const [pkg,label] of byPackage) {
    if (packages.includes(pkg)) continue;
    const option = element("option");
    option.value = pkg;
    option.label = label;
    choices.append(option);
  }
  const add = () => {
    const pkg = input.value.trim();
    if (!/^[a-zA-Z][\w]*(\.[a-zA-Z][\w]*)+$/.test(pkg)) return message("Choose an app or enter its Android package name.", true);
    if (packages.includes(pkg)) return message("This app is already in the list.", true);
    set([...packages, pkg]);
  };
  input.onkeydown = event => { if (event.key === "Enter") { event.preventDefault(); add(); } };
  controls.append(input, choices, newButton("Add", add));
  holder.append(list, controls);
}

function renderFields() {
  const area = byId("fields");
  area.replaceChildren();
  if (!model?.supported) return;
  for (const field of model.fields.filter(item => item.group === group)) {
    const block = element("div", undefined, "setting");
    const heading = element("div", undefined, "field-top");
    const label = element("label", field.label);
    label.htmlFor = "field-" + field.key;
    heading.append(label);
    block.append(heading);
    const type = field.type;
    const current = effective(field);
    if (type === "packages") {
      renderPackages(field, block);
    } else {
      const control = element(type === "select" ? "select" : type === "labels" ? "textarea" : "input");
      control.name = field.key;
      control.id = label.htmlFor;
      if (type === "select") {
        for (const optionValue of field.options || []) {
          const option = element("option", String(optionValue));
          option.value = optionValue;
          control.append(option);
        }
      } else if (type === "boolean") {
        control.type = "checkbox";
        control.checked = Boolean(current);
        block.classList.add("toggle");
      } else if (type === "integer") {
        control.type = "number";
        if (field.min !== undefined) control.min = field.min;
        if (field.max !== undefined) control.max = field.max;
        control.step = 1;
        control.required = true;
      } else if (type === "color" && /^#[\da-f]{6}$/i.test(current || "")) {
        control.type = "color";
      } else if (type === "labels") {
        control.rows = 3;
        control.placeholder = "package.name=Display name";
      }
      if (type !== "boolean") control.value = Array.isArray(current) ? current.join("\n") : current ?? "";
      if (type === "boolean") heading.append(control); else block.append(control);
      const update = () => {
        let value = control.value;
        if (type === "boolean") value = control.checked;
        if (type === "integer" && control.validity.valid) value = Number(value);
        if (type === "labels") value = value.split("\n").map(line => line.trim()).filter(Boolean);
        updateDraft(field, value);
      };
      control.addEventListener(type === "select" || type === "boolean" ? "change" : "input", update);
    }
    if (has(model.overrides, field.key) || has(draft, field.key)) {
      const inherit = newButton("Use default", () => {updateDraft(field, null); renderFields();}, "inherit");
      inherit.setAttribute("aria-label", "Use launcher default for " + field.label);
      heading.insertBefore(inherit, type === "boolean" ? heading.lastChild : null);
    }
    if (field.description || field.help) block.append(element("p", field.description || field.help, "field-help"));
    area.append(block);
  }
}

function renderEditor() {
  const available = Boolean(model?.supported && device?.tv?.connected);
  byId("groups").hidden = byId("save-bar").hidden = byId("presets").hidden = !available;
  for (const button of byId("presets").querySelectorAll("[data-preset]")) {
    const values = presets[button.dataset.preset];
    button.disabled = !available || reading || writing || !model.fields.some(field => has(values,field.key));
  }
  byId("unavailable").hidden = available;
  byId("fields").hidden = !available;
  const groups = byId("groups");
  groups.replaceChildren();
  if (available) {
    const names = [...new Set(model.fields.map(field => field.group))];
    if (!names.includes(group)) group = names.includes("Layout") ? "Layout" : names[0];
    for (const name of names) {
      const button = newButton(name, () => {group = name; renderEditor(); byId("groups").querySelector('[aria-pressed="true"]')?.focus();});
      button.setAttribute("aria-pressed", String(name === group));
      groups.append(button);
    }
    renderFields();
  }
  drawPreview();
  updateActions();
}

async function loadHome() {
  const session = editSession;
  reading = true;
  message("Reading the current Home layout…");
  updateActions();
  try {
    const result = await home({action:"read"});
    if (session !== editSession) return;
    model = result;
    draft = {};
    byId("unavailable").textContent = result.message || "Home editing is unavailable for this launcher.";
    byId("preview-empty").textContent = "Home layout unavailable";
    message("");
  } catch (error) {
    if (session !== editSession) return;
    if (!model) byId("unavailable").textContent = error.message;
    message(error.message, true);
  } finally {
    if (session === editSession) { reading = false; renderEditor(); }
  }
}

async function updateDevice() {
  try {
    const result = await api("state");
    const wasOnline = connected();
    device = result;
    if (device.role !== "mac") {
      location.replace("/remote.html");
      return;
    }
    const online = connected();
    const deviceKey = device.tv?.host ? device.tv.host + ":" + device.tv.port : "";
    byId("connection").classList.toggle("online", online);
    byId("device-state").textContent = online ? "TV connected" : device.tv?.host ? "TV offline" : "Connect TV";
    byId("disconnect-state").hidden = online;
    byId("connection-note").textContent = device.adbAvailable ? device.tv?.detail || "Connect your TV to edit its Home layout." : "Install Android Platform-Tools, then reopen Dashboard.";
    if (deviceKey !== target) {
      editSession++;
      target = deviceKey;
      draft = {};
      model = null;
      reading = false;
      byId("unavailable").textContent = online ? "Reading TV settings…" : "Connect a TV to load its settings.";
      byId("preview-empty").textContent = online ? "Reading layout…" : "Connect a TV to preview its layout";
      renderEditor();
      if (online) await loadHome();
    } else if (online && !wasOnline) {
      if (Object.keys(draft).length) {
        renderEditor();
        message("TV reconnected. Your pending changes are still here.");
      } else {
        await loadHome();
      }
    } else if (!online) {
      byId("unavailable").textContent = "Connect a TV to load its Home settings.";
      renderEditor();
    }
  } catch (error) {
    byId("device-state").textContent = "Bridge offline";
    byId("connection").classList.remove("online");
    byId("disconnect-state").hidden = false;
    byId("connection-note").textContent = "Dashboard could not reach the bridge. Reopen it on your computer.";
    if (device?.tv) device.tv.connected = false;
    renderEditor();
  }
}

function refreshDevice() {
  if (!refreshTask) refreshTask = updateDevice().finally(() => {refreshTask = null;});
  return refreshTask;
}

const confirmDialog = byId("confirm-dialog");
function ask(action) {
  confirmAction = action;
  const count = Object.keys(draft).length;
  const applying = action === "apply";
  const undo = action === "undo";
  byId("confirm-title").textContent = applying ? "Apply Home changes?" : undo ? "Undo the last apply?" : "Discard unsaved changes?";
  byId("confirm-note").textContent = applying ? "Send " + count + (count === 1 ? " change" : " changes") + " to the connected TV." :
    undo ? "Restore the previous theme configuration. On-TV choices made through launcher settings cannot be restored here." : "Reload the current theme settings from the TV.";
  byId("reload-warning").hidden = !(applying || undo);
  byId("confirmApply").textContent = applying ? "Apply changes" : undo ? "Restore theme" : "Discard and reload";
  confirmDialog.showModal();
}

async function execute() {
  const action = confirmAction;
  confirmDialog.close();
  if (action === "reload") return loadHome();
  if (!connected() || writing || reading || !model?.supported) return;
  const session = editSession;
  writing = true;
  byId("editor").inert = true;
  updateActions();
  message(action === "apply" ? "Applying the layout to your TV…" : "Restoring the previous layout…");
  try {
    const body = {action, revision:model.revision};
    if (action === "apply") body.changes = {...draft};
    const result = await home(body);
    if (session !== editSession) return;
    model = result;
    draft = {};
    message(result.message || (action === "apply" ? "Home layout applied." : "Previous layout restored."));
  } catch (error) {
    if (session === editSession) message(error.message, true);
  } finally {
    writing = false;
    byId("editor").inert = false;
    renderEditor();
  }
}

for (const button of byId("presets").querySelectorAll("[data-preset]")) {
  button.onclick = () => {
    if (!connected() || !model?.supported || reading || writing) return;
    const settings = presets[button.dataset.preset];
    for (const field of model.fields) {
      if (has(settings, field.key)) updateDraft(field, settings[field.key]);
    }
    renderEditor();
    message(button.textContent + " previewed. Apply to send your edits.");
  };
}
byId("confirmApply").onclick = execute;
byId("apply").onclick = () => {
  const invalid = [...byId("fields").querySelectorAll("input,textarea,select")].find(node => !node.checkValidity());
  if (invalid) { invalid.reportValidity(); return; }
  ask("apply");
};
byId("discard").onclick = () => {draft = {}; renderEditor(); message("Draft discarded.");};
byId("undo").onclick = () => ask("undo");
byId("reload").onclick = () => Object.keys(draft).length ? ask("reload") : loadHome();
for (const button of document.querySelectorAll("[data-close]")) button.onclick = () => button.closest("dialog").close();

function openConnection() {
  const form = byId("connection-form");
  form.elements.host.value = device?.tv?.host || "";
  form.elements.port.value = device?.tv?.port || 5555;
  byId("connect-status").textContent = "";
  byId("connection-dialog").showModal();
}
byId("connect-now").onclick = byId("connection").onclick = openConnection;

function bindConnection(id, work) {
  const form = byId(id);
  form.onsubmit = async event => {
    event.preventDefault();
    const status = byId("connect-status");
    const submit = form.querySelector("button");
    submit.disabled = true;
    status.textContent = "Connecting…";
    status.classList.remove("error");
    try {
      await work(new FormData(form));
    } catch (error) {
      status.textContent = error.message;
      status.classList.add("error");
    } finally {
      submit.disabled = false;
    }
  };
}
bindConnection("connection-form", async values => {
  if (Object.keys(draft).length && !window.confirm("Connecting will reload Home settings. Discard your pending edits?")) {
    byId("connect-status").textContent = "";
    return;
  }
  await api("connect", {host:values.get("host").trim(), port:Number(values.get("port"))});
  if (refreshTask) await refreshTask;
  await refreshDevice();
  if (connected()) {
    byId("connection-dialog").close();
    if (Object.keys(draft).length) await loadHome();
  } else byId("connect-status").textContent = device.tv?.detail || "Approve the TV connection and retry.";
});
bindConnection("pair-form", async values => {
  const host = byId("connection-form").elements.host.value.trim();
  if (!host) throw Error("Enter the TV IP address first.");
  await api("adb-pair", {host, port:Number(values.get("port")), code:values.get("code")});
  byId("pair-form").reset();
  byId("connect-status").textContent = "TV paired. Enter the connection port above and choose Connect to TV.";
});
window.addEventListener("beforeunload", event => {
  if (Object.keys(draft).length) {event.preventDefault();event.returnValue = "";}
});
refreshDevice();
setInterval(() => {if (!document.hidden && !writing) refreshDevice();}, 12000);
