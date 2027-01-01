"""StoreScope: reading sales files, cleaning the rows, and sales numbers.

app.py only draws; every decision about the data happens here.
"""

from dataclasses import dataclass
from datetime import date, datetime
from io import BytesIO, StringIO
from pathlib import Path
import math
import re

import pandas as pd

SAMPLE_PATH = Path(__file__).resolve().parent / "data" / "sample_sales.csv"

# Canonical name -> (label shown in the mapping step, required?)
FIELDS = {
    "order_id": ("رقم الطلب", True),
    "order_date": ("تاريخ الطلب", True),
    "product": ("المنتج", True),
    "category": ("الفئة", True),
    "quantity": ("الكمية", True),
    "unit_price": ("سعر الوحدة", True),
    "cost_per_unit": ("تكلفة الوحدة", False),
    "store": ("الفرع", False),
    "customer_id": ("العميل", False),
}

REQUIRED = tuple(name for name, (_, needed) in FIELDS.items() if needed)

# Header spellings that show up in real exports, English and Arabic.
ALIASES = {
    "order_id": ("order id", "orderid", "order no", "order number", "id", "order",
                 "invoice", "invoice id", "رقم الطلب", "كود الطلب", "معرف الطلب", "الطلب"),
    "order_date": ("date", "order date", "orderdate", "day", "تاريخ", "التاريخ",
                   "تاريخ الطلب", "تاريخ البيع"),
    "product": ("product", "product name", "item", "item name", "sku",
                "المنتج", "اسم المنتج", "الصنف", "اسم الصنف"),
    "category": ("category", "type", "group", "department",
                 "الفئه", "الفئة", "التصنيف", "القسم", "النوع"),
    "quantity": ("quantity", "qty", "units", "unit", "pieces", "count",
                 "الكميه", "الكمية", "العدد", "عدد القطع"),
    "unit_price": ("unit price", "unitprice", "price", "sale price", "selling price",
                   "سعر الوحده", "سعر الوحدة", "السعر", "سعر البيع"),
    "cost_per_unit": ("cost per unit", "unit cost", "cost", "cost price", "buy price",
                      "تكلفه الوحده", "تكلفة الوحدة", "التكلفه", "التكلفة", "سعر التكلفة"),
    "store": ("store", "branch", "shop", "location", "outlet",
              "الفرع", "المتجر", "المحل", "المعرض", "الموقع"),
    "customer_id": ("customer", "customer id", "client", "client id", "buyer",
                    "العميل", "رقم العميل", "اسم العميل"),
}

DATE_FORMAT_LABELS = {
    "ymd": "سنة-شهر-يوم (2026-01-05)",
    "dmy": "يوم-شهر-سنة (05/01/2026)",
    "mdy": "شهر-يوم-سنة (01/05/2026)",
}

ENCODINGS = ("utf-8-sig", "utf-8", "cp1256")
ARABIC_MARKS = re.compile(r"[\u064B-\u065F\u0670\u0640]")
SPLIT_NUMBERS = re.compile(r"\D+")


def header_key(name):
    """Reduce a header to something comparable: case, spaces, alef/ya/ta spellings."""
    text = ARABIC_MARKS.sub("", str(name).strip().lower())
    for old, new in (("أ", "ا"), ("إ", "ا"), ("آ", "ا"), ("ى", "ي"), ("ة", "ه")):
        text = text.replace(old, new)
    return re.sub(r"[\s_\-./\\]+", " ", text).strip()


def detect_mapping(columns):
    """Guess which file column belongs to each canonical field."""
    keys = {column: header_key(column) for column in columns}
    guessed = {}
    taken = set()
    for field, aliases in ALIASES.items():
        for column in columns:
            if column in taken:
                continue
            if keys[column] in aliases:
                guessed[field] = column
                taken.add(column)
                break
    # Second pass for headers with a suffix, e.g. "unit price (EGP)".
    for field, aliases in ALIASES.items():
        if field in guessed:
            continue
        for column in columns:
            if column in taken:
                continue
            key = keys[column]
            if any(alias in key or key in alias for alias in aliases if len(alias) > 3):
                guessed[field] = column
                taken.add(column)
                break
    return guessed


@dataclass
class LoadedFile:
    table: pd.DataFrame
    encoding: str
    delimiter: str
    filename: str


