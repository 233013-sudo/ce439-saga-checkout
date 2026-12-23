"""Generate an editable IEEE-format .docx matching docs/CE439_CEP_IEEE_Report.pdf with zero content changes."""

from __future__ import annotations

import io
import os
import subprocess
import sys
import tempfile
from pathlib import Path

from docx import Document
from docx.enum.section import WD_SECTION
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import nsdecls, qn
from docx.shared import Inches, Pt, RGBColor
from PIL import Image, ImageChops

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_ieee_report as src  # Reuse exact diagrams, CSV loader, and browser finder

DOCS = ROOT / "docs"
FIGURES = DOCS / "figures"
DOCX_PATH = DOCS / "CE439_CEP_IEEE_Report.docx"
BLACK = RGBColor(0, 0, 0)


def render_svg_to_png(svg_markup: str, out_png: Path, width_px: int = 1300) -> Path:
    """Render an inline SVG diagram to a tightly-cropped PNG via headless Chrome/Edge."""
    browser = src.find_browser()
    html = (
        "<!DOCTYPE html><html><body style='margin:0;padding:12px;background:#fff;'>"
        f"<div style='width:{width_px}px;'>{svg_markup}</div>"
        "</body></html>"
    )
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp_path = Path(tmp)
        html_file = tmp_path / "diag.html"
        raw_png = tmp_path / "raw.png"
        html_file.write_text(html, encoding="utf-8")
        subprocess.run(
            [
                browser,
                "--headless",
                "--disable-gpu",
                "--no-first-run",
                "--no-default-browser-check",
                f"--user-data-dir={tmp_path / 'prof'}",
                f"--window-size={width_px + 40},1200",
                f"--screenshot={raw_png}",
                html_file.as_uri(),
            ],
            check=True,
            timeout=30,
        )
        im = Image.open(raw_png).convert("RGB")
        bg = Image.new("RGB", im.size, (255, 255, 255))
        diff = ImageChops.difference(im, bg)
        bbox = diff.getbbox()
        if bbox:
            pad = 10
            crop_box = (
                max(0, bbox[0] - pad),
                max(0, bbox[1] - pad),
                min(im.width, bbox[2] + pad),
                min(im.height, bbox[3] + pad),
            )
            im = im.crop(crop_box)
        im.save(out_png, format="PNG")
    return out_png


def set_two_columns(section, cols: int = 2, space_pt: int = 18) -> None:
    sectPr = section._sectPr
    existing = sectPr.find(qn("w:cols"))
    if existing is not None:
        sectPr.remove(existing)
    cols_el = OxmlElement("w:cols")
    cols_el.set(qn("w:num"), str(cols))
    cols_el.set(qn("w:space"), str(space_pt * 20))
    sectPr.append(cols_el)


def configure_margins_and_footer(section) -> None:
    section.page_width = Inches(8.5)
    section.page_height = Inches(11.0)
    section.top_margin = Inches(0.75)
    section.bottom_margin = Inches(0.75)
    section.left_margin = Inches(0.70)
    section.right_margin = Inches(0.70)

    footer = section.footer
    footer.is_linked_to_previous = False
    p = footer.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(0)
    p.paragraph_format.space_after = Pt(0)
    run = p.add_run()
    run.font.name = "Times New Roman"
    run.font.size = Pt(9.5)
    run.font.color.rgb = BLACK
    fldChar1 = parse_xml(r'<w:fldChar %s w:fldCharType="begin"/>' % nsdecls("w"))
    instrText = parse_xml(r'<w:instrText %s xml:space="preserve"> PAGE </w:instrText>' % nsdecls("w"))
    fldChar2 = parse_xml(r'<w:fldChar %s w:fldCharType="separate"/>' % nsdecls("w"))
    fldChar3 = parse_xml(r'<w:fldChar %s w:fldCharType="end"/>' % nsdecls("w"))
    run._r.append(fldChar1)
    run._r.append(instrText)
    run._r.append(fldChar2)
    run._r.append(fldChar3)


def switch_columns(doc: Document, cols: int):
    sec = doc.add_section(WD_SECTION.CONTINUOUS)
    configure_margins_and_footer(sec)
    set_two_columns(sec, cols=cols)
    return sec


def add_run(p, text: str, bold: bool = False, size: float = 10.0, font: str = "Times New Roman"):
    r = p.add_run(text)
    r.bold = bold
    r.italic = False
    r.underline = False
    r.font.name = font
    r.font.size = Pt(size)
    r.font.color.rgb = BLACK
    return r


def add_para(
    doc: Document,
    text: str = "",
    bold_prefix: str = "",
    align=WD_ALIGN_PARAGRAPH.JUSTIFY,
    space_after: float = 5.0,
    space_before: float = 0.0,
    size: float = 10.0,
):
    p = doc.add_paragraph()
    p.alignment = align
    p.paragraph_format.space_before = Pt(space_before)
    p.paragraph_format.space_after = Pt(space_after)
    p.paragraph_format.line_spacing = 1.18
    if bold_prefix:
        add_run(p, bold_prefix, bold=True, size=size)
    if text:
        add_run(p, text, bold=False, size=size)
    return p


def add_h2(doc: Document, text: str):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.space_before = Pt(10)
    p.paragraph_format.space_after = Pt(4)
    p.paragraph_format.keep_with_next = True
    add_run(p, text.upper(), bold=True, size=10.5)
    return p


def add_h3(doc: Document, text: str):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p.paragraph_format.space_before = Pt(7)
    p.paragraph_format.space_after = Pt(3)
    p.paragraph_format.keep_with_next = True
    add_run(p, text, bold=True, size=10.0)
    return p


def add_code_block(doc: Document, code_text: str):
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p.paragraph_format.left_indent = Inches(0.14)
    p.paragraph_format.space_before = Pt(3)
    p.paragraph_format.space_after = Pt(6)
    p.paragraph_format.line_spacing = 1.08
    pPr = p._p.get_or_add_pPr()
    pBdr = parse_xml(
        f'<w:pBdr {nsdecls("w")}><w:left w:val="single" w:sz="6" w:space="6" w:color="666666"/></w:pBdr>'
    )
    pPr.append(pBdr)
    add_run(p, code_text, bold=False, size=7.8, font="Courier New")
    return p


