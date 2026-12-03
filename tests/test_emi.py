from datetime import date

import pytest

from vspd_tools import emi


def test_post_rtp_blob_name():
    assert emi.gdx_blob(date(2025, 3, 21)) == "Datasets/Wholesale/DispatchAndPricing/GDX/2025/Pricing_20250321.gdx"


def test_archive_preference_order_matches_legacy():
    names = [f"x/2020/FP_20200106{s}.gdx" for s in ("_F_UTS", "_F", "x_F")]
    assert emi.pick_archive_file(names) == "x/2020/FP_20200106_F.gdx"
    assert emi.pick_archive_file([r"C:\d\2020\FP_20200106_F_UTS.gdx"]).endswith("_F_UTS.gdx")


def test_local_path(tmp_path):
    p = emi.local_path(tmp_path, "Datasets/Wholesale/DispatchAndPricing/GDX/2025/Pricing_20250321.gdx")
    assert p == tmp_path / "GDX" / "2025" / "Pricing_20250321.gdx"


@pytest.mark.network
def test_listing_and_archive_lookup():
    names = [n for n, _ in emi.list_blobs("Datasets/Wholesale/DispatchAndPricing/GDX/2025/")]
    assert len(names) == 365  # also exercises paging if the service pages
    assert emi.gdx_blob(date(2020, 1, 6)).endswith("FP_20200106_F.gdx")
