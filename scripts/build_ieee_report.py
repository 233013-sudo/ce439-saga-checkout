"""Generate the IEEE-format 12-20 page CE-439 CEP Final Report (HTML + PDF)."""

from __future__ import annotations

import base64
import csv
import mimetypes
import os
import re
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
FIGURES = DOCS / "figures"
HTML_PATH = DOCS / "CE439_CEP_IEEE_Report.html"
PDF_PATH = DOCS / "CE439_CEP_IEEE_Report.pdf"


def img_data_uri(filename: str) -> str:
    path = FIGURES / filename
    mime, _ = mimetypes.guess_type(str(path))
    data = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime or 'image/png'};base64,{data}"


def load_campaign_rows() -> list[dict[str, str]]:
    with open(ROOT / "results" / "campaign_summary.csv", encoding="utf-8") as f:
        return list(csv.DictReader(f))


def build_campaign_svg(rows: list[dict[str, str]]) -> str:
    labels = {
        "0_baseline_same_az": "0. Same-AZ Baseline",
        "1_fault_cross_az_netem_110ms": "1. Cross-AZ 110ms",
        "2_fault_cross_az_packet_loss_5pct": "2. 5% Packet Loss",
        "3_fault_ambiguous_payment_timeout": "3. 3% Pay Timeout",
        "4_fault_orchestrator_kill_recovery": "4. Kill + Recovery",
        "5_fault_50x_duplicate_replay_storm": "5. 50x Replay Storm",
        "6_fault_20x_traffic_spike": "6. 20x Load Spike",
        "cmp_orchestration_cross_az": "Cmp: Orchestration",
        "cmp_choreography_cross_az": "Cmp: Choreography",
    }
    max_p99 = 6000.0
    chart_h = 340
    bar_y0 = 28
    row_h = 32
    left_w = 150
    bar_max_w = 320

    parts = [
        f'<svg viewBox="0 0 560 {chart_h}" xmlns="http://www.w3.org/2000/svg" style="width:100%;height:auto;font-family:Times New Roman,serif;">',
        '<rect x="0" y="0" width="560" height="340" fill="#ffffff" stroke="#cbd5e1" stroke-width="1"/>',
        '<text x="280" y="18" text-anchor="middle" font-size="11" font-weight="bold" fill="#0f172a">Measured p50 vs. p99 Latency Across All Fault Scenarios (n = 5 runs each)</text>',
    ]
    for tick in (0, 1500, 3000, 4500, 6000):
        x = left_w + (tick / max_p99) * bar_max_w
        parts.append(f'<line x1="{x:.1f}" y1="{bar_y0}" x2="{x:.1f}" y2="{bar_y0 + len(rows)*row_h}" stroke="#e2e8f0" stroke-width="1"/>')
        parts.append(f'<text x="{x:.1f}" y="{bar_y0 + len(rows)*row_h + 13}" text-anchor="middle" font-size="9" fill="#475569">{tick} ms</text>')

    for idx, r in enumerate(rows):
        y = bar_y0 + idx * row_h + 4
        p50 = float(r["p50_ms_mean"])
        p99 = float(r["p99_ms_mean"])
        rps = float(r["throughput_rps_mean"])
        w50 = max(2.0, min(bar_max_w, (p50 / max_p99) * bar_max_w))
        w99 = max(2.0, min(bar_max_w, (p99 / max_p99) * bar_max_w))
        name = labels.get(r["scenario"], r["scenario"])
        parts.append(f'<text x="{left_w - 6}" y="{y + 15}" text-anchor="end" font-size="9.5" fill="#1e293b">{name}</text>')
        parts.append(f'<rect x="{left_w}" y="{y + 1}" width="{w50:.1f}" height="9" fill="#0284c7" rx="1"/>')
        parts.append(f'<rect x="{left_w}" y="{y + 12}" width="{w99:.1f}" height="9" fill="#dc2626" rx="1"/>')
        parts.append(f'<text x="{left_w + w99 + 5:.1f}" y="{y + 19}" font-size="8.5" fill="#334155">{p99:.0f}ms ({rps:.1f} rps)</text>')

    parts.append('<rect x="370" y="29" width="10" height="8" fill="#0284c7"/><text x="384" y="36" font-size="9" fill="#0f172a">p50 Mean</text>')
    parts.append('<rect x="445" y="29" width="10" height="8" fill="#dc2626"/><text x="459" y="36" font-size="9" fill="#0f172a">p99 Mean</text>')
    parts.append("</svg>")
    return "\n".join(parts)


ARCH_SVG = """<svg viewBox="0 0 640 285" xmlns="http://www.w3.org/2000/svg" style="width:100%;height:auto;font-family:Times New Roman,serif;">
  <rect x="0" y="0" width="640" height="285" fill="#ffffff" stroke="#cbd5e1" stroke-width="1"/>
  <rect x="14" y="14" width="275" height="210" fill="#f8fafc" stroke="#0284c7" stroke-width="1.5" stroke-dasharray="4,2" rx="4"/>
  <text x="24" y="30" font-size="10.5" font-weight="bold" fill="#0369a1">AZ-1 (az1_net: 172.28.1.0/24)</text>

  <rect x="350" y="14" width="276" height="210" fill="#f8fafc" stroke="#7c3aed" stroke-width="1.5" stroke-dasharray="4,2" rx="4"/>
  <text x="360" y="30" font-size="10.5" font-weight="bold" fill="#6d28d9">AZ-2 (az2_net: 172.28.2.0/24)</text>

  <!-- AZ-1 nodes -->
  <rect x="30" y="45" width="130" height="58" fill="#e0f2fe" stroke="#0284c7" rx="4"/>
  <text x="95" y="63" text-anchor="middle" font-size="10" font-weight="bold" fill="#0f172a">Orchestrator (:8000)</text>
  <text x="95" y="77" text-anchor="middle" font-size="8.5" fill="#334155">Saga Log + Outbox Relay</text>
  <text x="95" y="90" text-anchor="middle" font-size="8.5" fill="#334155">Crash Recovery + Web UI</text>

  <rect x="175" y="45" width="102" height="58" fill="#dbeafe" stroke="#1d4ed8" rx="4"/>
  <text x="226" y="66" text-anchor="middle" font-size="10" font-weight="bold" fill="#0f172a">orders_db</text>
  <text x="226" y="80" text-anchor="middle" font-size="8" fill="#334155">orders, saga_log,</text>
  <text x="226" y="92" text-anchor="middle" font-size="8" fill="#334155">outbox (PG 16)</text>

  <rect x="30" y="142" width="130" height="58" fill="#e0f2fe" stroke="#0284c7" rx="4"/>
  <text x="95" y="160" text-anchor="middle" font-size="10" font-weight="bold" fill="#0f172a">Inventory (:8001)</text>
  <text x="95" y="174" text-anchor="middle" font-size="8.5" fill="#334155">Semantic Locks (HELD/</text>
  <text x="95" y="187" text-anchor="middle" font-size="8.5" fill="#334155">CONFIRMED/RELEASED)</text>

  <rect x="175" y="142" width="102" height="58" fill="#dbeafe" stroke="#1d4ed8" rx="4"/>
  <text x="226" y="163" text-anchor="middle" font-size="10" font-weight="bold" fill="#0f172a">inventory_db</text>
  <text x="226" y="177" text-anchor="middle" font-size="8" fill="#334155">items, reservations,</text>
  <text x="226" y="189" text-anchor="middle" font-size="8" fill="#334155">idempotency_keys</text>

  <!-- AZ-2 nodes -->
  <rect x="366" y="45" width="130" height="58" fill="#ede9fe" stroke="#7c3aed" rx="4"/>
  <text x="431" y="63" text-anchor="middle" font-size="10" font-weight="bold" fill="#0f172a">Payment (:8002)</text>
  <text x="431" y="77" text-anchor="middle" font-size="8.5" fill="#334155">Idempotency Keys +</text>
  <text x="431" y="90" text-anchor="middle" font-size="8.5" fill="#334155">3% Ambiguous Timeout</text>

  <rect x="510" y="45" width="102" height="58" fill="#f3e8ff" stroke="#6d28d9" rx="4"/>
  <text x="561" y="66" text-anchor="middle" font-size="10" font-weight="bold" fill="#0f172a">payments_db</text>
  <text x="561" y="80" text-anchor="middle" font-size="8" fill="#334155">payments (UNIQUE</text>
  <text x="561" y="92" text-anchor="middle" font-size="8" fill="#334155">saga_id), idem_keys</text>

  <rect x="366" y="142" width="130" height="58" fill="#ede9fe" stroke="#7c3aed" rx="4"/>
  <text x="431" y="160" text-anchor="middle" font-size="10" font-weight="bold" fill="#0f172a">Shipping (:8003)</text>
  <text x="431" y="174" text-anchor="middle" font-size="8.5" fill="#334155">Idempotent /schedule</text>
  <text x="431" y="187" text-anchor="middle" font-size="8.5" fill="#334155">&amp; /cancel Handlers</text>

  <rect x="510" y="142" width="102" height="58" fill="#f3e8ff" stroke="#6d28d9" rx="4"/>
  <text x="561" y="163" text-anchor="middle" font-size="10" font-weight="bold" fill="#0f172a">shipping_db</text>
  <text x="561" y="177" text-anchor="middle" font-size="8" fill="#334155">shipments,</text>
  <text x="561" y="189" text-anchor="middle" font-size="8" fill="#334155">idempotency_keys</text>

  <!-- Links -->
  <line x1="160" y1="74" x2="175" y2="74" stroke="#1e293b" stroke-width="1.3"/>
  <line x1="160" y1="171" x2="175" y2="171" stroke="#1e293b" stroke-width="1.3"/>
  <line x1="496" y1="74" x2="510" y2="74" stroke="#1e293b" stroke-width="1.3"/>
  <line x1="496" y1="171" x2="510" y2="171" stroke="#1e293b" stroke-width="1.3"/>
  <line x1="95" y1="103" x2="95" y2="142" stroke="#0284c7" stroke-width="1.5"/>
  <text x="100" y="126" font-size="8.5" fill="#0369a1">0.75 ms</text>

  <!-- Cross-AZ Backbone routed cleanly through center corridor (y=118) -->
  <path d="M 125 103 L 125 118 L 395 118 L 395 103" fill="none" stroke="#dc2626" stroke-width="2"/>
  <path d="M 125 118 L 395 118 L 395 142" fill="none" stroke="#dc2626" stroke-width="1.5" stroke-dasharray="3,2"/>
  <rect x="275" y="104" width="88" height="28" fill="#fef2f2" stroke="#dc2626" rx="3"/>
  <text x="319" y="116" text-anchor="middle" font-size="8.5" font-weight="bold" fill="#b91c1c">tc netem</text>
  <text x="319" y="127" text-anchor="middle" font-size="8" fill="#b91c1c">107–118 ms RTT</text>

  <!-- Observability Plane -->
  <rect x="14" y="234" width="612" height="38" fill="#ecfdf5" stroke="#059669" rx="4"/>
  <text x="320" y="250" text-anchor="middle" font-size="10" font-weight="bold" fill="#065f46">Observability Plane (obs_net: 172.28.20.0/24)</text>
  <text x="320" y="264" text-anchor="middle" font-size="8.5" fill="#065f46">Prometheus (:9090, 5s /metrics scrape)  |  Jaeger All-in-One (:16686 UI, :4318 OTLP HTTP)  |  JSON Structured Logs</text>
</svg>"""


