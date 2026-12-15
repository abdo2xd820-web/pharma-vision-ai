"use strict";
// Safe DOM rendering only: no unsafe HTML injection with dynamic data (Phase 2.0.1 P2).
let token = null, currentRx = null;
const $ = (id) => document.getElementById(id);
const el = (tag, text, className) => {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
};

async function api(path, options = {}) {
  const res = await fetch(path, {
    ...options,
    headers: { "Content-Type": "application/json",
               ...(token ? { Authorization: "Bearer " + token } : {}) },
  });
  const body = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(body.detail || body.error || res.status);
  return body;
}

$("login").onclick = async () => {
  try {
    const r = await api("/api/v1/auth/login", { method: "POST",
      body: JSON.stringify({ email: $("email").value, password: $("password").value }) });
    token = r.token;
    $("who").textContent = `${r.user.email} (${r.user.role})`;
    $("login-box").hidden = true; $("app").hidden = false;
    await refreshList();
  } catch (e) { $("login-msg").textContent = "Sign-in failed: " + e.message; }
};

async function refreshList() {
  const { prescriptions } = await api("/api/v1/prescriptions");
  const list = $("list");
  list.replaceChildren();
  if (!prescriptions.length) list.append(el("li", "No prescriptions yet."));
  for (const p of prescriptions) {
    const li = el("li");
    const btn = el("button", p.prescription_id);
    btn.onclick = () => openRx(p.prescription_id);
    li.append(btn, document.createTextNode(" " + p.status));
    list.append(li);
  }
}

$("upload").onclick = async () => {
  const file = $("file").files[0];
  if (!file) { $("msg").textContent = "Choose a synthetic image first."; return; }
  const buf = new Uint8Array(await file.arrayBuffer());
  let binary = ""; buf.forEach(b => binary += String.fromCharCode(b));
  try {
    const r = await api("/api/v1/prescriptions", { method: "POST", body: JSON.stringify({
      consent_basis: "synthetic", content_type: file.type,
      image_base64: btoa(binary) }) });
    $("msg").textContent = "Uploaded " + r.prescription_id;
    await refreshList(); await openRx(r.prescription_id);
  } catch (e) { $("msg").textContent = "Upload rejected: " + e.message; }
};

async function openRx(id) {
  currentRx = id;
  const rx = await api("/api/v1/prescriptions/" + id);
  const { url } = await api(`/api/v1/prescriptions/${id}/image-url?purpose=masked`);
  $("rx-image").src = url;
  $("review").hidden = false;
  renderItems(rx.analysis);
}

function renderItems(analysis) {
  const box = $("items");
  box.replaceChildren();
  if (!analysis) { box.append(el("p", "No analysis yet.")); return; }
  box.append(el("p", analysis.disclaimer, "note"));
  for (const item of analysis.items) {
    const div = el("div", undefined, "item");
    div.append(el("p", `Item ${item.item_number}: ${item.state}`, "state"));
    const raw = el("div", undefined, "raw");
    raw.append(el("strong", "Raw recognition (separate from interpretation): "),
               document.createTextNode(item.raw_recognition.text || "(unreadable)"));
    div.append(raw);
    if (!item.candidates.length) div.append(el("p", "No candidates — abstained."));
    for (const c of item.candidates) {
      const cand = el("div", undefined, "candidate");
      const title = el("div");
      title.append(document.createTextNode(`#${c.rank} `), el("strong", c.name),
                   document.createTextNode(" — " + (c.ingredient || "")));
      cand.append(title);
      cand.append(el("div",
        `${c.category_label} · ${c.verification_status}` +
        (c.jurisdiction ? " · " + c.jurisdiction : "") +
        (c.lasa_of ? " · LASA alternative" : ""),
        "cat " + (c.verification_status === "unverified" ? "unverified" : "reference")));
      cand.append(el("div",
        `Evidence: visual ${c.evidence.visual}, form/strength ${c.evidence.form_strength}, ` +
        `context ${c.evidence.context} · confirmed: ${c.confirmed}`));
      const choose = el("button", "Choose this candidate");
      choose.onclick = () => decide(item.item_number, "alternative_chosen", c.candidate_id);
      cand.append(choose);
      div.append(cand);
    }
    for (const [label, decision] of [["Confirm", "confirmed"],
                                     ["Mark unreadable", "marked_unreadable"]]) {
      const btn = el("button", label);
      btn.onclick = () => decide(item.item_number, decision, null);
      div.append(btn);
    }
    box.append(div);
  }
}

async function decide(itemNumber, decision, candidateId) {
  await api(`/api/v1/prescriptions/${currentRx}/items/${itemNumber}/decision`,
    { method: "POST", body: JSON.stringify({ decision, candidate_id: candidateId, after: {} }) });
  $("msg").textContent = `Item ${itemNumber}: ${decision} recorded (audited).`;
}

$("analyze").onclick = async () => {
  const analysis = await api(`/api/v1/prescriptions/${currentRx}/analyze`, { method: "POST", body: "{}" });
  renderItems(analysis); await refreshList();
};
$("delete").onclick = async () => {
  await api("/api/v1/prescriptions/" + currentRx, { method: "DELETE" });
  $("review").hidden = true; $("msg").textContent = "Securely deleted."; await refreshList();
};
