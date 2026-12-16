"""
mangrove_core.py  -  processing engine for the Mangrove Height & Biomass Tool
=============================================================================

INPUTS   DSM, DTM, NDVI  (GeoTIFF, projected CRS in metres, any resolution,
         e.g. DSM/DTM 10 cm and NDVI 2 cm from a drone).  No field data needed.
         Optional: GNDVI, NDRE  -> extra predictors + swipe layers

STEPS    1. Resample all rasters to one common grid
              DSM -> maximum (keeps tree tops), DTM & NDVI -> average
         2. CHM = DSM - DTM
         3. Mangrove = NDVI >= threshold AND CHM >= minimum height
         4. Predictors per biomass cell (cell = field-plot size)
         5. Biomass (AGB, Mg/ha) from CHM + NDVI:
              AGB = a * H^b * canopy cover
              H     = mean canopy height of mangrove in the cell (from CHM)
              cover = share of the cell that is mangrove (from NDVI + CHM)
              default a = 2.248, b = 1.81  (Suwa et al. 2021, common model for
              Asian mangroves: ln AGB = 0.81 + 1.81 ln H)
         6. Carbon stocks (mangrove_carbon.py): AGC, root carbon, optional soil
            carbon, CO2e  -> separate carbon deliverables
         7. GeoTIFFs + map images + summary

OUTPUTS  CHM.tif, Mangrove_area.tif, AGB.tif, Predictors.tif,
         Map_CHM.png, Map_Mangrove.png, Map_Biomass.png, Map_Overview.png,
         Summary.txt, and on request Mangrove_Report.pdf + Mangrove_Results.xlsx
CARBON   Carbon.tif, Map_Carbon.png, Map_CO2e.png, Map_Carbon_Pools.png,
         Carbon_Summary.txt, and on request Mangrove_Carbon_Report.pdf +
         Mangrove_Carbon_Results.xlsx   (see mangrove_carbon.py)
VIEWER   draw_map()   - single maps;  draw_swipe() - two-layer swipe comparison
"""

import os
import sys
import warnings
import numpy as np

COMPANY = "Autonomous Pioneer"