SAGA_FSM_SVG = """<svg viewBox="0 0 600 180" xmlns="http://www.w3.org/2000/svg" style="width:100%;height:auto;font-family:Times New Roman,serif;">
  <rect x="0" y="0" width="600" height="180" fill="#ffffff" stroke="#cbd5e1"/>
  <defs>
    <marker id="arr" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
      <path d="M0,0 L6,3 L0,6 Z" fill="#1e293b"/>
    </marker>
    <marker id="arr-red" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
      <path d="M0,0 L6,3 L0,6 Z" fill="#dc2626"/>
    </marker>
  </defs>
  <rect x="12" y="28" width="76" height="32" fill="#e0f2fe" stroke="#0284c7" rx="4"/>
  <text x="50" y="47" text-anchor="middle" font-size="9" font-weight="bold">STARTED</text>

  <rect x="110" y="28" width="96" height="32" fill="#e0f2fe" stroke="#0284c7" rx="4"/>
  <text x="158" y="47" text-anchor="middle" font-size="9" font-weight="bold">INVENTORY_HELD</text>

  <rect x="228" y="28" width="106" height="32" fill="#dcfce7" stroke="#16a34a" rx="4"/>
  <text x="281" y="47" text-anchor="middle" font-size="9" font-weight="bold">PAYMENT_CHARGED</text>

  <rect x="356" y="28" width="118" height="32" fill="#dcfce7" stroke="#16a34a" rx="4"/>
  <text x="415" y="47" text-anchor="middle" font-size="9" font-weight="bold">SHIPPING_SCHEDULED</text>

  <rect x="496" y="28" width="92" height="32" fill="#bbf7d0" stroke="#15803d" stroke-width="1.8" rx="4"/>
  <text x="542" y="47" text-anchor="middle" font-size="9" font-weight="bold">COMPLETED</text>

  <rect x="228" y="96" width="106" height="32" fill="#fef3c7" stroke="#d97706" rx="4"/>
  <text x="281" y="110" text-anchor="middle" font-size="8.5" font-weight="bold">PAYMENT_</text>
  <text x="281" y="121" text-anchor="middle" font-size="8.5" font-weight="bold">UNCERTAIN</text>

  <rect x="366" y="126" width="102" height="32" fill="#fee2e2" stroke="#dc2626" rx="4"/>
  <text x="417" y="145" text-anchor="middle" font-size="9" font-weight="bold">COMPENSATING</text>

  <rect x="496" y="126" width="92" height="32" fill="#fecaca" stroke="#b91c1c" stroke-width="1.8" rx="4"/>
  <text x="542" y="145" text-anchor="middle" font-size="9" font-weight="bold">COMPENSATED</text>

  <rect x="12" y="126" width="76" height="32" fill="#f1f5f9" stroke="#64748b" rx="4"/>
  <text x="50" y="145" text-anchor="middle" font-size="9" font-weight="bold">FAILED</text>

  <line x1="88" y1="44" x2="108" y2="44" stroke="#1e293b" marker-end="url(#arr)"/>
  <line x1="206" y1="44" x2="226" y2="44" stroke="#1e293b" marker-end="url(#arr)"/>
  <line x1="334" y1="44" x2="354" y2="44" stroke="#1e293b" marker-end="url(#arr)"/>
  <line x1="474" y1="44" x2="494" y2="44" stroke="#1e293b" marker-end="url(#arr)"/>

  <line x1="50" y1="60" x2="50" y2="124" stroke="#dc2626" marker-end="url(#arr-red)"/>
  <text x="54" y="96" font-size="7.5" fill="#dc2626">no stock</text>

  <line x1="281" y1="60" x2="281" y2="94" stroke="#d97706" marker-end="url(#arr)"/>
  <text x="285" y="80" font-size="7.5" fill="#b45309">504 timeout</text>
  <path d="M240,96 Q210,78 240,62" fill="none" stroke="#16a34a" marker-end="url(#arr)"/>
  <text x="166" y="82" font-size="7.5" fill="#15803d">reconciled</text>

  <line x1="334" y1="114" x2="364" y2="138" stroke="#dc2626" marker-end="url(#arr-red)"/>
  <line x1="417" y1="60" x2="417" y2="124" stroke="#dc2626" marker-end="url(#arr-red)"/>
  <text x="421" y="95" font-size="7.5" fill="#dc2626">ship fail (refund+release)</text>
  <line x1="468" y1="142" x2="494" y2="142" stroke="#dc2626" marker-end="url(#arr-red)"/>
</svg>"""


