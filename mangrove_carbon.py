"""
mangrove_carbon.py  -  carbon stock module for the Mangrove Height & Biomass Tool
================================================================================

Turns the above-ground biomass (AGB) map from mangrove_core into carbon stocks
and CO2 equivalent, per biomass cell and for the whole site.

CARBON POOLS (all in Mg = tonnes per hectare of cell)
    AGC  = AGB x CF_ag                      above-ground carbon
    BGB  = AGB x R                          below-ground (root) biomass
    BGC  = BGB x CF_bg                      below-ground (root) carbon
    SOC  = soil carbon stock x canopy cover (optional, 0 = not included)
    Total carbon = AGC + BGC + SOC
    CO2e = Total carbon x 44/12

DEFAULTS
    CF_ag = 0.451  IPCC 2013 Wetlands Supplement, Table 4.2 (mangrove AGB)
    R     = 0.29   IPCC 2013 Wetlands Supplement, Table 4.5 (tropical dry)
                   (0.49 tropical wet, 0.96 subtropical)
    CF_bg = 0.39   Kauffman & Donato (2012), CIFOR Working Paper 86 (roots)
    SOC   = 0      not included unless the user enters a value, e.g.
                   43 Mg C/ha  Red Sea A. marina, top 1 m (Almahasheer et al. 2017)
                   386 Mg C/ha IPCC 2013 Table 4.11 global default, top 1 m

DELIVERABLES (in addition to the biomass deliverables)
    Carbon.tif            5 bands: AGC, BGC, SOC, Total C (Mg C/ha), CO2e (Mg/ha)
    Map_Carbon.png        total carbon stock map
    Map_CO2e.png          CO2 equivalent map
    Map_Carbon_Pools.png  AGC / BGC maps + pool breakdown chart
    Carbon_Summary.txt
    Mangrove_Carbon_Report.pdf   (download button)
    Mangrove_Carbon_Results.xlsx (download button)
"""

import os
import datetime
import warnings
import numpy as np

import mangrove_core as core

CO2_PER_C = 44.0 / 12.0          # 3.667 t CO2 per t C

CARBON_DEFAULTS = dict(cf_ag=0.451, rs_ratio=0.29, cf_bg=0.39, soc_stock=0.0)

# root:shoot ratio presets (IPCC 2013 Wetlands Supplement, Table 4.5)
CLIMATE_R = {
    "Tropical dry": 0.29,
    "Tropical wet": 0.49,
    "Subtropical": 0.96,
}

SOURCES = {
    "cf_ag": "IPCC (2014) 2013 Supplement to the 2006 IPCC Guidelines: Wetlands, Ch. 4, "
             "Table 4.2 - carbon fraction of above-ground mangrove biomass = 0.451",
    "rs_ratio": "IPCC (2014) 2013 Wetlands Supplement, Ch. 4, Table 4.5 - root:shoot ratio "
                "of mangroves: tropical dry 0.29, tropical wet 0.49, subtropical 0.96",
    "cf_bg": "Kauffman J.B. & Donato D.C. (2012) Protocols for the measurement, monitoring and "
             "reporting of structure, biomass and carbon stocks in mangrove forests. "
             "CIFOR Working Paper 86 - root carbon fraction = 0.39",
    "soc": "Optional user value. Examples: 43 Mg C/ha (Red Sea Avicennia marina, top 1 m; "
           "Almahasheer et al. 2017, Sci. Rep. 7: 9700); 386 Mg C/ha (IPCC 2013 Wetlands "
           "Supplement Table 4.11 global default, top 1 m)",
    "co2": "CO2 equivalent = carbon x 44/12 (molecular weight ratio of CO2 to C)",
}

PARAM_INFO = [
    # key, label, unit
    ("cf_ag", "Carbon fraction of above-ground biomass (CF_ag)", "t C / t biomass"),
    ("rs_ratio", "Root:shoot ratio (R)", "t root / t AGB"),
    ("cf_bg", "Carbon fraction of root biomass (CF_bg)", "t C / t biomass"),
    ("soc_stock", "Soil organic carbon stock (SOC)", "Mg C / ha of mangrove"),
]

CARBON_MAPS = {
    "total_c": ("Total Carbon Stock", "Carbon (Mg C/ha)", "YlOrBr"),
    "co2e": ("CO₂ Equivalent", "CO₂e (Mg/ha)", "BuGn"),
    "agc": ("Above-Ground Carbon", "AGC (Mg C/ha)", "Greens"),
    "bgc": ("Below-Ground (Root) Carbon", "BGC (Mg C/ha)", "Oranges"),
}

