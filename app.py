"""Turf Expense Tracker - Streamlit app with automatic GitHub persistence.

Every time a day is saved, the full records CSV is committed to your GitHub
repo, so history survives Streamlit Cloud restarts and is version-controlled.
"""
import base64
import io
from datetime import date, datetime

import pandas as pd
import requests
import streamlit as st

# ----------------------------------------------------------------- config
METHODS = ["Cash", "Bkash", "Bank Transfer"]
COLUMNS = [
    "date", "player", "method", "amount_paid", "share",
    "total_expense", "players_count", "saved_by", "saved_at",
]
LOCAL_PATH = "data/records.csv"

st.set_page_config(page_title="Turf Expense Tracker", page_icon="⚽", layout="wide")


# ------------------------------------------------------------ GitHub layer
def gh_conf():
    """Return GitHub settings from st.secrets, or None for local-file mode."""
    try:
        g = st.secrets["github"]
        return {
            "token": g["token"],
            "repo": g["repo"],  # "username/repo-name"
            "branch": g.get("branch", "main"),
            "path": g.get("path", "data/records.csv"),
        }
    except Exception:
        return None


def _headers(token):
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
    }


def load_records():
    """Fetch the latest records. Returns (DataFrame, sha_or_None)."""
    conf = gh_conf()
    if conf:
        url = f"https://api.github.com/repos/{conf['repo']}/contents/{conf['path']}"
        r = requests.get(url, headers=_headers(conf["token"]),
                         params={"ref": conf["branch"]}, timeout=20)
        if r.status_code == 404:
            return pd.DataFrame(columns=COLUMNS), None
        r.raise_for_status()
        j = r.json()
        text = base64.b64decode(j["content"]).decode("utf-8")
        df = pd.read_csv(io.StringIO(text)) if text.strip() else pd.DataFrame(columns=COLUMNS)
        return df.reindex(columns=COLUMNS), j["sha"]
    # local fallback (for testing on your own PC)
    try:
        return pd.read_csv(LOCAL_PATH).reindex(columns=COLUMNS), None
    except FileNotFoundError:
        return pd.DataFrame(columns=COLUMNS), None


def write_records(df, sha, message):
    """Persist records to GitHub (or local file) and return nothing."""
    csv_text = df.reindex(columns=COLUMNS).to_csv(index=False)
    conf = gh_conf()
    if conf:
        url = f"https://api.github.com/repos/{conf['repo']}/contents/{conf['path']}"
        payload = {
            "message": message,
            "content": base64.b64encode(csv_text.encode("utf-8")).decode("ascii"),
            "branch": conf["branch"],
        }
        if sha:
            payload["sha"] = sha
        r = requests.put(url, headers=_headers(conf["token"]), json=payload, timeout=20)
        r.raise_for_status()
    else:
        import os
        os.makedirs(os.path.dirname(LOCAL_PATH), exist_ok=True)
        with open(LOCAL_PATH, "w", encoding="utf-8", newline="") as f:
            f.write(csv_text)


def mutate_records(mutator, message, retries=2):
    """Load latest -> apply mutator(df) -> commit. Retries on edit conflicts."""
    for attempt in range(retries + 1):
        df, sha = load_records()
        new_df = mutator(df)
        try:
            write_records(new_df, sha, message)
            return new_df
        except requests.HTTPError as e:
            code = e.response.status_code if e.response is not None else None
            if code in (409, 422) and attempt < retries:
                continue  # someone else saved at the same time; reload and retry
            raise


# ----------------------------------------------------------------- helpers
def save_day(day, rows, total, who):
    """Replace all rows of `day` with the new ones."""
    rows = rows.copy()
    rows["player"] = rows["player"].astype(str).str.strip()
    rows = rows[rows["player"] != ""]
    n = len(rows)
    share = round(total / n, 2)
    rows["amount_paid"] = rows["amount_paid"].fillna(share)  # blank = paid own share
    out = pd.DataFrame({
        "date": day.isoformat(),
        "player": rows["player"].values,
        "method": rows["method"].values,
        "amount_paid": rows["amount_paid"].astype(float).values,
        "share": share,
        "total_expense": float(total),
        "players_count": n,
        "saved_by": who,
        "saved_at": datetime.now().strftime("%Y-%m-%d %H:%M"),
    })

    def mut(df):
        df = df[df["date"].astype(str) != day.isoformat()]
        return pd.concat([df, out], ignore_index=True).sort_values(["date", "player"])

    return mutate_records(mut, f"Turf expenses for {day.isoformat()} (by {who})")


