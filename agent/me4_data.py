"""FINALv17 K2: the tools for the prepared ME4 documents (data/me4/, made by me4_prepare.py).

    lookup(text)          every exact name in me4.db that matches the words, per table, + known conflicts
    query(sql)            one read-only SELECT, at most 50 rows, 5-second limit, + known conflicts it touches
    read_document(name)   the whole text of one of the 4 text files
    documents_block()     the <documents> part of the P1 system prompt: tables, columns, meanings, text files

    python agent/me4_data.py                      # print the documents block
    python agent/me4_data.py lookup "coca-cola 330 ml"
    python agent/me4_data.py query "SELECT ..."
"""

import difflib
import re
import sqlite3
import sys
import time
from pathlib import Path

ME4_DIR = Path(__file__).resolve().parents[1] / "data" / "me4"
DB = ME4_DIR / "me4.db"
TEXT_DIR = ME4_DIR / "text"
KEYTERMS = ME4_DIR / "keyterms.txt"
MAX_ROWS = 50
TIME_LIMIT = 5.0
LOOKUP_PER_COLUMN = 15
VALUES_SHOWN = 14          # documents block: distinct values listed for a column with this many or fewer
SKIP_LOOKUP = {"barcode", "email", "ops_email", "phone", "landline", "mobile", "fax", "triggers", "notes",
               "description", "address", "value", "refers_to", "prerequisites", "credentials", "manager_degree",
               "manager_program", "last_delivery", "expiry_date", "last_updated", "opened", "order_date",
               "expected_delivery", "actual_delivery", "date", "invoice_no", "po_number", "bin", "shelf_location",
               "location", "file", "source", "topic", "type", "col", "pack_size", "delivery_route"}
SAME = [(r"\bseven[\s-]*eleven\b|\b7[\s-]+eleven\b|\b7-11\b|\b711\b", "7-eleven"), (r"\bcoke\b", "coca-cola")]


def _connect():
    return sqlite3.connect(f"file:{DB}?mode=ro", uri=True)


def ready() -> bool:
    return DB.exists()


def _squash(s: str) -> str:
    return re.sub(r"[^0-9a-z]+", "", str(s).lower())


def _tables(con) -> list[tuple[str, str, str]]:
    return list(con.execute("SELECT name, source, meaning FROM _tables WHERE name NOT LIKE '\\_%' ESCAPE '\\' "
                            "AND name != 'conflicts' ORDER BY rowid"))


def _columns(con, table: str) -> list[tuple[str, str]]:
    return list(con.execute("SELECT col, meaning FROM _columns WHERE tbl=? ORDER BY rowid", (table,)))


# --- known conflicts --------------------------------------------------------------------------------------------

def conflicts_in(text: str) -> str:
    """The known contradictions whose trigger words appear in text, as a note for the LLM ('' if none)."""
    low = text.lower()
    try:
        con = _connect()
        try:
            rows = list(con.execute("SELECT topic, triggers, value, file FROM conflicts ORDER BY rowid"))
        finally:
            con.close()
    except sqlite3.Error:
        return ""
    topics: dict[str, list] = {}
    for topic, triggers, value, file in rows:
        if any(t and t in low for t in triggers.split("|")):
            topics.setdefault(topic, []).append(f"{value} ({file})")
    if not topics:
        return ""
    return "\n\nThe files disagree (known contradiction): " + "; ".join(
        f"{t}: " + " vs ".join(v) for t, v in topics.items()) + ". Say so and give each value with its file."


# --- lookup ---------------------------------------------------------------------------------------------------------

def _words(text: str) -> list[str]:
    low = text.lower()
    for pat, rep in SAME:
        low = re.sub(pat, rep, low)
    return [w for w in (_squash(w) for w in re.split(r"[\s,;/]+", low)) if w and w not in {"the", "a", "an", "of", "at", "in", "and"}]


