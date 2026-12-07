"""FINALv17 K1: the prepared ME4 data, made once before demo day (not on the Pi).

    python agent/me4_prepare.py <ME4 folder>          # writes data/me4/ (me4.db, text/, files/, keyterms.txt)

me4.db: one clean SQLite table per real table of the 6 ME4 files. Excel formula columns are computed here with the
workbook's own formulas (the 7-Eleven file has no stored results). Columns that use TODAY() (days to expiry,
expiry status) are views computed at query time, as Excel would. Every table and column has a one-line meaning in
the _columns table (shown to the LLM). me4_check.py checks the numbers against the RAG tests.
"""

import re
import shutil
import sqlite3
import sys
from pathlib import Path

import docx
import fitz
import openpyxl

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "me4"
F711 = "7-11_Store_Inventory_v2_no_circular_refs.xlsx"
FMM = "Mighty_Mart_Inventory.xlsx"
FDIR = "7-11_Branch_Directory.docx"
FCUR = "BS_Applied_Intelligence_Curriculum.pdf"
FFLOW = "BS_Applied_Intelligence_Course_Flowchart.pdf"
FORG = "UAI_Org_Chart.pdf"
TEXT_FILES = [FDIR, FCUR, FFLOW, FORG]


def snake(s: str) -> str:
    s = str(s).replace("%", " pct").replace("/", " per ").replace("?", "").replace("≤", "le ")
    s = re.sub(r"\((php)\)", "", s, flags=re.I)
    return re.sub(r"[^0-9a-z]+", "_", s.lower()).strip("_")


class DB:
    def __init__(self, path: Path):
        path.unlink(missing_ok=True)
        self.con = sqlite3.connect(path)
        self.con.execute("CREATE TABLE _tables (name TEXT PRIMARY KEY, source TEXT, meaning TEXT)")
        self.con.execute("CREATE TABLE _columns (tbl TEXT, col TEXT, meaning TEXT)")

    def table(self, name, source, meaning, cols: list[tuple[str, str, str]], rows: list[list]):
        """cols: (name, sqlite type, meaning)."""
        self.con.execute(f'CREATE TABLE "{name}" (' + ", ".join(f'"{c}" {t}' for c, t, _ in cols) + ")")
        self.con.executemany(f'INSERT INTO "{name}" VALUES (' + ",".join("?" * len(cols)) + ")", rows)
        self._meta(name, source, meaning, cols)

    def view(self, name, source, meaning, cols: list[tuple[str, str]], sql: str):
        """cols: (name, meaning), in the view's column order."""
        self.con.execute(f'CREATE VIEW "{name}" AS {sql}')
        got = [d[0] for d in self.con.execute(f'SELECT * FROM "{name}" LIMIT 0').description]
        assert got == [c for c, _ in cols], (name, got)
        self._meta(name, source, meaning, [(c, "", m) for c, m in cols])

    def _meta(self, name, source, meaning, cols):
        self.con.execute("INSERT INTO _tables VALUES (?, ?, ?)", (name, source, meaning))
        self.con.executemany("INSERT INTO _columns VALUES (?, ?, ?)", [(name, c, m) for c, _, m in cols])