POOL_COLORS = {"Above-ground carbon": "#2e8b57", "Below-ground (root) carbon": "#a0522d",
               "Soil organic carbon": "#6b4f2a"}


# =============================================================================
# CALCULATION
# =============================================================================
def compute_carbon(result, cf_ag=0.451, rs_ratio=0.29, cf_bg=0.39, soc_stock=0.0,
                   log=print, **_):
    """
    Adds result["carbon"] (per-cell arrays, totals, stats) and returns it.
    result is the dict returned by mangrove_core.process().
    """
    for name, v, lo, hi in (("Carbon fraction AGB", cf_ag, 0.3, 0.6),
                            ("Root:shoot ratio", rs_ratio, 0.0, 3.0),
                            ("Carbon fraction roots", cf_bg, 0.2, 0.6),
                            ("Soil carbon stock", soc_stock, 0.0, 3000.0)):
        if not (lo <= v <= hi):
            raise ValueError(f"{name} = {v:g} is outside the plausible range {lo:g} - {hi:g}.")

    agb = result["agb"]
    cover = result["pred"]["cover"]
    cell = result["cell"]
    cell_ha = cell * cell / 1e4
    area_ha = float(result["mask"].sum() * result["res"] ** 2 / 1e4)

    has = np.isfinite(agb)
    agc = agb * cf_ag
    bgb = agb * rs_ratio
    bgc = bgb * cf_bg
    soc = np.where(has, soc_stock * np.nan_to_num(cover), np.nan)
    total = agc + bgc + soc
    co2e = total * CO2_PER_C

    def tot(a):
        return float(np.nansum(a) * cell_ha)

    t = {"Above-ground carbon": tot(agc), "Below-ground (root) carbon": tot(bgc),
         "Soil organic carbon": tot(soc)}
    total_t = sum(t.values())
    biomass_c = t["Above-ground carbon"] + t["Below-ground (root) carbon"]

    with warnings.catch_warnings():
        warnings.simplefilter("ignore", RuntimeWarning)
        mean_total = float(np.nanmean(total))

    stats = {
        "Mangrove area": f"{area_ha:,.2f} ha",
        "Above-ground biomass (AGB)": f"{tot(agb):,.1f} t",
        "Below-ground biomass (BGB)": f"{tot(bgb):,.1f} t",
        "Above-ground carbon (AGC)": f"{t['Above-ground carbon']:,.1f} t C",
        "Below-ground carbon (BGC)": f"{t['Below-ground (root) carbon']:,.1f} t C",
        "Soil organic carbon (SOC)": (f"{t['Soil organic carbon']:,.1f} t C" if soc_stock > 0
                                      else "not included"),
        "Total carbon stock": f"{total_t:,.1f} t C",
        "CO2 equivalent": f"{total_t * CO2_PER_C:,.1f} t CO2e",
        "Mean carbon density (cells)": f"{mean_total:,.1f} Mg C/ha",
        "Carbon per ha of mangrove": f"{total_t / area_ha:,.1f} Mg C/ha" if area_ha else "-",
    }

    # sensitivity of the biomass-carbon total to the root:shoot ratio
    sens = []
    for zone, r in CLIMATE_R.items():
        c = t["Above-ground carbon"] + tot(agb) * r * cf_bg + t["Soil organic carbon"]
        sens.append((zone, r, c, c * CO2_PER_C))

    log(f"  Carbon: AGC {t['Above-ground carbon']:,.1f} t C + BGC "
        f"{t['Below-ground (root) carbon']:,.1f} t C"
        + (f" + SOC {t['Soil organic carbon']:,.1f} t C" if soc_stock > 0 else "")
        + f" = {total_t:,.1f} t C = {total_t * CO2_PER_C:,.1f} t CO2e")

    c = dict(agc=agc, bgb=bgb, bgc=bgc, soc=soc, total_c=total, co2e=co2e,
             totals=t, total_t=total_t, biomass_c_t=biomass_c,
             co2e_t=total_t * CO2_PER_C, area_ha=area_ha, stats=stats, sensitivity=sens,
             params=dict(cf_ag=cf_ag, rs_ratio=rs_ratio, cf_bg=cf_bg, soc_stock=soc_stock))
    result["carbon"] = c

    # swipe-viewer layers
    H, W = agb.shape
    ext = (result["x0"], result["x0"] + W * cell, result["y0"] - H * cell, result["y0"])
    result.setdefault("layers", {})
    result["layers"]["Total carbon (Mg C/ha)"] = (total, ext, "YlOrBr")
    result["layers"]["CO2e (Mg/ha)"] = (co2e, ext, "BuGn")
    return c


