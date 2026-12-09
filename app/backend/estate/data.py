"""Deterministic synthetic "migration estate" for the pipeline agent (seed 7, at most 100 rows per table).

Three projects were migrated from Informatica PowerCenter (Oracle DW targets) to Databricks:

* ``O2C`` Order-to-Cash: customer dimension + sales order fact (SAP ECC KNA1 / VBAK / VBAP).
* ``INV`` Inventory & Supply: daily on-hand by plant / material / storage location (SAP MCHB + MARA).
* ``FGL`` Finance General Ledger: monthly GL balances in local currency and USD (SAP BKPF / BSEG + TCURR).

This module is the single source of truth for

* the **bronze** extracts (what landed from SAP),
* the **legacy target snapshots** (what the Informatica mappings produced in the Oracle DW, computed here by
  applying the legacy logic exactly as the XML exports describe it), and
* the **estate catalog** (projects, artifacts, registered consumers, table / column mappings).

Silver and gold are NOT generated here: ``scripts/build_estate.py`` runs the migrated Databricks SQL
(``app/backend/estate/migrated/*.sql``) on the SQL warehouse, so Unity Catalog records real lineage and the
planted defects come from the migrated code itself, not from hand-edited rows:

1. ``silver_customer`` keeps every CDC version of a customer -> duplicate natural keys (3 customers).
2. ``silver_sales_order_line`` keeps CDC replays -> (order_number, line_number) grain violation (2 lines).
3. ``gold_sales_order_fact`` dropped the legacy filter on cancelled / rejected orders -> row-count drift.
4. ``gold_sales_order_fact`` defaults an unmatched customer to 0 (legacy: -1 "unspecified" member).
5. ``gold_inventory_daily`` lost the Aggregator (batch grain leaks) and the NVL(...,0) null handling.
6. ``gold_gl_balance`` converts with the month-end rate instead of the posting-date daily rate.

The app imports this module for its labelled synthetic fallback, so the fallback is the same estate.
"""
from __future__ import annotations

import datetime as dt
import hashlib
import random
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Any

ESTATE_VERSION = "2026.12.09"
SEED = 7
SNAPSHOT_DATE = dt.date(2026, 12, 7)
ORDER_DATES = [dt.date(2026, 11, d) for d in (2, 5, 9, 12, 16, 19, 23, 26)]
MONTH_END = dt.date(2026, 11, 30)


@dataclass
class Column:
    name: str
    type: str
    comment: str


@dataclass
class TableSpec:
    name: str
    layer: str                      # bronze | silver | gold | legacy | catalog | lineage
    comment: str
    columns: list[Column]
    rows: list[tuple] = field(default_factory=list)
    project: str | None = None
    primary_key: list[str] = field(default_factory=list)

    @property
    def column_names(self) -> list[str]:
        return [c.name for c in self.columns]

    def dicts(self) -> list[dict[str, Any]]:
        names = self.column_names
        return [dict(zip(names, r)) for r in self.rows]


def _d(x: float | Decimal | int, places: str = "0.01") -> Decimal:
    return Decimal(str(x)).quantize(Decimal(places), rounding=ROUND_HALF_UP)


# ------------------------------------------------------------------------------------------------- reference

PLANTS = {
    "US10": ("Portage, MI", "US"), "US20": ("Mahwah, NJ", "US"), "PR10": ("Arroyo, PR", "US"),
    "IE10": ("Cork", "IE"), "DE10": ("Freiburg", "DE"), "CH10": ("Selzach", "CH"),
}

# material number, description, material type, product family, base uom, list price USD
MATERIALS = [
    ("6541-4-515", "Triathlon CR Femoral Component #5 Left", "FERT", "Knee - Triathlon", "EA", 4850.00),
    ("6541-4-516", "Triathlon CR Femoral Component #6 Left", "FERT", "Knee - Triathlon", "EA", 4850.00),
    ("5521-B-400", "Triathlon Primary Tibial Baseplate #4", "FERT", "Knee - Triathlon", "EA", 2390.00),
    ("6052-9-130", "Accolade II Femoral Stem 132deg #3", "FERT", "Hip - Accolade", "EA", 3260.00),
    ("502-11-52E", "Trident II Acetabular Shell 52mm", "FERT", "Hip - Trident", "EA", 2610.00),
    ("1818-0011-380", "T2 Femoral Nail 11 x 380 mm", "FERT", "Trauma - T2", "EA", 1795.00),
    ("7215-000-000", "System 8 Cordless Driver", "HAWA", "Instruments - System 8", "EA", 18400.00),
    ("0700-001-000", "Neptune 3 Rover Waste Management", "FERT", "Surgical - Neptune", "EA", 24900.00),
    ("99577-001", "LIFEPAK 15 Monitor/Defibrillator", "HAWA", "Emergency Care - LIFEPAK", "EA", 32750.00),
    ("3009-000-001", "ProCuity Z Series Hospital Bed", "FERT", "Medical - ProCuity", "EA", 21980.00),
    ("5400-050-000", "Sonopet iQ Ultrasonic Aspirator Console", "FERT", "Neurotechnology - Sonopet", "EA", 45600.00),
    ("1688-010-000", "1688 AIM 4K Camera Head", "FERT", "Endoscopy - 1688 AIM", "EA", 38200.00),
    ("RAW-CC-ROD-25", "Cobalt-chrome bar stock 25 mm", "ROH", "Raw material", "KG", 96.00),
    ("RAW-TI64-PWD", "Ti-6Al-4V additive powder", "ROH", "Raw material", "KG", 410.00),
    ("HALB-TRI-FEM-5", "Triathlon femoral blank #5 (machined)", "HALB", "Semi-finished", "EA", 1210.00),
]
MAT = {m[0]: m for m in MATERIALS}

# kunnr, name, country, region, account group, sales org
CUSTOMERS = [
    ("0000100101", "Lakeshore Regional Medical Center", "US", "MI", "ZHOS", "US01"),
    ("0000100102", "Summit Orthopedic Institute", "US", "MN", "ZHOS", "US01"),
    ("0000100103", "Bayview University Hospital", "US", "CA", "ZHOS", "US01"),
    ("0000100104", "Granite State Health Network", "US", "NH", "ZIDN", "US01"),
    ("0000100105", "Cedar Valley Surgery Center", "US", "IA", "ZASC", "US01"),
    ("0000100106", "Gulf Coast Health System", "US", "TX", "ZIDN", "US01"),
    ("0000100107", "Pinecrest Children's Hospital", "US", "GA", "ZHOS", "US01"),
    ("0000100108", "Northwind Medical Supply", "US", "OH", "ZDIS", "US01"),
    ("0000100109", "Prairie Ambulatory Surgery", "US", "KS", "ZASC", "US01"),
    ("0000100110", "Coastal Ortho Partners", "US", "FL", "ZHOS", "US01"),
    ("0000200201", "St. Brigid's University Hospital", "IE", "D", "ZHOS", "EU01"),
    ("0000200202", "Shannon Valley Clinic", "IE", "CE", "ZHOS", "EU01"),
    ("0000200203", "Klinikum Rheinland", "DE", "NW", "ZHOS", "EU01"),
    ("0000200204", "Universitaetsklinik Bergstadt", "DE", "BY", "ZHOS", "EU01"),
    ("0000200205", "Thames Valley NHS Trust", "GB", None, "ZHOS", "EU01"),
    ("0000200206", "Hopital Saint-Lys", "FR", None, "ZHOS", "EU01"),
    ("0000200207", "Clinique du Lac Leman", "CH", "GE", "ZHOS", "EU01"),
    ("0000200208", "Hospital Costa Brava", "ES", "CT", "ZHOS", "EU01"),
    ("0000200209", "Ospedale San Marco", "IT", "VE", "ZHOS", "EU01"),
    ("0000200210", "Amstel Medisch Centrum", "NL", None, "ZHOS", "EU01"),
    ("0000300301", "Sakura Orthopaedic Hospital", "JP", "13", "ZHOS", "JP01"),
    ("0000300302", "Tokyo Bay Medical Center", "JP", "12", "ZHOS", "JP01"),
    ("0000300303", "Harbourview Private Hospital", "AU", "NSW", "ZHOS", "AP01"),
    ("0000300304", "Maple Ridge Health Centre", "CA", "BC", "ZHOS", "CA01"),
]
DELETED_CUSTOMER = ("0000100199", "Riverside Surgical (closed 2025)", "US", "OH", "ZASC", "US01")
# CDC updates that the migrated silver keeps as extra rows (legacy W_CUSTOMER_D is SCD type 1)
CUSTOMER_UPDATES = {
    "0000100103": ("Bayview University Health", "US", "CA", "ZIDN", "US01"),
    "0000200203": ("Klinikum Rheinland", "DE", "NW", "ZHOS", "EU02"),
    "0000300301": ("Sakura Orthopaedic Hospital", "JP", "14", "ZHOS", "JP01"),
}
ONE_TIME_CUSTOMERS = ["0000199901", "0000199902"]   # not in KNA1 -> legacy lookup default -1

