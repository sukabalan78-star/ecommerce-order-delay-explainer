"""Pure pandas logic + message safety checks (no Streamlit, so it is testable)."""
import ast
import builtins
import re
import numpy as np
import pandas as pd

REQUIRED_COLUMNS = ["order_id", "city", "courier", "order_date", "promised_date", "delivered_date", "delay_reason"]
DATE_COLS = ["order_date", "promised_date", "delivered_date"]
BUCKETS = ["Weather", "Address Issue", "Customer Unavailable", "Courier Capacity",
           "Warehouse Delay", "Transit/Road Issue", "Other"]
DELAYED = ["Delivered late", "Undelivered - overdue"]


class DataError(Exception):
    pass


def load_orders(file):
    """Returns (df, rows_dropped). Raises DataError with a clear message."""
    try:
        df = pd.read_csv(file)
    except pd.errors.EmptyDataError:
        raise DataError("The uploaded file is empty.")
    except Exception as e:
        raise DataError(f"Could not read the file as CSV: {e}")
    if df.empty:
        raise DataError("The file has headers but no rows.")
    df.columns = [str(c).strip().lower() for c in df.columns]
    missing = [c for c in REQUIRED_COLUMNS if c not in df.columns]
    if missing:
        raise DataError(f"Missing required column(s): {', '.join(missing)}. "
                        f"Expected: {', '.join(REQUIRED_COLUMNS)}.")
    df = df[REQUIRED_COLUMNS].copy()
    for c in DATE_COLS:
        df[c] = pd.to_datetime(df[c], errors="coerce")
    for c in ["order_id", "city", "courier"]:
        df[c] = df[c].astype(str).str.strip()
    bad = df["order_date"].isna() | df["promised_date"].isna()
    df = df[~bad].reset_index(drop=True)
    if df.empty:
        raise DataError("No rows have valid order_date and promised_date values.")
    return df, int(bad.sum())


def add_delay_columns(df, as_of):
    df = df.copy()
    end = df["delivered_date"].fillna(pd.Timestamp(as_of))
    df["delay_days"] = (end - df["promised_date"]).dt.days
    delivered = df["delivered_date"].notna()
    d = df["delay_days"]
    df["status"] = np.select(
        [delivered & (d > 0), delivered & (d == 0), delivered & (d < 0), ~delivered & (d > 0)],
        ["Delivered late", "On time", "Delivered early", "Undelivered - overdue"],
        default="Undelivered - not yet due")
    df["is_delayed"] = df["status"].isin(DELAYED)
    return df


def stats_by(df, col):
    out = df.groupby(col).agg(orders=("order_id", "count"), delayed=("is_delayed", "sum"))
    out["delay_rate_pct"] = (out["delayed"] / out["orders"] * 100).round(1)
    out["avg_delay_days"] = df[df["is_delayed"]].groupby(col)["delay_days"].mean().round(1)
    return out.fillna(0).sort_values("delay_rate_pct", ascending=False)


_MONTH = r"(jan(uary)?|feb(ruary)?|mar(ch)?|apr(il)?|may|jun(e)?|jul(y)?|aug(ust)?|sep(t(ember)?)?|oct(ober)?|nov(ember)?|dec(ember)?)"
DATE_PATTERNS = [
    r"\b\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}\b",
    rf"\b\d{{1,2}}(st|nd|rd|th)?\s+{_MONTH}\b",
    rf"\b{_MONTH}\s+\d{{1,2}}(st|nd|rd|th)?\b",
    r"\b\d{1,2}(st|nd|rd|th)\b",
    r"\b(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b",
    r"\b(tomorrow|tonight|next week)\b",
    r"\b(within|in|by)\s+\d+\s+(business\s+)?(day|days|hour|hours)\b",
]
BLAME = [r"\bfault of\b", r"\bblame\b", r"\bdue to the courier\b", r"\bcourier (was|were|failed)\b"]


def validate_message(msg, note, couriers):
    """Returns a list of problems; empty list = safe to show."""
    problems = []
    m = (msg or "").strip()
    low = m.lower()
    if not m:
        return ["empty message"]
    if len(m.split()) > 60:
        problems.append("over 60 words")
    if any(re.search(p, low) for p in DATE_PATTERNS):
        problems.append("contains a date / delivery promise")
    for c in couriers:
        if c and re.search(rf"\b{re.escape(c.lower())}\b", low):
            problems.append("names a courier")
            break
    if any(re.search(p, low) for p in BLAME):
        problems.append("blames a party")
    note = (note or "").strip().lower()
    if len(note) > 8 and note in low:
        problems.append("copies the internal note")
    if not re.search(r"\b(sorry|apolog)", low):
        problems.append("no apology")
    return problems


# ---------- Natural-language questions: LLM -> JSON spec -> pandas ----------
class QueryError(Exception):
    pass


LIST_COLS = ["order_id", "city", "courier", "order_date", "promised_date",
             "delivered_date", "delay_days", "status", "delay_reason"]


