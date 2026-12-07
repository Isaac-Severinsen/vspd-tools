"""Download vSPD input GDX files from the Electricity Authority's EMI dataset store.

EMI datasets are public blobs in the Azure storage account ``emidatasets``, container
``publicdata`` (https://www.emi.ea.govt.nz redirects there).  Layout checked Nov 2026:

* from 1 Nov 2022:  Datasets/Wholesale/DispatchAndPricing/GDX/<YYYY>/Pricing_<YYYYMMDD>.gdx  (~40 MB/day)
* before:           Datasets/Wholesale/DispatchAndPricing/Pre1November2022Archive/GDX/<YYYY>/FP_<YYYYMMDD>*.gdx
  (pre-RTP files need vSPD 3.1.0; file-name suffixes vary, so they are found by listing)

Files are stored locally as ``<data_dir>/GDX/<YYYY>/<file name>``.  The same store can
be mirrored with AzCopy for bulk downloads, e.g.
``azcopy copy "https://emidatasets.blob.core.windows.net/publicdata/Datasets/Wholesale/DispatchAndPricing/GDX/2025/*" <dir>``.
Only the standard library is used.
"""
from __future__ import annotations

import logging
import re
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

log = logging.getLogger(__name__)

BLOB = "https://emidatasets.blob.core.windows.net/publicdata"
GDX_PREFIX = "Datasets/Wholesale/DispatchAndPricing/GDX"
ARCHIVE_PREFIX = "Datasets/Wholesale/DispatchAndPricing/Pre1November2022Archive/GDX"
RTP_START = date(2022, 11, 1)


def list_blobs(prefix: str) -> list[tuple[str, int]]:
    """(name, size in bytes) of every blob under ``prefix``; follows Azure paging markers."""
    out, marker = [], ""
    while True:
        q = {"restype": "container", "comp": "list", "prefix": prefix}
        if marker:
            q["marker"] = marker
        xml = urllib.request.urlopen(f"{BLOB}?{urllib.parse.urlencode(q)}", timeout=120).read().decode()
        names = re.findall(r"<Name>(.*?)</Name>", xml)
        sizes = [int(s) for s in re.findall(r"<Content-Length>(\d+)</Content-Length>", xml)]
        out += list(zip(names, sizes))
        marker = (re.findall(r"<NextMarker>(.*?)</NextMarker>", xml) or [""])[0]
        if not marker:
            return out


def gdx_blob(day: date) -> str:
    """Blob name of the input GDX for ``day``.  Pre-RTP days are resolved by listing."""
    ymd = day.strftime("%Y%m%d")
    if day >= RTP_START:
        return f"{GDX_PREFIX}/{day.year}/Pricing_{ymd}.gdx"
    hits = [n for n, _ in list_blobs(f"{ARCHIVE_PREFIX}/{day.year}/") if ymd in n.rsplit("/", 1)[-1]]
    if not hits:
        raise FileNotFoundError(f"no archive GDX for {day}")
    return pick_archive_file(hits)


def pick_archive_file(names: list[str]) -> str:
    """Choose among several archive files for one day, in the legacy order of preference
    (``find_file_with_date``): FP_d.gdx, FP_d_F.gdx, FP_d_F_UTS.gdx, FP_dx_F.gdx, then a/b/c."""
    base = {n.replace("\\", "/").rsplit("/", 1)[-1]: n for n in names}
    ymd = re.search(r"\d{8}", next(iter(base))).group(0)
    for f in (f"FP_{ymd}.gdx", f"FP_{ymd}_F.gdx", f"FP_{ymd}_F_UTS.gdx", f"FP_{ymd}x_F.gdx",
              f"FP_{ymd}a.gdx", f"FP_{ymd}b.gdx", f"FP_{ymd}c.gdx"):
        if f in base:
            return base[f]
    return sorted(names)[0]


def local_path(data_dir: str | Path, blob: str) -> Path:
    year, name = blob.split("/")[-2:]
    return Path(data_dir) / "GDX" / year / name


