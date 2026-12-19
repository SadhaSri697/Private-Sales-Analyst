"""All data work for Private Sales Analyst. Everything runs locally with pandas.
No network calls, no AI service: answers come from simple calculations."""
import io
import zipfile
import numpy as np
import pandas as pd

# (key, label, required, hint)
FIELDS = [
    ("sales", "Sales amount", True, "Revenue for each row (required)"),
    ("date", "Date", False, "Needed for charts over time and month questions"),
    ("product", "Product", False, "Needed for results by product"),
    ("quantity", "Quantity", False, "Units sold"),
    ("total_cost", "Total cost", False, "Cost of the whole row"),
    ("unit_cost", "Unit cost", False, "Cost per unit (also needs Quantity)"),
    ("region", "Region", False, "Needed for results by region"),
]
NUMERIC = ["sales", "quantity", "total_cost", "unit_cost"]
ACTIONS = {  # order matters: applied in this order
    "remove_duplicates": "Remove exact duplicate rows (keeps the first copy)",
    "drop_bad_sales": "Remove rows whose sales amount is missing or not a number",
    "drop_bad_dates": "Remove rows whose date is missing or unrecognized",
    "drop_negative": "Remove rows with a negative sales, quantity or cost value",
}


class UserError(Exception):
    """A problem we can explain to the user in plain words."""


# ---------- loading and mapping ----------
def load_csv(data):
    if not data.strip():
        raise UserError("The file is empty.")
    try:
        try:
            df = pd.read_csv(io.BytesIO(data), dtype=str, encoding="utf-8-sig")
        except UnicodeDecodeError:
            df = pd.read_csv(io.BytesIO(data), dtype=str, encoding="latin-1")
    except Exception:
        raise UserError("This file could not be read as a CSV. Check that it is a comma-separated text file.")
    if df.shape[1] == 0 or df.empty:
        raise UserError("The file has no data rows.")
    df.columns = [str(c).strip() for c in df.columns]
    if df.columns.duplicated().any():
        raise UserError("Some column names appear more than once. Please make the headings unique and try again.")
    # Treat blank / whitespace-only cells as missing (original text is otherwise untouched).
    return df.apply(lambda s: s.str.strip()).replace("", np.nan)


def check_mapping(df, mapping):
    m = {k: v for k, v in mapping.items() if k in [f[0] for f in FIELDS] and v}
    if "sales" not in m:
        raise UserError("Please choose which column holds the sales amount.")
    for v in m.values():
        if v not in df.columns:
            raise UserError(f"The column '{v}' was not found in the file.")
    if len(set(m.values())) < len(m):
        raise UserError("Each column can be used for only one field. Please check your choices.")
    return m


def _num(s):
    return pd.to_numeric(s.str.replace(r"[,$€£₹\s]", "", regex=True), errors="coerce")


def typed(df, m):
    """A converted COPY for calculations. The original df is never modified."""
    t = pd.DataFrame(index=df.index)
    for k, c in m.items():
        if k in NUMERIC:
            t[k] = _num(df[c])
        elif k == "date":
            t[k] = pd.to_datetime(df[c], errors="coerce", format="mixed")
        else:
            t[k] = df[c]
    return t


# ---------- data quality ----------
def _examples(df, mask, col=None, n=3):
    out = []
    for i in df.index[mask][:n]:
        v = df.at[i, col] if col else " | ".join(df.loc[i].fillna("").astype(str))
        out.append({"row": int(i) + 2, "value": "(empty)" if pd.isna(v) or v == "" else str(v)[:80]})
    return out  # "row" = line number in the CSV file (line 1 is the header)


def action_masks(df, m):
    t = typed(df, m)
    nums = [k for k in NUMERIC if k in t]
    masks = {"remove_duplicates": df.duplicated(), "drop_bad_sales": t["sales"].isna()}
    if "date" in t:
        masks["drop_bad_dates"] = t["date"].isna()
    masks["drop_negative"] = (t[nums] < 0).any(axis=1)
    return masks


def apply_actions(df, m, chosen):
    for a in ACTIONS:
        if a in chosen:
            df = df[~action_masks(df, m)[a]] if not (a == "drop_bad_dates" and "date" not in m) else df
    return df