CURRENCY = {"US": "USD", "IE": "EUR", "DE": "EUR", "FR": "EUR", "ES": "EUR", "IT": "EUR", "NL": "EUR",
            "GB": "GBP", "CH": "CHF", "JP": "JPY", "AU": "AUD", "CA": "CAD"}
FX_BASE = {"EUR": 1.0820, "GBP": 1.2710, "CHF": 1.1310, "JPY": 0.006690, "AUD": 0.6610, "CAD": 0.7320}
FX_EOM = {"EUR": 1.0960, "GBP": 1.2790, "CHF": 1.1460, "JPY": 0.006740, "AUD": 0.6650, "CAD": 0.7290}

COMPANY_CODES = {"1000": ("Stryker-style US Ops", "USD"), "2000": ("Ireland Ops", "EUR"),
                 "3000": ("Germany Ops", "EUR"), "4000": ("Switzerland Ops", "CHF")}


def _fx_daily() -> dict[tuple[str, dt.date], Decimal]:
    rng = random.Random(SEED + 11)
    out: dict[tuple[str, dt.date], Decimal] = {}
    for cur, base in FX_BASE.items():
        for i, d in enumerate(ORDER_DATES):
            drift = (rng.random() - 0.5) * 0.018 + (i - 4) * 0.0012
            out[(cur, d)] = _d(base * (1 + drift), "0.000001")
    return out


FX_DAILY = _fx_daily()


# ------------------------------------------------------------------------------------------------- bronze

def _bronze_kna1() -> TableSpec:
    rows = []
    base_ts = dt.datetime(2026, 10, 1, 2, 0, 0)
    for i, (kunnr, name, land, regio, ktokd, vkorg) in enumerate(CUSTOMERS):
        rows.append((kunnr, name.upper() if i % 4 == 0 else name, land, regio, ktokd, vkorg,
                     dt.date(2018 + i % 6, 1 + i % 12, 1 + (i * 3) % 27), None, "I", base_ts + dt.timedelta(minutes=i)))
    k, name, land, regio, ktokd, vkorg = DELETED_CUSTOMER
    rows.append((k, name, land, regio, ktokd, vkorg, dt.date(2016, 5, 4), "X", "I", base_ts + dt.timedelta(minutes=40)))
    upd_ts = dt.datetime(2026, 11, 20, 2, 5, 0)
    for j, (kunnr, (name, land, regio, ktokd, vkorg)) in enumerate(CUSTOMER_UPDATES.items()):
        created = next(r[6] for r in rows if r[0] == kunnr)
        rows.append((kunnr, name, land, regio, ktokd, vkorg, created, None, "U", upd_ts + dt.timedelta(minutes=j)))
    return TableSpec(
        "bronze_sap_kna1", "bronze", "SAP ECC KNA1 customer master as landed by the SAP CDC ingest (one row per change; _op I/U). "
        "Source system of record: SAP ECC, referenced, never edited here.",
        [Column("kunnr", "STRING", "SAP customer number (10 digits, zero padded)"),
         Column("name1", "STRING", "Customer name as typed in SAP (mixed case)"),
         Column("land1", "STRING", "ISO country code"),
         Column("regio", "STRING", "Region / state code; null for countries without regions"),
         Column("ktokd", "STRING", "Account group: ZHOS hospital, ZIDN IDN/GPO, ZDIS distributor, ZASC ambulatory surgery center"),
         Column("vkorg", "STRING", "Sales organisation"),
         Column("erdat", "DATE", "Record creation date in SAP"),
         Column("loevm", "STRING", "Central deletion flag (X = marked for deletion)"),
         Column("_op", "STRING", "CDC operation: I insert, U update"),
         Column("_ingest_ts", "TIMESTAMP", "When the CDC row landed in bronze")],
        rows, project="O2C", primary_key=["kunnr", "_ingest_ts"])


def _orders() -> tuple[list[tuple], list[tuple]]:
    """VBAK headers and VBAP items (with CDC replays) — deterministic, with the planted scenarios."""
    rng = random.Random(SEED)
    cust_cycle = [c[0] for c in CUSTOMERS]
    country = {c[0]: c[2] for c in CUSTOMERS}
    sellable = [m for m in MATERIALS if m[2] in ("FERT", "HAWA")]
    implants = [m for m in sellable if m[5] < 6000]
    capital = [m for m in sellable if m[5] >= 6000]
    cancelled = {5, 12, 19, 26}
    returns = {8, 22}
    one_time = {14: ONE_TIME_CUSTOMERS[0], 28: ONE_TIME_CUSTOMERS[1]}
    forced_customer = {3: "0000100103", 9: "0000100103", 11: "0000200203", 16: "0000300301"}
    headers, items = [], []
    ingest = dt.datetime(2026, 11, 27, 1, 30, 0)
    for n in range(1, 31):
        vbeln = f"00500{10000 + n:05d}"
        kunnr = one_time.get(n) or forced_customer.get(n) or cust_cycle[(n * 7) % len(cust_cycle)]
        land = country.get(kunnr, "US")
        waerk = CURRENCY[land]
        erdat = ORDER_DATES[n % len(ORDER_DATES)]
        auart = "ZRE" if n in returns else "ZOR"
        abstk = "C" if n in cancelled else ("B" if n % 3 == 0 else "A")
        vkorg = {"US": "US01", "JP": "JP01", "AU": "AP01", "CA": "CA01"}.get(land, "EU01")
        headers.append((vbeln, auart, erdat, kunnr, vkorg, waerk, abstk, ingest + dt.timedelta(minutes=n)))
        n_lines = 1 + (n % 3)
        for li in range(n_lines):
            posnr = f"{(li + 1) * 10:06d}"
            pool = capital if (n + li) % 5 == 0 else implants
            m = pool[(n * 3 + li) % len(pool)]
            qty = 1 if m in capital else rng.choice([2, 4, 6, 8, 10, 12])
            if auart == "ZRE":
                qty = rng.choice([1, 2])
            usd = m[5] * qty * (1 - rng.choice([0.0, 0.05, 0.08, 0.12]))
            netwr = _d(usd / float(FX_DAILY[(waerk, erdat)]) if waerk != "USD" else usd)
            if waerk == "JPY":
                netwr = _d(netwr, "1")
            plant = {"US": "US10", "IE": "IE10", "DE": "DE10", "CH": "CH10"}.get(land, "US20" if m in capital else "IE10")
            matnr: str | None = m[0]
            abgru = None
            if (n, li) in ((7, 1), (24, 0)):
                abgru = "Z1"      # item rejected: customer cancelled the line
            if (n, li) == (17, 1):
                matnr = None      # data-entry defect: legacy routes it to W_SALES_ORDER_ERR
            items.append((vbeln, posnr, matnr, _d(qty, "0.001"), netwr, plant, abgru, "I", ingest + dt.timedelta(minutes=n, seconds=li)))
    # CDC replays (legacy staging keeps the latest version only)
    replay = [i for i in items if i[0] == "0050010003" and i[1] == "000010"][0]
    items.append(replay[:7] + ("U", replay[8] + dt.timedelta(hours=20)))           # exact replay
    upd = [i for i in items if i[0] == "0050010020" and i[1] == "000010"][0]
    new_qty = upd[3] + 1
    new_net = _d(upd[4] / upd[3] * new_qty) if upd[3] else upd[4]
    items.append(upd[:3] + (new_qty, new_net) + upd[5:7] + ("U", upd[8] + dt.timedelta(hours=26)))  # quantity changed
    return headers, items