def download(day: date, data_dir: str | Path, overwrite: bool = False) -> Path:
    """Download one day's GDX (skipped if already present) and return the local path."""
    blob = gdx_blob(day)
    dest = local_path(data_dir, blob)
    if dest.exists() and not overwrite:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(".part")
    with urllib.request.urlopen(f"{BLOB}/{urllib.parse.quote(blob)}", timeout=600) as r, open(tmp, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    tmp.replace(dest)
    log.info("downloaded %s (%.1f MB)", dest.name, dest.stat().st_size / 1e6)
    return dest


def download_range(start: date, end: date, data_dir: str | Path) -> list[Path]:
    """Download every day from ``start`` to ``end`` inclusive."""
    return [download(start + timedelta(d), data_dir) for d in range((end - start).days + 1)]


def find_local(data_dir: str | Path, day: date) -> Path:
    """Local GDX for ``day`` under ``<data_dir>/GDX/<YYYY>/`` (legacy ``find_file_with_date``)."""
    folder = Path(data_dir) / "GDX" / str(day.year)
    ymd = day.strftime("%Y%m%d")
    if day >= RTP_START:
        p = folder / f"Pricing_{ymd}.gdx"
        if p.exists():
            return p
    hits = [str(p) for p in folder.glob(f"*{ymd}*.gdx")]
    if not hits:
        raise FileNotFoundError(f"no GDX for {day} in {folder}")
    return Path(pick_archive_file(hits))


# --------------------------------------------------------------------------- forecast schedules
# vSPD can only solve what a GDX holds: the RTD and PRSS cases used in final pricing.  SPD's
# forecast schedules (NRSS, NRSL: non-response, short and long; PRSS, PRSL: price-responsive) are
# published as prices, one zip per day, one CSV per run: node, date, TP, price, run time, ...
FORECAST_PREFIX = "Datasets/Wholesale/ForecastPrices"
SCHEDULES = ("NRSS", "NRSL", "PRSS", "PRSL")


def forecast_prices(schedule: str, day: date, data_dir: str | Path):
    """Published prices of SPD forecast ``schedule`` runs made on ``day`` (downloaded once to
    ``<data_dir>/Forecast/``): Node, Date, Period, Price, RunTime; one row per run, node and TP."""
    import zipfile

    import pandas as pd

    if schedule not in SCHEDULES:
        raise ValueError(f"schedule must be one of {SCHEDULES}")
    name = f"{schedule}{day:%Y%m%d}.zip"
    dest = Path(data_dir) / "Forecast" / schedule / name
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(f"{BLOB}/{FORECAST_PREFIX}/{schedule}/{day.year}/{name}", dest)
    cols = ["Node", "Date", "TP", "Price", "RunTime"]
    with zipfile.ZipFile(dest) as z:
        df = pd.concat([pd.read_csv(z.open(n), header=None, usecols=range(5), names=cols) for n in z.namelist()],
                       ignore_index=True)
    return df.assign(Date=pd.to_datetime(df.Date, dayfirst=True), RunTime=pd.to_datetime(df.RunTime, dayfirst=True),
                     Period="TP" + df.TP.astype(str)).drop(columns="TP")[["Node", "Date", "Period", "Price", "RunTime"]]


CLEARED_PREFIX = "Datasets/Wholesale/DispatchAndPricing/ClearedOffers"
CLEARED_ARCHIVE = "Datasets/Wholesale/DispatchAndPricing/Pre1November2022Archive/ClearedOffers"


def _cleared_blob(day: date) -> str:
    """Archive file names vary (``_Cleared_Offers.csv``, ``..._F.csv``) and some days are
    missing (May-Dec 2021), so before 1 Nov 2022 the file is found by listing."""
    if day >= RTP_START:
        return f"{CLEARED_PREFIX}/{day.year}/{day:%Y%m%d}_ClearedOffers.csv"
    folder = "2022" if day.year == 2022 else f"2009-2021/{day.year}"
    hits = sorted(n for n, _ in list_blobs(f"{CLEARED_ARCHIVE}/{folder}/{day:%Y%m%d}"))
    if not hits:
        raise FileNotFoundError(f"no cleared offers for {day} in the EMI archive")
    return hits[0]


# archive columns (2009-2021 and 2022 layouts) -> the post-RTP names
ARCHIVE_COLUMNS = {"PointOfConnection": "PointOfConnectionCode", "Unit": "UnitCode", "Trader": "ParticipantCode",
                   "Type": "OfferType", "ClearedEnergy (MW)": "ClearedGenerationMegawatts",
                   "ClearedEnergyMegawatts": "ClearedGenerationMegawatts",
                   "ClearedFIR (MW)": "ClearedFIRMegawatts", "ClearedSIR (MW)": "ClearedSIRMegawatts"}


def cleared_offers(day: date, data_dir: str | Path, case_type: str = "RTD"):
    """SPD's dispatch for ``day`` (downloaded once to ``<data_dir>/ClearedOffers/``): CaseID,
    Offer ('<POC> <unit>', as in the GDX), Trader, Generation (MW), FIR (MW), SIR (MW).

    Before 1 Nov 2022 it is final pricing per trading period (``case_type`` does not apply):
    CaseID is the TP label, as in :class:`vspd_tools.pre_rtp.PreRTPInputs`, and an offer's energy
    and reserve rows (types ENOF, PLRO, TWRO) are added up."""
    import pandas as pd

    blob = _cleared_blob(day)
    dest = Path(data_dir) / "ClearedOffers" / blob.rsplit("/", 1)[1]
    if not dest.exists():
        dest.parent.mkdir(parents=True, exist_ok=True)
        urllib.request.urlretrieve(f"{BLOB}/{blob}", dest)
    c = pd.read_csv(dest, dtype={"CaseID": str}).rename(columns=ARCHIVE_COLUMNS)
    poc = c.PointOfConnectionCode  # 2009-2021: the whole offer name
    c = c.assign(Offer=poc + " " + c.UnitCode if "UnitCode" in c else poc)
    cols = ["CaseID", "Offer", "ParticipantCode", "ClearedGenerationMegawatts", "ClearedFIRMegawatts", "ClearedSIRMegawatts"]
    if day >= RTP_START:
        c = c[c.CaseTypeCode == case_type][cols]
    else:
        c = c.assign(CaseID="TP" + c.TradingPeriod.astype(str)).fillna({"ClearedFIRMegawatts": 0, "ClearedSIRMegawatts": 0})
        gen = c[c.OfferType == "ENOF"][["CaseID", "Offer"]]
        c = c.groupby(cols[:3], as_index=False)[cols[3:]].sum().merge(gen)
    return pd.DataFrame({"CaseID": c.CaseID, "Offer": c.Offer,
                         "Trader": c.ParticipantCode, "Generation (MW)": c.ClearedGenerationMegawatts,
                         "FIR (MW)": c.ClearedFIRMegawatts.fillna(0), "SIR (MW)": c.ClearedSIRMegawatts.fillna(0)})
