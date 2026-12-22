"""Generate the plain-IEEE 12-20 page CE-439 CEP Final Report (HTML + PDF)."""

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
    chart_h = 325
    bar_y0 = 26
    row_h = 30
    left_w = 148
    bar_max_w = 320

    parts = [
        f'<svg viewBox="0 0 560 {chart_h}" xmlns="http://www.w3.org/2000/svg" style="width:100%;height:auto;font-family:Times New Roman,serif;">',
        '<text x="280" y="16" text-anchor="middle" font-size="10.5" font-weight="bold" fill="#000000">Measured p50 and p99 Latency Across All Scenarios (n = 5 runs each)</text>',
    ]
    for tick in (0, 1500, 3000, 4500, 6000):
        x = left_w + (tick / max_p99) * bar_max_w
        parts.append(f'<line x1="{x:.1f}" y1="{bar_y0}" x2="{x:.1f}" y2="{bar_y0 + len(rows)*row_h}" stroke="#cccccc" stroke-width="0.8"/>')
        parts.append(f'<text x="{x:.1f}" y="{bar_y0 + len(rows)*row_h + 13}" text-anchor="middle" font-size="8.5" fill="#000000">{tick} ms</text>')

    for idx, r in enumerate(rows):
        y = bar_y0 + idx * row_h + 4
        p50 = float(r["p50_ms_mean"])
        p99 = float(r["p99_ms_mean"])
        rps = float(r["throughput_rps_mean"])
        w50 = max(2.0, min(bar_max_w, (p50 / max_p99) * bar_max_w))
        w99 = max(2.0, min(bar_max_w, (p99 / max_p99) * bar_max_w))
        name = labels.get(r["scenario"], r["scenario"])
        parts.append(f'<text x="{left_w - 6}" y="{y + 14}" text-anchor="end" font-size="9" fill="#000000">{name}</text>')
        parts.append(f'<rect x="{left_w}" y="{y + 1}" width="{w50:.1f}" height="8.5" fill="#555555"/>')
        parts.append(f'<rect x="{left_w}" y="{y + 11.5}" width="{w99:.1f}" height="8.5" fill="#111111"/>')
        parts.append(f'<text x="{left_w + w99 + 5:.1f}" y="{y + 18}" font-size="8.5" fill="#000000">{p99:.0f} ms ({rps:.1f} rps)</text>')

    parts.append('<rect x="372" y="28" width="10" height="8" fill="#555555"/><text x="386" y="35" font-size="8.5" fill="#000000">p50 Mean</text>')
    parts.append('<rect x="448" y="28" width="10" height="8" fill="#111111"/><text x="462" y="35" font-size="8.5" fill="#000000">p99 Mean</text>')
    parts.append("</svg>")
    return "\n".join(parts)


ARCH_SVG = """<svg viewBox="0 0 640 278" xmlns="http://www.w3.org/2000/svg" style="width:100%;height:auto;font-family:Times New Roman,serif;">
  <rect x="12" y="10" width="276" height="206" fill="none" stroke="#000000" stroke-width="1" stroke-dasharray="4,2"/>
  <text x="22" y="26" font-size="10" font-weight="bold" fill="#000000">AZ-1 (az1_net: 172.28.1.0/24)</text>

  <rect x="352" y="10" width="276" height="206" fill="none" stroke="#000000" stroke-width="1" stroke-dasharray="4,2"/>
  <text x="362" y="26" font-size="10" font-weight="bold" fill="#000000">AZ-2 (az2_net: 172.28.2.0/24)</text>

  <rect x="28" y="40" width="132" height="58" fill="#ffffff" stroke="#000000" stroke-width="1"/>
  <text x="94" y="57" text-anchor="middle" font-size="9.5" font-weight="bold" fill="#000000">Orchestrator (:8000)</text>
  <text x="94" y="71" text-anchor="middle" font-size="8.5" fill="#000000">Saga Log + Outbox Relay</text>
  <text x="94" y="84" text-anchor="middle" font-size="8.5" fill="#000000">Crash Recovery + Web UI</text>

  <rect x="174" y="40" width="102" height="58" fill="#ffffff" stroke="#000000" stroke-width="1"/>
  <text x="225" y="61" text-anchor="middle" font-size="9.5" font-weight="bold" fill="#000000">orders_db</text>
  <text x="225" y="75" text-anchor="middle" font-size="8" fill="#000000">orders, saga_log,</text>
  <text x="225" y="87" text-anchor="middle" font-size="8" fill="#000000">outbox (PG 16)</text>

  <rect x="28" y="138" width="132" height="58" fill="#ffffff" stroke="#000000" stroke-width="1"/>
  <text x="94" y="156" text-anchor="middle" font-size="9.5" font-weight="bold" fill="#000000">Inventory (:8001)</text>
  <text x="94" y="170" text-anchor="middle" font-size="8.5" fill="#000000">Semantic Locks (HELD /</text>
  <text x="94" y="183" text-anchor="middle" font-size="8.5" fill="#000000">CONFIRMED / RELEASED)</text>

  <rect x="174" y="138" width="102" height="58" fill="#ffffff" stroke="#000000" stroke-width="1"/>
  <text x="225" y="159" text-anchor="middle" font-size="9.5" font-weight="bold" fill="#000000">inventory_db</text>
  <text x="225" y="173" text-anchor="middle" font-size="8" fill="#000000">items, reservations,</text>
  <text x="225" y="185" text-anchor="middle" font-size="8" fill="#000000">idempotency_keys</text>

  <rect x="366" y="40" width="132" height="58" fill="#ffffff" stroke="#000000" stroke-width="1"/>
  <text x="432" y="57" text-anchor="middle" font-size="9.5" font-weight="bold" fill="#000000">Payment (:8002)</text>
  <text x="432" y="71" text-anchor="middle" font-size="8.5" fill="#000000">Idempotency Keys +</text>
  <text x="432" y="84" text-anchor="middle" font-size="8.5" fill="#000000">3% Ambiguous Timeout</text>

  <rect x="512" y="40" width="102" height="58" fill="#ffffff" stroke="#000000" stroke-width="1"/>
  <text x="563" y="61" text-anchor="middle" font-size="9.5" font-weight="bold" fill="#000000">payments_db</text>
  <text x="563" y="75" text-anchor="middle" font-size="8" fill="#000000">payments (UNIQUE</text>
  <text x="563" y="87" text-anchor="middle" font-size="8" fill="#000000">saga_id), idem_keys</text>

  <rect x="366" y="138" width="132" height="58" fill="#ffffff" stroke="#000000" stroke-width="1"/>
  <text x="432" y="156" text-anchor="middle" font-size="9.5" font-weight="bold" fill="#000000">Shipping (:8003)</text>
  <text x="432" y="170" text-anchor="middle" font-size="8.5" fill="#000000">Idempotent /schedule</text>
  <text x="432" y="183" text-anchor="middle" font-size="8.5" fill="#000000">and /cancel Handlers</text>

  <rect x="512" y="138" width="102" height="58" fill="#ffffff" stroke="#000000" stroke-width="1"/>
  <text x="563" y="159" text-anchor="middle" font-size="9.5" font-weight="bold" fill="#000000">shipping_db</text>
  <text x="563" y="173" text-anchor="middle" font-size="8" fill="#000000">shipments,</text>
  <text x="563" y="185" text-anchor="middle" font-size="8" fill="#000000">idempotency_keys</text>

  <line x1="160" y1="69" x2="174" y2="69" stroke="#000000" stroke-width="1"/>
  <line x1="160" y1="167" x2="174" y2="167" stroke="#000000" stroke-width="1"/>
  <line x1="498" y1="69" x2="512" y2="69" stroke="#000000" stroke-width="1"/>
  <line x1="498" y1="167" x2="512" y2="167" stroke="#000000" stroke-width="1"/>
  <line x1="88" y1="98" x2="88" y2="138" stroke="#000000" stroke-width="1.2"/>
  <text x="58" y="122" font-size="8" fill="#000000">0.75 ms</text>

  <path d="M 126 98 L 126 116 L 395 116 L 395 98" fill="none" stroke="#000000" stroke-width="1.5"/>
  <path d="M 126 116 L 395 116 L 395 138" fill="none" stroke="#000000" stroke-width="1.1" stroke-dasharray="3,2"/>
  <rect x="275" y="102" width="88" height="28" fill="#ffffff" stroke="#000000" stroke-width="1"/>
  <text x="319" y="114" text-anchor="middle" font-size="8.5" font-weight="bold" fill="#000000">tc netem</text>
  <text x="319" y="125" text-anchor="middle" font-size="8" fill="#000000">107-118 ms RTT</text>

  <rect x="12" y="228" width="616" height="38" fill="#ffffff" stroke="#000000" stroke-width="1"/>
  <text x="320" y="244" text-anchor="middle" font-size="9.5" font-weight="bold" fill="#000000">Observability Plane (obs_net: 172.28.20.0/24)</text>
  <text x="320" y="258" text-anchor="middle" font-size="8.5" fill="#000000">Prometheus (:9090, 5s /metrics scrape)  |  Jaeger All-in-One (:16686 UI, :4318 OTLP HTTP)  |  JSON Structured Logs</text>
</svg>"""


