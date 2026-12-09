import pandas as pd
import pytest

from vspd_tools.gdx import BID_RESIDUAL_MW, BID_SYMBOLS, add_bid_mw, scale_node_bids


def _recs():
    """Two cases; node N has two retailer bids in c2 only (like an NCL node in a PRSS case)."""
    bn = [("c1", "t1", "S X", "S X"), ("c2", "t2", "N_R1", "N"), ("c2", "t2", "N_R2", "N")]
    eb = [("c1", "t1", "S X", "t1", "limitMW", 5.0), ("c1", "t1", "S X", "t1", "price", 100.0),
          ("c2", "t2", "N_R1", "t1", "limitMW", 30.0), ("c2", "t2", "N_R1", "t1", "price", 5000.0),
          ("c2", "t2", "N_R2", "t1", "limitMW", 10.0), ("c2", "t2", "N_R2", "t1", "price", 2000.0)]
    return {
        "i_dateTimeBidNode": pd.DataFrame(bn, columns=BID_SYMBOLS["i_dateTimeBidNode"]),
        "i_dateTimeBidTrader": pd.DataFrame([(a, b, c, "T") for a, b, c, _ in bn],
                                            columns=BID_SYMBOLS["i_dateTimeBidTrader"]),
        "i_dateTimeBidParameter": pd.DataFrame([(a, b, c, "dispatchable", 1.0) for a, b, c, _ in bn],
                                               columns=BID_SYMBOLS["i_dateTimeBidParameter"]),
        "i_dateTimeEnergyBid": pd.DataFrame(eb, columns=BID_SYMBOLS["i_dateTimeEnergyBid"]),
    }


def _eb(recs, bid):
    e = recs["i_dateTimeEnergyBid"]
    return e[e.bd == bid].set_index(["ca", "dt", "blk", "cmp"])["value"].to_dict()


CASE2 = pd.DataFrame({"ca": ["c2"], "dt": ["t2"]})


def test_add_bid_creates_all_four_symbols():
    out = add_bid_mw(_recs(), CASE2, "N_VSPDT", "N", "VSPDT", 20.0, 999999.0)
    assert _eb(out, "N_VSPDT") == {("c2", "t2", "t1", "limitMW"): 20.0, ("c2", "t2", "t1", "price"): 999999.0}
    assert out["i_dateTimeBidNode"].query("bd == 'N_VSPDT'")[["ca", "n"]].values.tolist() == [["c2", "N"]]
    assert out["i_dateTimeBidTrader"].query("bd == 'N_VSPDT'").trdr.tolist() == ["VSPDT"]
    assert out["i_dateTimeBidParameter"].query("bd == 'N_VSPDT'")[["par", "value"]].values.tolist() == [
        ["dispatchable", 1.0]]
    for s in ("i_dateTimeBidNode", "i_dateTimeEnergyBid"):  # existing bids untouched
        assert len(out[s]) == len(_recs()[s]) + (1 if s.endswith("Node") else 2)


def test_add_bid_twice_adds_mw():
    out = add_bid_mw(_recs(), CASE2, "N_VSPDT", "N", "VSPDT", 20.0, 999999.0)
    out = add_bid_mw(out, CASE2, "N_VSPDT", "N", "VSPDT", 5.0, 999999.0)
    assert _eb(out, "N_VSPDT")[("c2", "t2", "t1", "limitMW")] == 25.0
    assert (out["i_dateTimeBidNode"].bd == "N_VSPDT").sum() == 1


def test_add_bid_rejects_other_node_or_price():
    with pytest.raises(ValueError, match="node"):
        add_bid_mw(_recs(), CASE2, "N_R1", "M", "T", 1.0, 5000.0)
    with pytest.raises(ValueError, match="price"):
        add_bid_mw(_recs(), CASE2, "N_R1", "N", "T", 1.0, 1.0)


def test_scale_node_bids_proportionally():
    out, short = scale_node_bids(_recs(), CASE2, "N", -20.0)  # 40 MW -> 20 MW
    assert short == 0
    assert _eb(out, "N_R1")[("c2", "t2", "t1", "limitMW")] == pytest.approx(15.0)
    assert _eb(out, "N_R2")[("c2", "t2", "t1", "limitMW")] == pytest.approx(5.0)
    assert _eb(out, "N_R1")[("c2", "t2", "t1", "price")] == 5000.0
    assert _eb(out, "S X") == _eb(_recs(), "S X")


def test_scale_node_bids_keeps_a_residual_and_reports_shortfall():
    # bids cut to 0 MW would make vSPD use node demand + the override again (negative load)
    out, short = scale_node_bids(_recs(), CASE2, "N", -50.0)
    assert short == pytest.approx(10.0)
    left = _eb(out, "N_R1")[("c2", "t2", "t1", "limitMW")] + _eb(out, "N_R2")[("c2", "t2", "t1", "limitMW")]
    assert left == pytest.approx(BID_RESIDUAL_MW)


def test_pnode_records_copy_host_buses_and_factors():
    from vspd_tools.gdx import pnode_records

    nb = pd.DataFrame([("c1", "t1", "H", "5"), ("c1", "t1", "X", "6"), ("c2", "t2", "H", "5")],
                      columns=["ca", "dt", "n", "b"])
    af = nb.assign(value=[1.0, 1.0, 1.0])
    out = pnode_records({"i_dateTimeNodeBus": nb, "i_dateTimeNodeBusAllocationFactor": af}, "H DR", "H")
    new = out["i_dateTimeNodeBusAllocationFactor"].query("n == 'H DR'")
    assert new[["ca", "dt", "b", "value"]].values.tolist() == [["c1", "t1", "5", 1.0], ["c2", "t2", "5", 1.0]]
    with pytest.raises(ValueError, match="already exists"):
        pnode_records(out, "H DR", "H")
    with pytest.raises(ValueError, match="host"):
        pnode_records({"i_dateTimeNodeBus": nb, "i_dateTimeNodeBusAllocationFactor": af}, "Z DR", "Z")


def test_add_offer_records_writes_four_symbols_in_every_case():
    from vspd_tools.gdx import OFFER_SYMBOLS, add_offer_records

    empty = {s: pd.DataFrame(columns=c) for s, c in OFFER_SYMBOLS.items()}
    params = pd.DataFrame([("c1", "t1", "dispatchable", 1.0), ("c2", "t2", "dispatchable", 1.0)],
                          columns=["ca", "dt", "par", "value"])
    out = add_offer_records(empty, "X NEW", "X NEW", "VSPDT", params, [(20, 0.0), (10, 50.0)])
    assert out["i_dateTimeOfferNode"].values.tolist() == [["c1", "t1", "X NEW", "X NEW"], ["c2", "t2", "X NEW", "X NEW"]]
    eo = out["i_dateTimeEnergyOffer"]
    assert len(eo) == 8 and eo.query("ca == 'c2' and blk == 't2' and cmp == 'price'").value.item() == 50.0
    with pytest.raises(ValueError, match="already exists"):
        add_offer_records(out, "X NEW", "X NEW", "VSPDT", params, [(1, 1)])