def _looks_binary(text):
    """A file that decoded but is full of control characters isn't a sales table."""
    if not text.strip():
        return True
    controls = sum(1 for char in text if ord(char) < 32 and char not in "\t\r\n")
    return controls / len(text) > 0.02


def _read_csv_text(text):
    sample = "\n".join(text.splitlines()[:5])
    counts = {sep: sample.count(sep) for sep in (";", "\t", ",")}
    delimiter = max(counts, key=counts.get)
    if counts[delimiter] == 0:
        delimiter = ","
    table = pd.read_csv(StringIO(text), sep=delimiter, header=None, dtype=object,
                        skip_blank_lines=True, engine="python")
    return table, delimiter


def read_upload(content, filename):
    """Read an uploaded file, trying the encodings Excel and Windows use in Egypt."""
    name = (filename or "").lower()
    if not content:
        raise ValueError("الملف فارغ، ارفع ملف فيه بيانات.")
    if name.endswith((".xlsx", ".xlsm", ".xls")):
        try:
            table = pd.read_excel(BytesIO(content), header=None, dtype=object)
        except Exception as exc:
            raise ValueError(
                "تعذر فتح ملف الإكسل. احفظ الملف بصيغة xlsx وتأكد أنه غير محمي بكلمة سر."
            ) from exc
        loaded = LoadedFile(_split_header(table), "", "", filename)
    else:
        loaded = None
        for encoding in ENCODINGS:
            try:
                text = content.decode(encoding)
            except UnicodeDecodeError:
                continue
            if _looks_binary(text):
                continue
            table, delimiter = _read_csv_text(text)
            loaded = LoadedFile(_split_header(table), encoding, delimiter, filename)
            break
        if loaded is None:
            raise ValueError(
                "تعذر قراءة الملف لأن ترميزه غير معروف. الملف ليس UTF-8 ولا Windows-1256. "
                "افتحه في Excel ثم File > Save As > CSV UTF-8 وارفعه مرة أخرى."
            )
    if loaded.table.empty:
        raise ValueError(
            "الملف مافيهوش صفوف بيانات تحت سطر العناوين. تأكد أنه ملف مبيعات فعلي "
            "وفيه سطر عناوين وسطر بيانات على الأقل."
        )
    return loaded


def _split_header(table):
    if table.empty:
        return table
    headers = []
    for position, value in enumerate(table.iloc[0]):
        text = "" if pd.isna(value) else str(value).strip()
        headers.append(text or f"عمود {position + 1}")
    data = table.iloc[1:].copy()
    data.columns = headers
    return data.reset_index(drop=True)