SAGA_FSM_SVG = """<svg viewBox="0 0 600 176" xmlns="http://www.w3.org/2000/svg" style="width:100%;height:auto;font-family:Times New Roman,serif;">
  <defs>
    <marker id="arr" markerWidth="6" markerHeight="6" refX="5" refY="3" orient="auto">
      <path d="M0,0 L6,3 L0,6 Z" fill="#000000"/>
    </marker>
  </defs>
  <rect x="12" y="26" width="76" height="32" fill="#ffffff" stroke="#000000"/>
  <text x="50" y="45" text-anchor="middle" font-size="9" font-weight="bold">STARTED</text>

  <rect x="110" y="26" width="96" height="32" fill="#ffffff" stroke="#000000"/>
  <text x="158" y="45" text-anchor="middle" font-size="9" font-weight="bold">INVENTORY_HELD</text>

  <rect x="228" y="26" width="106" height="32" fill="#ffffff" stroke="#000000"/>
  <text x="281" y="45" text-anchor="middle" font-size="9" font-weight="bold">PAYMENT_CHARGED</text>

  <rect x="356" y="26" width="118" height="32" fill="#ffffff" stroke="#000000"/>
  <text x="415" y="45" text-anchor="middle" font-size="9" font-weight="bold">SHIPPING_SCHEDULED</text>

  <rect x="496" y="26" width="92" height="32" fill="#ffffff" stroke="#000000" stroke-width="1.8"/>
  <text x="542" y="45" text-anchor="middle" font-size="9" font-weight="bold">COMPLETED</text>

  <rect x="228" y="94" width="106" height="32" fill="#ffffff" stroke="#000000" stroke-dasharray="3,2"/>
  <text x="281" y="108" text-anchor="middle" font-size="8.5" font-weight="bold">PAYMENT_</text>
  <text x="281" y="119" text-anchor="middle" font-size="8.5" font-weight="bold">UNCERTAIN</text>

  <rect x="366" y="124" width="102" height="32" fill="#ffffff" stroke="#000000"/>
  <text x="417" y="143" text-anchor="middle" font-size="9" font-weight="bold">COMPENSATING</text>

  <rect x="496" y="124" width="92" height="32" fill="#ffffff" stroke="#000000" stroke-width="1.8"/>
  <text x="542" y="143" text-anchor="middle" font-size="9" font-weight="bold">COMPENSATED</text>

  <rect x="12" y="124" width="76" height="32" fill="#ffffff" stroke="#000000" stroke-width="1.8"/>
  <text x="50" y="143" text-anchor="middle" font-size="9" font-weight="bold">FAILED</text>

  <line x1="88" y1="42" x2="108" y2="42" stroke="#000000" marker-end="url(#arr)"/>
  <line x1="206" y1="42" x2="226" y2="42" stroke="#000000" marker-end="url(#arr)"/>
  <line x1="334" y1="42" x2="354" y2="42" stroke="#000000" marker-end="url(#arr)"/>
  <line x1="474" y1="42" x2="494" y2="42" stroke="#000000" marker-end="url(#arr)"/>

  <line x1="50" y1="58" x2="50" y2="122" stroke="#000000" marker-end="url(#arr)"/>
  <text x="54" y="94" font-size="7.5">no stock</text>

  <line x1="281" y1="58" x2="281" y2="92" stroke="#000000" marker-end="url(#arr)"/>
  <text x="285" y="78" font-size="7.5">504 timeout</text>
  <path d="M240,94 Q210,76 240,60" fill="none" stroke="#000000" marker-end="url(#arr)"/>
  <text x="168" y="80" font-size="7.5">reconciled</text>

  <line x1="334" y1="112" x2="364" y2="136" stroke="#000000" marker-end="url(#arr)"/>
  <line x1="417" y1="58" x2="417" y2="122" stroke="#000000" marker-end="url(#arr)"/>
  <text x="421" y="93" font-size="7.5">ship fail (refund + release)</text>
  <line x1="468" y1="140" x2="494" y2="140" stroke="#000000" marker-end="url(#arr)"/>
</svg>"""


