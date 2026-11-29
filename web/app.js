// Client-side script for the demo portal (Unit 5: client-side scripting).
// Talks to the three organisations' REST APIs with fetch() and JSON.
"use strict";

const API = { gov: "/gov/api/v1", eptc: "/eptc/api/v1", ers: "/ers/api/v1" };
const sessions = {}; // section id -> {token, user, org}
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = (v) => String(v ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const money = (n) => "E" + Number(n || 0).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const chip = (s) => `<span class="chip ${esc(s)}">${esc(String(s).replaceAll("_", " "))}</span>`;
const today = () => new Date(Date.now() + 2 * 3600e3).toISOString().slice(0, 10); // Eswatini time

function toast(msg, ms = 3500) {
  const t = document.createElement("div");
  t.className = "toast"; t.textContent = msg; document.body.appendChild(t);
  setTimeout(() => t.remove(), ms);
}

async function call(org, path, { method = "GET", body, section, headers = {}, raw = false } = {}) {
  const h = { ...headers };
  const s = section && sessions[section];
  if (s) h.Authorization = "Bearer " + s.token;
  if (body !== undefined && !raw) h["Content-Type"] = "application/json";
  const r = await fetch(API[org] + path, { method, headers: h, body: body === undefined ? undefined : raw ? body : JSON.stringify(body) });
  const ct = r.headers.get("content-type") || "";
  const data = ct.includes("json") ? await r.json() : await r.text();
  if (!r.ok) {
    let d = data && data.detail !== undefined ? data.detail : data;
    if (Array.isArray(d)) d = d.map((e) => `${e.loc?.slice(-1)[0]}: ${e.msg}`).join("; ");
    const err = new Error(typeof d === "string" ? d : JSON.stringify(d));
    err.status = r.status; throw err;
  }
  return data;
}

function showErr(el, e) { el.innerHTML = `<div class="result err"><b>${e.status || ""} </b>${esc(e.message)}</div>`; }

function setFlow(done, active) {
  $$("#flow div").forEach((d) => {
    const n = +d.dataset.step;
    d.className = n <= done ? "done" : n === active ? "active" : "";
  });
}
function flowFor(status) {
  return { PENDING_PAYMENT: [2, 3], PAID: [3, 4], PAYMENT_VERIFIED: [4, 5], APPROVED: [5, 6], COMPLETED: [5, 6], REJECTED: [5, 6] }[status] || [0, 1];
}

// ------------------------------------------------------------- tabs
$$(".tabs button").forEach((b) => b.addEventListener("click", () => {
  $$(".tabs button").forEach((x) => x.classList.toggle("on", x === b));
  $$(".tab").forEach((t) => t.classList.toggle("on", t.id === b.dataset.tab));
  onTab(b.dataset.tab);
}));

function onTab(id) {
  if (id === "system") loadHealth();
  if (id === "ers") setSoap();
  if (sessions[id]) refreshSection(id);
}

// ------------------------------------------------------------- logins
$$(".login").forEach((box) => {
  const section = box.closest(".tab").id;
  const users = box.dataset.users.split(",");
  box.innerHTML = `<span class="who">Sign in<small>Demo account</small></span>
    <select>${users.map((u) => `<option>${u}</option>`).join("")}</select>
    <input type="password" value="Demo@2026" aria-label="password"><button class="primary">Sign in</button>`;
  const render = () => {
    const s = sessions[section];
    $$(".needs-login", box.parentElement).forEach((n) => n.classList.toggle("hidden", !s));
    if (s) {
      box.innerHTML = `<span class="who">${esc(s.user.display_name)}<small>${esc(s.user.role)} &middot; ${esc(s.org)}${s.user.branch ? " &middot; branch " + esc(s.user.branch) : ""}</small></span><button class="ghost">Sign out</button>`;
      $("button", box).onclick = () => { delete sessions[section]; location.hash = ""; location.reload(); };
      $$(".supervisor-only", box.parentElement).forEach((n) => n.classList.toggle("hidden", s.user.role !== "eptc_supervisor"));
      refreshSection(section);
    }
  };
  $("button", box).onclick = async () => {
    try {
      const d = await call(box.dataset.org, "/auth/login", { method: "POST", body: { username: $("select", box).value, password: $("input", box).value } });
      sessions[section] = { token: d.access_token, user: d.user, org: d.org };
      render();
    } catch (e) { toast(e.message); }
  };
  render();
});

function refreshSection(id) {
  ({ counter: loadTx, ers: () => { loadCollections(); loadSettlements(); }, ministry: loadRequests, treasury: () => {} }[id] || (() => {}))();
}

// ------------------------------------------------------------- citizen
let services = [];
async function loadServices() {
  services = await call("gov", "/services");
  const byMin = {};
  services.forEach((s) => (byMin[s.ministry] ||= []).push(s));
  $("#svc").innerHTML = Object.entries(byMin).map(([m, list]) =>
    `<optgroup label="${esc(m)}">${list.map((s) => `<option value="${s.code}">${esc(s.name)} — ${money(s.fee)}</option>`).join("")}</optgroup>`).join("");
  showFee();
}
function showFee() {
  const s = services.find((x) => x.code === $("#svc").value);
  if (s) $("#feeBox").innerHTML = `Fee set by <b>${esc(s.ministry)}</b>: <b>${money(s.fee)}</b> &middot; ERS revenue head: ${esc(s.revenue_head)}`;
}
$("#svc").addEventListener("change", showFee);

$("#applyForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const f = new FormData(ev.target);
  const body = Object.fromEntries(f.entries());
  body.service_code = $("#svc").value; body.quantity = +body.quantity || 1;
  try {
    const r = await call("gov", "/service-requests", { method: "POST", body });
    setFlow(2, 3);
    $("#applyOut").innerHTML = `<div class="result ok">Your payment reference
      <div class="bigref">${esc(r.reference)}</div>
      <b>${esc(r.service)}</b> &middot; ${money(r.amount)} &middot; ${chip(r.status)}<br>
      <small>${esc(r.instructions)} Valid until ${esc(r.expires_at.slice(0, 10))}.</small>
      <div class="actions" style="margin-top:8px"><button type="button" onclick="navigator.clipboard.writeText('${esc(r.reference)}');toast('Reference copied')">Copy reference</button>
      <button type="button" onclick="document.getElementById('payRef').value='${esc(r.reference)}';document.querySelector('[data-tab=counter]').click()">Go to EPTC counter &rarr;</button></div></div>`;
    $("#trackRef").value = r.reference;
  } catch (e) { showErr($("#applyOut"), e); }
});