def _date_parts(value):
    """Pull the three numbers out of a date string, ignoring time and separators."""
    text = value.strip()
    if not text:
        return None
    iso = re.match(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", text)
    if iso:
        return ("ymd", int(iso.group(1)), int(iso.group(2)), int(iso.group(3)))
    parts = [piece for piece in SPLIT_NUMBERS.split(text) if piece]
    if len(parts) < 3:
        return None
    try:
        first, second, third = int(parts[0]), int(parts[1]), int(parts[2])
    except ValueError:
        return None
    if len(parts[0]) == 4:
        return ("ymd", first, second, third)
    return ("other", first, second, third)


def detect_date_format(values):
    """Work out day-first or month-first from the data, and say when it can't tell."""
    day_first = month_first = iso = ambiguous = 0
    example = ""
    for value in values:
        if not isinstance(value, str):
            continue
        parts = _date_parts(value)
        if parts is None:
            continue
        if parts[0] == "ymd":
            iso += 1
            example = example or value.strip()
            continue
        first, second = parts[1], parts[2]
        if first > 12 >= second:
            day_first += 1
            example = example or value.strip()
        elif second > 12 >= first:
            month_first += 1
            example = example or value.strip()
        else:
            ambiguous += 1
            example = example or value.strip()
    if day_first and not month_first:
        return {"format": "dmy", "ambiguous": False,
                "note": f"الصيغة المكتشفة من الملف: يوم-شهر-سنة (مثال: {example})."}
    if month_first and not day_first:
        return {"format": "mdy", "ambiguous": False,
                "note": f"الصيغة المكتشفة من الملف: شهر-يوم-سنة (مثال: {example})."}
    if day_first and month_first:
        return {"format": "dmy", "ambiguous": True,
                "note": "الملف فيه تواريخ بالقراءتين، فاخترنا يوم-شهر-سنة. "
                        "راجع الاختيار قبل ما تعتمد الأرقام."}
    if iso and not ambiguous:
        return {"format": "ymd", "ambiguous": False,
                "note": f"الصيغة المكتشفة من الملف: سنة-شهر-يوم (مثال: {example})."}
    if ambiguous:
        return {"format": "dmy", "ambiguous": True,
                "note": "كل التواريخ تحتمل قراءتين لأن اليوم والشهر أقل من 13 "
                        f"(مثال: {example}). افترضنا يوم-شهر-سنة، ويمكن تغييرها."}
    return {"format": "ymd", "ambiguous": False,
            "note": "لا توجد تواريخ نصية يمكن قراءتها في عمود التاريخ."}


def parse_date(value, date_format="ymd"):
    """Turn one cell into a date, or NaT when it can't be read as a real date."""
    if value is None or value is pd.NaT:
        return pd.NaT
    if isinstance(value, str):
        parts = _date_parts(value)
        if parts is None:
            return pd.NaT
        if parts[0] == "ymd":
            year, month, day = parts[1], parts[2], parts[3]
        else:
            first, second, third = parts[1], parts[2], parts[3]
            if date_format == "mdy":
                month, day, year = first, second, third
            elif date_format == "ymd":
                year, month, day = first, second, third
            else:
                day, month, year = first, second, third
        if year < 100:
            year += 2000
        try:
            return pd.Timestamp(year=year, month=month, day=day)
        except (ValueError, TypeError):
            return pd.NaT
    if isinstance(value, bool):
        return pd.NaT
    if isinstance(value, float) and math.isnan(value):
        return pd.NaT
    if isinstance(value, (int, float)):
        # Excel keeps dates as day counts when the cell isn't formatted as a date.
        if float(value).is_integer() and 1 <= value <= 200000:
            return pd.Timestamp("1899-12-30") + pd.Timedelta(days=int(value))
        return pd.NaT
    try:
        stamp = pd.Timestamp(value)
    except (ValueError, TypeError):
        return pd.NaT
    if pd.isna(stamp):
        return pd.NaT
    return pd.Timestamp(stamp.date())


@dataclass
class PreparedData:
    accepted: pd.DataFrame
    rejected: pd.DataFrame
    duplicate_count: int
    duplicate_rows: pd.DataFrame
    cost_missing_count: int
    profit_rows: int
    date_format: str
    date_note: str


def prepare_data(raw, mapping, date_format="ymd"):
    """Clean the mapped columns: drop repeats, check every row, add revenue and profit."""
    if not mapping:
        raise ValueError("لم يتم ربط أي عمود. حدد الأعمدة المقابلة لملفك أولًا.")
    missing = [FIELDS[field][0] for field in REQUIRED if not mapping.get(field)]
    if missing:
        raise ValueError("الأعمدة المطلوبة غير مربوطة: " + "، ".join(missing))

    chosen = {field: column for field, column in mapping.items()
              if column and column in raw.columns}
    reused = {column for column in chosen.values()
              if list(chosen.values()).count(column) > 1}
    if reused:
        labels = [FIELDS[field][0] for field, column in chosen.items() if column in reused]
        raise ValueError("نفس العمود مربوط لأكتر من حقل: " + "، ".join(labels))

    df = raw[list(chosen.values())].copy()
    df.columns = list(chosen.keys())

    repeats = df.duplicated(keep="first")
    duplicate_rows = pd.DataFrame({"source_row": df.index[repeats] + 2})
    duplicate_count = int(repeats.sum())
    df = df.loc[~repeats]

    reasons = {index: [] for index in df.index}
    for column in ("order_id", "product", "category"):
        df[column] = df[column].map(lambda v: "" if pd.isna(v) else str(v).strip())
        for index in df.index[df[column].eq("")]:
            reasons[index].append(f"{FIELDS[column][0]}: قيمة مفقودة")

    date_format = date_format if date_format in DATE_FORMAT_LABELS else "ymd"
    parsed_dates = df["order_date"].map(lambda v: parse_date(v, date_format))
    df["order_date"] = pd.to_datetime(parsed_dates, errors="coerce")
    for index in df.index[df["order_date"].isna()]:
        reasons[index].append("تاريخ الطلب: تاريخ غير صالح")

    for column in ("quantity", "unit_price"):
        df[column] = pd.to_numeric(df[column], errors="coerce").astype(float)
        usable = df[column].map(lambda v: pd.notna(v) and math.isfinite(v))
        usable &= df[column].gt(0) if column == "quantity" else df[column].ge(0)
        for index in df.index[~usable]:
            reasons[index].append(f"{FIELDS[column][0]}: قيمة غير صالحة")

    revenue = df["quantity"] * df["unit_price"]
    for index in df.index[~revenue.map(lambda v: pd.notna(v) and math.isfinite(v))]:
        if not reasons[index]:
            reasons[index].append("الإيراد: قيمة خارج النطاق")

    broken = pd.Series([bool(items) for items in reasons.values()], index=df.index)
    rejected = pd.DataFrame({
        "source_row": df.index[broken] + 2,
        "reason": ["؛ ".join(reasons[index]) for index in df.index[broken]],
    })
    accepted = df.loc[~broken].copy()
    accepted["revenue"] = revenue.loc[~broken]

    cost_missing = 0
    profit_rows = 0
    if "cost_per_unit" in accepted.columns:
        cost = pd.to_numeric(accepted["cost_per_unit"], errors="coerce").astype(float)
        usable_cost = cost.map(lambda v: pd.notna(v) and math.isfinite(v) and v >= 0)
        cost_missing = int((~usable_cost).sum())
        accepted["cost_per_unit"] = cost.where(usable_cost)
        profit = (accepted["unit_price"] - accepted["cost_per_unit"]) * accepted["quantity"]
        overflow = ~profit.map(lambda v: pd.notna(v) and math.isfinite(v)) & usable_cost
        cost_missing += int(overflow.sum())
        accepted["profit"] = profit.where(~overflow)
        profit_rows = int(accepted["profit"].notna().sum())

    return PreparedData(
        accepted=accepted,
        rejected=rejected,
        duplicate_count=duplicate_count,
        duplicate_rows=duplicate_rows,
        cost_missing_count=cost_missing,
        profit_rows=profit_rows,
        date_format=date_format,
        date_note=DATE_FORMAT_LABELS[date_format],
    )


def filter_data(df, start, end, categories=None, stores=None):
    keep = df["order_date"].dt.date.between(start, end)
    if categories is not None:
        keep &= df["category"].isin(categories)
    if stores is not None and "store" in df.columns:
        keep &= df["store"].isin(stores)
    return df.loc[keep].copy()


def calculate_metrics(df):
    """Revenue over every row; profit only over rows that have a cost."""
    revenue = float(df["revenue"].sum()) if len(df) else 0.0
    orders = int(df["order_id"].nunique()) if len(df) else 0
    units = float(df["quantity"].sum()) if len(df) else 0.0
    profit = margin = None
    profit_rows = profit_excluded = 0
    if "profit" in df.columns:
        usable = df["profit"].dropna()
        profit_rows = int(len(usable))
        profit_excluded = int(df["profit"].isna().sum())
        if profit_rows:
            profit = float(usable.sum())
            margin = profit / revenue * 100 if revenue else None
    return {
        "revenue": revenue,
        "orders": orders,
        "units": units,
        "avg_order": revenue / orders if orders else 0.0,
        "profit": profit,
        "margin": margin,
        "profit_rows": profit_rows,
        "profit_excluded": profit_excluded,
    }


def store_summary(df):
    """Revenue and order count per branch, when the file has a store column."""
    columns = ["store", "orders", "revenue", "units"]
    if "store" not in df.columns or df.empty:
        return pd.DataFrame(columns=columns)
    grouped = df.groupby("store", as_index=False).agg(
        orders=("order_id", "nunique"),
        revenue=("revenue", "sum"),
        units=("quantity", "sum"),
    )
    if "profit" in df.columns:
        profit = df.groupby("store", as_index=False)["profit"].sum(min_count=1)
        grouped = grouped.merge(profit, on="store", how="left")
    return grouped.sort_values("revenue", ascending=False).reset_index(drop=True)


def chart_data(df):
    monthly = (df.assign(month=df["order_date"].dt.strftime("%Y-%m"))
                 .groupby("month", as_index=False)["revenue"].sum())
    categories = (df.groupby("category", as_index=False)["revenue"].sum()
                    .sort_values("revenue", ascending=False))
    products = (df.groupby("product", as_index=False)
                  .agg(units=("quantity", "sum"), revenue=("revenue", "sum"))
                  .sort_values("revenue", ascending=False).head(10))
    return monthly, categories, products, store_summary(df)