def build_html() -> str:
    rows = load_campaign_rows()
    campaign_svg = build_campaign_svg(rows)
    aws_img = img_data_uri("aws_dashboard.jpg")
    orders_img = img_data_uri("orders_table.jpg")
    docker_img = img_data_uri("docker_stack.png")
    stopped_img = img_data_uri("aws_ec2_stopped.png")

    campaign_table_rows = "\n".join(
        f"""<tr>
          <td>{r['scenario']}</td>
          <td>{r['p50_ms_mean']} ({r['p50_ci95_lo']}-{r['p50_ci95_hi']})</td>
          <td>{r['p99_ms_mean']} ({r['p99_ci95_lo']}-{r['p99_ci95_hi']})</td>
          <td>{r['p99_9_ms_mean']}</td>
          <td>{r['throughput_rps_mean']} ({r['rps_ci95_lo']}-{r['rps_ci95_hi']})</td>
          <td>{r['double_charges']} / {r['negative_stock_rows']}</td>
        </tr>"""
        for r in rows
    )

    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="UTF-8"/>
<title>CE-439 CEP Report - Exactly-Once Saga Orchestration</title>
<style>
  @page {{
    size: letter;
    margin: 0.78in 0.70in 0.80in 0.70in;
    @bottom-center {{
      content: counter(page);
      font-family: "Times New Roman", Times, serif;
      font-size: 9.5pt;
      color: #000000;
    }}
  }}
  * {{
    font-style: normal;
    color: #000000;
    background: transparent;
  }}
  body {{
    font-family: "Times New Roman", Times, serif;
    font-size: 10.2pt;
    line-height: 1.48;
    margin: 0;
  }}
  .ieee-header {{
    text-align: center;
    margin-bottom: 14px;
  }}
  .ieee-title {{
    font-size: 17pt;
    font-weight: bold;
    line-height: 1.22;
    margin: 0 0 8px 0;
  }}
  .ieee-sub {{
    font-size: 10pt;
    line-height: 1.42;
    margin: 0;
  }}
  .two-col {{
    column-count: 2;
    column-gap: 20px;
    text-align: justify;
  }}
  .span-all {{
    column-span: all;
    margin: 10px 0;
    break-inside: avoid;
  }}
  h2 {{
    font-size: 10.6pt;
    font-weight: bold;
    text-transform: uppercase;
    text-align: center;
    margin: 13px 0 6px 0;
    break-after: avoid;
  }}
  h3 {{
    font-size: 10.2pt;
    font-weight: bold;
    text-align: left;
    margin: 9px 0 4px 0;
    break-after: avoid;
  }}
  p {{ margin: 0 0 7px 0; }}
  ul, ol {{ margin: 0 0 8px 0; padding-left: 16px; }}
  li {{ margin-bottom: 4px; }}
  table {{
    width: 100%;
    border-collapse: collapse;
    font-size: 8.4pt;
    margin: 6px 0 10px 0;
    break-inside: avoid;
    table-layout: fixed;
    word-wrap: break-word;
    overflow-wrap: anywhere;
  }}
  th, td {{
    border-top: 0.75pt solid #000000;
    border-bottom: 0.75pt solid #000000;
    padding: 4px 5px;
    text-align: left;
    vertical-align: top;
  }}
  th {{
    border-top: 1.2pt solid #000000;
    border-bottom: 1.2pt solid #000000;
    font-weight: bold;
  }}
  .tbl-cap {{
    text-align: center;
    font-size: 9pt;
    font-weight: bold;
    margin: 8px 0 3px 0;
    break-after: avoid;
  }}
  code, pre {{
    font-family: "Courier New", Consolas, monospace;
    font-size: 8pt;
  }}
  pre {{
    padding: 4px 0 4px 8px;
    border-left: 1pt solid #666666;
    white-space: pre-wrap;
    break-inside: avoid;
    margin: 5px 0 8px 0;
    line-height: 1.32;
  }}
  .fig {{
    margin: 8px 0 10px 0;
    break-inside: avoid;
    text-align: center;
  }}
  .fig img {{
    max-width: 100%;
    height: auto;
  }}
  .fig-cap {{
    font-size: 8.6pt;
    margin-top: 4px;
    text-align: left;
  }}
  .eq {{
    text-align: center;
    margin: 6px 0;
    font-size: 10pt;
  }}
  a {{
    color: #000000;
    text-decoration: none;
  }}
</style>
</head>
<body>

<div class="ieee-header">
  <div class="ieee-title">Design, Build, Break, and Prove: Exactly-Once Saga Orchestration Across Unreliable Payment, Inventory, and Shipping Microservices</div>
  <p class="ieee-sub">
    Air University, E-9 Campus, Islamabad, Pakistan<br/>
    CE-439 &ndash; Cloud and Distributed Computing (Fall 2025) &bull; Topic 1 (Due: 26 December 2025)<br/>
    Submitted to Engr. Muhammad Naveed Khurshid<br/>
    Submitted by <strong>ALI HUSNAIN (230601)</strong>, <strong>MUZAMIL REHMAN (230663)</strong>, and <strong>SULEMAN RAZZAQ (233013)</strong><br/>
    Repository: https://github.com/233013-sudo/ce439-saga-checkout
  </p>
</div>

<div class="two-col">

<p><strong>Abstract&mdash;</strong>When an online flash-sale checkout spans multiple microservices that each keep their own private database, normal single-database transactions no longer work. Simple retries can charge a customer twice, while reading uncommitted stock can let two buyers purchase the last item at the same time. In this project, we built and tested a checkout workflow using the Saga pattern in Python 3.12 (FastAPI) and PostgreSQL 16 across four separate services: Orchestrator, Inventory, Payment, and Shipping. Instead of relying on an existing workflow engine, we wrote our own idempotency-key wrapper with PostgreSQL advisory locks, semantic inventory locks (available_qty and reserved_qty), a durable saga_log, a transactional outbox table, payment timeout reconciliation, and startup crash recovery. We ran ten containers across two simulated availability zones with Linux tc netem adding 107 to 118 ms round-trip delay, and we also deployed the system on an AWS EC2 t3.micro Free-Tier instance with zero spend. Across 10,120 generated Hypothesis test cases, a 1,000,000-order scale simulation, and 45 live fault-injection runs with 95% confidence intervals, the system produced zero double charges, zero oversold items, and zero stuck orders. Comparing orchestration with choreography under the same 110 ms cross-zone delay showed choreography reached 22.10 req/s versus 11.30 req/s for orchestration, though choreography cannot centrally recover if a service crashes mid-order.</p>

<p><strong>Keywords&mdash;</strong>Distributed transactions, Saga orchestration, transactional outbox, idempotency keys, semantic locks, fault injection, Hypothesis testing, OpenTelemetry.</p>

<h2>I. INTRODUCTION</h2>

