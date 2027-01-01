import pandas as pd
import plotly.express as px
import streamlit as st

from analytics import (
    DATE_FORMAT_LABELS, FIELDS, SAMPLE_PATH, calculate_metrics, chart_data,
    detect_date_format, detect_mapping, filter_data, prepare_data, read_upload,
    store_summary,
)

MESSY_PATH = SAMPLE_PATH.parent / "sample_messy_ar.csv"
CHART_COLOR = "#3b6ea5"
DELIMITER_LABELS = {",": "فاصلة (,)", ";": "فاصلة منقوطة (;)", "\t": "Tab"}
ARABIC_COLUMNS = {field: label for field, (label, _) in FIELDS.items()}
ARABIC_COLUMNS.update({
    "revenue": "الإيراد",
    "profit": "الربح",
    "units": "الوحدات",
    "orders": "عدد الطلبات",
    "source_row": "رقم الصف في الملف",
    "reason": "السبب",
})


def arabic(frame):
    return frame.rename(columns=ARABIC_COLUMNS)

st.set_page_config(page_title="StoreScope - تحليل مبيعات", layout="wide")
st.markdown(
    """
    <style>
    .block-container {padding-top: 1.8rem; max-width: 1100px; direction: rtl; text-align: right;}
    section[data-testid="stSidebar"] {direction: rtl; text-align: right;}
    h1, h2, h3, h4 {font-weight: 600; letter-spacing: 0; text-align: right;}
    p, label, .stMarkdown {text-align: right;}
    [data-testid="stDataFrame"] {direction: rtl;}
    </style>
    """,
    unsafe_allow_html=True,
)

st.title("StoreScope")
st.caption("تحليل مبيعات المتاجر: الإيرادات والأرباح وأداء الفروع")

st.sidebar.subheader("مصدر البيانات")
source = st.sidebar.radio(
    "اختر الملف",
    ["البيانات التجريبية", "ملف تجريبي فيه أخطاء شائعة", "ملف من جهازي"],
    index=0,
    label_visibility="collapsed",
)

uploaded = None
if source == "ملف من جهازي":
    uploaded = st.sidebar.file_uploader("ارفع ملف CSV أو Excel", type=["csv", "xlsx"])

try:
    if source == "ملف من جهازي":
        if uploaded is None:
            st.info("ارفع ملف من الشريط الجانبي، أو اختر البيانات التجريبية.")
            st.stop()
        loaded = read_upload(uploaded.getvalue(), uploaded.name)
        st.sidebar.caption(f"الملف: {uploaded.name}")
    elif source == "ملف تجريبي فيه أخطاء شائعة":
        loaded = read_upload(MESSY_PATH.read_bytes(), MESSY_PATH.name)
        st.sidebar.caption("ملف تجريبي: أعمدة عربية، تواريخ يوم-شهر، صفوف مكررة، وتكلفة ناقصة.")
    else:
        loaded = read_upload(SAMPLE_PATH.read_bytes(), SAMPLE_PATH.name)
        st.sidebar.caption("الملف: البيانات التجريبية")
except ValueError as exc:
    st.error(str(exc))
    st.stop()

raw = loaded.table
if loaded.encoding:
    delimiter = DELIMITER_LABELS.get(loaded.delimiter, loaded.delimiter)
    st.sidebar.caption(f"الترميز: {loaded.encoding} — الفاصل: {delimiter}")

guess = detect_mapping(raw.columns)
options = ["—"] + [str(column) for column in raw.columns]
unclear = any(FIELDS[field][1] and field not in guess for field in FIELDS)

with st.expander("ربط الأعمدة", expanded=unclear):
    st.write("راجع العمود المقابل لكل حقل قبل التحليل. الأعمدة المعلّمة بـ * مطلوبة.")
    mapping = {}
    pairs = list(FIELDS.items())
    for start in range(0, len(pairs), 2):
        columns = st.columns(2)
        for offset, (field, (label, needed)) in enumerate(pairs[start:start + 2]):
            picked = guess.get(field)
            index = options.index(str(picked)) if picked is not None and str(picked) in options else 0
            choice = columns[offset].selectbox(
                f"{label}{' *' if needed else ''}", options, index=index, key=f"map_{field}"
            )
            if choice != "—":
                mapping[field] = choice

missing = [FIELDS[field][0] for field in FIELDS if FIELDS[field][1] and field not in mapping]
if missing:
    st.error("لم يتم ربط: " + "، ".join(missing))
    st.stop()

date_column = mapping["order_date"]
found = detect_date_format(raw[date_column])
date_keys = list(DATE_FORMAT_LABELS)
st.sidebar.subheader("صيغة التاريخ")
date_format = st.sidebar.selectbox(
    "صيغة عمود التاريخ", date_keys, index=date_keys.index(found["format"]),
    format_func=lambda key: DATE_FORMAT_LABELS[key],
)
st.sidebar.caption(found["note"])
if found["ambiguous"]:
    st.sidebar.warning("التواريخ في الملف تحتمل قراءتين، اختر الصيغة الصحيحة قبل ما تعتمد النتائج.")

try:
    prepared = prepare_data(raw, mapping, date_format=date_format)
except ValueError as exc:
    st.error(str(exc))
    st.stop()

sales = prepared.accepted