$("#trackForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    const r = await call("gov", `/service-requests/${encodeURIComponent($("#trackRef").value.trim())}/track`);
    const [d, a] = flowFor(r.status); setFlow(r.reconciled ? Math.max(d, 4) : d, r.reconciled && d >= 5 ? 7 : a);
    if (r.reconciled && ["APPROVED", "COMPLETED"].includes(r.status)) setFlow(6, 0);
    $("#trackOut").innerHTML = `<div class="result"><b>${esc(r.reference)}</b> ${chip(r.status)} ${r.reconciled ? chip("RECONCILED") : ""}
      <table><tr><th>Service</th><td>${esc(r.service)}</td></tr><tr><th>Payer</th><td>${esc(r.payer)}</td></tr>
      <tr><th>Amount</th><td>${money(r.amount)}</td></tr><tr><th>Receipt</th><td>${esc(r.receipt_no || "—")}</td></tr>
      <tr><th>Paid</th><td>${esc(r.paid_at || "—")}</td></tr><tr><th>Verified by ERS</th><td>${esc(r.verified_at || "—")}</td></tr>
      <tr><th>Processed by ministry</th><td>${esc(r.processed_at || "—")}</td></tr></table></div>`;
  } catch (e) { showErr($("#trackOut"), e); }
});

$("#verifyForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    const r = await call("eptc", `/receipts/${encodeURIComponent($("#verifyNo").value.trim())}/verify`);
    $("#verifyOut").innerHTML = `<div class="result ok">Genuine EPTC receipt for <b>${esc(r.reference)}</b>, ${money(r.amount)}, paid ${esc(r.paid_at)} ${chip(r.settlement_status)}</div>`;
  } catch (e) { showErr($("#verifyOut"), e); }
});