<h3>A. Problem statement</h3>
<p>Most classroom distributed projects work cleanly on one laptop because requests arrive slowly and no process ever dies halfway through an order. Real flash sales behave very differently. A buyer clicks checkout, inventory is reserved, the payment gateway takes too long and times out 3% of the time (sometimes after already charging the card), or the coordinator crashes right after taking money and before notifying shipping. If the client or a retry worker sends the same request again without care, the customer gets billed twice or two shoppers buy the same physical phone.</p>
<p>Our goal in this Complex Engineering Problem (CEP) was to build an end-to-end checkout system that keeps working safely when attacked by crashes, duplicate messages, packet loss, network delays, and traffic bursts. Rather than using Temporal, Camunda, AWS Step Functions, or Debezium to solve coordination for us, we implemented the Saga state machine, outbox table, idempotency checks, and semantic locks directly in Python and SQL.</p>

<h3>B. Scope and stakeholder trade-offs</h3>
<p>The project targets four independent microservices, each owning its own PostgreSQL 16 database. During a flash sale, four stakeholders pull the design in different directions. End users want fast responses and never want to be billed twice. Finance and compliance teams require a permanent audit trail showing why an order was completed or refunded. System operators need clear logs, metrics, and traces when a failure crosses services. Finally, cloud budget limits keep the entire test setup under USD 40.</p>
<p>No single design gives every stakeholder everything at once. Keeping a durable saga log and writing idempotency keys to disk adds extra PostgreSQL commits, which raises latency and lowers single-node throughput. Skipping those writes speeds up normal checkouts, as seen in our choreography mode, but makes crash recovery unreliable. Table I summarizes how these competing demands shaped our choices, and Table II maps the work to Washington Accord complex engineering attributes WP1 through WP7.</p>

<div class="tbl-cap">TABLE I. STAKEHOLDER CONFLICTS AND DESIGN COMPROMISES</div>
<table>
  <thead><tr><th>Stakeholder</th><th>Main priority</th><th>Measured conflict</th></tr></thead>
  <tbody>
    <tr><td>End user</td><td>Fast checkout, no double billing</td><td>Target p99 under 400 ms conflicts with extra reconciliation lookups after timeouts.</td></tr>
    <tr><td>Finance / regulator</td><td>Complete audit history and PCI/GDPR care</td><td>Requires durable saga_log and idempotency_keys commits, adding disk fsync latency.</td></tr>
    <tr><td>Platform operator</td><td>Automatic recovery and clear traces</td><td>Outbox polling, OpenTelemetry spans, and Prometheus scraping add CPU overhead.</td></tr>
    <tr><td>Cloud FinOps</td><td>Total test cost under USD 40</td><td>Running on a laptop and Free-Tier t3.micro limits raw disk IOPS compared to 2,000 req/s.</td></tr>
  </tbody>
</table>

<div class="tbl-cap">TABLE II. WASHINGTON ACCORD ATTRIBUTES (WP1-WP7)</div>
<table>
  <thead><tr><th>Attribute</th><th>How our system addresses it</th></tr></thead>
  <tbody>
    <tr><td>WP1 (Knowledge depth)</td><td>Used CAP/PACELC reasoning, Little's Law (L = &lambda;W), M/M/c bounds, and Saga compensation rules.</td></tr>
    <tr><td>WP2 (Conflicting goals)</td><td>Traded extra outbox disk writes for guaranteed recovery compared to faster choreography.</td></tr>
    <tr><td>WP3 (Analysis depth)</td><td>Measured latency and throughput gaps at 1M DB rows and traced them to hot-row locks and index scans.</td></tr>
    <tr><td>WP4 (Unfamiliar faults)</td><td>Tested charged-after-timeout 504 errors, 50x duplicate storms, +/-500 ms clock skew, and mid-saga kills.</td></tr>
    <tr><td>WP5 (Beyond standards)</td><td>Defined numeric SLOs, a 43.2-minute monthly error budget, and 10,120 property-test cases.</td></tr>
    <tr><td>WP6 (Stakeholders)</td><td>Balanced user latency, financial accuracy, operator tracing, and zero cloud overspend.</td></tr>
    <tr><td>WP7 (Interdependence)</td><td>Showed how semantic locks, outbox writes, and cross-AZ tc netem jointly change p99 and cost per 1M calls.</td></tr>
  </tbody>
</table>

<h2>II. FAILURE MODEL, SLOS, AND ERROR BUDGET</h2>

<h3>A. Written failure model</h3>
<p>Before writing application code, we wrote down which failures our checkout system is built to survive and which failures fall outside the model.</p>
<p>Within our model, any container (including the orchestrator) can suffer a crash-recovery stop (SIGKILL or docker kill) at any point and restart cleanly. Messages can be duplicated up to 50 times in parallel or arrive out of order. Up to 5% of cross-zone packets can be dropped, and round-trip latency between availability zones sits between 80 and 150 ms. The payment gateway is allowed to time out 3% of the time, including the tricky case where it commits the charge in payments_db first and then stalls before returning HTTP 504. System clocks across nodes may drift by up to +/-500 ms; because all ordering uses PostgreSQL BIGSERIAL IDs and explicit state transitions rather than wall-clock timestamps, clock skew does not reorder saga steps.</p>
<p>Three situations sit outside our failure model and are not tolerated: permanent disk corruption on a database volume without backups, simultaneous failure of all containers across both availability zones, and malicious internal services forging database rows (Byzantine faults).</p>

<h3>B. Service level objectives and monthly error budget</h3>
<p>Table III lists the numerical targets set at the start of the project. For availability at 99.9% over a 30-day month (30 x 24 x 60 = 43,200 minutes), the allowed downtime budget is:</p>
<div class="eq">Error Budget = 43,200 min x (1 - 0.999) = 43.2 minutes / month</div>

<div class="tbl-cap">TABLE III. NUMERIC SLO TARGETS</div>
<table>
  <thead><tr><th>SLO metric</th><th>Target value</th><th>Notes</th></tr></thead>
  <tbody>
    <tr><td>Throughput</td><td>2,000 checkouts/s</td><td>Peak flash-sale goal; single-node Docker gap explained in Section V.</td></tr>
    <tr><td>p50 latency</td><td>&lt; 40 ms (same AZ), &lt; 120 ms (cross AZ)</td><td>User-facing checkout responsiveness.</td></tr>
    <tr><td>p99 latency</td><td>&lt; 400 ms</td><td>Tail target including normal variance.</td></tr>
    <tr><td>p99.9 latency</td><td>&lt; 900 ms</td><td>Allows one payment reconciliation hop.</td></tr>
    <tr><td>Availability</td><td>99.9% monthly</td><td>43.2 minutes/month error budget.</td></tr>
    <tr><td>Durability</td><td>0 double charges, 0 oversells / 1M orders</td><td>Hard conservation invariant.</td></tr>
  </tbody>
</table>

<h2>III. SYSTEM ARCHITECTURE AND CORE ALGORITHMS</h2>

