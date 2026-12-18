/* GateCheck dashboard - dependency-free so the demo never breaks on conference Wi-Fi. */
(() => {
  "use strict";
  const $ = (sel, el = document) => el.querySelector(sel);
  const $$ = (sel, el = document) => [...el.querySelectorAll(sel)];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const SEV = ["critical", "high", "medium", "low", "info"];
  const SEV_COLOR = { critical: "var(--crit)", high: "var(--high)", medium: "var(--med)", low: "var(--low)", info: "var(--muted)" };
  const VSTATUS = {
    confirmed: ["Exploit confirmed", "confirmed"], not_reproduced: ["Not reproduced", "refuted"],
    inconclusive: ["Inconclusive", ""], skipped: ["Skipped", ""], error: ["Error", ""],
  };
  const SENS = { pii: "Personal data", financial: "Financial data", admin_action: "Admin action", secrets: "Secrets", internal: "Internal", low: "Low sensitivity" };
  const state = { report: null, settings: null, filter: { sev: "all", status: "all", q: "" }, riskyOnly: false };

  // ------------------------------------------------------------ utilities
  const api = async (url, opts = {}) => {
    const res = await fetch(url, { headers: { "Content-Type": "application/json" }, ...opts });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail || `HTTP ${res.status}`);
    return body;
  };
  let toastTimer;
  const toast = (msg) => {
    const t = $("#toast"); t.textContent = msg; t.classList.add("show");
    clearTimeout(toastTimer); toastTimer = setTimeout(() => t.classList.remove("show"), 3200);
  };
  const busy = async (btn, label, fn) => {
    const old = btn.innerHTML; btn.disabled = true; btn.innerHTML = `<span class="spin">⟳</span> ${label}`;
    try { return await fn(); } catch (e) { toast(`⚠ ${e.message}`); } finally { btn.disabled = false; btn.innerHTML = old; }
  };
  const store = { get(k) { try { return localStorage.getItem(k); } catch { return null; } }, set(k, v) { try { localStorage.setItem(k, v); } catch { /* ignore */ } } };
  const method = (m) => `<span class="method ${esc(m)}">${esc(m)}</span>`;
  const sev = (s) => `<span class="sev ${esc(s)}">${esc(s)}</span>`;
  const findings = () => state.report.findings;
  const openFindings = () => findings().filter((f) => f.status === "open");
  const vstatus = (f) => (f.verification || {}).status;
  const vbadge = (f) => {
    const s = vstatus(f); if (!s) return `<span class="badge">Not verified</span>`;
    const [label, cls] = VSTATUS[s] || [s, ""]; return `<span class="badge ${cls}">${s === "confirmed" ? "✓ " : ""}${esc(label)}</span>`;
  };

  // ------------------------------------------------------------ chrome
  const renderChrome = () => {
    const r = state.report, st = r.stats;
    $("#project").textContent = r.project;
    const when = new Date(r.scanned_at).toLocaleString();
    $("#scan-meta").innerHTML = `${st.routes} routes · ${esc(st.frameworks.join(", "))} · scanned ${esc(when)} in ${r.duration_ms} ms`;
    $("#nav-count").textContent = st.open_findings || "";
  };

  // ------------------------------------------------------------ overview
  const viewOverview = () => {
    const st = state.report.stats, open = openFindings();
    const confirmed = open.filter((f) => vstatus(f) === "confirmed");
    const guarded = state.report.routes.filter((r) => !r.public);
    const pct = (n, d) => (d ? Math.round((n / d) * 100) : 0);
    const idRoutes = guarded.filter((r) => r.id_params.length);
    const sevTotal = SEV.reduce((a, s) => a + st.by_severity[s], 0) || 1;
    const top = [...open].sort((a, b) => (vstatus(b) === "confirmed") - (vstatus(a) === "confirmed") || SEV.indexOf(a.severity) - SEV.indexOf(b.severity)).slice(0, 5);
    const owasp = {};
    open.forEach((f) => { owasp[f.owasp] = (owasp[f.owasp] || 0) + 1; });

    const banner = open.length
      ? `<div class="banner"><div style="font-size:34px">🛡️</div><div><div class="big">${open.length} access-control gap${open.length > 1 ? "s" : ""} found${confirmed.length ? `, ${confirmed.length} proven exploitable` : ""}</div>
         <div class="lede" style="margin:0">${confirmed.length ? "Verified by replaying real requests as different users against the test environment." : "Run <b>Verify all</b> to prove which ones are exploitable."}</div></div></div>`
      : `<div class="banner ok"><div style="font-size:34px">✅</div><div class="big">No open access-control gaps across ${st.routes} routes.</div></div>`;

    return `
      <h1>Overview</h1><p class="lede">Every API route, who can call it, and which gaps are real.</p>
      ${banner}
      <div class="grid kpis">
        <div class="card kpi"><div class="label">Routes discovered</div><div class="value">${st.routes}</div><div class="hint">${st.public} public by design</div></div>
        <div class="card kpi danger"><div class="label">Open findings</div><div class="value">${st.open_findings}</div><div class="hint">${st.new_findings} new · ${st.suppressed} suppressed</div></div>
        <div class="card kpi danger"><div class="label">Proven exploitable</div><div class="value">${st.confirmed || 0}</div><div class="hint">${st.not_reproduced || 0} not reproduced</div></div>
        <div class="card kpi"><div class="label">Routes requiring sign-in</div><div class="value">${pct(guarded.filter((r) => r.authenticated).length, guarded.length)}%</div><div class="hint">of non-public routes</div></div>
      </div>
      <div class="grid two" style="margin-top:16px">
        <div class="card"><h2>Top risks</h2>
          ${top.length ? top.map((f) => `<button class="risk" data-open="${f.id}">${sev(f.severity)}<div style="flex:1;min-width:0">
            <div class="t">${esc(f.title)}</div><div class="endpoint">${method(f.route.method)} ${esc(f.route.path)}</div>
            <div class="s">${esc((f.ai && f.ai.abuse_scenario) || f.message)}</div><div style="margin-top:6px">${vbadge(f)}</div></div></button>`).join("") : `<div class="empty">Nothing to fix 🎉</div>`}
        </div>
        <div class="card"><h2>Severity</h2>
          <div class="stack">${SEV.map((s) => st.by_severity[s] ? `<span style="width:${(st.by_severity[s] / sevTotal) * 100}%;background:${SEV_COLOR[s]}" title="${s}: ${st.by_severity[s]}"></span>` : "").join("")}</div>
          <div class="legend">${SEV.filter((s) => st.by_severity[s]).map((s) => `<span><i style="background:${SEV_COLOR[s]}"></i>${st.by_severity[s]} ${s}</span>`).join("")}</div>
          <h3>Protection coverage</h3>
          ${[["Sign-in required", guarded.filter((r) => r.authenticated).length, guarded.length],
             ["Ownership checked (routes with IDs)", idRoutes.filter((r) => r.ownership || r.roles.length).length, idRoutes.length],
             ["Role / permission checks", guarded.filter((r) => r.roles.length).length, guarded.length]].map(([l, n, d]) =>
            `<div class="meter"><div class="row"><span>${l}</span><b>${n}/${d}</b></div><div class="track"><div class="fill" style="width:${pct(n, d)}%"></div></div></div>`).join("")}
          <h3>OWASP API Top 10 (2023)</h3>
          ${Object.entries(owasp).map(([k, v]) => `<div class="meter"><div class="row"><span>${esc(k)}</span><b>${v}</b></div></div>`).join("") || `<div class="refs">No open findings.</div>`}
        </div>
      </div>`;
  };

  // ------------------------------------------------------------ matrix
  const cellFor = (route, kind) => {
    const fs = findings().filter((f) => f.route.key === route.key);
    const relevant = { anon: ["GC001", "GC005", "GC006"], other: ["GC003", "GC004"], role: ["GC002"] }[kind];
    const hit = fs.find((f) => relevant.includes(f.rule_id) || (kind === "other" && f.rule_id === "GC001" && route.id_params.length));
    if (kind === "anon" && route.public) return `<span class="cell public">Public by design</span>`;
    if (hit && hit.status === "suppressed") return `<span class="cell public" title="${esc(hit.suppression_reason)}">Public (reviewed)</span>`;
    if (hit) {
      const s = vstatus(hit);
      if (s === "confirmed") return `<span class="cell proven" data-open="${hit.id}">✓ Proven access</span>`;
      if (s === "not_reproduced") return `<span class="cell refuted" data-open="${hit.id}">Blocked in test</span>`;
      return `<span class="cell open" data-open="${hit.id}">Can access</span>`;
    }
    if (kind === "other" && !route.id_params.length) return `<span class="cell na">n/a</span>`;
    if (kind === "role" && !route.roles.length) return `<span class="cell na">n/a</span>`;
    return `<span class="cell blocked">Blocked</span>`;
  };
  const viewMatrix = () => {
    const rows = state.report.routes.filter((r) => !state.riskyOnly || findings().some((f) => f.route.key === r.key && f.status === "open"));
    return `
      <h1>Access matrix</h1>
      <p class="lede">Who can reach each endpoint? Red cells are gaps; solid red means GateCheck <b>proved</b> it with a live request.</p>
      <div class="chips"><button class="chip" id="risky" aria-pressed="${state.riskyOnly}">Only routes with findings</button>
        <span class="legend"><span><i style="background:var(--crit)"></i>Proven</span><span><i style="background:var(--crit-bg);border:1px solid var(--crit)"></i>Static finding</span>
        <span><i style="background:var(--ok-bg);border:1px solid var(--ok)"></i>Blocked</span><span><i style="background:var(--low-bg)"></i>Public</span></span></div>
      <div class="card table-wrap"><table class="matrix">
        <thead><tr><th>Endpoint</th><th>Anonymous visitor</th><th>Another customer's record</th><th>Customer → admin action</th><th>Detected protection</th></tr></thead>
        <tbody>${rows.map((r) => `<tr>
          <td><div class="endpoint">${method(r.method)} ${esc(r.path)}</div><div class="loc">${esc(r.file)}:${r.line}</div></td>
          <td>${cellFor(r, "anon")}</td><td>${cellFor(r, "other")}</td><td>${cellFor(r, "role")}</td>
          <td style="text-align:left">${[...r.auth.map((a) => `<span class="badge">🔑 ${esc(a)}</span>`), ...r.roles.map((a) => `<span class="badge">👑 ${esc(a)}</span>`),
            r.ownership ? `<span class="badge" title="${esc(r.ownership_evidence)}">👤 owner check</span>` : ""].join(" ") || `<span class="badge">none</span>`}</td></tr>`).join("")}
        </tbody></table></div>`;
  };

  // ------------------------------------------------------------ findings
  const viewFindings = () => {
    const { sev: fs, status, q } = state.filter;
    const list = findings().filter((f) =>
      (fs === "all" || f.severity === fs) &&
      (status === "all" ? f.status === "open" : status === "suppressed" ? f.status === "suppressed" : status === "new" ? f.is_new && f.status === "open" : vstatus(f) === status) &&
      (!q || `${f.title} ${f.route.key} ${f.route.file} ${f.rule_id}`.toLowerCase().includes(q.toLowerCase())));
    const chip = (group, val, label) => `<button class="chip" data-filter="${group}" data-val="${val}" aria-pressed="${state.filter[group] === val}">${label}</button>`;
    return `
      <h1>Findings</h1><p class="lede">Sorted by severity. Click a finding for the explanation, code, suggested fix and proof.</p>
      <div class="chips">${chip("sev", "all", "All severities")}${SEV.slice(0, 3).map((s) => chip("sev", s, s[0].toUpperCase() + s.slice(1))).join("")}</div>
      <div class="chips">${chip("status", "all", "Open")}${chip("status", "new", "New")}${chip("status", "confirmed", "Proven")}${chip("status", "not_reproduced", "Not reproduced")}${chip("status", "suppressed", "Suppressed")}
        <input class="search" id="q" type="search" placeholder="Search endpoint, file or rule…" value="${esc(q)}" aria-label="Search findings"></div>
      <div class="card table-wrap">${list.length ? `<table>
        <thead><tr><th>Severity</th><th>Issue</th><th>Endpoint</th><th>Location</th><th>Proof</th></tr></thead>
        <tbody>${list.map((f) => `<tr class="clickable ${f.status}" data-open="${f.id}" tabindex="0">
          <td>${sev(f.severity)}</td><td><b>${esc(f.title)}</b><div class="loc">${esc(f.rule_id)} · ${esc(f.owasp)}</div></td>
          <td><div class="endpoint">${method(f.route.method)} ${esc(f.route.path)}</div></td>
          <td class="loc">${esc(f.route.file)}:${f.route.line}</td>
          <td>${f.status === "suppressed" ? `<span class="badge" title="${esc(f.suppression_reason)}">Suppressed</span>` : vbadge(f)} ${f.is_new && f.status === "open" ? `<span class="badge new">New</span>` : ""}</td></tr>`).join("")}
        </tbody></table>` : `<div class="empty">No findings match these filters.</div>`}</div>`;
  };

  // ------------------------------------------------------------ settings
  const viewSettings = () => {
    const s = state.settings || {}, v = s.verify || {};
    return `
      <h1>Settings</h1><p class="lede">Read from <code>.gatecheck.yml</code>. Edit the file and press Rescan.</p>
      <div class="grid two">
        <div class="card"><h2>Scan</h2><dl class="kv">
          <dt>Code base</dt><dd class="mono">${esc(s.scan_path)}</dd>
          <dt>AI review</dt><dd>${s.ai_mode === "ai" ? `${s.ai_provider === "openai" ? "OpenAI GPT" : "Anthropic Claude"} (<code>${esc(s.ai_model)}</code>)` : "Built-in guidance (no code leaves this machine)"}</dd>
          <dt>AI providers</dt><dd>${Object.entries((s.ai_status || {}).providers || {}).map(([n, p]) => `${n === "openai" ? "OpenAI" : "Anthropic"}: key in <code>${esc(p.api_key_env)}</code> ${p.key_found ? "is set" : "is not set"}${p.sdk_installed ? "" : ", SDK not installed"}`).join("<br>")}<br><span class="refs">Choose with <code>ai.provider</code> in .gatecheck.yml, or <code>--ai claude</code> / <code>--ai openai</code></span></dd>
          <dt>Public routes</dt><dd>${(s.public_routes || []).map((p) => `<code>${esc(p)}</code>`).join("<br>")}</dd></dl></div>
        <div class="card"><h2>Exploit verification</h2><dl class="kv">
          <dt>Target</dt><dd class="mono">${esc(v.base_url)}</dd>
          <dt>Allowed hosts</dt><dd>${(v.allowed_hosts || []).map(esc).join(", ")}</dd>
          <dt>Allowed methods</dt><dd>${(v.allow_methods || []).map(esc).join(", ")}</dd>
          <dt>Test identities</dt><dd>${(v.identities || []).map(esc).join(", ")} (attacker: <b>${esc(v.attacker)}</b>, victim: <b>${esc(v.victim)}</b>)</dd></dl>
          <p class="refs">GateCheck refuses to send requests to any host outside the allow-list, so it cannot be pointed at production by accident.</p></div>
      </div>
      <div class="card" style="margin-top:16px"><h2>Use it in CI</h2>
<pre class="fix">gatecheck scan . --baseline .gatecheck/baseline.json --new-only \\
  --fail-on high --sarif gatecheck.sarif --markdown gatecheck-comment.md</pre></div>`;
  };

  // ------------------------------------------------------------ drawer
  const codeBlock = (src, start, hlLines) => `<pre class="code">${src.split("\n").map((l, i) =>
    `<span class="line ${hlLines.has(start + i) ? "hl" : ""}"><span class="ln">${start + i}</span>${esc(l)}</span>`).join("")}</pre>`;
  const evidenceCard = (e) => {
    const cls = e.status < 300 ? "s2" : e.status < 500 ? "s4" : "s5";
    const initials = { user_a: "A", user_b: "B", admin: "AD", anonymous: "?" }[e.identity] || e.identity.slice(0, 2).toUpperCase();
    return `<div class="evidence"><div class="who"><span class="avatar ${esc(e.identity)}">${esc(initials)}</span>
      <b>${esc(e.identity)}</b>${e.role ? `<span class="badge">${esc(e.role)}</span>` : ""}
      <span class="endpoint">${method(e.method)} ${esc(e.url)}</span><span class="status ${cls}">HTTP ${e.status}</span><span class="loc">${e.elapsed_ms} ms</span></div>
      <div class="excerpt mono">${esc(e.response_excerpt) || "<empty body>"}</div></div>`;
  };
  const proofSection = (f) => {
    const v = f.verification;
    const verdict = v ? `<div class="verdict ${esc(v.status)}">${v.status === "confirmed" ? "⚠ Exploit confirmed:" : v.status === "not_reproduced" ? "✓ Not reproduced:" : "•"} ${esc(v.summary)}</div>` : "";
    return `<div class="code-head"><h3>Proof</h3>${f.status === "open" ? `<button class="btn primary" id="verify-one" data-id="${f.id}">${v ? "↻ Re-run test" : "▶ Verify exploit"}</button>` : ""}</div>
      ${v ? verdict + (v.evidence || []).map(evidenceCard).join("") : `<div class="callout">Replays this request against the test environment as an anonymous visitor, another customer, or a non-admin, depending on the issue.</div>`}`;
  };
  const openDrawer = (id) => {
    const f = findings().find((x) => x.id === id); if (!f) return;
    const r = f.route, ai = f.ai || {};
    const hl = new Set(); hl.add(r.line);
    const lines = (r.source || "").split("\n");
    lines.forEach((l, i) => { if (/def |router\.|app\.|@/.test(l) && i < 4) hl.add(r.line + i); });
    $("#drawer-body").innerHTML = `
      <div class="drawer-head"><div>${sev(f.severity)} <span class="badge">${esc(f.rule_id)}</span> ${f.is_new ? `<span class="badge new">New</span>` : ""}
        <h2>${esc(f.title)}</h2><div class="endpoint">${method(r.method)} ${esc(r.path)}</div>
        <div class="loc" style="margin-top:4px">${esc(r.file)}:${r.line} · ${esc(r.framework)} · handler <code>${esc(r.handler)}</code></div></div>
        <button class="close" id="close" aria-label="Close details">×</button></div>
      ${f.status === "suppressed" ? `<div class="callout" style="margin-top:14px">Suppressed: ${esc(f.suppression_reason)}</div>` : ""}
      <h3>What's wrong</h3><div class="callout warn">${esc(f.message)}</div>
      <h3>Why it matters</h3>
      <div class="ai-meta">${ai.data_sensitivity ? `<span class="badge">🔒 ${esc(SENS[ai.data_sensitivity] || ai.data_sensitivity)}</span>` : ""}
        ${ai.verdict ? `<span class="badge">${esc(ai.verdict.replaceAll("_", " "))}</span>` : ""}${ai.confidence != null ? `<span class="badge">confidence ${ai.confidence}%</span>` : ""}
        <span class="badge">${ai.source && ai.source.includes(":") ? "✨ AI review (" + esc(ai.source.split(":").slice(1).join(":")) + ")" : "Built-in guidance"}</span></div>
      <p>${esc(ai.explanation || f.message)}</p>
      ${ai.abuse_scenario ? `<p><b>How it could be abused:</b> ${esc(ai.abuse_scenario)}</p>` : ""}
      ${ai.note ? `<p class="refs">${esc(ai.note)}</p>` : ""}
      ${proofSection(f)}
      <div class="code-head"><h3>Handler code</h3><span class="loc">${esc(r.file)}</span></div>
      ${codeBlock(r.source || "", r.line, hl)}
      <div class="code-head"><h3>Suggested fix</h3><button class="btn" id="copy-fix">Copy</button></div>
      <p>${esc(f.recommendation)}</p>
      ${ai.suggested_fix ? `<pre class="fix">${esc(ai.suggested_fix)}</pre>` : ""}
      <h3>False positive?</h3><div class="callout mono">${r.framework === "express" ? "//" : "#"} gatecheck: ignore[${esc(f.rule_id)}] &lt;reason reviewed by security&gt;</div>
      <h3>References</h3><div class="refs">${esc(f.owasp)}<br>${esc(f.cwe)}</div>`;
    $("#drawer").classList.add("open"); $("#drawer").setAttribute("aria-hidden", "false"); $("#scrim").hidden = false;
    $("#close").focus();
    $("#close").onclick = closeDrawer;
    $("#copy-fix").onclick = () => navigator.clipboard?.writeText(ai.suggested_fix || f.recommendation).then(() => toast("Fix copied"), () => toast("Copy failed"));
    const vb = $("#verify-one");
    if (vb) vb.onclick = () => busy(vb, "Testing…", async () => {
      const updated = await api(`/api/findings/${f.id}/verify`, { method: "POST" });
      Object.assign(f, updated); state.report = await api("/api/report"); render(); openDrawer(f.id);
      toast(updated.verification.summary);
    });
  };
  const closeDrawer = () => { $("#drawer").classList.remove("open"); $("#drawer").setAttribute("aria-hidden", "true"); $("#scrim").hidden = true; };

  // ------------------------------------------------------------ router
  const views = { overview: viewOverview, matrix: viewMatrix, findings: viewFindings, settings: viewSettings };
  const current = () => (location.hash.replace("#/", "") || "overview").split("?")[0];
  const render = () => {
    if (!state.report) return;
    renderChrome();
    const v = views[current()] ? current() : "overview";
    $$(".sidenav a").forEach((a) => a.classList.toggle("active", a.dataset.view === v));
    $("#main").innerHTML = views[v]();
    const q = $("#q");
    if (q) q.oninput = () => { state.filter.q = q.value; const pos = q.selectionStart; render(); const nq = $("#q"); nq.focus(); nq.setSelectionRange(pos, pos); };
  };

  document.addEventListener("click", (e) => {
    const open = e.target.closest("[data-open]"); if (open) return openDrawer(open.dataset.open);
    const fl = e.target.closest("[data-filter]"); if (fl) { state.filter[fl.dataset.filter] = fl.dataset.val; return render(); }
    if (e.target.id === "risky") { state.riskyOnly = !state.riskyOnly; return render(); }
    if (e.target.id === "scrim") return closeDrawer();
    if (!e.target.closest(".menu")) { $("#export-menu").hidden = true; $("#btn-export").setAttribute("aria-expanded", "false"); }
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeDrawer();
    if (e.key === "Enter" && e.target.matches("tr[data-open]")) openDrawer(e.target.dataset.open);
  });
  window.addEventListener("hashchange", () => { closeDrawer(); render(); $("#main").focus(); });

  $("#btn-rescan").onclick = (e) => busy(e.currentTarget, "Scanning…", async () => { state.report = await api("/api/scan", { method: "POST" }); render(); toast(`Scan complete: ${state.report.stats.open_findings} open findings`); });
  $("#btn-verify-all").onclick = (e) => busy(e.currentTarget, "Testing…", async () => {
    state.report = await api("/api/verify-all", { method: "POST" }); render();
    toast(`${state.report.stats.confirmed || 0} proven exploitable, ${state.report.stats.not_reproduced || 0} not reproduced`);
  });
  $("#btn-export").onclick = () => { const m = $("#export-menu"); m.hidden = !m.hidden; $("#btn-export").setAttribute("aria-expanded", String(!m.hidden)); };
  $("#export-menu").onclick = async (e) => {
    const kind = e.target.dataset.export; if (!kind) return;
    $("#export-menu").hidden = true;
    const download = (obj, name) => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([JSON.stringify(obj, null, 2)], { type: "application/json" })); a.download = name; a.click(); };
    try {
      if (kind === "sarif") download(await api("/api/export/sarif"), "gatecheck.sarif");
      if (kind === "json") download(state.report, "gatecheck-report.json");
      if (kind === "markdown") { const { markdown } = await api("/api/export/markdown"); await navigator.clipboard.writeText(markdown); toast("PR comment copied to clipboard"); }
    } catch (err) { toast(`⚠ ${err.message}`); }
  };
  const applyTheme = (t) => { if (t) document.documentElement.dataset.theme = t; };
  applyTheme(store.get("gc-theme"));
  $("#btn-theme").onclick = () => {
    const dark = document.documentElement.dataset.theme ? document.documentElement.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
    const next = dark ? "light" : "dark"; applyTheme(next); store.set("gc-theme", next);
  };

  Promise.all([api("/api/report"), api("/api/settings")])
    .then(([report, settings]) => { state.report = report; state.settings = settings; render(); })
    .catch((e) => { $("#main").innerHTML = `<div class="empty">Could not load the report: ${esc(e.message)}</div>`; });
})();