def zone_for_r(r):
    for z, v in CLIMATE_R.items():
        if abs(v - r) < 1e-9:
            return z
    return "Custom"


def method_lines(p):
    lines = [
        f"AGC = AGB x {p['cf_ag']:g}",
        f"BGB = AGB x {p['rs_ratio']:g}   ({zone_for_r(p['rs_ratio'])} root:shoot ratio)",
        f"BGC = BGB x {p['cf_bg']:g}",
    ]
    if p["soc_stock"] > 0:
        lines.append(f"SOC = {p['soc_stock']:g} Mg C/ha x canopy cover")
    else:
        lines.append("SOC = not included (soil carbon stock set to 0)")
    lines += ["Total carbon = AGC + BGC + SOC", "CO2e = Total carbon x 44/12 (3.667)"]
    return lines


# =============================================================================
# MAPS
# =============================================================================
def draw_carbon_map(fig, result, which, ax=None):
    own = ax is None
    if own:
        fig.clear()
        ax = fig.add_subplot(111)
    r, c = result, result["carbon"]
    arr = c[which]
    title, label, cmap = CARBON_MAPS[which]
    H, W = arr.shape
    px = r["cell"]
    ext = (r["x0"], r["x0"] + W * px, r["y0"] - H * px, r["y0"])
    fin = arr[np.isfinite(arr)]
    vmax = max(float(np.percentile(fin, 99)) if fin.size else 1.0, 1e-6)
    im = ax.imshow(arr, extent=ext, cmap=cmap, vmin=0, vmax=vmax, interpolation="nearest")
    fig.colorbar(im, ax=ax, shrink=0.8).set_label(label)
    if which == "co2e":
        sub = f"Total {c['co2e_t']:,.1f} t CO₂e"
    elif which == "total_c":
        sub = f"Total {c['total_t']:,.1f} t C | {c['stats']['Carbon per ha of mangrove']} of mangrove"
    elif which == "agc":
        sub = f"Total {c['totals']['Above-ground carbon']:,.1f} t C"
    else:
        sub = f"Total {c['totals']['Below-ground (root) carbon']:,.1f} t C"
    ax.set_title(f"{title}\n{sub}", fontsize=10)
    ax.set_xlim(ext[0], ext[1]); ax.set_ylim(ext[2], ext[3])
    core._decorate(ax, ext)
    if own:
        fig.tight_layout()


def draw_pool_chart(ax, result):
    c = result["carbon"]
    pools = [(k, v) for k, v in c["totals"].items()
             if v > 0 or k != "Soil organic carbon"]
    names = [k for k, _ in pools]
    vals = [v for _, v in pools]
    bars = ax.barh(names[::-1], vals[::-1], color=[POOL_COLORS[k] for k in names[::-1]])
    tot = sum(vals) or 1
    for b, v in zip(bars, vals[::-1]):
        ax.text(b.get_width(), b.get_y() + b.get_height() / 2,
                f"  {v:,.1f} t C ({v / tot * 100:.0f}%)", va="center", fontsize=8)
    ax.set_xlabel("Carbon stock (t C)", fontsize=9)
    ax.set_xlim(0, max(vals) * 1.45 if max(vals) > 0 else 1)
    ax.tick_params(labelsize=8)
    ax.spines[["top", "right"]].set_visible(False)
    ax.set_title("Carbon by pool", fontsize=10)


def save_carbon_outputs(result, out_dir, crs, log=print):
    """GeoTIFF + PNG maps + text summary in the output folder."""
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg

    r, c = result, result["carbon"]
    core.write_tif(os.path.join(out_dir, "Carbon.tif"),
                   [c["agc"], c["bgc"], c["soc"], c["total_c"], c["co2e"]],
                   crs, r["x0"], r["y0"], r["cell"],
                   ["AGC_MgC_ha", "BGC_MgC_ha", "SOC_MgC_ha", "TotalC_MgC_ha", "CO2e_Mg_ha"])
    for which, fn in (("total_c", "Map_Carbon.png"), ("co2e", "Map_CO2e.png")):
        fig = Figure(figsize=(8, 7), dpi=150); FigureCanvasAgg(fig)
        draw_carbon_map(fig, r, which)
        fig.savefig(os.path.join(out_dir, fn))

    fig = Figure(figsize=(15, 6.5), dpi=120, layout="constrained"); FigureCanvasAgg(fig)
    a1, a2, a3 = fig.subplots(1, 3, gridspec_kw=dict(width_ratios=[1, 1, 0.9]))
    draw_carbon_map(fig, r, "agc", ax=a1)
    draw_carbon_map(fig, r, "bgc", ax=a2)
    draw_pool_chart(a3, r)
    fig.savefig(os.path.join(out_dir, "Map_Carbon_Pools.png"))

    with open(os.path.join(out_dir, "Carbon_Summary.txt"), "w") as fh:
        fh.write(carbon_summary_text(r))
    log("  Carbon outputs saved (Carbon.tif, Map_Carbon*.png, Map_CO2e.png, Carbon_Summary.txt)")