<p>We deployed ten Docker containers across four isolated virtual networks in docker-compose.yml, as shown in Fig. 1. AZ-1 (az1_net, 172.28.1.0/24) hosts the Orchestrator, orders_db, Inventory, and inventory_db. AZ-2 (az2_net, 172.28.2.0/24) hosts Payment, payments_db, Shipping, and shipping_db. Cross-zone requests pass over backbone_net (172.28.10.0/24), where scripts/netem.py applies 55 ms +/- 10 ms one-way tc netem delay on each side so round-trip delay stays between 107 and 118 ms. Prometheus and Jaeger sit on obs_net (172.28.20.0/24).</p>

<div class="fig span-all">
  {ARCH_SVG}
  <div class="fig-cap">Fig. 1. Ten-container deployment topology across two simulated Availability Zones (az1_net and az2_net), the tc netem cross-AZ link (107 to 118 ms measured RTT), and the observability plane (obs_net).</div>
</div>

<h3>A. Idempotency keys and advisory locks</h3>
<p>Every request that changes state requires an Idempotency-Key header. Clients send a key on POST /checkout, and the orchestrator derives deterministic step keys such as saga_id:reserve, saga_id:charge, and saga_id:schedule. In services/common/idempotency.py, each service runs the business SQL and saves the JSON result inside one ACID PostgreSQL transaction:</p>
<pre>async with conn.transaction():
    await conn.execute(
        "SELECT pg_advisory_xact_lock(hashtext($1))", key)
    existing = await conn.fetchrow(
        "SELECT status_code, response_body "
        "FROM idempotency_keys WHERE key=$1", key)
    if existing:
        return existing["status_code"], json.loads(
            existing["response_body"]), True
    status_code, body = await fn(conn)
    await conn.execute(
        "INSERT INTO idempotency_keys(key,status_code,"
        "response_body) VALUES($1,$2,$3::jsonb)",
        key, status_code, json.dumps(body))
    return status_code, body, False</pre>
<p>Taking pg_advisory_xact_lock on the key hash forces duplicate concurrent calls to wait behind the first transaction instead of crashing on a unique key violation. Once the first call commits, all 49 remaining duplicates read the saved response and return immediately.</p>

<h3>B. Semantic locks in inventory</h3>
<p>Because sagas do not hold cross-service locks until the whole order finishes, subtracting directly from stock can expose temporary values to other shoppers. In services/inventory/main.py, we separated stock into available_qty and reserved_qty, both protected by SQL CHECK (&gt;= 0) constraints, and added a reservations table tracking HELD, CONFIRMED, and RELEASED states. Reserving stock moves units from available_qty into reserved_qty. Confirming after shipping decrements reserved_qty, while compensation moves units back to available_qty. Other sagas only read available_qty, preventing dirty reads and overselling.</p>

<h3>C. Durable saga log, outbox relay, and crash recovery</h3>
<p>When a checkout starts, the orchestrator inserts a row into orders, writes SAGA_STARTED to saga_log, and inserts RESERVE_INVENTORY into outbox in one transaction. A background relay loop claims pending rows using FOR UPDATE SKIP LOCKED so work is never dropped. After calling a downstream service, _transition() marks the outbox row DONE, updates orders.status, appends the step to saga_log, and inserts the next outbox command atomically. Fig. 2 shows all forward, reconciliation, and compensation paths.</p>

<div class="fig">
  {SAGA_FSM_SVG}
  <div class="fig-cap">Fig. 2. Saga finite state machine showing forward steps, PAYMENT_UNCERTAIN reconciliation after a 504 timeout, and backward compensation.</div>
</div>

<p>On container startup, recover_on_startup() resets any IN_PROGRESS outbox tasks back to PENDING and checks for any non-terminal orders missing an active outbox entry, queuing the next step so interrupted sagas finish after a crash.</p>

<h3>D. Isolated PostgreSQL schemas</h3>
<p>Each of the four services owns its own PostgreSQL instance with zero shared tables or cross-service joins:</p>
<pre>-- orders_db (Orchestrator)
CREATE TABLE orders (
  saga_id TEXT PRIMARY KEY,
  idempotency_key TEXT UNIQUE NOT NULL,
  user_id TEXT NOT NULL, sku TEXT NOT NULL,
  qty INT NOT NULL, amount NUMERIC(10,2) NOT NULL,
  status TEXT NOT NULL, payment_id TEXT,
  shipment_id TEXT, error_detail TEXT,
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
  reserved_qty  INT NOT NULL DEFAULT 0
    CHECK (reserved_qty &gt;= 0)
);
CREATE TABLE reservations (
  saga_id TEXT PRIMARY KEY, sku TEXT NOT NULL,
  qty INT NOT NULL CHECK (qty &gt; 0),
  status TEXT NOT NULL
    CHECK (status IN ('HELD','CONFIRMED','RELEASED'))
);

-- payments_db and shipping_db
CREATE TABLE payments (
  payment_id TEXT PRIMARY KEY,
  saga_id TEXT UNIQUE NOT NULL,
  user_id TEXT NOT NULL, amount NUMERIC(10,2) NOT NULL,
  status TEXT NOT NULL
    CHECK (status IN ('CHARGED','REFUNDED'))
);
CREATE TABLE shipments (
  shipment_id TEXT PRIMARY KEY,
  saga_id TEXT UNIQUE NOT NULL,
  sku TEXT NOT NULL, qty INT NOT NULL,
  status TEXT NOT NULL
    CHECK (status IN ('SCHEDULED','CANCELLED'))
);</pre>

<h3>E. Handling 3% ambiguous payment timeouts</h3>
<p>In services/payment/main.py, setting PAYMENT_TIMEOUT_RATE=0.03 randomly triggers either timeout_before_charge or timeout_after_charge. In timeout_after_charge, the service commits the charge inside payments_db and writes the idempotency record first, then pauses 250 ms and raises HTTP 504. Instead of blindly refunding or starting a fresh charge, the orchestrator moves to PAYMENT_UNCERTAIN and runs RECONCILE_PAYMENT, which queries GET /payments/by-saga/{{saga_id}}. If the charge already committed, the saga continues smoothly to shipping; otherwise, it retries with the exact same Idempotency-Key.</p>

<h3>F. Choreography variant for comparison</h3>
<p>To compare orchestration against choreography under the same network conditions, we added peer-to-peer event endpoints behind POST /choreography/checkout. After recording CHOREO_STARTED, the orchestrator sends an order-created event to Inventory, which forwards inventory-reserved to Payment, which forwards payment-charged to Shipping inside AZ-2, before Shipping confirms Inventory and notifies the Order service.</p>

<h2>IV. ORCHESTRATION VS. CHOREOGRAPHY COMPARISON</h2>

<p>We ran five rounds of 60 concurrent checkouts on both modes across the 110 ms cross-AZ tc netem link. Table IV summarizes the measured results, and Table V lists why other coordination choices were not picked as our primary design.</p>

