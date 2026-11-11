"""
mangrove_core.py  -  processing engine for the Mangrove Canopy Height Tool
==========================================================================

INPUTS   DSM, DTM  (GeoTIFF, projected CRS in metres, any resolution,
         e.g. 10 cm from a drone).  No field data needed.
         Optional: NDVI  -> height is summarised for mangrove pixels only

STEPS    1. Resample all rasters to one common grid
              DSM -> maximum (keeps tree tops), DTM & NDVI -> average
         2. CHM = DSM - DTM  (negatives -> 0, spikes above max height removed)
         3. Canopy = CHM >= minimum height  (and NDVI >= threshold if NDVI given)
         4. Height statistics per cell (mean, max, P90, variability, cover)

OUTPUTS  CHM.tif                 canopy height in metres (GeoTIFF)
         Height_Results.xlsx     summary, height map, height per cell, column guide
"""

import os
import sys
import warnings
import numpy as np

COMPANY = "Autonomous Pioneer"
NODATA = -9999.0

DEFAULTS = dict(ndvi_thr=0.30, min_height=1.0, max_height=60.0,
                cell_size=20.0, proc_res=0.5)

# height values calculated for every cell
#   key: (column title, unit, what it is, how it is calculated)
CELL_INFO = {
    "h_mean": ("Mean canopy height", "m", "Average tree height in the cell",
               "Mean of canopy CHM pixels in the cell"),
    "h_max": ("Maximum canopy height", "m", "Height of the tallest tree in the cell",
              "Maximum CHM value among canopy pixels"),
    "h_p90": ("Top canopy height (P90)", "m", "Height that 90% of the canopy is below",
              "90th percentile of canopy CHM pixels (robust against single spikes)"),
    "h_std": ("Height variability", "m", "How uneven the canopy surface is",
              "Standard deviation of canopy CHM pixels"),
    "cover": ("Canopy cover", "%", "Share of the cell covered by canopy",
              "Canopy pixels / all valid pixels in the cell x 100"),
}
CELL_KEYS = list(CELL_INFO)


def asset(name):
    """Path to a bundled file (logo etc.) - works from source and inside the .exe."""
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(base, name)
    return path if os.path.isfile(path) else None