def carbon_summary_text(result, inputs=None):
    c = result["carbon"]
    lines = ["MANGROVE CARBON STOCK - SUMMARY", "=" * 44, ""]
    if inputs:
        lines += [f"{k:<28}: {v}" for k, v in inputs.items()] + [""]
    lines += [f"{k:<28}: {v}" for k, v in c["stats"].items()]
    lines += ["", "Method"]
    lines += ["  " + m for m in method_lines(c["params"])]
    lines += ["", "Sources"]
    lines += ["  - " + SOURCES[k] for k in ("cf_ag", "rs_ratio", "cf_bg", "soc", "co2")]
    lines += ["  - Biomass: " + core.EQUATION_SOURCE]
    return "\n".join(lines)


# =============================================================================
# PDF CARBON REPORT
# =============================================================================
def export_carbon_report(result, pdf_path, project="Mangrove site", inputs=None, log=print):
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.backends.backend_pdf import PdfPages
    from matplotlib.lines import Line2D

    A4 = (8.27, 11.69)
    r, c = result, result["carbon"]
    p = c["params"]

    def page():
        f = Figure(figsize=A4, dpi=100); FigureCanvasAgg(f)
        return f

    def footer(f, n):
        f.add_artist(Line2D([0.06, 0.94], [0.045, 0.045], color="#1e8fa3", lw=0.8,
                            transform=f.transFigure))
        core._logo(f, [0.06, 0.005, 0.10, 0.037])
        f.text(0.5, 0.018, f"{project}  |  Mangrove Carbon Stock Report",
               ha="center", fontsize=7, color="0.4")
        f.text(0.94, 0.018, f"{core.COMPANY}  |  page {n}", ha="right", fontsize=7, color="0.4")

    def styled_table(ax, rows, cols, widths, fs=9.5, sc=1.55):
        t = ax.table(cellText=rows, colLabels=cols, loc="upper left",
                     colWidths=widths, cellLoc="left")
        t.auto_set_font_size(False); t.set_fontsize(fs); t.scale(1, sc)
        for (i, j), cl in t.get_celld().items():
            cl.set_edgecolor("0.8")
            if i == 0:
                cl.set_facecolor("#7a4a12"); cl.set_text_props(color="white", fontweight="bold")
            elif i % 2 == 0:
                cl.set_facecolor("#f7f1e8")
        return t

    BROWN = "#7a4a12"
    with PdfPages(pdf_path) as pdf:
        n = 1
        # ---- page 1: cover + key results + pools
        f = page()
        core._logo(f, [0.70, 0.86, 0.24, 0.12])
        f.text(0.08, 0.93, "Mangrove Carbon Stock\n& CO₂ Equivalent Report",
               fontsize=20, fontweight="bold", va="top", color=BROWN)
        f.text(0.08, 0.84, f"Site: {project}", fontsize=12)
        f.text(0.08, 0.815, f"Date: {datetime.date.today():%d %B %Y}", fontsize=10, color="0.3")
        f.text(0.08, 0.79, f"Prepared by: {core.COMPANY}", fontsize=10, color="0.3")

        f.text(0.08, 0.76, "Key results", fontsize=13, fontweight="bold")
        ax = f.add_axes([0.08, 0.42, 0.84, 0.33]); ax.axis("off")
        styled_table(ax, [[k, v] for k, v in c["stats"].items()], ["Indicator", "Value"],
                     [0.5, 0.5])
        ax = f.add_axes([0.30, 0.16, 0.55, 0.24])
        draw_pool_chart(ax, r)
        f.text(0.08, 0.46, "Carbon pools", fontsize=13, fontweight="bold")
        footer(f, n); pdf.savefig(f); n += 1

        # ---- map pages
        notes = {
            "total_c": "Total carbon stock (above-ground + root" +
                       (" + soil" if p["soc_stock"] > 0 else "") +
                       f") in tonnes of carbon per hectare for each {r['cell']:.0f} m cell. "
                       "Darker = more carbon. Cells only partly covered by mangrove have "
                       "proportionally less carbon.",
            "co2e": "Carbon stock expressed as tonnes of CO₂ equivalent per hectare "
                    "(carbon x 44/12). This is the amount of CO₂ that would be released "
                    "if all of this carbon were oxidised.",
        }
        for k in ("total_c", "co2e"):
            f = page()
            f.text(0.08, 0.95, CARBON_MAPS[k][0], fontsize=16, fontweight="bold", color=BROWN)
            ax = f.add_axes([0.10, 0.25, 0.80, 0.66])
            draw_carbon_map(f, r, k, ax=ax)
            f.text(0.08, 0.17, "How to read this map", fontsize=11, fontweight="bold")
            f.text(0.08, 0.145, notes[k], fontsize=9, va="top", wrap=True)
            footer(f, n); pdf.savefig(f); n += 1

        # ---- pools page: AGC + BGC maps
        f = page()
        f.text(0.08, 0.95, "Above-ground and root carbon", fontsize=16, fontweight="bold",
               color=BROWN)
        ax = f.add_axes([0.10, 0.555, 0.80, 0.355]); draw_carbon_map(f, r, "agc", ax=ax)
        ax = f.add_axes([0.10, 0.085, 0.80, 0.355]); draw_carbon_map(f, r, "bgc", ax=ax)
        footer(f, n); pdf.savefig(f); n += 1

        # ---- method page
        f = page()
        f.text(0.08, 0.93, "How carbon was calculated", fontsize=16, fontweight="bold",
               color=BROWN)
        y = 0.88
        for m in method_lines(p):
            f.text(0.12, y, m, fontsize=11, family="monospace"); y -= 0.028
        f.text(0.08, y - 0.01, "AGB (above-ground biomass, Mg/ha) comes from the canopy height "
               f"model: AGB = {r['agb_a']:g} x H^{r['agb_b']:g} x canopy cover.",
               fontsize=8.5, color="0.3")
        y -= 0.06
        f.text(0.08, y, "Parameters", fontsize=12, fontweight="bold"); y -= 0.01
        ax = f.add_axes([0.08, y - 0.17, 0.84, 0.16]); ax.axis("off")
        srcs = {"cf_ag": "IPCC 2013 Wetlands Suppl., Table 4.2",
                "rs_ratio": "IPCC 2013 Wetlands Suppl., Table 4.5",
                "cf_bg": "Kauffman & Donato 2012 (CIFOR WP 86)",
                "soc_stock": "User input (0 = not included)"}
        styled_table(ax, [[lab, f"{p[k]:g}", u, srcs[k]] for k, lab, u in PARAM_INFO],
                     ["Parameter", "Value", "Unit", "Source"], [0.40, 0.08, 0.18, 0.34],
                     fs=7.5, sc=1.5)
        y -= 0.21
        f.text(0.08, y, "Sensitivity to the root:shoot ratio", fontsize=12, fontweight="bold")
        y -= 0.01
        ax = f.add_axes([0.08, y - 0.10, 0.84, 0.09]); ax.axis("off")
        styled_table(ax, [[z + ("  (used)" if abs(rr - p["rs_ratio"]) < 1e-9 else ""),
                           f"{rr:g}", f"{tc:,.1f}", f"{co:,.1f}"]
                          for z, rr, tc, co in c["sensitivity"]],
                     ["IPCC climate domain", "R", "Total carbon (t C)", "CO₂e (t)"],
                     [0.36, 0.12, 0.26, 0.26], fs=8, sc=1.4)
        f.text(0.08, y - 0.13,
               "The root:shoot ratio is the most uncertain factor. Pick the IPCC climate domain "
               "that matches the site\n(Advanced settings > Climate zone) or enter a local value.",
               fontsize=8.5, va="top", color="0.3", linespacing=1.4)
        footer(f, n); pdf.savefig(f); n += 1

        # ---- sources + limitations page
        f = page()
        f.text(0.08, 0.93, "Sources and limitations", fontsize=16, fontweight="bold",
               color=BROWN)
        y = 0.87
        f.text(0.08, y, "Sources", fontsize=12, fontweight="bold"); y -= 0.03
        for k in ("cf_ag", "rs_ratio", "cf_bg", "soc", "co2"):
            f.text(0.08, y, "• " + SOURCES[k], fontsize=8.5, va="top", wrap=True)
            y -= 0.05
        f.text(0.08, y, "• Biomass: " + core.EQUATION_SOURCE, fontsize=8.5, va="top",
               wrap=True)
        y -= 0.07
        f.text(0.08, y, "Limitations", fontsize=12, fontweight="bold"); y -= 0.02
        f.text(0.08, y,
               "Carbon is derived from modelled biomass and IPCC default factors, not from field "
               "samples at this site.\nErrors in canopy height (e.g. a DTM that sits too high "
               "under dense canopy) carry through to\nbiomass and carbon. The root:shoot ratio "
               "varies widely between sites (see sensitivity table).\nSoil carbon is only "
               "included when a stock is entered; for Red Sea Avicennia marina it is low\n"
               "compared with the global default. Results are stock estimates, not verified "
               "carbon credits.",
               fontsize=9, va="top", linespacing=1.5)
        footer(f, n); pdf.savefig(f); n += 1

    log(f"Carbon report saved: {pdf_path}")
    return pdf_path