def num(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return v
    s = str(v).replace(",", "").strip()
    try:
        return int(s)
    except ValueError:
        try:
            return float(s)
        except ValueError:
            return v


def r2(x):
    return None if x is None else round(x, 2)


# --- the two inventory workbooks -------------------------------------------------------------------------------

INV_MEANING = {
    "sku": "stock code (unique)", "product_name": "product name, exact (use lookup)", "barcode": "barcode",
    "category": "category (14 categories)", "sub_category": "sub-category", "brand": "brand",
    "supplier_id": "supplier code (suppliers table)", "unit_price": "selling price per unit, PHP",
    "unit_cost": "cost per unit, PHP", "gross_margin_pct": "gross margin, percent of price",
    "shelf_qty": "units on the shelf", "stockroom_qty": "units in the stockroom",
    "total_qty": "units in stock (shelf + stockroom)", "reorder_point": "reorder when total_qty is at or below this",
    "reorder_qty": "units to order when reordering", "stock_value": "total_qty x unit_cost, PHP (stock value at cost)",
    "last_delivery": "date of the last delivery", "expiry_date": "expiry date (YYYY-MM-DD)",
    "days_to_expiry": "days from today to expiry_date (negative = expired)",
    "expiry_status": "Expired / Critical (7 days or less) / Soon (30 days or less) / OK, as of today",
    "storage_type": "storage type", "units_sold_30d": "units sold in the last 30 days", "units_per_day": "units sold per day",
    "days_of_cover": "total_qty / units_per_day (empty when nothing sells)", "item_status": "status",
    "shelf_cap": "shelf capacity, units", "vat_class": "VAT class", "pack_size": "pack size",
    "shelf_location": "shelf location", "bin": "bin", "active": "active or not", "last_updated": "last updated",
    "notes": "notes", "supplier_name": "supplier name", "profit_per_unit": "unit_price - unit_cost, PHP",
    "shared_with_7_eleven": "Yes if 7-Eleven sells the same product", "retail_value": "total_qty x unit_price, PHP",
}


def inventory_7eleven(db: DB, wb):
    ws = wb["Inventory"]
    rows = list(ws.iter_rows(values_only=True))
    head = [snake(h) for h in rows[0]]
    sup = {r[0]: r[1] for r in list(wb["Suppliers"].iter_rows(values_only=True))[1:] if r[0]}
    out = []
    for r in rows[1:]:
        if not r[0]:
            continue
        d = dict(zip(head, r))
        price, cost = num(d["unit_price"]), num(d["unit_cost"])
        total = num(d["shelf_qty"]) + num(d["stockroom_qty"])                          # =K+L
        per_day = num(d["units_per_day"])
        status = "Out of Stock" if total == 0 else ("Reorder" if total <= num(d["reorder_point"]) else "OK")
        out.append([d["sku"], d["product_name"], str(d["barcode"]), d["category"], d["sub_category"], d["brand"],
                    d["supplier_id"], price, cost, round((price - cost) / price * 100, 2),    # =(H-I)/H
                    num(d["shelf_qty"]), num(d["stockroom_qty"]), total, num(d["reorder_point"]),
                    num(d["reorder_qty"]), r2(total * cost), str(d["last_delivery"]), str(d["expiry_date"]),
                    d["storage_type"], num(d["units_sold_30d"]), per_day,
                    None if not per_day else round(total / per_day, 1),                      # =IF(W=0,"N/A",M/W)
                    status, num(d["shelf_cap"]), d["vat_class"], d["pack_size"], d["shelf_location"], d["bin"],
                    d["active"], str(d["last_updated"]), d["notes"], sup.get(d["supplier_id"]),   # VLOOKUP
                    r2(price - cost), r2(total * price)])
    cols = ["sku", "product_name", "barcode", "category", "sub_category", "brand", "supplier_id", "unit_price",
            "unit_cost", "gross_margin_pct", "shelf_qty", "stockroom_qty", "total_qty", "reorder_point",
            "reorder_qty", "stock_value", "last_delivery", "expiry_date", "storage_type", "units_sold_30d",
            "units_per_day", "days_of_cover", "item_status", "shelf_cap", "vat_class", "pack_size",
            "shelf_location", "bin", "active", "last_updated", "notes", "supplier_name", "profit_per_unit",
            "retail_value"]
    types = {c: "REAL" for c in ("unit_price", "unit_cost", "gross_margin_pct", "stock_value", "units_per_day",
                                 "days_of_cover", "profit_per_unit", "retail_value")}
    types |= {c: "INTEGER" for c in ("shelf_qty", "stockroom_qty", "total_qty", "reorder_point", "reorder_qty",
                                     "units_sold_30d", "shelf_cap")}
    db.table("_inventory_7eleven_base", F711, "internal", [(c, types.get(c, "TEXT"), INV_MEANING[c]) for c in cols], out)
    view_cols = cols[:18] + ["days_to_expiry", "expiry_status"] + cols[18:]
    days = "CAST(julianday(expiry_date) - julianday(date('now','localtime')) AS INTEGER)"
    sel = ", ".join(cols[:18]) + f", {days} AS days_to_expiry, CASE WHEN {days} < 0 THEN 'Expired' WHEN {days} <= 7 " \
        "THEN 'Critical' WHEN " + days + " <= 30 THEN 'Soon' ELSE 'OK' END AS expiry_status, " + ", ".join(cols[18:])
    meaning = dict(INV_MEANING, item_status="Out of Stock (total_qty 0) / Reorder (total_qty <= reorder_point) / OK",
                   active="Active / Discontinued")
    db.view("inventory_7eleven", f"{F711}, sheet Inventory",
            "7-Eleven store SE7-STORE-001 (San Juan Corner): one row per product, 1,555 products",
            [(c, meaning[c]) for c in view_cols], f"SELECT {sel} FROM _inventory_7eleven_base")


def inventory_mightymart(db: DB, wb):
    rows = list(wb["Inventory"].iter_rows(values_only=True))
    head = [snake(h) for h in rows[0]]
    rename = {"unit_price_php": "unit_price", "unit_cost_php": "unit_cost", "stock_value_php": "stock_value",
              "units_per_day": "units_per_day", "gross_margin_pct": "gross_margin_pct", "active": "active",
              "profit_per_unit": "profit_per_unit", "shared_with_7_eleven": "shared_with_7_eleven"}
    cols = [rename.get(h, h) for h in head] + ["retail_value"]
    out = []
    for r in rows[1:]:
        if not r[0]:
            continue
        v = [num(x) if i not in (2,) else str(x) for i, x in enumerate(r)]
        d = dict(zip(cols, v))
        for k in ("last_delivery", "expiry_date", "last_updated"):
            d[k] = str(d[k]) if d[k] is not None else None
        out.append([d[c] for c in cols[:-1]] + [r2(d["total_qty"] * d["unit_price"])])
    assert all(c in INV_MEANING for c in cols), [c for c in cols if c not in INV_MEANING]
    types = {c: ("REAL" if c in ("unit_price", "unit_cost", "gross_margin_pct", "stock_value", "units_per_day",
                                 "days_of_cover", "profit_per_unit", "retail_value") else
                 "INTEGER" if c in ("shelf_qty", "stockroom_qty", "total_qty", "reorder_point", "reorder_qty",
                                    "units_sold_30d", "shelf_cap") else "TEXT") for c in cols}
    meaning = dict(INV_MEANING, item_status="Active / Discontinued / Reorder", active="Yes / No")
    db.table("inventory_mightymart", f"{FMM}, sheet Inventory",
             "Mighty Mart store MM-STORE-001 (rival of 7-Eleven): one row per product, 1,395 products",
             [(c, types[c], meaning[c]) for c in cols], out)


def suppliers(db: DB, wb, name, source, store):
    rows = list(wb["Suppliers"].iter_rows(values_only=True))
    cols = ["supplier_id", "name", "contact_person", "phone", "email", "payment_terms_days", "lead_time_days",
            "delivery_cycle", "rating", "min_order"]
    mean = ["supplier code", "supplier name", "contact person", "phone", "email", "payment terms, days",
            "lead time, days", "delivery cycle", "rating 1-5", "minimum order, PHP"]
    db.table(name, source, f"{store} suppliers", [(c, "TEXT" if i < 5 or i == 7 else "REAL", m)
                                                  for i, (c, m) in enumerate(zip(cols, mean))],
             [[num(x) if i >= 5 and i != 7 else x for i, x in enumerate(r[:10])] for r in rows[1:] if r[0]])


def sheets_7eleven(db: DB, wb):
    inv = {r[0]: r for r in db.con.execute("SELECT sku, total_qty, reorder_point, reorder_qty, unit_cost, "
                                           "days_of_cover FROM _inventory_7eleven_base")}
    sup = {r[0]: r[1] for r in list(wb["Suppliers"].iter_rows(values_only=True))[1:] if r[0]}
    # Deliveries: E = VLOOKUP(supplier), H = F*G
    rows = list(wb["Deliveries"].iter_rows(values_only=True))
    out = [[r[0], r[1], r[2], r[3], sup.get(r[3]), num(r[5]), num(r[6]), r2(num(r[5]) * num(r[6])), str(r[8]),
            str(r[9]), None if r[10] is None else str(r[10]), r[11], r[12]] for r in rows[1:] if r[0]]
    db.table("deliveries_7eleven", f"{F711}, sheet Deliveries", "7-Eleven purchase orders / deliveries (180)",
             [("po_number", "TEXT", "PO number"), ("sku", "TEXT", "stock code"), ("product_name", "TEXT", "product"),
              ("supplier_id", "TEXT", "supplier code"), ("supplier_name", "TEXT", "supplier"),
              ("qty_ordered", "INTEGER", "units ordered"), ("unit_cost", "REAL", "cost per unit, PHP"),
              ("total_cost", "REAL", "qty_ordered x unit_cost, PHP"), ("order_date", "TEXT", "order date"),
              ("expected_delivery", "TEXT", "expected delivery date"), ("actual_delivery", "TEXT", "actual delivery date"),
              ("status", "TEXT", "Received / In Transit / Pending ..."), ("invoice_no", "TEXT", "invoice number")], out)
    # Reorder Report: E..J from Inventory, I = G*H, K = IF(E=0,"Out of Stock","Reorder")
    rows = list(wb["Reorder Report"].iter_rows(values_only=True))
    out = []
    for r in rows[1:]:
        if not r[0]:
            continue
        _, total, point, qty, cost, cover = inv[r[0]]
        out.append([r[0], r[1], r[2], r[3], total, point, qty, cost, r2(qty * cost), cover,
                    "Out of Stock" if total == 0 else "Reorder", num(r[11])])
    db.table("reorder_7eleven", f"{F711}, sheet Reorder Report", "7-Eleven items at or below their reorder point (28)",
             [("sku", "TEXT", "stock code"), ("product_name", "TEXT", "product"), ("category", "TEXT", "category"),
              ("supplier_name", "TEXT", "supplier"), ("total_qty", "INTEGER", "units in stock"),
              ("reorder_point", "INTEGER", "reorder point"), ("suggested_order_qty", "INTEGER", "units to order"),
              ("unit_cost", "REAL", "cost per unit, PHP"),
              ("est_order_cost", "REAL", "suggested_order_qty x unit_cost, PHP (sum = total reorder cost)"),
              ("days_of_cover", "REAL", "days of cover"), ("status", "TEXT", "Out of Stock / Reorder"),
              ("supplier_lead_time_days", "INTEGER", "supplier lead time, days")], out)
    # Cycle Count: title rows 1-2, header row 3; E = VLOOKUP(total qty), F empty, G/H empty while F is empty
    rows = list(wb["Cycle Count"].iter_rows(min_row=4, values_only=True))
    out = [[r[0], r[1], r[2], r[3], inv[r[0]][1], num(r[5]), None, None, r[8]] for r in rows if r[0]]
    db.table("cycle_count_7eleven", f"{F711}, sheet Cycle Count (count date 2026-12-04, counted by: blank)",
             "7-Eleven daily cycle count sheet, 40 sampled products (counts not filled in yet)",
             [("sku", "TEXT", "stock code"), ("product_name", "TEXT", "product"), ("location", "TEXT", "shelf location"),
              ("bin", "TEXT", "bin"), ("system_qty", "INTEGER", "units in stock per the system"),
              ("counted_qty", "INTEGER", "units counted (empty: not counted yet)"),
              ("variance", "INTEGER", "counted - system (empty until counted)"),
              ("variance_value", "REAL", "variance x unit cost, PHP (empty until counted)"), ("notes", "TEXT", "notes")], out)
    # Sales Analysis, table 3: daily trend (rows 46-75), C = B * 38.5
    ws = wb["Sales Analysis"]
    out = [[str(ws.cell(i, 1).value), num(ws.cell(i, 2).value), r2(num(ws.cell(i, 2).value) * 38.5)]
           for i in range(46, ws.max_row + 1) if ws.cell(i, 1).value]
    db.table("daily_sales_7eleven", f"{F711}, sheet Sales Analysis (3rd table)",
             "7-Eleven units sold per day, last 30 days (simulated; revenue = units x 38.5)",
             [("date", "TEXT", "date"), ("units_sold", "INTEGER", "units sold that day"),
              ("revenue", "REAL", "units_sold x 38.5, PHP")], out)
    # Field Guide: header on row 3
    rows = list(wb["Field Guide"].iter_rows(min_row=4, values_only=True))
    db.table("field_guide_7eleven", f"{F711}, sheet Field Guide", "7-Eleven data dictionary: meaning of each Inventory column",
             [("col", "TEXT", "Excel column"), ("field", "TEXT", "column name in the workbook"), ("type", "TEXT", "type"),
              ("description", "TEXT", "meaning")], [list(r[:4]) for r in rows if r[1]])


def summary_views(db: DB):
    db.view("categories_7eleven", f"{F711}, sheet Categories", "7-Eleven per-category totals (computed from inventory_7eleven)",
            [("category", "category"), ("sku_count", "products"), ("total_units", "units in stock"),
             ("total_stock_value", "stock value at cost, PHP"), ("avg_price", "average unit price, PHP"),
             ("avg_margin_pct", "average gross margin, percent"), ("units_sold_30d", "units sold, 30 days"),
             ("revenue_30d", "units_sold_30d x avg_price, PHP"), ("out_of_stock_skus", "products out of stock"),
             ("reorder_skus", "products at reorder point"), ("expiring_30d_skus", "products expiring in 30 days or less")],
            "SELECT category, COUNT(*) AS sku_count, SUM(total_qty) AS total_units, ROUND(SUM(stock_value),2) AS "
            "total_stock_value, ROUND(AVG(unit_price),2) AS avg_price, ROUND(AVG(gross_margin_pct),2) AS avg_margin_pct, "
            "SUM(units_sold_30d) AS units_sold_30d, ROUND(SUM(units_sold_30d)*AVG(unit_price),2) AS revenue_30d, "
            "SUM(item_status='Out of Stock') AS out_of_stock_skus, SUM(item_status='Reorder') AS reorder_skus, "
            "SUM(days_to_expiry<=30) AS expiring_30d_skus FROM inventory_7eleven GROUP BY category ORDER BY category")
    db.view("categories_mightymart", f"{FMM}, sheet Categories", "Mighty Mart per-category totals (computed from inventory_mightymart)",
            [("category", "category"), ("sku_count", "products"), ("total_units", "units in stock"),
             ("total_stock_value", "stock value at cost, PHP"), ("avg_price", "average unit price, PHP"),
             ("avg_margin_pct", "average gross margin, percent"), ("units_sold_30d", "units sold, 30 days"),
             ("shared_skus", "products also sold at 7-Eleven"), ("exclusive_skus", "products only at Mighty Mart"),
             ("reorder_skus", "products with item_status Reorder")],
            "SELECT category, COUNT(*) AS sku_count, SUM(total_qty) AS total_units, ROUND(SUM(stock_value),2) AS "
            "total_stock_value, ROUND(AVG(unit_price),2) AS avg_price, ROUND(AVG(gross_margin_pct),1) AS avg_margin_pct, "
            "SUM(units_sold_30d) AS units_sold_30d, SUM(shared_with_7_eleven='Yes') AS shared_skus, "
            "SUM(shared_with_7_eleven='No') AS exclusive_skus, SUM(item_status='Reorder') AS reorder_skus "
            "FROM inventory_mightymart GROUP BY category ORDER BY category")
    db.view("sales_by_category_7eleven", f"{F711}, sheet Sales Analysis (1st table)",
            "7-Eleven 30-day sales per category (simulated; revenue = units sold x average price)",
            [("category", "category"), ("units_sold_30d", "units sold, 30 days"), ("avg_price", "average unit price, PHP"),
             ("revenue", "units_sold_30d x avg_price, PHP"), ("pct_of_total_revenue", "percent of all categories' revenue")],
            "SELECT category, u AS units_sold_30d, ROUND(p,2) AS avg_price, ROUND(u*p,2) AS revenue, "
            "ROUND(100.0*u*p/SUM(u*p) OVER (),2) AS pct_of_total_revenue FROM (SELECT category, SUM(units_sold_30d) AS u, "
            "AVG(unit_price) AS p FROM inventory_7eleven GROUP BY category) ORDER BY category")
    db.view("top20_skus_7eleven", f"{F711}, sheet Sales Analysis (2nd table)", "7-Eleven top 20 products by units sold, 30 days",
            [("rank", "1 = most sold"), ("sku", "stock code"), ("product_name", "product"), ("category", "category"),
             ("units_sold_30d", "units sold, 30 days"), ("revenue", "units_sold_30d x unit_price, PHP")],
            "SELECT * FROM (SELECT ROW_NUMBER() OVER (ORDER BY units_sold_30d DESC, rowid) AS rank, sku, product_name, "
            "category, units_sold_30d, ROUND(units_sold_30d*unit_price,2) AS revenue FROM _inventory_7eleven_base) "
            "WHERE rank <= 20")
    kpi = lambda store, rows: " UNION ALL ".join(f"SELECT '{store}' AS store, '{k}' AS kpi, ({q}) AS value"  # noqa: E731
                                                 for k, q in rows)
    i7, im = "FROM inventory_7eleven", "FROM inventory_mightymart"
    db.view("dashboard", f"{F711} and {FMM}, sheets Dashboard", "Each store's dashboard figures (computed with the workbooks' formulas)",
            [("store", "7-Eleven or Mighty Mart"), ("kpi", "figure"), ("value", "value")],
            kpi("7-Eleven", [("Total SKUs", f"SELECT COUNT(*) {i7}"), ("Active SKUs", f"SELECT SUM(active='Active') {i7}"),
                             ("Total Units on Hand", f"SELECT SUM(total_qty) {i7}"),
                             ("Total Stock Value (PHP)", f"SELECT ROUND(SUM(stock_value),2) {i7}"),
                             ("Total Retail Value (PHP)", f"SELECT ROUND(SUM(retail_value),2) {i7}"),
                             ("Units Sold (30d)", f"SELECT SUM(units_sold_30d) {i7}"),
                             ("Revenue (30d, PHP)", f"SELECT ROUND(SUM(units_sold_30d*unit_price),2) {i7}"),
                             ("Out-of-Stock SKUs", f"SELECT SUM(item_status='Out of Stock') {i7}"),
                             ("SKUs at Reorder Point", f"SELECT SUM(item_status='Reorder') {i7}"),
                             ("Expired SKUs", f"SELECT SUM(expiry_status='Expired') {i7}"),
                             ("SKUs Expiring <=7d", f"SELECT SUM(expiry_status='Critical') {i7}"),
                             ("SKUs Expiring <=30d", f"SELECT SUM(expiry_status='Soon') {i7}"),
                             ("Avg Gross Margin %", f"SELECT ROUND(AVG(gross_margin_pct),2) {i7}"),
                             ("Low-Stock Value at Risk (PHP)", f"SELECT ROUND(SUM(CASE WHEN item_status='Reorder' THEN stock_value END),2) {i7}")])
            + " UNION ALL " +
            kpi("Mighty Mart", [("Total SKUs", f"SELECT COUNT(*) {im}"), ("Active SKUs", f"SELECT SUM(item_status='Active') {im}"),
                                ("Total Units on Hand", f"SELECT SUM(total_qty) {im}"),
                                ("Total Stock Value (PHP)", f"SELECT ROUND(SUM(stock_value),2) {im}"),
                                ("Total Retail Value (PHP)", f"SELECT ROUND(SUM(retail_value),2) {im}"),
                                ("Reorder SKUs", f"SELECT SUM(item_status='Reorder') {im}"),
                                ("Out-of-Stock SKUs", f"SELECT SUM(item_status='Out of Stock') {im}"),
                                ("Shared SKUs with 7-Eleven", f"SELECT SUM(shared_with_7_eleven='Yes') {im}"),
                                ("Exclusive SKUs", f"SELECT SUM(shared_with_7_eleven='No') {im}")]))


def store_info(db: DB, w711, wmm):
    out = []
    for store, wb, src in (("7-Eleven", w711, F711), ("Mighty Mart", wmm, FMM)):
        for r in wb["Store Info"].iter_rows(values_only=True):
            v = [x for x in r if x is not None]
            if not v:
                continue
            out.append([store, "Note" if len(v) == 1 else str(v[0]), str(v[-1] if len(v) > 1 else v[0])])
    db.table("store_info", f"{F711} and {FMM}, sheets Store Info", "Each store's profile: label and value",
             [("store", "TEXT", "7-Eleven or Mighty Mart"), ("label", "TEXT", "e.g. Store Manager, Address, Store Code"),
              ("value", "TEXT", "value")], out)


# --- branch directory ------------------------------------------------------------------------------------------

def directory(db: DB, path: Path):
    d = docx.Document(path)
    t0 = d.tables[0]
    db.table("island_summary", f"{FDIR}, Summary by Island Group table",
             "Branch directory's own summary per island group (TOTAL row included)",
             [("island", "TEXT", "Luzon / Visayas / Mindanao / TOTAL"), ("branches", "INTEGER", "branches"),
              ("stores_24_7", "INTEGER", "24/7 stores"), ("avg_staff_per_store", "REAL", "average staff per store")],
             [[c.text.strip() if i == 0 else num(c.text) for i, c in enumerate(row.cells)] for row in t0.rows[1:]])
    quick = {int(row.cells[0].text): [c.text.strip() for c in row.cells] for row in d.tables[1].rows[1:]}
    lines = [p.text.strip() for p in d.paragraphs if p.text.strip()]
    starts = [i for i, s in enumerate(lines) if re.match(r"^\d{3} · ", s)]
    out = []
    for k, i in enumerate(starts):
        block = lines[i:(starts[k + 1] if k + 1 < len(starts) else i + 9)]
        m = re.match(r"^(\d{3}) · (.+?)\s+\[(\w+-\d+)\]$", block[0])
        f = {s.split(":", 1)[0]: s.split(":", 1)[1].strip() for s in block[1:] if ":" in s}
        n, full, code = int(m[1]), m[2], m[3]
        q = quick[n]
        assert q[2] == code, (n, q, code)
        region, island = [x.strip() for x in f["Region / Island"].split("/")]
        cm = re.match(r"(.+?) \((.+)\)$", q[3])
        c = dict(re.findall(r"(Landline|Mobile|Fax) (.+?)(?: · |$)", f["Contacts"]))
        em = re.match(r"Primary (\S+) · Ops alias (\S+)", f["Email"])
        mg = re.match(r"(.+?) — (.+?), (\d+) yrs? retail experience · (.+)$", f["Branch Manager"])
        sp = re.match(r"(\w[\w -]*?) \((\d+) sqm\) · Hours (.+?) · Staff (\d+) · POS lanes (\d+) · Eat-in seats (\d+)",
                      f["Store Profile"])
        op = re.match(r"(\d{4}-\d\d-\d\d) · Classification (.+?) · Coordinates ([\d.\-]+), ([\d.\-]+)", f["Opened"])
        lg = re.match(r"Distribution center: (.+?) · Delivery route (.+)$", f["Logistics"])
        assert all([cm, em, mg, sp, op, lg]), block
        assert mg[1] == q[4], (n, mg[1], q[4])
        out.append([n, q[1], full, code, cm[1], region, island, f["Address"], c.get("Landline"), c.get("Mobile"),
                    c.get("Fax"), em[1], em[2], mg[1], mg[2], int(mg[3]), mg[4], sp[1], int(sp[2]), sp[3], int(sp[4]),
                    int(sp[5]), int(sp[6]), op[1], op[2], float(op[3]), float(op[4]), lg[1], lg[2]])
    assert len(out) == 88 == len(quick)
    db.table("branches", f"{FDIR}, Quick Reference table + 88 branch profiles",
             "The 88 branches of the 7-Eleven branch directory, one row each (fictional)",
             [("number", "INTEGER", "branch number 1-88 (profile 007 = 7)"), ("name", "TEXT", "short name, e.g. San Juan Corner"),
              ("full_name", "TEXT", "e.g. 7-Eleven San Juan Corner"), ("store_code", "TEXT", "e.g. PHB-5524"),
              ("city", "TEXT", "city"), ("region", "TEXT", "region"), ("island", "TEXT", "Luzon / Visayas / Mindanao"),
              ("address", "TEXT", "address"), ("landline", "TEXT", "landline"), ("mobile", "TEXT", "mobile"),
              ("fax", "TEXT", "fax"), ("email", "TEXT", "primary email"), ("ops_email", "TEXT", "ops alias email"),
              ("manager", "TEXT", "branch manager"), ("manager_degree", "TEXT", "manager's degree"),
              ("manager_years", "INTEGER", "manager's years of retail experience"),
              ("manager_program", "TEXT", "manager's leadership program level"),
              ("store_type", "TEXT", "e.g. Flagship, Standard"), ("sqm", "INTEGER", "floor area, square meters"),
              ("hours", "TEXT", "opening hours, e.g. 24/7"), ("staff", "INTEGER", "number of staff"),
              ("pos_lanes", "INTEGER", "POS lanes"), ("eat_in_seats", "INTEGER", "eat-in seats"),
              ("opened", "TEXT", "date opened (YYYY-MM-DD)"), ("classification", "TEXT", "classification"),
              ("latitude", "REAL", "latitude"), ("longitude", "REAL", "longitude"),
              ("distribution_center", "TEXT", "distribution center"), ("delivery_route", "TEXT", "delivery route")], out)


# --- curriculum, flowchart, org chart ------------------------------------------------------------------------------

def pdf_text(path: Path) -> str:
    doc = fitz.open(path)
    return "\n\n".join(f"[page {i}]\n{p.get_text().strip()}" for i, p in enumerate(doc, 1))


def curriculum(db: DB, text: str):
    lines = [s.strip() for s in text.splitlines() if s.strip()]
    code = re.compile(r"^(AI|CS|MT|DS|CAP|GE|PE|NT) \d{3}$")
    years = {"FIRST": 1, "SECOND": 2, "THIRD": 3, "FOURTH": 4}
    courses, sem, i = [], None, 0
    desc_at = next(k for k, s in enumerate(lines) if s.startswith("Appendix A"))
    while i < desc_at:
        s = lines[i]
        m = re.match(r"^(FIRST|SECOND|THIRD|FOURTH) YEAR - (FIRST|SECOND) SEMESTER", s)
        if m:
            sem = (years[m[1]], years[m[2]])
        elif sem and code.match(s):
            j, title = i + 1, []
            while not re.fullmatch(r"\d+", lines[j]):
                title.append(lines[j]); j += 1
            units, j, pre = int(lines[j]), j + 1, []
            while not (code.match(lines[j]) and len(pre) >= 1) and not lines[j].startswith("Semester Total"):
                pre.append(lines[j]); j += 1
            courses.append([s, " ".join(title), units, sem[0], sem[1], s.split()[0], ", ".join(pre)])
            i = j
            continue
        i += 1
    desc = {}
    i = desc_at
    while i < len(lines):
        if code.match(lines[i]) and i + 2 < len(lines) and re.fullmatch(r"\d+", lines[i + 1]):
            desc[lines[i]] = lines[i + 2]
            i += 3
            continue
        i += 1
    for c in courses:
        c.append(desc.get(c[0]))
    assert len(courses) == 51 and sum(c[2] for c in courses) == 152, (len(courses), sum(c[2] for c in courses))
    db.table("courses", f"{FCUR} (course tables and Appendix A) + {FFLOW}",
             "BS Applied Intelligence curriculum: the 51 courses (fictional University of Applied Intelligence)",
             [("code", "TEXT", "course code, e.g. AI 305"), ("title", "TEXT", "course title"), ("units", "INTEGER", "units"),
              ("year", "INTEGER", "year level 1-4"), ("semester", "INTEGER", "semester 1-2"),
              ("category", "TEXT", "AI / CS / MT / DS / CAP / GE / PE / NT"),
              ("prerequisites", "TEXT", "prerequisites as written (course codes or e.g. Senior standing)"),
              ("description", "TEXT", "course description (major, DS and CAP courses only)")], courses)
    pre = [[c[0], p] for c in courses for p in re.findall(r"\b(?:AI|CS|MT|DS|CAP|GE|PE|NT) \d{3}\b", c[6])]
    db.table("prerequisites", FCUR, "Direct prerequisites: course requires another course (follow the chain for all)",
             [("course", "TEXT", "course code"), ("requires", "TEXT", "course that must be taken before it")], pre)
    k = lines.index("Summary of Units by Course Category") + 6
    summ = []
    while lines[k] != "TOTAL":
        summ.append([lines[k], lines[k + 1], int(lines[k + 2]), int(lines[k + 3]), float(lines[k + 4])]); k += 5
    db.table("unit_summary", f"{FCUR}, Summary of Units by Course Category",
             "Units per course category (total 51 courses, 152 units)",
             [("category", "TEXT", "category name"), ("prefix", "TEXT", "code prefix"), ("courses", "INTEGER", "courses"),
              ("units", "INTEGER", "units"), ("pct_of_program", "REAL", "percent of the 152 units")], summ)
    info = [["University", "University of Applied Intelligence (fictional)"],
            ["College (as named in the curriculum)", "College of Computing and Intelligent Systems"]]
    k = lines.index("Degree Awarded")
    for label in ("Degree Awarded", "Normal Duration", "Total Units", "Total Courses", "Capstone", "Internship", "Effective AY"):
        k = lines.index(label, k)
        info.append([label, lines[k + 1]])
    db.table("program_info", f"{FCUR}, page 1", "BS Applied Intelligence program facts",
             [("label", "TEXT", "label"), ("value", "TEXT", "value")], info)


ORG = [  # (role, name, credentials, unit, reports_to), checked against the PDF text in org_chart()
    ("Chancellor", "Dr. Amara V. Reyes", "Ph.D. Computer Science (MIT); M.P.A. Public Administration (UP)", "University", None),
    ("Vice Chancellor for Academic Affairs", "Dr. Helena M. Cruz", "Ph.D. Learning Sciences (Stanford)", "University", "Chancellor"),
    ("Vice Chancellor for Research & Innovation", "Dr. Kenji T. Alvarez", "Ph.D. Robotics (ETH Zurich)", "University", "Chancellor"),
    ("Vice Chancellor for Administration", "Ms. Priya S. Domingo", "M.B.A. (INSEAD), CPA", "University", "Chancellor"),
    ("Vice Chancellor for Student Affairs", "Dr. Miguel A. Santos", "Ed.D. Higher Ed Mgmt (UCLA)", "University", "Chancellor"),
    ("Dean, School of Computing & AI", "Dr. Lorraine P. Bautista", "Ph.D. Machine Learning (CMU)", "School of Computing & AI", "Vice Chancellor for Academic Affairs"),
    ("Dean, School of Engineering", "Dr. Omar N. Villanueva", "Ph.D. Electrical Eng. (Tokyo)", "School of Engineering", "Vice Chancellor for Academic Affairs"),
    ("Dean, School of Data & Decision Sci", "Dr. Sofia R. Lim", "Ph.D. Statistics (Oxford)", "School of Data & Decision Sci", "Vice Chancellor for Academic Affairs"),
    ("Dean, School of Human & Social AI", "Dr. Carlos E. Mendoza", "Ph.D. Cognitive Sci. (Berkeley)", "School of Human & Social AI", "Vice Chancellor for Academic Affairs"),
    ("Dept. Chair, AI Systems", "Dr. Noah F. Garcia", "Ph.D. CS (CMU)", "School of Computing & AI", "Dean, School of Computing & AI"),
    ("Dept. Chair, Machine Learning", "Dr. Ingrid K. Tan", "Ph.D. Statistics (Wharton/UP)", "School of Computing & AI", "Dean, School of Computing & AI"),
    ("Dept. Chair, Robotics & Vision", "Dr. Yusuf B. Ramos", "Ph.D. Robotics (Georgia Tech)", "School of Computing & AI", "Dean, School of Computing & AI"),
    ("Dept. Chair, NLP & Speech", "Dr. Wafa H. Delgado", "Ph.D. Comp. Linguistics (Edinburgh)", "School of Computing & AI", "Dean, School of Computing & AI"),
    ("Dept. Chair, Intelligent Systems", "Dr. Diego L. Navarro", "Ph.D. EE (TU Delft)", "School of Engineering", "Dean, School of Engineering"),
    ("Dept. Chair, Embedded & Edge AI", "Dr. Mei L. Castro", "Ph.D. Computer Eng. (NUS)", "School of Engineering", "Dean, School of Engineering"),
    ("Dept. Chair, Applied Control", "Dr. Ravi P. Herrera", "Ph.D. Control Sys. (Imperial)", "School of Engineering", "Dean, School of Engineering"),
    ("Dept. Chair, Data Analytics", "Dr. Bianca T. Ong", "Ph.D. Data Sci. (NYU)", "School of Data & Decision Sci", "Dean, School of Data & Decision Sci"),
    ("Dept. Chair, Quant. Methods", "Dr. Anders J. Cruz", "Ph.D. Biostatistics (Harvard)", "School of Data & Decision Sci", "Dean, School of Data & Decision Sci"),
    ("Dept. Chair, Operations & Decisions", "Dr. Fatima Z. Roque", "Ph.D. OR (MIT ORC)", "School of Data & Decision Sci", "Dean, School of Data & Decision Sci"),
    ("Dept. Chair, AI & Society", "Dr. Elena G. Torres", "Ph.D. Sociology (LSE)", "School of Human & Social AI", "Dean, School of Human & Social AI"),
    ("Dept. Chair, AI Ethics & Policy", "Dr. Jonathan W. Ito", "Ph.D. Philosophy (Oxford)", "School of Human & Social AI", "Dean, School of Human & Social AI"),
    ("Dept. Chair, Learning & Cognition", "Dr. Nia D. Aquino", "Ph.D. Psych. (Michigan)", "School of Human & Social AI", "Dean, School of Human & Social AI"),
    ("Director, Research Ethics Board", "Dr. Grace U. Fuentes", "Ph.D. Bioethics (Johns Hopkins)", "University", "Vice Chancellor for Research & Innovation"),
    ("CIO, IT Services", "Mr. Leo M. Park", "M.Sc. Info Sec (CMU)", "University", "Vice Chancellor for Administration"),
]


def org_chart(db: DB, text: str):
    flat = " ".join(text.split())
    for role, name, *_ in ORG:
        assert name in flat, name
    db.table("org_chart", f"{FORG} (chart boxes; who reports to whom from the chart's lines and notes)",
             "University of Applied Intelligence leadership, Chancellor to department chairs (fictional, AY 2027-2028)",
             [("role", "TEXT", "position"), ("name", "TEXT", "person"),
              ("credentials", "TEXT", "degrees (university in brackets; CMU = Carnegie Mellon University)"),
              ("unit", "TEXT", "school or University"), ("reports_to", "TEXT", "role of the person above")], ORG)


# --- names for the same thing, known contradictions ------------------------------------------------------------

ALIASES = [
    ("7-Eleven San Juan Corner", "the 7-Eleven store: branch 007 / store code PHB-5524 in the directory = store SE7-STORE-001 in the 7-Eleven inventory workbook", FDIR),
    ("San Juan Corner", "7-Eleven San Juan Corner (see above)", FDIR),
    ("PHB-5524", "7-Eleven San Juan Corner (directory store code)", FDIR),
    ("SE7-STORE-001", "7-Eleven San Juan Corner (inventory workbook store code; Store Info says Branch 007, PHB-5524)", F711),
    ("branch 007", "7-Eleven San Juan Corner", FDIR),
    ("7-Eleven store / the 7-Eleven workbook", "the 7-Eleven inventory workbook = store SE7-STORE-001 = 7-Eleven San Juan Corner", F711),
    ("Mighty Mart", "store MM-STORE-001, 456 Katipunan Ave, Quezon City; rival of 7-Eleven SE7-STORE-001", FMM),
    ("MM-STORE-001", "Mighty Mart", FMM),
    ("UAI", "University of Applied Intelligence (fictional)", FORG),
    ("School of Computing & AI", "the org chart's name for the school of the BS Applied Intelligence program (the curriculum says College of Computing and Intelligent Systems)", FORG),
    ("College of Computing and Intelligent Systems", "the curriculum's name for it (the org chart says School of Computing & AI)", FCUR),
    ("CMU", "Carnegie Mellon University", FORG),
]

CONFLICTS = [  # (topic, triggers, value, file)
    ("Store manager of 7-Eleven San Juan Corner (branch 007, PHB-5524 = SE7-STORE-001)",
     "san juan corner|phb-5524|se7-store-001|store manager|branch manager|glenn borja|maria santos",
     "Glenn Borja", f"{FDIR} (branch 007 profile and Quick Reference)"),
    ("Store manager of 7-Eleven San Juan Corner (branch 007, PHB-5524 = SE7-STORE-001)",
     "san juan corner|phb-5524|se7-store-001|store manager|branch manager|glenn borja|maria santos",
     "Maria Santos", f"{F711} (Store Info sheet, Store Manager)"),
    ("Name of the university unit of the BS Applied Intelligence program",
     "school of computing|college of computing|computing & ai|computing and ai|intelligent systems|lorraine|bautista",
     "College of Computing and Intelligent Systems", f"{FCUR} (page 1)"),
    ("Name of the university unit of the BS Applied Intelligence program",
     "school of computing|college of computing|computing & ai|computing and ai|intelligent systems|lorraine|bautista",
     "School of Computing & AI", f"{FORG} (Dean, School of Computing & AI)"),
]


def known(db: DB):
    db.table("aliases", "all files", "Different names for the same store, school or organization",
             [("name", "TEXT", "a name used in a file"), ("refers_to", "TEXT", "what it is, with its other names"),
              ("source", "TEXT", "file")], ALIASES)
    db.table("conflicts", "all files (checked by hand)", "Known contradictions: the files give different values",
             [("topic", "TEXT", "what the files disagree on"), ("triggers", "TEXT", "internal: words that show the topic"),
              ("value", "TEXT", "the value one file gives"), ("file", "TEXT", "the file (and where in it)")], CONFLICTS)


# --- text copies and ASR key terms ---------------------------------------------------------------------------------

def docx_text(path: Path) -> str:
    d = docx.Document(path)
    out, body = [], d.element.body
    for el in body.iterchildren():
        tag = el.tag.split("}")[1]
        if tag == "p":
            t = "".join(x.text or "" for x in el.iter() if x.tag.endswith("}t")).strip()
            if t:
                out.append(t)
        elif tag == "tbl":
            for tr in el.iter():
                if tr.tag.endswith("}tr"):
                    cells = ["".join(x.text or "" for x in tc.iter() if x.tag.endswith("}t")).strip()
                             for tc in tr if tc.tag.endswith("}tc")]
                    out.append(" | ".join(cells))
    return "\n".join(out)


def keyterms(db: DB) -> list[str]:
    """ASR key terms (Deepgram, at most 100): store and people names, categories, islands, branch towns."""
    con = db.con
    terms = ["7-Eleven", "Mighty Mart", "San Juan Corner", "branch directory", "directory", "inventory workbook",
             "Glenn Borja", "Maria Santos", "University of Applied Intelligence", "Applied Intelligence",
             "Coca-Cola", "Luzon", "Visayas", "Mindanao", "curriculum", "org chart"]
    terms += [r[0] for r in con.execute("SELECT DISTINCT category FROM inventory_7eleven ORDER BY 1")]
    terms += [re.sub(r"^(Dr|Ms|Mr)\. ", "", r[0]) for r in con.execute("SELECT name FROM org_chart")]
    terms += [r[0] for r in con.execute("SELECT DISTINCT city FROM branches ORDER BY 1")]
    return list(dict.fromkeys(terms))[:100]


def main(src: Path):
    OUT.mkdir(parents=True, exist_ok=True)
    tmp = OUT / "me4.db.new"
    db = DB(tmp)
    w711 = openpyxl.load_workbook(src / F711)
    wmm = openpyxl.load_workbook(src / FMM, data_only=True)
    inventory_7eleven(db, w711)
    inventory_mightymart(db, wmm)
    suppliers(db, w711, "suppliers_7eleven", f"{F711}, sheet Suppliers", "7-Eleven")
    suppliers(db, wmm, "suppliers_mightymart", f"{FMM}, sheet Suppliers", "Mighty Mart")
    sheets_7eleven(db, w711)
    summary_views(db)
    store_info(db, w711, wmm)
    directory(db, src / FDIR)
    texts = {FDIR: docx_text(src / FDIR), FCUR: pdf_text(src / FCUR), FFLOW: pdf_text(src / FFLOW), FORG: pdf_text(src / FORG)}
    curriculum(db, texts[FCUR])
    org_chart(db, texts[FORG])
    known(db)
    terms = keyterms(db)
    db.con.commit()
    db.con.close()
    tmp.replace(OUT / "me4.db")
    (OUT / "text").mkdir(exist_ok=True)
    for name, t in texts.items():
        (OUT / "text" / f"{name}.txt").write_text(t, encoding="utf-8")
    (OUT / "files").mkdir(exist_ok=True)
    for name in (F711, FMM, *TEXT_FILES):
        shutil.copy2(src / name, OUT / "files" / name)
    (OUT / "keyterms.txt").write_text("\n".join(terms) + "\n", encoding="utf-8")
    print(f"wrote {OUT} ({len(terms)} key terms)")


if __name__ == "__main__":
    main(Path(sys.argv[1]))
