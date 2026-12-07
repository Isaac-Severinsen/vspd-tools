"""Days before 1 Nov 2022 (vSPD 3.1.0): override translation, no GAMS needed."""
import pandas as pd
import pytest

from vspd_tools import BranchOutage, DemandChange, OfferChange, OfferParameterChange, legacy

TPS = ["TP1", "TP2", "TP3"]


def _translate(*changes):
    recs = {}
    for ch in changes:
        recs.update(ch.override_records(None))
    return legacy.override_records(recs, TPS)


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


def test_what_3_1_cannot_do_raises():
    with pytest.raises(ValueError, match="no such override"):
        _translate(BranchOutage("ARI_HAM1.1"))
    with pytest.raises(ValueError, match="negative"):
        _translate(OfferChange("WKM2201 WKM0", 1, price=-5.0))
    bad = pd.DataFrame([["All", "OTA2201", "Conforming", "increment", 5.0]])
    with pytest.raises(ValueError, match="load types"):
        legacy.override_records({"demand_overrides": bad}, TPS)


def test_labels_map_back_to_5x_names():
    assert legacy.LABELS["i_BidMW"] == legacy.LABELS["i_GenerationMWOffer"] == "limitMW"
    assert legacy.LABELS["i_WindOffer"] == "isIG"
    assert len(legacy.OVERRIDE_SYMBOLS) == 11  # vSPDoverrides.gms (3.1.0) $loads eleven symbols
