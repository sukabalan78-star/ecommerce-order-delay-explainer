import json
from datetime import date
from pathlib import Path
import os

import pandas as pd
import streamlit as st
from dotenv import load_dotenv
from groq import Groq

from core import (BUCKETS, DataError, ExprError, QueryError, add_delay_columns, keyword_spec,
                  load_orders, run_expression, run_query, stats_by, validate_message)

load_dotenv()
MODEL = "openai/gpt-oss-120b"
MAX_ATTEMPTS = 3
PROMPTS = Path(__file__).parent / "prompts"


def prompt(name, **kw):
    text = (PROMPTS / name).read_text(encoding="utf-8")
    for k, v in kw.items():
        text = text.replace("{" + k + "}", str(v))
    return text


def get_key():
    try:
        if "GROQ_API_KEY" in st.secrets:
            return st.secrets["GROQ_API_KEY"]
    except Exception:
        pass
    return os.getenv("GROQ_API_KEY")


def ask(client, text, json_mode=False, temperature=0.4):
    kw = {"response_format": {"type": "json_object"}} if json_mode else {}
    r = client.chat.completions.create(model=MODEL, temperature=temperature,
                                       messages=[{"role": "user", "content": text}], **kw)
    return (r.choices[0].message.content or "").strip()


def make_message(client, row, couriers):
    """Generate, validate, regenerate up to MAX_ATTEMPTS. Returns (message, attempts, problems)."""
    problems = []
    for attempt in range(1, MAX_ATTEMPTS + 1):
        text = prompt("message.txt", status=row.status, delay_days=row.delay_days,
                      note=row.delay_reason if isinstance(row.delay_reason, str) else "not recorded")
        msg = ask(client, text, temperature=0.5)
        problems = validate_message(msg, row.delay_reason if isinstance(row.delay_reason, str) else "", couriers)
        if not problems:
            return msg, attempt, []
    return "", MAX_ATTEMPTS, problems


st.set_page_config(page_title="Order Delay Explainer", layout="wide")
st.title("E-commerce Order Delay Explainer")

key = get_key()
if not key:
    st.warning("GROQ_API_KEY not found. Add it to Streamlit secrets or a .env file. "
               "Delay analytics work without it; AI features are disabled.")
client = Groq(api_key=key) if key else None

up = st.file_uploader("Upload orders CSV", type="csv")
if up is None:
    st.info("Upload orders.csv (see data/orders.csv for a sample).")
    st.stop()
try:
    raw, dropped = load_orders(up)
except DataError as e:
    st.error(str(e))
    st.stop()
if dropped:
    st.warning(f"{dropped} row(s) skipped: invalid order_date or promised_date.")

st.subheader("Data preview")
st.dataframe(raw.head(50), use_container_width=True)

as_of = st.date_input("Treat undelivered orders as of", value=date.today())
df = add_delay_columns(raw, as_of)
delayed = df[df["is_delayed"]]

c1, c2, c3, c4 = st.columns(4)
c1.metric("Orders", len(df))
c2.metric("Delayed", len(delayed))
c3.metric("Delay rate", f"{len(delayed) / len(df) * 100:.1f}%")
c4.metric("Avg delay (days)", f"{delayed['delay_days'].mean():.1f}" if len(delayed) else "0")
st.caption("Status counts: " + ", ".join(f"{k}: {v}" for k, v in df["status"].value_counts().items()))

HELP_TEXT = ("Ask anything the data can answer, e.g. 'orders on 5 Nov 2026', 'average delay per courier', "
             "'which city has the most undelivered orders', 'orders delayed by rain', 'ORD1010', "
             "'how many orders were delivered early in Pune', or 'write a message for ORD1010'.")


def draft_message(order_id):
    rows = df[df["order_id"].str.lower() == order_id.strip().lower()]
    if rows.empty:
        st.warning(f"No order with ID {order_id}.")
        return
    row = next(rows.itertuples())
    if client is None:
        st.warning("Drafting messages needs a GROQ_API_KEY.")
    elif not row.is_delayed:
        st.info(f"{row.order_id} is not delayed (status: {row.status}), so no apology is needed.")
    else:
        msg, _, problems = make_message(client, row, df["courier"].unique().tolist())
        if msg:
            st.success(f"Message for {row.order_id}:")
            st.write(msg)
        else:
            st.error("The message failed the safety check: " + "; ".join(problems))


def show_result(res):
    if res["kind"] == "table":
        if res["value"].empty:
            st.write("No matching rows.")
        else:
            st.dataframe(res["value"], use_container_width=True)
    elif res["kind"] == "scalar":
        st.metric("Answer", res["value"])
    else:
        v = res["value"]
        if v == "HELP":
            st.info(HELP_TEXT)
        elif v.startswith("UNSUPPORTED"):
            st.info(v.split(":", 1)[-1].strip() or "That can't be answered from this data.")
        elif v.startswith("MESSAGE:"):
            draft_message(v.split(":", 1)[1])
        else:
            st.write(v)