def delete_day(day, who):
    def mut(df):
        return df[df["date"].astype(str) != day.isoformat()]
    return mutate_records(mut, f"Delete turf expenses for {day.isoformat()} (by {who})")


def money(x):
    return f"৳{x:,.2f}"


# --------------------------------------------------------------- auth gate
def check_password():
    try:
        expected = st.secrets["app_password"]
    except Exception:
        return True  # no password configured
    if st.session_state.get("auth_ok"):
        return True
    pw = st.text_input("App password", type="password")
    if pw and pw == expected:
        st.session_state["auth_ok"] = True
        st.rerun()
    elif pw:
        st.error("Wrong password")
    return False


# ---------------------------------------------------------------------- UI
st.markdown(
    """
    <style>
    .signature{
        position:fixed; bottom:58px; right:18px; z-index:99999;
        padding:6px 18px; border-radius:999px; font-size:24px; line-height:1.2;
        color:#fff; background:linear-gradient(135deg,#16a34a,#0ea5e9);
        box-shadow:0 4px 14px rgba(0,0,0,.28); pointer-events:none;
    }
    </style>
    <div class="signature">𝓞𝓷𝓲𝓷𝓭𝓸</div>
    """,
    unsafe_allow_html=True,
)

st.title("⚽ Turf Expense Tracker")
st.caption("by 𝓞𝓷𝓲𝓷𝓭𝓸")

if not check_password():
    st.stop()

if gh_conf() is None:
    st.warning("GitHub is not configured - saving to a local file only. "
               "Add a [github] section to secrets to enable auto-commit.")

who = st.sidebar.text_input("Your name (who is saving)", value=st.session_state.get("who", ""))
st.session_state["who"] = who
st.sidebar.markdown("---")
st.sidebar.markdown("### 𝓞𝓷𝓲𝓷𝓭𝓸")
if st.sidebar.button("🔄 Reload from GitHub"):
    st.session_state.pop("records", None)

if "records" not in st.session_state:
    try:
        st.session_state["records"], _ = load_records()
    except Exception as e:
        st.error(f"Could not load records: {e}")
        st.stop()
records = st.session_state["records"]

tab_add, tab_hist, tab_sum = st.tabs(["➕ Add / Edit day", "📅 History", "📊 Summary"])

# ---- Add / Edit
with tab_add:
    c1, c2 = st.columns(2)
    day = c1.date_input("Date", value=date.today())
    existing = records[records["date"].astype(str) == day.isoformat()]

    default_total = float(existing["total_expense"].iloc[0]) if not existing.empty else 0.0
    total = c2.number_input("Total expense for the day (৳)", min_value=0.0,
                            value=default_total, step=100.0)

    quick = []
    if existing.empty:
        known = sorted(records["player"].dropna().astype(str).unique())
        if known:
            quick = st.multiselect("Quick add regular players", known)
        names = quick if quick else [""] * 4
        start = pd.DataFrame({"player": names, "method": ["Cash"] * len(names),
                              "amount_paid": [None] * len(names)})
    else:
        st.info(f"Editing saved record for {day.isoformat()}. Saving will replace it.")
        start = existing[["player", "method", "amount_paid"]].reset_index(drop=True)

    st.caption("Add one row per player. Leave *Amount paid* blank if they paid exactly their equal share.")
    edited = st.data_editor(
        start,
        key=f"editor_{day.isoformat()}_{abs(hash(tuple(quick)))}",
        num_rows="dynamic",
        use_container_width=True,
        column_config={
            "player": st.column_config.TextColumn("Player", required=True),
            "method": st.column_config.SelectboxColumn("Payment method", options=METHODS,
                                                       required=True, default="Cash"),
            "amount_paid": st.column_config.NumberColumn("Amount paid (৳)", min_value=0.0,
                                                         step=10.0),
        },
    )

    valid = edited[edited["player"].fillna("").astype(str).str.strip() != ""].copy()
    valid["method"] = valid["method"].fillna("Cash")
    n = len(valid)
    if n:
        share = total / n
        paid = valid["amount_paid"].fillna(round(share, 2))
        m1, m2, m3, m4 = st.columns(4)
        m1.metric("Players", n)
        m2.metric("Share per player", money(share))
        m3.metric("Collected", money(paid.sum()))
        diff = paid.sum() - total
        m4.metric("Balance (collected − expense)", money(diff))
        by_method = (valid.assign(paid=paid).groupby("method")["paid"].sum()
                     .reindex(METHODS).fillna(0))
        st.write("**Collected by method:** " +
                 " | ".join(f"{k}: {money(v)}" for k, v in by_method.items()))
        lines = [f"⚽ Turf {day.strftime('%d %b %Y')}",
                 f"Total: {money(total)} | Players: {n} | Share: {money(share)}"]
        for (_, r), pd_amt in zip(valid.iterrows(), paid):
            lines.append(f"- {r['player'].strip()}: {money(pd_amt)} ({r['method']})")
        lines.append(f"Balance: {money(diff)}")
        with st.expander("📋 Copy day summary (for WhatsApp)"):
            st.code("\n".join(lines), language=None)
        dup = valid["player"].str.strip().str.lower().duplicated().any()
        if dup:
            st.warning("Duplicate player names found in this day.")

    if st.button("💾 Save day to GitHub", type="primary", disabled=(n == 0 or total <= 0 or not who.strip())):
        try:
            with st.spinner("Saving and committing..."):
                st.session_state["records"] = save_day(day, valid, total, who.strip())
            st.success(f"Saved {day.isoformat()} ✅")
            st.rerun()
        except Exception as e:
            st.error(f"Save failed: {e}")
    if not who.strip():
        st.caption("Enter your name in the sidebar to enable saving.")