# =============================================================================
# EXCEL CARBON WORKBOOK
# =============================================================================
def carbon_table(result):
    """One row per biomass cell that contains mangrove."""
    import pandas as pd
    r, c = result, result["carbon"]
    pred, cell = r["pred"], r["cell"]
    cell_ha = cell * cell / 1e4
    rr, cc = np.nonzero(pred["cover"] > 0)
    return pd.DataFrame({
        "Cell ID": np.arange(1, len(rr) + 1),
        "Easting (m)": r["x0"] + (cc + 0.5) * cell,
        "Northing (m)": r["y0"] - (rr + 0.5) * cell,
        "Mean canopy height (m)": pred["chm_mean"][rr, cc],
        "Canopy cover (%)": pred["cover"][rr, cc] * 100,
        "AGB (Mg/ha)": r["agb"][rr, cc],
        "AGC (Mg C/ha)": c["agc"][rr, cc],
        "BGB (Mg/ha)": c["bgb"][rr, cc],
        "BGC (Mg C/ha)": c["bgc"][rr, cc],
        "SOC (Mg C/ha)": c["soc"][rr, cc],
        "Total carbon (Mg C/ha)": c["total_c"][rr, cc],
        "CO2e (Mg/ha)": c["co2e"][rr, cc],
        "Carbon in cell (t C)": c["total_c"][rr, cc] * cell_ha,
        "CO2e in cell (t)": c["co2e"][rr, cc] * cell_ha,
    })