ORDER_HEADERS, ORDER_ITEMS = _orders()


def _bronze_vbak() -> TableSpec:
    return TableSpec(
        "bronze_sap_vbak", "bronze", "SAP ECC VBAK sales document headers (orders and returns) landed by the SAP CDC ingest.",
        [Column("vbeln", "STRING", "Sales document number"),
         Column("auart", "STRING", "Sales document type: ZOR standard order, ZRE return"),
         Column("erdat", "DATE", "Order creation date"),
         Column("kunnr", "STRING", "Sold-to customer number"),
         Column("vkorg", "STRING", "Sales organisation"),
         Column("waerk", "STRING", "Document currency"),
         Column("abstk", "STRING", "Overall rejection status: A not rejected, B partly, C fully rejected (cancelled)"),
         Column("_ingest_ts", "TIMESTAMP", "When the CDC row landed in bronze")],
        list(ORDER_HEADERS), project="O2C", primary_key=["vbeln"])


def _bronze_vbap() -> TableSpec:
    return TableSpec(
        "bronze_sap_vbap", "bronze", "SAP ECC VBAP sales document items landed by the SAP CDC ingest (updates arrive as new rows).",
        [Column("vbeln", "STRING", "Sales document number"),
         Column("posnr", "STRING", "Item number (000010, 000020, ...)"),
         Column("matnr", "STRING", "Material number (Stryker-style catalogue number)"),
         Column("kwmeng", "DECIMAL(13,3)", "Order quantity in sales units"),
         Column("netwr", "DECIMAL(18,2)", "Net value of the item in document currency"),
         Column("werks", "STRING", "Delivering plant"),
         Column("abgru", "STRING", "Reason for rejection (Z1 customer cancelled the line); null when open"),
         Column("_op", "STRING", "CDC operation: I insert, U update"),
         Column("_ingest_ts", "TIMESTAMP", "When the CDC row landed in bronze")],
        list(ORDER_ITEMS), project="O2C", primary_key=["vbeln", "posnr", "_ingest_ts"])


def _bronze_mara() -> TableSpec:
    rows = [(m[0], m[1], m[2], m[3], m[4], dt.date(2019, 1 + i % 12, 2)) for i, m in enumerate(MATERIALS)]
    return TableSpec(
        "bronze_sap_mara", "bronze", "SAP ECC MARA material master (finished goods FERT, trading goods HAWA, raw ROH, semi-finished HALB).",
        [Column("matnr", "STRING", "Material number"),
         Column("maktx", "STRING", "Material description"),
         Column("mtart", "STRING", "Material type: FERT finished, HAWA trading good, ROH raw, HALB semi-finished"),
         Column("prdha_text", "STRING", "Product family (product hierarchy text)"),
         Column("meins", "STRING", "Base unit of measure"),
         Column("ersda", "DATE", "Created on")],
        rows, project="INV", primary_key=["matnr"])


def _batch_stock() -> list[tuple]:
    rng = random.Random(SEED + 3)
    rows: list[tuple] = []
    plan = [
        ("US10", "6541-4-515", "0001", 3), ("US10", "6541-4-516", "0001", 2), ("US10", "5521-B-400", "0001", 2),
        ("US10", "7215-000-000", "0001", 1), ("US10", "0700-001-000", "0002", 1), ("US20", "99577-001", "0001", 2),
        ("US20", "3009-000-001", "0001", 1), ("US20", "1688-010-000", "0001", 1), ("PR10", "6052-9-130", "0001", 2),
        ("PR10", "502-11-52E", "0001", 2), ("IE10", "6052-9-130", "0001", 2), ("IE10", "502-11-52E", "0002", 1),
        ("IE10", "1818-0011-380", "0001", 3), ("DE10", "1818-0011-380", "0001", 2), ("DE10", "5400-050-000", "0001", 1),
        ("CH10", "6541-4-515", "0001", 1), ("CH10", "5521-B-400", "0001", 2), ("CH10", "1688-010-000", "0002", 1),
        ("US10", "6541-4-515", "9000", 1), ("IE10", "502-11-52E", "9000", 1), ("DE10", "1818-0011-380", "9000", 1),
        ("US10", "RAW-CC-ROD-25", "0001", 1), ("IE10", "RAW-TI64-PWD", "0001", 1), ("US10", "HALB-TRI-FEM-5", "0001", 1),
    ]
    null_unrestricted = {("US10", "5521-B-400", 1), ("PR10", "6052-9-130", 0), ("IE10", "1818-0011-380", 2), ("CH10", "5521-B-400", 1)}
    for werks, matnr, lgort, n_batches in plan:
        capital = MAT[matnr][5] >= 6000
        for b in range(n_batches):
            charg = f"{werks[:2]}{sum(map(ord, matnr)) % 900 + 100}{b + 1:02d}"
            clabs = None if (werks, matnr, b) in null_unrestricted else _d(rng.choice([1, 2, 3]) if capital else rng.choice([6, 12, 18, 24, 30, 48]), "0.001")
            cspem = _d(rng.choice([0, 0, 0, 1, 2]), "0.001") if rng.random() < 0.6 else None
            cinsm = _d(rng.choice([0, 0, 2, 4]) if not capital else 0, "0.001")
            rows.append((werks, matnr, lgort, charg, clabs, cspem, cinsm, SNAPSHOT_DATE,
                         dt.datetime(2026, 12, 7, 4, 0, 0) + dt.timedelta(seconds=len(rows))))
    return rows


BATCH_STOCK = _batch_stock()


def _bronze_mchb() -> TableSpec:
    return TableSpec(
        "bronze_sap_mchb", "bronze", "SAP ECC MCHB batch stock per plant / storage location / batch, daily snapshot extract.",
        [Column("werks", "STRING", "Plant"),
         Column("matnr", "STRING", "Material number"),
         Column("lgort", "STRING", "Storage location (0001 main, 0002 consignment, 9000 scrap)"),
         Column("charg", "STRING", "Batch number"),
         Column("clabs", "DECIMAL(13,3)", "Unrestricted-use stock; can be null after a reversed goods movement"),
         Column("cspem", "DECIMAL(13,3)", "Blocked stock; null when never blocked"),
         Column("cinsm", "DECIMAL(13,3)", "Stock in quality inspection"),
         Column("snapshot_date", "DATE", "Business date of the stock snapshot"),
         Column("_ingest_ts", "TIMESTAMP", "When the extract landed in bronze")],
        list(BATCH_STOCK), project="INV", primary_key=["werks", "matnr", "lgort", "charg", "snapshot_date"])


