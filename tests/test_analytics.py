"""Tests for the six data problems the app has to handle."""

import io

import pandas as pd
import pytest

from analytics import (
    SAMPLE_PATH, calculate_metrics, chart_data, detect_date_format, detect_mapping,
    filter_data, parse_date, prepare_data, read_upload, store_summary,
)

MESSY_PATH = SAMPLE_PATH.parent / "sample_messy_ar.csv"


def load_csv(text, name="sales.csv", encoding="utf-8"):
    data = text.encode(encoding) if isinstance(text, str) else text
    return read_upload(data, name)


def prepare(text, date_format="ymd", encoding="utf-8"):
    loaded = load_csv(text, encoding=encoding)
    mapping = detect_mapping(loaded.table.columns)
    return prepare_data(loaded.table, mapping, date_format=date_format), loaded


BASIC = (
    "order_id,order_date,product,category,quantity,unit_price,cost_per_unit\n"
    "1,2026-01-05,Mouse,Accessories,2,10,6\n"
    "2,2026-01-06,Cable,Accessories,3,5,2\n"
)


def test_duplicate_rows_are_detected_and_removed():
    text = BASIC + "1,2026-01-05,Mouse,Accessories,2,10,6\n"
    prepared, _ = prepare(text)
    assert prepared.duplicate_count == 1
    assert len(prepared.accepted) == 2
    assert prepared.duplicate_rows["source_row"].tolist() == [4]


def test_duplicate_rows_are_not_counted_twice_in_revenue():
    text = BASIC + "1,2026-01-05,Mouse,Accessories,2,10,6\n"
    prepared, _ = prepare(text)
    numbers = calculate_metrics(prepared.accepted)
    assert numbers["revenue"] == pytest.approx(35.0)
    assert numbers["orders"] == 2


def test_date_order_follows_the_chosen_format():
    text = (
        "order_id,order_date,product,category,quantity,unit_price\n"
        "1,05/01/2026,Mouse,Accessories,1,10\n"
        "2,07/01/2026,Cable,Accessories,1,5\n"
    )
    day_first, _ = prepare(text, date_format="dmy")
    month_first, _ = prepare(text, date_format="mdy")
    assert day_first.accepted["order_date"].tolist()[0] == pd.Timestamp("2026-01-05")
    assert month_first.accepted["order_date"].tolist()[0] == pd.Timestamp("2026-05-01")


def test_detected_format_is_reported_and_ambiguity_is_flagged():
    clear = detect_date_format(["15/03/2026", "02/02/2026"])
    assert clear["format"] == "dmy"
    assert clear["ambiguous"] is False
    assert "يوم-شهر-سنة" in clear["note"]

    unclear = detect_date_format(["05/01/2026", "07/01/2026"])
    assert unclear["ambiguous"] is True
    assert "قراءتين" in unclear["note"]

    month_first = detect_date_format(["05/13/2026"])
    assert month_first["format"] == "mdy"

    iso = detect_date_format(["2026-01-05", "2026-02-02"])
    assert iso["format"] == "ymd"
    assert "2026-01-05" in iso["note"]


def test_iso_dates_stay_correct_whatever_format_is_chosen():
    assert parse_date("2026-01-05", "dmy") == pd.Timestamp("2026-01-05")
    assert parse_date("2026-01-05", "mdy") == pd.Timestamp("2026-01-05")
    assert parse_date("13/05/2026", "mdy") is pd.NaT


def test_one_row_without_cost_keeps_profit_for_the_rest():
    text = (
        "order_id,order_date,product,category,quantity,unit_price,cost_per_unit\n"
        "1,2026-01-05,Mouse,Accessories,2,10,6\n"
        "2,2026-01-06,Cable,Accessories,3,5,2\n"
        "3,2026-01-07,Desk,Furniture,1,100,\n"
    )
    prepared, _ = prepare(text)
    assert prepared.cost_missing_count == 1
    assert prepared.profit_rows == 2
    numbers = calculate_metrics(prepared.accepted)
    assert numbers["profit"] == pytest.approx(8.0 + 9.0)
    assert numbers["profit_excluded"] == 1
    assert numbers["revenue"] == pytest.approx(35.0 + 100.0)


def test_profit_is_unavailable_without_any_cost_column():
    text = (
        "order_id,order_date,product,category,quantity,unit_price\n"
        "1,2026-01-05,Mouse,Accessories,2,10\n"
    )
    prepared, _ = prepare(text)
    assert "profit" not in prepared.accepted.columns
    numbers = calculate_metrics(prepared.accepted)
    assert numbers["profit"] is None
    assert numbers["revenue"] == pytest.approx(20.0)