# =============================================================================
# 1. READ + ALIGN  (needs rasterio)
# =============================================================================
def inspect_index(sample, name, count=1, dtype="float32", declared_nodata=None, log=print):
    """
    Look at a sample of an index raster (NDVI) BEFORE resampling.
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
    if inside.mean() >= 0.5:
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


def read_aligned(dsm_path, dtm_path, ndvi_path, proc_res, log=print):
    """Read DSM, DTM (and NDVI if given) onto one common grid over their overlap.
    Returns dsm, dtm, ndvi_or_None, res, (x0, y0), crs."""
    import rasterio
    from rasterio.vrt import WarpedVRT
    from rasterio.enums import Resampling
    from rasterio.transform import from_origin
    from rasterio.warp import transform_bounds

    with rasterio.open(dsm_path) as s:
        if s.crs is None:
            raise ValueError("DSM has no coordinate system (CRS).")
        if s.crs.is_geographic:
            raise ValueError("Inputs are in degrees. Please reproject the rasters "
                             "to a metric CRS (e.g. UTM) first.")
        crs, native = s.crs, abs(s.transform.a)
        L, B, R, T = s.bounds
        log(f"  DSM  pixel = {native * 100:.1f} cm")

    others = [(dtm_path, "DTM")] + ([(ndvi_path, "NDVI")] if ndvi_path else [])
    for p, name in others:
        with rasterio.open(p) as s:
            if s.crs is None:
                raise ValueError(f"{name} has no coordinate system (CRS).")
            l, b, r, t = transform_bounds(s.crs, crs, *s.bounds)
            log(f"  {name} pixel = {abs(s.transform.a) * 100:.1f} cm")
        L, B, R, T = max(L, l), max(B, b), min(R, r), min(T, t)
    if R <= L or T <= B:
        raise ValueError("The input rasters do not overlap.")

    res = max(float(proc_res or native), native)
    W, H = int((R - L) // res), int((T - B) // res)
    tr = from_origin(L, T, res, res)
    gb = W * H * 4 * 6 / 1e9
    log(f"  Overlap of the rasters: {(R - L):,.1f} m x {(T - B):,.1f} m "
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
    ndvi = _read(ndvi_path, Resampling.average, "NDVI", index=True) if ndvi_path else None
    return dsm, dtm, ndvi, res, (L, T), crs


def write_tif(path, array, crs, x0, y0, res, name=None):
    import rasterio
    from rasterio.transform import from_origin
    h, w = array.shape
    with rasterio.open(path, "w", driver="GTiff", height=h, width=w, count=1,
                       dtype="float32", crs=crs, transform=from_origin(x0, y0, res, res),
                       nodata=NODATA, compress="deflate") as d:
        d.write(np.where(np.isfinite(array), array, NODATA).astype("float32"), 1)
        if name:
            d.set_band_description(1, name)


# =============================================================================
# 2-4. PROCESSING  (pure numpy - no file access)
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


def canopy_mask(chm, ndvi, ndvi_thr=0.3, min_height=1.0):
    """Canopy = tall enough; with NDVI also green enough (= mangrove)."""
    ok = np.isfinite(chm)
    if ndvi is None:
        return ok & (chm >= min_height)
    return ok & np.isfinite(ndvi) & (ndvi >= ndvi_thr) & (chm >= min_height)


def cell_heights(chm, mask, f):
    """Height statistics for every f x f pixel block (cell)."""
    f = max(int(f), 1)
    H, W = chm.shape
    h, w = H // f, W // f
    if h == 0 or w == 0:
        raise ValueError("Cell size is larger than the whole image.")

    def blk(a):
        return a[:h * f, :w * f].reshape(h, f, w, f).transpose(0, 2, 1, 3).reshape(h, w, f * f)

    m = blk(mask)
    c = np.where(m, blk(chm), np.nan)
    valid = np.isfinite(blk(chm)).sum(axis=2)
    cover = np.where(valid > 0, m.sum(axis=2) / np.maximum(valid, 1), np.nan)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        p = {"h_mean": np.nanmean(c, 2), "h_max": np.nanmax(c, 2),
             "h_p90": np.nanpercentile(c, 90, axis=2), "h_std": np.nanstd(c, 2),
             "cover": cover}
    has = np.nan_to_num(cover) > 0
    return {k: np.where(has, v, np.nan) for k, v in p.items()}


def process(dsm, dtm, ndvi, res, origin, ndvi_thr, min_height, max_height,
            cell_size, log=print, **_):
    """Core calculation on in-memory arrays. Returns a result dict."""
    x0, y0 = origin
    dsm = clean_elevation(dsm, "DSM", log)
    dtm = clean_elevation(dtm, "DTM", log)
    if ndvi is not None:
        ndvi = clean_ndvi(ndvi, log)
    valid = np.isfinite(dsm) & np.isfinite(dtm)
    if ndvi is not None:
        valid &= np.isfinite(ndvi)
    site_ha = float(valid.sum() * res * res / 1e4)
    log(f"  Site area with valid data = {site_ha:,.2f} ha")
    if site_ha == 0:
        raise ValueError("No pixel has valid data in all inputs. "
                         "Check that the rasters cover the same area.")

    log("Step 2/4  Canopy Height Model: CHM = DSM - DTM")
    chm = compute_chm(dsm, dtm, max_height)
    chm = np.where(valid, chm, np.nan).astype("float32")

    label = "Mangrove" if ndvi is not None else "Canopy"
    log(f"Step 3/4  {label} area: CHM >= {min_height:g} m"
        + (f" and NDVI >= {ndvi_thr:g}" if ndvi is not None else ""))
    mask = canopy_mask(chm, ndvi, ndvi_thr, min_height)
    if not mask.any():
        raise ValueError(f"No {label.lower()} found. Lower the minimum height"
                         + (" or the NDVI threshold." if ndvi is not None else "."))
    area_ha = float(mask.sum() * res * res / 1e4)
    log(f"  {label} area = {area_ha:,.2f} ha ({area_ha / site_ha * 100:.0f}% of site)")

    log("Step 4/4  Height per cell")
    f = max(int(round(cell_size / res)), 1)
    cell = f * res
    cells = cell_heights(chm, mask, f)
    log(f"  {int(np.isfinite(cells['h_mean']).sum()):,} cells of {cell:g} m x {cell:g} m")

    hm = chm[mask]
    stats = {
        "Site area (valid data)": f"{site_ha:,.2f} ha",
        f"{label} area": f"{area_ha:,.2f} ha ({area_ha / site_ha * 100:.0f}% of site)",
        "Mean canopy height": f"{hm.mean():.2f} m",
        "Median canopy height": f"{np.median(hm):.2f} m",
        "Top canopy height (P90)": f"{np.percentile(hm, 90):.2f} m",
        "Max canopy height": f"{hm.max():.2f} m",
        "Height variability (SD)": f"{hm.std():.2f} m",
    }
    method = ("CHM = DSM - DTM (negative values set to 0, values above "
              f"{max_height:g} m removed); {label.lower()} = CHM >= {min_height:g} m"
              + (f" and NDVI >= {ndvi_thr:g}" if ndvi is not None else ""))
    # height histogram (1 m classes) for the Excel sheet
    top = int(np.ceil(hm.max())) or 1
    counts, edges = np.histogram(hm, bins=np.arange(0, top + 1, 1.0))
    hist = [(f"{edges[i]:g}-{edges[i + 1]:g} m", float(counts[i] * res * res / 1e4))
            for i in range(len(counts)) if edges[i + 1] > min_height]

    return dict(chm=chm, mask=mask, cells=cells, res=res, cell=cell, x0=x0, y0=y0,
                stats=stats, method=method, label=label, hist=hist,
                has_ndvi=ndvi is not None,
                settings=dict(ndvi_thr=ndvi_thr, min_height=min_height,
                              max_height=max_height, cell_size=cell))


# =============================================================================
# 5. MAP  (matplotlib; used in the window and in the Excel file)
# =============================================================================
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
    span = R - L
    sb = _nice(span / 5)
    x, y = L + span * 0.05, B + (T - B) * 0.05
    ax.plot([x, x + sb], [y, y], color="black", lw=3, solid_capstyle="butt")
    ax.text(x + sb / 2, y + (T - B) * 0.02,
            f"{sb:g} m" if sb < 1000 else f"{sb / 1000:g} km",
            ha="center", va="bottom", fontsize=8,
            bbox=dict(fc="white", ec="none", alpha=0.7, pad=1))
    ax.annotate("N", xy=(0.95, 0.95), xytext=(0.95, 0.83), xycoords="axes fraction",
                ha="center", va="center", fontsize=10, fontweight="bold",
                bbox=dict(boxstyle="circle,pad=0.2", fc="white", ec="0.3", alpha=0.9),
                arrowprops=dict(arrowstyle="-|>", color="black", lw=1.5))


def draw_height_map(fig, result):
    """Canopy height map onto a matplotlib Figure."""
    r = result
    fig.clear()
    ax = fig.add_subplot(111)
    H, W = r["chm"].shape
    ext = (r["x0"], r["x0"] + W * r["res"], r["y0"] - H * r["res"], r["y0"])
    finite = r["chm"][np.isfinite(r["chm"])]
    vmax = max(float(np.percentile(finite, 99.5)), 1.0) if finite.size else 1.0
    im = ax.imshow(_display(r["chm"]), extent=ext, cmap="viridis", vmin=0, vmax=vmax,
                   interpolation="nearest")
    fig.colorbar(im, ax=ax, shrink=0.8).set_label("Canopy height (m)")
    s = r["stats"]
    ax.set_title(f"Canopy Height Model\nMean {s['Mean canopy height']} | "
                 f"P90 {s['Top canopy height (P90)']} | Max {s['Max canopy height']}",
                 fontsize=10)
    ax.set_xlim(ext[0], ext[1]); ax.set_ylim(ext[2], ext[3])
    _decorate(ax, ext)
    fig.tight_layout()


def _map_png(result, size=(8, 7), dpi=110):
    import io
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    f = Figure(figsize=size, dpi=dpi); FigureCanvasAgg(f)
    draw_height_map(f, result)
    buf = io.BytesIO(); f.savefig(buf, format="png"); buf.seek(0)
    return buf


# =============================================================================
# 6. EXCEL
# =============================================================================
def cell_table(result):
    """One row per cell that contains canopy."""
    import pandas as pd
    cells, cell = result["cells"], result["cell"]
    rr, cc = np.nonzero(np.isfinite(cells["h_mean"]))
    df = pd.DataFrame({
        "Cell ID": np.arange(1, len(rr) + 1),
        "Easting (m)": result["x0"] + (cc + 0.5) * cell,
        "Northing (m)": result["y0"] - (rr + 0.5) * cell,
    })
    for k in CELL_KEYS:
        title, unit = CELL_INFO[k][:2]
        v = cells[k][rr, cc]
        df[f"{title} ({unit})"] = v * 100 if k == "cover" else v
    return df


def export_excel(result, xlsx_path, project="Mangrove site", inputs=None, log=print):
    import datetime
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.formatting.rule import ColorScaleRule
    from openpyxl.chart import BarChart, Reference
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

    wb = Workbook()

    # ---- 1. Summary ---------------------------------------------------------
    ws = wb.active; ws.title = "Summary"
    lp = asset("logo.png")
    if lp:
        logo = XLImage(lp); k = 70 / logo.height
        logo.width, logo.height = int(logo.width * k), int(logo.height * k)
        ws.add_image(logo, "D1")
    ws["A1"] = "Mangrove Canopy Height - Results"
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
    for t in [f"Processing pixel size: {r['res']:.2f} m",
              f"Cell size (Height per cell sheet): {r['cell']:g} m",
              r["method"]]:
        ws.cell(row=row, column=1, value=t); row += 1
    if inputs:
        row += 1
        ws.cell(row=row, column=1, value="Input data").font = Font(bold=True, color=GREEN, size=12); row += 1
        for k, v in inputs.items():
            ws.cell(row=row, column=1, value=k); ws.cell(row=row, column=2, value=str(v)); row += 1
    img = XLImage(_map_png(r)); k = 560 / img.width
    img.width, img.height = int(img.width * k), int(img.height * k)
    ws.add_image(img, "D6")

    # ---- 2. Height classes -------------------------------------------------
    wh = wb.create_sheet("Height classes")
    wh["A1"] = f"{r['label']} area by height class"
    wh["A1"].font = Font(bold=True, size=14, color=GREEN)
    header_row(wh, 3, ["Height class", "Area (ha)", "Share (%)"], [16, 14, 14])
    tot = sum(a for _, a in r["hist"]) or 1
    for i, (lab, a) in enumerate(r["hist"], start=4):
        wh.cell(row=i, column=1, value=lab)
        wh.cell(row=i, column=2, value=a).number_format = "0.000"
        wh.cell(row=i, column=3, value=a / tot * 100).number_format = "0.0"
    if r["hist"]:
        ch = BarChart(); ch.title = "Area by canopy height"; ch.legend = None
        ch.y_axis.title = "Area (ha)"; ch.x_axis.title = "Canopy height"
        last = 3 + len(r["hist"])
        ch.add_data(Reference(wh, min_col=2, min_row=3, max_row=last), titles_from_data=True)
        ch.set_categories(Reference(wh, min_col=1, min_row=4, max_row=last))
        ch.width, ch.height = 18, 9
        wh.add_chart(ch, "E3")

    # ---- 3. Height per cell -------------------------------------------------
    df = cell_table(r)
    if len(df) > 1_000_000:
        log(f"  Excel limit: only the first 1,000,000 of {len(df):,} cells written")
        df = df.iloc[:1_000_000]
    wp = wb.create_sheet("Height per cell")
    header_row(wp, 1, list(df.columns), [8, 13, 13] + [16] * (len(df.columns) - 3))
    fmt = ["0", "0.0", "0.0"] + ["0.00"] * len(CELL_KEYS)
    for i, rec in enumerate(df.itertuples(index=False), start=2):
        for j, v in enumerate(rec, 1):
            if j == 1:
                val = int(v)
            else:
                val = float(v) if np.isfinite(v) else None
            wp.cell(row=i, column=j, value=val).number_format = fmt[j - 1]
    wp.freeze_panes = "D2"
    wp.auto_filter.ref = wp.dimensions
    if len(df):
        hcol = get_column_letter(4 + CELL_KEYS.index("h_p90"))
        wp.conditional_formatting.add(f"{hcol}2:{hcol}{len(df) + 1}",
            ColorScaleRule(start_type="min", start_color="440154",
                           mid_type="percentile", mid_value=50, mid_color="21918C",
                           end_type="max", end_color="FDE725"))

    # ---- 4. Column guide ----------------------------------------------------
    wg = wb.create_sheet("Column guide")
    wg["A1"] = "What each column means"; wg["A1"].font = Font(bold=True, size=14, color=GREEN)
    wg["A2"] = (f"Values are calculated from the Canopy Height Model for every "
                f"{r['cell']:g} m x {r['cell']:g} m cell that contains "
                f"{r['label'].lower()}.")
    wg["A2"].alignment = wrap; wg.merge_cells("A2:D2"); wg.row_dimensions[2].height = 32
    header_row(wg, 4, ["Column", "Unit", "What it is", "How it is calculated"], [30, 10, 40, 50])
    rows = [("Easting / Northing", "m", "Centre of the cell",
             "Same coordinate system as the input rasters")]
    rows += [CELL_INFO[k] for k in CELL_KEYS]
    for i, vals in enumerate(rows, start=5):
        for j, v in enumerate(vals, 1):
            c = wg.cell(row=i, column=j, value=v); c.alignment = wrap; c.border = thin
            if i % 2 == 0: c.fill = band
        wg.cell(row=i, column=1).font = Font(bold=True)
        wg.row_dimensions[i].height = 30

    wb.save(xlsx_path)
    log(f"Excel saved: {xlsx_path}")
    return xlsx_path


# =============================================================================
# FULL RUN (called by the window)
# =============================================================================
def run(dsm_path, dtm_path, out_dir, ndvi_path=None, project="Mangrove site",
        ndvi_thr=0.3, min_height=1.0, max_height=60.0, cell_size=20.0,
        proc_res=0.5, log=print):
    os.makedirs(out_dir, exist_ok=True)

    log("Step 1/4  Reading and aligning rasters")
    dsm, dtm, ndvi, res, (x0, y0), crs = read_aligned(
        dsm_path, dtm_path, ndvi_path, proc_res, log)
    r = process(dsm, dtm, ndvi, res, (x0, y0), ndvi_thr, min_height, max_height,
                cell_size, log)
    del dsm, dtm, ndvi

    log("Saving results")
    tif = os.path.join(out_dir, "CHM.tif")
    write_tif(tif, r["chm"], crs, x0, y0, res, "Canopy height (m)")
    log(f"GeoTIFF saved: {tif}")
    inputs = {"DSM": dsm_path, "DTM": dtm_path}
    if ndvi_path:
        inputs["NDVI"] = ndvi_path
    xlsx = os.path.join(out_dir, "Height_Results.xlsx")
    try:
        export_excel(r, xlsx, project, inputs, log)
    except PermissionError:
        raise PermissionError("Cannot save Height_Results.xlsx - it is open in Excel. "
                              "Close it and press RUN again.")
    r["files"] = dict(tif=tif, xlsx=xlsx)
    log("Finished. Outputs in: " + out_dir)
    return r