# ---- History
with tab_hist:
    if records.empty:
        st.info("No records yet.")
    else:
        df = records.copy()
        df["date"] = pd.to_datetime(df["date"]).dt.date
        f1, f2 = st.columns(2)
        players = sorted(df["player"].dropna().unique())
        pick = f1.multiselect("Filter players", players)
        methods = f2.multiselect("Filter methods", METHODS)
        if pick:
            df = df[df["player"].isin(pick)]
        if methods:
            df = df[df["method"].isin(methods)]
        st.dataframe(df.sort_values("date", ascending=False), use_container_width=True,
                     hide_index=True)
        st.download_button("⬇️ Download CSV", df.to_csv(index=False), "turf_records.csv", "text/csv")

        with st.expander("🗑️ Delete a day"):
            days = sorted(records["date"].astype(str).unique(), reverse=True)
            d = st.selectbox("Day", days)
            if st.button("Delete this day", disabled=not who.strip()):
                try:
                    st.session_state["records"] = delete_day(date.fromisoformat(d), who.strip())
                    st.success("Deleted.")
                    st.rerun()
                except Exception as e:
                    st.error(f"Delete failed: {e}")

# ---- Summary
with tab_sum:
    if records.empty:
        st.info("No records yet.")
    else:
        df = records.copy()
        df["date"] = pd.to_datetime(df["date"])
        df["month"] = df["date"].dt.strftime("%Y-%m")
        months = ["All time"] + sorted(df["month"].unique(), reverse=True)
        sel = st.selectbox("Period", months)
        if sel != "All time":
            df = df[df["month"] == sel]

        days = df.drop_duplicates("date")
        total_exp = days["total_expense"].sum()
        total_paid = df["amount_paid"].sum()
        a, b, c, d = st.columns(4)
        a.metric("Days played", len(days))
        b.metric("Total expense", money(total_exp))
        c.metric("Total collected", money(total_paid))
        d.metric("Net balance", money(total_paid - total_exp))

        st.subheader("By payment method")
        bm = df.groupby("method")["amount_paid"].agg(["sum", "count"]).reindex(METHODS).fillna(0)
        bm.columns = ["Total collected", "Payments"]
        st.dataframe(bm, use_container_width=True)
        st.bar_chart(bm["Total collected"])

        st.subheader("By player (who owes / is owed)")
        bp = df.groupby("player").agg(
            days=("date", "nunique"),
            paid=("amount_paid", "sum"),
            share=("share", "sum"),
        )
        bp["balance"] = bp["paid"] - bp["share"]  # + = overpaid, − = still owes
        st.dataframe(bp.sort_values("balance"), use_container_width=True)
        owes = bp[bp["balance"] < -0.005].sort_values("balance")
        if owes.empty:
            st.success("Everyone is settled up ✅")
        else:
            st.error("Still owe: " + ", ".join(
                f"{name} ({money(-row['balance'])})" for name, row in owes.iterrows()))

        st.subheader("Expense per day")
        st.line_chart(days.set_index("date")["total_expense"])
