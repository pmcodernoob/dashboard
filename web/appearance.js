"use strict";
const el = (id) => document.getElementById(id);
const themeGroups = { wall: "Wallpaper", clock: "Screensaver" };
let state,
  systemSaver,
  theme,
  picture,
  thumbnail,
  page = 0,
  generation = 0;
let busy = false;
const draft = { wall: {}, clock: {} };

function selectPage() {
  const saver = location.hash === "#screensaver";
  el("wallpapers").hidden = saver;
  el("screensaver").hidden = !saver;
  document.querySelectorAll("nav a").forEach((a) => {
    if (a.getAttribute("href") === (saver ? "#screensaver" : "#wallpapers"))
      a.setAttribute("aria-current", "page");
    else a.removeAttribute("aria-current");
  });
}
window.addEventListener("hashchange", selectPage);
selectPage();

async function api(path, payload) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-CSRF-Token": state.csrf },
    body: JSON.stringify(payload),
  });
  const result = await response.json();
  if (!response.ok || result.ok === false)
    throw Error(result.error || "The TV could not complete the request.");
  return result;
}
const appearance = (action, rest = {}) =>
  api("/api/appearance", { action, ...rest });
function sync() {
  const available = state?.role === "mac" && state.tv?.connected && !busy;
  ["image", "picker", "native-saver", "refresh-saver", "more"].forEach((id) => {
    el(id).disabled = !available;
  });
  el("save-picture").disabled = !available || !picture;
  el("service").disabled = !available || !systemSaver?.services?.length;
  el("save-service").disabled =
    el("service").disabled ||
    el("service").value === (systemSaver?.configured || "");
  el("toggle-saver").disabled =
    !available || typeof systemSaver?.enabled !== "boolean";
  el("gallery")
    .querySelectorAll("button")
    .forEach((b) => {
      b.disabled = !available;
    });
  Object.keys(themeGroups).forEach((group) => {
    el(group + "-warning").hidden = !Object.keys(draft[group]).length;
    el("save-" + group).disabled =
      !available || !Object.keys(draft[group]).length;
    el(group + "-theme")
      .querySelectorAll("input,select")
      .forEach((input) => {
        input.disabled = !available;
      });
  });
}
async function run(feedback, fn) {
  if (busy) return;
  busy = true;
  sync();
  const status = el(feedback);
  status.textContent = "Working…";
  try {
    status.textContent = await fn();
  } catch (error) {
    status.textContent = error.message;
  } finally {
    busy = false;
    sync();
  }
}
async function gallery(reset = false) {
  const next = reset ? 0 : page + 1;
  const result = await appearance("gallery", { page: next });
  if (reset) el("gallery").replaceChildren();
  page = next;
  result.items.forEach((item) => {
    const card = document.createElement("article"),
      img = new Image(),
      name = document.createElement("span");
    img.src = "data:image/jpeg;base64," + item.thumbnail;
    img.alt = "";
    img.loading = "lazy";
    name.textContent = item.name;
    const use = document.createElement("button");
    use.textContent = "Show on Home";
    use.setAttribute("aria-label", "Show " + item.name + " on Home");
    use.onclick = () =>
      run(
        "wall-message",
        async () =>
          (await appearance("reuse-wallpaper", { id: item.id })).message,
      );
    card.append(img, name, use);
    el("gallery").append(card);
  });
  if (reset && !result.items.length)
    el("gallery").textContent = "Add your first picture to start a collection.";
  el("more").hidden = !result.more;
  sync();
}
function encode(bitmap, maxWidth, maxHeight, quality) {
  const canvas = document.createElement("canvas");
  const scale = Math.min(1, maxWidth / bitmap.width, maxHeight / bitmap.height);
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const ctx = canvas.getContext("2d", { alpha: false });
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, canvas.width, canvas.height);
  ctx.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/jpeg", quality).split(",")[1];
}
function clearImage() {
  generation++;
  picture = thumbnail = "";
  el("image").value = "";
  el("selection").hidden = true;
  el("preview").removeAttribute("src");
  sync();
}
el("image").onchange = async () => {
  const file = el("image").files[0];
  const version = ++generation;
  picture = thumbnail = "";
  el("selection").hidden = true;
  sync();
  if (!file) return;
  let bitmap;
  try {
    bitmap = await createImageBitmap(file);
    if (version !== generation) return;
    const image = encode(bitmap, 3840, 2160, 0.85);
    const small = encode(bitmap, 300, 175, 0.65);
    if (
      !image ||
      image.length > 4 * Math.ceil((8 * 1024 * 1024) / 3) ||
      !small ||
      small.length > 4 * Math.ceil(65536 / 3)
    )
      throw Error();
    picture = image;
    thumbnail = small;
    el("name").value =
      file.name.replace(/\.[^.]+$/, "").slice(0, 100) || "Wallpaper";
    el("preview").src = "data:image/jpeg;base64," + small;
    el("selection").hidden = false;
    el("wall-message").textContent = "";
  } catch {
    el("wall-message").textContent =
      "Choose a JPEG, PNG or WebP that your browser can open.";
  } finally {
    bitmap?.close();
    sync();
  }
};
el("cancel-picture").onclick = clearImage;
el("save-picture").onclick = () =>
  run("wall-message", async () => {
    const result = await appearance("wallpaper", {
      image: picture,
      thumbnail,
      name: el("name").value.trim(),
    });
    clearImage();
    await gallery(true);
    return result.message;
  });
