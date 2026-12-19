"""Deeper analysis for ANY csv: comparisons between groups, a profit/loss block (only when the
columns exist) and a short written summary. Built on top of analyzer.py. Everything runs locally."""
import pandas as pd

import analyzer as az

POSITIVE = ("yes", "true", "1", "y", "positive")
YES_NO = {"yes", "no", "true", "false", "1", "0", "y", "n", "positive", "negative"}


def nice(v):
    """12345.678 -> 12,345.68 and 0.01234 -> 0.01234 (instead of 1.235e+04)."""
    if v is None or pd.isna(v):
        return "–"
    return f"{v:,.2f}" if abs(v) >= 1000 else f"{v:,.4g}"


az._f = nice  # use the friendlier number format everywhere in the reports


def bar(title, unit, labels, values):
    return {"title": title, "kind": "bar", "unit": unit, "labels": labels, "series": [{"name": title, "values": values}]}


def group_findings(df, nums, metric, cats):
    """Compare groups. Example: for a Yes/No column such as Depression, how do other columns differ?"""
    obs, charts = [], []
    binary = [c for c in cats if df[c].nunique() == 2 and {str(v).strip().lower() for v in df[c].dropna().unique()} <= YES_NO][:2]
    for b in binary:
        counts = df[b].value_counts()
        pos = next((v for v in counts.index if str(v).strip().lower() in POSITIVE), counts.index[-1])
        known = df[b].notna()
        y = (df[b] == pos) & known
        obs.append(f"Observation: {y[known].mean() * 100:.0f}% of rows have {b} = '{pos}'.")
        shown = 0
        for c in [c for c in cats if c != b and 2 <= df[c].nunique() <= 8][:6]:
            g = y[known].groupby(df.loc[known, c]).agg(["mean", "size"])
            g = g[g["size"] >= 30]
            if shown < 3 and len(g) >= 2 and g["mean"].max() - g["mean"].min() >= 0.10:
                hi, lo = g["mean"].idxmax(), g["mean"].idxmin()
                obs.append(f"Observation: {b} = '{pos}' is {g['mean'][hi] * 100:.0f}% where {c} = '{hi}', versus {g['mean'][lo] * 100:.0f}% where {c} = '{lo}'. "
                           "Worth a closer look, but this does not show why.")
                charts.append(bar(f"Share with {b} = '{pos}', by {c}", "percent of rows", [str(i) for i in g.index], [round(float(v) * 100, 1) for v in g["mean"]]))
                shown += 1
        diffs = []
        for m in metric[:15]:
            x, sd = nums[m], nums[m].std()
            a, o = x[y].dropna(), x[known & ~y].dropna()
            if len(a) >= 30 and len(o) >= 30 and sd and sd > 0:
                d = (a.mean() - o.mean()) / sd
                if abs(d) >= 0.3:
                    diffs.append((abs(d), m, a.mean(), o.mean()))
        for _, m, ma, mo in sorted(diffs, reverse=True)[:3]:
            obs.append(f"Observation: the average {m} is {az._f(ma)} where {b} = '{pos}' and {az._f(mo)} otherwise.")
            charts.append(bar(f"Average {m} by {b}", "average value", [f"{b} = {pos}", f"{b} = other"], [az.money(ma), az.money(mo)]))
    # Other category columns: where does a numeric column differ most between groups?
    found = []
    for c in [c for c in cats if c not in binary and 2 <= df[c].nunique() <= 8][:6]:
        for m in metric[:10]:
            g = nums[m].groupby(df[c]).agg(["mean", "size"])
            g, sd = g[g["size"] >= 30], nums[m].std()
            if len(g) >= 2 and sd and (g["mean"].max() - g["mean"].min()) / sd >= 0.3:
                found.append(((g["mean"].max() - g["mean"].min()) / sd, c, m, g))
    for _, c, m, g in sorted(found, key=lambda t: -t[0])[:3]:
        hi, lo = g["mean"].idxmax(), g["mean"].idxmin()
        obs.append(f"Observation: the average {m} is highest for {c} = '{hi}' ({az._f(g['mean'][hi])}) and lowest for '{lo}' ({az._f(g['mean'][lo])}).")
        charts.append(bar(f"Average {m} by {c}", "average value", [str(i) for i in g.index], [az.money(v) for v in g["mean"]]))
    return obs, charts


