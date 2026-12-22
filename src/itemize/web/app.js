"use strict";

const $ = (s) => document.querySelector(s);
const form = $("#form");
const fileIn = $("#file");
const drop = $("#drop");
const statusEl = $("#status");
let chosen = null; // {b64, name} for an upload or a sample

const SAMPLES = [
  { file: "/samples/er-visit.jpg", label: "Emergency room visit (photo)", fill: { coverage: "private", care: "emergency", setting: "hospital", facility_in_network: "yes", provider_in_network: "yes" } },
  { file: "/samples/hospital-stay.png", label: "Three-night hospital stay", fill: { admitted: "2026-09-14", discharged: "2026-09-17", coverage: "private", care: "planned", setting: "hospital", facility_in_network: "yes" } },
  { file: "/samples/anesthesia.png", label: "Out-of-network anesthesia bill", fill: { coverage: "private", care: "planned", setting: "hospital", facility_in_network: "yes", provider_in_network: "no", provider_role: "anesthesia", signed_waiver: "yes", eob: "250.00" } },
  { file: "/samples/summary.png", label: "Summary statement, no details", fill: { coverage: "none", care: "planned", setting: "office_or_clinic", gfe: "300", hh_size: "3", hh_income: "41000" } },
];

const money = (c) => (c < 0 ? "-" : "") + "$" + (Math.abs(c) / 100).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const usDate = (iso) => (iso ? `${iso.slice(5, 7)}/${iso.slice(8, 10)}/${iso.slice(2, 4)}` : "");

function el(tag, attrs = {}, ...kids) {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k === "class") n.className = v;
    else if (k === "text") n.textContent = v;
    else n.setAttribute(k, v);
  }
  for (const k of kids) if (k != null) n.append(k);
  return n;
}

function setStatus(msg, error = false) {
  statusEl.textContent = msg;
  statusEl.classList.toggle("error", error);
}

function toB64(buf) {
  const bytes = new Uint8Array(buf);
  let s = "";
  for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
  return btoa(s);
}

async function shrinkPhoto(blob) {
  // Re-draw the photo: fixes rotation, drops location data, keeps it under the upload limit.
  const bmp = await createImageBitmap(blob, { imageOrientation: "from-image" });
  const scale = Math.min(1, 2400 / Math.max(bmp.width, bmp.height));
  const c = document.createElement("canvas");
  c.width = Math.round(bmp.width * scale);
  c.height = Math.round(bmp.height * scale);
  c.getContext("2d").drawImage(bmp, 0, 0, c.width, c.height);
  const out = await new Promise((r) => c.toBlob(r, "image/jpeg", 0.9));
  return toB64(await out.arrayBuffer());
}

async function useFile(f) {
  if (!f) return;
  try {
    if (f.type === "application/pdf" || /\.pdf$/i.test(f.name)) {
      if (f.size > 4_000_000) return setStatus("That PDF is over 4 MB. Upload only the pages with charges, or take photos of them.", true);
      chosen = { b64: toB64(await f.arrayBuffer()), name: f.name };
    } else if (f.type.startsWith("image/")) {
      chosen = { b64: await shrinkPhoto(f), name: f.name };
    } else {
      return setStatus("Upload a PDF, JPEG or PNG, or paste the text.", true);
    }
    drop.classList.add("has-file");
    $("#file-name").textContent = `Ready: ${f.name}`;
    document.querySelectorAll(".sample").forEach((b) => b.setAttribute("aria-pressed", "false"));
    setStatus("");
  } catch {
    setStatus("That file couldn't be opened. Try a different photo or PDF.", true);
  }
}

fileIn.addEventListener("change", () => useFile(fileIn.files[0]));
["dragover", "dragenter"].forEach((e) => drop.addEventListener(e, (ev) => { ev.preventDefault(); drop.classList.add("over"); }));
["dragleave", "drop"].forEach((e) => drop.addEventListener(e, () => drop.classList.remove("over")));
drop.addEventListener("drop", (ev) => { ev.preventDefault(); useFile(ev.dataTransfer.files[0]); });

function fill(values) {
  form.reset();
  for (const [k, v] of Object.entries(values)) {
    const f = form.elements[k];
    if (f) f.value = v;
  }
  if (values.hh_size) form.querySelectorAll("details.more")[0].open = true;
}

for (const s of SAMPLES) {
  const b = el("button", { type: "button", class: "sample", "aria-pressed": "false", text: s.label });
  b.addEventListener("click", async () => {
    setStatus("Loading the sample...");
    const r = await fetch(s.file);
    const buf = await r.arrayBuffer();
    fill(s.fill);
    chosen = { b64: toB64(buf), name: s.label };
    $("#text").value = "";
    drop.classList.remove("has-file");
    $("#file-name").textContent = "Photos: flat, in good light, whole page in view";
    document.querySelectorAll(".sample").forEach((x) => x.setAttribute("aria-pressed", String(x === b)));
    setStatus(`Sample ready: ${s.label}. Press "Check this bill".`);
  });
  $("#samples").append(b);
}