<div class="tbl-cap">TABLE IV. ORCHESTRATION VS. CHOREOGRAPHY (110 MS RTT, N = 5)</div>
<table>
  <thead><tr><th>Metric</th><th>Orchestration</th><th>Choreography</th></tr></thead>
  <tbody>
    <tr><td>Throughput (95% CI)</td><td>11.30 req/s (10.48-12.12)</td><td>22.10 req/s (21.05-23.16)</td></tr>
    <tr><td>p50 latency (95% CI)</td><td>1,612.44 ms (1,506-1,719)</td><td>764.08 ms (703-826)</td></tr>
    <tr><td>p99 latency (95% CI)</td><td>2,104.79 ms (1,815-2,395)</td><td>1,177.87 ms (1,097-1,259)</td></tr>
    <tr><td>Crash recovery</td><td>15/15 recovered on kill</td><td>No central saga log</td></tr>
    <tr><td>Double charges / oversells</td><td>0 / 0</td><td>0 / 0</td></tr>
  </tbody>
</table>

<p>Choreography ran roughly twice as fast because Payment and Shipping sit in the same zone (0.75 ms apart) and skip writing outbox transitions back to orders_db. Even so, we chose orchestration for checkout because money and stock must recover automatically if any node dies mid-flight.</p>

<div class="tbl-cap">TABLE V. ALTERNATIVE DESIGNS CONSIDERED</div>
<table>
  <thead><tr><th>Option</th><th>Main strength</th><th>Reason not chosen</th></tr></thead>
  <tbody>
    <tr><td>Two-Phase Commit (2PC)</td><td>Strong cross-DB locks</td><td>Blocks when links partition across AZs and stalls at 110 ms RTT.</td></tr>
    <tr><td>Managed engine (Temporal)</td><td>Built-in timers/retries</td><td>Not allowed by CEP tool rules (algorithm must be built by the team).</td></tr>
    <tr><td>Event Choreography</td><td>Fewer network hops</td><td>Difficult to recover stuck sagas centrally after a mid-event crash.</td></tr>
    <tr><td>Outbox Orchestration</td><td>Deterministic recovery</td><td>Chosen: keeps per-service invariants safe and supports startup recovery.</td></tr>
  </tbody>
</table>

<h2>V. SIZING ESTIMATES AND MEASURED PERFORMANCE GAP</h2>

<p>Before running benchmarks, we used Little's Law (L = &lambda;W) and an M/M/c model (&rho; = &lambda; / c&mu;) to estimate concurrency. At our target arrival rate of &lambda; = 2,000 checkouts/s and an assumed same-AZ average latency of W = 0.05 s, concurrency is L = 100 active sagas (~12,000 SQL TPS across four databases). Across a 100 ms cross-AZ link with three sequential RPCs (W &approx; 0.35 s), expected in-flight concurrency rises to L = 2,000 x 0.35 = 700 sagas. With a 20-connection pool per service (c = 20) and ~50 ms local service work (&mu; = 20 req/s per channel), a single instance hits c&mu; = 400 req/s even before counting row locks.</p>
<p>In actual single-laptop Docker runs, throughput measured 13.66 req/s in the same-AZ baseline (p50 = 1,272.53 ms) and 11.31 req/s across the 110 ms link (p50 = 1,623.18 ms). Four real bottlenecks caused this gap between theory and laptop measurements. First, every test order updated the exact same SKU-PHONE row in inventory_db, forcing PostgreSQL row locks to serialize concurrent buyers one at a time; sharding hot inventory across multiple SKU buckets would remove that bottleneck. Second, each saga commits six or more synchronous fsync transactions across four separate Postgres containers sharing one laptop disk. Third, one Python uvicorn process handled HTTP serving, span export, and outbox polling while ten containers competed for CPU. Fourth, when we seeded 1,000,000 historical rows into orders_db (reach 1,002,629 rows) in scripts/verify_1m_scale.py, live p50 latency rose to 2,678.72 ms (p99 = 9,748.8 ms) because idx_outbox_pending indexed completed DONE rows alongside PENDING ones; switching to a partial index (WHERE status='PENDING') keeps pending scans constant-time.</p>

<h2>VI. CORRECTNESS PROOF AND SCALE EVIDENCE</h2>

<p>To verify correctness beyond manual test runs, we wrote a property-based test suite in tests/test_saga_properties.py using Hypothesis along with a 1,000,000-order scale verifier in scripts/verify_1m_scale.py. Table VI reports the exact test counts and results.</p>

<div class="tbl-cap span-all">TABLE VI. CORRECTNESS AND 1-MILLION-ORDER VERIFICATION RESULTS</div>
<table class="span-all">
  <thead><tr><th style="width:26%">Test suite</th><th style="width:16%">Scale</th><th style="width:34%">Faults injected</th><th style="width:24%">Observed result</th></tr></thead>
  <tbody>
    <tr><td>test_adversarial_saga_invariants</td><td>10,000 cases</td><td>Concurrent buyers, duplicate keys, 50x step replays, crashes, 3% timeouts</td><td>10,000 passed, 0 failed (170.05 s)</td></tr>
    <tr><td>test_viva_crash_and_50x_replay_invariant</td><td>120 cases</td><td>Crash between Payment and Inventory plus 50x replay across all modes</td><td>120 passed, 0 failed (0.36 s)</td></tr>
    <tr><td>verify_1m_scale.py (Part A)</td><td>1,000,000 orders</td><td>3% timeouts (18,060 reconciled), 5% duplicates, 0.5% shipping fails</td><td>0 double charges, 0 oversells (0.86 s)</td></tr>
    <tr><td>verify_1m_scale.py (Part B)</td><td>1,002,629 rows</td><td>45 live HTTP checkouts against 1M-row orders and outbox tables</td><td>p50 = 2,678.72 ms, 0 errors</td></tr>
  </tbody>
</table>

<p>After every randomized step and at the end of every run, the suite asserted five invariants: physical charge inserts per saga stay at most 1; available_qty + reserved_qty + confirmed_qty always equals initial stock; reserved_qty returns to zero when idle; order, payment, inventory, and shipment statuses agree; and no sagas remain stuck in intermediate states.</p>

<h2>VII. FAULT-INJECTION CAMPAIGN RESULTS</h2>

<p>We ran six distinct fault types plus a same-AZ baseline and the orchestration-versus-choreography comparison using scripts/run_campaign.py. Each scenario ran five times (45 runs total), and scripts/check_invariants.py queried PostgreSQL directly after each scenario to verify zero double charges and zero negative stock. Confidence intervals use Student's t-distribution for df = 4 (t = 2.7764). Fig. 3 and Table VII present all measured percentiles and throughput ranges.</p>

<div class="fig span-all">
  {campaign_svg}
  <div class="fig-cap">Fig. 3. Measured p50 and p99 latencies and throughput across all 9 benchmark scenarios (mean of n = 5 runs each).</div>
</div>