def add_figure(doc: Document, img_path: Path, caption: str, width_in: float):
    p_img = doc.add_paragraph()
    p_img.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_img.paragraph_format.space_before = Pt(6)
    p_img.paragraph_format.space_after = Pt(2)
    p_img.paragraph_format.keep_with_next = True
    buf = io.BytesIO()
    with Image.open(img_path) as im:
        im.convert("RGB").save(buf, format="PNG")
    buf.seek(0)
    p_img.add_run().add_picture(buf, width=Inches(width_in))

    p_cap = doc.add_paragraph()
    p_cap.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p_cap.paragraph_format.space_before = Pt(0)
    p_cap.paragraph_format.space_after = Pt(7)
    add_run(p_cap, caption, bold=False, size=8.6)


def style_ieee_cell(cell, text: str, bold: bool = False, top_sz: int = 4, bottom_sz: int = 4, size: float = 8.4):
    cell.text = ""
    p = cell.paragraphs[0]
    p.alignment = WD_ALIGN_PARAGRAPH.LEFT
    p.paragraph_format.space_before = Pt(1.5)
    p.paragraph_format.space_after = Pt(1.5)
    p.paragraph_format.line_spacing = 1.08
    add_run(p, text, bold=bold, size=size)

    tcPr = cell._tc.get_or_add_tcPr()
    borders = parse_xml(
        f'<w:tcBorders {nsdecls("w")}>'
        f'<w:top w:val="single" w:sz="{top_sz}" w:space="0" w:color="000000"/>'
        f'<w:bottom w:val="single" w:sz="{bottom_sz}" w:space="0" w:color="000000"/>'
        f'<w:left w:val="none"/><w:right w:val="none"/>'
        f"</w:tcBorders>"
    )
    tcPr.append(borders)


def add_ieee_table(doc: Document, caption: str, headers: list[str], rows: list[list[str]], col_widths_in: list[float]):
    p_cap = doc.add_paragraph()
    p_cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p_cap.paragraph_format.space_before = Pt(6)
    p_cap.paragraph_format.space_after = Pt(2)
    p_cap.paragraph_format.keep_with_next = True
    add_run(p_cap, caption, bold=True, size=8.8)

    table = doc.add_table(rows=len(rows) + 1, cols=len(headers))
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False

    for c_idx, h in enumerate(headers):
        cell = table.rows[0].cells[c_idx]
        cell.width = Inches(col_widths_in[c_idx])
        style_ieee_cell(cell, h, bold=True, top_sz=10, bottom_sz=8, size=8.4)

    for r_idx, row_data in enumerate(rows):
        is_last = r_idx == len(rows) - 1
        trPr = table.rows[r_idx + 1]._tr.get_or_add_trPr()
        trPr.append(parse_xml(f'<w:cantSplit {nsdecls("w")}/>'))
        for c_idx, val in enumerate(row_data):
            cell = table.rows[r_idx + 1].cells[c_idx]
            cell.width = Inches(col_widths_in[c_idx])
            style_ieee_cell(cell, val, bold=False, top_sz=0, bottom_sz=10 if is_last else 4, size=8.2)


