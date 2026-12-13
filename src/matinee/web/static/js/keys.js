// My profile's "API keys": the profile's named keys for apps that pick films as the viewer, such as a voice
// assistant. Each row names a key, when it was made and last used, and "Revoke", which asks first. Making a key shows
// its secret once, with "Copy"; the server never sends it again, so closing the box loses it for good.

import { del, get, post } from "./api.js";
import { h } from "./dom.js";

export const KEYS_HELP = "A key lets an app, like a voice assistant, pick films as you. It follows your settings and hidden films, and changes nothing.";
export const SHOWN_ONCE = "Copy this key now. I won't show it again.";
const NONE = "No keys yet.";
const FRESH_MS = 10_000;

// A stored time as a date a person reads: "13 Dec 2026".
export function when(iso, locale) {
  return new Date(iso).toLocaleDateString(locale, { day: "numeric", month: "short", year: "numeric" });
}

export function keyMeta(key, locale) {
  const used = key.last_used_at ? `last used ${when(key.last_used_at, locale)}` : "never used";
  return `Made ${when(key.created_at, locale)} · ${used}`;
}

// Copies the secret: the clipboard where the browser allows it (HTTPS or localhost), else the field's selection.
async function copy(field) {
  field.focus();
  field.select();
  try {
    await navigator.clipboard.writeText(field.value);
    return true;
  } catch {
    return document.execCommand?.("copy") ?? false;
  }
}

function reveal(made, onDone) {
  const field = h("input", { class: "field key-secret", type: "text", readonly: true, "aria-label": `The key for ${made.name}`, spellcheck: "false" });
  field.value = made.key;
  const status = h("p", { class: "name-status", role: "status" });
  const copier = h("button", { class: "action gold", type: "button" }, "Copy");
  copier.addEventListener("click", async () => {
    status.textContent = (await copy(field)) ? "Copied to your clipboard." : "Select the key and copy it.";
  });
  const done = h("button", { class: "action cream", type: "button", onclick: onDone }, "Done");
  return h(
    "div",
    { class: "key-reveal", role: "group", "aria-label": `New key: ${made.name}` },
    h("p", { class: "key-once" }, SHOWN_ONCE),
    h("div", { class: "key-copy" }, field, copier),
    status,
    done,
  );
}

function row(key, id, redraw) {
  const status = h("p", { class: "name-status", role: "status" });
  const revoke = h("button", { class: "action rose", type: "button" }, "Revoke");
  const ways = h("div", { class: "key-ways" }, revoke);
  revoke.addEventListener("click", () => {
    const yes = h("button", { class: "letterbox danger", type: "button" }, "Yes, revoke it");
    const no = h("button", { class: "letterbox", type: "button" }, "No, keep it");
    no.addEventListener("click", () => {
      ways.replaceChildren(revoke);
      revoke.focus({ preventScroll: true });
    });
    yes.addEventListener("click", async () => {
      yes.disabled = no.disabled = true;
      const res = await del(`/api/profiles/${id}/keys/${key.id}`);
      if (res.ok) return redraw();
      status.textContent = res.data.message;
      yes.disabled = no.disabled = false;
      return undefined;
    });
    ways.replaceChildren(h("div", { class: "delete-ask", role: "group", "aria-label": `Revoke ${key.name}?` }, h("p", { class: "key-ask" }, "Apps using this key stop working at once."), yes, no));
    no.focus();
  });
  return h("li", { class: "key-row", "data-key": key.id }, h("div", { class: "key-words" }, h("p", { class: "key-name" }, key.name), h("p", { class: "key-meta" }, keyMeta(key))), ways, status);
}

function maker(id, onMade) {
  const field = h("input", { class: "field key-name-field", type: "text", maxlength: 40, placeholder: "Name it, like Voice assistant", "aria-label": "New key's name", autocomplete: "off" });
  const status = h("p", { class: "name-status", role: "status" });
  const make = h("button", { class: "action gold", type: "submit" }, "Make a key");
  const form = h("form", { class: "key-maker" }, field, make, status);
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    make.disabled = true;
    const res = await post(`/api/profiles/${id}/keys`, { name: field.value });
    make.disabled = false;
    if (!res.ok) {
      status.textContent = res.data.message;
      return;
    }
    field.value = "";
    status.textContent = "";
    onMade(res.data);
  });
  return form;
}

// Fills the part's body with the profile's keys and the form to make one; `id` is the profile's.
export async function keysPart(body, id) {
  const list = h("ul", { class: "key-list" });
  const shown = h("div", { class: "key-shown" });
  const redraw = async () => {
    const res = await get(`/api/profiles/${id}/keys`);
    if (!res.ok) return list.replaceChildren(h("li", { class: "part-empty" }, res.data.message));
    if (!res.data.length) return list.replaceChildren(h("li", { class: "part-empty" }, NONE));
    return list.replaceChildren(...res.data.map((k) => row(k, id, redraw)));
  };
  const made = (key) => {
    const box = reveal(key, () => {
      shown.replaceChildren();
      body.querySelector(".key-name-field")?.focus();
    });
    shown.replaceChildren(box);
    box.querySelector(".key-secret").focus();
    box.querySelector(".key-secret").select();
    redraw();
  };
  body.replaceChildren(h("p", { class: "set-help key-help" }, KEYS_HELP), list, shown, maker(id, made));
  await redraw();
  // An app's first use can land while the page is open: each row's "never used" catches up in place, leaving an open
  // revoke question and the focus as they are. Stops once My profile closes.
  const ticker = setInterval(async () => {
    if (!list.isConnected) return clearInterval(ticker);
    if (document.hidden) return undefined;
    const res = await get(`/api/profiles/${id}/keys`);
    for (const k of res.ok ? res.data : []) {
      const meta = list.querySelector(`[data-key="${k.id}"] .key-meta`);
      if (meta) meta.textContent = keyMeta(k);
    }
    return undefined;
  }, FRESH_MS);
}