<div class="tbl-cap span-all">TABLE VII. FAULT-INJECTION CAMPAIGN RESULTS (5 RUNS PER SCENARIO, 95% CI)</div>
<table class="span-all">
  <thead>
    <tr>
      <th style="width:29%">Scenario</th>
      <th style="width:17%">p50 ms (95% CI)</th>
      <th style="width:17%">p99 ms (95% CI)</th>
      <th style="width:9%">p99.9 ms</th>
      <th style="width:17%">Throughput req/s (95% CI)</th>
      <th style="width:11%">Double / oversells</th>
    </tr>
  </thead>
  <tbody>
    {campaign_table_rows}
  </tbody>
</table>

<h3>A. Hidden viva fault: crash plus 50x duplicate replay</h3>
<p>In Scenario 4, we launched 15 concurrent sagas across the 110 ms cross-AZ link and ran docker compose kill orchestrator 180 ms later while sagas were mid-flight between Payment and Inventory. After restarting the orchestrator container, startup recovery resumed all 15 of 15 orders to COMPLETED. In Scenario 5, sending 50 concurrent duplicate replays for each order achieved 78.02 req/s via cached idempotency responses with zero duplicate charges. In verify_phase2.py Test 7, injecting X-Crash-After-Step: CHARGE_PAYMENT also forced an immediate os._exit(1) after billing and verified complete recovery on restart.</p>

<h3>B. Behavior under packet loss, timeouts, and load spikes</h3>
<p>Adding 110 ms cross-AZ delay raised p50 by roughly 350 ms (1,272.53 ms to 1,623.18 ms), matching the three inter-AZ hops. Adding 5% packet loss reduced throughput from 11.31 to 4.53 req/s and pushed p99 to 5,538.14 ms due to TCP retransmissions and outbox backoff, yet every request finished cleanly. Injecting timeout_after_charge on 20% of requests (well above the 3% brief rate) lowered throughput to 7.56 req/s while safely reconciling all charged orders. Bursting 160 orders across 40 workers in Scenario 6 increased queue latency (p50 = 3,198.10 ms) without dropping stock invariants.</p>

<h2>VIII. OBSERVABILITY AND AWS DEPLOYMENT</h2>

<p>All four services export OpenTelemetry spans to Jaeger (:4318), expose Prometheus metrics at /metrics (:9090), and write structured JSON logs. Because outbox steps run asynchronously in background tasks, the orchestrator saves the W3C traceparent header inside each outbox row (_trace) so Jaeger connects the HTTP request and every downstream compensation step into one trace. Running scripts/verify_phase3.py captured trace 1ce4c8b0a300595a0be17a766fc0e1cc with 34 spans crossing orchestrator, inventory, payment, and shipping during a shipping failure and refund rollback. Steady cross-AZ ping RTT measured 107 to 118 ms against 0.753 ms within AZ-1.</p>

<div class="fig span-all">
  <img src="{docker_img}" alt="Docker Desktop 10-container stack" style="max-height:285px;width:auto;"/>
  <div class="fig-cap">Fig. 4. Docker Desktop view of the running 10-container stack (four PostgreSQL databases, four FastAPI microservices, Prometheus, and Jaeger).</div>
</div>

<div class="fig span-all">
  <img src="{aws_img}" alt="Live AWS EC2 Saga Flash-Sale Console" style="max-height:285px;width:auto;"/>
  <div class="fig-cap">Fig. 5. Live Saga Flash-Sale Web Console running on AWS EC2 Free Tier (13.60.64.152:8000), displaying 33 processed orders (27 completed, 6 compensated), 0 stuck orders, and 0 double charges.</div>
</div>

<div class="fig span-all">
  <img src="{orders_img}" alt="Live orders_db table on AWS EC2" style="max-height:285px;width:auto;"/>
  <div class="fig-cap">Fig. 6. Recent sagas from orders_db on AWS EC2 showing completed orders alongside compensated rollbacks (no shipment created).</div>
</div>

<p>When we first opened the dashboard over plain HTTP on our AWS public IP, clicking the fault buttons did nothing because Chrome disables crypto.randomUUID() on non-HTTPS remote origins. We replaced that call with a plain-HTTP fallback ID generator in services/orchestrator/ui.py and updated our scripts to use docker compose service names rather than folder-specific container names. Fig. 4 shows the local Docker stack, Figs. 5 and 6 show the live AWS EC2 web console and orders_db records, and Fig. 7 shows the EC2 t3.micro instance cleanly stopped after testing so no ongoing charges accrue.</p>

<div class="fig span-all">
  <img src="{stopped_img}" alt="AWS EC2 instance stopped cleanly" style="max-height:240px;width:auto;"/>
  <div class="fig-cap">Fig. 7. AWS EC2 Console confirming instance ce439-saga-cep (t3.micro, eu-north-1b) stopped cleanly after live testing to protect Free-Tier credits.</div>
</div>

<h3>A. Sample structured log</h3>
<p>Prometheus scrapes 14 histogram buckets (0.005 s to 5.0 s) every 5 seconds for PromQL quantile queries, while JsonFormatter records each request alongside its trace ID:</p>
<pre>{{"ts": "2026-12-12T13:37:59", "level": "INFO",
 "service": "orchestrator", "msg": "http_request",
 "method": "POST", "path": "/checkout", "status": 502,
 "latency_ms": 837.95,
 "trace_id": "1ce4c8b0a300595a0be17a766fc0e1cc"}}</pre>

<h2>IX. COST, ETHICS, AND SUSTAINABILITY</h2>

<h3>A. Cloud cost and cost per million requests</h3>
<p>To keep spending strictly under USD 40 and avoid cutting into account credits, we created a zero-spend AWS Budget alert and deployed on an AWS EC2 t3.micro Free-Tier instance (using an automated 2 GB swapfile in scripts/aws_setup.sh so all ten containers fit inside 1 GB RAM). Table VIII lists actual spend ($0.00) alongside equivalent on-demand cost per 1,000,000 requests based on our measured throughput.</p>

<div class="tbl-cap">TABLE VIII. CLOUD SPEND AND COST PER 1M REQUESTS</div>
<table>
  <thead><tr><th style="width:26%">Environment</th><th style="width:20%">Hourly rate</th><th style="width:22%">Time / 1M req</th><th style="width:15%">Cost / 1M</th><th style="width:17%">Actual spend</th></tr></thead>
  <tbody>
    <tr><td>Local Docker (Windows)</td><td>$0.00/hr</td><td>-</td><td>$0.00</td><td>$0.00</td></tr>
    <tr><td>AWS t3.micro (Free Tier)</td><td>$0.00/hr</td><td>12.57 hrs (Choreo)</td><td>$0.00</td><td>$0.00</td></tr>
    <tr><td>AWS t3.micro (On-demand)</td><td>$0.0104/hr</td><td>12.57 hrs (Choreo)</td><td>$0.13</td><td>-</td></tr>
    <tr><td>AWS t3.medium (Orch.)</td><td>$0.0416/hr</td><td>24.58 hrs (11.3 rps)</td><td>$1.02</td><td>$0.00</td></tr>
    <tr><td>AWS t3.medium (Choreo.)</td><td>$0.0416/hr</td><td>12.57 hrs (22.1 rps)</td><td>$0.52</td><td>$0.00</td></tr>
  </tbody>