// ------------------------------------------------------------- EPTC counter
let current = null;
$("#lookupForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  $("#payOut").innerHTML = ""; $("#payForm").classList.add("hidden");
  try {
    current = await call("eptc", `/references/${encodeURIComponent($("#payRef").value.trim())}`, { section: "counter" });
    const c = current;
    $("#lookupOut").innerHTML = `<div class="result ${c.payable ? "" : "err"}"><b>${esc(c.reference)}</b> ${chip(c.status)}<br>
      ${esc(c.service_name)} &middot; ${esc(c.ministry)}<br>Payer: <b>${esc(c.payer_name)}</b><br>Amount due: <b style="font-size:20px">${money(c.amount)}</b>
      ${c.payable ? "" : `<br><b>Cannot pay: ${esc(c.reason)}</b>`}</div>`;
    if (c.payable) { $("#payForm").classList.remove("hidden"); $("[name=tendered]").value = c.amount; setFlow(2, 3); }
  } catch (e) { showErr($("#lookupOut"), e); }
});
$$("[name=method]").forEach((r) => r.addEventListener("change", () => {
  $$(".m").forEach((m) => m.classList.toggle("hidden", !m.classList.contains("m-" + r.value)));
}));
$("#payForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const btn = $("#payBtn"); btn.disabled = true;
  const f = Object.fromEntries(new FormData(ev.target).entries());
  const body = { reference: current.reference, method: f.method, amount: current.amount };
  if (f.method === "CASH") body.tendered = +f.tendered || current.amount;
  if (f.method === "CARD") body.card_last4 = f.card_last4;
  if (f.method === "MOMO") body.momo_number = f.momo_number;
  try {
    const r = await call("eptc", "/payments", { method: "POST", body, section: "counter", headers: { "Idempotency-Key": crypto.randomUUID() } });
    $("#receipt").textContent = r.receipt_text;
    const del = r.deliveries.map((d) => `${d.target}: ${chip(d.status)}`).join(" &nbsp; ");
    $("#payOut").innerHTML = `<div class="result ok">Payment recorded. Receipt <b>${esc(r.receipt_no)}</b>${r.change_given ? ` &middot; give change ${money(r.change_given)}` : ""}<br>
      Payment notice published to: ${del}</div>`;
    $("#payForm").classList.add("hidden"); setFlow(4, 5);
    $("#trackRef").value = r.reference; $("#verifyNo").value = r.receipt_no;
    loadTx();
  } catch (e) { showErr($("#payOut"), e); }
  btn.disabled = false;
});
$("#printBtn").onclick = () => window.print();
$("#txRefresh").onclick = () => loadTx();
async function loadTx() {
  if (!sessions.counter) return;
  try {
    const d = await call("eptc", "/transactions", { section: "counter" });
    $("#txOut").innerHTML = `<p class="muted">${d.count} payments &middot; ${money(d.total)} on ${esc(d.business_date)}</p>` + (d.transactions.length ? `<div class="tablewrap"><table>
      <tr><th>Receipt</th><th>Reference</th><th>Service</th><th>Method</th><th class="num">Amount</th><th>Cashier</th><th>Settlement</th></tr>
      ${d.transactions.map((t) => `<tr><td>${esc(t.receipt_no)}</td><td>${esc(t.reference)}</td><td>${esc(t.service_name)}</td><td>${esc(t.method)}</td><td class="num">${money(t.amount)}</td><td>${esc(t.cashier)}</td><td>${chip(t.settlement_status)}</td></tr>`).join("")}</table></div>` : "");
  } catch (e) { showErr($("#txOut"), e); }
}
$("#setDate").value = today();
$("#setLoad").onclick = async () => {
  try {
    const r = await fetch(`/eptc/api/v1/settlements/${$("#setDate").value}.xml`, { headers: { Authorization: "Bearer " + sessions.counter.token } });
    if (!r.ok) throw Object.assign(new Error((await r.json()).detail), { status: r.status });
    $("#setXml").value = await r.text();
  } catch (e) { showErr($("#setOut"), e); }
};
$("#setSend").onclick = async () => {
  try {
    if (!$("#setXml").value.trim()) await $("#setLoad").onclick();
    const r = await call("eptc", `/settlements/${$("#setDate").value}/submit`, { method: "POST", body: { xml: $("#setXml").value }, section: "counter" });
    $("#setOut").innerHTML = `<div class="result ${r.status === "MATCHED" ? "ok" : "err"}">ERS result: ${chip(r.status)} &middot; ${r.reconciled} reconciled of ${r.count} &middot; declared ${money(r.declared_total)}
      ${r.discrepancies.length ? `<ul>${r.discrepancies.map((d) => `<li><b>${esc(d.rule)}</b> ${esc(d.reference)}: ${esc(d.issue)}</li>`).join("")}</ul>` : ""}</div>`;
    if (r.status === "MATCHED") setFlow(6, 0);
    loadTx();
  } catch (e) { showErr($("#setOut"), e); }
};

