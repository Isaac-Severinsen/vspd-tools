"""Days before 1 Nov 2022 (vSPD 3.1.0): override translation, no GAMS needed."""
from datetime import date

import pandas as pd
import pytest

from vspd_tools import BranchOutage, DemandChange, OfferChange, OfferParameterChange, emi, pre_rtp

TPS = ["TP1", "TP2", "TP3"]


def _translate(*changes):
    recs = {}
    for ch in changes:
        recs.update(ch.override_records(None))
    return pre_rtp.override_records(recs, TPS)


def test_demand_increment_for_all_becomes_every_tp():
    r = _translate(DemandChange("OTA2201", 50))["demandOverrides"]
    assert r.values.tolist() == [[tp, "OTA2201", "increment", 50.0] for tp in TPS]


def test_offer_tranche_puts_block_before_component_with_3_1_labels():
    r = _translate(OfferChange("WKM2201 WKM0", 1, price=0.0, mw=150, period="TP2"))["energyOfferOverrides"]
    assert r.values.tolist() == [["TP2", "WKM2201 WKM0", "t1", "i_GenerationMWOffer", 150.0],
                                 ["TP2", "WKM2201 WKM0", "t1", "i_GenerationMWOfferPrice", 0.0]]


def test_offer_parameter_label():
    r = _translate(OfferParameterChange("WWD1102 WWD0", "potentialMW", 10, "TP1"))["offerParameterOverrides"]
    assert r.values.tolist() == [["TP1", "WWD1102 WWD0", "i_PotentialMW", 10.0]]


def test_branch_overrides_go_to_the_gdx_and_others_raise():
    assert _translate(BranchOutage("ARI_HAM1.1")) == {}  # written into the GDX copy (apply_overrides)
    assert "branch_parameter_overrides" in pre_rtp.IN_GDX
    with pytest.raises(ValueError, match="no such override"):
        pre_rtp.override_records({"bid_parameter_overrides": pd.DataFrame([["All", "B", "dispatchable", 1.0]])}, TPS)
    with pytest.raises(ValueError, match="negative"):
        _translate(OfferChange("WKM2201 WKM0", 1, price=-5.0))
    bad = pd.DataFrame([["All", "OTA2201", "Conforming", "increment", 5.0]])
    with pytest.raises(ValueError, match="load types"):
        pre_rtp.override_records({"demand_overrides": bad}, TPS)


def test_labels_ignore_case():
    s = pd.Series(["i_branchFixedLosses", "i_BranchFixedLosses", "BEN2201"])
    assert pre_rtp._to_5x(s, pre_rtp.BRANCH_PARAMETERS).tolist() == ["fixedLosses", "fixedLosses", "BEN2201"]
    assert len(pre_rtp.OVERRIDE_SYMBOLS) == 11  # vSPDoverrides.gms (3.1.0) $loads eleven symbols


ARCHIVE_2009 = """Date,TradingPeriod,Island,PointOfConnection,Trader,Type,ClearedEnergy (MW),ClearedFIR (MW),ClearedSIR (MW)
2020-01-06,1,NI,ARI1101 ARI0,MRPL,ENOF,21.000,.000,.000
2020-01-06,1,NI,ARI1101 ARI0,MRPL,PLRO,.000,1.000,1.995
2020-01-06,1,NI,BOB1101,CNTP,ILRO,.000,1.273,2.925
"""
ARCHIVE_2022 = """ParticipantCode,OfferType,PointOfConnection,Unit,Island,TradingDate,TradingPeriod,ClearedEnergyMegawatts,ClearedFIRMegawatts,ClearedSIRMegawatts
CNIR,ENOF,BPE0331,TWF0,NI,2022-06-15,2,24.948,0,0
"""


@pytest.mark.parametrize("day, name, text, row", [
    (date(2020, 1, 6), "20200106_Cleared_Offers.csv", ARCHIVE_2009, ["TP1", "ARI1101 ARI0", "MRPL", 21.0, 1.0, 1.995]),
    (date(2022, 6, 15), "20220615_ClearedOffers_F.csv", ARCHIVE_2022, ["TP2", "BPE0331 TWF0", "CNIR", 24.948, 0.0, 0.0])])
def test_archived_cleared_offers_by_tp(tmp_path, monkeypatch, day, name, text, row):
    (tmp_path / "ClearedOffers").mkdir()
    (tmp_path / "ClearedOffers" / name).write_text(text)
    monkeypatch.setattr(emi, "list_blobs", lambda prefix: [(f"{prefix}/{name}", 1)])
    c = emi.cleared_offers(day, tmp_path)
    assert c.values.tolist() == [row]  # energy and reserve rows of one offer added; IL offers left out
