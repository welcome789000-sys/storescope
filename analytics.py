"""StoreScope data preparation and sales calculations (no UI dependencies)."""

from dataclasses import dataclass
from datetime import date, datetime
from io import BytesIO
import math
from pathlib import Path
import re

import pandas as pd

REQUIRED = ("order_id", "order_date", "product", "category", "quantity", "unit_price")
SAMPLE_PATH = Path(__file__).resolve().parent / "data" / "sample_sales.csv"


def normalize_columns(df):
    """Normalize whitespace and case, rejecting ambiguous headers."""
    names = [re.sub(r"[\s-]+", "_", str(c).strip().lower()) for c in df.columns]
    duplicates = sorted({n for n in names if names.count(n) > 1})
    if duplicates:
        raise ValueError("أسماء أعمدة مكررة بعد التوحيد: " + ", ".join(duplicates))
    result = df.copy()
    result.columns = names
    return result


def read_upload(content, filename):
    """Preserve original headers, including duplicates, for validation."""
    reader = pd.read_csv if filename.lower().endswith(".csv") else pd.read_excel
    table = reader(BytesIO(content), header=None)
    if table.empty:
        raise ValueError("الملف فارغ")
    headers = ["" if pd.isna(v) else str(v) for v in table.iloc[0]]
    data = table.iloc[1:].copy().reset_index(drop=True)
    data.columns = headers
    return data


def parse_date(value, day_first=False):
    """Parse ISO dates consistently and other dates using the selected convention."""
    if pd.isna(value):
        return pd.NaT
    if isinstance(value, (datetime, date, pd.Timestamp)):
        parsed = pd.Timestamp(value)
    elif isinstance(value, str):
        value = value.strip()
        if not value:
            return pd.NaT
        if re.match(r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}", value):
            parsed = pd.to_datetime(value, errors="coerce", format="mixed", yearfirst=True)
        else:
            parsed = pd.to_datetime(value, errors="coerce", format="mixed", dayfirst=day_first)
    else:
        return pd.NaT
    if pd.isna(parsed):
        return pd.NaT
    # Keep the calendar date supplied by the source, including for zoned timestamps.
    return pd.Timestamp(parsed.date())


@dataclass
class PreparedData:
    accepted: pd.DataFrame
    rejected: pd.DataFrame
    cost_issues: int


def prepare_data(raw, day_first=False):
    df = normalize_columns(raw).reset_index(drop=True)
    missing = [c for c in REQUIRED if c not in df.columns]
    if missing:
        raise ValueError("الأعمدة المطلوبة غير موجودة: " + ", ".join(missing))
    reasons = [[] for _ in range(len(df))]
    for col in ("order_id", "product", "category"):
        df[col] = df[col].map(lambda v: str(v).strip() if pd.notna(v) else "")
        for i in df.index[df[col].eq("")]:
            reasons[i].append(f"{col}: قيمة مفقودة")
    df["order_date"] = pd.to_datetime(df["order_date"].map(lambda v: parse_date(v, day_first)))
    for i in df.index[df["order_date"].isna()]:
        reasons[i].append("order_date: تاريخ غير صالح")
    for col in ("quantity", "unit_price"):
        df[col] = pd.to_numeric(df[col], errors="coerce").astype(float)
        valid = df[col].map(lambda v: pd.notna(v) and math.isfinite(v))
        valid &= df[col].gt(0) if col == "quantity" else df[col].ge(0)
        for i in df.index[~valid]:
            reasons[i].append(f"{col}: قيمة غير صالحة")
    revenue = df["quantity"] * df["unit_price"]
    for i in df.index[~revenue.map(lambda v: pd.notna(v) and math.isfinite(v))]:
        if not reasons[i]:
            reasons[i].append("revenue: قيمة خارج النطاق")
    bad = pd.Series([bool(r) for r in reasons], index=df.index, dtype=bool)
    rejected = pd.DataFrame({"source_row": df.index[bad] + 2,
                             "reason": ["؛ ".join(reasons[i]) for i in df.index[bad]]})
    accepted = df.loc[~bad].copy()
    accepted["revenue"] = revenue.loc[~bad]
    cost_issues = 0
    if "cost_per_unit" in accepted:
        cost = pd.to_numeric(accepted["cost_per_unit"], errors="coerce").astype(float)
        valid_cost = cost.map(lambda v: pd.notna(v) and math.isfinite(v) and v >= 0)
        cost_issues = int((~valid_cost).sum())
        accepted["cost_per_unit"] = cost.where(valid_cost)
        accepted["profit"] = (accepted["unit_price"] - accepted["cost_per_unit"]) * accepted["quantity"]
        overflow = ~accepted["profit"].map(lambda v: pd.notna(v) and math.isfinite(v)) & valid_cost
        cost_issues += int(overflow.sum())
        accepted.loc[overflow, ["cost_per_unit", "profit"]] = float("nan")
    return PreparedData(accepted, rejected, cost_issues)


def filter_data(df, start, end, categories):
    return df.loc[df["order_date"].dt.date.between(start, end) & df["category"].isin(categories)].copy()


def calculate_metrics(df):
    revenue = float(df["revenue"].sum())
    orders = int(df["order_id"].nunique())
    profit = None
    if len(df) and "profit" in df and df["profit"].notna().all():
        profit = float(df["profit"].sum())
    return {"revenue": revenue, "orders": orders, "units": float(df["quantity"].sum()),
            "avg_order": revenue / orders if orders else 0, "profit": profit,
            "margin": profit / revenue * 100 if profit is not None and revenue else None}


def chart_data(df):
    monthly = df.assign(month=df["order_date"].dt.strftime("%Y-%m")).groupby("month", as_index=False)["revenue"].sum()
    categories = df.groupby("category", as_index=False)["revenue"].sum().sort_values("revenue", ascending=False)
    products = df.groupby("product", as_index=False).agg(units=("quantity", "sum"), revenue=("revenue", "sum"))
    return monthly, categories, products.sort_values("revenue", ascending=False).head(10)
