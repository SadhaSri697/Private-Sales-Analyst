"""Bridge between the web page and the analysis code. It runs INSIDE the visitor's browser (Pyodide).
State lives in memory only and disappears when the tab is closed or "Clear data" is clicked."""
import json
import math
import os

import analyzer as az
import insights

STATE = {"tables": {}, "raw": None, "mapping": None, "applied": [], "name": ""}


def require(*keys):
    msgs = {"raw": "Please upload a CSV file first.", "mapping": "Please match your columns first."}
    for k in keys:
        if STATE[k] is None:
            raise az.UserError(msgs[k])


def current_data():
    require("raw", "mapping")
    df = az.apply_actions(STATE["raw"], STATE["mapping"], STATE["applied"])
    if df.empty:
        raise az.UserError("No rows are left after cleaning. Untick some cleaning actions.")
    return df


def table_info(df, name):
    return dict(name=name, columns=list(df.columns), rows=len(df), preview=df.head(5).fillna("").to_dict("records"),
                fields=[{"key": k, "label": l, "required": r, "hint": h} for k, l, r, h in az.FIELDS])


def targets(data):
    """Which tables to analyse: each chosen file separately, or all of them combined."""
    names = data.get("files") or []
    if not names or any(n not in STATE["tables"] for n in names):
        raise az.UserError("Please choose at least one file.")
    if data.get("combine") and len(names) > 1:
        df, note = az.combine(STATE["tables"], names)
        return [(df, "Combined: " + ", ".join(names)[:80], [note], names, True)]
    return [(STATE["tables"][n], n, [], [n], False) for n in names]


def upload(d):
    items = []
    for f in d["files"]:  # the page wrote each file into the browser's temporary memory; read it and delete it
        with open(f["path"], "rb") as fh:
            items.append((f["name"], fh.read()))
        os.remove(f["path"])
    if not items:
        raise az.UserError("Please choose CSV files, a folder, or a ZIP.")
    tables, skipped = az.load_many(items)
    STATE.update(tables=tables, raw=None, mapping=None, applied=[])
    return {"files": [{"name": n, "rows": len(t), "columns": t.shape[1]} for n, t in tables.items()], "skipped": skipped}


def report(d):
    actions = [a for a in d.get("actions", []) if a in az.CLEAN]
    reports = []
    for df, title, notes, src, comb in targets(d):
        rep = az.quick_report(df, title, actions, src, comb, notes)
        reports.append(insights.enrich(df, rep, actions))
    return {"reports": reports}


def sales_select(d):
    t = targets(d)
    if len(t) != 1:
        raise az.UserError("Sales analysis works on one table. Choose one file, or combine the files.")
    STATE.update(raw=t[0][0], mapping=None, applied=[], name=t[0][1])
    return table_info(t[0][0], t[0][1])


def mapping(d):
    require("raw")
    m = az.check_mapping(STATE["raw"], d.get("mapping", {}))
    STATE.update(mapping=m, applied=[])
    return az.quality_report(STATE["raw"], m)


def clean(d):
    require("raw", "mapping")
    STATE["applied"] = [a for a in d.get("actions", []) if a in az.ACTIONS]
    return {"rows_kept": len(current_data()), "rows_total": len(STATE["raw"])}


def analysis(d):
    res = az.analyze(current_data(), STATE["mapping"])
    res["rows_total"] = len(STATE["raw"])
    return res


def ask(d):
    return az.ask(str(d.get("question", ""))[:300], current_data(), STATE["mapping"])


def clear(d):
    STATE.update(tables={}, raw=None, mapping=None, applied=[], name="")
    return {"ok": True}


ROUTES = {"upload": upload, "report": report, "sales_select": sales_select, "mapping": mapping,
          "clean": clean, "analysis": analysis, "ask": ask, "clear": clear}


def _clean_json(o):
    """JSON cannot hold NaN or numpy numbers, so convert them."""
    if isinstance(o, float):
        return None if math.isnan(o) or math.isinf(o) else o
    if isinstance(o, dict):
        return {str(k): _clean_json(v) for k, v in o.items()}
    if isinstance(o, (list, tuple)):
        return [_clean_json(v) for v in o]
    if hasattr(o, "item"):
        return _clean_json(o.item())
    return o


def call(name, payload):
    """The page calls this with a route name and a JSON string, and gets a JSON string back."""
    try:
        result = ROUTES[name](json.loads(payload))
    except az.UserError as e:
        result = {"error": str(e)}
    except Exception as e:
        print("Unexpected error:", type(e).__name__)  # type only, never any of your data
        result = {"error": "Something went wrong while processing your data. Try a different file or column choices."}
    return json.dumps(_clean_json(result))