def _png(result, kind, size=(8, 7), dpi=110):
    import io
    from matplotlib.figure import Figure
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    f = Figure(figsize=size, dpi=dpi); FigureCanvasAgg(f)
    if kind == "pools":
        draw_pool_chart(f.add_subplot(111), result); f.tight_layout()
    else:
        draw_carbon_map(f, result, kind)
    buf = io.BytesIO(); f.savefig(buf, format="png"); buf.seek(0)
    return buf


def export_carbon_excel(result, xlsx_path, project="Mangrove site", inputs=None, log=print):
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as XLImage
    from openpyxl.styles import Font, PatternFill, Alignment, Border, Side
    from openpyxl.formatting.rule import ColorScaleRule
    from openpyxl.chart import BarChart, Reference
    from openpyxl.utils import get_column_letter

    r, c = result, result["carbon"]
    p = c["params"]
    BROWN, LIGHT = "7A4A12", "F7F1E8"
    head = Font(bold=True, color="FFFFFF")
    fill = PatternFill("solid", fgColor=BROWN)
    band = PatternFill("solid", fgColor=LIGHT)
    thin = Border(bottom=Side(style="thin", color="CCCCCC"))
    wrap = Alignment(wrap_text=True, vertical="top")

    def header_row(ws, row, values, widths=None):
        for j, v in enumerate(values, 1):
            cl = ws.cell(row=row, column=j, value=v)
            cl.font, cl.fill = head, fill
            cl.alignment = Alignment(wrap_text=True, vertical="center", horizontal="center")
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

    # ---- 1. Summary ---------------------------------------------------------
    ws = wb.active; ws.title = "Carbon summary"
    lp = core.asset("logo.png")
    if lp:
        logo = XLImage(lp); k = 70 / logo.height
        logo.width, logo.height = int(logo.width * k), int(logo.height * k)
        ws.add_image(logo, "D1")
    ws["A1"] = "Mangrove Carbon Stock - Results"
    ws["A1"].font = Font(bold=True, size=16, color=BROWN)
    ws["A2"] = f"Site: {project}"
    ws["A3"] = f"Date: {datetime.date.today():%d %B %Y}   |   Prepared by: {core.COMPANY}"
    ws["A3"].font = Font(color="666666")
    header_row(ws, 5, ["Indicator", "Value"], [34, 30])
    row = 6
    for kk, v in c["stats"].items():
        ws.cell(row=row, column=1, value=kk)
        ws.cell(row=row, column=2, value=v).font = Font(bold=True)
        if row % 2 == 0:
            for j in (1, 2): ws.cell(row=row, column=j).fill = band
        row += 1
    row += 1
    ws.cell(row=row, column=1, value="Method").font = Font(bold=True, color=BROWN, size=12)
    row += 1
    for m in method_lines(p) + [f"AGB = {r['agb_a']:g} x H^{r['agb_b']:g} x canopy cover"]:
        ws.cell(row=row, column=1, value=m); row += 1
    if inputs:
        row += 1
        ws.cell(row=row, column=1, value="Input data").font = Font(bold=True, color=BROWN, size=12)
        row += 1
        for kk, v in inputs.items():
            ws.cell(row=row, column=1, value=kk); ws.cell(row=row, column=2, value=str(v)); row += 1
    add_img(ws, _png(r, "total_c"), "D6", 560)

    # ---- 2. Carbon pools ----------------------------------------------------
    wpool = wb.create_sheet("Carbon pools")
    wpool["A1"] = "Carbon by pool"; wpool["A1"].font = Font(bold=True, size=14, color=BROWN)
    header_row(wpool, 3, ["Pool", "Carbon (t C)", "CO2e (t)", "Share of total (%)",
                          "Mean per ha of mangrove (Mg C/ha)"], [30, 16, 16, 16, 22])
    pr = 4
    for name, v in c["totals"].items():
        wpool.cell(row=pr, column=1, value=name)
        wpool.cell(row=pr, column=2, value=round(v, 3)).number_format = "#,##0.0"
        wpool.cell(row=pr, column=3, value=f"=B{pr}*44/12").number_format = "#,##0.0"
        wpool.cell(row=pr, column=4, value=f"=IF($B$7=0,0,B{pr}/$B$7*100)").number_format = "0.0"
        wpool.cell(row=pr, column=5,
                   value=f"=B{pr}/{c['area_ha']:.6f}" if c["area_ha"] else 0).number_format = "0.0"
        pr += 1
    wpool.cell(row=pr, column=1, value="Total").font = Font(bold=True)
    for col, fmt in ((2, "#,##0.0"), (3, "#,##0.0"), (4, "0.0"), (5, "0.0")):
        L = get_column_letter(col)
        cl = wpool.cell(row=pr, column=col, value=f"=SUM({L}4:{L}{pr - 1})")
        cl.number_format, cl.font = fmt, Font(bold=True)
    ch = BarChart(); ch.type = "bar"; ch.style = 10
    ch.title = "Carbon stock by pool (t C)"; ch.legend = None
    ch.add_data(Reference(wpool, min_col=2, min_row=3, max_row=6), titles_from_data=True)
    ch.set_categories(Reference(wpool, min_col=1, min_row=4, max_row=6))
    ch.height, ch.width = 7, 16
    wpool.add_chart(ch, "A10")

    wpool.cell(row=26, column=1, value="Sensitivity to the root:shoot ratio").font = \
        Font(bold=True, size=12, color=BROWN)
    header_row(wpool, 27, ["IPCC climate domain", "Root:shoot ratio", "Total carbon (t C)",
                           "CO2e (t)", "Used in this run?"])
    for i, (z, rr, tc, co) in enumerate(c["sensitivity"], start=28):
        wpool.cell(row=i, column=1, value=z)
        wpool.cell(row=i, column=2, value=rr)
        wpool.cell(row=i, column=3, value=round(tc, 3)).number_format = "#,##0.0"
        wpool.cell(row=i, column=4, value=round(co, 3)).number_format = "#,##0.0"
        wpool.cell(row=i, column=5, value="YES" if abs(rr - p["rs_ratio"]) < 1e-9 else "")

    # ---- 3. Maps ------------------------------------------------------------
    wm = wb.create_sheet("Carbon maps")
    wm["A1"] = "Carbon maps"; wm["A1"].font = Font(bold=True, size=16, color=BROWN)
    for i, kind in enumerate(("total_c", "co2e", "agc", "bgc")):
        col = "A" if i % 2 == 0 else "L"
        top = 3 + (i // 2) * 30
        wm[f"{col}{top}"] = CARBON_MAPS[kind][0]
        wm[f"{col}{top}"].font = Font(bold=True, size=12, color=BROWN)
        add_img(wm, _png(r, kind), f"{col}{top + 1}", 620)

    # ---- 4. Per-cell table --------------------------------------------------
    df = carbon_table(r)
    if len(df) > 1_000_000:
        log(f"  Excel limit: only the first 1,000,000 of {len(df):,} cells written")
        df = df.iloc[:1_000_000]
    wc = wb.create_sheet("Carbon per cell")
    header_row(wc, 1, list(df.columns), [8, 13, 13] + [14] * (len(df.columns) - 3))
    fmt = ["0", "0.0", "0.0", "0.00", "0.0"] + ["0.00"] * 7 + ["0.000", "0.000"]
    for i, rec in enumerate(df.itertuples(index=False), start=2):
        for j, v in enumerate(rec, 1):
            val = None if (isinstance(v, float) and not np.isfinite(v)) else \
                (int(v) if j == 1 else float(v))
            wc.cell(row=i, column=j, value=val).number_format = fmt[j - 1]
    wc.freeze_panes = "D2"
    wc.auto_filter.ref = wc.dimensions
    last = len(df) + 1
    tcol = get_column_letter(list(df.columns).index("Total carbon (Mg C/ha)") + 1)
    wc.conditional_formatting.add(f"{tcol}2:{tcol}{last}",
        ColorScaleRule(start_type="min", start_color="FFF7E6",
                       mid_type="percentile", mid_value=50, mid_color="E6A55C",
                       end_type="max", end_color="7A4A12"))
    srow = last + 2
    wc.cell(row=srow, column=1, value="Totals").font = Font(bold=True)
    for name in ("Carbon in cell (t C)", "CO2e in cell (t)"):
        L = get_column_letter(list(df.columns).index(name) + 1)
        cl = wc.cell(row=srow, column=list(df.columns).index(name) + 1,
                     value=f"=SUM({L}2:{L}{last})")
        cl.font, cl.number_format = Font(bold=True), "#,##0.0"

    # ---- 5. Method & sources ------------------------------------------------
    wg = wb.create_sheet("Method & sources")
    wg["A1"] = "How carbon was calculated"; wg["A1"].font = Font(bold=True, size=14, color=BROWN)
    header_row(wg, 3, ["Parameter", "Value", "Unit", "Source"], [44, 10, 22, 90])
    srcs = {"cf_ag": SOURCES["cf_ag"], "rs_ratio": SOURCES["rs_ratio"],
            "cf_bg": SOURCES["cf_bg"], "soc_stock": SOURCES["soc"]}
    for i, (k, lab, u) in enumerate(PARAM_INFO, start=4):
        for j, v in enumerate([lab, p[k], u, srcs[k]], 1):
            cl = wg.cell(row=i, column=j, value=v); cl.alignment = wrap; cl.border = thin
        wg.row_dimensions[i].height = 34
    n = 9
    wg.cell(row=n, column=1, value="Equations").font = Font(bold=True, color=BROWN, size=12)
    n += 1
    for m in method_lines(p):
        wg.cell(row=n, column=1, value=m); n += 1
    n += 1
    wg.cell(row=n, column=1, value="Columns in 'Carbon per cell'").font = \
        Font(bold=True, color=BROWN, size=12); n += 1
    for t in ["AGB = above-ground biomass from canopy height (Mg/ha of cell)",
              "AGC / BGC / SOC = above-ground, root and soil carbon (Mg C/ha of cell)",
              "BGB = root biomass = AGB x root:shoot ratio",
              "Total carbon = AGC + BGC + SOC;  CO2e = Total carbon x 44/12",
              f"Carbon in cell (t C) = Total carbon x cell area ({r['cell']:.0f} m x "
              f"{r['cell']:.0f} m). Sum of this column = total carbon stock.",
              "",
              "Biomass equation source: " + core.EQUATION_SOURCE,
              SOURCES["co2"],
              "",
              "Limitations: estimates from modelled biomass and default factors, not field "
              "samples; not verified carbon credits."]:
        wg.cell(row=n, column=1, value=t); n += 1

    wb.save(xlsx_path)
    log(f"Carbon Excel saved: {xlsx_path}")
    return xlsx_path