def quality_report(df, m):
    t = typed(df, m)
    issues = []

    def add(title, mask, why, col=None):
        n = int(mask.sum())
        if n:
            issues.append({"title": title, "count": n, "why": why, "examples": _examples(df, mask, col)})

    add("Duplicate rows", df.duplicated(), "Exact copies of an earlier row. They can double-count sales.")
    for k, c in m.items():
        add(f"Missing values in '{c}'", df[c].isna(), "Empty cells. Calculations that need this field skip these rows.", c)
        if k == "date":
            add(f"Unrecognized dates in '{c}'", df[c].notna() & t[k].isna(), "These could not be read as dates, so they are left out of time charts.", c)
        if k in NUMERIC:
            add(f"Non-numeric values in '{c}'", df[c].notna() & t[k].isna(), "This column should hold numbers, but these cells do not.", c)
            add(f"Negative values in '{c}'", t[k] < 0, "May be refunds or typing errors. Check before relying on totals.", c)
            x = t[k].dropna()
            if len(x) >= 8:
                q1, q3 = x.quantile([0.25, 0.75])
                hi = q3 + 3 * (q3 - q1)
                if q3 > q1:
                    add(f"Unusually large values in '{c}'", t[k] > hi, f"Far above the typical range (over {hi:,.2f}). They may be real big orders or typos.", c)
    masks = action_masks(df, m)
    actions = [{"id": a, "label": ACTIONS[a], "count": int(masks[a].sum())} for a in ACTIONS if a in masks and masks[a].sum()]
    return {"rows": len(df), "issues": issues, "actions": actions}


# ---------- metrics ----------
def money(x):
    return None if x is None or pd.isna(x) else round(float(x), 2)


def prepare(df, m):
    t = typed(df, m)
    if "date" in t:
        t["month"] = t["date"].dt.strftime("%Y-%m")
    cost = desc = None
    if "total_cost" in t:
        cost, desc = t["total_cost"], "total cost = the mapped Total cost column"
    elif "unit_cost" in t and "quantity" in t:
        cost, desc = t["unit_cost"] * t["quantity"], "total cost = unit cost × quantity"
    if cost is not None:
        t["profit"] = t["sales"] - cost
        t["sales_ok"] = t["sales"].where(t["profit"].notna())
    return t, desc


def group_table(t, key):
    g = t.dropna(subset=[key]).groupby(key)
    r = pd.DataFrame({"sales": g["sales"].sum()})
    if "profit" in t:
        r["profit"] = g["profit"].sum()
        r["margin"] = r["profit"] / g["sales_ok"].sum().replace(0, np.nan) * 100
    return r


def analyze(df, m):
    t, desc = prepare(df, m)
    s = t["sales"]
    metrics = [{"name": "Total sales", "value": money(s.sum()), "unit": "money",
                "formula": f"Sum of '{m['sales']}' over {int(s.notna().sum())} rows with a valid number."}]
    if "profit" in t:
        n = int(t["profit"].notna().sum())
        p, so = t["profit"].sum(), t["sales_ok"].sum()
        metrics.append({"name": "Profit", "value": money(p), "unit": "money",
                        "formula": f"{desc}; profit = sales − total cost, summed over the {n} rows that have both values."})
        if so == 0:
            metrics.append({"name": "Profit margin", "value": None, "unit": "percent",
                            "note": "Cannot be calculated: sales are zero in the rows that have cost data (division by zero)."})
        else:
            metrics.append({"name": "Profit margin", "value": round(float(p / so * 100), 2), "unit": "percent",
                            "formula": "profit ÷ sales × 100, using the same rows as Profit."})
    else:
        note = "Unavailable: map a Total cost column, or both Unit cost and Quantity."
        metrics += [{"name": "Profit", "value": None, "unit": "money", "note": note},
                    {"name": "Profit margin", "value": None, "unit": "percent", "note": "Unavailable because profit is unavailable."}]

    charts = []
    if "month" in t:
        sums = t.dropna(subset=["month"]).groupby("month")[["sales"] + (["profit"] if "profit" in t else [])].sum()
        series = [{"name": "Sales", "values": [money(v) for v in sums["sales"]]}]
        if "profit" in sums:
            series.append({"name": "Profit", "values": [money(v) for v in sums["profit"]]})
        charts.append({"title": "Sales" + (" and profit" if len(series) > 1 else "") + " by month", "kind": "line",
                       "unit": "amount in your file's currency", "labels": list(sums.index), "series": series})
    else:
        charts.append({"title": "Sales over time", "unavailable": "Needs a Date column. Map one to see this chart."})
    for key, label in (("product", "product"), ("region", "region")):
        if key not in t:
            charts.append({"title": f"Results by {label}", "unavailable": f"Needs a {label.title()} column. Map one to see this chart."})
            continue
        full = group_table(t, key).sort_values("sales", ascending=False)
        r = full.head(10)
        top = " (top 10)" if len(full) > 10 else ""
        for col, name, unit in (("sales", "Sales", "amount"), ("profit", "Profit", "amount"), ("margin", "Profit margin", "%")):
            if col in r:
                charts.append({"title": f"{name} by {label}{top}", "kind": "bar", "unit": unit if unit == "%" else "amount in your file's currency",
                               "labels": [str(i) for i in r.index], "series": [{"name": name, "values": [money(v) for v in r[col]]}]})
    return {"rows": len(t), "metrics": metrics, "charts": charts, "observations": observations(t)}