def lookup(text: str) -> str:
    """K2: every name in me4.db that matches the words (all words in the name; else the closest names)."""
    words = _words(text)
    if not words:
        return "Give the words to look up, e.g. a product, branch, course or person name."
    con = _connect()
    try:
        found, near = [], []
        for table, _, _ in _tables(con):
            for col, _ in _columns(con, table):
                if col in SKIP_LOOKUP:
                    continue
                vals = [v[0] for v in con.execute(f'SELECT DISTINCT "{col}" FROM "{table}" WHERE typeof("{col}")="text"')]
                hits = [v for v in vals if all(w in _squash(v) for w in words)]
                if hits:
                    found.append((table, col, hits))
                elif len(words) > 1:
                    part = [v for v in vals if sum(w in _squash(v) for w in words) >= max(2, len(words) - 1)]
                    if part:
                        near.append((table, col, part))
        if not found and not near:
            want = " ".join(words)
            for table, _, _ in _tables(con):
                for col, _ in _columns(con, table):
                    if col in SKIP_LOOKUP:
                        continue
                    vals = [v[0] for v in con.execute(f'SELECT DISTINCT "{col}" FROM "{table}" WHERE typeof("{col}")="text"')]
                    low = {v.lower(): v for v in vals if len(v) < 80}
                    close = difflib.get_close_matches(text.lower(), list(low), n=3, cutoff=0.6)
                    if close:
                        near.append((table, col, [low[c] for c in close]))
    finally:
        con.close()

    def fmt(items):
        out = []
        for table, col, vals in items:
            shown = ", ".join(f"'{v}'" for v in vals[:LOOKUP_PER_COLUMN])
            more = f" (+{len(vals) - LOOKUP_PER_COLUMN} more; narrow the words)" if len(vals) > LOOKUP_PER_COLUMN else ""
            out.append(f"- {table}.{col}: {shown}{more}")
        return "\n".join(out)

    if found:
        text_out = "Exact names (copy them into query):\n" + fmt(found)
        if any(len(v) > 1 for _, _, v in found):
            text_out += ("\nMore than one name fits: compare the same name in each table; if the question fits "
                         "more than one, say which one you used or give each.")
    elif near:
        text_out = "No name has all the words. Closest names:\n" + fmt(near)
    else:
        return f"No name in the documents matches {text!r}."
    return text_out + conflicts_in(text + " " + text_out)


# --- query ----------------------------------------------------------------------------------------------------------

def _suggestions(con, sql: str) -> str:
    names = {t[0] for t in _tables(con)}
    used = [t for t in re.findall(r'(?:FROM|JOIN)\s+"?(\w+)"?', sql, re.I) if t in names] or sorted(names)
    hints = []
    for col, text in re.findall(r'"?(\w+)"?\s*(?:=|LIKE)\s*\'([^\']*)\'', sql, re.I):
        want = text.strip("%").lower()
        for t in used:
            if col not in [c for c, _ in _columns(con, t)]:
                continue
            vals = [str(v[0]) for v in con.execute(f'SELECT DISTINCT "{col}" FROM "{t}" WHERE "{col}" IS NOT NULL')]
            low = {v.lower(): v for v in vals}
            close = difflib.get_close_matches(want, list(low), n=3, cutoff=0.5)
            close += [k for k in low if want and want in k and k not in close][:3 - len(close)]
            if close:
                hints.append(f"No '{text}' in {t}.{col}. Closest: " + ", ".join(f"'{low[k]}'" for k in close))
    return " ".join(hints)


