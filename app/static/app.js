/* Invoice Extraction System — UI only. No extraction logic lives here. */
(() => {
  "use strict";

  const ENDPOINTS = {
    deterministic: "/extract/deterministic",
    llm: "/extract/llm",
  };
  const LABELS = { deterministic: "Deterministic", llm: "LLM" };

  const $ = (id) => document.getElementById(id);
  const el = (tag, cls, text) => {
    const n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text != null) n.textContent = text;
    return n;
  };

  let picked = null;

  /* ---------------- formatting ---------------- */

  const isBlank = (v) => v === null || v === undefined || v === "";

  function num(v) {
    if (isBlank(v)) return null;
    const n = typeof v === "number" ? v : Number(String(v).replace(/,/g, ""));
    return Number.isFinite(n) ? n : null;
  }

  function money(v) {
    const n = num(v);
    if (n === null) return null;
    return n.toLocaleString("en-IN", {
      minimumFractionDigits: 2,
      maximumFractionDigits: 2,
    });
  }

  function qty(v) {
    const n = num(v);
    if (n === null) return null;
    return n.toLocaleString("en-IN", { maximumFractionDigits: 3 });
  }

  function bytes(b) {
    return b < 1024 * 1024
      ? (b / 1024).toFixed(0) + " KB"
      : (b / (1024 * 1024)).toFixed(1) + " MB";
  }

  /** A value cell that shows an explicit "null" rather than an empty gap:
   *  the schema treats "absent" as real information. */
  function val(v, mono) {
    const dd = el("dd", mono ? "m" : null);
    if (isBlank(v)) {
      dd.appendChild(el("span", "null", "null"));
    } else if (typeof v === "boolean") {
      dd.textContent = v ? "Yes" : "No";
    } else {
      dd.textContent = String(v);
    }
    return dd;
  }

  function kv(rows) {
    const dl = el("dl", "kv");
    for (const [k, v, mono] of rows) {
      dl.appendChild(el("dt", null, k));
      dl.appendChild(val(v, mono));
    }
    return dl;
  }

  function section(title, node) {
    const s = el("div", "sec");
    s.appendChild(el("h3", null, title));
    s.appendChild(node);
    return s;
  }

  /* ---------------- file handling ---------------- */

  const drop = $("drop"), fileInput = $("file");

  function setFile(f) {
    if (!f) return;
    if (f.type !== "application/pdf" && !/\.pdf$/i.test(f.name)) {
      showErr("That file is not a PDF.");
      return;
    }
    picked = f;
    showErr(null);
    $("fname").textContent = f.name;
    $("fsize").textContent = bytes(f.size);
    $("dropIdle").hidden = true;
    $("dropFile").hidden = false;
    drop.classList.add("has");
    $("submit").disabled = false;
  }

  function clearFile() {
    picked = null;
    fileInput.value = "";
    $("dropIdle").hidden = false;
    $("dropFile").hidden = true;
    drop.classList.remove("has");
    $("submit").disabled = true;
    $("results").hidden = true;
    $("results").replaceChildren();
  }

  function showErr(msg) {
    const p = $("formErr");
    p.textContent = msg || "";
    p.hidden = !msg;
  }

  drop.addEventListener("click", (e) => {
    if (e.target.id !== "clear") fileInput.click();
  });
  drop.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") { e.preventDefault(); fileInput.click(); }
  });
  fileInput.addEventListener("change", () => setFile(fileInput.files[0]));
  $("clear").addEventListener("click", (e) => { e.stopPropagation(); clearFile(); });

  ["dragenter", "dragover"].forEach((ev) =>
    drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add("over"); })
  );
  ["dragleave", "drop"].forEach((ev) =>
    drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove("over"); })
  );
  drop.addEventListener("drop", (e) => setFile(e.dataTransfer.files[0]));

  /* ---------------- submit ---------------- */

  async function callOne(method, file) {
    const body = new FormData();
    body.append("file", file);
    const started = performance.now();
    let res;
    try {
      res = await fetch(ENDPOINTS[method], { method: "POST", body });
    } catch (e) {
      return { method, ok: false, error: "Network error — is the server running?", elapsed: 0 };
    }
    const elapsed = Math.round(performance.now() - started);

    if (res.status === 404) {
      return {
        method, ok: false, elapsed,
        error: "This build exposes no " + LABELS[method] + " endpoint (404).",
      };
    }
    let data = null;
    try { data = await res.json(); } catch { /* non-JSON body */ }

    if (!res.ok) {
      const msg = data && (data.message || data.detail)
        ? (data.code ? data.code + ": " : "") + (data.message || JSON.stringify(data.detail))
        : "Request failed (HTTP " + res.status + ").";
      return { method, ok: false, elapsed, error: msg };
    }
    return { method, ok: true, elapsed, data };
  }

  $("form").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (!picked) return;

    const choice = document.querySelector('input[name="method"]:checked').value;
    const methods = choice === "both" ? ["deterministic", "llm"] : [choice];

    const btn = $("submit");
    btn.disabled = true;
    btn.classList.add("busy");
    btn.textContent = "Extracting…";
    showErr(null);

    const results = await Promise.all(methods.map((m) => callOne(m, picked)));

    btn.classList.remove("busy");
    btn.textContent = "Extract Invoice";
    btn.disabled = false;
    render(results);
  });

  /* ---------------- render ---------------- */

  function render(results) {
    const host = $("results");
    const cols = el("div", "cols" + (results.length > 1 ? " two" : ""));
    results.forEach((r) => cols.appendChild(panel(r)));
    host.replaceChildren(cols);
    host.hidden = false;
    host.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  function panel(r) {
    const box = el("div", "res");

    const hd = el("div", "res-hd");
    hd.appendChild(el("h2", null, LABELS[r.method]));

    if (!r.ok) {
      hd.appendChild(el("span", "badge bad", "unavailable"));
      box.appendChild(hd);
      const body = el("div", "res-body");
      body.appendChild(el("p", "err", r.error));
      box.appendChild(body);
      return box;
    }

    const d = r.data;
    const meta = d.meta || {};
    const issues = d.validation || [];
    const errs = issues.filter((i) => i.severity === "error").length;
    const warns = issues.filter((i) => i.severity === "warning").length;

    hd.appendChild(
      errs ? el("span", "badge bad", errs + " error" + (errs > 1 ? "s" : ""))
           : warns ? el("span", "badge warn", warns + " warning" + (warns > 1 ? "s" : ""))
                   : el("span", "badge ok", "validated")
    );
    const ms = meta.duration_ms != null ? meta.duration_ms : r.elapsed;
    hd.appendChild(el("span", "stat",
      ms + " ms · " + (meta.page_count || 0) + "p · " + (meta.text_source || "—")));
    box.appendChild(hd);

    const body = el("div", "res-body");
    const inv = (d.invoices || [])[0];

    if (!inv) {
      body.appendChild(el("p", "empty", "No invoice was recovered from this document."));
    } else {
      body.appendChild(section("Invoice", invoiceKV(inv.invoice || {})));

      const pair = el("div", "pair");
      pair.appendChild(section("Seller", partyKV(inv.seller || {})));
      pair.appendChild(section("Buyer", partyKV(inv.buyer || {})));
      body.appendChild(pair);

      if (inv.consignee) body.appendChild(section("Consignee", partyKV(inv.consignee)));

      body.appendChild(section("Line items", itemsTable(inv.items || [])));
      body.appendChild(section("Taxes", taxTable(inv.taxes || {})));
      body.appendChild(section("Totals", totals(inv.totals || {})));

      if (hasAny(inv.transport)) body.appendChild(section("Transport", transportKV(inv.transport)));
      if (hasAny(inv.bank_details)) body.appendChild(section("Bank", bankKV(inv.bank_details)));
    }

    body.appendChild(section("Validation", validation(issues, meta.warnings || [])));
    box.appendChild(body);
    box.appendChild(rawJSON(d, r.method, meta.filename));
    return box;
  }

  const hasAny = (o) => o && Object.values(o).some((v) => !isBlank(v));

  function invoiceKV(i) {
    const po = i.purchase_order || {};
    const rows = [
      ["Number", i.number, true],
      ["Date", i.date ? i.date + (i.date_raw ? "  (" + i.date_raw + ")" : "") : null],
      ["Type", i.document_type || i.document_title],
      ["Currency", i.currency],
      ["Place of supply", i.place_of_supply],
      ["Reverse charge", i.reverse_charge],
    ];
    if (!isBlank(po.number)) rows.push(["PO number", po.number, true]);
    if (!isBlank(po.date)) rows.push(["PO date", po.date]);
    return kv(rows);
  }

  const partyKV = (p) => kv([
    ["Name", p.name],
    ["Address", p.address],
    ["GSTIN", p.gstin, true],
    ["PAN", p.pan, true],
    ["State", p.state ? p.state + (p.state_code ? " (" + p.state_code + ")" : "") : null],
    ["Email", p.email],
    ["Phone", p.phone],
  ]);

  const transportKV = (t) => kv([
    ["Vehicle", t.vehicle_number, true],
    ["E-way bill", t.eway_bill_number, true],
    ["Transporter", t.transporter_name],
    ["LR / RR", t.lr_rr_number, true],
    ["From", t.dispatched_from],
    ["Destination", t.destination],
    ["Via", t.dispatched_through],
    ["Distance", t.distance],
  ]);

  const bankKV = (b) => kv([
    ["Bank", b.bank_name],
    ["Account", b.account_number, true],
    ["IFSC", b.ifsc, true],
    ["Branch", b.branch],
  ]);

  function itemsTable(items) {
    if (!items.length) return el("p", "empty", "No line items found.");
    const cols = [
      ["#", "serial_number", "n"],
      ["Description", "description", ""],
      ["HSN/SAC", "hsn_sac", ""],
      ["Qty", "quantity", "n"],
      ["Unit", "unit", ""],
      ["Rate", "rate", "n"],
      ["Amount", "amount", "n"],
    ];
    const t = el("table");
    const tr = el("tr");
    cols.forEach(([label, , cls]) => tr.appendChild(el("th", cls, label)));
    const thead = el("thead"); thead.appendChild(tr); t.appendChild(thead);

    const tb = el("tbody");
    items.forEach((it) => {
      const row = el("tr");
      cols.forEach(([, key, cls]) => {
        const raw = it[key];
        let text;
        if (key === "quantity") text = qty(raw);
        else if (key === "rate" || key === "amount") text = money(raw);
        else text = isBlank(raw) ? null : String(raw);
        const td = el("td", cls);
        if (text === null) td.appendChild(el("span", "null", "—"));
        else td.textContent = text;
        row.appendChild(td);
      });
      tb.appendChild(row);
    });
    t.appendChild(tb);
    const wrap = el("div", "scroll"); wrap.appendChild(t);
    return wrap;
  }

  function taxTable(tx) {
    const parts = [
      ["CGST", tx.cgst], ["SGST", tx.sgst], ["IGST", tx.igst],
      ["Cess", tx.compensation_cess], ["TCS", tx.tcs],
    ].filter(([, c]) => c && (!isBlank(c.rate) || !isBlank(c.amount)));

    if (!parts.length && isBlank(tx.total_tax)) return el("p", "empty", "No tax lines found.");

    const t = el("table");
    const hr = el("tr");
    ["Component", "Rate %", "Amount"].forEach((h, i) =>
      hr.appendChild(el("th", i ? "n" : "", h)));
    const thead = el("thead"); thead.appendChild(hr); t.appendChild(thead);

    const tb = el("tbody");
    parts.forEach(([name, c]) => {
      const row = el("tr");
      row.appendChild(el("td", null, name));
      const r = el("td", "n");
      const rv = num(c.rate);
      if (rv === null) r.appendChild(el("span", "null", "—")); else r.textContent = rv;
      row.appendChild(r);
      const a = el("td", "n");
      const av = money(c.amount);
      if (av === null) a.appendChild(el("span", "null", "—")); else a.textContent = av;
      row.appendChild(a);
      tb.appendChild(row);
    });
    if (!isBlank(tx.total_tax)) {
      const row = el("tr");
      row.appendChild(el("td", null, "Total tax"));
      row.appendChild(el("td", "n", ""));
      row.appendChild(el("td", "n", money(tx.total_tax) || "—"));
      tb.appendChild(row);
    }
    t.appendChild(tb);
    const wrap = el("div", "scroll"); wrap.appendChild(t);
    return wrap;
  }

  function totals(t) {
    const box = el("div");
    const tiles = el("div", "tot");
    const spec = [
      ["Taxable", t.taxable_amount != null ? t.taxable_amount : t.subtotal, ""],
      ["Round off", t.round_off, ""],
      ["Grand total", t.grand_total, "grand"],
    ];
    spec.forEach(([label, v, cls]) => {
      if (isBlank(v) && cls !== "grand") return;
      const tile = el("div", "tile" + (cls ? " " + cls : ""));
      tile.appendChild(el("div", "lab", label));
      const m = money(v);
      const value = el("div", "val");
      if (m === null) value.appendChild(el("span", "null", "null"));
      else value.textContent = m;
      tile.appendChild(value);
      tiles.appendChild(tile);
    });
    box.appendChild(tiles);
    if (!isBlank(t.amount_in_words)) box.appendChild(el("div", "words", t.amount_in_words));
    return box;
  }

  function validation(issues, warnings) {
    if (!issues.length && !warnings.length)
      return el("p", "empty", "All financial checks reconciled. No warnings.");
    const box = el("div");
    issues.forEach((i) => {
      const d = el("div", "issue " + (i.severity || "warning"));
      d.appendChild(el("span", "tag", i.severity || "warning"));
      d.appendChild(el("span", null, i.message || i.check));
      if (!isBlank(i.expected) || !isBlank(i.found)) {
        d.appendChild(el("span", "num",
          "exp " + (money(i.expected) || "—") + " · got " + (money(i.found) || "—")));
      }
      box.appendChild(d);
    });
    warnings.forEach((w) => {
      const d = el("div", "issue info");
      d.appendChild(el("span", "tag", "note"));
      d.appendChild(el("span", null, w));
      box.appendChild(d);
    });
    return box;
  }

  /* ---------------- raw json ---------------- */

  function rawJSON(data, method, filename) {
    const text = JSON.stringify(data, null, 2);
    const det = el("details", "raw");
    const sum = el("summary");
    sum.appendChild(el("span", null, "Raw JSON"));

    const acts = el("div", "raw-acts");
    const copy = el("button", "mini", "Copy JSON");
    copy.type = "button";
    copy.addEventListener("click", async (e) => {
      e.preventDefault(); e.stopPropagation();
      try {
        await navigator.clipboard.writeText(text);
      } catch {
        const ta = document.createElement("textarea");
        ta.value = text; document.body.appendChild(ta);
        ta.select(); document.execCommand("copy"); ta.remove();
      }
      copy.textContent = "Copied";
      setTimeout(() => (copy.textContent = "Copy JSON"), 1200);
    });

    const dl = el("button", "mini", "Download JSON");
    dl.type = "button";
    dl.addEventListener("click", (e) => {
      e.preventDefault(); e.stopPropagation();
      const base = (filename || "invoice").replace(/\.pdf$/i, "");
      const url = URL.createObjectURL(new Blob([text], { type: "application/json" }));
      const a = document.createElement("a");
      a.href = url; a.download = base + "." + method + ".json";
      document.body.appendChild(a); a.click(); a.remove();
      URL.revokeObjectURL(url);
    });

    acts.append(copy, dl);
    sum.appendChild(acts);
    det.appendChild(sum);
    det.appendChild(el("pre", "json", text));
    return det;
  }

  /* ---------------- health ---------------- */

  fetch("/health")
    .then((r) => (r.ok ? r.json() : null))
    .then((h) => {
      if (!h) return;
      $("hdMeta").textContent =
        "ocr: " + (h.ocr_engine || "none") +
        " · max " + h.max_pages + "p / " + bytes(h.max_upload_bytes);
    })
    .catch(() => { $("hdMeta").textContent = "server unreachable"; });
})();