def asset(name):
    """Path to a bundled file (logo etc.) - works from source and inside the .exe."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(base, name)
    return path if os.path.isfile(path) else None


def _logo(fig, rect):
    """Place the company logo on a figure at rect = [left, bottom, width, height]."""
    p = asset("logo.png")
    if not p:
        return
    import matplotlib.image as mpimg
    ax = fig.add_axes(rect)
    ax.imshow(mpimg.imread(p)); ax.axis("off")
    ax.set_anchor("C")

NODATA = -9999.0

PREDICTORS = [
    "chm_mean",    # mean canopy height of mangrove pixels in the cell (m)
    "chm_max",     # tallest canopy in the cell (m)
    "chm_p90",     # 90th percentile height = robust top height (m)
    "chm_std",     # height variability / canopy structure (m)
    "cover",       # fraction of the cell covered by mangrove (0-1)
    "ndvi_mean",   # mean NDVI of mangrove pixels
    "dtm_mean",    # ground elevation = tidal-inundation proxy (m)
    "chm_x_ndvi",  # height x greenness
]

# Plain-language description of every predictor (used in Excel and report)
#   key: (column title, unit, what it is, how it is calculated, why it matters)
PREDICTOR_INFO = {
    "chm_mean": ("Mean canopy height", "m", "Average height of the mangrove trees in the cell",
                 "Mean of CHM pixels that are mangrove", "Taller forests hold more wood"),
    "chm_max": ("Maximum canopy height", "m", "Height of the tallest tree in the cell",
                "Maximum CHM value among mangrove pixels", "Shows mature / emergent trees"),
    "chm_p90": ("Top canopy height (P90)", "m", "Height that 90% of the canopy is below",
                "90th percentile of mangrove CHM pixels", "Robust 'top height'; strongest biomass link"),
    "chm_std": ("Height variability", "m", "How uneven the canopy surface is",
                "Standard deviation of mangrove CHM pixels", "Mixed-age or gappy stands differ in biomass"),
    "cover": ("Canopy cover", "%", "Share of the cell covered by mangrove canopy",
              "Mangrove pixels / all pixels in the cell x 100", "Half-covered cell = about half the biomass"),
    "ndvi_mean": ("Mean NDVI", "index (-1 to 1)", "Greenness / leaf density of the mangrove",
                  "Mean NDVI of mangrove pixels", "Dense healthy canopy has more leaves and wood"),
    "dtm_mean": ("Ground elevation", "m", "Height of the ground surface (from DTM)",
                 "Mean DTM of all pixels in the cell", "Controls tidal flooding, which shapes tree growth"),
    "chm_x_ndvi": ("Height x NDVI", "m x index", "Combined height and greenness",
                   "Mean canopy height x Mean NDVI", "Tall AND dense stands have the most biomass"),
    "gndvi_mean": ("Mean GNDVI", "index (-1 to 1)", "Green NDVI: chlorophyll content of the canopy",
                   "Mean GNDVI of mangrove pixels", "Healthier, leafier canopy - less saturated than NDVI"),
    "ndre_mean": ("Mean NDRE", "index (-1 to 1)", "Red-edge index: canopy vigour / nitrogen",
                  "Mean NDRE of mangrove pixels", "Sensitive in dense canopy where NDVI saturates"),
}

# optional extra index inputs (user may leave them empty)
OPTIONAL_INDICES = {"GNDVI": "gndvi_mean", "NDRE": "ndre_mean"}
PREDICTOR_SOURCE = {"chm_mean": "DSM, DTM", "chm_max": "DSM, DTM", "chm_p90": "DSM, DTM",
                    "chm_std": "DSM, DTM", "cover": "DSM, DTM, NDVI", "ndvi_mean": "NDVI",
                    "dtm_mean": "DTM", "chm_x_ndvi": "DSM, DTM, NDVI",
                    "gndvi_mean": "GNDVI", "ndre_mean": "NDRE"}

DEFAULTS = dict(ndvi_thr=0.30, min_height=1.0, max_height=60.0,
                cell_size=20.0, proc_res=0.5, agb_a=2.248, agb_b=1.81)

EQUATION_SOURCE = ("Suwa et al. (2021), Estuarine, Coastal and Shelf Science 248: 106937 - "
                   "common height-biomass model for Asian mangroves (ln AGB = 0.81 + 1.81 ln H)")

# which predictors go into the biomass equation
USED_IN_EQUATION = {"chm_mean", "cover"}


# =============================================================================
# 1. READ + ALIGN  (needs rasterio)
# =============================================================================
def inspect_index(sample, name, count=1, dtype="float32", declared_nodata=None, log=print):
    """
    Look at a sample of an index raster (NDVI / GNDVI / NDRE) BEFORE resampling.
    Returns (nodata_value_or_None, scale) so hidden NoData can be excluded and
    0-10000 scaled values converted. Raises a clear error for unusable files.
    """
    v = sample[np.isfinite(sample)].astype("float64")
    if declared_nodata is not None:
        v = v[v != declared_nodata]
    if v.size == 0:
        raise ValueError(f"{name}: the file contains no valid values.")
    p1, p50, p99 = np.percentile(v, [1, 50, 99])
    info = (f"{name}: {count} band(s), {dtype}, min {v.min():g}, median {p50:g}, "
            f"max {v.max():g}, NoData = {declared_nodata}")
    log("  " + info)

    if count >= 3 and str(dtype) == "uint8":
        raise ValueError(
            f"{name} is a COLOURED picture (RGB, 0-255), not index values.\n\n"
            f"Colours cannot be converted back to {name} numbers. Please export the "
            f"{name} again as a single-band GeoTIFF with real values (-1 to +1):\n"
            f"  Agisoft: File > Export > Export Orthomosaic > Raster transform = "
            f"'Index value' (NOT 'Index color')\n"
            f"  Pix4D: Index Calculator -> export index values (not the coloured map)\n"
            f"  QGIS: Raster Calculator (NIR-Red)/(NIR+Red) -> Float32\n\n" + info)

    inside = (v >= -1.01) & (v <= 1.01)
    frac_in = inside.mean()
    if frac_in >= 0.5:
        out = v[~inside]
        if out.size:
            vals, cnt = np.unique(out, return_counts=True)
            nd = float(vals[cnt.argmax()])
            log(f"  {name}: {out.size / v.size * 100:.1f}% of pixels outside -1..1 "
                f"(mostly {nd:g}) -> treated as NoData")
            return (nd if cnt.max() >= 0.5 * out.size else None), 1.0
        return None, 1.0
    if p99 > 255 and v.max() <= 20000 and p1 >= -20000:
        log(f"  {name} looks scaled 0-10000 -> divided by 10000")
        return None, 1e-4
    raise ValueError(
        f"{name} values are not -1..+1 index values (they look like an 8-bit 0-255 "
        f"stretched image).\n\nPlease export the {name} as a single-band GeoTIFF with "
        f"real values (-1 to +1).\n  Agisoft: File > Export > Export Orthomosaic > "
        f"Raster transform = 'Index value'\n\n" + info)


def read_aligned(dsm_path, dtm_path, ndvi_path, proc_res, log=print, extra_paths=None):
    """extra_paths: optional {"GNDVI": path, "NDRE": path}. They are resampled onto the
    same grid but do not shrink the processing area (NaN where they have no data)."""
    import rasterio
    from rasterio.vrt import WarpedVRT
    from rasterio.enums import Resampling
    from rasterio.transform import from_origin
    from rasterio.warp import transform_bounds

    with rasterio.open(dsm_path) as s:
        if s.crs is None:
            raise ValueError("DSM has no coordinate system (CRS).")
        if s.crs.is_geographic:
            raise ValueError("Inputs are in degrees. Please reproject DSM, DTM and "
                             "NDVI to a metric CRS (e.g. UTM) first.")
        crs, native = s.crs, abs(s.transform.a)
        L, B, R, T = s.bounds
        log(f"  DSM  pixel = {native * 100:.1f} cm")

    for p, name in ((dtm_path, "DTM"), (ndvi_path, "NDVI")):
        with rasterio.open(p) as s:
            if s.crs is None:
                raise ValueError(f"{name} has no coordinate system (CRS).")
            l, b, r, t = transform_bounds(s.crs, crs, *s.bounds)
            log(f"  {name} pixel = {abs(s.transform.a) * 100:.1f} cm")
        L, B, R, T = max(L, l), max(B, b), min(R, r), min(T, t)
    if R <= L or T <= B:
        raise ValueError("DSM, DTM and NDVI do not overlap.")

    res = max(float(proc_res or native), native)
    W, H = int((R - L) // res), int((T - B) // res)
    tr = from_origin(L, T, res, res)
    gb = W * H * 4 * 10 / 1e9
    log(f"  Overlap of the 3 rasters: {(R - L):,.1f} m x {(T - B):,.1f} m "
        f"= {(R - L) * (T - B) / 1e4:,.2f} ha (rectangle, incl. any NoData)")
    log(f"  Processing grid {W} x {H} px at {res * 100:.0f} cm (~{gb:.1f} GB RAM)")
    if gb > 6:
        log("  WARNING: very large. If it crashes, increase Processing resolution.")

    def _read(path, rs, name, index=False):
        with rasterio.open(path) as s:
            nodata, scale = s.nodata, 1.0
            if index:
                k = max(1, int(np.ceil(max(s.width, s.height) / 1500)))
                smp = s.read(1, out_shape=(max(1, s.height // k), max(1, s.width // k)),
                             resampling=Resampling.nearest).astype("float64")
                if s.nodata is not None:
                    smp = np.where(smp == s.nodata, np.nan, smp)
                nd, scale = inspect_index(smp, name, s.count, s.dtypes[0], s.nodata, log)
                if nd is not None:
                    nodata = nd
            with WarpedVRT(s, crs=crs, transform=tr, width=W, height=H, resampling=rs,
                           src_nodata=nodata, nodata=nodata) as v:
                a = v.read(1, masked=True).astype("float32").filled(np.nan)
        if scale != 1.0:
            a = a * scale
        log(f"  {name} resampled ({rs.name})")
        return a

    dsm = _read(dsm_path, Resampling.max, "DSM")
    dtm = _read(dtm_path, Resampling.average, "DTM")
    ndvi = _read(ndvi_path, Resampling.average, "NDVI", index=True)
    extra = {}
    for name, path in (extra_paths or {}).items():
        if path:
            with rasterio.open(path) as s:
                if s.crs is None:
                    raise ValueError(f"{name} has no coordinate system (CRS).")
                log(f"  {name} pixel = {abs(s.transform.a) * 100:.1f} cm")
            extra[name] = _read(path, Resampling.average, name, index=True)
    return dsm, dtm, ndvi, res, (L, T), crs, extra


def write_tif(path, arrays, crs, x0, y0, res, names=None):
    import rasterio
    from rasterio.transform import from_origin
    if isinstance(arrays, np.ndarray):
        arrays = [arrays]
    h, w = arrays[0].shape
    with rasterio.open(path, "w", driver="GTiff", height=h, width=w,
                       count=len(arrays), dtype="float32", crs=crs,
                       transform=from_origin(x0, y0, res, res),
                       nodata=NODATA, compress="deflate") as d:
        for i, a in enumerate(arrays, 1):
            d.write(np.where(np.isfinite(a), a, NODATA).astype("float32"), i)
            if names:
                d.set_band_description(i, names[i - 1])


# =============================================================================
# 2-5. PROCESSING  (pure numpy - no file access)
# =============================================================================
def clean_elevation(a, name, log=print):
    """Undeclared NoData (e.g. -9999, -32768, -3.4e38) -> NaN."""
    bad = np.isfinite(a) & ((a < -500) | (a > 9000))
    if bad.any():
        log(f"  {name}: {bad.mean() * 100:.1f}% pixels had NoData-type values "
            f"(e.g. {a[bad].flat[0]:g}) - ignored")
        a = np.where(bad, np.nan, a)
    return a


def clean_ndvi(a, log=print, name="NDVI"):
    """Index must be -1..1. Rescale 0-10000 integer index; drop NoData values."""
    a = np.where(np.isfinite(a) & ((a < -500) | (a > 20000)), np.nan, a)
    fin = a[np.isfinite(a)]
    if fin.size and np.mean((fin >= -1.01) & (fin <= 1.01)) < 0.99:
        _, scale = inspect_index(fin[::max(1, fin.size // 2_000_000)], name, log=lambda m: None)
        if scale != 1.0:
            log(f"  {name} looks scaled 0-10000 -> divided by 10000")
            a = a * scale
    out = (a < -1.01) | (a > 1.01)
    if np.any(out & np.isfinite(a)):
        a = np.where(out, np.nan, a)
    return a.astype("float32")


def compute_chm(dsm, dtm, max_height=60.0):
    chm = dsm - dtm
    chm = np.where(chm < 0, 0.0, chm)
    chm = np.where(chm > max_height, np.nan, chm)
    return chm.astype("float32")


def mangrove_mask(chm, ndvi, ndvi_thr=0.3, min_height=1.0):
    ok = np.isfinite(chm) & np.isfinite(ndvi)
    return ok & (ndvi >= ndvi_thr) & (chm >= min_height)


def build_predictors(chm, ndvi, dtm, mask, f, extra=None):
    f = max(int(f), 1)
    H, W = chm.shape
    h, w = H // f, W // f
    if h == 0 or w == 0:
        raise ValueError("Biomass cell size is larger than the whole image.")

    def blk(a):
        return a[:h * f, :w * f].reshape(h, f, w, f).transpose(0, 2, 1, 3).reshape(h, w, f * f)

    m = blk(mask)
    c = np.where(m, blk(chm), np.nan)
    n = np.where(m, blk(ndvi), np.nan)
    g = blk(dtm)
    cover = m.mean(axis=2)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        p = {"chm_mean": np.nanmean(c, 2), "chm_max": np.nanmax(c, 2),
             "chm_p90": np.nanpercentile(c, 90, axis=2), "chm_std": np.nanstd(c, 2),
             "cover": cover, "ndvi_mean": np.nanmean(n, 2), "dtm_mean": np.nanmean(g, 2)}
        for name, arr in (extra or {}).items():
            p[OPTIONAL_INDICES[name]] = np.nanmean(np.where(m, blk(arr), np.nan), 2)
    p["chm_x_ndvi"] = p["chm_mean"] * p["ndvi_mean"]
    return {k: np.where(cover > 0, v, np.nan) for k, v in p.items()}


def process(dsm, dtm, ndvi, res, origin, ndvi_thr, min_height, max_height,
            cell_size, agb_a=2.248, agb_b=1.81, log=print, extra=None,
            cf_ag=0.451, rs_ratio=0.29, cf_bg=0.39, soc_stock=0.0, **_):
    """
    Core calculation on in-memory arrays.
    Returns a result dict used for maps, files and the summary.
    """
    x0, y0 = origin
    dsm = clean_elevation(dsm, "DSM", log)
    dtm = clean_elevation(dtm, "DTM", log)
    ndvi = clean_ndvi(ndvi, log)
    extra = {k: clean_ndvi(v, log, k) for k, v in (extra or {}).items() if v is not None}
    valid = np.isfinite(dsm) & np.isfinite(dtm) & np.isfinite(ndvi)
    site_ha = float(valid.sum() * res * res / 1e4)
    log(f"  Site area with valid DSM + DTM + NDVI = {site_ha:,.2f} ha")
    if site_ha == 0:
        raise ValueError("No pixel has valid DSM, DTM and NDVI together. "
                         "Check that the three rasters cover the same area.")

    log("Step 2/5  Canopy Height Model: CHM = DSM - DTM")
    chm = compute_chm(dsm, dtm, max_height)

    log("Step 3/5  Mapping mangrove area")
    mask = mangrove_mask(chm, ndvi, ndvi_thr, min_height)
    if not mask.any():
        raise ValueError("No mangrove found. Lower the NDVI threshold or check inputs.")
    area_ha = float(mask.sum() * res * res / 1e4)
    log(f"  Mangrove area = {area_ha:,.2f} ha ({area_ha / site_ha * 100:.0f}% of site)")

    log("Step 4/5  Building predictors")
    f = max(int(round(cell_size / res)), 1)
    cell = f * res
    pred = build_predictors(chm, ndvi, dtm, mask, f, extra)
    pred_names = PREDICTORS + [OPTIONAL_INDICES[k] for k in OPTIONAL_INDICES if k in extra]
    if extra:
        log(f"  Extra predictors from: {', '.join(extra)}")

    log("Step 5/5  Biomass from CHM + NDVI:  AGB = a x H^b x cover")
    agb = agb_a * np.power(pred["chm_mean"], agb_b) * pred["cover"]
    method = (f"AGB = {agb_a:g} x H^{agb_b:g} x canopy cover "
              "(H = mean canopy height from CHM; cover = mangrove share from NDVI + CHM)")
    log(f"  a = {agb_a:g}, b = {agb_b:g}")

    cell_ha = cell * cell / 1e4
    total = float(np.nansum(agb) * cell_ha)
    hm = np.where(mask, chm, np.nan)
    stats = {
        "Site area (valid data)": f"{site_ha:,.2f} ha",
        "Mangrove area": f"{area_ha:,.2f} ha ({area_ha / site_ha * 100:.0f}% of site)",
        "Mean canopy height": f"{np.nanmean(hm):.2f} m",
        "Max canopy height": f"{np.nanmax(hm):.2f} m",
        "Mean biomass": f"{np.nanmean(agb):,.1f} Mg/ha",
        "Total biomass": f"{total:,.1f} t",
    }

    # light-weight copies of every layer for the swipe viewer (fine grid layers
    # are thinned to <=1500 px; biomass is resampled to the fine-grid extent)
    H, W = chm.shape
    ext_fine = (x0, x0 + W * res, y0 - H * res, y0)
    h2, w2 = agb.shape
    ext_cell = (x0, x0 + w2 * cell, y0 - h2 * cell, y0)
    layers = {
        "Canopy height (m)": (_display(chm), ext_fine, "viridis"),
        "NDVI": (_display(ndvi), ext_fine, "RdYlGn"),
        "Mangrove area": (_display(np.where(np.isfinite(chm), mask.astype("float32"), np.nan)),
                          ext_fine, "mangrove"),
        "Biomass (Mg/ha)": (agb, ext_cell, "YlGn"),
        "Ground elevation DTM (m)": (_display(dtm), ext_fine, "terrain"),
    }
    for name, arr in extra.items():
        layers[name] = (_display(arr), ext_fine, "index")

    result = dict(chm=chm, mask=mask, pred=pred, pred_names=pred_names,
                  extra_names=list(extra), agb=agb, res=res, cell=cell,
                  x0=x0, y0=y0, stats=stats, method=method, layers=layers,
                  agb_a=agb_a, agb_b=agb_b,
                  settings=dict(ndvi_thr=ndvi_thr, min_height=min_height,
                                max_height=max_height, cell_size=cell))

    log("Carbon stocks: AGC + root carbon" + (" + soil carbon" if soc_stock > 0 else "")
        + " -> CO2e")
    import mangrove_carbon
    c = mangrove_carbon.compute_carbon(result, cf_ag=cf_ag, rs_ratio=rs_ratio,
                                       cf_bg=cf_bg, soc_stock=soc_stock, log=log)
    stats["Total carbon stock"] = c["stats"]["Total carbon stock"]
    stats["CO2 equivalent"] = c["stats"]["CO2 equivalent"]
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        for name, arr in extra.items():
            stats[f"Mean {name} (mangrove)"] = f"{np.nanmean(np.where(mask, arr, np.nan)):.3f}"
    return result


# =============================================================================
# 6. MAPS  (matplotlib; same drawing used in the window and in PNG files)
# =============================================================================
MAPS = {
    "chm":     "Canopy Height Model",
    "mangrove": "Mangrove Area",
    "agb":     "Above-Ground Biomass",
}


def _display(a, max_px=1500):
    """Thin very large arrays for display only."""
    step = max(1, int(np.ceil(max(a.shape) / max_px)))
    return a[::step, ::step]


def _nice(x):
    e = 10 ** np.floor(np.log10(x))
    for m in (1, 2, 5, 10):
        if m * e >= x:
            return m * e
    return 10 * e


def _decorate(ax, extent):
    from matplotlib.ticker import ScalarFormatter
    L, R, B, T = extent
    ax.set_xlabel("Easting (m)", fontsize=8)
    ax.set_ylabel("Northing (m)", fontsize=8)
    ax.tick_params(labelsize=7)
    for axis in (ax.xaxis, ax.yaxis):
        fmt = ScalarFormatter(useOffset=False)
        fmt.set_scientific(False)
        axis.set_major_formatter(fmt)
    # scale bar
    span = R - L
    sb = _nice(span / 5)
    x, y = L + span * 0.05, B + (T - B) * 0.05
    ax.plot([x, x + sb], [y, y], color="black", lw=3, solid_capstyle="butt")
    ax.text(x + sb / 2, y + (T - B) * 0.02,
            f"{sb:g} m" if sb < 1000 else f"{sb / 1000:g} km",
            ha="center", va="bottom", fontsize=8,
            bbox=dict(fc="white", ec="none", alpha=0.7, pad=1))
    # north arrow
    ax.annotate("N", xy=(0.95, 0.95), xytext=(0.95, 0.83), xycoords="axes fraction",
                ha="center", va="center", fontsize=10, fontweight="bold",
                bbox=dict(boxstyle="circle,pad=0.2", fc="white", ec="0.3", alpha=0.9),
                arrowprops=dict(arrowstyle="-|>", color="black", lw=1.5))


def draw_map(fig, result, which, ax=None):
    """Draw one map onto a matplotlib Figure (or into a given axes)."""
    from matplotlib.colors import ListedColormap
    from matplotlib.patches import Patch

    own = ax is None
    if own:
        fig.clear()
        ax = fig.add_subplot(111)
    r = result
    if which == "agb":
        arr, px = r["agb"], r["cell"]
    else:
        arr, px = (r["chm"] if which == "chm" else r["mask"]), r["res"]
    H, W = arr.shape
    ext = (r["x0"], r["x0"] + W * px, r["y0"] - H * px, r["y0"])

    if which == "chm":
        im = ax.imshow(_display(r["chm"]), extent=ext, cmap="viridis",
                       vmin=0, vmax=np.nanpercentile(r["chm"], 99.5),
                       interpolation="nearest")
        fig.colorbar(im, ax=ax, shrink=0.8).set_label("Canopy height (m)")
    elif which == "mangrove":
        d = _display(np.where(np.isfinite(r["chm"]), r["mask"].astype(float), np.nan))
        ax.imshow(d, extent=ext, cmap=ListedColormap(["#e8e4d8", "#1b7a3a"]),
                  vmin=0, vmax=1, interpolation="nearest")
        ax.legend(handles=[Patch(color="#1b7a3a", label="Mangrove"),
                           Patch(color="#e8e4d8", label="Other")],
                  loc="lower right", fontsize=8, framealpha=0.9)
    else:
        im = ax.imshow(r["agb"], extent=ext, cmap="YlGn", vmin=0,
                       vmax=max(np.nanpercentile(r["agb"], 99), 1),
                       interpolation="nearest")
        fig.colorbar(im, ax=ax, shrink=0.8).set_label("Biomass (Mg/ha)")

    sub = {"chm": f"Mean {r['stats']['Mean canopy height']} | Max {r['stats']['Max canopy height']}",
           "mangrove": f"Area {r['stats']['Mangrove area']}",
           "agb": f"Mean {r['stats']['Mean biomass']} | Total {r['stats']['Total biomass']}"}[which]
    ax.set_title(f"{MAPS[which]}\n{sub}", fontsize=10)
    ax.set_xlim(ext[0], ext[1]); ax.set_ylim(ext[2], ext[3])
    _decorate(ax, ext)
    if own:
        fig.tight_layout()


def save_maps(result, out_dir, log=print):
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    names = {"chm": "Map_CHM.png", "mangrove": "Map_Mangrove.png", "agb": "Map_Biomass.png"}
    for k, fn in names.items():
        fig = Figure(figsize=(8, 7), dpi=150)
        FigureCanvasAgg(fig)
        draw_map(fig, result, k)
        fig.savefig(os.path.join(out_dir, fn))

    # overview sheet: 3 maps + summary box
    fig = Figure(figsize=(15, 12), dpi=120, layout="constrained")
    FigureCanvasAgg(fig)
    axs = fig.subplots(2, 2)
    for ax, k in zip(axs.flat[:3], names):
        draw_map(fig, result, k, ax=ax)
    ax = axs.flat[3]; ax.axis("off")
    ax.text(0.02, 0.98, "Summary", fontsize=15, fontweight="bold", va="top",
            color="#1b5e33", transform=ax.transAxes)
    y = 0.88
    for k, v in result["stats"].items():
        ax.text(0.02, y, k, fontsize=11, color="0.35", transform=ax.transAxes)
        ax.text(0.45, y, v, fontsize=11, fontweight="bold", transform=ax.transAxes)
        y -= 0.075
    ax.text(0.02, y - 0.03, "Method: " + result["method"], fontsize=9, color="0.3",
            transform=ax.transAxes, wrap=True)
    p = asset("logo.png")
    if p:
        import matplotlib.image as mpimg
        from matplotlib.offsetbox import OffsetImage, AnnotationBbox
        img = mpimg.imread(p)
        ab = AnnotationBbox(OffsetImage(img, zoom=110 / img.shape[0]), (0.98, 0.02),
                            xycoords="axes fraction", box_alignment=(1, 0), frameon=False)
        ax.add_artist(ab)
    fig.savefig(os.path.join(out_dir, "Map_Overview.png"))
    log("  Map images saved (Map_*.png)")


# =============================================================================
# SWIPE MAP  - compare two layers with a moving divider
# =============================================================================
def _layer_style(arr, cmap):
    from matplotlib.colors import ListedColormap
    if cmap == "mangrove":
        return ListedColormap(["#e8e4d8", "#1b7a3a"]), 0, 1
    finite = arr[np.isfinite(arr)]
    if finite.size == 0:
        return ("RdYlGn" if cmap == "index" else cmap), 0, 1
    lo, hi = np.percentile(finite, [1, 99])
    if cmap == "index":
        return "RdYlGn", lo, max(hi, lo + 1e-6)
    if cmap == "RdYlGn":
        lo, hi = -0.2, 1.0
    elif cmap in ("viridis", "YlGn"):
        lo = 0
    return cmap, lo, max(hi, lo + 1e-6)


def draw_swipe(fig, result, left, right, frac=0.5):
    """
    Left layer on the left of the divider, right layer on the right.
    Returns set_frac(f) to move the divider (0 = all right layer, 1 = all left).
    """
    from matplotlib.patches import Rectangle

    fig.clear()
    ax = fig.add_subplot(111)
    L_arr, L_ext, L_c = result["layers"][left]
    R_arr, R_ext, R_c = result["layers"][right]
    ext = L_ext if (L_ext[1] - L_ext[0]) >= (R_ext[1] - R_ext[0]) else R_ext
    x_min, x_max, y_min, y_max = ext

    cm, lo, hi = _layer_style(L_arr, L_c)
    ax.imshow(L_arr, extent=L_ext, cmap=cm, vmin=lo, vmax=hi, interpolation="nearest")
    cm, lo, hi = _layer_style(R_arr, R_c)
    im_r = ax.imshow(R_arr, extent=R_ext, cmap=cm, vmin=lo, vmax=hi, interpolation="nearest")

    split = x_min + frac * (x_max - x_min)
    clip = Rectangle((split, y_min), x_max - split, y_max - y_min,
                     transform=ax.transData, visible=False)
    ax.add_patch(clip)
    im_r.set_clip_path(clip)
    line = ax.axvline(split, color="white", lw=2.5)
    line2 = ax.axvline(split, color="black", lw=0.8)

    box = dict(fc="white", ec="0.4", alpha=0.9, pad=3)
    ax.text(0.01, 0.99, f"◀ {left}", transform=ax.transAxes, va="top", ha="left",
            fontsize=9, bbox=box)
    ax.text(0.99, 0.99, f"{right} ▶", transform=ax.transAxes, va="top", ha="right",
            fontsize=9, bbox=box)
    ax.set_xlim(x_min, x_max); ax.set_ylim(y_min, y_max)
    ax.set_title("Swipe comparison", fontsize=10)
    _decorate(ax, ext)
    fig.tight_layout()

    def set_frac(f):
        s = x_min + f * (x_max - x_min)
        clip.set_x(s); clip.set_width(x_max - s)
        im_r.set_clip_path(clip)
        line.set_xdata([s, s]); line2.set_xdata([s, s])
        fig.canvas.draw_idle()
    return set_frac


# =============================================================================
# PDF REPORT
# =============================================================================
def export_report(result, pdf_path, project="Mangrove site", inputs=None, log=print):
    import datetime
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.lines import Line2D

    A4 = (8.27, 11.69)
    r = result

    def page():
        f = Figure(figsize=A4, dpi=100)
        FigureCanvasAgg(f)
        return f

    def footer(f, n):
        f.add_artist(Line2D([0.06, 0.94], [0.045, 0.045], color="#1e8fa3", lw=0.8,
                            transform=f.transFigure))
        _logo(f, [0.06, 0.005, 0.10, 0.037])
        f.text(0.5, 0.018, f"{project}  |  Mangrove Canopy Height & Biomass Report",
               ha="center", fontsize=7, color="0.4")
        f.text(0.94, 0.018, f"{COMPANY}  |  page {n}", ha="right", fontsize=7, color="0.4")

    with PdfPages(pdf_path) as pdf:
        n = 1
        # ---- page 1: cover + key results
        f = page()
        _logo(f, [0.70, 0.86, 0.24, 0.12])
        f.text(0.08, 0.93, "Mangrove Canopy Height &\nAbove-Ground Biomass Report",
               fontsize=20, fontweight="bold", va="top", color="#1b5e33")
        f.text(0.08, 0.84, f"Site: {project}", fontsize=12)
        f.text(0.08, 0.815, f"Date: {datetime.date.today():%d %B %Y}", fontsize=10, color="0.3")
        f.text(0.08, 0.79, f"Prepared by: {COMPANY}", fontsize=10, color="0.3")

        f.text(0.08, 0.76, "Key results", fontsize=13, fontweight="bold")
        ax = f.add_axes([0.08, 0.44, 0.84, 0.31]); ax.axis("off")
        rows = [[k, v] for k, v in r["stats"].items()]
        t = ax.table(cellText=rows, colLabels=["Indicator", "Value"], loc="upper left",
                     colWidths=[0.45, 0.55], cellLoc="left")
        t.auto_set_font_size(False); t.set_fontsize(10); t.scale(1, 1.6)
        for (i, j), c in t.get_celld().items():
            c.set_edgecolor("0.8")
            if i == 0:
                c.set_facecolor("#1b5e33"); c.set_text_props(color="white", fontweight="bold")
            elif i % 2 == 0:
                c.set_facecolor("#f1f6f2")

        s = r["settings"]
        y = 0.40
        f.text(0.08, y, "Method", fontsize=13, fontweight="bold"); y -= 0.03
        steps = [
            "1. DSM, DTM and NDVI resampled to one grid "
            f"({r['res']:.2f} m): DSM by maximum, DTM and NDVI by average.",
            "2. Canopy Height Model: CHM = DSM - DTM (negative values set to 0, "
            f"values above {s['max_height']} m removed).",
            f"3. Mangrove area: NDVI >= {s['ndvi_thr']} and CHM >= {s['min_height']} m.",
            f"4. Predictors per {r['cell']:.0f} m cell: mean / max / 90th-percentile height, "
            "height variability, canopy cover,\n    NDVI, ground elevation"
            + (", " + ", ".join(r["extra_names"]) if r["extra_names"] else "") + ".",
            f"5. Biomass: AGB = {r['agb_a']:g} x H^{r['agb_b']:g} x canopy cover "
            "(H = mean canopy height, cover from NDVI + CHM).",
            "6. Carbon = AGB x {:g} + root biomass (AGB x {:g}) x {:g}{};  CO2e = carbon x 44/12.\n"
            "    Full breakdown in the separate Mangrove Carbon Report.".format(
                r["carbon"]["params"]["cf_ag"], r["carbon"]["params"]["rs_ratio"],
                r["carbon"]["params"]["cf_bg"],
                " + soil" if r["carbon"]["params"]["soc_stock"] > 0 else ""),
        ]
        for st in steps:
            f.text(0.08, y, st, fontsize=9, va="top", linespacing=1.4)
            y -= 0.030 + 0.016 * st.count("\n")
        if inputs:
            y -= 0.012
            f.text(0.08, y, "Input data", fontsize=11, fontweight="bold"); y -= 0.024
            items = list(inputs.items())
            for i, (k, v) in enumerate(items):
                col, row = i % 2, i // 2
                f.text(0.08 + col * 0.44, y - row * 0.017, f"{k}: {os.path.basename(str(v))}",
                       fontsize=8, va="top", color="0.25")
        footer(f, n); pdf.savefig(f); n += 1

        # ---- map pages
        notes = {
            "chm": "Height of the canopy above the ground (DSM - DTM). Yellow = tallest "
                   "trees, dark purple = ground, water or low vegetation.",
            "mangrove": "Green = mangrove canopy (NDVI and height above the thresholds). "
                        "Beige = water, mudflat, bare ground or low vegetation.",
            "agb": "Above-ground biomass in megagrams (tonnes) per hectare for each "
                   f"{r['cell']:.0f} m cell. Darker green = more biomass.",
        }
        for k in ("chm", "mangrove", "agb"):
            f = page()
            f.text(0.08, 0.95, MAPS[k], fontsize=16, fontweight="bold", color="#1b5e33")
            ax = f.add_axes([0.10, 0.25, 0.80, 0.66])
            draw_map(f, r, k, ax=ax)
            f.text(0.08, 0.17, "How to read this map", fontsize=11, fontweight="bold")
            f.text(0.08, 0.145, notes[k], fontsize=9, va="top", wrap=True)
            footer(f, n); pdf.savefig(f); n += 1

        # ---- swipe / split comparison page
        f = page()
        f.text(0.08, 0.95, "Split comparison", fontsize=16, fontweight="bold", color="#1b5e33")
        draw_swipe(f, r, "NDVI", "Canopy height (m)", 0.5)
        f.axes[0].set_position([0.10, 0.25, 0.80, 0.66])
        f.axes[0].set_title("NDVI (left of line)  vs  canopy height (right of line)", fontsize=10)
        f.text(0.08, 0.17, "How to read this map", fontsize=11, fontweight="bold")
        f.text(0.08, 0.145, "The same area shown as two layers split by the line. Green "
               "(high-NDVI) vegetation should line up with tall canopy; use the Swipe "
               "tab in the tool to move the line and compare any two layers.",
               fontsize=9, va="top", wrap=True)
        footer(f, n); pdf.savefig(f); n += 1

        # ---- biomass method page
        f = page()
        f.text(0.08, 0.93, "How biomass was calculated", fontsize=16, fontweight="bold",
               color="#1b5e33")
        f.text(0.5, 0.84, f"AGB  =  {r['agb_a']:g}  ×  H$^{{{r['agb_b']:g}}}$  ×  canopy cover",
               ha="center", fontsize=18)
        lines = [
            ("AGB", "Above-ground biomass, Mg (tonnes) per hectare"),
            ("H", "Mean canopy height of mangrove in the cell, from CHM = DSM - DTM (m)"),
            ("Canopy cover", f"Share of the cell that is mangrove: NDVI >= {s['ndvi_thr']} "
                             f"and CHM >= {s['min_height']} m"),
            (f"a = {r['agb_a']:g},  b = {r['agb_b']:g}", "Coefficients of the height-biomass equation"),
        ]
        y = 0.74
        for k, v in lines:
            f.text(0.10, y, k, fontsize=10, fontweight="bold")
            f.text(0.36, y, v, fontsize=9, va="baseline", wrap=True)
            y -= 0.045
        f.text(0.08, 0.53, "Source of the equation", fontsize=11, fontweight="bold")
        f.text(0.08, 0.505, "Suwa et al. (2021), Estuarine, Coastal and Shelf Science 248: 106937.\n"
               "Common height-biomass model for Asian mangroves:  ln AGB = 0.81 + 1.81 ln H",
               fontsize=9, va="top")
        f.text(0.08, 0.44, "Biomass at full canopy cover for different heights",
               fontsize=11, fontweight="bold")
        ax = f.add_axes([0.13, 0.22, 0.76, 0.19])
        hh = np.linspace(0.5, max(10, float(np.nanmax(r["pred"]["chm_mean"])) * 1.2), 100)
        ax.plot(hh, r["agb_a"] * hh ** r["agb_b"], color="#1b7a3a", lw=2)
        hm = float(np.nanmean(r["pred"]["chm_mean"]))
        ax.axvline(hm, color="0.5", ls="--", lw=1)
        ax.text(hm, ax.get_ylim()[1] * 0.92, f"  this site: mean H = {hm:.1f} m", fontsize=8, color="0.3")
        ax.set_xlabel("Mean canopy height H (m)", fontsize=9)
        ax.set_ylabel("AGB (Mg/ha)", fontsize=9); ax.tick_params(labelsize=8)
        ax.grid(alpha=0.3)
        f.text(0.08, 0.15, "Limitations", fontsize=11, fontweight="bold")
        f.text(0.08, 0.13,
               "A published equation is applied to drone-derived height; it has not been checked "
               "against field\nmeasurements at this site, so results are estimates. Red Sea "
               "Avicennia marina is short and\nmulti-stemmed, so local biomass can differ from "
               "the Asian average. Results also depend on the\nDTM: if the ground under dense "
               "canopy is too high, heights and biomass are underestimated.",
               fontsize=8.5, va="top")
        footer(f, n); pdf.savefig(f); n += 1

    log(f"Report saved: {pdf_path}")
    return pdf_path


# =============================================================================
# EXCEL EXPORT  (summary + maps + predictors table + guide + field plots)
# =============================================================================
def _map_png(result, which, size=(8, 7), dpi=110):
    import io
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    f = Figure(figsize=size, dpi=dpi); FigureCanvasAgg(f)
    if which == "swipe":
        draw_swipe(f, result, "NDVI", "Canopy height (m)", 0.5)
    else:
        draw_map(f, result, which)
    buf = io.BytesIO(); f.savefig(buf, format="png"); buf.seek(0)
    return buf


def predictor_table(result):
    """One row per biomass cell that contains mangrove."""
    import pandas as pd
    pred, agb, cell = result["pred"], result["agb"], result["cell"]
    h, w = agb.shape
    rr, cc = np.nonzero(pred["cover"] > 0)
    df = pd.DataFrame({
        "Cell ID": np.arange(1, len(rr) + 1),
        "Easting (m)": result["x0"] + (cc + 0.5) * cell,
        "Northing (m)": result["y0"] - (rr + 0.5) * cell,
    })
    for k in result["pred_names"]:
        title, unit = PREDICTOR_INFO[k][:2]
        v = pred[k][rr, cc]
        if k == "cover":
            v = v * 100
        df[f"{title} ({unit})"] = v
    df["Predicted biomass (Mg/ha)"] = agb[rr, cc]
    df["Biomass in cell (t)"] = agb[rr, cc] * cell * cell / 1e4
    return df


def export_excel(result, xlsx_path, project="Mangrove site", inputs=None, log=print):
    import datetime
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.formatting.rule import ColorScaleRule
    from openpyxl.chart import ScatterChart, Reference, Series
    from openpyxl.utils import get_column_letter

    r = result
    GREEN, LIGHT = "1B5E33", "EEF5F0"
    head = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor=GREEN)
    band = PatternFill("solid", fgColor=LIGHT)
    thin = Border(bottom=Side(style="thin", color="CCCCCC"))
    wrap = Alignment(wrap_text=True, vertical="top")

    def header_row(ws, row, values, widths=None):
        for j, v in enumerate(values, 1):
            c = ws.cell(row=row, column=j, value=v)
            c.font, c.fill = head, fill
            c.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
        ws.row_dimensions[row].height = 32
        if widths:
            for j, wd in enumerate(widths, 1):
                ws.column_dimensions[get_column_letter(j)].width = wd

    def add_img(ws, buf, anchor, width_px):
        img = XLImage(buf)
        k = width_px / img.width
        img.width, img.height = int(img.width * k), int(img.height * k)
        ws.add_image(img, anchor)

    wb = Workbook()

    # ---- 1. Summary --------------------------------------------------------
    ws = wb.active; ws.title = "Summary"
    lp = asset("logo.png")
    if lp:
        logo = XLImage(lp); k = 70 / logo.height
        logo.width, logo.height = int(logo.width * k), int(logo.height * k)
        ws.add_image(logo, "D1")
    ws["A1"] = "Mangrove Canopy Height & Biomass - Results"
    ws["A1"].font = Font(bold=True, size=16, color=GREEN)
    ws["A2"] = f"Site: {project}"
    ws["A3"] = f"Date: {datetime.date.today():%d %B %Y}   |   Prepared by: {COMPANY}"
    ws["A3"].font = Font(color="666666")
    header_row(ws, 5, ["Indicator", "Value"], [30, 44])
    row = 6
    for k, v in r["stats"].items():
        ws.cell(row=row, column=1, value=k); ws.cell(row=row, column=2, value=v).font = Font(bold=True)
        if row % 2 == 0:
            for j in (1, 2): ws.cell(row=row, column=j).fill = band
        row += 1
    row += 1
    ws.cell(row=row, column=1, value="Method").font = Font(bold=True, color=GREEN, size=12); row += 1
    s = r["settings"]
    for t in [f"Processing pixel size: {r['res']:.2f} m",
              f"Biomass cell size: {r['cell']:.0f} m",
              f"Mangrove = NDVI >= {s['ndvi_thr']} and canopy height >= {s['min_height']} m",
              f"Biomass model: {r['method']}",
              "Carbon: see Mangrove_Carbon_Results.xlsx / Carbon report for the pool breakdown"]:
        ws.cell(row=row, column=1, value=t); row += 1
    if inputs:
        row += 1
        ws.cell(row=row, column=1, value="Input data").font = Font(bold=True, color=GREEN, size=12); row += 1
        for k, v in inputs.items():
            ws.cell(row=row, column=1, value=k); ws.cell(row=row, column=2, value=str(v)); row += 1
    add_img(ws, _map_png(r, "agb"), "D6", 560)

    # ---- 2. Maps -----------------------------------------------------------
    wm = wb.create_sheet("Maps")
    wm["A1"] = "Maps"; wm["A1"].font = Font(bold=True, size=16, color=GREEN)
    for i, (k, title) in enumerate([("chm", "Canopy Height Model"),
                                    ("mangrove", "Mangrove Area"),
                                    ("agb", "Above-Ground Biomass"),
                                    ("swipe", "Split comparison: NDVI vs canopy height")]):
        col = "A" if i % 2 == 0 else "L"
        top = 3 + (i // 2) * 30
        wm[f"{col}{top}"] = title; wm[f"{col}{top}"].font = Font(bold=True, size=12, color=GREEN)
        add_img(wm, _map_png(r, k), f"{col}{top + 1}", 620)

    # ---- 3. Predictors table -------------------------------------------------
    df = predictor_table(r)
    if len(df) > 1_000_000:
        log(f"  Excel limit: only the first 1,000,000 of {len(df):,} cells written")
        df = df.iloc[:1_000_000]
    wp = wb.create_sheet("Predictors")
    header_row(wp, 1, list(df.columns), [8, 13, 13] + [16] * (len(df.columns) - 3))
    names = r["pred_names"]
    fmt = ["0", "0.0", "0.0"] + ["0.00"] * len(names) + ["0.0", "0.000"]
    for i, rec in enumerate(df.itertuples(index=False), start=2):
        for j, v in enumerate(rec, 1):
            c = wp.cell(row=i, column=j, value=None if (isinstance(v, float) and not np.isfinite(v)) else float(v) if j > 1 else int(v))
            c.number_format = fmt[j - 1]
    wp.freeze_panes = "D2"
    wp.auto_filter.ref = wp.dimensions
    last = len(df) + 1
    bcol = get_column_letter(len(df.columns) - 1)
    wp.conditional_formatting.add(f"{bcol}2:{bcol}{last}",
        ColorScaleRule(start_type="min", start_color="FFFFE5",
                       mid_type="percentile", mid_value=50, mid_color="78C679",
                       end_type="max", end_color="005A32"))
    hcol = get_column_letter(4 + PREDICTORS.index("chm_p90"))
    wp.conditional_formatting.add(f"{hcol}2:{hcol}{last}",
        ColorScaleRule(start_type="min", start_color="440154",
                       mid_type="percentile", mid_value=50, mid_color="21918C",
                       end_type="max", end_color="FDE725"))

    # ---- 4. Predictor guide --------------------------------------------------
    wg = wb.create_sheet("Predictor guide")
    wg["A1"] = "What each predictor means"; wg["A1"].font = Font(bold=True, size=14, color=GREEN)
    wg["A2"] = ("Predictors are values calculated from the input rasters for every "
                f"{r['cell']:.0f} m x {r['cell']:.0f} m cell. The biomass model uses them "
                "to estimate above-ground biomass.")
    wg["A2"].alignment = wrap; wg.merge_cells("A2:G2"); wg.row_dimensions[2].height = 32
    cols = ["Predictor (column in 'Predictors' sheet)", "Unit", "What it is",
            "How it is calculated", "Why it matters for biomass", "Source data",
            "Used in biomass equation?"]
    header_row(wg, 4, cols, [30, 14, 34, 36, 38, 14, 14])
    src = PREDICTOR_SOURCE
    for i, k in enumerate(names, start=5):
        t, u, what, how, why = PREDICTOR_INFO[k]
        vals = [t, u, what, how, why, src[k],
                "YES" if k in USED_IN_EQUATION else "No - for reference"]
        for j, v in enumerate(vals, 1):
            c = wg.cell(row=i, column=j, value=v); c.alignment = wrap; c.border = thin
            if i % 2 == 0: c.fill = band
        wg.cell(row=i, column=1).font = Font(bold=True)
        wg.row_dimensions[i].height = 34
    n = 5 + len(names) + 1
    for t in ["Other columns in 'Predictors':",
              "Easting / Northing = centre of the cell (same coordinate system as the input rasters)",
              "Predicted biomass (Mg/ha) = model result per hectare",
              "Biomass in cell (t) = Predicted biomass x cell area. Sum of this column = total biomass.",
              "",
              f"Biomass equation: AGB = {r['agb_a']:g} x (Mean canopy height)^{r['agb_b']:g} x (Canopy cover / 100)",
              "Source: " + EQUATION_SOURCE]:
        wg.cell(row=n, column=1, value=t).font = Font(bold=(n == 5 + len(names) + 1)); n += 1

    wb.save(xlsx_path)
    log(f"Excel saved: {xlsx_path}")
    return xlsx_path


def summary_text(result, inputs):
    s = result["settings"]
    lines = ["MANGROVE CANOPY HEIGHT & BIOMASS - SUMMARY", "=" * 44, ""]
    lines += [f"{k:<18}: {v}" for k, v in inputs.items()] + [""]
    lines += [f"Processing pixel  : {result['res']:.2f} m",
              f"Biomass cell      : {result['cell']:.1f} m",
              f"NDVI threshold    : {s['ndvi_thr']}",
              f"Min canopy height : {s['min_height']} m", ""]
    lines += [f"{k:<18}: {v}" for k, v in result["stats"].items()]
    lines += ["", f"Method            : {result['method']}"]
    lines += ["Equation source   : " + EQUATION_SOURCE]
    return "\n".join(lines)


# =============================================================================
# FULL RUN (called by the window)
# =============================================================================
def run(dsm_path, dtm_path, ndvi_path, out_dir,
        ndvi_thr=0.3, min_height=1.0, max_height=60.0, cell_size=20.0,
        proc_res=0.5, agb_a=2.248, agb_b=1.81, gndvi_path=None, ndre_path=None,
        cf_ag=0.451, rs_ratio=0.29, cf_bg=0.39, soc_stock=0.0, log=print):
    os.makedirs(out_dir, exist_ok=True)

    log("Step 1/5  Reading and aligning rasters")
    extra_paths = {"GNDVI": gndvi_path, "NDRE": ndre_path}
    dsm, dtm, ndvi, res, (x0, y0), crs, extra = read_aligned(
        dsm_path, dtm_path, ndvi_path, proc_res, log, extra_paths)
    r = process(dsm, dtm, ndvi, res, (x0, y0), ndvi_thr, min_height, max_height,
                cell_size, agb_a, agb_b, log, extra=extra,
                cf_ag=cf_ag, rs_ratio=rs_ratio, cf_bg=cf_bg, soc_stock=soc_stock)
    del dsm, dtm, ndvi, extra

    log("Saving results")
    write_tif(os.path.join(out_dir, "CHM.tif"), r["chm"], crs, x0, y0, res)
    write_tif(os.path.join(out_dir, "Mangrove_area.tif"),
              r["mask"].astype("float32"), crs, x0, y0, res)
    write_tif(os.path.join(out_dir, "AGB.tif"), r["agb"], crs, x0, y0, r["cell"])
    write_tif(os.path.join(out_dir, "Predictors.tif"),
              [r["pred"][k] for k in r["pred_names"]], crs, x0, y0, r["cell"], r["pred_names"])
    save_maps(r, out_dir, log)
    import mangrove_carbon
    mangrove_carbon.save_carbon_outputs(r, out_dir, crs, log)
    inputs = {"DSM": dsm_path, "DTM": dtm_path, "NDVI": ndvi_path}
    inputs.update({k: v for k, v in extra_paths.items() if v})
    txt = summary_text(r, inputs)
    with open(os.path.join(out_dir, "Summary.txt"), "w") as fh:
        fh.write(txt)
    log("Finished. All outputs in: " + out_dir)
    return r