def observations(t):
    """Patterns worth a look. They are not proof of cause and not advice to act."""
    if not all(k in t for k in ("product", "date", "profit")):
        return []
    d = t.dropna(subset=["product", "date", "profit"])
    if d.empty:
        return []
    cut = d["date"].sort_values().iloc[len(d) // 2]
    out = []
    for p, g in d.groupby("product"):
        a, b = g[g["date"] < cut], g[g["date"] >= cut]
        if len(a) < 3 or len(b) < 3:
            continue
        sa, sb = a["sales"].sum(), b["sales"].sum()
        if sa <= 0 or sb <= 0:
            continue
        ma, mb = a["profit"].sum() / sa * 100, b["profit"].sum() / sb * 100
        if sb > sa * 1.1 and mb < ma - 2:
            out.append(f"Observation: sales of '{p}' rose {((sb / sa) - 1) * 100:.0f}% from the earlier half of the data to the later half, "
                       f"while its profit margin fell from {ma:.1f}% to {mb:.1f}%. This may be worth investigating (for example costs or discounts). "
                       "It does not show why it happened.")
    return out[:5] or ["No product was found whose sales rose while its margin fell. This check only looks for that one pattern."]


# ---------- questions ----------
HI = ("highest", "most", "best", "top", "largest", "biggest", "greatest")
LO = ("lowest", "least", "worst", "smallest", "fewest")


def _reply(answer, fields=(), calc=""):
    return {"answer": answer, "fields": list(fields), "calc": calc}


def ask(question, df, m):
    q = question.lower().strip()
    if not q:
        raise UserError("Please type a question.")
    t, _ = prepare(df, m)
    if any(w in q for w in ("missing", "blank", "empty")):
        n = len(df)
        parts = [f"'{c}': {int(df[c].isna().sum())} of {n} rows ({df[c].isna().mean() * 100:.1f}%)" for c in m.values()]
        return _reply("Missing values in the data being analysed: " + "; ".join(parts) + ".", m.values(), "Counted empty cells in each mapped column.")

    hi, lo = any(w in q for w in HI), any(w in q for w in LO)
    metric = "margin" if "margin" in q else "profit" if "profit" in q else "sales"
    dim = "product" if "product" in q else "region" if "region" in q else "month" if "month" in q else None
    dkey = "date" if dim == "month" else dim

    if (hi or lo) and dim:
        if dkey not in t:
            return _reply(f"I can't answer this: no {dkey} column was mapped.")
        if metric != "sales" and "profit" not in t:
            return _reply(f"I can't answer this: {metric} needs a Total cost column, or Unit cost plus Quantity.")
        s = group_table(t, dim if dim != "month" else "month")[metric].dropna()
        if s.empty:
            return _reply("I can't answer this reliably: there are no usable values for it.")
        name = s.idxmax() if hi else s.idxmin()
        used = [m[k] for k in (dkey, "sales", "total_cost", "unit_cost", "quantity") if k in m and (k in (dkey, "sales") or metric != "sales")]
        how = {"sales": "sum of sales", "profit": "sum of (sales − total cost)", "margin": "profit ÷ sales × 100"}[metric]
        return _reply(f"{name} had the {'highest' if hi else 'lowest'} {metric}: {s[name]:,.2f}{'%' if metric == 'margin' else ''}.", used,
                      f"Grouped rows by {dim}, calculated {how} for each, then took the {'maximum' if hi else 'minimum'}.")

    if not dim and any(w in q for w in ("total", "overall", "margin")):
        met = {x["name"]: x for x in analyze(df, m)["metrics"]}[{"sales": "Total sales", "profit": "Profit", "margin": "Profit margin"}[metric]]
        if met["value"] is None:
            return _reply(f"I can't answer this: {met['note']}")
        return _reply(f"{met['name']}: {met['value']:,.2f}{'%' if met['unit'] == 'percent' else ''}.", m.values(), met["formula"])

    return _reply("I can't answer that reliably. I can answer questions like: which product/region/month had the highest or lowest sales, profit or margin; "
                  "what the total sales or profit is; and how much data is missing.")


# ===================== Many files, and the general "Quick report" for any CSV =====================
MAX_FILES = 50
MAX_UNZIPPED = 300 * 1024 * 1024
DATEPARTS = {"year", "month", "day", "hour", "minute", "no", "index", "id", "unnamed: 0"}
CLEAN = {
    "remove_duplicates": "Remove exact duplicate rows",
    "drop_empty_rows": "Remove rows that are at least half empty",
    "drop_constant_columns": "Remove columns that hold only one value",
    "fill_median": "Fill missing numbers with the column median (affects this report only)",
}


def load_many(items):
    """items = [(filename, bytes)]. CSV files, or ZIPs of CSVs (opened in memory)."""
    tables, skipped = {}, []

    def add(name, data):
        key, k = name, 2
        while key in tables:
            key, k = f"{name} ({k})", k + 1
        try:
            tables[key] = load_csv(data)
        except UserError as e:
            skipped.append(f"{name} ({e})")

    for name, data in items:
        low = name.lower()
        if low.endswith(".zip"):
            try:
                with zipfile.ZipFile(io.BytesIO(data)) as z:
                    infos = [i for i in z.infolist() if not i.is_dir() and not i.filename.startswith("__MACOSX")]
                    if sum(i.file_size for i in infos) > MAX_UNZIPPED:
                        skipped.append(f"{name} (too large when unzipped)")
                        continue
                    for i in infos:
                        if i.filename.lower().endswith(".csv"):
                            add(i.filename, z.read(i))
                        else:
                            skipped.append(f"{i.filename} (not a CSV)")
            except zipfile.BadZipFile:
                skipped.append(f"{name} (not a valid ZIP)")
        elif low.endswith(".csv"):
            add(name, data)
        else:
            skipped.append(f"{name} (unsupported file type)")
    if not tables:
        raise UserError("No readable CSV files were found." + (" Skipped: " + "; ".join(skipped[:5]) if skipped else ""))
    if len(tables) > MAX_FILES:
        raise UserError(f"Too many files ({len(tables)}). The limit is {MAX_FILES}.")
    return tables, skipped


def combine(tables, names):
    """Stack the files on top of each other, matching columns by name. Adds a source_file column."""
    parts = []
    for n in names:
        d = tables[n].copy()
        d.insert(0, "source_file", n)
        parts.append(d)
    sets = [set(tables[n].columns) for n in names]
    shared, every = set.intersection(*sets), set.union(*sets)
    note = f"Combined {len(names)} files by stacking rows: {len(shared)} of {len(every)} column names appear in every file."
    if len(shared) < 0.5 * len(every):
        note += " Few columns match, so combined results may not be meaningful."
    return pd.concat(parts, ignore_index=True), note


def infer(df):
    kinds = {}
    for c in df.columns:
        s = df[c].dropna()
        if s.empty:
            kinds[c] = "empty"
            continue
        x = _num(s).dropna()
        if len(x) / len(s) >= 0.9:
            if (c.lower().endswith("id") or c.lower() in ("no", "index")) and s.nunique() == len(s):
                kinds[c] = "id"
            elif x.nunique() <= 6 and (x == x.round()).all():
                kinds[c] = "category"
            else:
                kinds[c] = "number"
            continue
        sample = s.sample(min(len(s), 200), random_state=0)
        if pd.to_datetime(sample, errors="coerce", format="mixed").notna().mean() >= 0.9:
            kinds[c] = "date"
        elif s.nunique() <= 30 or s.nunique() / len(s) <= 0.05:
            kinds[c] = "category"
        else:
            kinds[c] = "text"
    return kinds


def time_axis(df, kinds):
    for c, k in kinds.items():
        if k == "date":
            return pd.to_datetime(df[c], errors="coerce", format="mixed"), f"'{c}'"
    low = {c.lower(): c for c in df.columns}
    if "year" in low and "month" in low:
        parts = {"year": _num(df[low["year"]]), "month": _num(df[low["month"]]),
                 "day": _num(df[low["day"]]) if "day" in low else 1}
        return pd.to_datetime(pd.DataFrame(parts), errors="coerce"), "the year/month/day columns"
    return None, None


def _f(v):
    return "–" if v is None or pd.isna(v) else f"{v:,.4g}"


def quick_report(orig, name, actions=(), sources=(), combined=False, notes=()):
    """Profile any table. 'orig' is never changed; cleaning choices only affect the cleaned copy used for stats/charts."""
    notes = list(notes)
    kinds = infer(orig)
    allnum = {c: _num(orig[c]) for c, k in kinds.items() if k in ("number", "id")}
    metric = [c for c, k in kinds.items() if k == "number" and c.lower() not in DATEPARTS]
    n = len(orig)

    # ---- data quality (always about the ORIGINAL data) ----
    issues = []

    def add(title, mask, why, col=None):
        c = int(mask.sum())
        if c:
            issues.append({"title": title, "count": c, "why": why, "examples": _examples(orig, mask, col)})

    add("Duplicate rows", orig.duplicated(), "Exact copies of an earlier row. They can double-count things.")
    miss = orig.isna().sum().sort_values(ascending=False)
    for c in [c for c in miss.index if miss[c] > 0][:8]:
        add(f"Missing values in '{c}'", orig[c].isna(), f"{miss[c] / n * 100:.1f}% of rows are empty here.", c)
    for c in allnum:
        add(f"Non-numeric values in '{c}'", orig[c].notna() & allnum[c].isna(), "This column is mostly numbers, but these cells are not.", c)
    out = []
    for c in metric:
        x = allnum[c].dropna()
        if len(x) >= 8:
            q1, q3 = x.quantile([0.25, 0.75])
            if q3 > q1:
                lo, hi = q1 - 3 * (q3 - q1), q3 + 3 * (q3 - q1)
                mk = (allnum[c] < lo) | (allnum[c] > hi)
                if mk.sum():
                    out.append((int(mk.sum()), c, mk, lo, hi))
    for cnt, c, mk, lo, hi in sorted(out, key=lambda t: -t[0])[:8]:
        add(f"Unusually extreme values in '{c}'", mk, f"Outside {lo:,.4g} to {hi:,.4g} (far from the typical range). They may be real events or errors.", c)
    const = [c for c in orig.columns if orig[c].nunique() <= 1]
    if const:
        issues.append({"title": "Columns with a single value", "count": len(const), "why": "They carry no information for analysis.",
                       "examples": [{"row": "column", "value": c} for c in const[:3]]})

    counts = {"remove_duplicates": int(orig.duplicated().sum()), "drop_empty_rows": int((orig.isna().mean(axis=1) >= 0.5).sum()),
              "drop_constant_columns": len(const), "fill_median": int(sum(allnum[c].isna().sum() for c in metric))}

    # ---- optional cleaning (on a copy) ----
    df = orig
    if "remove_duplicates" in actions:
        df = df.drop_duplicates()
    if "drop_empty_rows" in actions:
        df = df[df.isna().mean(axis=1) < 0.5]
    if "drop_constant_columns" in actions:
        df = df.drop(columns=const)
    if df.empty:
        raise UserError("No rows are left after cleaning. Untick some cleaning choices.")
    if len(df) < n:
        notes.append(f"Charts and statistics use {len(df):,} of {n:,} rows after your cleaning choices.")
    nums = {c: allnum[c].loc[df.index] for c in metric}
    if "fill_median" in actions:
        nums = {c: x.fillna(x.median()) for c, x in nums.items()}
        notes.append("Missing numbers were filled with each column's median for the statistics and charts.")

    charts, obs = [], []
    # time trends
    dt, how = time_axis(df, kinds)
    if dt is not None:
        month = dt.dt.to_period("M")
        for c in metric[:3]:
            g = nums[c].groupby(month).mean().dropna()
            if len(g) >= 3:
                charts.append({"title": f"Monthly average of {c}", "kind": "line", "unit": "average value", "labels": [str(p) for p in g.index],
                               "series": [{"name": c, "values": [money(v) for v in g]}]})
                k = 12 if len(g) >= 24 else len(g) // 2
                a, b = g.iloc[:k].mean(), g.iloc[-k:].mean()
                if a and abs(b / a - 1) >= 0.10:
                    obs.append(f"Observation: the monthly average of '{c}' changed {(b / a - 1) * 100:+.0f}% between the first and last {k} months ({_f(a)} → {_f(b)}), "
                               "using " + how + " for time. Seasonal patterns can also cause this, so check before drawing conclusions.")
    # distributions
    for c in metric[:6]:
        x = nums[c].dropna()
        if len(x) >= 5 and x.nunique() > 1:
            cnt, e = np.histogram(x, bins=10)
            charts.append({"title": f"Distribution of {c}", "kind": "bar", "unit": "number of rows", "labels": [f"{e[i]:.3g} to {e[i + 1]:.3g}" for i in range(10)],
                           "series": [{"name": c, "values": [int(v) for v in cnt]}]})
    # categories
    for c in [c for c, k in kinds.items() if k == "category" and c in df.columns and c.lower() not in DATEPARTS][:4]:
        vc = df[c].value_counts().head(8)
        charts.append({"title": f"Rows per {c}", "kind": "bar", "unit": "number of rows", "labels": [str(i) for i in vc.index],
                       "series": [{"name": c, "values": [int(v) for v in vc]}]})
        if len(vc) > 1 and vc.iloc[0] / len(df) >= 0.8:
            obs.append(f"Observation: {vc.iloc[0] / len(df) * 100:.0f}% of rows have {c} = '{vc.index[0]}', so results for other groups rest on few rows.")
    # correlations
    cols = metric[:30]
    if len(cols) >= 2:
        cm = pd.DataFrame({c: nums[c] for c in cols}).corr()
        pairs = sorted(((cm.iat[i, j], cols[i], cols[j]) for i in range(len(cols)) for j in range(i + 1, len(cols)) if pd.notna(cm.iat[i, j])), key=lambda t: -abs(t[0]))[:6]
        if pairs:
            charts.append({"title": "Strongest relationships between numeric columns", "kind": "bar", "unit": "correlation, from -1 to 1",
                           "labels": [f"{a} vs {b}" for _, a, b in pairs], "series": [{"name": "r", "values": [round(float(r), 2) for r, _, _ in pairs]}]})
            for r, a, b in pairs[:3]:
                if abs(r) >= 0.7:
                    obs.append(f"Observation: '{a}' and '{b}' move {'together' if r > 0 else 'in opposite directions'} (correlation {r:.2f}). "
                               "That is worth a closer look, but correlation alone does not show that one causes the other.")
    # other observations
    for c in [c for c in miss.index if miss[c] / n > 0.2][:3]:
        obs.append(f"Observation: '{c}' is {miss[c] / n * 100:.0f}% empty, so anything based on it covers only part of the rows.")
    sk = sorted(((nums[c].skew(), c) for c in metric if nums[c].notna().sum() > 8), key=lambda t: -abs(t[0] if pd.notna(t[0]) else 0))
    for v, c in [t for t in sk if pd.notna(t[0]) and abs(t[0]) > 1][:3]:
        obs.append(f"Observation: '{c}' is {'right' if v > 0 else 'left'}-skewed (average {_f(nums[c].mean())}, median {_f(nums[c].median())}), "
                   "so a few extreme values pull the average. The median may describe a typical row better.")
    for cnt, c, *_ in sorted(out, key=lambda t: -t[0])[:2]:
        if cnt / n > 0.01:
            obs.append(f"Observation: {cnt / n * 100:.1f}% of rows in '{c}' are extreme values. Check whether they are errors or real events before averaging.")
    if counts["remove_duplicates"]:
        obs.append(f"Observation: {counts['remove_duplicates']} duplicate rows were found, which may double-count results.")

    stats = {"headers": ["Column", "Average", "Median", "Lowest", "Highest", "Spread (std)", "Missing"],
             "rows": [[c, _f(nums[c].mean()), _f(nums[c].median()), _f(nums[c].min()), _f(nums[c].max()), _f(nums[c].std()), f"{miss[c] / n * 100:.1f}%"] for c in metric[:20]]}
    cols_tbl = {"headers": ["Column", "Looks like", "Missing", "Distinct values", "Example"],
                "rows": [[c, kinds[c], f"{miss[c] / n * 100:.1f}%", str(orig[c].nunique()), str(orig[c].dropna().iloc[0])[:30] if orig[c].notna().any() else "–"] for c in orig.columns[:60]]}
    return {"name": name, "sources": list(sources), "combined": combined, "notes": notes,
            "overview": {"rows": n, "columns": orig.shape[1], "numeric": len(metric), "missing_pct": round(float(orig.isna().mean().mean() * 100), 1), "duplicates": counts["remove_duplicates"]},
            "issues": issues, "suggestions": obs[:10], "stats": stats, "columns": cols_tbl, "charts": charts,
            "actions": [{"id": a, "label": CLEAN[a], "count": counts[a], "applied": a in actions} for a in CLEAN if counts[a]]}
