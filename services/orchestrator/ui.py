DASHBOARD_HTML = """<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>CE-439 Exactly-Once Saga Dashboard</title>
  <style>
    :root {
      --bg: #0f172a; --card: #1e293b; --border: #334155;
      --text: #f8fafc; --muted: #94a3b8; --accent: #38bdf8;
      --ok: #22c55e; --warn: #f59e0b; --err: #ef4444;
    }
    * { box-sizing: border-box; font-family: system-ui, -apple-system, Segoe UI, Roboto, sans-serif; }
    body { margin: 0; background: var(--bg); color: var(--text); padding: 24px; }
    .wrap { max-width: 1100px; margin: 0 auto; }
    header { display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 12px; margin-bottom: 20px; }
    h1 { margin: 0; font-size: 1.4rem; }
    .sub { color: var(--muted); font-size: 0.9rem; margin-top: 4px; }
    .links a { color: var(--accent); text-decoration: none; margin-left: 14px; font-weight: 600; font-size: 0.9rem; }
    .grid { display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 14px; margin-bottom: 18px; }
    .card { background: var(--card); border: 1px solid var(--border); border-radius: 10px; padding: 16px; }
    .card h2 { margin: 0 0 10px; font-size: 0.95rem; color: var(--muted); text-transform: uppercase; letter-spacing: 0.04em; }
    .big { font-size: 1.7rem; font-weight: 700; }
    .row { display: flex; justify-content: space-between; padding: 4px 0; font-size: 0.92rem; border-bottom: 1px solid rgba(51,65,85,0.5); }
    .row:last-child { border-bottom: none; }
    .btns { display: flex; flex-wrap: wrap; gap: 10px; }
    button {
      border: none; border-radius: 8px; padding: 10px 14px; font-weight: 600; cursor: pointer;
      color: #0f172a; background: var(--accent); transition: opacity 0.15s;
    }
    button:hover { opacity: 0.88; }
    button.warn { background: var(--warn); }
    button.err { background: var(--err); color: #fff; }
    button.ok { background: var(--ok); }
    button.ghost { background: #334155; color: var(--text); }
    pre {
      background: #020617; border: 1px solid var(--border); border-radius: 8px;
      padding: 14px; overflow-x: auto; font-size: 0.84rem; line-height: 1.45; margin: 10px 0 0;
      max-height: 320px;
    }
    table { width: 100%; border-collapse: collapse; font-size: 0.85rem; }
    th, td { text-align: left; padding: 8px 6px; border-bottom: 1px solid var(--border); }
    th { color: var(--muted); font-weight: 600; }
    .pill { padding: 2px 8px; border-radius: 999px; font-size: 0.75rem; font-weight: 700; }
    .pill.COMPLETED { background: rgba(34,197,94,0.2); color: #4ade80; }
    .pill.COMPENSATED { background: rgba(245,158,11,0.2); color: #fbbf24; }
    .pill.FAILED { background: rgba(239,68,68,0.2); color: #f87171; }
  </style>
</head>
<body>
<div class="wrap">
  <header>
    <div>
      <h1>CE-439 Exactly-Once Saga Flash-Sale Console</h1>
      <div class="sub">4 Microservices &bull; 4 PostgreSQL DBs &bull; Transactional Outbox &bull; Semantic Locks &bull; Idempotency Keys</div>
    </div>
    <div class="links">
      <a id="jaeger-link" href="#" target="_blank">Jaeger Traces (:16686)</a>
      <a id="prom-link" href="#" target="_blank">Prometheus (:9090)</a>
    </div>
  </header>

  <div class="grid">
    <div class="card">
      <h2>SKU-PHONE (Semantic Lock)</h2>
      <div class="big" id="phone-avail">-</div>
      <div class="sub">Available Qty &bull; Reserved (Locked): <strong id="phone-res">-</strong></div>
    </div>
    <div class="card">
      <h2>Orders Processed</h2>
      <div class="big" id="stat-total">-</div>
      <div class="sub">Completed: <strong id="stat-ok">-</strong> &bull; Compensated: <strong id="stat-comp">-</strong></div>
    </div>
    <div class="card">
      <h2>Safety Guarantees</h2>
      <div class="row"><span>Double Charges</span><strong style="color:var(--ok)">0 (DB Unique + Idem Key)</strong></div>
      <div class="row"><span>In-Flight / Stuck</span><strong id="stat-inflight">-</strong></div>
    </div>
  </div>

  <div class="card" style="margin-bottom:18px;">
    <h2>Live Demo &amp; Fault-Injection Controls</h2>
    <div class="btns">
      <button class="ok" onclick="runCheckout('orchestration')">Buy 1 Phone (Orchestration)</button>
      <button onclick="runCheckout('choreography')">Buy 1 Phone (Choreography)</button>
      <button class="warn" onclick="runDup50()">Replay 50&times; Duplicate Storm</button>
      <button class="warn" onclick="runTimeoutFault()">Inject 3% Payment Timeout (After Charge)</button>
      <button class="err" onclick="runShippingFail()">Inject Shipping Fail (Refund + Release)</button>
      <button class="ghost" onclick="refreshAll()">Refresh State</button>
    </div>
    <pre id="output">Click any button above to run a live distributed Saga transaction or fault test...</pre>
  </div>

  <div class="card">
    <h2>Recent Sagas (orders_db)</h2>
    <table>
      <thead>
        <tr><th>Saga ID</th><th>SKU</th><th>Qty</th><th>Status</th><th>Payment ID</th><th>Shipment ID</th></tr>
      </thead>
      <tbody id="orders-body"></tbody>
    </table>
  </div>
</div>

<script>
document.getElementById("jaeger-link").href = `http://${location.hostname}:16686`;
document.getElementById("prom-link").href = `http://${location.hostname}:9090`;

const out = document.getElementById("output");
function show(obj) {
  out.textContent = typeof obj === "string" ? obj : JSON.stringify(obj, null, 2);
}
function makeId() {
  if (window.crypto && typeof window.crypto.randomUUID === "function") {
    return window.crypto.randomUUID();
  }
  return Date.now().toString(36) + "-" + Math.random().toString(36).slice(2, 10);
}

async function refreshAll() {
  try {
    const [stockResp, dashResp] = await Promise.all([
      fetch("/api/stock/SKU-PHONE"),
      fetch("/api/dashboard"),
    ]);
    if (stockResp.ok) {
      const s = await stockResp.json();
      document.getElementById("phone-avail").textContent = s.available_qty;
      document.getElementById("phone-res").textContent = s.reserved_qty;
    }
    if (dashResp.ok) {
      const d = await dashResp.json();
      document.getElementById("stat-total").textContent = d.counts.total;
      document.getElementById("stat-ok").textContent = d.counts.completed;
      document.getElementById("stat-comp").textContent = d.counts.compensated;
      document.getElementById("stat-inflight").textContent = d.counts.in_flight;
      document.getElementById("orders-body").innerHTML = d.recent.map(o => `
        <tr>
          <td><code>${o.saga_id}</code></td>
          <td>${o.sku}</td>
          <td>${o.qty}</td>
          <td><span class="pill ${o.status}">${o.status}</span></td>
          <td><code>${o.payment_id || "-"}</code></td>
          <td><code>${o.shipment_id || "-"}</code></td>
        </tr>
      `).join("");
    }
  } catch (e) {
    show("Error refreshing dashboard: " + e);
  }
}

async function runCheckout(mode) {
  try {
    const url = mode === "choreography" ? "/choreography/checkout" : "/checkout";
    show(`Sending ${mode} checkout...`);
    const t0 = performance.now();
    const r = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json", "Idempotency-Key": "ui-" + makeId() },
      body: JSON.stringify({ user_id: "ui-user", sku: "SKU-PHONE", qty: 1, amount: 499.99 })
    });
    const data = await r.json();
    data.latency_ms = Math.round(performance.now() - t0);
    show(data);
    refreshAll();
  } catch (e) {
    show("Error: " + e);
  }
}

async function runDup50() {
  try {
    const key = "ui-dup50-" + makeId();
    show(`Firing 50 concurrent duplicate POST /checkout requests with Idempotency-Key: ${key}...`);
    const t0 = performance.now();
    const results = await Promise.all(
      Array.from({ length: 50 }, () =>
        fetch("/checkout", {
          method: "POST",
          headers: { "Content-Type": "application/json", "Idempotency-Key": key },
          body: JSON.stringify({ user_id: "ui-dup50", sku: "SKU-PHONE", qty: 1, amount: 499.99 })
        }).then(r => r.json())
      )
    );
    const uniqueSagas = [...new Set(results.map(x => x.saga_id))];
    const uniquePays = [...new Set(results.map(x => x.payment_id))];
    show({
      test: "50x Concurrent Duplicate Replay",
      total_requests_sent: results.length,
      unique_saga_ids_created: uniqueSagas,
      unique_payment_ids_charged: uniquePays,
      replayed_responses: results.filter(x => x.idempotent_replay).length,
      elapsed_ms: Math.round(performance.now() - t0),
      verdict: uniqueSagas.length === 1 && uniquePays.length === 1 ? "PASS: Exactly-once guaranteed!" : "FAIL"
    });
    refreshAll();
  } catch (e) {
    show("Error: " + e);
  }
}

async function runTimeoutFault() {
  try {
    show("Injecting X-Force-Payment-Fault: timeout_after_charge...");
    const r = await fetch("/checkout", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": "ui-to-" + makeId(),
        "X-Force-Payment-Fault": "timeout_after_charge"
      },
      body: JSON.stringify({ user_id: "ui-timeout", sku: "SKU-PHONE", qty: 1, amount: 499.99 })
    });
    const data = await r.json();
    const log = await fetch(`/sagas/${data.saga_id}/log`).then(x => x.json());
    show({
      outcome: data,
      durable_saga_log_steps: log.map(x => `${x.step} -> ${x.status}`)
    });
    refreshAll();
  } catch (e) {
    show("Error: " + e);
  }
}

async function runShippingFail() {
  try {
    show("Injecting X-Force-Shipping-Fault: fail (expect full refund + stock release)...");
    const r = await fetch("/checkout", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": "ui-shipfail-" + makeId(),
        "X-Force-Shipping-Fault": "fail"
      },
      body: JSON.stringify({ user_id: "ui-comp", sku: "SKU-PHONE", qty: 1, amount: 499.99 })
    });
    const data = await r.json();
    const log = await fetch(`/sagas/${data.saga_id}/log`).then(x => x.json());
    show({
      http_status: r.status,
      outcome: data,
      durable_saga_log_steps: log.map(x => `${x.step} -> ${x.status}`)
    });
    refreshAll();
  } catch (e) {
    show("Error: " + e);
  }
}

refreshAll();
</script>
</body>
</html>
"""