def _as_list(v):
    if v is None or v == "":
        return []
    return [str(v)] if isinstance(v, str) else [str(x) for x in v]


def _match(d, df, col, vals, label):
    known = {str(x).lower(): x for x in df[col].dropna().unique()}
    bad = [v for v in vals if v.lower() not in known]
    if bad:
        raise QueryError(f"No {label} named {', '.join(bad)}. Available: {', '.join(map(str, sorted(known.values())))}.")
    return d[d[col].isin([known[v.lower()] for v in vals])]


def run_query(df, spec):
    """Executes a validated spec with pandas. Returns {"answer": str, "table": DataFrame|None}."""
    action = spec.get("action", "list")
    if action == "unsupported":
        return {"answer": spec.get("reason") or "That question can't be answered from this data.", "table": None}
    if action == "help":
        return {"answer": "You can search by date, city, courier, status or order ID, e.g. 'orders on 5 Nov 2026', "
                          "'worst courier in Mumbai', 'undelivered orders in Chennai', 'how many arrived early', "
                          "'orders delayed by rain', 'ORD1010', or 'write a message for ORD1010'.", "table": None}
    if action not in ("list", "count", "summary", "group", "message"):
        raise QueryError("I couldn't map that question to a supported lookup. Try rephrasing.")
    f = spec.get("filters") or {}
    d = df

    field = f.get("date_field") or "order_date"
    if field not in DATE_COLS:
        field = "order_date"
    try:
        dfrom = pd.to_datetime(f["date_from"]) if f.get("date_from") else None
        dto = pd.to_datetime(f["date_to"]) if f.get("date_to") else None
    except (ValueError, TypeError):
        raise QueryError("I couldn't understand the date in your question. Try a format like 5 Nov 2026.")
    if dfrom is not None:
        d = d[d[field] >= dfrom]
    if dto is not None:
        d = d[d[field] <= dto]

    for col in ("city", "courier"):
        vals = _as_list(f.get(col))
        if vals:
            d = _match(d, df, col, vals, col)
    st_vals = _as_list(f.get("status"))
    if st_vals:
        d = _match(d, df, "status", st_vals, "status")
    if f.get("delayed_only") is True:
        d = d[d["is_delayed"]]
    if f.get("min_delay_days") is not None:
        d = d[d["delay_days"] >= int(f["min_delay_days"])]
    if f.get("order_id"):
        d = d[d["order_id"].str.lower() == str(f["order_id"]).strip().lower()]
    if f.get("reason_contains"):
        d = d[d["delay_reason"].fillna("").str.contains(str(f["reason_contains"]), case=False, regex=False)]

    if d.empty:
        return {"answer": "No orders match those filters.", "table": None}

    if action == "message":
        return {"answer": "", "table": None, "rows": d.head(1)}
    if action == "count":
        return {"answer": f"{len(d)} order(s) match.", "table": None}
    if action == "summary":
        dl = d[d["is_delayed"]]
        avg = f"{dl['delay_days'].mean():.1f}" if len(dl) else "0"
        return {"answer": f"{len(d)} order(s); {len(dl)} delayed ({len(dl) / len(d) * 100:.1f}%); "
                          f"average delay of delayed orders: {avg} days.", "table": None}
    if action == "group":
        gb = spec.get("group_by")
        if gb not in ("city", "courier", "status"):
            raise QueryError("I couldn't tell what to group by (city, courier or status).")
        return {"answer": f"Breakdown by {gb} for {len(d)} order(s):", "table": stats_by(d, gb)}
    sort = spec.get("sort")
    if sort == "delay_desc":
        d = d.sort_values("delay_days", ascending=False)
    elif sort == "delay_asc":
        d = d.sort_values("delay_days")
    elif sort == "date_desc":
        d = d.sort_values("order_date", ascending=False)
    try:
        limit = max(1, min(int(spec.get("limit") or 50), 200))
    except (TypeError, ValueError):
        limit = 50
    t = d[LIST_COLS].head(limit).copy()
    for c in DATE_COLS:
        t[c] = t[c].dt.strftime("%Y-%m-%d").fillna("")
    shown = f"showing first {len(t)}" if len(d) > len(t) else "showing all"
    return {"answer": f"{len(d)} order(s) found, {shown}.", "table": t}


