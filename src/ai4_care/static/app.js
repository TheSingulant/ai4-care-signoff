(() => {
  "use strict";
  const $ = (id) => document.getElementById(id);
  const DECISION_LABEL = {
    confirmed_as_written: "Confirmed as written",
    asked_pharmacist: "Asked pharmacist",
    excluded: "Leave out of schedule",
  };
  let packet = null;

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const short = (h) => (h ? h.slice(0, 12) + "…" + h.slice(-6) : "");

  function status(msg, err = false) {
    const el = $("status");
    el.textContent = msg || "";
    el.classList.toggle("err", !!err);
  }

  async function api(url, opts = {}) {
    const res = await fetch(url, { credentials: "same-origin", ...opts });
    let body = null;
    try { body = await res.json(); } catch (e) { body = null; }
    if (!res.ok) {
      const detail = body && body.detail ? body.detail : res.statusText;
      throw new Error(typeof detail === "string" ? detail : JSON.stringify(detail));
    }
    return body;
  }

  async function loadSamples() {
    const manifest = await api("/api/samples");
    const box = $("packets");
    box.innerHTML = "";
    Object.entries(manifest).forEach(([id, m], i) => {
      const div = document.createElement("div");
      div.className = "packet";
      div.innerHTML = `<div class="kicker">Sample ${String.fromCharCode(65 + i)}</div>
        <div class="ttl">${esc(m.title.replace(/^Packet [A-Z]: /, ""))}</div>
        <div class="sum">${esc(m.summary)}</div>
        <ul>${m.files.map((f) => `<li><a href="/samples/${encodeURIComponent(id)}/${encodeURIComponent(f.name)}" target="_blank" rel="noopener">${esc(f.name)}</a></li>`).join("")}</ul>
        <div><button data-sample="${esc(id)}">Read with Gemini</button></div>`;
      box.appendChild(div);
    });
    box.querySelectorAll("button[data-sample]").forEach((b) => b.addEventListener("click", () => startSample(b.dataset.sample)));
  }

  async function startSample(id) {
    status("Gemini is reading the documents… this usually takes 10 to 20 seconds.");
    setBusy(true);
    try {
      packet = await api("/api/packets/sample", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ sample_id: id }) });
      render();
      status("");
    } catch (e) {
      status(e.message, true);
    } finally {
      setBusy(false);
    }
  }

  async function startUpload(files) {
    if (!files.length) return;
    const fd = new FormData();
    [...files].forEach((f) => fd.append("files", f));
    status("Gemini is reading the uploaded documents…");
    setBusy(true);
    try {
      packet = await api("/api/packets/upload", { method: "POST", body: fd });
      render();
      status("");
    } catch (e) {
      status(e.message, true);
    } finally {
      setBusy(false);
    }
  }

  function setBusy(b) {
    document.querySelectorAll("button[data-sample]").forEach((x) => (x.disabled = b));
  }


  function openLightbox(src, alt) {
    const lb = document.createElement("div");
    lb.className = "lightbox";
    lb.setAttribute("role", "dialog");
    lb.innerHTML = `<img src="${esc(src)}" alt="${esc(alt)}"><div class="cap">${esc(alt)} · click anywhere or press Esc to close</div>`;
    const close = () => { lb.remove(); document.removeEventListener("keydown", onKey); };
    const onKey = (e) => { if (e.key === "Escape") close(); };
    lb.addEventListener("click", close);
    document.addEventListener("keydown", onKey);
    document.body.appendChild(lb);
  }

  // Sticky progress rail: marks finished steps and the step in view.
  const RAIL = ["step-pick", "step-read", "step-check", "step-review", "step-sign"];
  function updateRail() {
    const rail = $("rail");
    if (!rail) return;
    rail.classList.toggle("on", !!packet);
    let current = "step-pick";
    RAIL.forEach((id) => {
      const el = $(id);
      if (el && !el.classList.contains("hidden") && el.getBoundingClientRect().top < window.innerHeight * 0.4) current = id;
    });
    const ci = RAIL.indexOf(current);
    rail.querySelectorAll("li").forEach((li) => {
      const i = RAIL.indexOf(li.dataset.step);
      li.classList.toggle("now", i === ci);
      let done = i < ci;
      if (packet && li.dataset.step === "step-review") done = packet.flags.every((f) => packet.decisions[f.flag_id]);
      if (packet && li.dataset.step === "step-sign") done = !!packet.receipt;
      li.classList.toggle("done", done && i !== ci);
    });
  }
  window.addEventListener("scroll", () => window.requestAnimationFrame(updateRail), { passive: true });

  function bindingDiagram(b) {
    const inputs = [
      ["Source documents", b.documents.length + " × SHA-256", b.documents_sha256],
      ["What Gemini read", "extraction", b.extraction_sha256],
      ["Flags", "checks", b.flags_sha256],
      ["Draft schedule", "schedule", b.schedule_sha256],
      ["Review decisions", b.decisions.length + " decision" + (b.decisions.length === 1 ? "" : "s"), null],
    ];
    const W = 1200, rowH = 46, top = 26;
    const H = top + inputs.length * rowH + 10;
    const midY = top + ((inputs.length - 1) * rowH) / 2 + 14;
    let g = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="What the sign-off is bound to" font-family="Inter Tight, sans-serif">`;
    g += `<text x="0" y="14" font-size="11" letter-spacing="1.4" fill="#7A776E">BOUND TOGETHER AT SIGN-OFF</text>`;
    inputs.forEach(([label, sub, h], i) => {
      const y = top + i * rowH;
      g += `<rect x="0.5" y="${y}" width="300" height="34" fill="none" stroke="#1C1B18" stroke-width="1"/>`;
      g += `<text x="12" y="${y + 21}" font-size="14" fill="#1C1B18">${esc(label)}</text>`;
      g += `<text x="288" y="${y + 21}" font-size="11" text-anchor="end" font-family="IBM Plex Mono, monospace" fill="#7A776E">${esc(h ? short(h) : sub)}</text>`;
      g += `<path d="M300 ${y + 17} H 420 C 470 ${y + 17}, 470 ${midY}, 520 ${midY}" fill="none" stroke="#1C1B18" stroke-width="1"/>`;
    });
    g += `<rect x="520.5" y="${midY - 26}" width="250" height="52" fill="none" stroke="#1C1B18" stroke-width="1"/>`;
    g += `<text x="645" y="${midY - 4}" font-size="14" text-anchor="middle" fill="#1C1B18">Binding digest</text>`;
    g += `<text x="645" y="${midY + 15}" font-size="11" text-anchor="middle" font-family="IBM Plex Mono, monospace" fill="#7A776E">${esc(short(b.binding_sha256))}</text>`;
    g += `<path d="M770 ${midY} H 880" fill="none" stroke="#1C1B18" stroke-width="1"/>`;
    g += `<path d="M872 ${midY - 5} L 880 ${midY} L 872 ${midY + 5}" fill="none" stroke="#1C1B18" stroke-width="1"/>`;
    g += `<rect x="880.5" y="${midY - 26}" width="318" height="52" fill="none" stroke="#1C1B18" stroke-width="1"/>`;
    g += `<text x="1039" y="${midY - 4}" font-size="14" text-anchor="middle" fill="#1C1B18">Ed25519 signature</text>`;
    g += `<text x="1039" y="${midY + 15}" font-size="11" text-anchor="middle" fill="#4A4842">any change to a bound item breaks verification</text>`;
    g += `</svg>`;
    return `<div class="binding">${g}</div>`;
  }

  function render() {
    ["step-read", "step-check", "step-review", "step-voice", "step-sign"].forEach((id) => $(id).classList.remove("hidden"));
    if (window.AI4Voice) window.AI4Voice.reset();
    $("packet-title").textContent = packet.label;
    renderDocs();
    renderSchedule();
    renderFlags();
    renderSign();
    $("step-read").scrollIntoView({ behavior: "smooth", block: "start" });
    updateRail();
  }

  function renderDocs() {
    const docs = $("docs");
    docs.innerHTML = packet.documents.map((d) => `
      <div class="doc">
        <div class="imgbox"><img alt="${esc(d.filename)}" src="/api/packets/${packet.packet_id}/docs/${d.doc_id}/page/1.png"></div>
        <div class="meta"><span class="k">${esc(d.kind_label)}</span><span>${esc(d.filename)}</span></div>
        <div class="hash" title="SHA-256 ${esc(d.sha256)}">SHA-256 ${esc(d.sha256.slice(0, 16))}…${esc(d.sha256.slice(-8))}</div>
        <div class="hash">${d.read_reused ? "Gemini read (same file, earlier live result)" : "Live Gemini read"} · ${esc(d.read_model)} · ${(d.read_ms / 1000).toFixed(1)} s</div>
      </div>`).join("");
    docs.querySelectorAll(".imgbox img").forEach((img) => img.parentElement.addEventListener("click", () => openLightbox(img.src, img.alt)));
    const tb = $("lines").querySelector("tbody");
    const rows = [];
    packet.documents.forEach((d) => {
      d.reading.medications.forEach((m) => {
        rows.push(`<tr>
          <td>${esc(d.kind_label)}<br><span class="mono">${esc(d.filename)} · p.${esc(m.page)}</span></td>
          <td>${esc(m.name_as_written)}${m.generic_name_as_written && m.generic_name_as_written.toLowerCase() !== m.name_as_written.toLowerCase() ? `<br><span class="mono">generic: ${esc(m.generic_name_as_written)}</span>` : ""}</td>
          <td class="mono">${esc(m.strength_as_written || "—")}</td>
          <td>${esc(m.directions_as_written || "—")}</td>
          <td class="src">“${esc(m.source_quote)}”</td>
          <td class="mono conf-${esc(m.confidence)}">${esc(m.confidence)}</td>
        </tr>`);
      });
    });
    tb.innerHTML = rows.join("");
  }

  function itemHtml(it, held) {
    return `<div class="item"><div class="m">${esc(it.medicine)} <span class="mono">${esc(it.strength_as_written)}</span></div>
      <div class="dir">${esc(it.directions_as_written || it.dose_as_written || "")}${held ? ` <span class="tag">held · ${esc((it.held_by || []).join(", "))}</span>` : ""}</div></div>`;
  }

  function renderSchedule() {
    const s = packet.schedule;
    $("timeline").innerHTML = s.slots.map((sl) => `<div class="slot"><div class="when"><div class="l">${esc(sl.label)}</div><div class="t">${esc(sl.time)}</div></div>
      <div class="items">${sl.items.length ? sl.items.map((it) => itemHtml(it, false)).join("") : '<div class="empty">Nothing placed here</div>'}</div></div>`).join("")
      + (s.unplaced.length ? `<div class="slot"><div class="when"><div class="l">No time given</div></div><div class="items">${s.unplaced.map((it) => itemHtml(it, false)).join("")}</div></div>` : "");
    $("held").innerHTML = s.held_for_review.length
      ? `<div class="kicker">Held for review · not placed on the schedule</div>${s.held_for_review.map((it) => itemHtml(it, true)).join("")}`
      : `<div class="kicker" style="color:var(--ok)">Nothing held · every medicine is placed</div>`;
  }

  function renderFlags() {
    const ex = packet.explanation || {};
    $("overview").textContent = ex.overview || "";
    const byId = {};
    (ex.explanations || []).forEach((e) => (byId[e.flag_id] = e));
    const box = $("flags");
    if (!packet.flags.length) {
      box.innerHTML = '<div class="noflags">No differences found. The documents agree.</div>';
    } else {
      box.innerHTML = packet.flags.map((f) => {
        const e = byId[f.flag_id];
        const decided = packet.decisions[f.flag_id];
        return `<div class="flag" data-flag="${esc(f.flag_id)}">
          <div class="fid">${esc(f.flag_id)}<span class="code">${esc(f.code)}</span></div>
          <div>
            <div class="ftitle">${esc(f.title)}</div>
            <div class="fdetail">${esc(f.detail)}</div>
            <div class="quotes">${f.sources.map((s) => `<div class="quote"><div class="q-src"><b>${esc(s.kind_label)}</b>${esc(s.filename)} · p.${esc(s.page)}</div><div><q>${esc(s.quote)}</q></div></div>`).join("")}</div>
            ${e ? `<div class="expl"><div class="lbl">Gemini explains</div>${esc(e.explanation)}<div style="margin-top:6px"><span class="lbl">Ask the pharmacist · </span>${esc(e.pharmacist_question)}</div></div>` : ""}
          </div>
          <div class="review"><div class="lbl">Caregiver review</div>
            ${Object.entries(DECISION_LABEL).map(([k, v]) => `<button class="choice small" data-decision="${k}" aria-pressed="${decided === k}">${esc(v)}</button>`).join("")}
          </div>
        </div>`;
      }).join("");
      box.querySelectorAll(".flag").forEach((row) => {
        row.querySelectorAll("button[data-decision]").forEach((b) => b.addEventListener("click", () => decide(row.dataset.flag, b.dataset.decision)));
      });
    }
    const qs = [];
    (ex.explanations || []).forEach((e) => qs.push(e.pharmacist_question));
    (ex.general_questions || []).forEach((q) => qs.push(q));
    $("questions").innerHTML = qs.length ? qs.map((q) => `<li><span>${esc(q)}</span></li>`).join("") : "<li><span>No questions drafted.</span></li>";
  }

  async function decide(flagId, decision) {
    if (packet.receipt) return;
    const current = packet.decisions[flagId];
    try {
      const r = await api(`/api/packets/${packet.packet_id}/review`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ flag_id: flagId, decision: current === decision ? null : decision }) });
      packet.decisions = r.decisions;
      renderFlags();
      renderSign();
      updateRail();
    } catch (e) {
      status(e.message, true);
    }
  }

  function renderSign() {
    const remaining = packet.flags.filter((f) => !packet.decisions[f.flag_id]).length;
    const btn = $("signoff");
    if (packet.receipt) {
      btn.disabled = true;
      $("sign-status").textContent = "Signed off.";
      renderReceipt(packet.receipt);
      return;
    }
    btn.disabled = remaining > 0;
    $("sign-status").textContent = remaining > 0 ? `${remaining} flag${remaining === 1 ? "" : "s"} still to review.` : "Every flag reviewed. Ready to sign off.";
    $("receipt").innerHTML = "";
  }

  function kv(rows) {
    return `<div class="kv">${rows.map(([k, v]) => `<div class="k">${esc(k)}</div><div class="v">${v}</div>`).join("")}</div>`;
  }

  function renderReceipt(r) {
    const b = r.binding;
    const decisions = b.decisions.length ? b.decisions.map((d) => `${esc(d.flag_id)}: ${esc(DECISION_LABEL[d.decision] || d.decision)}`).join("<br>") : "No flags to review";
    $("receipt").innerHTML = `<div class="receipt" id="receipt-card">
      <div class="rtop"><h3>Caregiver sign-off receipt</h3><span class="stamp" id="receipt-stamp">SIGNED · ED25519</span></div>
      ${kv([
        ["Receipt", esc(r.receipt_id) + " · " + esc(r.receipt_version)],
        ["Signed off", esc(r.signed_off_at) + " · " + esc(b.caregiver_label)],
        ["Packet", esc(r.packet_label)],
        ["Source documents", b.documents.map((d) => `${esc(d.filename)}<br>SHA-256 ${esc(d.sha256)}`).join("<br>")],
        ["Documents digest", esc(b.documents_sha256)],
        ["Extraction digest", esc(b.extraction_sha256)],
        ["Flags digest", esc(b.flags_sha256)],
        ["Schedule digest", esc(b.schedule_sha256)],
        ["Review decisions", decisions],
        ["Binding digest", esc(b.binding_sha256)],
        ["Signer key id", esc(r.signer_key_id)],
        ["Signature", esc(r.signature)],
      ])}
      ${bindingDiagram(b)}
      <div class="receipt-actions">
        <button class="ghost small" id="dl-receipt">Download receipt (JSON)</button>
        <button class="small" id="verify-asis">Verify with the documents on file</button>
        <button class="ghost small" id="verify-swap">Swap one bottle label, then verify</button>
        <a class="btn ghost small" href="/verify" style="text-decoration:none">Open the verify page</a>
      </div>
      <div id="verify-out"></div>
      <p style="font-size:12px;color:var(--ink-3);margin-bottom:0">${esc(r.statement)}</p>
    </div>`;
    $("dl-receipt").addEventListener("click", () => {
      const blob = new Blob([JSON.stringify(r, null, 2)], { type: "application/json" });
      const a = document.createElement("a");
      a.href = URL.createObjectURL(blob);
      a.download = `ai4-care-receipt-${r.receipt_id}.json`;
      a.click();
    });
    $("verify-asis").addEventListener("click", () => verify(false));
    $("verify-swap").addEventListener("click", () => verify(true));
  }

  async function verify(swap) {
    try {
      const r = await api(`/api/packets/${packet.packet_id}/verify`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ swap }) });
      const out = $("verify-out");
      const title = r.valid ? "Verified. The receipt matches the documents on file."
        : r.reason === "SOURCE_DOCUMENT_CHANGED" ? "Not verified: SOURCE DOCUMENT CHANGED."
        : `Not verified: ${r.reason}.`;
      out.innerHTML = `<div class="verify-out"><div class="verdict ${r.valid ? "ok" : "bad"}" id="verdict">${esc(title)}</div>
        ${swap ? '<div class="kicker">Presented documents include an edited copy of one bottle label (swap demo)</div>' : ""}
        ${r.checks.map((c) => `<div class="vcheck"><div>${esc(c.check)}</div><div class="r ${c.ok ? "ok" : "bad"}">${c.ok ? "pass" : "fail"}</div><div>${esc(c.detail)}</div></div>`).join("")}
        ${(r.changed_documents || []).map((c) => `<div class="vcheck"><div>${esc(c.filename)}</div><div class="r bad">${esc(c.status.toLowerCase())}</div><div>signed ${esc(short(c.signed_sha256))} · presented ${esc(short(c.presented_sha256 || "—"))}</div></div>`).join("")}
      </div>`;
      const stamp = $("receipt-stamp");
      stamp.textContent = r.valid ? "VERIFIED" : "VERIFICATION FAILED";
      stamp.classList.toggle("bad", !r.valid);
    } catch (e) {
      status(e.message, true);
    }
  }

  $("signoff").addEventListener("click", async () => {
    try {
      const r = await api(`/api/packets/${packet.packet_id}/signoff`, { method: "POST", headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ caregiver_label: $("caregiver").value }) });
      packet.receipt = r.receipt;
      renderSign();
      $("receipt").scrollIntoView({ behavior: "smooth", block: "start" });
    } catch (e) {
      $("sign-status").textContent = e.message;
    }
  });
  $("upload").addEventListener("change", (e) => startUpload(e.target.files));

  if (window.AI4Voice) window.AI4Voice.bind(() => (packet ? packet.packet_id : ""));
  loadSamples().catch((e) => status(e.message, true));
  api("/api/info").then((i) => { $("foot-model").textContent = `Gemini model: ${i.model} · signer key ${short(i.signer_key_id)}`; }).catch(() => {});
})();
