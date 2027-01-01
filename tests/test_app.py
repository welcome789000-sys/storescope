"""Run the real Streamlit app headless, so a broken page fails the tests."""

from pathlib import Path

from streamlit.testing.v1 import AppTest

APP = Path(__file__).resolve().parents[1] / "app.py"


def test_app_renders_with_sample_data():
    app = AppTest.from_file(str(APP), default_timeout=120)
    app.run()
    assert not app.exception
    titles = [item.value for item in app.title]
    assert "StoreScope" in titles


def test_app_offers_column_mapping_for_every_field():
    app = AppTest.from_file(str(APP), default_timeout=120)
    app.run()
    assert not app.exception
    labels = [box.label for box in app.selectbox]
    assert any("تاريخ الطلب" in label for label in labels)
    assert any("سعر الوحدة" in label for label in labels)


def test_app_reports_duplicates_and_missing_cost_from_the_messy_file():
    app = AppTest.from_file(str(APP), default_timeout=120)
    app.run()
    app.radio[0].set_value("ملف تجريبي فيه أخطاء شائعة").run()
    assert not app.exception
    tables = [frame.value for frame in app.dataframe]
    quality = [table for table in tables if "البند" in getattr(table, "columns", [])]
    assert quality, "quality report table not rendered"
    counts = dict(zip(quality[0]["البند"], quality[0]["العدد"]))
    assert counts["صفوف مكررة أُزيلت"] == 1
    assert counts["صفوف بلا تكلفة"] == 1