// ------------------------------------------------------------- ERS
$("#colRefresh").onclick = () => loadCollections();
$("#colStatus").onchange = () => loadCollections();
async function loadCollections() {
  if (!sessions.ers) return;
  try {
    const st = $("#colStatus").value;
    const rows = await call("ers", "/collections" + (st ? "?status=" + st : ""), { section: "ers" });
    $("#colOut").innerHTML = rows.length ? `<div class="tablewrap"><table><tr><th>Reference</th><th>Receipt</th><th>Branch</th><th>Revenue head</th><th class="num">Amount</th><th>Status</th><th>Checks</th><th></th></tr>
      ${rows.map((c) => `<tr><td>${esc(c.reference)}</td><td>${esc(c.receipt_no)}</td><td>${esc(c.branch)}</td><td>${esc(c.revenue_head || "—")}</td><td class="num">${money(c.amount)}</td>
        <td>${chip(c.status)}${c.reason ? `<br><small>${esc(c.reason)}</small>` : ""}</td>
        <td><ul class="checks">${c.checks.map((k) => `<li class="${k.passed ? "" : "f"}" title="${esc(k.note)}">${esc(k.rule)}</li>`).join("")}</ul></td>
        <td>${c.status === "EXCEPTION" ? `<button class="sm" onclick="reverify('${esc(c.reference)}')">Re-verify</button>` : ""}</td></tr>`).join("")}</table></div>` : `<p class="muted">No collections yet.</p>`;
  } catch (e) { showErr($("#colOut"), e); }
}
window.reverify = async (ref) => {
  try { const r = await call("ers", `/collections/${ref}/reverify`, { method: "POST", section: "ers" }); toast("Result: " + r.status + (r.reason ? " — " + r.reason : "")); loadCollections(); }
  catch (e) { toast(e.message); }
};
async function loadSettlements() {
  try {
    const rows = await call("ers", "/settlements", { section: "ers" });
    $("#setList").innerHTML = rows.length ? `<table><tr><th>#</th><th>Business date</th><th>Received</th><th class="num">Declared</th><th class="num">Matched</th><th>Status</th><th>Discrepancies</th></tr>
      ${rows.map((s) => `<tr><td>${s.id}</td><td>${esc(s.business_date)}</td><td>${esc(s.received_at)}</td><td class="num">${s.declared_count} / ${money(s.declared_total)}</td><td class="num">${s.matched}</td><td>${chip(s.status)}</td>
      <td>${s.discrepancies.map((d) => `<div><b>${esc(d.rule)}</b> ${esc(d.reference)}: ${esc(d.issue)}</div>`).join("") || "—"}</td></tr>`).join("")}</table>` : `<p class="muted">No settlement files received yet. EPTC's supervisor sends one at end of day.</p>`;
  } catch (e) { showErr($("#setList"), e); }
}
const SOAP = {
  status: (ref) => `<?xml version="1.0" encoding="UTF-8"?>
<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/" xmlns:rcs="urn:eswatini:ers:revenue:1.0">
  <soap:Header><rcs:ApiKey>gov-demo-key</rcs:ApiKey></soap:Header>
  <soap:Body>
    <rcs:GetPaymentStatus><rcs:Reference>${ref || "GOV-26-XXXXXX-0"}</rcs:Reference></rcs:GetPaymentStatus>
  </soap:Body>
</soap:Envelope>`,
  summary: () => `<?xml version="1.0" encoding="UTF-8"?>
<soap:Envelope xmlns:soap="http://schemas.xmlsoap.org/soap/envelope/" xmlns:rcs="urn:eswatini:ers:revenue:1.0">
  <soap:Header><rcs:ApiKey>gov-demo-key</rcs:ApiKey></soap:Header>
  <soap:Body>
    <rcs:GetRevenueSummary><rcs:FromDate>${today()}</rcs:FromDate><rcs:ToDate>${today()}</rcs:ToDate></rcs:GetRevenueSummary>
  </soap:Body>
</soap:Envelope>`,
};
const setSoap = () => { $("#soapReq").value = SOAP[$("#soapOp").value]($("#trackRef").value); };
$("#soapOp").onchange = setSoap; setSoap();
$("#soapSend").onclick = async () => {
  const r = await fetch("/ers/soap", { method: "POST", headers: { "Content-Type": "text/xml; charset=utf-8", SOAPAction: "" }, body: $("#soapReq").value });
  $("#soapOut").textContent = `HTTP ${r.status}\n\n` + (await r.text());
};
$("#faultForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  try {
    const login = await call("ers", "/auth/login", { method: "POST", body: { username: "ers.admin", password: "Demo@2026" } });
    sessions._ersadmin = { token: login.access_token };
    const r = await call("ers", "/admin/inject-faulty-notice", { method: "POST", section: "_ersadmin", body: { reference: $("#faultRef").value.trim(), amount: +$("#faultAmt").value } });
    $("#faultOut").innerHTML = `<div class="result ${r.status === "EXCEPTION" ? "err" : "ok"}">ERS decision: ${chip(r.status)} ${esc(r.reason || "")}
      <ul class="checks">${r.checks.map((k) => `<li class="${k.passed ? "" : "f"}">${esc(k.rule)} — ${esc(k.note)}</li>`).join("")}</ul></div>`;
    loadCollections();
  } catch (e) { showErr($("#faultOut"), e); }
});