if prepared.duplicate_count or prepared.rejected.shape[0] or prepared.cost_missing_count:
    with st.expander("تقرير جودة البيانات", expanded=True):
        notes = pd.DataFrame({
            "البند": ["صفوف مقبولة", "صفوف مكررة أُزيلت", "صفوف مرفوضة", "صفوف بلا تكلفة"],
            "العدد": [len(sales), prepared.duplicate_count, len(prepared.rejected),
                      prepared.cost_missing_count],
        })
        st.dataframe(notes, hide_index=True, width="stretch")
        if prepared.duplicate_count:
            st.write(f"أُزيل {prepared.duplicate_count} صف مكرر قبل الحساب حتى لا يُحسب مرتين.")
            st.dataframe(arabic(prepared.duplicate_rows), hide_index=True, width="stretch")
        if len(prepared.rejected):
            st.dataframe(arabic(prepared.rejected), hide_index=True, width="stretch")
        st.caption(f"صيغة التاريخ المستخدمة: {DATE_FORMAT_LABELS[prepared.date_format]}")
        if prepared.cost_missing_count:
            st.write(
                f"الربح محسوب على {prepared.profit_rows} صف فيه تكلفة، "
                f"واستبعدنا {prepared.cost_missing_count} صف ناقص التكلفة."
            )

if sales.empty:
    st.warning("لا توجد صفوف صالحة للتحليل. راجع ربط الأعمدة وتقرير جودة البيانات.")
    st.stop()

st.sidebar.subheader("تصفية")
first_day, last_day = sales["order_date"].min().date(), sales["order_date"].max().date()
period = st.sidebar.date_input("الفترة", value=(first_day, last_day),
                               min_value=first_day, max_value=last_day)
categories = sorted(sales["category"].unique())
chosen_categories = st.sidebar.multiselect("الفئات", categories, default=categories)
chosen_stores = None
if "store" in sales.columns:
    stores = sorted(sales["store"].unique())
    chosen_stores = st.sidebar.multiselect("الفروع", stores, default=stores)
if len(period) != 2:
    st.info("حدد بداية الفترة ونهايتها.")
    st.stop()

view = filter_data(sales, period[0], period[1], chosen_categories, chosen_stores)
if view.empty:
    st.warning("لا توجد بيانات مطابقة للفلاتر الحالية.")
    st.stop()

numbers = calculate_metrics(view)

summary_rows = [
    ("إجمالي الإيرادات", f"{numbers['revenue']:,.2f}"),
    ("عدد الطلبات", f"{numbers['orders']:,}"),
    ("الوحدات المباعة", f"{numbers['units']:,.0f}"),
    ("متوسط قيمة الطلب", f"{numbers['avg_order']:,.2f}"),
]
if numbers["profit"] is not None:
    summary_rows.append(("الربح التقديري", f"{numbers['profit']:,.2f}"))
    if numbers["margin"] is not None:
        summary_rows.append(("هامش الربح", f"{numbers['margin']:.1f}%"))
    if numbers["profit_excluded"]:
        summary_rows.append((
            "صفوف بلا تكلفة (خارج حساب الربح)",
            f"{numbers['profit_excluded']:,}",
        ))

st.subheader("ملخص الفترة")
st.dataframe(pd.DataFrame(summary_rows, columns=["المؤشر", "القيمة"]),
             hide_index=True, width="stretch")
if numbers["profit"] is None:
    st.write("الربح غير متاح لأن مفيش عمود تكلفة أو مفيش صف بتكلفة صالحة. "
             "الإيرادات وعدد الطلبات محسوبين عادي.")

monthly, by_category, products, per_store = chart_data(view)
labels = {"revenue": "الإيراد", "month": "الشهر", "category": "الفئة", "store": "الفرع"}


def plain_chart(figure, height=360):
    figure.update_layout(height=height, margin=dict(l=10, r=10, t=10, b=10))
    return figure


st.subheader("تحليل الإيرادات")
left, right = st.columns(2)
with left:
    st.caption("الإيرادات حسب الشهر")
    monthly_chart = px.line(monthly, x="month", y="revenue", markers=True, labels=labels,
                            color_discrete_sequence=[CHART_COLOR], template="simple_white")
    monthly_chart.update_xaxes(type="category")
    monthly_chart.update_yaxes(rangemode="tozero")
    st.plotly_chart(plain_chart(monthly_chart), width="stretch")
with right:
    st.caption("الإيرادات حسب الفئة")
    category_chart = px.bar(by_category, x="category", y="revenue", labels=labels,
                            color_discrete_sequence=[CHART_COLOR], template="simple_white")
    st.plotly_chart(plain_chart(category_chart), width="stretch")

if not per_store.empty:
    st.subheader("أداء الفروع")
    store_chart = px.bar(per_store, x="store", y="revenue", labels=labels,
                         color_discrete_sequence=[CHART_COLOR], template="simple_white")
    st.plotly_chart(plain_chart(store_chart, height=320), width="stretch")
    st.dataframe(arabic(per_store), hide_index=True, width="stretch")
    best_store = per_store.iloc[0]
    st.write(f"أعلى فرع في الإيرادات: {best_store['store']} "
             f"بإيراد {best_store['revenue']:,.2f} و{int(best_store['orders'])} طلب.")
else:
    st.write("الملف مافيهوش عمود فرع، فأداء الفروع غير متاح.")

st.subheader("أفضل 10 منتجات")
st.dataframe(arabic(products), hide_index=True, width="stretch")
if len(products):
    top = products.iloc[0]
    st.write(f"أعلى منتج في الإيرادات: {top['product']} بإيراد {top['revenue']:,.2f}.")

st.download_button(
    "تنزيل النتائج المفلترة CSV",
    data=view.to_csv(index=False).encode("utf-8-sig"),
    file_name="storescope-filtered-sales.csv",
    mime="text/csv",
)
with st.expander("معاينة البيانات بعد التنظيف"):
    st.caption(f"عدد الصفوف المعروضة: {len(view):,}")
    st.dataframe(arabic(view), hide_index=True, width="stretch")