const num = (v) => {
  const t = String(v || "").replace(/[$,\s]/g, "");
  return t === "" || isNaN(Number(t)) ? null : Number(t);
};

form.addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const F = form.elements;
  const text = $("#text").value.trim();
  if (!chosen && !text) return setStatus("Add a bill first: upload it, paste its text, or try a sample.", true);
  const answers = {};
  for (const k of ["coverage", "care", "setting", "facility_in_network", "provider_in_network", "provider_role", "signed_waiver"]) {
    if (F[k].value) answers[k] = F[k].value;
  }
  if (num(F.gfe.value) != null) answers.gfe_total = num(F.gfe.value);
  if (F.bill_date.value) answers.bill_date = F.bill_date.value;
  const body = {
    text: chosen ? null : text,
    file: chosen ? chosen.b64 : null,
    stay: { admitted: F.admitted.value || null, discharged: F.discharged.value || null },
    eob_you_owe: num(F.eob.value),
    answers,
    household: { size: num(F.hh_size.value), income: num(F.hh_income.value), state: F.hh_state.value },
    who: { name: F.who_name.value, provider: F.who_provider.value, account: F.who_account.value },
  };
  const btn = $("#go");
  btn.disabled = true;
  $("#results").hidden = true;
  setStatus(chosen ? "Reading your bill. A photo or scan takes 10 to 30 seconds a page..." : "Checking...");
  try {
    const r = await fetch("/api/check", { method: "POST", headers: { "Content-Type": "application/json", "X-Itemize": "1" }, body: JSON.stringify(body) });
    const data = await r.json().catch(() => ({}));
    if (!r.ok) {
      const d = data.detail;
      throw new Error(typeof d === "string" ? d : "Something in the form isn't right. Check the dates and amounts.");
    }
    show(data);
    setStatus("");
  } catch (e) {
    setStatus(e.message && e.message !== "Failed to fetch" ? e.message : "Couldn't reach Itemize. Check your connection and try again.", true);
  } finally {
    btn.disabled = false;
  }
});