def _gl_lines() -> list[tuple]:
    rng = random.Random(SEED + 5)
    rows: list[tuple] = []
    doc = 1900000000
    for bukrs, (_, lc) in COMPANY_CODES.items():
        n_rev = 5 if bukrs == "1000" else 4
        dates = ORDER_DATES[:]
        for i in range(n_rev):
            doc += 1
            amt = _d(rng.choice([18400, 24900, 32750, 9700, 14550, 21980, 45600]) * (0.92 if lc == "EUR" else 0.88 if lc == "CHF" else 1.0))
            budat = dates[(i * 2 + int(bukrs[0])) % len(dates)]
            rev_acct = "400100" if amt > 20000 else "400000"
            kunnr = CUSTOMERS[(i * 5 + int(bukrs[0])) % len(CUSTOMERS)][0]
            rows.append((bukrs, str(doc), 2026, "001", budat, 11, "120000", "S", amt, lc, kunnr))
            rows.append((bukrs, str(doc), 2026, "002", budat, 11, rev_acct, "H", amt, lc, kunnr))
        for i in range(3):
            doc += 1
            amt = _d(rng.choice([3100, 5400, 7800, 12100]) * (0.92 if lc == "EUR" else 0.88 if lc == "CHF" else 1.0))
            budat = dates[(i * 3 + 1) % len(dates)]
            rows.append((bukrs, str(doc), 2026, "001", budat, 11, "500000", "S", amt, lc, None))
            rows.append((bukrs, str(doc), 2026, "002", budat, 11, "140000", "H", amt, lc, None))
        doc += 1
        amt = _d(rng.choice([2390, 4850, 2610]) * (0.92 if lc == "EUR" else 0.88 if lc == "CHF" else 1.0))
        budat = dates[6]
        kunnr = CUSTOMERS[int(bukrs[0]) * 2][0]
        rows.append((bukrs, str(doc), 2026, "001", budat, 11, "410000", "S", amt, lc, kunnr))
        rows.append((bukrs, str(doc), 2026, "002", budat, 11, "120000", "H", amt, lc, kunnr))
    return rows


GL_LINES = _gl_lines()


def _bronze_bseg() -> TableSpec:
    return TableSpec(
        "bronze_sap_bseg", "bronze", "SAP ECC accounting document lines (BKPF header fields joined onto BSEG) for fiscal period 11/2026.",
        [Column("bukrs", "STRING", "Company code (1000 US, 2000 IE, 3000 DE, 4000 CH)"),
         Column("belnr", "STRING", "Accounting document number"),
         Column("gjahr", "INT", "Fiscal year"),
         Column("buzei", "STRING", "Line item within the document"),
         Column("budat", "DATE", "Posting date"),
         Column("monat", "INT", "Fiscal period"),
         Column("hkont", "STRING", "G/L account (120000 AR, 140000 inventory, 400000/400100 revenue, 410000 returns, 500000 COGS)"),
         Column("shkzg", "STRING", "Debit/credit indicator: S debit, H credit"),
         Column("dmbtr", "DECIMAL(18,2)", "Amount in local (company code) currency, unsigned"),
         Column("waers_lc", "STRING", "Local currency of the company code"),
         Column("kunnr", "STRING", "Customer on AR / revenue lines; null otherwise")],
        list(GL_LINES), project="FGL", primary_key=["bukrs", "belnr", "gjahr", "buzei"])