def finance(df, nums, cats):
    """Profit and loss block. Returns (block, chart), or (None, None) when the file has no sales/cost/profit columns."""
    def pick(words):
        return next((c for c in nums if any(w in c.lower() for w in words)), None)
    sales, cost, prof = pick(("sales", "revenue", "turnover")), pick(("cost", "expense", "cogs")), pick(("profit", "loss", "pnl", "net_income"))
    if not prof and not (sales and cost):
        return None, None
    p = nums[prof] if prof else nums[sales] - nums[cost]
    how = f"'{prof}'" if prof else f"'{sales}' minus '{cost}'"
    total, lines, tips, chart = p.sum(), [], [], None
    lines.append(f"Net result: {az._f(abs(total))} {'profit' if total >= 0 else 'loss'} (from {how}, {int(p.notna().sum()):,} rows).")
    if sales and nums[sales][p.notna()].sum():
        margin = total / nums[sales][p.notna()].sum() * 100
        lines.append(f"Profit margin: {margin:.1f}% (net result divided by sales, times 100).")
    loss_rows = int((p < 0).sum())
    if p.notna().sum():
        lines.append(f"Loss-making rows: {loss_rows:,} ({loss_rows / int(p.notna().sum()) * 100:.1f}% of rows).")
    if total < 0:
        tips.append("Observation: the file shows an overall loss. Compare the biggest cost items against sales before drawing conclusions.")
    if p.notna().sum() and loss_rows / int(p.notna().sum()) >= 0.10:
        tips.append("Observation: at least 1 in 10 rows lost money. Look at what those rows have in common, for example product, region or discounts.")
    for c in [c for c in cats if 2 <= df[c].nunique() <= 15][:1]:
        g = p.groupby(df[c]).sum().dropna().sort_values(ascending=False)
        if len(g) >= 2:
            lines.append(f"Best {c}: '{g.index[0]}' ({az._f(g.iloc[0])}). Weakest {c}: '{g.index[-1]}' ({az._f(g.iloc[-1])}).")
            if g.iloc[-1] < 0:
                tips.append(f"Observation: {c} = '{g.index[-1]}' has a net loss of {az._f(abs(g.iloc[-1]))}. Check its prices and costs. This is something to investigate, not a guaranteed fix.")
            chart = bar(f"Net result by {c}", "amount in your file's currency", [str(i) for i in g.head(10).index], [az.money(v) for v in g.head(10)])
    return {"title": "Profit and loss", "lines": lines, "suggestions": tips}, chart


def summary(rep, df, kinds, cats, obs, fin):
    o = rep["overview"]
    dt, _ = az.time_axis(df, kinds)
    p1 = f"This file has {o['rows']:,} rows and {o['columns']} columns: {o['numeric']} numeric measures and {len(cats)} category columns."
    if dt is not None and dt.notna().any():
        p1 += f" It covers {dt.min():%d %b %Y} to {dt.max():%d %b %Y}."
    extreme = [i["title"].split("'")[1] for i in rep["issues"] if i["title"].startswith("Unusually extreme")]
    verdict = ("missing a lot of values, so treat results with care" if o["missing_pct"] >= 10 else "usable, with some gaps to be aware of" if o["missing_pct"] >= 2
               else "in good shape apart from the duplicate rows" if o["duplicates"] else "in good shape")
    p2 = f"About {o['missing_pct']}% of cells are empty and {o['duplicates']} rows are exact duplicates, so the data is {verdict}."
    if extreme:
        p2 += f" Extreme values appear in {', '.join(extreme[:4])}; check whether they are real events or errors."
    top = [t[0].upper() + t[1:] for t in (s.replace("Observation: ", "", 1) for s in (obs + rep["suggestions"])[:3])]
    p3 = "The main patterns: " + " ".join(top) if top else "No strong patterns stood out in the checks this app runs."
    nxt = []
    if o["missing_pct"] >= 5:
        nxt.append("decide how to handle the empty cells (the optional cleaning below can fill or remove them for this report)")
    if any("move together" in s or "opposite directions" in s for s in rep["suggestions"]):
        nxt.append("look closer at the columns that move together")
    if any(s.startswith("Observation:") and "versus" in s for s in obs):
        nxt.append("investigate the groups whose results differ")
    if fin:
        nxt.append("review the profit and loss section for weak spots")
    p4 = ("Good next steps: " + "; ".join(nxt) + "." if nxt else "A good next step is to compare the charts below with what you already know about this data.") + \
         " These are observations from this file only. They are not predictions and do not prove what causes what."
    return [p1, p2, p3, p4]


def enrich(orig, rep, actions=()):
    """Adds 'summary', 'finance', extra suggestions and extra charts to a quick_report dict."""
    df = orig
    if "remove_duplicates" in actions:
        df = df.drop_duplicates()
    if "drop_empty_rows" in actions:
        df = df[df.isna().mean(axis=1) < 0.5]
    kinds = az.infer(df)
    metric = [c for c, k in kinds.items() if k == "number" and c.lower() not in az.DATEPARTS]
    nums = {c: az._num(df[c]) for c in metric}
    cats = [c for c, k in kinds.items() if k == "category" and c.lower() not in az.DATEPARTS and c != "source_file"]
    obs, charts = group_findings(df, nums, metric, cats)
    fin, fchart = finance(df, nums, cats)
    rep["summary"] = summary(rep, df, kinds, cats, obs, fin)
    rep["suggestions"] = (obs + rep["suggestions"])[:12]
    rep["charts"] = rep["charts"] + charts + ([fchart] if fchart else [])
    rep["finance"] = fin
    return rep