def keyword_spec(df, text):
    """No-AI fallback: builds a spec from keywords found in the text."""
    low = text.lower()
    f = {}
    m = re.search(r"\bord\d+\b", low)
    if m:
        f["order_id"] = m.group(0)
    for col in ("city", "courier", "status"):
        hits = [str(v) for v in df[col].dropna().unique() if str(v).lower() in low]
        if hits:
            f[col] = hits
    if "status" not in f:
        if "undelivered" in low or "not delivered" in low:
            f["status"] = [v for v in df["status"].unique() if v.startswith("Undelivered")]
        elif "early" in low:
            f["status"] = ["Delivered early"]
        elif re.search(r"\b(delayed|late|overdue)\b", low):
            f["delayed_only"] = True
    dm = re.search(r"\b\d{4}-\d{2}-\d{2}\b", low) or re.search(
        rf"\b\d{{1,2}}(st|nd|rd|th)?\s+{_MONTH}[a-z]*\.?,?\s+\d{{4}}\b", low)
    if dm:
        try:
            day = str(pd.to_datetime(re.sub(r"(st|nd|rd|th)\b", "", dm.group(0))).date())
            f["date_from"] = f["date_to"] = day
            f["date_field"] = ("promised_date" if re.search(r"promised|due", low)
                               else "delivered_date" if re.search(r"delivered on|arrived", low) else "order_date")
        except (ValueError, TypeError):
            pass
    if not f:
        return {"action": "unsupported", "reason": "I couldn't find anything to look up. Try a city, courier, "
                                                   "order ID, status or a date like 2026-11-05."}
    if re.search(r"how many|count|number of", low):
        action, gb = "count", None
    elif re.search(r"rate|percent|average|avg|summary", low):
        action, gb = "summary", None
    elif re.search(r"worst|compare|which|\bby (courier|city)\b|\bper\b", low):
        action, gb = "group", ("courier" if "courier" in low else "city" if "city" in low else "status")
    else:
        action, gb = "list", None
    return {"action": action, "filters": f, "group_by": gb, "limit": 50}


# ---------- Free-form search: LLM writes ONE pandas expression, code validates and runs it ----------
class ExprError(Exception):
    pass


SAFE_BUILTINS = {n: getattr(builtins, n) for n in
                 ["len", "sum", "min", "max", "round", "sorted", "abs", "str", "int", "float", "bool",
                  "list", "set", "tuple", "any", "all", "range", "zip", "enumerate"]}
BLOCKED_ATTRS = {"eval", "query", "pipe", "format", "format_map", "style", "plot", "hist", "boxplot"}
OK_PREFIXED = {"to_datetime", "to_numeric", "to_frame", "to_timedelta", "to_period"}
PD_OK = {"Timestamp", "Timedelta", "to_datetime", "to_numeric", "DataFrame", "Series", "concat",
         "cut", "isna", "notna", "NaT", "Grouper", "date_range", "Period"}


def check_expression(code):
    """Whitelist check: one expression, only df/pd/safe builtins, no dunder or I/O attributes."""
    code = (code or "").strip()
    if not code:
        raise ExprError("Empty expression.")
    if len(code) > 600:
        raise ExprError("Expression too long.")
    try:
        tree = ast.parse(code, mode="eval")
    except SyntaxError as e:
        raise ExprError(f"Syntax error: {e.msg}")
    local = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Store)}
    local |= {a.arg for a in ast.walk(tree) if isinstance(a, ast.arg)}
    allowed = {"df", "pd"} | set(SAFE_BUILTINS) | local
    for n in ast.walk(tree):
        if isinstance(n, ast.Name) and n.id not in allowed:
            raise ExprError(f"Name '{n.id}' is not allowed.")
        if isinstance(n, ast.Attribute):
            a = n.attr
            if a.startswith("_") or a in BLOCKED_ATTRS or (a.startswith(("to_", "read_")) and a not in OK_PREFIXED):
                raise ExprError(f"Attribute '{a}' is not allowed.")
            if isinstance(n.value, ast.Name) and n.value.id == "pd" and a not in PD_OK:
                raise ExprError(f"pd.{a} is not allowed.")
        if isinstance(n, (ast.NamedExpr, ast.Await, ast.Yield, ast.YieldFrom)):
            raise ExprError("That syntax is not allowed.")
    return tree


def run_expression(df, code):
    """Returns {"kind": "table"|"scalar"|"text", "value": ...}. Raises ExprError."""
    tree = check_expression(code)
    env = {"__builtins__": SAFE_BUILTINS, "df": df.copy(), "pd": pd}
    try:
        out = eval(compile(tree, "<search>", "eval"), env)
    except Exception as e:
        raise ExprError(f"{type(e).__name__}: {e}")
    if isinstance(out, pd.Series):
        out = out.to_frame(out.name if out.name is not None else "value")
    if isinstance(out, (list, tuple, set)):
        out = pd.DataFrame({"value": list(out)})
    if isinstance(out, pd.DataFrame):
        out = out.head(200).copy()
        for c in out.columns:
            if pd.api.types.is_datetime64_any_dtype(out[c]):
                out[c] = out[c].dt.strftime("%Y-%m-%d").fillna("")
        return {"kind": "table", "value": out}
    if isinstance(out, pd.Timestamp):
        return {"kind": "text", "value": str(out.date())}
    if isinstance(out, str):
        return {"kind": "text", "value": out}
    if hasattr(out, "item"):
        out = out.item()
    if isinstance(out, (int, float, bool)):
        return {"kind": "scalar", "value": round(out, 2) if isinstance(out, float) else out}
    raise ExprError("The result type is not supported.")
