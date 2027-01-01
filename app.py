import pandas as pd
import plotly.express as px
import streamlit as st

from analytics import (
    SAMPLE_PATH, calculate_metrics, chart_data, filter_data, prepare_data, read_upload,
)

st.set_page_config(page_title="StoreScope", page_icon="📊", layout="wide")
st.markdown("""
<style>
.block-container {padding-top: 1.5rem; direction: rtl;}
[data-testid="stMetric"] {background: #f7f9fc; padding: 14px; border-radius: 12px;}
</style>
""", unsafe_allow_html=True)
st.title("📊 StoreScope")
st.caption("منصة مبسطة لتحليل بيانات المتاجر الإلكترونية")


def reset_upload():
    st.session_state["upload_version"] = st.session_state.get("upload_version", 0) + 1


st.sidebar.header("البيانات")
version = st.session_state.get("upload_version", 0)
uploaded = st.sidebar.file_uploader("ارفع ملف CSV أو Excel", type=["csv", "xlsx"], key=f"upload_{version}")
st.sidebar.button("استخدم البيانات التجريبية", on_click=reset_upload, use_container_width=True)
day_first = st.sidebar.checkbox("التاريخ يوم/شهر/سنة للمدخلات غير الواضحة", value=False)

try:
    if uploaded is None:
        raw = read_upload(SAMPLE_PATH.read_bytes(), SAMPLE_PATH.name)
        st.sidebar.caption("المصدر: البيانات التجريبية")
    else:
        raw = read_upload(uploaded.getvalue(), uploaded.name)
        st.sidebar.caption(f"المصدر: {uploaded.name}")
except Exception as exc:
    st.error(f"تعذر تجهيز البيانات: {exc}")
    st.stop()

try:
    prepared = prepare_data(raw, day_first=day_first)
except ValueError as exc:
    st.error(f"تعذر تجهيز البيانات: {exc}")
    st.stop()

df = prepared.accepted
with st.expander("تقرير جودة البيانات", expanded=not prepared.rejected.empty):
    a, b = st.columns(2)
    a.metric("الصفوف المقبولة", len(df))
    b.metric("الصفوف المرفوضة", len(prepared.rejected))
    if not prepared.rejected.empty:
        st.dataframe(prepared.rejected, use_container_width=True, hide_index=True)
    if st.checkbox("عرض أرقام الصفوف المقبولة"):
        accepted_rows = pd.DataFrame({"source_row": df.index + 2, "reason": "مقبول"})
        st.dataframe(accepted_rows, use_container_width=True, hide_index=True)
    if prepared.cost_issues:
        st.warning(f"تكلفة مفقودة أو غير صالحة في {prepared.cost_issues} صف مقبول. لن يعرض الربح الإجمالي حتى تكتمل التكاليف.")

if df.empty:
    st.warning("لا توجد صفوف صالحة للتحليل. راجع تقرير جودة البيانات والأعمدة المطلوبة.")
    st.stop()

st.sidebar.subheader("تصفية النتائج")
min_date, max_date = df["order_date"].min().date(), df["order_date"].max().date()
date_range = st.sidebar.date_input("الفترة", value=(min_date, max_date), min_value=min_date,
                                   max_value=max_date, key=f"dates_{min_date}_{max_date}")
categories = sorted(df["category"].unique())
chosen = st.sidebar.multiselect("الفئات", categories, default=categories, key=f"categories_{tuple(categories)}")
if len(date_range) != 2:
    st.info("أكمل تحديد بداية الفترة ونهايتها.")
    st.stop()
filtered = filter_data(df, date_range[0], date_range[1], chosen)
if filtered.empty:
    st.warning("لا توجد بيانات مطابقة للفلاتر الحالية.")
    st.stop()

m = calculate_metrics(filtered)
c1, c2, c3, c4 = st.columns(4)
c1.metric("إجمالي الإيرادات", f"{m['revenue']:,.2f}")
c2.metric("عدد الطلبات", f"{m['orders']:,}")
c3.metric("الوحدات المباعة", f"{m['units']:,.0f}")
c4.metric("متوسط قيمة الطلب", f"{m['avg_order']:,.2f}")
if m["profit"] is not None:
    p1, p2 = st.columns(2)
    p1.metric("الربح التقديري", f"{m['profit']:,.2f}")
    p2.metric("هامش الربح", f"{m['margin']:.1f}%" if m["margin"] is not None else "غير متاح")
else:
    st.info("الربح غير متاح دون تكلفة صالحة لكل صف محدد في النتائج. أضف أو أكمل عمود cost_per_unit.")

monthly, by_cat, products = chart_data(filtered)
st.subheader("تحليل الإيرادات")
left, right = st.columns(2)
with left:
    st.plotly_chart(px.line(monthly, x="month", y="revenue", markers=True, title="الإيرادات حسب الشهر"), use_container_width=True)
with right:
    st.plotly_chart(px.bar(by_cat, x="category", y="revenue", title="الإيرادات حسب الفئة"), use_container_width=True)
st.subheader("أفضل 10 منتجات")
st.dataframe(products, use_container_width=True, hide_index=True)
st.success(f"أعلى منتج من حيث الإيرادات: {products.iloc[0]['product']}.")
st.download_button(
    "تنزيل النتائج المفلترة CSV",
    data=filtered.to_csv(index=False).encode("utf-8-sig"),
    file_name="storescope-filtered-sales.csv",
    mime="text/csv",
)
with st.expander("معاينة البيانات بعد التنظيف"):
    st.caption(f"عدد الصفوف المعروضة: {len(filtered):,}")
    st.dataframe(filtered, use_container_width=True, hide_index=True)