</table>

<h3>B. Ethical, legal, and environmental impact</h3>
<p>Double charges during flash sales create real financial hardship, especially for customers using debit cards with overdraft fees. Storing idempotency keys atomically with payments prevents duplicate billing by design. From a legal and privacy angle, payments_db holds opaque payment_id tokens rather than card numbers (minimizing PCI-DSS scope), while user_id fields can be anonymized in saga_log for GDPR erasure compliance without breaking order accounting. Environmentally, unchecked retry loops during packet loss waste CPU cycles and electricity; exponential outbox backoff (capped at 2.0 s) and cached idempotency replies prevent retry-storm energy spikes.</p>

<h2>X. CONCLUSION AND TEAM CONTRIBUTIONS</h2>

<p>We built, broke, and verified an exactly-once Saga checkout system across four microservices and four PostgreSQL databases. Across 10,120 Hypothesis cases, 1,000,000 simulated orders, 45 live fault-injection runs, and a live AWS EC2 Free-Tier deployment, the system maintained zero double charges and zero oversold units at $0.00 actual cloud spend. Scaling from single-host speeds toward 2,000 checkouts/s in future work would mainly require sharding hot SKU stock across multiple rows, replacing the single outbox loop with partitioned workers, and indexing only PENDING outbox rows.</p>

<div class="tbl-cap">TABLE IX. TEAM MEMBER CONTRIBUTIONS</div>
<table>
  <thead><tr><th style="width:26%">Member</th><th style="width:36%">Modules owned</th><th style="width:38%">Verification and deliverables</th></tr></thead>
  <tbody>
    <tr><td>Suleman Razzaq (233013)</td><td>orchestrator/main.py, ui.py, aws_setup.sh</td><td>Outbox relay, crash recovery, live web dashboard, AWS Free-Tier deploy</td></tr>
    <tr><td>Muzamil Rehman (230663)</td><td>inventory/main.py, payment/main.py, shipping/main.py, idempotency.py</td><td>Semantic locks, 3% ambiguous timeout simulator, ACID idempotency helper</td></tr>
    <tr><td>Ali Husnain (230601)</td><td>netem.py, telemetry.py, test_saga_properties.py, run_campaign.py</td><td>2-AZ tc netem, Jaeger/Prometheus, 10,120 Hypothesis cases, 45-run fault campaign</td></tr>
  </tbody>
</table>

<h3>AI-use declaration</h3>
<p>As required by course rules, we declare that we used an AI coding assistant (Antigravity / Google Gemini) as a pair-programming and formatting aid while writing FastAPI endpoints, debugging Docker/WSL2 and plain-HTTP browser issues, structuring the Hypothesis test suite, and preparing this PDF report. All failure-model choices, sizing calculations, SQL constraints, fault campaigns, and AWS deployments were executed and verified directly by the team.</p>

<h2>APPENDIX A: REPRODUCIBILITY AND COMPLIANCE</h2>
<p>Every experiment reproduces from the repository root using the commands below, and Table X maps each mandatory CE-439 requirement to its artifact in the repository.</p>
<pre>docker compose up -d --build
python scripts/netem.py apply 55 10 0
python scripts/verify_phase2.py
python scripts/check_invariants.py
python scripts/verify_phase3.py
docker compose run --rm --no-deps --entrypoint pytest \
  orchestrator -v --hypothesis-show-statistics
python scripts/run_campaign.py
python scripts/verify_1m_scale.py</pre>

<div class="tbl-cap span-all">TABLE X. MANDATORY CE-439 REQUIREMENTS COMPLIANCE</div>
<table class="span-all">
  <thead><tr><th style="width:6%">#</th><th style="width:42%">Mandatory requirement</th><th style="width:52%">Repository artifact and observed evidence</th></tr></thead>
  <tbody>
    <tr><td>1</td><td>&ge; 5 nodes across &ge; 2 AZs with 80-150 ms tc netem RTT</td><td>10 containers across az1_net and az2_net; 107-118 ms steady RTT (scripts/netem.py)</td></tr>
    <tr><td>2</td><td>Written failure model with +/-500 ms clock skew</td><td>Section II-A and docs/00-design-and-sizing.md</td></tr>
    <tr><td>3</td><td>SLOs (p50, p99, p99.9, throughput, availability) &amp; error budget</td><td>Section II-B (99.9% SLO = 43.2 min/month error budget)</td></tr>
    <tr><td>4</td><td>Little's Law / M/M/c sizing and measured gap explanation</td><td>Section V (100-700 in-flight estimate vs. 11.31-13.66 req/s single-host)</td></tr>
    <tr><td>5</td><td>Correctness proof (&ge; 10,000 property-based cases)</td><td>tests/test_saga_properties.py (10,120 passing cases, 0 failures)</td></tr>
    <tr><td>6</td><td>&ge; 6 fault types x &ge; 5 runs with percentiles and 95% CIs</td><td>scripts/run_campaign.py (45 runs, results/campaign_summary.csv)</td></tr>
    <tr><td>7</td><td>Prometheus, JSON logs, OpenTelemetry trace (&ge; 3 services)</td><td>Jaeger trace 1ce4c8b0a300595a0be17a766fc0e1cc (34 spans, 4 services)</td></tr>
    <tr><td>8</td><td>Cost ceiling &lt; USD 40, actual spend, cost per 1M requests</td><td>$0.00 actual spend (local + AWS t3.micro); $0.13-$1.02 / 1M equiv.</td></tr>
  </tbody>
</table>

<h2>REFERENCES</h2>
<ol>
  <li>H. Garcia-Molina and K. Salem, "Sagas," in Proc. ACM SIGMOD Int. Conf. Management of Data, 1987, pp. 249-259.</li>
  <li>C. Richardson, Microservices Patterns: With Examples in Java. Manning Publications, 2018 (Ch. 4: Sagas and Transactional Outbox).</li>
  <li>M. Kleppmann, Designing Data-Intensive Applications. O'Reilly Media, 2017 (Ch. 7-9: Transactions and Consensus).</li>
  <li>P. Helland, "Idempotence Is Not a Medical Condition," ACM Queue, vol. 10, no. 4, pp. 30-39, 2012.</li>
  <li>D. R. MacIver, Z. Hatfield-Dodds, et al., "Hypothesis: A new approach to property-based testing," JOSS, vol. 4, no. 43, p. 1891, 2019.</li>
  <li>OpenTelemetry Authors, "OpenTelemetry Python &amp; W3C Trace Context Specification," CNCF, 2024.</li>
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