def _bronze_fx() -> TableSpec:
    rows = []
    for (cur, d), rate in sorted(FX_DAILY.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        rows.append((cur, "USD", "M", d, rate))
    for cur, rate in FX_EOM.items():
        rows.append((cur, "USD", "EOM", MONTH_END, _d(rate, "0.000001")))
    return TableSpec(
        "bronze_fx_rates", "bronze", "Exchange rates to USD (SAP TCURR equivalent): rate_type M = daily average on valid_date, EOM = month-end closing rate.",
        [Column("from_currency", "STRING", "Source currency"),
         Column("to_currency", "STRING", "Target currency (USD)"),
         Column("rate_type", "STRING", "M daily average (legacy KURST M), EOM month-end closing rate"),
         Column("valid_date", "DATE", "Date the rate applies to"),
         Column("rate", "DECIMAL(18,6)", "Units of USD per one unit of from_currency")],
        rows, project="FGL", primary_key=["from_currency", "to_currency", "rate_type", "valid_date"])


# ------------------------------------------------------------------------------------------------- legacy logic

def _latest(rows: list[tuple], key_idx: tuple[int, ...], ts_idx: int) -> list[tuple]:
    best: dict[tuple, tuple] = {}
    for r in rows:
        k = tuple(r[i] for i in key_idx)
        if k not in best or r[ts_idx] > best[k][ts_idx]:
            best[k] = r
    return list(best.values())


def _initcap(s: str) -> str:
    return " ".join(w[:1].upper() + w[1:].lower() if w else w for w in s.split(" "))


def legacy_customer_dim(kna1: list[tuple]) -> list[tuple]:
    """m_O2C_W_CUSTOMER_D: SQ filter LOEVM IS NULL, cleanse, SCD type 1 (latest values win), WID from SEQ_CUSTOMER_WID."""
    latest = sorted(_latest([r for r in kna1 if r[7] is None], (0,), 9), key=lambda r: r[0])
    out = [(-1, "UNSPECIFIED", "Unspecified customer", "NA", "NA", "NA", "NA")]
    for i, r in enumerate(latest):
        out.append((1001 + i, r[0].strip(), _initcap(r[1]), r[2].upper(), r[3] if r[3] is not None else "NA", r[4], r[5]))
    return out


def legacy_sales_order_fact(vbak: list[tuple], vbap: list[tuple], cust_dim: list[tuple]) -> tuple[list[tuple], list[tuple]]:
    """m_O2C_W_SALES_ORDER_F: latest staged item, FIL_VALID_ORDERS, LKP customer (default -1), LKP daily FX,
    EXP signs, RTR (null material -> W_SALES_ORDER_ERR), SEQ_ORDER_LINE_WID."""
    hdr = {h[0]: h for h in vbak}
    wid = {c[1]: c[0] for c in cust_dim if c[0] != -1}
    items = sorted(_latest(vbap, (0, 1), 8), key=lambda r: (r[0], r[1]))
    fact, err = [], []
    seq = 500001
    for it in items:
        h = hdr[it[0]]
        if not (h[6] != "C" and it[6] is None):
            continue
        cust_wid = wid.get(h[3].strip(), -1)
        rate = Decimal(1) if h[5] == "USD" else FX_DAILY[(h[5], h[2])]
        sign = -1 if h[1] == "ZRE" else 1
        net_doc = _d(it[4] * sign)
        net_usd = _d(it[4] * rate * sign)
        qty = _d(it[3] * sign, "0.001")
        if it[2] is None:
            err.append((it[0], it[1], h[2], h[3].strip(), "MATERIAL_MISSING", "MATNR is null on the order item"))
            continue
        fact.append((seq, it[0], it[1], h[2], cust_wid, h[3].strip(), it[2], it[5], qty, net_doc, h[5], net_usd, h[1], "Y" if h[1] == "ZRE" else "N"))
        seq += 1
    return fact, err


def legacy_inventory_daily(mchb: list[tuple]) -> list[tuple]:
    """m_INV_W_INVENTORY_DAILY_F: JNR MARA, FIL scrap/material type, EXP NVL(...,0), AGG by plant/material/sloc."""
    agg: dict[tuple, list[Decimal]] = {}
    for r in mchb:
        werks, matnr, lgort, _charg, clabs, cspem, cinsm, snap, _ts = r
        if lgort == "9000" or MAT[matnr][2] not in ("FERT", "HAWA"):
            continue
        k = (snap, werks, matnr, lgort)
        a = agg.setdefault(k, [Decimal(0), Decimal(0), Decimal(0)])
        a[0] += clabs if clabs is not None else Decimal(0)
        a[1] += cspem if cspem is not None else Decimal(0)
        a[2] += cinsm if cinsm is not None else Decimal(0)
    out = []
    for k in sorted(agg):
        u, b, q = agg[k]
        out.append((k[0], k[1], k[2], k[3], _d(u, "0.001"), _d(b, "0.001"), _d(q, "0.001"), _d(u + q, "0.001")))
    return out


def legacy_gl_balance(bseg: list[tuple]) -> list[tuple]:
    """m_FGL_W_GL_BALANCE_F: signed amounts, LKP_FX_DAILY on posting date (KURST M), ROUND per line, AGG by
    company code / year / period / account."""
    agg: dict[tuple, list] = {}
    for r in bseg:
        bukrs, _belnr, gjahr, _buzei, budat, monat, hkont, shkzg, dmbtr, lc, _k = r
        signed = -dmbtr if shkzg == "H" else dmbtr
        rate = Decimal(1) if lc == "USD" else FX_DAILY[(lc, budat)]
        usd = _d(signed * rate)
        a = agg.setdefault((bukrs, gjahr, monat, hkont), [Decimal(0), Decimal(0), 0])
        a[0] += signed
        a[1] += usd
        a[2] += 1
    return [(k[0], k[1], k[2], k[3], _d(v[0]), _d(v[1]), v[2]) for k, v in sorted(agg.items())]


# ------------------------------------------------------------------------------------------------- catalog

PROJECTS = [
    ("O2C", "Order-to-Cash", "Informatica PowerCenter 10.4", "O2C_DW", "Commercial Data Engineering", "MIGRATED_VALIDATING", dt.date(2026, 11, 30),
     "Customer dimension and sales order fact feeding bookings, revenue and backlog reporting."),
    ("INV", "Inventory & Supply", "Informatica PowerCenter 10.4", "INV_DW", "Supply Chain Data Engineering", "MIGRATED_VALIDATING", dt.date(2026, 12, 5),
     "Daily on-hand by plant, material and storage location for MRP and days-of-supply."),
    ("FGL", "Finance General Ledger", "Informatica PowerCenter 10.4 + Oracle PL/SQL", "FIN_DW", "Finance Data Engineering", "MIGRATED_PARALLEL_RUN", dt.date(2026, 12, 14),
     "Monthly GL balances in local currency and USD, AR-to-GL tie-out and P&L."),
]

ARTIFACTS = [
    # artifact_id, project, type, folder, file, legacy object, description
    ("ART-INFA-001", "O2C", "informatica_xml", "informatica", "wf_O2C_CUSTOMER_DIM.xml", "wf_O2C_CUSTOMER_DIM",
     "PowerCenter export: customer dimension W_CUSTOMER_D (SCD type 1 with unknown member)"),
    ("ART-INFA-002", "O2C", "informatica_xml", "informatica", "wf_O2C_SALES_ORDER_FACT.xml", "wf_O2C_SALES_ORDER_FACT",
     "PowerCenter export: sales order fact W_SALES_ORDER_F with error routing"),
    ("ART-INFA-003", "INV", "informatica_xml", "informatica", "wf_INV_DAILY_ONHAND.xml", "wf_INV_DAILY_ONHAND",
     "PowerCenter export: daily on-hand W_INVENTORY_DAILY_F"),
    ("ART-INFA-004", "FGL", "informatica_xml", "informatica", "wf_FGL_GL_BALANCE.xml", "wf_FGL_GL_BALANCE",
     "PowerCenter export: monthly GL balance W_GL_BALANCE_F"),
    ("ART-SQL-001", "O2C", "sql_script", "sql", "sp_o2c_refresh_open_backlog.sql", "O2C_DW.SP_REFRESH_OPEN_BACKLOG",
     "Oracle stored procedure: open backlog aggregate W_OPEN_BACKLOG_A"),
    ("ART-SQL-002", "FGL", "sql_script", "sql", "sp_fgl_ar_gl_tieout.sql", "FIN_DW.SP_AR_GL_TIEOUT",
     "Oracle stored procedure: AR-to-GL revenue tie-out W_AR_GL_TIEOUT_A (reads O2C and FGL)"),
    ("ART-SH-001", "O2C", "shell_script", "scripts", "run_o2c_nightly.sh", "run_o2c_nightly.sh",
     "Nightly O2C batch: pmcmd workflows then the backlog procedure"),
    ("ART-PY-001", "FGL", "python_script", "scripts", "fx_rate_extract.py", "fx_rate_extract.py",
     "Daily FX rate extract to the TCURR staging flat file"),
    ("ART-DBX-001", "O2C", "databricks_sql", "migrated", "o2c_medallion.sql", "PL-O2C-01",
     "Migrated Databricks SQL for the O2C silver and gold tables"),
    ("ART-DBX-002", "INV", "databricks_sql", "migrated", "inv_medallion.sql", "PL-INV-01",
     "Migrated Databricks SQL for the INV silver and gold tables"),
    ("ART-DBX-003", "FGL", "databricks_sql", "migrated", "fgl_medallion.sql", "PL-FGL-01",
     "Migrated Databricks SQL for the FGL silver and gold tables"),
]

# asset_id, type, name, project, owner team, criticality, description, legacy equivalent
ASSETS = [
    ("JOB-ING-01", "job", "sap_ecc_cdc_ingest", "O2C", "Platform Data Engineering", "TIER_1", "Lakeflow Connect SAP ECC CDC ingest into the bronze_sap_* tables", "Oracle STG_* nightly loads"),
    ("JOB-FX-01", "job", "fx_rates_ingest", "FGL", "Finance Data Engineering", "TIER_1", "Daily exchange-rate ingest into bronze_fx_rates (replaces fx_rate_extract.py)", "fx_rate_extract.py"),
    ("PL-O2C-01", "pipeline", "o2c_medallion", "O2C", "Commercial Data Engineering", "TIER_1", "Lakeflow pipeline building the O2C silver and gold tables", "wf_O2C_CUSTOMER_DIM + wf_O2C_SALES_ORDER_FACT"),
    ("PL-INV-01", "pipeline", "inv_medallion", "INV", "Supply Chain Data Engineering", "TIER_1", "Lakeflow pipeline building silver_batch_stock and gold_inventory_daily", "wf_INV_DAILY_ONHAND"),
    ("PL-FGL-01", "pipeline", "fgl_medallion", "FGL", "Finance Data Engineering", "TIER_1", "Lakeflow pipeline building silver_gl_line and gold_gl_balance", "wf_FGL_GL_BALANCE"),
    ("NB-O2C-01", "notebook", "Open backlog by customer", "O2C", "Commercial Analytics", "TIER_2", "Open (unshipped) order value by customer and sales org", "SP_REFRESH_OPEN_BACKLOG"),
    ("NB-FGL-01", "notebook", "AR-to-GL revenue tie-out", "FGL", "Finance Controllership", "TIER_1", "Ties O2C net revenue (USD) to GL revenue accounts per month", "SP_AR_GL_TIEOUT"),
    ("NB-INV-01", "notebook", "Days of supply", "INV", "Supply Chain Analytics", "TIER_2", "Nettable on-hand divided by trailing daily demand per plant and material", None),
    ("NB-DS-01", "notebook", "Demand forecast features", "INV", "Data Science", "TIER_2", "Feature table for the implant demand forecast (orders + on-hand)", None),
    ("RPT-O2C-01", "dashboard", "Daily Bookings & Revenue", "O2C", "Commercial Analytics", "TIER_1", "AI/BI dashboard: bookings, net revenue USD, returns by region", "OBIEE Sales Analytics"),
    ("RPT-O2C-02", "dashboard", "Customer 360", "O2C", "Commercial Analytics", "TIER_2", "Customer profile, account group and order history", "OBIEE Customer"),
    ("RPT-O2C-03", "report", "Unassigned customer orders", "O2C", "Order Management", "TIER_3", "Orders booked to the unspecified customer member (customer_key = -1) for clean-up", "OBIEE exception report"),
    ("RPT-INV-01", "dashboard", "Inventory Health", "INV", "Supply Chain Analytics", "TIER_1", "On-hand, blocked and nettable stock by plant", "OBIEE Inventory"),
    ("RPT-FGL-01", "report", "Monthly P&L by company code", "FGL", "Finance Controllership", "TIER_1", "Revenue, returns and COGS in USD per company code", "Hyperion FR P&L"),
    ("RPT-FGL-02", "report", "Revenue tie-out exceptions", "FGL", "Finance Controllership", "TIER_1", "Months where O2C and GL revenue differ beyond tolerance", "SP_AR_GL_TIEOUT exception list"),
    ("GEN-O2C-01", "genie_space", "Commercial analytics Q&A", "O2C", "Commercial Analytics", "TIER_2", "Genie space over bookings, customers and returns", None),
]

# asset_id, direction (reads|writes|reads_asset), object (table or upstream asset id), column (nullable)
ASSET_DEPENDENCIES = [
    ("JOB-ING-01", "writes", "bronze_sap_kna1", None), ("JOB-ING-01", "writes", "bronze_sap_vbak", None),
    ("JOB-ING-01", "writes", "bronze_sap_vbap", None), ("JOB-ING-01", "writes", "bronze_sap_mara", None),
    ("JOB-ING-01", "writes", "bronze_sap_mchb", None), ("JOB-ING-01", "writes", "bronze_sap_bseg", None),
    ("JOB-FX-01", "writes", "bronze_fx_rates", None),
    ("PL-O2C-01", "reads", "bronze_sap_kna1", None), ("PL-O2C-01", "reads", "bronze_sap_vbak", None),
    ("PL-O2C-01", "reads", "bronze_sap_vbap", None), ("PL-O2C-01", "reads", "bronze_fx_rates", None),
    ("PL-O2C-01", "writes", "silver_customer", None), ("PL-O2C-01", "writes", "silver_sales_order_line", None),
    ("PL-O2C-01", "writes", "gold_customer_dim", None), ("PL-O2C-01", "writes", "gold_sales_order_fact", None),
    ("PL-INV-01", "reads", "bronze_sap_mchb", None), ("PL-INV-01", "reads", "bronze_sap_mara", None),
    ("PL-INV-01", "writes", "silver_batch_stock", None), ("PL-INV-01", "writes", "gold_inventory_daily", None),
    ("PL-FGL-01", "reads", "bronze_sap_bseg", None), ("PL-FGL-01", "reads", "bronze_fx_rates", None),
    ("PL-FGL-01", "writes", "silver_gl_line", None), ("PL-FGL-01", "writes", "gold_gl_balance", None),
    ("NB-O2C-01", "reads", "gold_sales_order_fact", "net_value_usd"), ("NB-O2C-01", "reads", "gold_sales_order_fact", "customer_key"),
    ("NB-O2C-01", "reads", "gold_customer_dim", "customer_key"), ("NB-O2C-01", "reads", "gold_customer_dim", "sales_org"),
    ("NB-FGL-01", "reads", "gold_sales_order_fact", "net_value_usd"), ("NB-FGL-01", "reads", "gold_sales_order_fact", "order_date"),
    ("NB-FGL-01", "reads", "gold_gl_balance", "balance_usd"), ("NB-FGL-01", "reads", "gold_gl_balance", "gl_account"),
    ("NB-INV-01", "reads", "gold_inventory_daily", "nettable_qty"), ("NB-INV-01", "reads", "gold_sales_order_fact", "quantity"),
    ("NB-DS-01", "reads", "gold_sales_order_fact", "quantity"), ("NB-DS-01", "reads", "gold_sales_order_fact", "material_number"),
    ("NB-DS-01", "reads", "gold_inventory_daily", "unrestricted_qty"),
    ("RPT-O2C-01", "reads", "gold_sales_order_fact", "net_value_usd"), ("RPT-O2C-01", "reads", "gold_sales_order_fact", "order_date"),
    ("RPT-O2C-01", "reads", "gold_sales_order_fact", "is_return"), ("RPT-O2C-01", "reads", "gold_customer_dim", "country_code"),
    ("RPT-O2C-02", "reads", "gold_customer_dim", None), ("RPT-O2C-02", "reads", "gold_sales_order_fact", "customer_key"),
    ("RPT-O2C-03", "reads", "gold_sales_order_fact", "customer_key"), ("RPT-O2C-03", "reads", "gold_sales_order_fact", "customer_number"),
    ("RPT-INV-01", "reads", "gold_inventory_daily", "unrestricted_qty"), ("RPT-INV-01", "reads", "gold_inventory_daily", "blocked_qty"),
    ("RPT-INV-01", "reads", "gold_inventory_daily", "nettable_qty"),
    ("RPT-FGL-01", "reads", "gold_gl_balance", "balance_usd"), ("RPT-FGL-01", "reads", "gold_gl_balance", "company_code"),
    ("RPT-FGL-02", "reads_asset", "NB-FGL-01", None),
    ("GEN-O2C-01", "reads", "gold_sales_order_fact", None), ("GEN-O2C-01", "reads", "gold_customer_dim", None),
]

# mapping_id, project, legacy table, uc table, legacy mapping, migrated by, natural key, grain, artifact
TABLE_MAPPINGS = [
    ("TM-O2C-01", "O2C", "legacy_w_customer_d", "gold_customer_dim", "m_O2C_W_CUSTOMER_D", "PL-O2C-01",
     "customer_number", "customer_number", "ART-INFA-001"),
    ("TM-O2C-02", "O2C", "legacy_w_sales_order_f", "gold_sales_order_fact", "m_O2C_W_SALES_ORDER_F", "PL-O2C-01",
     "order_number,line_number", "order_number,line_number", "ART-INFA-002"),
    ("TM-INV-01", "INV", "legacy_w_inventory_daily_f", "gold_inventory_daily", "m_INV_W_INVENTORY_DAILY_F", "PL-INV-01",
     "snapshot_date,plant_code,material_number,storage_location", "snapshot_date,plant_code,material_number,storage_location", "ART-INFA-003"),
    ("TM-FGL-01", "FGL", "legacy_w_gl_balance_f", "gold_gl_balance", "m_FGL_W_GL_BALANCE_F", "PL-FGL-01",
     "company_code,fiscal_year,fiscal_period,gl_account", "company_code,fiscal_year,fiscal_period,gl_account", "ART-INFA-004"),
]

# mapping_id, legacy column, uc column, legacy transformation rule (business wording), compare mode, tolerance
COLUMN_MAPPINGS = [
    ("TM-O2C-01", "CUSTOMER_WID", "customer_key", "SEQ_CUSTOMER_WID.NEXTVAL on insert; -1 is the unspecified member", "ignore", None),
    ("TM-O2C-01", "CUSTOMER_NUM", "customer_number", "LTRIM(RTRIM(KUNNR))", "key", None),
    ("TM-O2C-01", "CUSTOMER_NAME", "customer_name", "INITCAP(NAME1)", "exact", None),
    ("TM-O2C-01", "COUNTRY_CODE", "country_code", "UPPER(LAND1)", "exact", None),
    ("TM-O2C-01", "REGION_CODE", "region_code", "IIF(ISNULL(REGIO),'NA',REGIO)", "exact", None),
    ("TM-O2C-01", "ACCOUNT_GROUP", "account_group", "KTOKD", "exact", None),
    ("TM-O2C-01", "SALES_ORG", "sales_org", "VKORG", "exact", None),
    ("TM-O2C-02", "ORDER_NUM", "order_number", "VBELN", "key", None),
    ("TM-O2C-02", "LINE_NUM", "line_number", "POSNR", "key", None),
    ("TM-O2C-02", "ORDER_DT", "order_date", "ERDAT", "exact", None),
    ("TM-O2C-02", "CUSTOMER_WID", "customer_key", "LKP_W_CUSTOMER_D on CUSTOMER_NUM; no match -> -1", "exact_surrogate", None),
    ("TM-O2C-02", "CUSTOMER_NUM", "customer_number", "LTRIM(RTRIM(KUNNR))", "exact", None),
    ("TM-O2C-02", "MATERIAL_NUM", "material_number", "MATNR (null material routed to W_SALES_ORDER_ERR)", "exact", None),
    ("TM-O2C-02", "PLANT_CODE", "plant_code", "WERKS", "exact", None),
    ("TM-O2C-02", "ORDER_QTY", "quantity", "IIF(AUART='ZRE', -KWMENG, KWMENG)", "numeric", 0.001),
    ("TM-O2C-02", "NET_AMT_DOC", "net_value_doc", "IIF(AUART='ZRE', -NETWR, NETWR)", "numeric", 0.01),
    ("TM-O2C-02", "DOC_CURR_CODE", "currency_code", "WAERK", "exact", None),
    ("TM-O2C-02", "NET_AMT_USD", "net_value_usd", "ROUND(NET_AMT_DOC * daily rate on ORDER_DT, 2)", "numeric", 0.01),
    ("TM-O2C-02", "ORDER_TYPE", "order_type", "AUART", "exact", None),
    ("TM-O2C-02", "RETURN_FLG", "is_return", "IIF(AUART='ZRE','Y','N')", "exact", None),
    ("TM-INV-01", "SNAPSHOT_DT", "snapshot_date", "$$SNAPSHOT_DT", "key", None),
    ("TM-INV-01", "PLANT_CODE", "plant_code", "WERKS", "key", None),
    ("TM-INV-01", "MATERIAL_NUM", "material_number", "MATNR", "key", None),
    ("TM-INV-01", "SLOC_CODE", "storage_location", "LGORT", "key", None),
    ("TM-INV-01", "UNRESTR_QTY", "unrestricted_qty", "SUM(IIF(ISNULL(CLABS),0,CLABS))", "numeric", 0.001),
    ("TM-INV-01", "BLOCKED_QTY", "blocked_qty", "SUM(IIF(ISNULL(CSPEM),0,CSPEM))", "numeric", 0.001),
    ("TM-INV-01", "QI_QTY", "qi_qty", "SUM(IIF(ISNULL(CINSM),0,CINSM))", "numeric", 0.001),
    ("TM-INV-01", "NETTABLE_QTY", "nettable_qty", "SUM_UNRESTR_QTY + SUM_QI_QTY", "numeric", 0.001),
    ("TM-FGL-01", "COMPANY_CODE", "company_code", "BUKRS", "key", None),
    ("TM-FGL-01", "FISCAL_YEAR", "fiscal_year", "GJAHR", "key", None),
    ("TM-FGL-01", "FISCAL_PERIOD", "fiscal_period", "MONAT", "key", None),
    ("TM-FGL-01", "GL_ACCOUNT", "gl_account", "HKONT", "key", None),
    ("TM-FGL-01", "BAL_AMT_LC", "balance_lc", "SUM(IIF(SHKZG='H', -DMBTR, DMBTR))", "numeric", 0.01),
    ("TM-FGL-01", "BAL_AMT_USD", "balance_usd", "SUM(ROUND(signed amount * daily rate on BUDAT, 2))", "numeric", 0.01),
    ("TM-FGL-01", "LINE_CNT", "line_count", "COUNT(*)", "numeric", 0),
]


def _sha(*parts: Any) -> str:
    return hashlib.sha256("|".join(str(p) for p in parts).encode()).hexdigest()[:16]


# ------------------------------------------------------------------------------------------------- assemble

def bronze_tables() -> list[TableSpec]:
    return [_bronze_kna1(), _bronze_vbak(), _bronze_vbap(), _bronze_mara(), _bronze_mchb(), _bronze_bseg(), _bronze_fx()]


def legacy_tables() -> list[TableSpec]:
    kna1 = _bronze_kna1().rows
    cust = legacy_customer_dim(kna1)
    fact, err = legacy_sales_order_fact(ORDER_HEADERS, ORDER_ITEMS, cust)
    inv = legacy_inventory_daily(BATCH_STOCK)
    gl = legacy_gl_balance(GL_LINES)
    src = "Snapshot export of the legacy Oracle DW target (FIN/O2C/INV_DW) taken for parallel-run validation; read-only."
    return [
        TableSpec("legacy_w_customer_d", "legacy", f"Legacy W_CUSTOMER_D produced by m_O2C_W_CUSTOMER_D. {src}",
                  [Column("CUSTOMER_WID", "BIGINT", "Surrogate key from SEQ_CUSTOMER_WID; -1 = unspecified member"),
                   Column("CUSTOMER_NUM", "STRING", "Customer number (natural key)"),
                   Column("CUSTOMER_NAME", "STRING", "INITCAP(NAME1)"),
                   Column("COUNTRY_CODE", "STRING", "UPPER(LAND1)"),
                   Column("REGION_CODE", "STRING", "Region, NA when missing"),
                   Column("ACCOUNT_GROUP", "STRING", "SAP account group"),
                   Column("SALES_ORG", "STRING", "Sales organisation")], cust, "O2C", ["CUSTOMER_WID"]),
        TableSpec("legacy_w_sales_order_f", "legacy", f"Legacy W_SALES_ORDER_F produced by m_O2C_W_SALES_ORDER_F. {src}",
                  [Column("ORDER_LINE_WID", "BIGINT", "Surrogate key from SEQ_ORDER_LINE_WID"),
                   Column("ORDER_NUM", "STRING", "Sales document number"),
                   Column("LINE_NUM", "STRING", "Item number"),
                   Column("ORDER_DT", "DATE", "Order date"),
                   Column("CUSTOMER_WID", "BIGINT", "Customer surrogate key; -1 when the customer lookup finds no match"),
                   Column("CUSTOMER_NUM", "STRING", "Customer number"),
                   Column("MATERIAL_NUM", "STRING", "Material number"),
                   Column("PLANT_CODE", "STRING", "Delivering plant"),
                   Column("ORDER_QTY", "DECIMAL(13,3)", "Quantity, negative for returns"),
                   Column("NET_AMT_DOC", "DECIMAL(18,2)", "Net amount in document currency, negative for returns"),
                   Column("DOC_CURR_CODE", "STRING", "Document currency"),
                   Column("NET_AMT_USD", "DECIMAL(18,2)", "Net amount in USD at the order-date daily rate"),
                   Column("ORDER_TYPE", "STRING", "ZOR order, ZRE return"),
                   Column("RETURN_FLG", "STRING", "Y for returns")], fact, "O2C", ["ORDER_LINE_WID"]),
        TableSpec("legacy_w_sales_order_err", "legacy", f"Legacy W_SALES_ORDER_ERR: order items the router rejected. {src}",
                  [Column("ORDER_NUM", "STRING", "Sales document number"),
                   Column("LINE_NUM", "STRING", "Item number"),
                   Column("ORDER_DT", "DATE", "Order date"),
                   Column("CUSTOMER_NUM", "STRING", "Customer number"),
                   Column("ERROR_CODE", "STRING", "Router error group"),
                   Column("ERROR_TEXT", "STRING", "Why the row was rejected")], err, "O2C", ["ORDER_NUM", "LINE_NUM"]),
        TableSpec("legacy_w_inventory_daily_f", "legacy", f"Legacy W_INVENTORY_DAILY_F produced by m_INV_W_INVENTORY_DAILY_F. {src}",
                  [Column("SNAPSHOT_DT", "DATE", "Snapshot business date ($$SNAPSHOT_DT)"),
                   Column("PLANT_CODE", "STRING", "Plant"),
                   Column("MATERIAL_NUM", "STRING", "Material number"),
                   Column("SLOC_CODE", "STRING", "Storage location"),
                   Column("UNRESTR_QTY", "DECIMAL(13,3)", "SUM of unrestricted stock, nulls as 0"),
                   Column("BLOCKED_QTY", "DECIMAL(13,3)", "SUM of blocked stock, nulls as 0"),
                   Column("QI_QTY", "DECIMAL(13,3)", "SUM of quality-inspection stock, nulls as 0"),
                   Column("NETTABLE_QTY", "DECIMAL(13,3)", "Unrestricted + quality inspection")], inv, "INV",
                  ["SNAPSHOT_DT", "PLANT_CODE", "MATERIAL_NUM", "SLOC_CODE"]),
        TableSpec("legacy_w_gl_balance_f", "legacy", f"Legacy W_GL_BALANCE_F produced by m_FGL_W_GL_BALANCE_F. {src}",
                  [Column("COMPANY_CODE", "STRING", "Company code"),
                   Column("FISCAL_YEAR", "INT", "Fiscal year"),
                   Column("FISCAL_PERIOD", "INT", "Fiscal period"),
                   Column("GL_ACCOUNT", "STRING", "G/L account"),
                   Column("BAL_AMT_LC", "DECIMAL(18,2)", "Signed balance in local currency"),
                   Column("BAL_AMT_USD", "DECIMAL(18,2)", "Signed balance in USD (per-line daily rate on posting date)"),
                   Column("LINE_CNT", "BIGINT", "Number of posted lines")], gl, "FGL",
                  ["COMPANY_CODE", "FISCAL_YEAR", "FISCAL_PERIOD", "GL_ACCOUNT"]),
    ]


def catalog_tables(volume_root: str = "/Volumes/{catalog}/{schema}") -> list[TableSpec]:
    arts = []
    for a in ARTIFACTS:
        vol = "migrated_code" if a[3] == "migrated" else "legacy_artifacts"
        sub = "" if a[3] == "migrated" else f"{a[3]}/"
        arts.append((a[0], a[1], a[2], f"{volume_root}/{vol}/{sub}{a[4]}", a[4], a[5], a[6]))
    return [
        TableSpec("catalog_projects", "catalog", "Estate catalog: migration projects in scope for the pipeline agent.",
                  [Column("project_id", "STRING", "Project code"), Column("project_name", "STRING", "Project name"),
                   Column("legacy_platform", "STRING", "Platform migrated from"), Column("legacy_folder", "STRING", "Informatica repository folder"),
                   Column("owner_team", "STRING", "Owning data engineering team"), Column("status", "STRING", "Migration status"),
                   Column("go_live_date", "DATE", "Planned cut-over date"), Column("description", "STRING", "Scope")],
                  list(PROJECTS), None, ["project_id"]),
        TableSpec("catalog_artifacts", "catalog", "Estate catalog: legacy artifacts (Informatica XML, SQL, scripts) and migrated Databricks code in the UC volumes.",
                  [Column("artifact_id", "STRING", "Artifact id"), Column("project_id", "STRING", "Project code"),
                   Column("artifact_type", "STRING", "informatica_xml | sql_script | shell_script | python_script | databricks_sql"),
                   Column("volume_path", "STRING", "Path in the UC volume"), Column("file_name", "STRING", "File name"),
                   Column("legacy_object", "STRING", "Workflow / procedure / pipeline the file defines"),
                   Column("description", "STRING", "What the artifact does")], arts, None, ["artifact_id"]),
        TableSpec("catalog_assets", "catalog", "Estate catalog: registered pipelines, jobs, notebooks, dashboards, reports and Genie spaces (the consumers impact analysis walks).",
                  [Column("asset_id", "STRING", "Asset id"), Column("asset_type", "STRING", "job | pipeline | notebook | dashboard | report | genie_space"),
                   Column("asset_name", "STRING", "Name"), Column("project_id", "STRING", "Owning project"),
                   Column("owner_team", "STRING", "Owning team"), Column("criticality", "STRING", "TIER_1 (business critical) .. TIER_3"),
                   Column("description", "STRING", "What it does"), Column("legacy_equivalent", "STRING", "Legacy object it replaced")],
                  list(ASSETS), None, ["asset_id"]),
        TableSpec("catalog_asset_dependencies", "catalog", "Estate catalog: which tables / columns each asset reads or writes (reads_asset = consumes another asset's output).",
                  [Column("asset_id", "STRING", "Asset id"), Column("direction", "STRING", "reads | writes | reads_asset"),
                   Column("object_name", "STRING", "Table name in this schema, or the upstream asset id for reads_asset"),
                   Column("column_name", "STRING", "Column read; null = whole table")], list(ASSET_DEPENDENCIES), None,
                  ["asset_id", "direction", "object_name", "column_name"]),
        TableSpec("catalog_table_mapping", "catalog", "Estate catalog: legacy target table to migrated Unity Catalog table, with natural key and expected grain.",
                  [Column("mapping_id", "STRING", "Mapping id"), Column("project_id", "STRING", "Project code"),
                   Column("legacy_table", "STRING", "Legacy snapshot table"), Column("uc_table", "STRING", "Migrated table"),
                   Column("legacy_mapping", "STRING", "Informatica mapping that loaded the legacy table"),
                   Column("migrated_by", "STRING", "Asset id of the Databricks pipeline"),
                   Column("natural_key", "STRING", "Comma-separated natural key columns of the migrated table"),
                   Column("grain", "STRING", "Comma-separated grain columns (one row per ...)"),
                   Column("legacy_artifact_id", "STRING", "Artifact holding the legacy mapping")],
                  list(TABLE_MAPPINGS), None, ["mapping_id"]),
        TableSpec("catalog_column_mapping", "catalog", "Estate catalog: legacy column to migrated column with the legacy rule and how validation compares them.",
                  [Column("mapping_id", "STRING", "Table mapping id"), Column("legacy_column", "STRING", "Legacy column"),
                   Column("uc_column", "STRING", "Migrated column"), Column("legacy_rule", "STRING", "Legacy transformation rule"),
                   Column("compare_mode", "STRING", "key | exact | numeric | exact_surrogate | ignore"),
                   Column("tolerance", "DOUBLE", "Absolute tolerance for numeric compares")],
                  list(COLUMN_MAPPINGS), None, ["mapping_id", "legacy_column"]),
    ]


LINEAGE_SNAPSHOT_COLUMNS = [
    Column("source_table", "STRING", "Upstream table (short name in this schema, or a fully qualified name outside it)"),
    Column("source_column", "STRING", "Upstream column (null on table-level rows)"),
    Column("target_table", "STRING", "Downstream table"),
    Column("target_column", "STRING", "Downstream column (null on table-level rows)"),
    Column("entity_type", "STRING", "Unity Catalog entity that produced the edge (e.g. DBSQL_QUERY)"),
    Column("event_time", "TIMESTAMP", "Latest lineage event for the edge"),
]


def all_static_tables(volume_root: str = "/Volumes/{catalog}/{schema}") -> list[TableSpec]:
    """Everything this module generates (silver / gold come from the migrated SQL)."""
    return bronze_tables() + legacy_tables() + catalog_tables(volume_root)


def fingerprint() -> str:
    return _sha(ESTATE_VERSION, *[len(t.rows) for t in all_static_tables()])