el("more").onclick = () =>
  run("wall-message", async () => {
    await gallery();
    return "";
  });
el("picker").onclick = () =>
  run(
    "wall-message",
    async () => (await appearance("launcher-settings")).message,
  );
el("native-saver").onclick = () =>
  run("saver-message", async () => (await appearance("screensaver")).message);
async function saverState() {
  systemSaver = await appearance("saver-state");
  const enabled =
    systemSaver.enabled === true
      ? "Enabled"
      : systemSaver.enabled === false
        ? "Disabled"
        : "Managed by the TV";
  const service = el("service");
  service.replaceChildren(new Option("TV default", ""));
  (systemSaver.services || []).forEach((component) => {
    const [pkg, type] = component.split("/");
    service.add(new Option(type.split(".").pop() + " · " + pkg, component));
  });
  if (
    systemSaver.configured &&
    !(systemSaver.services || []).includes(systemSaver.configured)
  ) {
    service.add(
      new Option("Current · " + systemSaver.configured, systemSaver.configured),
    );
  }
  service.value = systemSaver.configured || "";
  el("saver-choice").hidden = !systemSaver.services?.length;
  el("component").textContent =
    enabled +
    " · " +
    (systemSaver.component ||
      "Use TV settings to see its selected screensaver.");
  el("toggle-saver").textContent =
    systemSaver.enabled === true
      ? "Disable Android screensaver"
      : "Enable Android screensaver";
  sync();
}
el("service").onchange = sync;
el("save-service").onclick = () =>
  run("saver-message", async () => {
    const result = await appearance("saver-choice", {
      component: el("service").value || null,
      previous: systemSaver.configured,
      user: systemSaver.user,
    });
    await saverState();
    return result.message;
  });
el("refresh-saver").onclick = () =>
  run("saver-message", async () => {
    await saverState();
    return "";
  });
el("toggle-saver").onclick = () =>
  run("saver-message", async () => {
    const result = await appearance("saver-enabled", {
      enabled: !systemSaver.enabled,
      previous: systemSaver.enabled,
      user: systemSaver.user,
    });
    await saverState();
    return result.message;
  });

function renderTheme(group) {
  const container = el(group + "-theme");
  container.replaceChildren();
  const fields = (theme.fields || []).filter(
    (f) => f.group === themeGroups[group],
  );
  if (!theme.supported || !fields.length) {
    container.textContent =
      theme.message || "This theme setting is unavailable.";
    return;
  }
  fields.forEach((f) => {
    const label = document.createElement("label"),
      isNumber = ["int", "integer", "number"].includes(f.type);
    const isBool = ["bool", "boolean", "toggle"].includes(f.type);
    const input = document.createElement(isNumber ? "input" : "select");
    label.textContent = f.label;
    if (isNumber) {
      input.type = "number";
      input.required = true;
      input.step = 1;
      input.min = f.min;
      input.max = f.max;
    } else {
      (isBool ? [true, false] : f.options || []).forEach((v) => {
        input.add(new Option(isBool ? (v ? "On" : "Off") : v, String(v)));
      });
    }
    input.value = String(
      Object.hasOwn(draft[group], f.key)
        ? draft[group][f.key]
        : theme.values[f.key],
    );
    input.oninput = () => {
      const value = isNumber
        ? Number(input.value)
        : isBool
          ? input.value === "true"
          : input.value;
      if (isNumber && (!input.value || !input.validity.valid)) {
        input.reportValidity();
        return;
      }
      if (value === theme.values[f.key]) delete draft[group][f.key];
      else draft[group][f.key] = value;
      sync();
    };
    label.append(input);
    container.append(label);
  });
}
Object.keys(themeGroups).forEach((group) => {
  el("save-" + group).onclick = () =>
    run(group + "-theme-message", async () => {
      const bad = el(group + "-theme").querySelector("input:invalid");
      if (bad) {
        bad.reportValidity();
        throw Error("Check the highlighted value.");
      }
      try {
        const result = await api("/api/home", {
          action: "apply",
          revision: theme.revision,
          changes: draft[group],
        });
        draft[group] = {};
        theme = result;
        Object.keys(themeGroups).forEach(renderTheme);
        return result.message || "Theme saved. Home is open on the TV.";
      } catch (error) {
        // The next edit is based on the TV's latest version, including another window's changes.
        theme = await api("/api/home", { action: "read" });
        Object.keys(themeGroups).forEach(renderTheme);
        throw error;
      }
    });
});
async function start() {
  const response = await fetch("/api/state", { cache: "no-store" });
  state = await response.json();
  if (state.role !== "mac" || !state.tv?.connected) {
    el("appearance-connection").textContent =
      state.role !== "mac"
        ? "Open Dashboard on the computer hosting this TV connection."
        : "Open Home layout and connect your TV first.";
    el("component").textContent = "Waiting for a connected TV.";
    sync();
    return;
  }
  sync();
  await Promise.all([
    gallery(true).catch((e) => {
      el("wall-message").textContent = e.message;
    }),
    saverState().catch((e) => {
      el("component").textContent = e.message;
    }),
    api("/api/home", { action: "read" })
      .then((s) => {
        theme = s;
        Object.keys(themeGroups).forEach(renderTheme);
      })
      .catch((e) => {
        el("wall-theme-message").textContent = el(
          "clock-theme-message",
        ).textContent = e.message;
      }),
  ]);
  sync();
}
start().catch(() => {
  el("appearance-connection").textContent =
    "Could not reach Dashboard. Reopen it on your computer.";
});