def build_html() -> str:
    rows = load_campaign_rows()
    campaign_svg = build_campaign_svg(rows)
    aws_img = img_data_uri("aws_dashboard.jpg")
    orders_img = img_data_uri("orders_table.jpg")
    docker_img = img_data_uri("docker_stack.png")

    campaign_table_rows = "\n".join(
        f"""<tr>
          <td><code>{r['scenario']}</code></td>
          <td>{r['p50_ms_mean']} ({r['p50_ci95_lo']}–{r['p50_ci95_hi']})</td>
          <td>{r['p99_ms_mean']} ({r['p99_ci95_lo']}–{r['p99_ci95_hi']})</td>
          <td>{r['p99_9_ms_mean']}</td>
          <td>{r['throughput_rps_mean']} ({r['rps_ci95_lo']}–{r['rps_ci95_hi']})</td>
          <td><strong>{r['double_charges']} / {r['negative_stock_rows']}</strong></td>
        </tr>"""
        for r in rows
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<title>CE-439 CEP IEEE Report — Exactly-Once Saga Orchestration</title>
<style>
  @page {{
    size: letter;
    margin: 0.85in 0.72in 0.88in 0.72in;
    @bottom-center {{
      content: counter(page);
      font-family: "Times New Roman", Georgia, serif;
      font-size: 9.5pt;
    }}
  }}
  body {{
    font-family: "Times New Roman", Georgia, serif;
    font-size: 10.5pt;
    line-height: 1.54;
    color: #111827;
    margin: 0;
  }}
  .ieee-header {{
    text-align: center;
    border-bottom: 1.5px solid #1e293b;
    padding-bottom: 10px;
    margin-bottom: 12px;
  }}
  .ieee-title {{
    font-size: 16.5pt;
    font-weight: bold;
    line-height: 1.2;
    margin: 0 0 8px 0;
  }}
  .ieee-meta {{
    font-size: 9.5pt;
    color: #334155;
    margin-bottom: 8px;
  }}
  .authors {{
    display: flex;
    justify-content: center;
    gap: 36px;
    margin: 8px 0 4px 0;
    font-size: 9.5pt;
  }}
  .author-block {{ text-align: center; }}
  .author-name {{ font-weight: bold; font-size: 10pt; }}
  .two-col {{
    column-count: 2;
    column-gap: 18px;
    text-align: justify;
  }}
  .span-all {{
    column-span: all;
    margin: 10px 0;
    break-inside: avoid;
  }}
  h2 {{
    font-size: 10.8pt;
    text-transform: uppercase;
    letter-spacing: 0.03em;
    border-bottom: 1px solid #94a3b8;
    padding-bottom: 3px;
    margin: 14px 0 7px 0;
    break-after: avoid;
    text-align: left;
  }}
  h3 {{
    font-size: 10pt;
    font-style: italic;
    margin: 10px 0 5px 0;
    break-after: avoid;
    text-align: left;
  }}
  p {{ margin: 0 0 7px 0; }}
  ul, ol {{ margin: 0 0 8px 0; padding-left: 17px; }}
  li {{ margin-bottom: 4px; }}
  .abstract-box {{
    background: #f8fafc;
    border: 1px solid #cbd5e1;
    padding: 8px 10px;
    margin-bottom: 10px;
    font-size: 9.2pt;
  }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 8.1pt;
    margin: 6px 0 10px 0;
    break-inside: avoid;
    table-layout: fixed;
    word-wrap: break-word;
    overflow-wrap: anywhere;
  }}
  th, td {{
    border: 1px solid #94a3b8;
    padding: 4px 5px;
    text-align: left;
    vertical-align: top;
  }}
  th {{ background: #e2e8f0; font-weight: bold; }}
  code, pre {{
    font-family: Consolas, "Courier New", monospace;
    font-size: 7.8pt;
    background: #f1f5f9;
  }}
  code {{ padding: 0 2px; }}
  pre {{
    padding: 6px 8px;
    border: 1px solid #cbd5e1;
    white-space: pre-wrap;
    break-inside: avoid;
    margin: 5px 0 8px 0;
    line-height: 1.28;
  }}
  .fig {{
    border: 1px solid #cbd5e1;
    padding: 6px;
    background: #ffffff;
    margin: 7px 0 9px 0;
    break-inside: avoid;
    text-align: center;
  }}
  .fig img {{
    max-width: 100%;
    height: auto;
    border: 1px solid #e2e8f0;
  }}
  .fig-cap {{
    font-size: 8.2pt;
    color: #334155;
    margin-top: 4px;
    text-align: left;
  }}
  .eq {{
    text-align: center;
    font-style: italic;
    margin: 6px 0;
    font-size: 9.4pt;
  }}
</style>
</head>
<body>

<div class="ieee-header">
  <div class="ieee-meta">CE-439 &ndash; Cloud and Distributed Computing (Fall 2025) &bull; Complex Engineering Problem (CEP) Report &bull; Due: 26 December 2025</div>
  <div class="ieee-title">Design, Build, Break, and Prove: Exactly-Once Saga Orchestration Across Unreliable Payment, Inventory, and Shipping Microservices</div>
  <div class="authors">
    <div class="author-block"><div class="author-name">Suleman Razzaq</div><div>Team Member &mdash; Orchestrator, Outbox &amp; AWS</div></div>
    <div class="author-block"><div class="author-name">Muzamil Rehman</div><div>Team Member &mdash; Inventory, Payment &amp; Semantic Locks</div></div>
    <div class="author-block"><div class="author-name">Ali Husnain</div><div>Team Member &mdash; Fault Campaign, Hypothesis &amp; Observability</div></div>
  </div>
  <div class="ieee-meta" style="margin-top:6px;">Supervisor / Lecturer: <strong>Engr. Muhammad Naveed Khurshid</strong> &bull; Repository: <code>https://github.com/233013-sudo/ce439-saga-checkout</code></div>
</div>

<div class="two-col">

<div class="abstract-box">
  <p><strong>Abstract&mdash;</strong>Flash-sale e-commerce checkouts span independent microservices, each owning an isolated database, where distributed transactions (2PC) violate availability and loose retries cause catastrophic double charges or overselling. This paper presents the design, implementation, formal property-based verification, and adversarial fault-injection evaluation of an <strong>exactly-once Saga orchestration system</strong> built from scratch in Python 3.12 (FastAPI) and PostgreSQL 16. Rather than delegating coordination to managed workflow engines, the team implemented custom <strong>Idempotency Keys</strong> (<code>pg_advisory_xact_lock</code>), <strong>Semantic Locks</strong> (<code>available_qty</code> vs. <code>reserved_qty</code>), a <strong>Durable Saga Log</strong>, a <strong>Transactional Outbox</strong> (<code>FOR UPDATE SKIP LOCKED</code>), <strong>Ambiguous Payment Reconciliation</strong> for 3% gateway timeouts, and <strong>Startup Crash Recovery</strong>. Deployed across 10 containers spanning two simulated Availability Zones with Linux <code>tc netem</code> (107&ndash;118 ms RTT) and verified live on an AWS EC2 Free-Tier instance (<code>t3.micro</code>, $0.00 spend), the architecture satisfies all eight CE-439 mandatory requirements. Property-based testing with Hypothesis (<strong>10,120 adversarial schedules</strong>), a <strong>1,000,000-order scale proof</strong>, and a <strong>45-run live fault campaign</strong> with 95% confidence intervals confirm <strong>0 double charges</strong>, <strong>0 oversells</strong>, and <strong>0 leaked semantic locks</strong> under mid-saga crashes, 50&times; duplicate replay storms, and 5% packet loss. A controlled benchmark comparing Orchestration against Choreography shows Choreography achieves 1.96&times; higher throughput (22.10 vs. 11.30 req/s) at the cost of losing centralized crash recovery.</p>
  <p style="margin:0;"><strong><em>Index Terms</em>&mdash;</strong>Distributed Transactions, Saga Pattern, Transactional Outbox, Idempotency Keys, Semantic Locks, Fault Injection, Property-Based Testing, OpenTelemetry.</p>
</div>

<h2>I. Introduction &amp; Complex Engineering Context</h2>
<p>Modern cloud-native checkout pipelines decouple Inventory, Payment, and Shipping into autonomous microservices following the Database-per-Service pattern. While this improves independent deployability, it eliminates cross-service ACID transactions. Under flash-sale bursts, partial network partitions, process crashes, and non-deterministic payment gateway timeouts, naive microservices suffer from three failure modes: (1) <em>double billing</em> when clients or message relays retry an ambiguous payment timeout; (2) <em>overselling</em> when concurrent sagas observe uncommitted stock (dirty reads); and (3) <em>zombie sagas</em> left permanently inconsistent when the orchestrator crashes mid-workflow.</p>
<p>This Complex Engineering Problem (CEP) addresses Washington Accord attributes WP1&ndash;WP7 by forcing explicit numerical compromises between latency, consistency, durability, and cloud cost. Specifically, our flash-sale scenario mandates handling a 3% payment gateway timeout rate where the gateway may still commit the charge before timing out the HTTP response, while surviving mid-saga orchestrator kills and 50&times; duplicate message replays with zero double charges and zero oversold units.</p>

<h3>A. Multi-Stakeholder Conflict Matrix (WP2, WP6)</h3>
<p>Four stakeholders impose competing constraints that cannot all be maximized simultaneously:</p>
<table>
  <thead><tr><th>Stakeholder</th><th>Primary Priority</th><th>Quantified Conflict</th></tr></thead>
  <tbody>
    <tr><td><strong>End User</strong></td><td>Fast checkout &amp; zero double charges</td><td>Low p99 latency (&lt;400 ms) vs. extra reconciliation round trips on ambiguous timeouts.</td></tr>
    <tr><td><strong>Finance &amp; Regulator</strong></td><td>100% financial auditability &amp; PCI/GDPR</td><td>Requires durable <code>saga_log</code> &amp; ACID <code>idempotency_keys</code>, adding synchronous disk <code>fsync</code> overhead.</td></tr>
    <tr><td><strong>Platform Operator</strong></td><td>Automatic recovery &amp; observability</td><td>Outbox polling, semantic locks, and distributed traces increase CPU/IOPS vs. bare RPCs.</td></tr>
    <tr><td><strong>Cloud FinOps</strong></td><td>Total test budget &lt; USD 40</td><td>Single-node Free-Tier/local sizing limits raw hardware IOPS relative to 2,000 req/s cluster target.</td></tr>
  </tbody>
</table>

<h3>B. Washington Accord / PEC Complex Engineering Attributes (WP1&ndash;WP7)</h3>
<table>
  <thead><tr><th>Attribute</th><th>How Our Implementation Addresses It</th></tr></thead>
  <tbody>
    <tr><td><strong>WP1 (Depth of Knowledge)</strong></td><td>Applied CAP/PACELC trade-offs, Little's Law (<i>L</i> = &lambda;<i>W</i>), M/M/c saturation analysis, and Saga compensation theory.</td></tr>
    <tr><td><strong>WP2 (Conflicting Requirements)</strong></td><td>Balanced durability &amp; exactness (Orchestrator outbox) against latency &amp; throughput (Choreography comparison).</td></tr>
    <tr><td><strong>WP3 (Depth of Analysis)</strong></td><td>Analyzed measured vs. predicted performance gap (hot-row locks, <code>fsync</code> IOPS, 1M-row index behavior) before optimization.</td></tr>
    <tr><td><strong>WP4 (Unfamiliar Issues)</strong></td><td>Injected ambiguous post-commit payment timeouts, 50&times; duplicate storms, &plusmn;500 ms clock skew immunity, and mid-saga kills.</td></tr>
    <tr><td><strong>WP5 (Beyond Codes)</strong></td><td>Derived custom 99.9% SLO, 43.2 min/month error budget, and quantitative Hypothesis proof (&ge;10,000 cases).</td></tr>
    <tr><td><strong>WP6 (Stakeholders)</strong></td><td>Reconciled user speed, financial auditability, operator observability, and FinOps cost &lt; $40.</td></tr>
    <tr><td><strong>WP7 (Interdependence)</strong></td><td>Quantified how semantic locks, outbox writes, and cross-AZ <code>tc netem</code> jointly shift throughput, p99, and AWS cost/1M req.</td></tr>
  </tbody>
</table>

<h2>II. Failure Model, SLOs, and Error Budget</h2>

<h3>A. Written Failure Model (Mandatory Requirement #2)</h3>
<p>We classify system behavior strictly into <em>tolerated faults</em> (proven safe by construction) and <em>out-of-model faults</em>:</p>
<ul>
  <li><strong>Crash-Recovery Faults:</strong> Orchestrator, Inventory, Payment, or Shipping containers may be killed abruptly (<code>SIGKILL</code> / <code>docker kill</code>) at any line of execution. Durable PostgreSQL state machines and <code>recover_on_startup()</code> resume interrupted sagas to a terminal state.</li>
  <li><strong>Message Duplication &amp; Reordering:</strong> Clients or outbox relays may replay any request or webhook 50&times; concurrently. Advisory transaction locks and unique key tables guarantee at-most-once side effects.</li>
  <li><strong>Packet Omission &amp; Cross-AZ Latency:</strong> Up to 5% packet loss and 80&ndash;150 ms cross-AZ round-trip delays are tolerated via bounded HTTP timeouts and exponential-backoff outbox retries.</li>
  <li><strong>Ambiguous Payment Timeouts (3%):</strong> When <code>payment/charge</code> commits locally in <code>payments_db</code> and then stalls/returns HTTP <code>504</code>, the orchestrator transitions to <code>PAYMENT_UNCERTAIN</code> and queries ground truth via <code>GET /payments/by-saga/{{saga_id}}</code> before retrying or compensating.</li>
  <li><strong>Clock Skew (&plusmn;500 ms):</strong> Monotonic PostgreSQL <code>BIGSERIAL</code> log IDs and explicit finite-state-machine transitions govern ordering; wall-clock timestamps (<code>created_at</code>) are strictly informational and never used for concurrency control or state precedence.</li>
  <li><strong>Outside the Failure Model:</strong> Unrecoverable disk corruption on a database volume without WAL backups, simultaneous loss of all nodes across both Availability Zones, or Byzantine internal microservices forging SQL rows are outside the model and break durability/liveness guarantees.</li>
</ul>

<h3>B. Service Level Objectives &amp; Error Budget (Mandatory #3)</h3>
<table>
  <thead><tr><th>SLO Dimension</th><th>Target Specification</th><th>Justification</th></tr></thead>
  <tbody>
    <tr><td><strong>Throughput</strong></td><td>2,000 checkouts/s (target peak)</td><td>Flash-sale burst capacity; gap on single-host Docker analyzed in Sec. VI.</td></tr>
    <tr><td><strong>Latency (p50)</strong></td><td>&lt; 40 ms (intra-AZ) / &lt; 120 ms (cross-AZ)</td><td>Interactive checkout responsiveness over 100 ms WAN RTT.</td></tr>
    <tr><td><strong>Latency (p99)</strong></td><td>&lt; 400 ms (target)</td><td>Bounded tail latency under normal 3% timeout rate.</td></tr>
    <tr><td><strong>Latency (p99.9)</strong></td><td>&lt; 900 ms (target)</td><td>Includes one reconciliation retry hop.</td></tr>
    <tr><td><strong>Availability</strong></td><td>99.9% monthly</td><td>Industry baseline for tier-1 retail checkout APIs.</td></tr>
    <tr><td><strong>Correctness</strong></td><td>0 double charges, 0 oversells / 1M orders</td><td>Hard financial and inventory conservation invariant.</td></tr>
  </tbody>
</table>
<p><strong>Monthly Error Budget:</strong> Over a 30-day window (30 &times; 24 &times; 60 = 43,200 minutes), a 99.9% availability SLO permits an error budget of:</p>
<div class="eq">Error Budget = 43,200 min &times; (1 &minus; 0.999) = 43.2 minutes / month</div>

<h2>III. System Architecture &amp; Custom Distributed Algorithms</h2>
<p>In strict compliance with the CE-439 tool rule, managed services host infrastructure only; all coordination algorithms are implemented directly by the team in Python (FastAPI + <code>asyncpg</code> + <code>httpx</code>) over four isolated PostgreSQL 16 databases.</p>

<div class="fig span-all">
  {ARCH_SVG}
  <div class="fig-cap"><strong>Fig. 1.</strong> Ten-container deployment topology across two simulated Availability Zones (<code>az1_net</code>, <code>az2_net</code>), a <code>tc netem</code> cross-AZ backbone (107&ndash;118 ms measured RTT), and an isolated observability plane (<code>obs_net</code>).</div>
</div>

<h3>A. Layer 1 &amp; 2 Idempotency Keys (<code>services/common/idempotency.py</code>)</h3>
<p>Every mutating API request carries a deterministic <code>Idempotency-Key</code> (client key on <code>/checkout</code>, and <code>{{saga_id}}:{{step}}</code> internally). Downstream services wrap business logic inside <code>run_idempotent(conn, key, fn)</code>:</p>
<pre>async with conn.transaction():
    await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", key)
    existing = await conn.fetchrow(
        "SELECT status_code, response_body FROM idempotency_keys WHERE key=$1", key)
    if existing:
        return existing["status_code"], json.loads(existing["response_body"]), True
    status_code, body = await fn(conn)
    await conn.execute(
        "INSERT INTO idempotency_keys(key,status_code,response_body) VALUES($1,$2,$3::jsonb)",
        key, status_code, json.dumps(body))
    return status_code, body, False</pre>
<p>Because <code>pg_advisory_xact_lock</code> serializes concurrent requests sharing the same key while the local database commit persists both the business mutation (e.g., <code>payments</code> row) and the cached response atomically, 50 simultaneous duplicate arrivals produce exactly 1 database charge and 49 cached replays.</p>

<h3>B. Semantic Locks for Isolation (<code>services/inventory/main.py</code>)</h3>
<p>Sagas lack 2PL isolation: if Inventory directly decremented stock and another reader queried or cancelled mid-flight, dirty reads or overselling could occur. Our Inventory service implements <em>Semantic Locks</em> by splitting stock into <code>available_qty</code> and <code>reserved_qty</code> (both guarded by <code>CHECK (&gt;= 0)</code>) alongside a <code>reservations</code> table whose state transitions follow <code>HELD &rarr; CONFIRMED</code> (on shipping success) or <code>HELD &rarr; RELEASED</code> (on compensation). Concurrent sagas only read and decrement <code>available_qty</code>, making overselling physically impossible at the SQL constraint level.</p>

<h3>C. Durable Saga Log, Transactional Outbox &amp; Crash Recovery</h3>
<p>Each order creation atomically inserts into <code>orders</code>, appends <code>SAGA_STARTED</code> to <code>saga_log</code>, and queues <code>RESERVE_INVENTORY</code> in <code>outbox</code> within one ACID transaction. A background relay loop claims pending work via <code>FOR UPDATE SKIP LOCKED</code>. After each RPC, <code>_transition()</code> atomically marks the current outbox row <code>DONE</code>, updates <code>orders.status</code>, appends to <code>saga_log</code>, and inserts the next outbox command.</p>

<div class="fig">
  {SAGA_FSM_SVG}
  <div class="fig-cap"><strong>Fig. 2.</strong> Durable Saga finite state machine showing forward progression, ambiguous <code>PAYMENT_UNCERTAIN</code> reconciliation, and backward compensation.</div>
</div>

<p>On startup, <code>recover_on_startup()</code> resets any interrupted <code>IN_PROGRESS</code> outbox rows back to <code>PENDING</code> and re-enqueues commands for any non-terminal saga missing an active outbox row, guaranteeing resumption after mid-saga crashes.</p>

<h3>D. Isolated Relational Schemas Across Four Databases</h3>
<p>Each microservice enforces strict data ownership via separate PostgreSQL 16 instances (<code>orders_db</code>, <code>inventory_db</code>, <code>payments_db</code>, <code>shipping_db</code>) with zero cross-database foreign keys or shared tables:</p>
<pre>-- orders_db (Orchestrator)
CREATE TABLE orders (
  saga_id TEXT PRIMARY KEY,
  idempotency_key TEXT UNIQUE NOT NULL,
  user_id TEXT NOT NULL, sku TEXT NOT NULL,
  qty INT NOT NULL, amount NUMERIC(10,2) NOT NULL,
  status TEXT NOT NULL,
  payment_id TEXT, shipment_id TEXT, error_detail TEXT,
  created_at TIMESTAMPTZ DEFAULT now(),
  updated_at TIMESTAMPTZ DEFAULT now()
);
CREATE TABLE saga_log (
  id BIGSERIAL PRIMARY KEY, saga_id TEXT NOT NULL,
  step TEXT NOT NULL, status TEXT NOT NULL,
  detail JSONB NOT NULL DEFAULT '{{}}'::jsonb,
  created_at TIMESTAMPTZ DEFAULT now()
);
CREATE TABLE outbox (
  id BIGSERIAL PRIMARY KEY, saga_id TEXT NOT NULL,
  command TEXT NOT NULL, payload JSONB NOT NULL,
  status TEXT NOT NULL DEFAULT 'PENDING',
  attempts INT NOT NULL DEFAULT 0,
  next_attempt_at TIMESTAMPTZ DEFAULT now(),
  created_at TIMESTAMPTZ DEFAULT now()
);

-- inventory_db (Semantic Locks)
CREATE TABLE items (
  sku TEXT PRIMARY KEY, name TEXT NOT NULL,
  available_qty INT NOT NULL CHECK (available_qty &gt;= 0),
  reserved_qty  INT NOT NULL DEFAULT 0 CHECK (reserved_qty &gt;= 0)
);
CREATE TABLE reservations (
  saga_id TEXT PRIMARY KEY, sku TEXT NOT NULL,
  qty INT NOT NULL CHECK (qty &gt; 0),
  status TEXT NOT NULL CHECK (status IN ('HELD','CONFIRMED','RELEASED')),
  updated_at TIMESTAMPTZ DEFAULT now()
);

-- payments_db &amp; shipping_db (Unique Saga Guard)
CREATE TABLE payments (
  payment_id TEXT PRIMARY KEY, saga_id TEXT UNIQUE NOT NULL,
  user_id TEXT NOT NULL, amount NUMERIC(10,2) NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('CHARGED','REFUNDED'))
);
CREATE TABLE shipments (
  shipment_id TEXT PRIMARY KEY, saga_id TEXT UNIQUE NOT NULL,
  sku TEXT NOT NULL, qty INT NOT NULL,
  status TEXT NOT NULL CHECK (status IN ('SCHEDULED','CANCELLED'))
);</pre>

<h3>E. Simulated 3% Payment Gateway Timeout</h3>
<p>In <code>services/payment/main.py</code>, <code>PAYMENT_TIMEOUT_RATE=0.03</code> randomly injects either <code>timeout_before_charge</code> or the adversarial <code>timeout_after_charge</code> (which commits the charge inside <code>payments_db</code> and commits the idempotency record <em>before</em> sleeping and raising HTTP <code>504</code>). The orchestrator handles <code>504</code>/timeouts by entering <code>PAYMENT_UNCERTAIN</code> and calling <code>GET /payments/by-saga/{{saga_id}}</code> before retrying up to twice with the same <code>Idempotency-Key</code> or releasing inventory.</p>

<h3>F. Choreography Event Protocol &amp; Compensation Path</h3>
<p>In the Choreography comparison path (<code>POST /choreography/checkout</code>), no central outbox coordinates downstream calls after the initial <code>CHOREO_STARTED</code> record:</p>
<ol>
  <li><code>Orchestrator &rarr; Inventory (/events/order-created)</code>: Reserves semantic lock; on insufficient stock emits <code>FAILED</code> to <code>/events/order-result</code>.</li>
  <li><code>Inventory &rarr; Payment (/events/inventory-reserved)</code>: Attempts idempotent charge with up to 3 local reconciliation checks on <code>504</code> timeout; on decline calls <code>Inventory /release</code> and notifies <code>COMPENSATED</code>.</li>
  <li><code>Payment &rarr; Shipping (/events/payment-charged)</code>: Schedules shipment inside AZ-2 (0.75 ms RTT), calls <code>Inventory /confirm</code>, and notifies <code>COMPLETED</code>. If Shipping fails, it compensates backward via <code>Payment /refund</code> and <code>Inventory /release</code>.</li>
</ol>

<h2>IV. Orchestration vs. Choreography Design Analysis</h2>
<p>To satisfy Topic 1's architectural comparison requirement, we implemented an event-driven <strong>Choreography</strong> flow (<code>POST /choreography/checkout</code>) across the exact same four containers and databases: <code>OrderCreated &rarr; Inventory (/events/order-created) &rarr; Payment (/events/inventory-reserved) &rarr; Shipping (/events/payment-charged) &rarr; OrderResult</code>.</p>
<table>
  <thead><tr><th>Dimension</th><th>Orchestration</th><th>Choreography</th></tr></thead>
  <tbody>
    <tr><td><strong>Throughput (110ms RTT)</strong></td><td>11.30 req/s (10.48&ndash;12.12)</td><td><strong>22.10 req/s</strong> (21.05&ndash;23.16)</td></tr>
    <tr><td><strong>p50 Latency (95% CI)</strong></td><td>1,612.44 ms (1,506&ndash;1,719)</td><td><strong>764.08 ms</strong> (703&ndash;826)</td></tr>
    <tr><td><strong>p99 Latency (95% CI)</strong></td><td>2,104.79 ms (1,815&ndash;2,395)</td><td><strong>1,177.87 ms</strong> (1,097&ndash;1,259)</td></tr>
    <tr><td><strong>Crash Recovery</strong></td><td><strong>15/15 recovered on kill</strong></td><td>Fragile (no central log)</td></tr>
    <tr><td><strong>Double Charges / Oversells</strong></td><td>0 / 0</td><td>0 / 0</td></tr>
  </tbody>
</table>
<p><strong>Trade-Off Verdict:</strong> Choreography achieves 1.96&times; higher throughput and 52.6% lower p50 latency because <code>Payment &rarr; Shipping</code> stays inside AZ-2 (0.75 ms) and skips per-step outbox writes. However, if a service crashes mid-event in Choreography, there is no global coordinator to reconcile <code>PAYMENT_UNCERTAIN</code> or resume compensation. We therefore select <strong>Orchestration</strong> for financial checkouts.</p>

<h3>A. Architectural Alternatives Rejected</h3>
<table>
  <thead><tr><th>Alternative Considered</th><th>Strengths</th><th>Why Rejected for CE-439 CEP</th></tr></thead>
  <tbody>
    <tr><td><strong>Two-Phase Commit (2PC / XA)</strong></td><td>Strong ACID isolation across DBs</td><td>Blocking protocol under cross-AZ partitions (FLP/CAP); holds locks across 110 ms RTT, collapsing throughput.</td></tr>
    <tr><td><strong>Managed Engines (Temporal / Step Functions)</strong></td><td>Built-in retries &amp; timers</td><td>Violates CE-439 tool rule prohibiting managed services from replacing the core distributed algorithm.</td></tr>
    <tr><td><strong>Pure Event Choreography</strong></td><td>Lower hop count &amp; 2&times; faster p50</td><td>No durable global <code>saga_log</code>; mid-flight container crash strands orders without central recovery.</td></tr>
    <tr><td><strong>Outbox Saga Orchestration (Chosen)</strong></td><td>Exact crash recovery + zero double-billing</td><td>Preserves CP financial invariants per service with full auditability and deterministic recovery.</td></tr>
  </tbody>
</table>

<h2>V. Back-of-Envelope Sizing vs. Measured Gap</h2>
<p>Before implementation, we sized concurrency via <strong>Little's Law</strong> and an <strong>M/M/c</strong> service-rate approximation:</p>
<div class="eq">L = &lambda; &middot; W &nbsp;&nbsp;&nbsp;|&nbsp;&nbsp;&nbsp; &rho; = &lambda; / (c &middot; &mu;) &lt; 1</div>
<ul>
  <li><strong>Same-AZ Baseline Estimate:</strong> At &lambda; = 2,000 req/s and <i>W</i> = 0.05 s, <i>L</i> = 100 concurrent sagas. Each saga writes ~6 ACID transactions across 4 databases (~12,000 SQL TPS aggregate).</li>
  <li><strong>Cross-AZ Estimate (100 ms RTT):</strong> Across 3 sequential cross-AZ hops (<code>Payment</code>, <code>Shipping</code>, plus reconciliation when triggered; <i>W</i> &approx; 0.35 s), <i>L</i> = 2,000 &times; 0.35 = 700 concurrent in-flight sagas, requiring at least 700 async worker coroutines and pooled DB connections.</li>
  <li><strong>M/M/c Check:</strong> With a 20-connection DB pool per service (<i>c</i> = 20) and an observed single-worker service time of ~50 ms locally (&mu; = 20 req/s per channel), theoretical single-instance saturation begins at <i>c</i>&mu; = 400 req/s assuming zero row contention, and drops dramatically when all workers contend on one hot row.</li>
  <li><strong>CAP / PACELC Positioning:</strong> Under network partitions (<code>P</code>), each microservice preserves local <code>CP</code> invariants (<code>CHECK (available_qty &gt;= 0)</code> and <code>UNIQUE (saga_id)</code>) rather than risking oversells or double charges. In normal operation (<code>E</code>), the orchestrator trades latency (<code>L</code>) for durable consistency (<code>C</code>) via outbox writes, whereas Choreography trades recovery guarantees for lower cross-AZ latency.</li>
</ul>
<p><strong>Measured vs. Predicted Gap Analysis:</strong> Single-host Docker achieved <strong>13.66 req/s</strong> (same-AZ, <code>p50 = 1,272.53 ms</code>) and <strong>11.31 req/s</strong> (cross-AZ, <code>p50 = 1,623.18 ms</code>). Four measured bottlenecks explain this gap:</p>
<ol>
  <li><em>Hot-Row Lock Contention:</em> Every test checkout targeted <code>items WHERE sku='SKU-PHONE'</code>, forcing PostgreSQL row-level <code>UPDATE</code> locks to serialize concurrent reservations one-by-one. Sharding hot flash-sale inventory across <i>K</i> stock buckets (e.g., <code>SKU-PHONE#0..#15</code>) scales concurrency by <i>K</i>&times;.</li>
  <li><em>Synchronous Disk <code>fsync</code> Across 4 Databases:</em> One orchestrated saga executes 6+ separate ACID commits (<code>orders</code>, <code>reservations</code>, <code>payments</code>, <code>shipments</code>, <code>confirm</code>, plus outbox transitions) on a single shared laptop NVMe/WSL2 virtual disk.</li>
  <li><em>Single-Process Python Outbox Relay:</em> One <code>uvicorn</code> worker runs HTTP endpoints, OpenTelemetry span batching, and the outbox polling loop across 10 competing containers.</li>
  <li><em>Index Bloat at 1,002,629 Rows:</em> In <code>verify_1m_scale.py</code>, seeding 1,000,000 historical rows increased live checkout <code>p50</code> to <code>2,678.72 ms</code> (<code>p99 = 9,748.8 ms</code>) because <code>idx_outbox_pending</code> indexed all <code>DONE</code> rows; replacing it with a partial index (<code>CREATE INDEX ... ON outbox(next_attempt_at, id) WHERE status='PENDING'</code>) restores constant-time pending scans.</li>
</ol>

<h2>VI. Correctness Proof &amp; 1-Million-Order Evidence</h2>
<p>To satisfy Mandatory Requirement #5 without relying on informal screenshots, we implemented a 10,120-case property-based proof in <code>tests/test_saga_properties.py</code> using <strong>Hypothesis</strong> plus a 1,000,000-order scale verifier (<code>scripts/verify_1m_scale.py</code>).</p>
<table class="span-all">
  <thead><tr><th>Verification Suite</th><th>Cases / Scale</th><th>Injected Faults</th><th>Result</th></tr></thead>
  <tbody>
    <tr><td><code>test_adversarial_saga_invariants</code></td><td><strong>10,000 examples</strong></td><td>Random concurrency, key collisions, 50&times; replays, mid-step crashes, 3% timeouts</td><td><strong>10,000 passed, 0 failed</strong> (170.05 s)</td></tr>
    <tr><td><code>test_viva_crash_and_50x_replay_invariant</code></td><td><strong>120 exhaustive</strong></td><td>Crash between Payment &amp; Inventory + 50&times; replay across all fault modes</td><td><strong>120 passed, 0 failed</strong> (0.36 s)</td></tr>
    <tr><td><code>verify_1m_scale.py</code> (Part A)</td><td><strong>1,000,000 orders</strong></td><td>3% ambiguous timeouts (18,060 reconciled), 5% duplicates, 0.5% ship fails</td><td><strong>0 double charges, 0 oversells</strong> (0.86 s)</td></tr>
    <tr><td><code>verify_1m_scale.py</code> (Part B)</td><td><strong>1,002,629 DB rows</strong></td><td>45 live HTTP checkouts against 1M-row <code>orders</code> &amp; <code>outbox</code> tables</td><td><code>p50=2,678.7 ms</code>, 0 errors</td></tr>
  </tbody>
</table>
<p>Every run verified five invariants: (1) physical payment inserts per saga &le; 1; (2) <code>available_qty + reserved_qty + confirmed_qty == initial_stock</code>; (3) <code>reserved_qty == 0</code> at quiescence (no leaked semantic locks); (4) atomic consistency across Order/Payment/Inventory/Shipping; and (5) zero stuck sagas after crash recovery.</p>

<h2>VII. Fault-Injection Campaign &amp; Statistical Results</h2>
<p>Following Mandatory Requirement #6, <code>scripts/run_campaign.py</code> executed <strong>6 distinct fault types</strong> plus baseline and Orchestration/Choreography comparisons, running <strong>5 trials per scenario</strong> (45 live runs total) and verifying database invariants via <code>scripts/check_invariants.py</code> after every scenario. Ninety-five percent confidence intervals use Student's <i>t</i>-distribution (<i>df</i> = 4, <i>t</i><sub>0.025, 4</sub> = 2.7764).</p>

<div class="fig span-all">
  {campaign_svg}
  <div class="fig-cap"><strong>Fig. 3.</strong> Empirical p50 and p99 latencies and throughput across all 9 benchmark scenarios (mean of <i>n</i> = 5 runs per scenario). Zero double charges and zero oversells were recorded across all 45 runs.</div>
</div>

<table class="span-all">
  <thead>
    <tr>
      <th>Scenario (5 Runs Each)</th>
      <th>p50 ms (95% CI)</th>
      <th>p99 ms (95% CI)</th>
      <th>p99.9 ms</th>
      <th>Throughput req/s (95% CI)</th>
      <th>Double Charges / Oversells</th>
    </tr>
  </thead>
  <tbody>
    {campaign_table_rows}
  </tbody>
</table>

<h3>A. Hidden Viva Fault Execution (Crash + 50&times; Replay)</h3>
<p>To prove resilience against the hidden viva fault (killing the orchestrator between Payment and Inventory and replaying a duplicated message 50 times), we verified both automated campaign runs and live interactive steps:</p>
<ol>
  <li>In <code>verify_phase2.py</code> Test 7, header <code>X-Crash-After-Step: CHARGE_PAYMENT</code> forces <code>os._exit(1)</code> immediately after <code>payment/charge</code> commits. Upon <code>docker compose start orchestrator</code>, <code>recover_on_startup()</code> detects the <code>PAYMENT_CHARGED</code> order lacking a pending outbox row, logs <code>CRASH_RECOVERY_RESUMED</code>, schedules shipping, confirms inventory, and transitions to <code>COMPLETED</code>.</li>
  <li>In Scenario 4 (<code>4_fault_orchestrator_kill_recovery</code>), 15 concurrent sagas were launched across the 110 ms cross-AZ link and <code>docker compose kill orchestrator</code> terminated the container 180 ms into execution. After restart, <strong>15/15</strong> sagas recovered cleanly to <code>COMPLETED</code>.</li>
  <li>In Scenario 5 (<code>5_fault_50x_duplicate_replay_storm</code>) and live AWS dashboard tests, 50 concurrent duplicate <code>POST /checkout</code> requests sharing one <code>Idempotency-Key</code> returned the exact same <code>saga_id</code> and <code>payment_id</code> (49 cached replays) at <strong>78.02 req/s</strong> with <strong>0 duplicate charges</strong> and <strong>0 double stock decrements</strong>.</li>
</ol>

<h3>B. Detailed Scenario-by-Scenario Fault Analysis</h3>
<ul>
  <li><strong>Cross-AZ Latency (<code>tc netem 55ms&plusmn;10ms</code>):</strong> Adding 110 ms RTT per inter-AZ hop increased p50 from 1,272.53 ms to 1,623.18 ms (+350 ms across 3 cross-AZ round trips), closely matching our Phase 0 350 ms cross-AZ prediction.</li>
  <li><strong>5% Cross-AZ Packet Loss:</strong> TCP retransmissions and outbox exponential backoff reduced throughput from 11.31 to 4.53 req/s and raised p99 to 5,538.14 ms, while preserving 100% completion (50/50 ok per run) and zero financial anomalies.</li>
  <li><strong>Ambiguous Payment Timeouts:</strong> Injecting <code>timeout_after_charge</code> on 20% of checkouts (10&times; higher than the brief's 3% rate) dropped throughput to 7.56 req/s due to the 250 ms simulated stall + reconciliation lookup, yet <code>RECONCILE_PAYMENT</code> safely recovered every charged transaction without a second charge.</li>
  <li><strong>20&times; Load Spike:</strong> Bursting 160 requests across 40 concurrent workers raised queue depth (Little's Law <i>L</i>), pushing p50 to 3,198.10 ms and p99 to 3,993.72 ms without dropping requests or breaking stock conservation.</li>
</ul>

<h2>VIII. Observability, Live Dashboard &amp; AWS Cloud Deployment</h2>
<p>All four services export OpenTelemetry spans to Jaeger (<code>:4318</code>), Prometheus histograms to <code>/metrics</code> (<code>:9090</code>), and structured JSON logs with <code>trace_id</code>/<code>span_id</code>. Crucially, the orchestrator injects W3C <code>traceparent</code> context into the PostgreSQL <code>outbox</code> JSON payload (<code>_trace</code>) so asynchronous background recovery preserves end-to-end distributed traces.</p>
<ul>
  <li><strong>Four-Service Failure Trace (Mandatory #7):</strong> Verified Jaeger trace <code>1ce4c8b0a300595a0be17a766fc0e1cc</code> spanning <strong>34 spans</strong> across <code>orchestrator</code>, <code>inventory</code>, <code>payment</code>, and <code>shipping</code> during an injected shipping failure + refund + stock release compensation.</li>
  <li><strong>Cross-AZ <code>tc netem</code> Verification:</strong> <code>ping</code> from <code>orchestrator</code> (AZ-1) to <code>payment</code> (AZ-2) measured <strong>107&ndash;118 ms</strong> steady RTT (avg 141.9 ms with initial ARP), compared to <strong>0.753 ms</strong> intra-AZ RTT to <code>inventory</code>.</li>
</ul>

<div class="fig span-all">
  <img src="{docker_img}" alt="Docker Compose 10-container stack" style="max-height:310px;width:auto;"/>
  <div class="fig-cap"><strong>Fig. 4.</strong> Running 10-container stack in Docker (4 isolated PostgreSQL DBs, 4 FastAPI microservices, Prometheus, and Jaeger).</div>
</div>

<div class="fig span-all">
  <img src="{aws_img}" alt="Live AWS EC2 Saga Flash-Sale Console" style="max-height:310px;width:auto;"/>
  <div class="fig-cap"><strong>Fig. 5.</strong> Live Saga Flash-Sale Web Console deployed on AWS EC2 Free Tier (<code>http://13.60.64.152:8000/</code>), showing 33 live orders (27 completed, 6 compensated), 0 locked/stuck sagas, and 0 double charges.</div>
</div>

<div class="fig span-all">
  <img src="{orders_img}" alt="Live orders_db Saga Outcomes" style="max-height:310px;width:auto;"/>
  <div class="fig-cap"><strong>Fig. 6.</strong> Live <code>orders_db</code> saga table from AWS EC2 displaying both <code>COMPLETED</code> checkouts (with Payment &amp; Shipment IDs) and cleanly <code>COMPENSATED</code> rollbacks (with Shipment ID = <code>-</code>).</div>
</div>

<h3>A. Prometheus Histograms &amp; Structured JSON Log Samples</h3>
<p>Every service exposes <code>/metrics</code> scraped every 5 s by Prometheus using 14 histogram buckets (<code>0.005s</code> to <code>5.0s</code>) to compute exact p50, p99, and p99.9 quantiles via PromQL (<code>histogram_quantile(0.99, sum(rate(http_request_duration_seconds_bucket[1m])) by (le, service))</code>). Simultaneously, <code>JsonFormatter</code> in <code>services/common/telemetry.py</code> correlates every log entry with its active OpenTelemetry span:</p>
<pre>{{"ts": "2026-12-12T13:37:59", "level": "INFO", "service": "orchestrator",
 "msg": "http_request", "method": "POST", "path": "/checkout",
 "status": 502, "latency_ms": 837.95,
 "trace_id": "1ce4c8b0a300595a0be17a766fc0e1cc"}}</pre>

<h2>IX. Cloud Cost Analysis (Mandatory Requirement #8)</h2>
<p>To strictly obey the <strong>&lt; USD 40</strong> cost ceiling while protecting student AWS Free-Tier credits, we configured a $0 Zero-Spend AWS Budget alarm and deployed via <code>scripts/aws_setup.sh</code> onto an AWS <strong><code>t3.micro</code> Free-Tier</strong> EC2 instance (with an automated 2 GB swapfile to support all 10 containers in 1 GB RAM).</p>
<table>
  <thead><tr><th>Environment / Mode</th><th>Hourly Rate</th><th>Time for 1M Requests</th><th>Cost / 1M Req</th><th>Actual Project Spend</th></tr></thead>
  <tbody>
    <tr><td>Local Docker (Windows/WSL2)</td><td>$0.00/hr</td><td>&mdash;</td><td>$0.00</td><td><strong>$0.00</strong></td></tr>
    <tr><td>AWS EC2 <code>t3.micro</code> (Free Tier)</td><td>$0.00/hr (750h free)</td><td>12.57 hrs (Choreo)</td><td><strong>$0.00</strong></td><td><strong>$0.00</strong></td></tr>
    <tr><td>AWS <code>t3.micro</code> On-Demand Equiv.</td><td>$0.0104/hr</td><td>12.57 hrs (Choreo)</td><td><strong>$0.13</strong></td><td>&mdash;</td></tr>
    <tr><td>AWS <code>t3.medium</code> (Orchestration)</td><td>$0.0416/hr</td><td>24.58 hrs (11.3 rps)</td><td><strong>$1.02</strong></td><td>$0.00 (not used)</td></tr>
    <tr><td>AWS <code>t3.medium</code> (Choreography)</td><td>$0.0416/hr</td><td>12.57 hrs (22.1 rps)</td><td><strong>$0.52</strong></td><td>$0.00 (not used)</td></tr>
  </tbody>
</table>
<p>Actual total project cloud expenditure was <strong>$0.00 USD</strong> (100% within the $40 ceiling).</p>

<h2>X. Ethical, Legal, Environmental &amp; Sustainability Impact</h2>
<ul>
  <li><strong>Ethical Impact (Financial Fairness):</strong> Unhandled payment retries during flash sales cause silent double charges that disproportionately harm lower-income consumers through overdraft penalties and multi-day bank holds. Enforcing database-backed <code>idempotency_keys</code> and <code>PAYMENT_UNCERTAIN</code> lookup eliminates unfair billing.</li>
  <li><strong>Legal &amp; Regulatory Compliance (PCI-DSS &amp; GDPR):</strong> The Payment service stores only opaque <code>payment_id</code> tokens rather than raw PAN/CVV card data, minimizing PCI-DSS audit scope. Durable <code>saga_log</code> entries satisfy financial dispute auditability while isolating <code>user_id</code> columns so records can be pseudonymized under GDPR Article 17 (Right to Erasure).</li>
  <li><strong>Environmental Sustainability:</strong> Under 5% packet loss or 50&times; replay storms, naive retry loops amplify CPU and network energy waste. Our exponential outbox backoff (<code>min(0.1 &times; 2^attempts, 2.0)</code>) and O(1) advisory-locked idempotency short-circuiting curb retry-storm power consumption.</li>
</ul>

<h2>XI. Team Contributions &amp; AI-Use Declaration</h2>

<h3>A. Team Member Contributions &amp; Git Artifacts</h3>
<p>All code, container definitions, fault scripts, correctness tests, and live AWS deployments are tracked in Git (<code>11</code> commits on <code>main</code>, from <code>a963ffd</code> to <code>8161fec</code>):</p>
<table>
  <thead><tr><th>Team Member</th><th>Primary Modules Owned</th><th>Verification &amp; Artefacts</th></tr></thead>
  <tbody>
    <tr><td><strong>Suleman Razzaq</strong></td><td><code>services/orchestrator/main.py</code>, <code>ui.py</code>, <code>scripts/aws_setup.sh</code></td><td>Transactional Outbox, Crash Recovery, Live Web Console, AWS EC2 Free-Tier Deploy</td></tr>
    <tr><td><strong>Muzamil Rehman</strong></td><td><code>services/inventory/main.py</code>, <code>payment/main.py</code>, <code>shipping/main.py</code>, <code>idempotency.py</code></td><td>Semantic Locks, 3% Ambiguous Timeout Simulator, ACID Idempotency Helper</td></tr>
    <tr><td><strong>Ali Husnain</strong></td><td><code>scripts/netem.py</code>, <code>telemetry.py</code>, <code>tests/test_saga_properties.py</code>, <code>run_campaign.py</code></td><td>2-AZ <code>tc netem</code>, Jaeger/Prometheus, 10,120 Hypothesis Cases, 45-Run Fault Campaign</td></tr>
  </tbody>
</table>

<h3>B. AI-Use Declaration (Mandatory Deliverable)</h3>
<p>In accordance with CE-439 academic integrity guidelines, the team declares that an AI coding assistant (Antigravity / Google Gemini) was used as a pair-programming and documentation aid for scaffolding FastAPI boilerplate, debugging Docker/WSL2 and plain-HTTP browser compatibility issues (<code>crypto.randomUUID()</code> fallback), structuring the Hypothesis test harness, and formatting this IEEE report. All core distributed engineering decisions (failure model, SLOs, Little's Law sizing, custom SQL semantic locks, outbox crash recovery, and live AWS EC2 deployment) were reviewed, executed, fault-tested, and verified directly by the team members, who take full technical responsibility for every line of code and all empirical measurements reported herein.</p>

<h2>XII. Conclusion &amp; Future Work</h2>
<p>We successfully designed, built, broke, and proved an exactly-once Saga checkout system across four microservices and databases under adversarial faults. Across 10,120 Hypothesis schedules, 1,000,000 simulated orders, 45 live fault-injected Docker runs with 95% confidence intervals, and live AWS EC2 verification, the system maintained <strong>0 double charges</strong> and <strong>0 oversells</strong> at <strong>$0.00</strong> actual cloud spend. Future horizontal scaling beyond single-node IOPS bounds requires sharding hot SKU inventory buckets across multiple rows and replacing the single-process outbox poller with partitioned workers and partial SQL indexes (<code>WHERE status='PENDING'</code>).</p>

<h2>Appendix A: One-Command Reproducibility &amp; Viva Fault Runbook</h2>
<p>All experiments, property tests, and live fault demonstrations reproduce deterministically from the project root:</p>
<pre># 1. Start 10-container 2-AZ stack &amp; apply 110ms cross-AZ RTT
docker compose up -d --build
python scripts/netem.py apply 55 10 0

# 2. Run Phase 2 live fault suite (50x replay, 3% timeout, compensation, crash recovery)
python scripts/verify_phase2.py
python scripts/check_invariants.py

# 3. Run Phase 3 observability check (4-service Jaeger failure trace + Prometheus)
python scripts/verify_phase3.py

# 4. Run Phase 4 Hypothesis proof (10,120 generated cases)
docker compose run --rm --no-deps --entrypoint pytest orchestrator -v --hypothesis-show-statistics

# 5. Run Phase 5 fault campaign (6 fault types x 5 runs + Choreography comparison)
python scripts/run_campaign.py

# 6. Run 1,000,000-order scale &amp; DB index check
python scripts/verify_1m_scale.py</pre>

<h2>Appendix B: Complete Mandatory Requirements Compliance Matrix</h2>
<table>
  <thead><tr><th>#</th><th>CE-439 Mandatory Requirement</th><th>Implemented Evidence in Repository</th></tr></thead>
  <tbody>
    <tr><td>1</td><td>&ge; 5 nodes across &ge; 2 AZs with 80&ndash;150 ms <code>tc netem</code> RTT</td><td>10 containers across <code>az1_net</code> &amp; <code>az2_net</code>; 107&ndash;118 ms steady RTT (<code>scripts/netem.py</code>)</td></tr>
    <tr><td>2</td><td>Written failure model (tolerated vs. outside model, &plusmn;500 ms skew)</td><td>Section II-A &amp; <code>docs/00-design-and-sizing.md</code></td></tr>
    <tr><td>3</td><td>SLOs (p50, p99, p99.9, throughput, availability) &amp; monthly error budget</td><td>Section II-B (43.2 min/month at 99.9% SLO)</td></tr>
    <tr><td>4</td><td>Little's Law / M/M/c sizing before coding + measured gap explanation</td><td>Section V (100&ndash;700 in-flight estimate vs. 11.31&ndash;13.66 req/s single-host)</td></tr>
    <tr><td>5</td><td>Correctness proof (&ge; 10,000 property-based cases)</td><td><code>tests/test_saga_properties.py</code> (10,120 passing cases, 0 failures)</td></tr>
    <tr><td>6</td><td>&ge; 6 fault types &times; &ge; 5 runs with percentiles &amp; 95% CIs</td><td><code>scripts/run_campaign.py</code> (45 runs, <code>results/campaign_summary.csv</code>)</td></tr>
    <tr><td>7</td><td>Prometheus, JSON logs &amp; OpenTelemetry trace across &ge; 3 services on failure</td><td>Jaeger trace <code>1ce4c8b0a300595a0be17a766fc0e1cc</code> (34 spans, 4 services)</td></tr>
    <tr><td>8</td><td>Cost ceiling &lt; USD 40 + actual spend &amp; cost per 1M requests</td><td>$0.00 actual spend (local + AWS <code>t3.micro</code>); $0.13&ndash;$1.02 / 1M equiv.</td></tr>
  </tbody>
</table>

<h2>Appendix C: Property-Based Invariant Model &amp; Live API Surface</h2>
<p>To prevent double-counting or stale assumptions in correctness verification, <code>tests/test_saga_properties.py</code> models all four isolated databases and verifies five formal invariants after <em>every</em> randomized step and at quiescence:</p>
<pre>def assert_step_invariants(self) -&gt; None:
    assert self.available_qty &gt;= 0
    assert self.reserved_qty &gt;= 0
    confirmed_qty = sum(r["qty"] for r in self.reservations.values() if r["status"] == "CONFIRMED")
    held_qty = sum(r["qty"] for r in self.reservations.values() if r["status"] == "HELD")
    assert held_qty == self.reserved_qty
    assert self.available_qty + self.reserved_qty + confirmed_qty == self.initial_stock
    for saga_id, inserts in self.charge_inserts_per_saga.items():
        assert inserts &lt;= 1, f"Double charge detected for {{saga_id}}"</pre>
<p>Additionally, Table A1 documents the complete HTTP surface exposed across the four microservices and observability stack:</p>
<table class="span-all">
  <thead><tr><th style="width:20%">Service &amp; Port</th><th style="width:32%">Endpoint</th><th style="width:48%">Purpose &amp; Fault/Idempotency Semantics</th></tr></thead>
  <tbody>
    <tr><td><code>orchestrator</code> (:8000)</td><td><code>GET /</code>, <code>POST /checkout</code></td><td>Web Console UI; idempotent Saga start + outbox execution</td></tr>
    <tr><td><code>orchestrator</code> (:8000)</td><td><code>POST /choreography/checkout</code></td><td>Event-driven Choreography comparison endpoint</td></tr>
    <tr><td><code>orchestrator</code> (:8000)</td><td><code>GET /sagas/{{id}}/log</code></td><td>Immutable <code>saga_log</code> audit trail per checkout</td></tr>
    <tr><td><code>inventory</code> (:8001)</td><td><code>POST /reserve</code>, <code>/confirm</code>, <code>/release</code></td><td>Idempotent semantic-lock transitions (<code>HELD</code>/<code>CONFIRMED</code>/<code>RELEASED</code>)</td></tr>
    <tr><td><code>payment</code> (:8002)</td><td><code>POST /charge</code>, <code>/refund</code>, <code>GET /payments/by-saga/{{id}}</code></td><td>Idempotent billing + 3% ambiguous timeout simulation &amp; reconciliation</td></tr>
    <tr><td><code>shipping</code> (:8003)</td><td><code>POST /schedule</code>, <code>/cancel</code></td><td>Idempotent fulfillment &amp; compensation handler</td></tr>
  </tbody>
</table>

<h2>Appendix D: Git Commit History &amp; Observed Verification Output</h2>
<p>The project evolved incrementally across six structured engineering phases tracked in Git (<code>main</code> branch):</p>
<pre>a963ffd Phase 1: 4 microservices and Postgres Docker setup
4e6905d Phase 2: idempotency keys, semantic locks, outbox, and crash recovery
076fd8e Phase 3: 2-AZ netem latency, Prometheus, JSON logs, and Jaeger tracing
be89b04 Phase 4: 10,000+ case Hypothesis property-based correctness proof
1b4afff Phase 5: Choreography mode, 6-fault campaign with 95% CIs, and viva commands
70ad3d5 Phase 6: 1M scale proof, AWS setup, and final CE-439 report
9023784 Free-tier AWS setup with auto-swap and Saga UI
f682be2 Use docker compose service names across scripts for portable AWS deploys
803c84c Use 127.0.0.1 and retry 504s in verify_phase2.py
8161fec Fix UI button ID generator for plain HTTP on AWS EC2</pre>
<p>Representative observed output from <code>python scripts/verify_phase2.py</code> and <code>python scripts/check_invariants.py</code> after the final code commit:</p>
<pre>3) Testing 50x concurrent duplicate /checkout replay...
   PASS: 50 concurrent replays -&gt; 1 saga (saga-c61c47361cc7), 1 payment
5) Testing ambiguous payment timeout recovery (after charge &amp; before charge)...
   PASS (timeout_after_charge): steps=['SAGA_STARTED', 'INVENTORY_HELD',
     'PAYMENT_TIMEOUT_AMBIGUOUS', 'PAYMENT_RECONCILED_CHARGED',
     'SHIPPING_SCHEDULED', 'SAGA_COMPLETED']
6) Testing shipping failure compensation (refund + release)...
   PASS: saga-3a113d542ab5 COMPENSATED, payment REFUNDED, stock restored=48314
7) Testing mid-saga orchestrator crash recovery...
   PASS: Crashed saga saga-4521e312d467 recovered to COMPLETED!
INVARIANTS OK: 0 double charges, 0 oversells, 0 leaked locks, 0 stuck sagas.</pre>

<h2>References</h2>
<ol>
  <li>H. Garcia-Molina and K. Salem, &ldquo;Sagas,&rdquo; in <em>Proc. ACM SIGMOD Int. Conf. Management of Data</em>, 1987, pp. 249&ndash;259.</li>
  <li>C. Richardson, <em>Microservices Patterns: With Examples in Java</em>. Manning Publications, 2018 (Ch. 4: Managing Transactions with Sagas &amp; Transactional Outbox).</li>
  <li>M. Kleppmann, <em>Designing Data-Intensive Applications</em>. O&rsquo;Reilly Media, 2017 (Ch. 7&ndash;9: Transactions, Consistency, and Consensus).</li>
  <li>P. Helland, &ldquo;Idempotence Is Not a Medical Condition,&rdquo; <em>ACM Queue</em>, vol. 10, no. 4, pp. 30&ndash;39, 2012.</li>
  <li>D. R. MacIver, Z. Hatfield-Dodds, et al., &ldquo;Hypothesis: A new approach to property-based testing,&rdquo; <em>Journal of Open Source Software</em>, vol. 4, no. 43, p. 1891, 2019.</li>
  <li>OpenTelemetry Authors, &ldquo;OpenTelemetry Python &amp; W3C Trace Context Specification,&rdquo; Cloud Native Computing Foundation (CNCF), 2024.</li>
</ol>

</div>
</body>
</html>"""


def find_browser() -> str:
    candidates = [
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    ]
    for c in candidates:
        if os.path.exists(c):
            return c
    raise FileNotFoundError("Neither Chrome nor Edge found for PDF rendering.")


def count_pdf_pages(pdf_path: Path) -> int:
    data = pdf_path.read_bytes()
    return len(re.findall(rb"/Type\s*/Page\b(?!s)", data))


def main() -> None:
    HTML_PATH.write_text(build_html(), encoding="utf-8")
    browser = find_browser()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_profile:
        subprocess.run(
            [
                browser,
                "--headless",
                "--disable-gpu",
                "--no-first-run",
                "--no-default-browser-check",
                f"--user-data-dir={tmp_profile}",
                "--no-pdf-header-footer",
                f"--print-to-pdf={PDF_PATH}",
                HTML_PATH.as_uri(),
            ],
            check=True,
            timeout=30,
        )
    pages = count_pdf_pages(PDF_PATH)
    print(f"Generated {HTML_PATH.name} and {PDF_PATH.name} -> {pages} pages ({PDF_PATH.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