// ------------------------------------------------------------- Ministry
$("#reqRefresh").onclick = () => loadRequests();
$("#reqStatus").onchange = () => loadRequests();
async function loadRequests() {
  if (!sessions.ministry) return;
  try {
    const st = $("#reqStatus").value;
    const rows = await call("gov", "/service-requests" + (st ? "?status=" + st : ""), { section: "ministry" });
    $("#reqOut").innerHTML = rows.length ? `<div class="tablewrap"><table><tr><th>Reference</th><th>Service</th><th>Applicant</th><th class="num">Fee</th><th>Status</th><th>Receipt</th><th>Reconciled</th><th>Action</th></tr>
      ${rows.map((r) => `<tr><td>${esc(r.reference)}</td><td>${esc(r.service_name)}</td><td>${esc(r.payer_name)}<br><small>${esc(r.payer_id_number)}</small></td><td class="num">${money(r.amount)}</td>
       <td>${chip(r.status)}${r.decision_note ? `<br><small>${esc(r.decision_note)}</small>` : ""}</td><td>${esc(r.receipt_no || "—")}</td><td>${r.reconciled_at ? chip("RECONCILED") : "—"}</td>
       <td class="actions">${r.status === "PAYMENT_VERIFIED" ? `<button class="ok" onclick="decide('${r.reference}','approve')">Approve</button><button class="bad" onclick="decide('${r.reference}','reject')">Reject</button>` : ""}
       ${r.status === "APPROVED" ? `<button onclick="decide('${r.reference}','complete')">Mark delivered</button>` : ""}
       ${r.status === "PENDING_PAYMENT" ? `<button class="bad" onclick="decide('${r.reference}','cancel')">Cancel</button>` : ""}</td></tr>`).join("")}</table></div>` : `<p class="muted">No applications with this status.</p>`;
    const d = await call("gov", "/dashboard", { section: "ministry" });
    $("#govDash").innerHTML = `<table>${d.by_status.map((s) => `<tr><td>${chip(s.status)}</td><td class="num">${s.n}</td><td class="num">${money(s.total)}</td></tr>`).join("")}</table>`;
    $("#smsOut").innerHTML = d.recent_sms.map((m) => `<div style="margin-bottom:8px"><small class="muted">${esc(m.sent_at)} &rarr; ${esc(m.phone)}</small><br>${esc(m.message)}</div>`).join("") || `<p class="muted">None yet.</p>`;
  } catch (e) { showErr($("#reqOut"), e); }
}
window.decide = async (ref, action) => {
  let body = {};
  if (action === "approve" || action === "reject") {
    const note = prompt(action === "reject" ? "Reason for rejecting:" : "Note (optional):", action === "approve" ? "Documents checked" : "");
    if (note === null) return;
    body = { note };
  }
  try { await call("gov", `/service-requests/${ref}/${action}`, { method: "POST", body, section: "ministry" }); toast(`${ref}: ${action} done`); if (action === "approve") setFlow(5, 6); loadRequests(); }
  catch (e) { toast(e.message); }
};