def run_search(q):
    cache = st.session_state.setdefault("expr_cache", {})
    key_ = (q, str(as_of))
    expr, res, note = cache.get(key_), None, ""
    if client is not None:
        err = ""
        for _ in range(2):
            try:
                if expr is None:
                    out = json.loads(ask(client, prompt(
                        "pandas_query.txt", question=q, previous_error=err or "none",
                        columns=", ".join(f"{c} ({t})" for c, t in raw.dtypes.astype(str).items()),
                        cities=", ".join(sorted(df["city"].unique())),
                        couriers=", ".join(sorted(df["courier"].unique())),
                        statuses=", ".join(sorted(df["status"].unique())),
                        min_date=df["order_date"].min().date(), max_date=df["order_date"].max().date(),
                        as_of=as_of, year=as_of.year), json_mode=True, temperature=0))
                    expr = str(out["expression"]).strip()
                res = run_expression(df, expr)
                cache[key_] = expr
                break
            except ExprError as e:
                err, expr, res = f"{expr!r} failed: {e}", None, None
            except Exception as e:
                err, expr, res = str(e), None, None
                break
        if res is None:
            note = "The AI could not answer this, so a simpler keyword search was used."
    else:
        note = "No API key: using keyword search (add GROQ_API_KEY to ask anything)."
    if res is not None:
        show_result(res)
        with st.expander("How this was answered"):
            st.caption("The AI only wrote this pandas expression; pandas computed the result on your data.")
            st.code(expr, language="python")
        return
    st.caption(note)
    spec = keyword_spec(df, q)
    try:
        r = run_query(df, spec)
    except QueryError as e:
        st.warning(str(e))
        return
    except Exception:
        st.warning("I couldn't understand that. Try rephrasing.")
        return
    if spec.get("action") == "message":
        draft_message(spec["filters"]["order_id"])
        return
    st.write(r["answer"])
    if r["table"] is not None:
        st.dataframe(r["table"], use_container_width=True)


st.markdown("### Search - ask anything about your orders")
q = st.text_input("Search", key="search_q", label_visibility="collapsed",
                  placeholder="Search anything, e.g. average delay per courier | orders on 5 Nov 2026 | "
                              "ORD1010 | write a message for ORD1010 | help")
if q.strip():
    run_search(q.strip())

st.subheader("Delay dashboard")
cs, ci = stats_by(df, "courier"), stats_by(df, "city")
a, b = st.columns(2)
a.markdown("**By courier**"); a.bar_chart(cs["delay_rate_pct"]); a.dataframe(cs)
b.markdown("**By city**"); b.bar_chart(ci["delay_rate_pct"]); b.dataframe(ci)

with st.expander("Look up orders by date (no AI needed)"):
    fcol = st.selectbox("Date type", ["order_date", "promised_date", "delivered_date"])
    rng = st.date_input("Pick a date or a start and end date", value=(), key="dq")
    if rng:
        start, end = rng[0], (rng[1] if len(rng) == 2 else rng[0])
        res = run_query(df, {"action": "list", "limit": 200,
                             "filters": {"date_field": fcol, "date_from": str(start), "date_to": str(end)}})
        st.write(res["answer"])
        if res["table"] is not None:
            st.dataframe(res["table"], use_container_width=True)

if client is None:
    st.stop()
if delayed.empty:
    st.success("No delayed orders found - nothing to explain.")
    st.stop()

st.subheader("AI summary of couriers and cities")
if st.button("Generate summary"):
    try:
        st.session_state["summary"] = ask(client, prompt("summary.txt", courier_stats=cs.to_csv(),
                                                         city_stats=ci.to_csv()))
    except Exception as e:
        st.error(f"Groq API error: {e}")
if "summary" in st.session_state:
    st.write(st.session_state["summary"])

st.subheader("Delay reason buckets")
if st.button("Classify delay reasons"):
    notes = sorted(delayed["delay_reason"].dropna().astype(str).unique().tolist())
    if not notes:
        st.warning("Delayed orders have no delay_reason notes to classify.")
    else:
        try:
            out = ask(client, prompt("classify.txt", buckets=", ".join(BUCKETS), notes=json.dumps(notes)),
                      json_mode=True, temperature=0)
            items = json.loads(out)["classifications"]
            mapping = {i["note"]: (i["bucket"] if i["bucket"] in BUCKETS else "Other") for i in items}
            st.session_state["buckets"] = mapping
        except (json.JSONDecodeError, KeyError, TypeError):
            st.error("The AI returned invalid JSON. Please try again.")
        except Exception as e:
            st.error(f"Groq API error: {e}")
if "buckets" in st.session_state:
    bucketed = delayed.assign(bucket=delayed["delay_reason"].map(st.session_state["buckets"]).fillna("Unclassified"))
    st.bar_chart(bucketed["bucket"].value_counts())
    st.json(st.session_state["buckets"], expanded=False)

st.subheader("Customer messages")
n = st.slider("Orders to draft (most delayed first)", 1, min(50, len(delayed)), min(10, len(delayed)))
if st.button("Generate messages"):
    targets = delayed.sort_values("delay_days", ascending=False).head(n)
    couriers = df["courier"].unique().tolist()
    results, bar = [], st.progress(0.0)
    try:
        for i, row in enumerate(targets.itertuples(index=False), 1):
            msg, attempts, problems = make_message(client, row, couriers)
            results.append({"order_id": row.order_id, "status": row.status, "delay_days": row.delay_days,
                            "message": msg, "attempts": attempts,
                            "check": "OK" if msg else "REJECTED: " + "; ".join(problems)})
            bar.progress(i / len(targets))
    except Exception as e:
        st.error(f"Groq API error after {len(results)} message(s): {e}")
    st.session_state["messages"] = pd.DataFrame(results)

if "messages" in st.session_state and not st.session_state["messages"].empty:
    m = st.session_state["messages"]
    rejected = (m["message"] == "").sum()
    if rejected:
        st.warning(f"{rejected} message(s) failed the safety check after {MAX_ATTEMPTS} attempts and were left blank.")
    st.dataframe(m, use_container_width=True)
    ok = m[m["message"] != ""][["order_id", "message"]]
    st.download_button("Download messages CSV", ok.to_csv(index=False), "messages.csv", "text/csv")