def test_store_column_gives_revenue_and_orders_per_branch():
    text = (
        "order_id,order_date,product,category,quantity,unit_price,store\n"
        "1,2026-01-05,Mouse,Accessories,2,10,Cairo\n"
        "2,2026-01-05,Cable,Accessories,1,5,Giza\n"
        "3,2026-01-06,Desk,Furniture,1,100,Cairo\n"
    )
    prepared, _ = prepare(text)
    assert "store" in prepared.accepted.columns
    per_store = store_summary(prepared.accepted)
    cairo = per_store.set_index("store").loc["Cairo"]
    assert cairo["revenue"] == pytest.approx(120.0)
    assert int(cairo["orders"]) == 2
    assert set(per_store["store"]) == {"Cairo", "Giza"}
    assert chart_data(prepared.accepted)[3].shape[0] == 2
    only_cairo = filter_data(prepared.accepted, pd.Timestamp("2026-01-01").date(),
                             pd.Timestamp("2026-01-31").date(), stores=["Cairo"])
    assert len(only_cairo) == 2


def test_semicolon_file_with_spaced_english_headers():
    text = (
        "Order ID;Date;Product;Category;Quantity;Unit Price;Cost per Unit;Store\n"
        "1;2026-01-05;Mouse;Accessories;2;10;6;Cairo\n"
        "2;2026-01-06;Cable;Accessories;3;5;2;Giza\n"
    )
    loaded = load_csv(text)
    assert loaded.delimiter == ";"
    mapping = detect_mapping(loaded.table.columns)
    for field in ("order_id", "order_date", "product", "category", "quantity",
                  "unit_price", "cost_per_unit", "store"):
        assert field in mapping, field
    prepared = prepare_data(loaded.table, mapping)
    assert calculate_metrics(prepared.accepted)["revenue"] == pytest.approx(35.0)


def test_arabic_headers_are_mapped():
    text = (
        "رقم الطلب;تاريخ الطلب;المنتج;الفئة;الكمية;سعر الوحدة;تكلفة الوحدة;الفرع\n"
        "1;2026-01-05;ماوس;ملحقات;2;10;6;القاهرة\n"
        "2;2026-01-06;كابل;ملحقات;3;5;2;الجيزة\n"
    )
    loaded = load_csv(text)
    mapping = detect_mapping(loaded.table.columns)
    assert mapping["order_date"] == "تاريخ الطلب"
    assert mapping["unit_price"] == "سعر الوحدة"
    prepared = prepare_data(loaded.table, mapping)
    assert calculate_metrics(prepared.accepted)["revenue"] == pytest.approx(35.0)
    assert prepared.accepted["product"].tolist() == ["ماوس", "كابل"]


def test_windows_1256_file_is_read_instead_of_crashing():
    text = (
        "رقم الطلب;تاريخ الطلب;المنتج;الفئة;الكمية;سعر الوحدة\n"
        "1;2026-01-05;ماوس لاسلكي;ملحقات;2;10\n"
        "2;2026-01-06;كرسي مكتب;أثاث;1;145\n"
    )
    loaded = load_csv(text, encoding="cp1256")
    assert loaded.encoding == "cp1256"
    assert loaded.table.iloc[0]["المنتج"] == "ماوس لاسلكي"
    prepared = prepare_data(loaded.table, detect_mapping(loaded.table.columns))
    assert len(prepared.accepted) == 2


def test_unknown_encoding_gives_a_readable_message():
    with pytest.raises(ValueError) as error:
        read_upload(b"\x00\x01\x02\x03" * 20, "broken.csv")
    assert "تعذر قراءة الملف" in str(error.value)


def test_missing_required_column_names_the_field():
    text = (
        "order_id,order_date,product,category,quantity\n"
        "1,2026-01-05,Mouse,Accessories,2\n"
    )
    loaded = load_csv(text)
    mapping = detect_mapping(loaded.table.columns)
    with pytest.raises(ValueError) as error:
        prepare_data(loaded.table, mapping)
    assert "سعر الوحدة" in str(error.value)


def test_xlsx_upload_is_read():
    frame = pd.DataFrame({
        "order_id": [1, 2],
        "order_date": ["2026-01-05", "2026-01-06"],
        "product": ["Mouse", "Cable"],
        "category": ["Accessories", "Accessories"],
        "quantity": [2, 3],
        "unit_price": [10, 5],
    })
    buffer = io.BytesIO()
    frame.to_excel(buffer, index=False)
    loaded = read_upload(buffer.getvalue(), "sales.xlsx")
    mapping = detect_mapping(loaded.table.columns)
    prepared = prepare_data(loaded.table, mapping)
    assert calculate_metrics(prepared.accepted)["revenue"] == pytest.approx(35.0)


def test_shipped_sample_files_load_cleanly():
    sample = read_upload(SAMPLE_PATH.read_bytes(), SAMPLE_PATH.name)
    prepared = prepare_data(sample.table, detect_mapping(sample.table.columns))
    assert len(prepared.accepted) == 12
    assert prepared.duplicate_count == 0
    assert prepared.cost_missing_count == 0
    assert store_summary(prepared.accepted).shape[0] == 3

    messy = read_upload(MESSY_PATH.read_bytes(), MESSY_PATH.name)
    assert messy.encoding == "cp1256"
    messy_prepared = prepare_data(messy.table, detect_mapping(messy.table.columns), "dmy")
    assert messy_prepared.duplicate_count == 1
    assert messy_prepared.cost_missing_count == 1
    assert calculate_metrics(messy_prepared.accepted)["profit"] is not None