// ------------------------------------------------------------- Treasury
$("#repFrom").value = today(); $("#repTo").value = today();
$("#repRun").onclick = async () => {
  try {
    const r = await call("ers", `/reports/revenue?from=${$("#repFrom").value}&to=${$("#repTo").value}`, { section: "treasury" });
    const bars = (rows, key) => {
      const max = Math.max(1, ...rows.map((x) => x.total));
      return `<div class="bars">${rows.map((x) => `<div><span>${esc(x[key] || "Unclassified")}</span><span class="bar" style="width:${(x.total / max) * 100}%"></span><span class="num">${money(x.total)} (${x.n})</span></div>`).join("") || "<p class='muted'>No revenue in this period.</p>"}</div>`;
    };
    $("#repOut").innerHTML = `<div class="kpis"><div><small>Collected</small><b>${money(r.total_collected)}</b></div><div><small>Reconciled</small><b>${money(r.total_reconciled)}</b></div>
      <div><small>Transactions</small><b>${r.transactions}</b></div><div><small>Exceptions</small><b>${r.exceptions}</b></div></div>
      <h2>By revenue head</h2>${bars(r.by_revenue_head, "revenue_head")}<h2 class="mt">By ministry</h2>${bars(r.by_ministry, "ministry")}
      <div class="grid2 mt"><div><h2>By post office</h2>${bars(r.by_branch, "branch")}</div><div><h2>By payment method</h2>${bars(r.by_method, "method")}</div></div>`;
  } catch (e) { showErr($("#repOut"), e); }
};

// ------------------------------------------------------------- System
async function loadHealth() {
  try {
    const h = await (await fetch("/health")).json();
    $("#healthOut").innerHTML = `<p>${chip(h.status === "UP" ? "DELIVERED" : "FAILED")} Gateway ${esc(h.status)} &middot; v${esc(h.version)} &middot; inter-org mode: <b>${esc(h.peer_mode)}</b></p>
      <table><tr><th>Organisation</th><th>Prefix</th><th class="num">Messages waiting</th></tr>${Object.entries(h.organisations).map(([k, v]) => `<tr><td>${k}</td><td>${v.prefix}</td><td class="num">${v.outbox_pending}</td></tr>`).join("")}</table>`;
  } catch (e) { showErr($("#healthOut"), e); }
}
async function adminSession(org) {
  const user = { gov: "gov.admin", eptc: "eptc.admin", ers: "ers.admin" }[org];
  const d = await call(org, "/auth/login", { method: "POST", body: { username: user, password: "Demo@2026" } });
  sessions["_admin_" + org] = { token: d.access_token };
  return "_admin_" + org;
}
$("#auditLoad").onclick = async () => {
  const org = $("#auditOrg").value;
  try {
    const sec = await adminSession(org);
    const a = await call(org, "/audit?limit=40", { section: sec });
    const m = await call(org, "/messages", { section: sec });
    const v = a.verification;
    $("#auditOut").innerHTML = `<div class="result ${v.valid ? "ok" : "err"}">Hash chain ${v.valid ? "intact" : "BROKEN at entry " + v.broken_at_id} &middot; ${v.entries} entries</div>
      <h2 class="mt">Recent audit entries</h2><div class="tablewrap"><table><tr><th>Time</th><th>Actor</th><th>Action</th><th>Subject</th></tr>
      ${a.entries.map((e) => `<tr><td>${esc(e.at)}</td><td>${esc(e.actor)}</td><td>${esc(e.action)}</td><td>${esc(e.subject)}</td></tr>`).join("")}</table></div>
      <h2 class="mt">Outbox (publish/subscribe + point-to-point)</h2><div class="tablewrap"><table><tr><th>#</th><th>Kind</th><th>Channel</th><th>To</th><th>Status</th><th>Tries</th></tr>
      ${m.recent.map((x) => `<tr><td>${x.id}</td><td>${x.kind}</td><td>${esc(x.channel)}</td><td>${esc(x.target)}</td><td>${chip(x.status)}${x.last_error ? `<br><small>${esc(x.last_error)}</small>` : ""}</td><td>${x.attempts}</td></tr>`).join("")}</table></div>`;
  } catch (e) { showErr($("#auditOut"), e); }
};
$("#retryBtn").onclick = async () => {
  const org = $("#auditOrg").value;
  try { const sec = await adminSession(org); const r = await call(org, "/messages/retry", { method: "POST", section: sec }); toast(`Retried ${r.retried} pending message(s)`); }
  catch (e) { toast(e.message); }
};

loadServices().catch((e) => toast("Could not load services: " + e.message));
