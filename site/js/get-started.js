/* Onboarding: 1 create store (POST /api/signup) -> 2 upload inventory (POST /upload, then /uploads/{id}/publish) -> 3 preview. */
(function () {
  "use strict";
  var $ = function (id) { return document.getElementById(id); };
  var reduce = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  var schema = {
    columns: ["store_id", "store_name", "zip", "sku", "name", "size", "price", "currency", "stock", "updated_at", "category", "attributes", "color", "gender", "brand"],
    required: ["sku", "name", "price", "currency", "stock"],
    currencies: ["USD", "EUR", "GBP", "CAD", "AUD", "MXN", "JPY"],
    genders: ["men", "women", "kids", "unisex"],
    max_bytes: 2 * 1024 * 1024
  };
  var FILE_REQUIRED = ["sku", "name", "price", "currency", "stock"]; // store_id, store_name, updated_at are filled in for the merchant
  var state = { store: "", zip: "", csrf: "", rows: [], valid: [], file: null, total: 0 };

  fetch("/api/schema").then(function (r) { return r.json(); }).then(function (s) {
    schema = s; buildTemplate();
  }).catch(function () { buildTemplate(); });

  /* ---------------- stepper ---------------- */
  function showStep(n) {
    var current = document.querySelector(".panel:not([hidden])");
    var next = $("panel-" + n);
    function swap() {
      if (current) { current.hidden = true; current.classList.remove("leaving"); }
      next.hidden = false;
      var items = document.querySelectorAll("#stepper li");
      items.forEach(function (li) {
        var i = Number(li.dataset.step);
        li.classList.toggle("done", i < n);
        if (i === n) li.setAttribute("aria-current", "step"); else li.removeAttribute("aria-current");
      });
      window.scrollTo(0, 0);
      $("h-" + n).focus({ preventScroll: true });
    }
    if (current && !reduce) { current.classList.add("leaving"); setTimeout(swap, 200); } else swap();
  }

  /* ---------------- step 1: create store ---------------- */
  var fields = ["store_name", "address", "email", "password"];
  var checks = {
    store_name: function (v) { return v.trim() ? "" : "Enter your store's name."; },
    address: function (v) {
      if (!v.trim()) return "Enter your store's street address.";
      return zipFrom(v) ? "" : "Add your zip code to the address, like 02116, so nearby shoppers can find you.";
    },
    email: function (v) { return /^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(v.trim()) ? "" : "Enter an email address like name@shop.com."; },
    password: function (v) { return v.length >= 8 ? "" : "Use at least 8 characters."; }
  };
  function zipFrom(addr) { var m = addr.match(/\b\d{5}(?:-\d{4})?\b/g); return m ? m[m.length - 1].slice(0, 5) : ""; }
  function setError(name, msg) {
    var input = $(name), out = $("e-" + name);
    out.textContent = msg || "";
    if (msg) input.setAttribute("aria-invalid", "true"); else input.removeAttribute("aria-invalid");
    return !msg;
  }
  fields.forEach(function (name) {
    var input = $(name);
    input.addEventListener("blur", function () { if (input.value) setError(name, checks[name](input.value)); });
    input.addEventListener("input", function () { if (input.getAttribute("aria-invalid")) setError(name, checks[name](input.value)); });
  });

  $("form-store").addEventListener("submit", function (e) {
    e.preventDefault();
    $("e-form").textContent = "";
    var firstBad = null;
    fields.forEach(function (name) { if (!setError(name, checks[name]($(name).value)) && !firstBad) firstBad = name; });
    if (firstBad) { $(firstBad).focus(); return; }
    var btn = $("btn-continue");
    btn.disabled = true; btn.textContent = "Creating your store…"; btn.setAttribute("aria-busy", "true");
    var body = {
      store_name: $("store_name").value.trim(), address: $("address").value.trim(), zip: zipFrom($("address").value),
      email: $("email").value.trim(), password: $("password").value
    };
    fetch("/api/signup", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) })
      .then(function (r) { return r.json().then(function (j) { return { ok: r.ok, j: j }; }); })
      .then(function (res) {
        if (!res.ok) {
          var f = res.j.field === "zip" ? "address" : res.j.field;
          if (f && $("e-" + f)) { setError(f, res.j.error); $(f).focus(); } else $("e-form").textContent = res.j.error || "Something went wrong. Try again.";
          return;
        }
        state.store = body.store_name; state.zip = body.zip;
        return fetch("/api/session").then(function (r) { return r.json(); }).then(function (s) {
          state.csrf = s.csrf; buildTemplate(); showStep(2);
        });
      })
      .catch(function () { $("e-form").textContent = "We couldn't reach Onshelf. Check your connection and try again."; })
      .then(function () { btn.disabled = false; btn.textContent = "Continue"; btn.removeAttribute("aria-busy"); });
  });

  /* ---------------- step 2: pick + parse a CSV ---------------- */
  function buildTemplate() {
    var example = { zip: state.zip || "02116", sku: "TR-9-BLK", name: "Trail runner", size: "9", price: "129.00", currency: "USD", stock: "3",
      category: "footwear", attributes: "trail,waterproof", color: "black", gender: "unisex", brand: "Corner Run" };
    var csv = schema.columns.join(",") + "\n" + schema.columns.map(function (c) { return quote(example[c] || ""); }).join(",") + "\n";
    var link = $("template-link");
    if (link.dataset.url) URL.revokeObjectURL(link.dataset.url);
    link.dataset.url = URL.createObjectURL(new Blob([csv], { type: "text/csv" }));
    link.href = link.dataset.url;
  }
  function quote(v) { return /[",\n]/.test(v) ? '"' + v.replace(/"/g, '""') + '"' : v; }

  function parseCSV(text) {
    var rows = [], row = [], cell = "", q = false, i = 0;
    if (text.charCodeAt(0) === 0xFEFF) text = text.slice(1);
    for (; i < text.length; i++) {
      var c = text[i];
      if (q) {
        if (c === '"') { if (text[i + 1] === '"') { cell += '"'; i++; } else q = false; } else cell += c;
      } else if (c === '"') q = true;
      else if (c === ",") { row.push(cell); cell = ""; }
      else if (c === "\n" || c === "\r") { if (c === "\r" && text[i + 1] === "\n") i++; row.push(cell); rows.push(row); row = []; cell = ""; }
      else cell += c;
    }
    if (cell !== "" || row.length) { row.push(cell); rows.push(row); }
    return rows;
  }

  function analyze(text) {
    var grid = parseCSV(text);
    var header = (grid.shift() || []).map(function (h) { return h.trim().toLowerCase(); });
    var missing = FILE_REQUIRED.filter(function (c) { return header.indexOf(c) < 0; });
    if (missing.length) return { error: 'This file is missing a "' + missing[0] + '" column. Download the CSV template to see the format.' };
    var currencies = {}, genders = {};
    schema.currencies.forEach(function (c) { currencies[c] = 1; });
    schema.genders.forEach(function (g) { genders[g] = 1; });
    var seen = {}, rows = [], valid = [], problems = [];
    grid.forEach(function (cells, idx) {
      if (!cells.some(function (c) { return c.trim(); })) return;
      var r = {};
      header.forEach(function (h, i) { r[h] = (cells[i] || "").trim(); });
      r._row = idx + 2; // header is row 1
      rows.push(r);
      var n = r._row, p = null, price = Number(r.price), stock = r.stock;
      if (!r.sku) p = ["is missing a SKU", "Add a code that is unique to this product."];
      else if (!r.name) p = ["is missing a product name", "Add the name shoppers would search for."];
      else if (!r.price) p = ["is missing a price", "Add a price like 12.99."];
      else if (isNaN(price)) p = ['has a price that isn\'t a number ("' + r.price + '")', "Use digits only, like 12.99."];
      else if (!(price > 0)) p = ["has a price of 0 or less", "Prices must be above 0."];
      else if (!currencies[(r.currency || "").toUpperCase()]) p = [r.currency ? 'has an unknown currency ("' + r.currency + '")' : "is missing a currency", "Use a 3-letter code like USD."];
      else if (!/^\d+$/.test(stock)) p = [stock ? 'has a stock count that isn\'t a whole number ("' + stock + '")' : "is missing a stock count", "Use a whole number like 4. Use 0 if you're sold out."];
      else if (r.gender && !genders[r.gender.toLowerCase()]) p = ['has an unknown gender ("' + r.gender + '")', "Use men, women, kids or unisex, or leave it blank."];
      else {
        var key = r.sku + "|" + (r.size || "");
        if (seen[key]) p = ["repeats SKU " + r.sku + (r.size ? " in size " + r.size : ""), "Each SKU and size can appear once."];
        seen[key] = 1;
      }
      if (p) problems.push({ row: n, what: p[0], fix: p[1] }); else valid.push(r);
    });
    return { rows: rows, valid: valid, problems: problems };
  }

  var fileInput = $("file"), zone = $("dropzone");
  $("btn-choose").addEventListener("click", function (e) { e.stopPropagation(); fileInput.click(); });
  $("btn-change").addEventListener("click", function () { resetPick(); $("btn-choose").focus(); });
  zone.addEventListener("click", function () { fileInput.click(); });
  ["dragenter", "dragover"].forEach(function (t) { zone.addEventListener(t, function (e) { e.preventDefault(); zone.classList.add("over"); }); });
  ["dragleave", "drop"].forEach(function (t) { zone.addEventListener(t, function (e) { e.preventDefault(); zone.classList.remove("over"); }); });
  zone.addEventListener("drop", function (e) { if (e.dataTransfer.files[0]) handleFile(e.dataTransfer.files[0]); });
  fileInput.addEventListener("change", function () { if (fileInput.files[0]) handleFile(fileInput.files[0]); fileInput.value = ""; });

  function resetPick() {
    state.file = null; $("review").hidden = true; $("pick").hidden = false; $("e-file").textContent = ""; $("e-upload").textContent = "";
  }
  function fileError(msg) { $("e-file").textContent = msg; }

  function handleFile(file) {
    $("e-file").textContent = "";
    if (!/\.csv$/i.test(file.name) && file.type !== "text/csv") return fileError("That isn't a CSV file. Export your inventory as CSV and choose it again.");
    if (file.size > schema.max_bytes) return fileError("That file is over " + Math.round(schema.max_bytes / 1048576) + " MB. Remove rows or columns you don't need and try again.");
    file.arrayBuffer().then(function (buf) {
      var text;
      try { text = new TextDecoder("utf-8", { fatal: true }).decode(buf); }
      catch (e) { return fileError("We couldn't read that file. Save it as CSV UTF-8 and choose it again."); }
      var a = analyze(text);
      if (a.error) return fileError(a.error);
      if (!a.rows.length) return fileError("That file has no products in it. Add a row for each product and choose it again.");
      state.file = file; state.rows = a.rows; state.valid = a.valid; state.total = a.rows.length;
      renderReview(file.name, a);
    });
  }

  function renderReview(name, a) {
    var n = a.rows.length;
    $("count").textContent = n.toLocaleString() + (n === 1 ? " product found" : " products found");
    $("filename").textContent = name;
    var body = $("preview"); body.textContent = "";
    a.rows.slice(0, 5).forEach(function (r) {
      var tr = document.createElement("tr");
      [r.sku, r.name, r.size || "-", r.price, r.stock].forEach(function (v, i) {
        var td = document.createElement("td"); td.textContent = v; if (i > 2) td.className = "r"; tr.appendChild(td);
      });
      body.appendChild(tr);
    });
    $("more").textContent = n > 5 ? "Showing the first 5 rows." : "";
    var box = $("problems"), list = $("problems-list");
    list.textContent = "";
    box.querySelectorAll(".hint").forEach(function (h) { h.remove(); });
    if (a.problems.length) {
      var k = a.problems.length;
      $("problems-h").textContent = k + (k === 1 ? " row needs attention" : " rows need attention");
      var hint = document.createElement("p"); hint.className = "hint";
      hint.textContent = "Rows with problems are skipped. Fix them in your file and choose it again, or upload without them.";
      box.insertBefore(hint, list);
      a.problems.slice(0, 8).forEach(function (p) {
        var li = document.createElement("li");
        li.appendChild(document.createTextNode("Row " + p.row + " " + p.what + ". "));
        var s = document.createElement("span"); s.textContent = p.fix; li.appendChild(s); list.appendChild(li);
      });
      if (k > 8) { var more = document.createElement("li"); more.textContent = "And " + (k - 8) + " more."; list.appendChild(more); }
      box.hidden = false;
    } else box.hidden = true;
    var up = $("btn-upload");
    up.disabled = !a.valid.length;
    $("e-upload").textContent = a.valid.length ? "" : "None of these rows can be uploaded yet. Fix the problems above and choose the file again.";
    $("pick").hidden = true; $("review").hidden = false;
    $("count").parentNode.scrollIntoView({ block: "nearest" });
  }

  /* ---------------- upload: validate (existing /upload) then publish (existing /uploads/{id}/publish) ---------------- */
  $("btn-upload").addEventListener("click", function () {
    var btn = $("btn-upload"), err = $("e-upload");
    err.textContent = "";
    btn.disabled = true; btn.textContent = "Uploading inventory…"; btn.setAttribute("aria-busy", "true");
    var fd = new FormData();
    fd.append("csrf", state.csrf); fd.append("stamp_now", "1"); fd.append("file", state.file, state.file.name);
    var fail = function (m) { throw new Error(m); };
    fetch("/upload", { method: "POST", body: fd })
      .then(function (r) {
        if (/\/login/.test(r.url)) fail("Your session ended. Log in to finish uploading.");
        var m = r.url.match(/\/uploads\/(\d+)$/);
        if (!m) {
          var e = new URL(r.url).searchParams.get("error");
          fail(e || "We couldn't upload that file. Try again.");
        }
        var pf = new URLSearchParams({ csrf: state.csrf });
        return fetch("/uploads/" + m[1] + "/publish", { method: "POST", body: pf });
      })
      .then(function (r) {
        var m = r.url.match(/[?&]published=(\d+)/);
        if (!m) fail(new URL(r.url).searchParams.get("error") || "We couldn't publish your inventory. Try again.");
        finish(Number(m[1]));
      })
      .catch(function (e) {
        err.textContent = e instanceof TypeError ? "We couldn't reach Onshelf. Check your connection and try again." : e.message;
        btn.disabled = false;
      })
      .then(function () { btn.textContent = "Upload inventory"; btn.removeAttribute("aria-busy"); });
  });

  /* ---------------- step 3 ---------------- */
  function money(price, cur) {
    var p = Number(price), whole = Math.round(p) === p;
    try { return new Intl.NumberFormat("en-US", { style: "currency", currency: (cur || "USD").toUpperCase(), minimumFractionDigits: whole ? 0 : 2 }).format(p); }
    catch (e) { return price + " " + cur; }
  }
  function finish(published) {
    var row = state.valid.filter(function (r) { return Number(r.stock) > 0; })[0] || state.valid[0];
    var skipped = Math.max(0, state.total - published);
    $("done-summary").textContent = published.toLocaleString() + (published === 1 ? " product is" : " products are") +
      " now searchable in AI shopping chats." + (skipped ? " " + skipped + (skipped === 1 ? " row with a problem was" : " rows with problems were") + " skipped." : "");
    var ph = $("final-phone"), label = row.name + (row.size ? ", size " + row.size : "");
    var inStock = Number(row.stock) > 0;
    ph.querySelector(".typed").textContent = "Where can I get " + (row.name.charAt(0).toLowerCase() + row.name.slice(1)) + (row.size ? " in size " + row.size : "") + " near me?";
    ph.querySelector(".msg-ai").textContent = inStock ? state.store + " has it in stock nearby." : state.store + " carries it, but it's out of stock right now.";
    ph.querySelector(".store-name").textContent = state.store;
    ph.querySelector(".store-line span").textContent = label;
    ph.querySelector(".price").textContent = money(row.price, row.currency);
    var badge = ph.querySelector(".badge");
    badge.hidden = !inStock; ph.querySelector(".count").textContent = row.stock;
    ph.querySelector(".sold-note").textContent = inStock ? "" : "Out of stock";
    ph.setAttribute("aria-label", "A phone showing an AI chat. " + ph.querySelector(".msg-ai").textContent + " " + label + ", " + money(row.price, row.currency) + (inStock ? ", " + row.stock + " in stock." : "."));
    showStep(3);
  }
})();
