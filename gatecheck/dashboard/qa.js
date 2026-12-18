/* GateCheck QA screens: requirements -> review -> runs -> compare -> coverage -> defects. No dependencies. */
(() => {
  "use strict";
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const api = async (url, opts = {}) => {
    const res = await fetch(url, { headers: { "Content-Type": "application/json" }, ...opts });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail || `HTTP ${res.status}`);
    return body;
  };
  const post = (url, data) => api(url, { method: "POST", body: JSON.stringify(data || {}) });
  let tt;
  const toast = (m) => { const t = $("#toast"); t.textContent = m; t.classList.add("show"); clearTimeout(tt); tt = setTimeout(() => t.classList.remove("show"), 3400); };
  const busy = async (btn, label, fn) => {
    const old = btn.innerHTML; btn.disabled = true; btn.innerHTML = `<span class="spin">⟳</span> ${label}`;
    try { return await fn(); } catch (e) { toast(`⚠ ${e.message}`); } finally { btn.disabled = false; btn.innerHTML = old; }
  };
  const method = (call) => { const [m, p] = call.split(" "); return `<span class="endpoint"><span class="method ${esc(m)}">${esc(m)}</span>${esc(p)}</span>`; };
  const pill = (s, label) => `<span class="pill ${esc(s)}">${esc(label || s.replace("_", " "))}</span>`;
  const sev = (s) => `<span class="sev ${esc(s)}">${esc(s)}</span>`;
  const TYPE = { access: "Role access", tenant: "Tenant boundary", workflow: "Workflow rule", session: "Session", input: "Input" };
  const EXPECT = { allow: "Allowed", deny: "Refused", deny_state: "Rejected (state)", invalid: "Rejected (invalid)", session: "Refused (session)", safe: "Protected fields ignored" };
  const S = { ov: null, cases: null, filter: { type: "all", review: "all" }, sel: new Set(), run: null, before: null, after: null };

  const load = async () => {
    [S.ov, S.cases] = await Promise.all([api("/api/qa/overview"), api("/api/qa/cases")]);
    const runs = S.ov.runs.map((r) => r.label);
    if (!runs.includes(S.run)) S.run = runs[runs.length - 1] || null;
    if (!runs.includes(S.after)) S.after = runs[runs.length - 1] || null;
    if (!runs.includes(S.before) || S.before === S.after) S.before = runs.filter((l) => l !== S.after).slice(-1)[0] || null;
    chrome();
  };
  const chrome = () => {
    $("#project").textContent = `${S.ov.project} · ${Object.keys(S.ov.builds).length} builds`;
    const [prov, ...model] = S.ov.reader.split(":");
    const who = { claude: "Claude", openai: "GPT" }[prov];
    $("#meta").textContent = `Requirements read by ${who ? who + " (" + model.join(":") + ")" : "the built-in reader"}${S.ov.note ? " · " + S.ov.note : ""}`;
    const openQ = S.ov.questions.filter((q) => q.answer == null).length;
    const pending = S.cases.filter((c) => c.review === "pending").length;
    $("#nav-q").textContent = openQ || ""; $("#nav-q").hidden = !openQ;
    $("#nav-pending").textContent = pending || ""; $("#nav-pending").hidden = !pending;
  };

  // ---------------------------------------------------------------- 1. requirements
  const vRequirements = () => {
    const o = S.ov;
    const openQ = o.questions.filter((q) => q.answer == null);
    const rulesBy = (sid) => o.rules.filter((r) => r.story === sid);
    const qsBy = (sid) => o.questions.filter((q) => q.story === sid);
    return `
      <h1>Requirements → access rules</h1>
      <p class="lede">Each acceptance criterion becomes a rule: who may do what, in which organization, on whose record, in which state. Unclear criteria are held as questions until QA answers them.</p>
      <div class="grid kpis">
        ${kpi("User stories", o.stories.length, `${o.stories.reduce((n, s) => n + s.criteria.length, 0)} acceptance criteria`)}
        ${kpi("Access rules", o.rules.length, `${o.rules.filter((r) => r.source.startsWith("answer")).length} added by QA answers`)}
        ${kpi("Open questions", openQ.length, "must be answered before automating", openQ.length ? "danger" : "")}
        ${kpi("Test cases", S.cases.length, `${S.cases.filter((c) => c.review === "approved").length} approved`)}
      </div>
      <div style="margin-top:16px">${o.stories.map((s) => `
        <div class="card story">
          <h2>${esc(s.id)} · ${esc(s.title)}</h2>
          <div class="muted small">${esc(s.narrative)}</div>
          ${rulesBy(s.id).map(ruleRow).join("") || `<div class="rule muted">No access rule in this story.</div>`}
          ${qsBy(s.id).map(questionBox).join("")}
        </div>`).join("")}
        ${o.unparsed.length ? `<div class="card"><h2>Not understood</h2>${o.unparsed.map((u) => `<div class="rule">${esc(u.story)}: ${esc(u.text)}</div>`).join("")}</div>` : ""}
      </div>`;
  };
  const ruleRow = (r) => `
    <div class="rule"><b class="mono">${esc(r.id)}</b> ${pill(r.effect)}
      <span>${esc(r.roles.join(", ").replace("*", "any role"))} → <b>${esc(r.action)}</b></span>
      ${r.tenant !== "any" ? `<span class="badge">${r.tenant === "own" ? "own org" : "other org"}</span>` : ""}
      ${r.author !== "any" ? `<span class="badge">${r.author === "self" ? "own record" : "someone else's record"}</span>` : ""}
      ${r.state !== "any" ? `<span class="badge">state: ${esc(r.state)}</span>` : ""}
      ${r.source.startsWith("answer") ? `<span class="badge new">from QA answer</span>` : ""}
      <span class="muted small" style="flex-basis:100%">“${esc(r.text)}” ${r.endpoint ? "· " + esc(r.endpoint) : "· no matching endpoint"}</span>
    </div>`;
  const questionBox = (q) => `
    <div class="q ${q.answer != null ? "answered" : ""}">
      <div><b>${esc(q.id)}</b> <span class="badge">${esc(q.kind.replaceAll("_", " "))}</span> ${q.answer != null ? pill("approved", "answered") : pill("pending", "needs QA answer")}</div>
      <div class="small muted" style="margin-top:6px">Criterion: “${esc(q.criterion)}”</div>
      <div style="margin-top:4px">${esc(q.question)}</div>
      <div class="opts">${(q.options || []).map((op, i) => `<button class="btn ${q.answer === i ? "chosen" : ""}" data-answer="${esc(q.id)}" data-opt="${i}">${esc(op.label)}${op.adds_rule ? " (adds a test rule)" : ""}</button>`).join("")}
        ${q.answer != null ? `<button class="btn" data-answer="${esc(q.id)}" data-opt="clear">Reopen</button>` : ""}</div>
    </div>`;
  const kpi = (label, value, hint, cls = "") => `<div class="card kpi ${cls}"><div class="label">${esc(label)}</div><div class="value">${esc(value)}</div><div class="hint">${esc(hint)}</div></div>`;

  // ---------------------------------------------------------------- 2. review queue
  const vReview = () => {
    const f = S.filter;
    const list = S.cases.filter((c) => (f.type === "all" || c.type === f.type) && (f.review === "all" || c.review === f.review));
    const counts = (k, v) => S.cases.filter((c) => c[k] === v).length;
    return `
      <h1>QA review queue</h1>
      <p class="lede">Generated cases run only after QA approves them. Approve what matches the requirement, reject what does not; decisions are saved in <code>review.json</code> and survive regeneration.</p>
      <div class="chips">${["all", ...Object.keys(TYPE)].map((t) => `<button class="chip" data-ftype="${t}" aria-pressed="${f.type === t}">${t === "all" ? "All types" : TYPE[t]} (${t === "all" ? S.cases.length : counts("type", t)})</button>`).join("")}</div>
      <div class="chips">${["all", "pending", "approved", "rejected"].map((t) => `<button class="chip" data-freview="${t}" aria-pressed="${f.review === t}">${t === "all" ? "Any status" : t} (${t === "all" ? S.cases.length : counts("review", t)})</button>`).join("")}</div>
      <div class="toolbar">
        <button class="btn primary" data-bulk="approved">✓ Approve selected</button>
        <button class="btn" data-bulk="rejected">✕ Reject selected</button>
        <button class="btn" data-bulk="pending">↺ Back to pending</button>
        <span class="muted small" id="selcount">${S.sel.size} selected</span>
      </div>
      <div class="card table-wrap"><table>
        <thead><tr><th><input type="checkbox" id="selall" aria-label="Select all shown"></th><th>Case</th><th>Type</th><th>Endpoint</th><th>Expected</th><th>Risk</th><th>Rules</th><th>Review</th></tr></thead>
        <tbody>${list.map((c) => `<tr class="clickable" data-case="${esc(c.id)}">
          <td><input type="checkbox" data-sel="${esc(c.id)}" ${S.sel.has(c.id) ? "checked" : ""} aria-label="Select ${esc(c.id)}"></td>
          <td><b class="mono">${esc(c.id)}</b><div class="small">${esc(c.title)}</div></td>
          <td>${esc(TYPE[c.type] || c.type)}</td><td>${method(c.endpoint)}</td><td>${esc(EXPECT[c.expect] || c.expect)}</td>
          <td>${sev(c.risk)}</td><td class="mono small">${esc(c.rules.join(", "))}</td><td>${pill(c.review)}</td></tr>`).join("") || `<tr><td colspan="8" class="empty">No cases match.</td></tr>`}</tbody>
      </table></div>`;
  };
  const caseDrawer = (c) => `
    <div class="drawer-head"><div>${pill(c.review)} ${sev(c.risk)} <span class="badge">${esc(TYPE[c.type])}</span>
      <h2>${esc(c.id)}: ${esc(c.title)}</h2><div class="refs">${esc(c.stories.join(", "))} · ${esc(c.rules.join(", "))}</div></div>
      <button class="close" data-close aria-label="Close">×</button></div>
    <div class="callout" style="margin-top:12px"><b>Why this test:</b> ${esc(c.why)}<br><b>Expected:</b> ${esc(EXPECT[c.expect] || c.expect)}</div>
    <h3>Steps</h3>
    <ol class="steps">${c.steps.map((s) => `<li class="${s.role === "test" ? "test" : ""}"><b>${esc(s.as)}</b> ${method(s.call)}
      <span class="badge">${esc(s.role === "test" ? "test: expect " + (EXPECT[s.expect] || s.expect) : s.role)}</span>
      ${s.note ? `<div class="muted small">${esc(s.note)}</div>` : ""}
      ${s.body ? `<div class="excerpt mono">${esc(JSON.stringify(s.body))}</div>` : ""}</li>`).join("")}</ol>
    <div class="toolbar" style="margin-top:16px">
      <button class="btn primary" data-one="approved" data-id="${esc(c.id)}">✓ Approve</button>
      <button class="btn" data-one="rejected" data-id="${esc(c.id)}">✕ Reject</button></div>`;

  // ---------------------------------------------------------------- 3. runs
  const vRuns = async () => {
    const builds = S.ov.builds;
    const run = S.run ? await api(`/api/qa/runs/${encodeURIComponent(S.run)}`) : null;
    const approved = S.cases.filter((c) => c.review === "approved").length;
    return `
      <h1>Runs</h1>
      <p class="lede">Runs the ${approved} approved cases against an isolated QA build. Test data is reset before each case; tokens are never stored in the evidence.</p>
      <div class="toolbar">${Object.entries(builds).map(([b, url]) => `<button class="btn primary" data-runbuild="${esc(b)}">▶ Run build ${esc(b)}</button><span class="muted small mono">${esc(url)}</span>`).join("")}</div>
      ${S.ov.runs.length ? `<div class="toolbar"><label class="small muted" for="runsel">Show run</label>${runSelect("runsel", S.run)}</div>` : `<div class="card empty">No runs yet. Start the builds (see GETTING_STARTED.md), approve cases, then press Run.</div>`}
      ${run ? runView(run) : ""}`;
  };
  const runSelect = (id, val) => `<select id="${id}">${S.ov.runs.map((r) => `<option value="${esc(r.label)}" ${r.label === val ? "selected" : ""}>${esc(r.label)} · ${esc(r.started_at.replace("T", " ").slice(0, 16))} · ${r.totals.fail} failed</option>`).join("")}</select>`;
  const runView = (run) => {
    const t = run.totals;
    return `
      <div class="banner ${t.fail ? "" : "ok"}"><div class="big">${t.fail ? `${t.fail} failed` : "All passed"}</div>
        <div>Build <b>${esc(run.build)}</b> · ${t.pass} passed · ${t.fail} failed · ${t.inconclusive} inconclusive${run.skipped_pending ? ` · ${run.skipped_pending} awaiting review skipped` : ""}</div></div>
      <div class="card table-wrap"><table>
        <thead><tr><th>Result</th><th>Case</th><th>Endpoint</th><th>Expected</th><th>Got</th><th>Why</th></tr></thead>
        <tbody>${run.results.map((r, i) => `<tr class="clickable" data-result="${i}">
          <td>${pill(r.status)}</td><td><b class="mono">${esc(r.case_id)}</b><div class="small">${esc(r.title)}</div></td>
          <td>${method(r.endpoint)}</td><td class="small">${esc(r.expected)}</td><td class="mono">${esc(r.actual ?? "—")}</td><td class="small muted">${esc(r.reason)}</td></tr>`).join("")}</tbody>
      </table></div>`;
  };
  const resultDrawer = (r, run) => `
    <div class="drawer-head"><div>${pill(r.status)} ${sev(r.risk)} <span class="badge">${esc(TYPE[r.type])}</span>
      <h2>${esc(r.case_id)}: ${esc(r.title)}</h2><div class="refs">Build ${esc(run.build)} · ${esc(r.stories.join(", "))} · ${esc(r.rules.join(", "))}</div></div>
      <button class="close" data-close aria-label="Close">×</button></div>
    <div class="callout ${r.status === "fail" ? "warn" : ""}" style="margin-top:12px"><b>Expected:</b> ${esc(r.expected)}<br><b>Actual:</b> ${esc(r.actual ?? "no answer")}. ${esc(r.reason)}</div>
    <h3>Evidence (masked)</h3>
    ${r.evidence.map((e) => `<div class="evidence"><div class="who"><b>${esc(e.as)}</b> ${method(e.request)} <span class="status s${String(e.status)[0]}">${esc(e.status)}</span> <span class="badge">${esc(e.role)}</span><span class="muted small">${esc(e.auth)}</span></div>
      ${e.body ? `<div class="excerpt mono">→ ${esc(e.body)}</div>` : ""}<div class="excerpt mono">← ${esc(e.response)}</div></div>`).join("")}`;

  // ---------------------------------------------------------------- 4. compare
  const vCompare = async () => {
    if (S.ov.runs.length < 2) return `<h1>Compare builds</h1><div class="card empty">Run at least two builds to compare them.</div>`;
    const c = await api(`/api/qa/compare?before=${encodeURIComponent(S.before)}&after=${encodeURIComponent(S.after)}`);
    const n = c.counts;
    const B = (key, title, cls) => c[key].length ? `<div class="card bucket" style="margin-top:16px"><h2>${pill(cls, String(c[key].length))} ${title}</h2><table><tbody>${c[key].map((x) => `<tr><td class="mono"><b>${esc(x.case_id)}</b></td><td>${esc(x.title)}</td><td>${method(x.endpoint)}</td><td>${x.before ? pill(x.before) : "—"} → ${x.after ? pill(x.after) : "—"}</td></tr>`).join("")}</tbody></table></div>` : "";
    return `
      <h1>Compare builds</h1>
      <p class="lede">Same approved cases, two builds: what the new build fixed, what it broke, and what is still open.</p>
      <div class="toolbar"><label class="small muted" for="cmpa">Before</label>${runSelect("cmpa", S.before)}<label class="small muted" for="cmpb">After</label>${runSelect("cmpb", S.after)}</div>
      <div class="grid kpis">${kpi("Fixed", n.fixed, `failed in ${c.from}, pass in ${c.to}`)}${kpi("Regressed", n.regressed, `passed in ${c.from}, fail in ${c.to}`, n.regressed ? "danger" : "")}${kpi("Still failing", n.still_failing, "open defects", n.still_failing ? "danger" : "")}${kpi("Still passing", n.still_passing, `${n.new} new · ${n.removed} removed · ${n.changed_inconclusive} other changes`)}</div>
      ${B("regressed", "Regressed", "fail")}${B("fixed", "Fixed", "pass")}${B("still_failing", "Still failing", "fail")}${B("changed_inconclusive", "Changed (inconclusive)", "inconclusive")}${B("new", "New cases", "pending")}`;
  };

  // ---------------------------------------------------------------- 5. coverage
  const vCoverage = async () => {
    const cov = await api(`/api/qa/coverage${S.run ? "?run=" + encodeURIComponent(S.run) : ""}`);
    const s = cov.summary;
    const cell = (x) => {
      if (!x.cases) return `<span class="c none">not tested</span>`;
      const r = x.results;
      if (r.fail) return `<span class="c bad">${r.fail} failing / ${x.cases}</span>`;
      if (r.pass === x.cases) return `<span class="c ok">${x.cases} passed</span>`;
      return `<span class="c some">${x.cases} case${x.cases > 1 ? "s" : ""}</span>`;
    };
    const gaps = cov.rules.filter((r) => r.status !== "covered");
    return `
      <h1>Coverage</h1>
      <p class="lede">What the approved tests cover${cov.run ? `, with results from run <b>${esc(cov.run)}</b>` : ""}, and where the gaps are.</p>
      <div class="grid kpis">${kpi("Rules covered", `${s.rule_coverage_pct}%`, `${s.rules_covered} of ${s.rules} rules have approved tests`, s.rule_coverage_pct < 100 ? "danger" : "")}${kpi("Endpoints tested", `${s.endpoints_tested}/${s.endpoints}`, "with approved cases")}${kpi("Awaiting review", s.pending, `${s.approved} approved · ${s.rejected} rejected`)}${kpi("Open questions", s.open_questions, "criteria not yet testable", s.open_questions ? "danger" : "")}</div>
      <div class="card table-wrap" style="margin-top:16px"><h2>Role × action</h2><table class="mx"><thead><tr><th>Role</th>${cov.actions.map((a) => `<th>${esc(a)}</th>`).join("")}</tr></thead>
        <tbody>${cov.matrix.map((row) => `<tr><td><b>${esc(row.role)}</b></td>${cov.actions.map((a) => `<td>${cell(row.cells[a])}</td>`).join("")}</tr>`).join("")}</tbody></table></div>
      <div class="grid two" style="margin-top:16px">
        <div class="card"><h2>Rules</h2><table><tbody>${cov.rules.map((r) => `<tr><td class="mono"><b>${esc(r.id)}</b></td><td class="small">${esc(r.text)}</td><td>${pill(r.status === "covered" ? "approved" : "pending", r.status)}</td><td class="small mono">${r.results.fail ? `<span class="pill fail">${r.results.fail} fail</span>` : ""}</td></tr>`).join("")}</tbody></table></div>
        <div class="card"><h2>Gaps</h2>
          ${gaps.map((r) => `<div class="rule"><b class="mono">${esc(r.id)}</b> ${esc(r.status)}: ${esc(r.text)}</div>`).join("")}
          ${cov.endpoints.filter((e) => e.gaps.length).map((e) => `<div class="rule">${method(e.endpoint)} missing ${esc(e.gaps.join(", "))} tests</div>`).join("")}
          ${cov.open_questions.map((q) => `<div class="rule"><b class="mono">${esc(q.id)}</b> open question: ${esc(q.question)}</div>`).join("")}
          ${!gaps.length && !cov.open_questions.length && !cov.endpoints.some((e) => e.gaps.length) ? `<div class="muted">No gaps found.</div>` : ""}</div>
      </div>`;
  };

  // ---------------------------------------------------------------- 6. defects & CI
  const vDefects = async () => {
    if (!S.run) return `<h1>Defects &amp; CI</h1><div class="card empty">Run a build first.</div>`;
    const against = S.ov.runs.map((r) => r.label).filter((l) => l !== S.run).slice(-1)[0];
    const [defs, ci] = await Promise.all([
      api(`/api/qa/defects?run=${encodeURIComponent(S.run)}`),
      api(`/api/qa/ci-summary?run=${encodeURIComponent(S.run)}${against ? "&against=" + encodeURIComponent(against) + "&fail_on=new" : ""}`),
    ]);
    S.defs = defs;
    return `
      <h1>Defects &amp; CI summary</h1>
      <p class="lede">One Jira-ready defect per failing endpoint, with steps to reproduce and masked evidence. GateCheck does not file them: copy or download, review, then file.</p>
      <div class="toolbar"><label class="small muted" for="runsel">Run</label>${runSelect("runsel", S.run)}</div>
      ${defs.length ? defs.map((d, i) => `<div class="card" style="margin-bottom:14px">
        <div class="drawer-head"><div>${sev(d.risk)} <span class="badge">Priority ${esc(d.priority)}</span> <span class="badge">${esc(d.cases.length)} case${d.cases.length > 1 ? "s" : ""}</span>
          <h2 style="margin-top:8px">${esc(d.title)}</h2><div class="refs">${esc(d.id)} · ${esc(d.stories.join(", "))} · build ${esc(d.build)}</div></div>
          <div class="actions"><button class="btn" data-copy="${i}">Copy for Jira</button><button class="btn" data-json="${i}">Download Jira JSON</button></div></div>
        <details><summary class="small">Preview</summary><pre class="md">${esc(d.markdown)}</pre></details></div>`).join("") : `<div class="banner ok"><div class="big">No defects</div><div>Every approved case passed on this run.</div></div>`}
      <div class="card" style="margin-top:16px"><div class="drawer-head"><h2>CI/CD summary ${ci.exit_code ? pill("fail", "gate fails") : pill("pass", "gate passes")}</h2><button class="btn" id="copy-ci">Copy Markdown</button></div>
        <div class="muted small">${against ? `Compared with ${esc(against)}; gate fails only on new failures (same as <code>gatecheck qa ci-summary --fail-on new</code>).` : "Gate fails on any failure."}</div>
        <pre class="md">${esc(ci.markdown)}</pre></div>`;
  };

  // ---------------------------------------------------------------- router & events
  const VIEWS = { requirements: vRequirements, review: vReview, runs: vRuns, compare: vCompare, coverage: vCoverage, defects: vDefects };
  const render = async () => {
    const v = (location.hash.replace("#/", "") || "requirements").split("?")[0];
    const view = VIEWS[v] ? v : "requirements";
    $$(".sidenav a").forEach((a) => a.classList.toggle("active", a.dataset.view === view));
    try { $("#main").innerHTML = await VIEWS[view](); } catch (e) { $("#main").innerHTML = `<div class="card empty">⚠ ${esc(e.message)}</div>`; }
    S.ci = $("#main pre.md:last-of-type")?.textContent;
  };
  const drawer = (html) => { $("#drawer-body").innerHTML = html; $("#drawer").classList.add("open"); $("#drawer").setAttribute("aria-hidden", "false"); $("#scrim").hidden = false; $(".close", $("#drawer"))?.focus(); };
  const closeDrawer = () => { $("#drawer").classList.remove("open"); $("#drawer").setAttribute("aria-hidden", "true"); $("#scrim").hidden = true; };
  const review = async (ids, status) => {
    const r = await post("/api/qa/review", { ids, status });
    toast(`${r.updated} case${r.updated === 1 ? "" : "s"} ${status === "pending" ? "moved back to pending" : status}`);
    S.sel.clear(); await load(); await render();
  };
  const download = (name, text) => { const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([text], { type: "application/json" })); a.download = name; a.click(); URL.revokeObjectURL(a.href); };

  document.addEventListener("click", async (ev) => {
    const t = ev.target.closest("button, tr, input, [data-close]");
    if (!t) return;
    if (t.matches("[data-close]")) return closeDrawer();
    if (t.dataset.answer) {
      const opt = t.dataset.opt === "clear" ? null : Number(t.dataset.opt);
      return busy(t, "Saving", async () => { const r = await post(`/api/qa/questions/${t.dataset.answer}`, { option: opt }); toast(`Saved. Plan now has ${r.rules} rules and ${r.cases} cases.`); await load(); await render(); });
    }
    if (t.dataset.ftype) { S.filter.type = t.dataset.ftype; return render(); }
    if (t.dataset.freview) { S.filter.review = t.dataset.freview; return render(); }
    if (t.dataset.sel) { ev.stopPropagation(); t.checked ? S.sel.add(t.dataset.sel) : S.sel.delete(t.dataset.sel); $("#selcount").textContent = `${S.sel.size} selected`; return; }
    if (t.id === "selall") { $$("[data-sel]").forEach((c) => { c.checked = t.checked; t.checked ? S.sel.add(c.dataset.sel) : S.sel.delete(c.dataset.sel); }); $("#selcount").textContent = `${S.sel.size} selected`; return; }
    if (t.dataset.bulk) { if (!S.sel.size) return toast("Select cases first (tick the boxes)"); return busy(t, "Saving", () => review([...S.sel], t.dataset.bulk)); }
    if (t.dataset.one) { closeDrawer(); return review([t.dataset.id], t.dataset.one); }
    if (t.dataset.case) { const c = S.cases.find((x) => x.id === t.dataset.case); if (c) drawer(caseDrawer(c)); return; }
    if (t.dataset.runbuild) {
      return busy(t, "Running", async () => { const r = await post("/api/qa/runs", { build: t.dataset.runbuild }); toast(`Build ${t.dataset.runbuild}: ${r.totals.pass} passed, ${r.totals.fail} failed, ${r.totals.inconclusive} inconclusive`); S.run = r.label; if (S.after !== r.label) S.before = S.after; S.after = r.label; await load(); await render(); });
    }
    if (t.dataset.result) { const run = await api(`/api/qa/runs/${encodeURIComponent(S.run)}`); drawer(resultDrawer(run.results[Number(t.dataset.result)], run)); return; }
    if (t.dataset.copy) { await navigator.clipboard.writeText(S.defs[Number(t.dataset.copy)].markdown).catch(() => {}); return toast("Defect copied (Jira wiki markup)"); }
    if (t.dataset.json) { const d = S.defs[Number(t.dataset.json)]; return download(`${d.id}.jira.json`, JSON.stringify(d.jira, null, 2)); }
    if (t.id === "copy-ci") { await navigator.clipboard.writeText(S.ci || "").catch(() => {}); return toast("CI summary copied"); }
    if (t.id === "btn-replan") return busy(t, "Reading", async () => { const r = await post("/api/qa/plan"); toast(`${r.rules} rules, ${r.questions} questions, ${r.cases} cases (${r.reader})`); await load(); await render(); });
    if (t.id === "btn-theme") { const th = document.documentElement.dataset.theme; const dark = th ? th === "dark" : matchMedia("(prefers-color-scheme: dark)").matches; const cur = dark ? "light" : "dark"; document.documentElement.dataset.theme = cur; try { localStorage.setItem("gc-theme", cur); } catch { /* ignore */ } }
  });
  document.addEventListener("change", (ev) => {
    const id = ev.target.id;
    if (id === "runsel") { S.run = ev.target.value; render(); }
    if (id === "cmpa") { S.before = ev.target.value; render(); }
    if (id === "cmpb") { S.after = ev.target.value; render(); }
  });
  $("#scrim").addEventListener("click", closeDrawer);
  document.addEventListener("keydown", (e) => { if (e.key === "Escape") closeDrawer(); });
  window.addEventListener("hashchange", render);
  try { const th = localStorage.getItem("gc-theme"); if (th) document.documentElement.dataset.theme = th; } catch { /* ignore */ }
  load().then(render).catch((e) => { $("#main").innerHTML = `<div class="card empty">⚠ ${esc(e.message)}</div>`; });
})();