function show(d) {
  const bill = d.bill;
  const problems = d.findings.filter((f) => f.severity === "problem");
  const checks = d.findings.filter((f) => f.severity === "check");
  const v = $("#verdict");
  v.className = "verdict" + (problems.length ? " bad" : checks.length ? " ask" : "");
  let head, sub;
  if (bill.kind === "eob") {
    head = "This is an Explanation of Benefits, not a bill.";
    sub = bill.eob_you_owe != null ? `It says you owe ${money(bill.eob_you_owe)}. Keep it to check the bill against.` : "Keep it to check the bill against.";
  } else if (problems.length) {
    const n = `${problems.length} likely ${problems.length === 1 ? "error" : "errors"}`;
    const due = bill.amount_due;
    if (d.at_stake && due != null && d.at_stake > due) {
      // the disputed charges are bigger than the patient's share: most of them were billed to the insurer
      head = `${n} in ${money(d.at_stake)} of charges`;
      sub = "Wrong charges change what you and your insurer owe. Don't pay yet: send the letter below and ask for a corrected bill.";
    } else {
      head = n + (d.at_stake ? `, up to ${money(d.at_stake)}` : "");
      sub = "Don't pay the disputed part yet. Send the letter below and ask for a corrected bill.";
    }
  } else if (checks.length) {
    head = `${checks.length} ${checks.length === 1 ? "thing" : "things"} to ask about before you pay`;
    sub = "Nothing is clearly wrong, but these are worth a phone call or a letter.";
  } else {
    head = "The math on this bill checks out.";
    sub = "Every line we could read adds up. You can still ask for financial assistance or a payment plan.";
  }
  if (bill.amount_due != null && bill.kind !== "eob") sub = `The bill asks for ${money(bill.amount_due)}. ` + sub;
  v.querySelector("h2").textContent = head;
  v.querySelector(".verdict-sub").textContent = sub;

  const fl = $("#findings");
  fl.replaceChildren();
  for (const f of d.findings) {
    const kind = { problem: "Likely error", check: "Ask about this", info: "Good to know" }[f.severity];
    const li = el("li", { class: `finding ${f.severity}` }, el("p", { class: "kind", text: kind }), el("h4", { text: f.title }), el("p", { text: f.detail }));
    if (f.evidence && f.evidence.length) li.append(el("p", { class: "evidence", text: f.evidence.join("\n") }));
    if (f.code === "total_mismatch" || f.code === "balance_math") {
      // measured on hospitals' own sample bills: these two checks depend on reading the columns right
      li.append(el("p", { class: "caveat", text: "This check depends on reading the bill's columns correctly. On hospitals' sample bills it misfired on 3 of 5 correct bills. Compare the lines below with your paper bill before you dispute it." }));
    }
    fl.append(li);
  }

  // the bill as read, with marked rows
  const notes = new Map();
  for (const f of d.findings) for (const r of f.rows || []) if (!notes.has(r)) notes.set(r, f.title);
  const sheet = $("#audit");
  sheet.replaceChildren();
  let lines = 0;
  for (const s of bill.sections) {
    if (s.title) sheet.append(el("div", { class: "sec-title", text: s.title }));
    for (const it of s.items) {
      lines++;
      const row = el("div", { class: "arow" + (it.kind === "credit" ? " credit" : "") + (notes.has(it.row) ? " flag" : "") },
        el("span", { text: usDate(it.date) }),
        el("span", { text: (it.desc || "(no description)") + (it.units > 1 ? ` (x${it.units})` : "") }),
        el("span", { class: "amt", text: it.kind === "credit" ? money(-it.cents) : money(it.cents) }));
      if (notes.has(it.row)) row.append(el("span", { class: "note", text: notes.get(it.row) }));
      sheet.append(row);
    }
    const chg = s.items.filter((i) => i.kind === "charge").reduce((a, i) => a + i.cents, 0);
    if (s.printed_charges != null) {
      const off = Math.abs(chg - s.printed_charges) > 1;
      sheet.append(el("div", { class: "sum" + (off ? " off" : "") }, el("span", { text: off ? `Charges add up to ${money(chg)}; the bill's total says` : "Charges match the bill's total" }), el("span", { class: "amt", text: money(s.printed_charges) })));
    }
  }
  $("#audit-sub").textContent = lines
    ? `${lines} lines read (${d.source === "ocr" ? "from the picture" : d.source === "pdf-text" ? "from the PDF's text" : "from the pasted text"}). Highlighted lines are the ones to ask about.`
    : "No line items were found on this bill.";

  // rights
  const rl = $("#rights-list");
  rl.replaceChildren();
  $("#rights").hidden = !d.rights.length;
  for (const r of d.rights) {
    const box = el("div", { class: "right" + (/^nsa_(emergency|nonemergency|air)|ppdr_eligible|waiver_invalid/.test(r.code) ? " yes" : "") }, el("h4", { text: r.title }), el("p", { text: r.detail }));
    if (r.deadline) box.append(el("p", { class: "deadline", text: r.deadline }));
    if (r.steps.length) {
      const ol = el("ol");
      r.steps.forEach((s) => ol.append(el("li", { text: s })));
      box.append(ol);
    }
    if (r.sources.length) box.append(el("p", { class: "src", text: "Sources: " + r.sources.join("; ") }));
    rl.append(box);
  }

  // financial assistance
  const aid = $("#aid-body");
  aid.replaceChildren();
  $("#aid").hidden = !d.assistance;
  if (d.assistance) {
    const ul = el("ul");
    d.assistance.rules.forEach((x) => ul.append(el("li", { text: x })));
    aid.append(el("p", { text: d.assistance.text }), el("p", { text: "If the hospital is a nonprofit, federal rules help you:" }), ul, el("p", { class: "src", text: "Sources: " + d.assistance.sources.join("; ") }));
  }

  // letters
  const lt = $("#letters");
  lt.replaceChildren();
  d.letters.forEach((l, i) => {
    const pre = el("pre", { text: l.body });
    const copy = el("button", { type: "button", text: "Copy" });
    copy.addEventListener("click", async () => {
      try { await navigator.clipboard.writeText(l.body); copy.textContent = "Copied"; } catch { copy.textContent = "Select the text to copy"; }
    });
    const save = el("button", { type: "button", text: "Download" });
    save.addEventListener("click", () => {
      const a = el("a", { href: URL.createObjectURL(new Blob([l.body], { type: "text/plain" })), download: `itemize-${l.kind}.txt` });
      a.click();
      setTimeout(() => URL.revokeObjectURL(a.href), 1000);
    });
    const det = el("details", { class: "letter" }, el("summary", { text: l.title }), pre, el("div", { class: "actions" }, copy, save));
    if (i === 0) det.open = true;
    lt.append(det);
  });

  $("#read").textContent = d.read.join("\n");
  $("#results").hidden = false;
  $("#results").scrollIntoView({ behavior: "smooth", block: "start" });
}
