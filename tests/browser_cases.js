"use strict";

const frame = document.querySelector("#screen");
const result = document.querySelector("#result");

function check(condition, description) {
  if (!condition) throw new Error(description);
}

async function until(description, read) {
  for (let attempt = 0; attempt < 160; attempt += 1) {
    const value = await read();
    if (value) return value;
    await new Promise(resolve => setTimeout(resolve, 30));
  }
  throw new Error("Timed out waiting for " + description);
}

function element(selector) {
  return frame.contentDocument.querySelector(selector);
}

function isVisible(node) {
  return Boolean(node && node.getClientRects().length);
}

async function configure(options) {
  await fetch("/_fixture/reset", {
    method: "POST",
    headers: {"Content-Type": "application/json"},
    body: JSON.stringify(options),
  });
}

async function writes() {
  return (await fetch("/_fixture/writes")).json();
}

async function openPage(path, selector) {
  const destination = new URL(path, location.href);
  destination.searchParams.set("test", String(Date.now()));
  frame.src = destination.href;
  await until("page " + path, () => frame.contentWindow.location.href === destination.href &&
    frame.contentDocument.readyState === "complete" && element(selector));
}

async function checkHome() {
  await configure({});
  await openPage("/", "#tv-preview");
  await until("layout editor", () => element('[name="columns"]'));
  const preset = element('[data-preset="compact"]');
  check(preset, "Compact layout preset missing");
  preset.click();
  await until("preset staged", () => !element("#apply").disabled);
  check((await writes()).length === 0, "Trying a preset changed the TV");
  element("#discard").click();
  const input = await until("restored layout", () => element('[name="columns"]'));
  const apply = element("#apply");
  check(apply.disabled, "Apply should be disabled until a field changes");
  const alternate = Number(input.value) === 4 ? 5 : 4;
  const edit = () => {
    input.value = String(alternate);
    input.dispatchEvent(new Event("input", {bubbles: true}));
    input.dispatchEvent(new Event("change", {bubbles: true}));
  };
  edit();
  await until("unsaved draft", () => !apply.disabled);
  check((await writes()).length === 0, "Editing a draft sent a TV command");
  element("#discard").click();
  await until("discarded draft", () => apply.disabled);
  check((await writes()).length === 0, "Discard sent a TV command");

  // Some layouts render fresh controls after Discard.
  const active = element('[name="columns"]');
  active.value = String(alternate);
  active.dispatchEvent(new Event("change", {bubbles: true}));
  active.dispatchEvent(new Event("input", {bubbles: true}));
  const rows = element('[name="rows_below_dock"]');
  check(rows, "Additional layout field missing");
  rows.value = "1";
  rows.dispatchEvent(new Event("input", {bubbles: true}));
  rows.dispatchEvent(new Event("change", {bubbles: true}));
  await until("enabled Apply", () => !apply.disabled);
  apply.click();
  const confirm = await until("confirmation", () => isVisible(element("#confirmApply")) && element("#confirmApply"));
  check((await writes()).length === 0, "Opening the confirmation changed the TV");
  confirm.click();
  const saved = await until("Apply request", async () => {
    const all = await writes();
    return all.length && all;
  });
  check(saved.length === 1 && saved[0].route === "/api/home" && saved[0].action === "apply", "Expected one Home update");
  check(Number(saved[0].changes.columns) === alternate && Number(saved[0].changes.rows_below_dock) === 1 && saved[0].revision === "1", "Incorrect revision or grid columns");
  await until("applied draft", () => apply.disabled);

  for (const [selector, ending] of [
    ["#wallpapersNav", "/appearance.html#wallpapers"],
    ["#saverNav", "/appearance.html#screensaver"],
    ["#remoteNav", "/remote.html"],
  ]) {
    const link = element(selector);
    check(link && new URL(link.href).pathname + new URL(link.href).hash === ending, "Incorrect link " + selector);
    link.click();
    await until("navigation " + ending, () => frame.contentWindow.location.pathname + frame.contentWindow.location.hash === ending);
    if (ending.startsWith("/appearance.html")) {
      const section = ending.split("#")[1];
      const heading = await until("active appearance panel", () => {
        const node = element("#" + section + " h1");
        return isVisible(node) && node;
      });
      check(heading.textContent.trim().toLowerCase() === section, "Incorrect active appearance panel");
    }
    if (ending === "/remote.html") {
      const select = await until("active remote", () => {
        const node = element('[data-key="ok"]');
        return node && !node.disabled && node;
      });
      select.click();
      await until("key action", async () => (await writes()).some(entry => entry.route === "/api/key" && entry.key === "ok"));
    }
    await openPage("/", "#tv-preview");
    await until("Home editor after navigation", () => element('[name="columns"]'));
  }
}

async function checkConnectionAndPhone() {
  await configure({connected: false});
  await openPage("/", "#tv-preview");
  await until("connection prompt", () => isVisible(element("#disconnect-state")));
  check(!isVisible(element('[name="columns"]')) || element('[name="columns"]').disabled, "Offline TV has active Home controls");
  check((await writes()).length === 0, "Offline mode submitted TV changes");

  await configure({supported: false});
  await openPage("/", "#tv-preview");
  await until("unsupported launcher hint", () => isVisible(element("#unavailable")) && element("#unavailable").textContent.includes("not found"));
  check((await writes()).length === 0, "Unsupported launcher submitted TV changes");

  for (const width of [390, 320]) {
    frame.style.width = width + "px";
    await configure({role: "phone"});
    frame.src = "/?mobile=" + width;
    await until("phone remote", () => frame.contentWindow.location.pathname === "/remote.html" &&
      isVisible(element("#board")) && element("#badge").textContent.includes("connected"));
    const doc = frame.contentDocument.documentElement;
    check(doc.scrollWidth <= doc.clientWidth + 1, "Phone remote overflows at " + width + "px");
    check(!isVisible(element("#appearance")), "Phone received an owner-only appearance control");
  }
  await configure({role: "guest"});
  frame.src = "/?guest=1";
  await until("phone pairing form", () => frame.contentWindow.location.pathname === "/remote.html" && isVisible(element("#join")));
}

(async () => {
  try {
    await checkHome();
    await checkConnectionAndPhone();
    await configure({});
    document.documentElement.dataset.checks = "pass";
    result.textContent = "All browser checks passed";
  } catch (error) {
    document.documentElement.dataset.checks = "fail";
    result.textContent = error.message;
  }
})();