def query(sql: str) -> str:
    """K2: one read-only SELECT; the column names and at most 50 rows, as text, + the known conflicts it touches."""
    sql = sql.strip().rstrip(";").strip()
    if not re.match(r"(?is)^(select|with)\b", sql) or ";" in sql:
        return "Only one SELECT query is allowed."
    con = _connect()
    start = time.monotonic()
    con.set_progress_handler(lambda: int(time.monotonic() - start > TIME_LIMIT), 10000)
    try:
        cur = con.execute(sql)
        rows = cur.fetchmany(MAX_ROWS + 1)
        cols = [d[0] for d in cur.description or []]
        if not rows:
            hint = _suggestions(con, sql)
            return ("No rows." + (f" {hint}" if hint else " Use lookup to get the exact names.")) + conflicts_in(sql)
        text = " | ".join(cols) + "\n" + "\n".join(" | ".join("" if v is None else str(v) for v in r)
                                                   for r in rows[:MAX_ROWS])
        if len(rows) > MAX_ROWS:
            text += f"\n(only the first {MAX_ROWS} rows; narrow the query or use SUM/COUNT/GROUP BY)"
        return text + conflicts_in(sql + "\n" + text)
    except sqlite3.OperationalError as e:
        if "interrupted" in str(e):
            return f"The query took longer than {TIME_LIMIT:.0f} seconds and was stopped."
        return f"SQL error: {e}. Tables: " + ", ".join(t[0] for t in _tables(con))
    except sqlite3.Error as e:
        return f"SQL error: {e}."
    finally:
        con.close()


# --- read_document --------------------------------------------------------------------------------------------------

def text_files() -> list[Path]:
    return sorted(TEXT_DIR.glob("*.txt"))


def read_document(name: str) -> str:
    files = text_files()
    want = _squash(Path(name).stem if "." in name else name)
    match = [f for f in files if want and (want in _squash(f.name) or _squash(f.name.split(".")[0]) in want)]
    if len(match) != 1:
        names = ", ".join(f.name[:-4] for f in files)
        return (f"No document named {name!r}. Documents: {names}" if not match else
                f"{name!r} fits more than one: " + ", ".join(f.name[:-4] for f in match))
    f = match[0]
    text = f.read_text(encoding="utf-8")
    return f"{f.name[:-4]} (whole text):\n{text}" + conflicts_in(text)


# --- the <documents> block of P1 ------------------------------------------------------------------------------------

def documents_block() -> str:
    if not ready():
        return ""
    con = _connect()
    try:
        out = ["Tables in the database (use query; names exactly as listed):"]
        for table, source, meaning in _tables(con):
            n = con.execute(f'SELECT COUNT(*) FROM "{table}"').fetchone()[0]
            cols = []
            for col, m in _columns(con, table):
                vals = [v[0] for v in con.execute(f'SELECT DISTINCT "{col}" FROM "{table}" WHERE "{col}" IS NOT NULL '
                                                  f'LIMIT {VALUES_SHOWN + 1}')]
                listed = ""
                if 1 < len(vals) <= VALUES_SHOWN and all(isinstance(v, str) and len(v) < 30 for v in vals) \
                        and col not in ("triggers",):
                    listed = " {" + ", ".join(vals) + "}"
                cols.append(f"{col} ({m}){listed}")
            out.append(f"- {table} ({n} rows; {meaning}; from {source}): " + "; ".join(cols))
        out.append("Text documents (use read_document for the whole text):")
        for f in text_files():
            out.append(f"- {f.name[:-4]} (about {len(f.read_text(encoding='utf-8')) // 4:,} tokens)")
        return "\n".join(out)
    finally:
        con.close()


def keyterms() -> list[str]:
    try:
        return [t.strip() for t in KEYTERMS.read_text(encoding="utf-8").splitlines() if t.strip()]
    except OSError:
        return []


if __name__ == "__main__":
    if len(sys.argv) > 2 and sys.argv[1] == "lookup":
        print(lookup(sys.argv[2]))
    elif len(sys.argv) > 2 and sys.argv[1] == "query":
        print(query(sys.argv[2]))
    elif len(sys.argv) > 2 and sys.argv[1] == "read":
        print(read_document(sys.argv[2])[:3000])
    else:
        print(documents_block())
