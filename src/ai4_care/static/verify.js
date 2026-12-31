(() => {
  const $ = (id) => document.getElementById(id);
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  $("go").addEventListener("click", async () => {
    $("status").textContent = "";
    let receipt;
    try { receipt = JSON.parse($("receipt").value); } catch (e) { $("status").textContent = "The receipt is not valid JSON."; return; }
    const lines = $("docs").value.split("\n").map((l) => l.trim()).filter(Boolean);
    const documents = lines.length ? lines.map((l) => { const [filename, sha256] = l.split(/\s+/); return { filename, sha256 }; }) : null;
    const res = await fetch("/api/verify", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ receipt, documents }) });
    const r = await res.json();
    if (!res.ok) { $("status").textContent = r.detail || "Verification failed."; return; }
    $("out").innerHTML = `<div class="verdict ${r.valid ? "ok" : "bad"}">${r.valid ? "Verified." : "Not verified: " + esc(r.reason) + "."}</div>`
      + r.checks.map((c) => `<div class="vcheck"><div>${esc(c.check)}</div><div class="r ${c.ok ? "ok" : "bad"}">${c.ok ? "pass" : "fail"}</div><div>${esc(c.detail)}</div></div>`).join("");
  });
  fetch("/api/info").then((r) => r.json()).then((i) => { $("key").textContent = "Signing public key: " + i.signer_public_key + " · key id " + i.signer_key_id; });
})();