def main() -> None:
    rows_csv = src.load_campaign_rows()
    campaign_svg = src.build_campaign_svg(rows_csv)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp_dir:
        tmp = Path(tmp_dir)
        arch_png = render_svg_to_png(src.ARCH_SVG, tmp / "arch.png", width_px=1300)
        fsm_png = render_svg_to_png(src.SAGA_FSM_SVG, tmp / "fsm.png", width_px=950)
        chart_png = render_svg_to_png(campaign_svg, tmp / "campaign.png", width_px=1200)

        doc = Document()
        normal = doc.styles["Normal"]
        normal.font.name = "Times New Roman"
        normal.font.size = Pt(10)
        normal.font.color.rgb = BLACK

        # 1-Column Title Banner
        sec0 = doc.sections[0]
        configure_margins_and_footer(sec0)
        set_two_columns(sec0, cols=1)

        p_title = doc.add_paragraph()
        p_title.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_title.paragraph_format.space_before = Pt(0)
        p_title.paragraph_format.space_after = Pt(6)
        add_run(
            p_title,
            "Design, Build, Break, and Prove: Exactly-Once Saga Orchestration Across Unreliable Payment, Inventory, and Shipping Microservices",
            bold=True,
            size=16.5,
        )

        p_sub = doc.add_paragraph()
        p_sub.alignment = WD_ALIGN_PARAGRAPH.CENTER
        p_sub.paragraph_format.space_after = Pt(10)
        p_sub.paragraph_format.line_spacing = 1.25
        add_run(p_sub, "Air University, E-9 Campus, Islamabad, Pakistan\n", size=10)
        add_run(p_sub, "CE-439 – Cloud and Distributed Computing (Fall 2025) • Topic 1 (Due: 26 December 2025)\n", size=10)
        add_run(p_sub, "Submitted to Engr. Muhammad Naveed Khurshid\n", size=10)
        add_run(p_sub, "Submitted by ", size=10)
        add_run(p_sub, "ALI HUSNAIN (230601)", bold=True, size=10)
        add_run(p_sub, ", ", size=10)
        add_run(p_sub, "MUZAMIL REHMAN (230663)", bold=True, size=10)
        add_run(p_sub, ", and ", size=10)
        add_run(p_sub, "SULEMAN RAZZAQ (233013)", bold=True, size=10)
        add_run(p_sub, "\nRepository: https://github.com/233013-sudo/ce439-saga-checkout", size=9.5)

        # 2-Column Body: Abstract -> Sec III intro
        switch_columns(doc, cols=2)

        add_para(
            doc,
            "When an online flash-sale checkout spans multiple microservices that each keep their own private database, normal single-database transactions no longer work. Simple retries can charge a customer twice, while reading uncommitted stock can let two buyers purchase the last item at the same time. In this project, we built and tested a checkout workflow using the Saga pattern in Python 3.12 (FastAPI) and PostgreSQL 16 across four separate services: Orchestrator, Inventory, Payment, and Shipping. Instead of relying on an existing workflow engine, we wrote our own idempotency-key wrapper with PostgreSQL advisory locks, semantic inventory locks (available_qty and reserved_qty), a durable saga_log, a transactional outbox table, payment timeout reconciliation, and startup crash recovery. We ran ten containers across two simulated availability zones with Linux tc netem adding 107 to 118 ms round-trip delay, and we also deployed the system on an AWS EC2 t3.micro Free-Tier instance with zero spend. Across 10,120 generated Hypothesis test cases, a 1,000,000-order scale simulation, and 45 live fault-injection runs with 95% confidence intervals, the system produced zero double charges, zero oversold items, and zero stuck orders. Comparing orchestration with choreography under the same 110 ms cross-zone delay showed choreography reached 22.10 req/s versus 11.30 req/s for orchestration, though choreography cannot centrally recover if a service crashes mid-order.",
            bold_prefix="Abstract—",
        )
        add_para(
            doc,
            "Distributed transactions, Saga orchestration, transactional outbox, idempotency keys, semantic locks, fault injection, Hypothesis testing, OpenTelemetry.",
            bold_prefix="Keywords—",
        )

        add_h2(doc, "I. INTRODUCTION")
        add_h3(doc, "A. Problem statement")
        add_para(
            doc,
            "Most classroom distributed projects work cleanly on one laptop because requests arrive slowly and no process ever dies halfway through an order. Real flash sales behave very differently. A buyer clicks checkout, inventory is reserved, the payment gateway takes too long and times out 3% of the time (sometimes after already charging the card), or the coordinator crashes right after taking money and before notifying shipping. If the client or a retry worker sends the same request again without care, the customer gets billed twice or two shoppers buy the same physical phone.",
        )
        add_para(
            doc,
            "Our goal in this Complex Engineering Problem (CEP) was to build an end-to-end checkout system that keeps working safely when attacked by crashes, duplicate messages, packet loss, network delays, and traffic bursts. Rather than using Temporal, Camunda, AWS Step Functions, or Debezium to solve coordination for us, we implemented the Saga state machine, outbox table, idempotency checks, and semantic locks directly in Python and SQL.",
        )

        add_h3(doc, "B. Scope and stakeholder trade-offs")
        add_para(
            doc,
            "The project targets four independent microservices, each owning its own PostgreSQL 16 database. During a flash sale, four stakeholders pull the design in different directions. End users want fast responses and never want to be billed twice. Finance and compliance teams require a permanent audit trail showing why an order was completed or refunded. System operators need clear logs, metrics, and traces when a failure crosses services. Finally, cloud budget limits keep the entire test setup under USD 40.",
        )
        add_para(
            doc,
            "No single design gives every stakeholder everything at once. Keeping a durable saga log and writing idempotency keys to disk adds extra PostgreSQL commits, which raises latency and lowers single-node throughput. Skipping those writes speeds up normal checkouts, as seen in our choreography mode, but makes crash recovery unreliable. Table I summarizes how these competing demands shaped our choices, and Table II maps the work to Washington Accord complex engineering attributes WP1 through WP7.",
        )

        add_ieee_table(
            doc,
            "TABLE I. STAKEHOLDER CONFLICTS AND DESIGN COMPROMISES",
            ["Stakeholder", "Main priority", "Measured conflict"],
            [
                ["End user", "Fast checkout, no double billing", "Target p99 under 400 ms conflicts with extra reconciliation lookups after timeouts."],
                ["Finance / regulator", "Complete audit history and PCI/GDPR care", "Requires durable saga_log and idempotency_keys commits, adding disk fsync latency."],
                ["Platform operator", "Automatic recovery and clear traces", "Outbox polling, OpenTelemetry spans, and Prometheus scraping add CPU overhead."],
                ["Cloud FinOps", "Total test cost under USD 40", "Running on a laptop and Free-Tier t3.micro limits raw disk IOPS compared to 2,000 req/s."],
            ],
            [0.95, 1.05, 1.40],
        )

        add_ieee_table(
            doc,
            "TABLE II. WASHINGTON ACCORD ATTRIBUTES (WP1-WP7)",
            ["Attribute", "How our system addresses it"],
            [
                ["WP1 (Knowledge depth)", "Used CAP/PACELC reasoning, Little's Law (L = \u03bbW), M/M/c bounds, and Saga compensation rules."],
                ["WP2 (Conflicting goals)", "Traded extra outbox disk writes for guaranteed recovery compared to faster choreography."],
                ["WP3 (Analysis depth)", "Measured latency and throughput gaps at 1M DB rows and traced them to hot-row locks and index scans."],
                ["WP4 (Unfamiliar faults)", "Tested charged-after-timeout 504 errors, 50x duplicate storms, +/-500 ms clock skew, and mid-saga kills."],
                ["WP5 (Beyond standards)", "Defined numeric SLOs, a 43.2-minute monthly error budget, and 10,120 property-test cases."],
                ["WP6 (Stakeholders)", "Balanced user latency, financial accuracy, operator tracing, and zero cloud overspend."],
                ["WP7 (Interdependence)", "Showed how semantic locks, outbox writes, and cross-AZ tc netem jointly change p99 and cost per 1M calls."],
            ],
            [1.15, 2.25],
        )

        add_h2(doc, "II. FAILURE MODEL, SLOS, AND ERROR BUDGET")
        add_h3(doc, "A. Written failure model")
        add_para(doc, "Before writing application code, we wrote down which failures our checkout system is built to survive and which failures fall outside the model.")
        add_para(
            doc,
            "Within our model, any container (including the orchestrator) can suffer a crash-recovery stop (SIGKILL or docker kill) at any point and restart cleanly. Messages can be duplicated up to 50 times in parallel or arrive out of order. Up to 5% of cross-zone packets can be dropped, and round-trip latency between availability zones sits between 80 and 150 ms. The payment gateway is allowed to time out 3% of the time, including the tricky case where it commits the charge in payments_db first and then stalls before returning HTTP 504. System clocks across nodes may drift by up to +/-500 ms; because all ordering uses PostgreSQL BIGSERIAL IDs and explicit state transitions rather than wall-clock timestamps, clock skew does not reorder saga steps.",
        )
        add_para(
            doc,
            "Three situations sit outside our failure model and are not tolerated: permanent disk corruption on a database volume without backups, simultaneous failure of all containers across both availability zones, and malicious internal services forging database rows (Byzantine faults).",
        )

        add_h3(doc, "B. Service level objectives and monthly error budget")
        add_para(
            doc,
            "Table III lists the numerical targets set at the start of the project. For availability at 99.9% over a 30-day month (30 x 24 x 60 = 43,200 minutes), the allowed downtime budget is:",
        )
        add_para(doc, "Error Budget = 43,200 min x (1 - 0.999) = 43.2 minutes / month", align=WD_ALIGN_PARAGRAPH.CENTER)

        add_ieee_table(
            doc,
            "TABLE III. NUMERIC SLO TARGETS",
            ["SLO metric", "Target value", "Notes"],
            [
                ["Throughput", "2,000 checkouts/s", "Peak flash-sale goal; single-node Docker gap explained in Section V."],
                ["p50 latency", "< 40 ms (same AZ), < 120 ms (cross AZ)", "User-facing checkout responsiveness."],
                ["p99 latency", "< 400 ms", "Tail target including normal variance."],
                ["p99.9 latency", "< 900 ms", "Allows one payment reconciliation hop."],
                ["Availability", "99.9% monthly", "43.2 minutes/month error budget."],
                ["Durability", "0 double charges, 0 oversells / 1M orders", "Hard conservation invariant."],
            ],
            [0.85, 1.25, 1.30],
        )

        add_h2(doc, "III. SYSTEM ARCHITECTURE AND CORE ALGORITHMS")
        add_para(
            doc,
            "We deployed ten Docker containers across four isolated virtual networks in docker-compose.yml, as shown in Fig. 1. AZ-1 (az1_net, 172.28.1.0/24) hosts the Orchestrator, orders_db, Inventory, and inventory_db. AZ-2 (az2_net, 172.28.2.0/24) hosts Payment, payments_db, Shipping, and shipping_db. Cross-zone requests pass over backbone_net (172.28.10.0/24), where scripts/netem.py applies 55 ms +/- 10 ms one-way tc netem delay on each side so round-trip delay stays between 107 and 118 ms. Prometheus and Jaeger sit on obs_net (172.28.20.0/24).",
        )

        # Full-width Fig. 1
        switch_columns(doc, cols=1)
        add_figure(
            doc,
            arch_png,
            "Fig. 1. Ten-container deployment topology across two simulated Availability Zones (az1_net and az2_net), the tc netem cross-AZ link (107 to 118 ms measured RTT), and the observability plane (obs_net).",
            width_in=6.8,
        )

        # Back to 2-column for Sec III.A - Sec VI intro
        switch_columns(doc, cols=2)
        add_h3(doc, "A. Idempotency keys and advisory locks")
        add_para(
            doc,
            "Every request that changes state requires an Idempotency-Key header. Clients send a key on POST /checkout, and the orchestrator derives deterministic step keys such as saga_id:reserve, saga_id:charge, and saga_id:schedule. In services/common/idempotency.py, each service runs the business SQL and saves the JSON result inside one ACID PostgreSQL transaction:",
        )
        add_code_block(
            doc,
            'async with conn.transaction():\n'
            '    await conn.execute(\n'
            '        "SELECT pg_advisory_xact_lock(hashtext($1))", key)\n'
            '    existing = await conn.fetchrow(\n'
            '        "SELECT status_code, response_body "\n'
            '        "FROM idempotency_keys WHERE key=$1", key)\n'
            '    if existing:\n'
            '        return existing["status_code"], json.loads(\n'
            '            existing["response_body"]), True\n'
            '    status_code, body = await fn(conn)\n'
            '    await conn.execute(\n'
            '        "INSERT INTO idempotency_keys(key,status_code,"\n'
            '        "response_body) VALUES($1,$2,$3::jsonb)",\n'
            '        key, status_code, json.dumps(body))\n'
            '    return status_code, body, False',
        )
        add_para(
            doc,
            "Taking pg_advisory_xact_lock on the key hash forces duplicate concurrent calls to wait behind the first transaction instead of crashing on a unique key violation. Once the first call commits, all 49 remaining duplicates read the saved response and return immediately.",
        )

        add_h3(doc, "B. Semantic locks in inventory")
        add_para(
            doc,
            "Because sagas do not hold cross-service locks until the whole order finishes, subtracting directly from stock can expose temporary values to other shoppers. In services/inventory/main.py, we separated stock into available_qty and reserved_qty, both protected by SQL CHECK (>= 0) constraints, and added a reservations table tracking HELD, CONFIRMED, and RELEASED states. Reserving stock moves units from available_qty into reserved_qty. Confirming after shipping decrements reserved_qty, while compensation moves units back to available_qty. Other sagas only read available_qty, preventing dirty reads and overselling.",
        )

        add_h3(doc, "C. Durable saga log, outbox relay, and crash recovery")
        add_para(
            doc,
            "When a checkout starts, the orchestrator inserts a row into orders, writes SAGA_STARTED to saga_log, and inserts RESERVE_INVENTORY into outbox in one transaction. A background relay loop claims pending rows using FOR UPDATE SKIP LOCKED so work is never dropped. After calling a downstream service, _transition() marks the outbox row DONE, updates orders.status, appends the step to saga_log, and inserts the next outbox command atomically. Fig. 2 shows all forward, reconciliation, and compensation paths.",
        )
        add_figure(
            doc,
            fsm_png,
            "Fig. 2. Saga finite state machine showing forward steps, PAYMENT_UNCERTAIN reconciliation after a 504 timeout, and backward compensation.",
            width_in=3.35,
        )
        add_para(
            doc,
            "On container startup, recover_on_startup() resets any IN_PROGRESS outbox tasks back to PENDING and checks for any non-terminal orders missing an active outbox entry, queuing the next step so interrupted sagas finish after a crash.",
        )

        add_h3(doc, "D. Isolated PostgreSQL schemas")
        add_para(doc, "Each of the four services owns its own PostgreSQL instance with zero shared tables or cross-service joins:")
        add_code_block(
            doc,
            "-- orders_db (Orchestrator)\n"
            "CREATE TABLE orders (\n"
            "  saga_id TEXT PRIMARY KEY,\n"
            "  idempotency_key TEXT UNIQUE NOT NULL,\n"
            "  user_id TEXT NOT NULL, sku TEXT NOT NULL,\n"
            "  qty INT NOT NULL, amount NUMERIC(10,2) NOT NULL,\n"
            "  status TEXT NOT NULL, payment_id TEXT,\n"
            "  shipment_id TEXT, error_detail TEXT,\n"
            "  created_at TIMESTAMPTZ DEFAULT now(),\n"
            "  updated_at TIMESTAMPTZ DEFAULT now()\n"
            ");\n"
            "CREATE TABLE saga_log (\n"
            "  id BIGSERIAL PRIMARY KEY, saga_id TEXT NOT NULL,\n"
            "  step TEXT NOT NULL, status TEXT NOT NULL,\n"
            "  detail JSONB NOT NULL DEFAULT '{}'::jsonb,\n"
            "  created_at TIMESTAMPTZ DEFAULT now()\n"
            ");\n"
            "CREATE TABLE outbox (\n"
            "  id BIGSERIAL PRIMARY KEY, saga_id TEXT NOT NULL,\n"
            "  command TEXT NOT NULL, payload JSONB NOT NULL,\n"
            "  status TEXT NOT NULL DEFAULT 'PENDING',\n"
            "  attempts INT NOT NULL DEFAULT 0,\n"
            "  next_attempt_at TIMESTAMPTZ DEFAULT now(),\n"
            "  created_at TIMESTAMPTZ DEFAULT now()\n"
            ");\n\n"
            "-- inventory_db (Semantic Locks)\n"
            "CREATE TABLE items (\n"
            "  sku TEXT PRIMARY KEY, name TEXT NOT NULL,\n"
            "  available_qty INT NOT NULL CHECK (available_qty >= 0),\n"
            "  reserved_qty  INT NOT NULL DEFAULT 0\n"
            "    CHECK (reserved_qty >= 0)\n"
            ");\n"
            "CREATE TABLE reservations (\n"
            "  saga_id TEXT PRIMARY KEY, sku TEXT NOT NULL,\n"
            "  qty INT NOT NULL CHECK (qty > 0),\n"
            "  status TEXT NOT NULL\n"
            "    CHECK (status IN ('HELD','CONFIRMED','RELEASED'))\n"
            ");\n\n"
            "-- payments_db and shipping_db\n"
            "CREATE TABLE payments (\n"
            "  payment_id TEXT PRIMARY KEY,\n"
            "  saga_id TEXT UNIQUE NOT NULL,\n"
            "  user_id TEXT NOT NULL, amount NUMERIC(10,2) NOT NULL,\n"
            "  status TEXT NOT NULL\n"
            "    CHECK (status IN ('CHARGED','REFUNDED'))\n"
            ");\n"
            "CREATE TABLE shipments (\n"
            "  shipment_id TEXT PRIMARY KEY,\n"
            "  saga_id TEXT UNIQUE NOT NULL,\n"
            "  sku TEXT NOT NULL, qty INT NOT NULL,\n"
            "  status TEXT NOT NULL\n"
            "    CHECK (status IN ('SCHEDULED','CANCELLED'))\n"
            ");",
        )

        add_h3(doc, "E. Handling 3% ambiguous payment timeouts")
        add_para(
            doc,
            "In services/payment/main.py, setting PAYMENT_TIMEOUT_RATE=0.03 randomly triggers either timeout_before_charge or timeout_after_charge. In timeout_after_charge, the service commits the charge inside payments_db and writes the idempotency record first, then pauses 250 ms and raises HTTP 504. Instead of blindly refunding or starting a fresh charge, the orchestrator moves to PAYMENT_UNCERTAIN and runs RECONCILE_PAYMENT, which queries GET /payments/by-saga/{saga_id}. If the charge already committed, the saga continues smoothly to shipping; otherwise, it retries with the exact same Idempotency-Key.",
        )

        add_h3(doc, "F. Choreography variant for comparison")
        add_para(
            doc,
            "To compare orchestration against choreography under the same network conditions, we added peer-to-peer event endpoints behind POST /choreography/checkout. After recording CHOREO_STARTED, the orchestrator sends an order-created event to Inventory, which forwards inventory-reserved to Payment, which forwards payment-charged to Shipping inside AZ-2, before Shipping confirms Inventory and notifies the Order service.",
        )

        add_h2(doc, "IV. ORCHESTRATION VS. CHOREOGRAPHY COMPARISON")
        add_para(
            doc,
            "We ran five rounds of 60 concurrent checkouts on both modes across the 110 ms cross-AZ tc netem link. Table IV summarizes the measured results, and Table V lists why other coordination choices were not picked as our primary design.",
        )
        add_ieee_table(
            doc,
            "TABLE IV. ORCHESTRATION VS. CHOREOGRAPHY (110 MS RTT, N = 5)",
            ["Metric", "Orchestration", "Choreography"],
            [
                ["Throughput (95% CI)", "11.30 req/s (10.48-12.12)", "22.10 req/s (21.05-23.16)"],
                ["p50 latency (95% CI)", "1,612.44 ms (1,506-1,719)", "764.08 ms (703-826)"],
                ["p99 latency (95% CI)", "2,104.79 ms (1,815-2,395)", "1,177.87 ms (1,097-1,259)"],
                ["Crash recovery", "15/15 recovered on kill", "No central saga log"],
                ["Double charges / oversells", "0 / 0", "0 / 0"],
            ],
            [1.10, 1.15, 1.15],
        )
        add_para(
            doc,
            "Choreography ran roughly twice as fast because Payment and Shipping sit in the same zone (0.75 ms apart) and skip writing outbox transitions back to orders_db. Even so, we chose orchestration for checkout because money and stock must recover automatically if any node dies mid-flight.",
        )
        add_ieee_table(
            doc,
            "TABLE V. ALTERNATIVE DESIGNS CONSIDERED",
            ["Option", "Main strength", "Reason not chosen"],
            [
                ["Two-Phase Commit (2PC)", "Strong cross-DB locks", "Blocks when links partition across AZs and stalls at 110 ms RTT."],
                ["Managed engine (Temporal)", "Built-in timers/retries", "Not allowed by CEP tool rules (algorithm must be built by the team)."],
                ["Event Choreography", "Fewer network hops", "Difficult to recover stuck sagas centrally after a mid-event crash."],
                ["Outbox Orchestration", "Deterministic recovery", "Chosen: keeps per-service invariants safe and supports startup recovery."],
            ],
            [1.05, 0.95, 1.40],
        )

        add_h2(doc, "V. SIZING ESTIMATES AND MEASURED PERFORMANCE GAP")
        add_para(
            doc,
            "Before running benchmarks, we used Little's Law (L = \u03bbW) and an M/M/c model (\u03c1 = \u03bb / c\u03bc) to estimate concurrency. At our target arrival rate of \u03bb = 2,000 checkouts/s and an assumed same-AZ average latency of W = 0.05 s, concurrency is L = 100 active sagas (~12,000 SQL TPS across four databases). Across a 100 ms cross-AZ link with three sequential RPCs (W \u2248 0.35 s), expected in-flight concurrency rises to L = 2,000 x 0.35 = 700 sagas. With a 20-connection pool per service (c = 20) and ~50 ms local service work (\u03bc = 20 req/s per channel), a single instance hits c\u03bc = 400 req/s even before counting row locks.",
        )
        add_para(
            doc,
            "In actual single-laptop Docker runs, throughput measured 13.66 req/s in the same-AZ baseline (p50 = 1,272.53 ms) and 11.31 req/s across the 110 ms link (p50 = 1,623.18 ms). Four real bottlenecks caused this gap between theory and laptop measurements. First, every test order updated the exact same SKU-PHONE row in inventory_db, forcing PostgreSQL row locks to serialize concurrent buyers one at a time; sharding hot inventory across multiple SKU buckets would remove that bottleneck. Second, each saga commits six or more synchronous fsync transactions across four separate Postgres containers sharing one laptop disk. Third, one Python uvicorn process handled HTTP serving, span export, and outbox polling while ten containers competed for CPU. Fourth, when we seeded 1,000,000 historical rows into orders_db (reach 1,002,629 rows) in scripts/verify_1m_scale.py, live p50 latency rose to 2,678.72 ms (p99 = 9,748.8 ms) because idx_outbox_pending indexed completed DONE rows alongside PENDING ones; switching to a partial index (WHERE status='PENDING') keeps pending scans constant-time.",
        )

        add_h2(doc, "VI. CORRECTNESS PROOF AND SCALE EVIDENCE")
        add_para(
            doc,
            "To verify correctness beyond manual test runs, we wrote a property-based test suite in tests/test_saga_properties.py using Hypothesis along with a 1,000,000-order scale verifier in scripts/verify_1m_scale.py. Table VI reports the exact test counts and results.",
        )

        # Full-width Table VI
        switch_columns(doc, cols=1)
        add_ieee_table(
            doc,
            "TABLE VI. CORRECTNESS AND 1-MILLION-ORDER VERIFICATION RESULTS",
            ["Test suite", "Scale", "Faults injected", "Observed result"],
            [
                ["test_adversarial_saga_invariants", "10,000 cases", "Concurrent buyers, duplicate keys, 50x step replays, crashes, 3% timeouts", "10,000 passed, 0 failed (170.05 s)"],
                ["test_viva_crash_and_50x_replay_invariant", "120 cases", "Crash between Payment and Inventory plus 50x replay across all modes", "120 passed, 0 failed (0.36 s)"],
                ["verify_1m_scale.py (Part A)", "1,000,000 orders", "3% timeouts (18,060 reconciled), 5% duplicates, 0.5% shipping fails", "0 double charges, 0 oversells (0.86 s)"],
                ["verify_1m_scale.py (Part B)", "1,002,629 rows", "45 live HTTP checkouts against 1M-row orders and outbox tables", "p50 = 2,678.72 ms, 0 errors"],
            ],
            [1.85, 1.10, 2.45, 1.70],
        )

        switch_columns(doc, cols=2)
        add_para(
            doc,
            "After every randomized step and at the end of every run, the suite asserted five invariants: physical charge inserts per saga stay at most 1; available_qty + reserved_qty + confirmed_qty always equals initial stock; reserved_qty returns to zero when idle; order, payment, inventory, and shipment statuses agree; and no sagas remain stuck in intermediate states.",
        )

        add_h2(doc, "VII. FAULT-INJECTION CAMPAIGN RESULTS")
        add_para(
            doc,
            "We ran six distinct fault types plus a same-AZ baseline and the orchestration-versus-choreography comparison using scripts/run_campaign.py. Each scenario ran five times (45 runs total), and scripts/check_invariants.py queried PostgreSQL directly after each scenario to verify zero double charges and zero negative stock. Confidence intervals use Student's t-distribution for df = 4 (t = 2.7764). Fig. 3 and Table VII present all measured percentiles and throughput ranges.",
        )

        # Full-width Fig. 3 + Table VII
        switch_columns(doc, cols=1)
        add_figure(
            doc,
            chart_png,
            "Fig. 3. Measured p50 and p99 latencies and throughput across all 9 benchmark scenarios (mean of n = 5 runs each).",
            width_in=6.7,
        )
        add_ieee_table(
            doc,
            "TABLE VII. FAULT-INJECTION CAMPAIGN RESULTS (5 RUNS PER SCENARIO, 95% CI)",
            ["Scenario", "p50 ms (95% CI)", "p99 ms (95% CI)", "p99.9 ms", "Throughput req/s (95% CI)", "Double / oversells"],
            [
                [
                    r["scenario"],
                    f"{r['p50_ms_mean']} ({r['p50_ci95_lo']}-{r['p50_ci95_hi']})",
                    f"{r['p99_ms_mean']} ({r['p99_ci95_lo']}-{r['p99_ci95_hi']})",
                    r["p99_9_ms_mean"],
                    f"{r['throughput_rps_mean']} ({r['rps_ci95_lo']}-{r['rps_ci95_hi']})",
                    f"{r['double_charges']} / {r['negative_stock_rows']}",
                ]
                for r in rows_csv
            ],
            [1.95, 1.25, 1.25, 0.65, 1.25, 0.75],
        )

        # 2-column Sec VII.A - Sec VIII text
        switch_columns(doc, cols=2)
        add_h3(doc, "A. Hidden viva fault: crash plus 50x duplicate replay")
        add_para(
            doc,
            "In Scenario 4, we launched 15 concurrent sagas across the 110 ms cross-AZ link and ran docker compose kill orchestrator 180 ms later while sagas were mid-flight between Payment and Inventory. After restarting the orchestrator container, startup recovery resumed all 15 of 15 orders to COMPLETED. In Scenario 5, sending 50 concurrent duplicate replays for each order achieved 78.02 req/s via cached idempotency responses with zero duplicate charges. In verify_phase2.py Test 7, injecting X-Crash-After-Step: CHARGE_PAYMENT also forced an immediate os._exit(1) after billing and verified complete recovery on restart.",
        )

        add_h3(doc, "B. Behavior under packet loss, timeouts, and load spikes")
        add_para(
            doc,
            "Adding 110 ms cross-AZ delay raised p50 by roughly 350 ms (1,272.53 ms to 1,623.18 ms), matching the three inter-AZ hops. Adding 5% packet loss reduced throughput from 11.31 to 4.53 req/s and pushed p99 to 5,538.14 ms due to TCP retransmissions and outbox backoff, yet every request finished cleanly. Injecting timeout_after_charge on 20% of requests (well above the 3% brief rate) lowered throughput to 7.56 req/s while safely reconciling all charged orders. Bursting 160 orders across 40 workers in Scenario 6 increased queue latency (p50 = 3,198.10 ms) without dropping stock invariants.",
        )

        add_h2(doc, "VIII. OBSERVABILITY AND AWS DEPLOYMENT")
        add_para(
            doc,
            "All four services export OpenTelemetry spans to Jaeger (:4318), expose Prometheus metrics at /metrics (:9090), and write structured JSON logs. Because outbox steps run asynchronously in background tasks, the orchestrator saves the W3C traceparent header inside each outbox row (_trace) so Jaeger connects the HTTP request and every downstream compensation step into one trace. Running scripts/verify_phase3.py captured trace 1ce4c8b0a300595a0be17a766fc0e1cc with 34 spans crossing orchestrator, inventory, payment, and shipping during a shipping failure and refund rollback. Steady cross-AZ ping RTT measured 107 to 118 ms against 0.753 ms within AZ-1.",
        )

        # Full-width Screenshots Fig. 4-7
        switch_columns(doc, cols=1)
        add_figure(
            doc,
            FIGURES / "docker_stack.png",
            "Fig. 4. Docker Desktop view of the running 10-container stack (four PostgreSQL databases, four FastAPI microservices, Prometheus, and Jaeger).",
            width_in=6.0,
        )
        add_figure(
            doc,
            FIGURES / "aws_dashboard.jpg",
            "Fig. 5. Live Saga Flash-Sale Web Console running on AWS EC2 Free Tier (13.60.64.152:8000), displaying 33 processed orders (27 completed, 6 compensated), 0 stuck orders, and 0 double charges.",
            width_in=6.2,
        )
        add_figure(
            doc,
            FIGURES / "orders_table.jpg",
            "Fig. 6. Recent sagas from orders_db on AWS EC2 showing completed orders alongside compensated rollbacks (no shipment created).",
            width_in=6.0,
        )

        p_aws_note = add_para(
            doc,
            "When we first opened the dashboard over plain HTTP on our AWS public IP, clicking the fault buttons did nothing because Chrome disables crypto.randomUUID() on non-HTTPS remote origins. We replaced that call with a plain-HTTP fallback ID generator in services/orchestrator/ui.py and updated our scripts to use docker compose service names rather than folder-specific container names. Fig. 4 shows the local Docker stack, Figs. 5 and 6 show the live AWS EC2 web console and orders_db records, and Fig. 7 shows the EC2 t3.micro instance cleanly stopped after testing so no ongoing charges accrue.",
        )
        add_figure(
            doc,
            FIGURES / "aws_ec2_stopped.png",
            "Fig. 7. AWS EC2 Console confirming instance ce439-saga-cep (t3.micro, eu-north-1b) stopped cleanly after live testing to protect Free-Tier credits.",
            width_in=6.4,
        )

        # 2-column Sec VIII.A - Appendix A text
        switch_columns(doc, cols=2)
        add_h3(doc, "A. Sample structured log")
        add_para(
            doc,
            "Prometheus scrapes 14 histogram buckets (0.005 s to 5.0 s) every 5 seconds for PromQL quantile queries, while JsonFormatter records each request alongside its trace ID:",
        )
        add_code_block(
            doc,
            '{"ts": "2026-12-12T13:37:59", "level": "INFO",\n'
            ' "service": "orchestrator", "msg": "http_request",\n'
            ' "method": "POST", "path": "/checkout", "status": 502,\n'
            ' "latency_ms": 837.95,\n'
            ' "trace_id": "1ce4c8b0a300595a0be17a766fc0e1cc"}',
        )

        add_h2(doc, "IX. COST, ETHICS, AND SUSTAINABILITY")
        add_h3(doc, "A. Cloud cost and cost per million requests")
        add_para(
            doc,
            "To keep spending strictly under USD 40 and avoid cutting into account credits, we created a zero-spend AWS Budget alert and deployed on an AWS EC2 t3.micro Free-Tier instance (using an automated 2 GB swapfile in scripts/aws_setup.sh so all ten containers fit inside 1 GB RAM). Table VIII lists actual spend ($0.00) alongside equivalent on-demand cost per 1,000,000 requests based on our measured throughput.",
        )
        add_ieee_table(
            doc,
            "TABLE VIII. CLOUD SPEND AND COST PER 1M REQUESTS",
            ["Environment", "Hourly rate", "Time / 1M req", "Cost / 1M", "Actual spend"],
            [
                ["Local Docker (Windows)", "$0.00/hr", "-", "$0.00", "$0.00"],
                ["AWS t3.micro (Free Tier)", "$0.00/hr", "12.57 hrs (Choreo)", "$0.00", "$0.00"],
                ["AWS t3.micro (On-demand)", "$0.0104/hr", "12.57 hrs (Choreo)", "$0.13", "-"],
                ["AWS t3.medium (Orch.)", "$0.0416/hr", "24.58 hrs (11.3 rps)", "$1.02", "$0.00"],
                ["AWS t3.medium (Choreo.)", "$0.0416/hr", "12.57 hrs (22.1 rps)", "$0.52", "$0.00"],
            ],
            [0.88, 0.68, 0.74, 0.52, 0.58],
        )

        add_h3(doc, "B. Ethical, legal, and environmental impact")
        add_para(
            doc,
            "Double charges during flash sales create real financial hardship, especially for customers using debit cards with overdraft fees. Storing idempotency keys atomically with payments prevents duplicate billing by design. From a legal and privacy angle, payments_db holds opaque payment_id tokens rather than card numbers (minimizing PCI-DSS scope), while user_id fields can be anonymized in saga_log for GDPR erasure compliance without breaking order accounting. Environmentally, unchecked retry loops during packet loss waste CPU cycles and electricity; exponential outbox backoff (capped at 2.0 s) and cached idempotency replies prevent retry-storm energy spikes.",
        )

        add_h2(doc, "X. CONCLUSION AND TEAM CONTRIBUTIONS")
        add_para(
            doc,
            "We built, broke, and verified an exactly-once Saga checkout system across four microservices and four PostgreSQL databases. Across 10,120 Hypothesis cases, 1,000,000 simulated orders, 45 live fault-injection runs, and a live AWS EC2 Free-Tier deployment, the system maintained zero double charges and zero oversold units at $0.00 actual cloud spend. Scaling from single-host speeds toward 2,000 checkouts/s in future work would mainly require sharding hot SKU stock across multiple rows, replacing the single outbox loop with partitioned workers, and indexing only PENDING outbox rows.",
        )
        add_ieee_table(
            doc,
            "TABLE IX. TEAM MEMBER CONTRIBUTIONS",
            ["Member", "Modules owned", "Verification and deliverables"],
            [
                ["Suleman Razzaq (233013)", "orchestrator/main.py, ui.py, aws_setup.sh", "Outbox relay, crash recovery, live web dashboard, AWS Free-Tier deploy"],
                ["Muzamil Rehman (230663)", "inventory/main.py, payment/main.py, shipping/main.py, idempotency.py", "Semantic locks, 3% ambiguous timeout simulator, ACID idempotency helper"],
                ["Ali Husnain (230601)", "netem.py, telemetry.py, test_saga_properties.py, run_campaign.py", "2-AZ tc netem, Jaeger/Prometheus, 10,120 Hypothesis cases, 45-run fault campaign"],
            ],
            [0.92, 1.22, 1.26],
        )

        add_h3(doc, "AI-use declaration")
        add_para(
            doc,
            "As required by course rules, we declare that we used an AI coding assistant (Antigravity / Google Gemini) as a pair-programming and formatting aid while writing FastAPI endpoints, debugging Docker/WSL2 and plain-HTTP browser issues, structuring the Hypothesis test suite, and preparing this PDF report. All failure-model choices, sizing calculations, SQL constraints, fault campaigns, and AWS deployments were executed and verified directly by the team.",
        )

        add_h2(doc, "APPENDIX A: REPRODUCIBILITY AND COMPLIANCE")
        add_para(
            doc,
            "Every experiment reproduces from the repository root using the commands below, and Table X maps each mandatory CE-439 requirement to its artifact in the repository.",
        )
        add_code_block(
            doc,
            "docker compose up -d --build\n"
            "python scripts/netem.py apply 55 10 0\n"
            "python scripts/verify_phase2.py\n"
            "python scripts/check_invariants.py\n"
            "python scripts/verify_phase3.py\n"
            "docker compose run --rm --no-deps --entrypoint pytest \\\n"
            "  orchestrator -v --hypothesis-show-statistics\n"
            "python scripts/run_campaign.py\n"
            "python scripts/verify_1m_scale.py",
        )

        # Full-width Table X
        switch_columns(doc, cols=1)
        add_ieee_table(
            doc,
            "TABLE X. MANDATORY CE-439 REQUIREMENTS COMPLIANCE",
            ["#", "Mandatory requirement", "Repository artifact and observed evidence"],
            [
                ["1", ">= 5 nodes across >= 2 AZs with 80-150 ms tc netem RTT", "10 containers across az1_net and az2_net; 107-118 ms steady RTT (scripts/netem.py)"],
                ["2", "Written failure model with +/-500 ms clock skew", "Section II-A and docs/00-design-and-sizing.md"],
                ["3", "SLOs (p50, p99, p99.9, throughput, availability) & error budget", "Section II-B (99.9% SLO = 43.2 min/month error budget)"],
                ["4", "Little's Law / M/M/c sizing and measured gap explanation", "Section V (100-700 in-flight estimate vs. 11.31-13.66 req/s single-host)"],
                ["5", "Correctness proof (>= 10,000 property-based cases)", "tests/test_saga_properties.py (10,120 passing cases, 0 failures)"],
                ["6", ">= 6 fault types x >= 5 runs with percentiles and 95% CIs", "scripts/run_campaign.py (45 runs, results/campaign_summary.csv)"],
                ["7", "Prometheus, JSON logs, OpenTelemetry trace (>= 3 services)", "Jaeger trace 1ce4c8b0a300595a0be17a766fc0e1cc (34 spans, 4 services)"],
                ["8", "Cost ceiling < USD 40, actual spend, cost per 1M requests", "$0.00 actual spend (local + AWS t3.micro); $0.13-$1.02 / 1M equiv."],
            ],
            [0.45, 2.95, 3.70],
        )

        switch_columns(doc, cols=2)
        add_h2(doc, "REFERENCES")
        refs = [
            '1. H. Garcia-Molina and K. Salem, "Sagas," in Proc. ACM SIGMOD Int. Conf. Management of Data, 1987, pp. 249-259.',
            '2. C. Richardson, Microservices Patterns: With Examples in Java. Manning Publications, 2018 (Ch. 4: Sagas and Transactional Outbox).',
            '3. M. Kleppmann, Designing Data-Intensive Applications. O\'Reilly Media, 2017 (Ch. 7-9: Transactions and Consensus).',
            '4. P. Helland, "Idempotence Is Not a Medical Condition," ACM Queue, vol. 10, no. 4, pp. 30-39, 2012.',
            '5. D. R. MacIver, Z. Hatfield-Dodds, et al., "Hypothesis: A new approach to property-based testing," JOSS, vol. 4, no. 43, p. 1891, 2019.',
            '6. OpenTelemetry Authors, "OpenTelemetry Python & W3C Trace Context Specification," CNCF, 2024.',
        ]
        for ref in refs:
            add_para(doc, ref, space_after=3.5, size=9.2)

        doc.save(str(DOCX_PATH))
    print(f"Generated {DOCX_PATH.name} ({DOCX_PATH.stat().st_size:,} bytes)")


if __name__ == "__main__":
    main()
