"""FINALv17 K1: checks data/me4/me4.db against the numbers of RAG Tests 4 and 5 (computed from the files).

    python agent/me4_check.py          # prints each check; exit code 1 if any is wrong
"""

import sqlite3
import sys
from pathlib import Path

DB = Path(__file__).resolve().parents[1] / "data" / "me4" / "me4.db"

CHECKS = [
    ("Mindanao staff (RAG5 Q3)", "SELECT SUM(staff) FROM branches WHERE island='Mindanao'", 175),
    ("Staff per island (Build 1)", "SELECT group_concat(island||':'||n||':'||s) FROM (SELECT island, COUNT(*) n, SUM(staff) s "
     "FROM branches GROUP BY island ORDER BY island)", "Luzon:48:594,Mindanao:14:175,Visayas:26:322"),
    ("All staff", "SELECT SUM(staff) FROM branches", 1091),
    ("POS lanes", "SELECT SUM(pos_lanes) FROM branches", 295),
    ("Most staff (RAG5 Q4)", "SELECT MAX(staff)||' x '||COUNT(*) FROM branches WHERE staff=(SELECT MAX(staff) FROM branches)", "18 x 6"),
    ("San Juan Corner", "SELECT manager||' '||opened||' '||staff FROM branches WHERE name='San Juan Corner'", "Glenn Borja 2022-08-23 18"),
    ("7-Eleven manager", "SELECT value FROM store_info WHERE store='7-Eleven' AND label='Store Manager'", "Maria Santos"),
    ("Coca-Cola Can 330ml", "SELECT (SELECT unit_price FROM inventory_7eleven WHERE product_name='Coca-Cola Can 330ml')||' '||"
     "(SELECT unit_price FROM inventory_mightymart WHERE product_name='Coca-Cola Can 330ml')", "45.43 43.41"),
    ("Coca-Cola Matcha Can 330ml", "SELECT (SELECT unit_price FROM inventory_7eleven WHERE product_name='Coca-Cola Matcha Can 330ml')||' '||"
     "(SELECT unit_price FROM inventory_mightymart WHERE product_name='Coca-Cola Matcha Can 330ml')", "25.23 27.47"),
    ("Beverages units (RAG5 Q5)", "SELECT (SELECT SUM(total_qty) FROM inventory_7eleven WHERE category='Beverages')||' '||"
     "(SELECT SUM(total_qty) FROM inventory_mightymart WHERE category='Beverages')", "16068 16774"),
    ("Beverages products/value (Build 2)", "SELECT group_concat(sku_count||':'||total_stock_value, ' ') FROM (SELECT * FROM "
     "categories_7eleven WHERE category='Beverages' UNION ALL SELECT category, sku_count, total_units, total_stock_value, "
     "avg_price, avg_margin_pct, units_sold_30d, 0,0,0,0 FROM categories_mightymart WHERE category='Beverages')",
     "295:424543.07 231:465835.83"),
    ("7-Eleven totals", "SELECT SUM(total_qty)||' '||ROUND(SUM(stock_value),2) FROM inventory_7eleven", "77609 2727742.23"),
    ("Mighty Mart totals", "SELECT SUM(total_qty)||' '||ROUND(SUM(stock_value),2) FROM inventory_mightymart", "101345 3681388.25"),
    ("Reorder total (RAG5 Q9)", "SELECT COUNT(*)||' '||ROUND(SUM(est_order_cost),2) FROM reorder_7eleven", "28 80329.56"),
    ("AI 305 (RAG5 Q8)", "SELECT title FROM courses WHERE code='AI 305' AND description LIKE '%retrieval-augmented%'",
     "Large Language Models and Generative AI"),
    ("AI 305 prerequisite chain (Build 3)", "WITH RECURSIVE c(x) AS (SELECT requires FROM prerequisites WHERE course='AI 305' "
     "UNION SELECT requires FROM prerequisites JOIN c ON course=x) SELECT COUNT(*)||' '||SUM(units)||' '||"
     "group_concat(code, ',') FROM (SELECT code, units FROM courses WHERE code IN (SELECT x FROM c) ORDER BY code)",
     "6 18 AI 101,AI 102,AI 202,AI 203,AI 301,MT 111"),
    ("Dean (RAG5 Q7)", "SELECT name||' '||credentials FROM org_chart WHERE role='Dean, School of Computing & AI'",
     "Dr. Lorraine P. Bautista Ph.D. Machine Learning (CMU)"),
    ("Directory branches", "SELECT COUNT(*) FROM branches", 88),
    ("Island summary matches", "SELECT group_concat(branches) FROM island_summary", "48,26,14,88"),
]


def main() -> int:
    con = sqlite3.connect(f"file:{DB}?mode=ro", uri=True)
    bad = 0
    for name, sql, want in CHECKS:
        got = con.execute(sql).fetchone()[0]
        ok = str(got) == str(want)
        bad += not ok
        print(f"{'OK ' if ok else 'BAD'} {name}: {got}" + ("" if ok else f" (expected {want})"))
    print(f"{len(CHECKS) - bad}/{len(CHECKS)} right")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
