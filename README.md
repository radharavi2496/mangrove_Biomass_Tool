# Mangrove Height & Biomass Tool — Autonomous Pioneer

Double-click **MangroveTool.exe**. No Python needed.

## How to use (3 steps)

1. **Input data**: choose the DSM, DTM and NDVI GeoTIFFs.
   They must cover the same area and use a coordinate system in metres (e.g. UTM).
   Different resolutions are fine (e.g. DSM/DTM 10 cm, NDVI 2 cm).
   **GNDVI** and **NDRE** are optional: add them if you have them, or leave them empty.
2. **Output**: type a site name and choose a folder.
3. Press **RUN**. Maps appear on the right. Then use the download buttons.

No field data is needed.

## What is calculated

| Result | How |
|---|---|
| Canopy Height Model | **CHM = DSM − DTM** (negatives → 0, spikes above 60 m removed) |
| Mangrove area | NDVI ≥ 0.30 **and** CHM ≥ 1 m |
| Biomass (AGB, Mg/ha) | **AGB = 2.248 × H^1.81 × canopy cover** |
| Carbon / CO₂e | Above-ground + root (+ optional soil) carbon → CO₂e — see **Carbon** below |

- **H** = mean canopy height of the mangrove in each 20 m cell (from the CHM)
- **Canopy cover** = share of the cell that is mangrove (from NDVI + CHM)
- **2.248 and 1.81** come from Suwa et al. (2021), *Estuarine, Coastal and Shelf Science* 248: 106937,
  a common height–biomass model for Asian mangroves (ln AGB = 0.81 + 1.81 ln H).
  They can be changed in Advanced settings if a local equation is available.

## Carbon

Carbon is calculated for every biomass cell from the biomass map:

| Pool | Equation | Default | Source |
|---|---|---|---|
| Above-ground carbon (AGC) | AGB × CF_ag | CF_ag = 0.451 | IPCC 2013 Wetlands Supplement, Table 4.2 |
| Root biomass (BGB) | AGB × R | R = 0.29 (tropical dry) | IPCC 2013 Wetlands Supplement, Table 4.5 (tropical wet 0.49, subtropical 0.96) |
| Root carbon (BGC) | BGB × CF_bg | CF_bg = 0.39 | Kauffman & Donato (2012), CIFOR Working Paper 86 |
| Soil carbon (SOC) | SOC stock × canopy cover | 0 = not included | Your value, e.g. 43 Mg C/ha for Red Sea *A. marina* (Almahasheer et al. 2017) or 386 Mg C/ha IPCC global default (top 1 m) |
| **Total carbon** | AGC + BGC + SOC | | |
| **CO₂e** | Total carbon × 44/12 | | |

All four values can be changed in **Advanced settings → Carbon**. Choosing a
**Climate zone** fills in the IPCC root:shoot ratio; type your own value for a local ratio.
The carbon report includes a table showing how the total changes with the root:shoot ratio.


| Tab | Shows |
|---|---|
| Canopy Height | CHM in metres |
| Mangrove Area | Mangrove vs other (water, mudflat, bare ground) |
| Biomass | Above-ground biomass, Mg/ha |
| Carbon | Total carbon, CO₂e, above-ground carbon or root carbon (pick from the list) |
| ⇆ Swipe | Two layers split by a line. Pick a left and right layer and drag the slider (GNDVI and NDRE appear here when given) |
| Summary | Key numbers and the list of predictors |
| Log | Progress messages and any errors |

Every map can be zoomed, panned and saved with the small toolbar under it.

## Downloads

| Button | You get |
|---|---|
| **PDF report** | Key results, method, the 3 maps, the split comparison, how biomass was calculated |
| **Excel** | Summary + maps, a **Predictors** table (one row per cell), and a Predictor guide |
| **Open output folder** | `CHM.tif`, `Mangrove_area.tif`, `AGB.tif`, `Predictors.tif` (for GIS), PNG maps, `Summary.txt` |

### Carbon deliverables (section 5 of the window)

| Button / file | You get |
|---|---|
| **Carbon report (PDF)** | Key carbon results, carbon by pool, total carbon and CO₂e maps, above-ground and root carbon maps, method, parameters, root:shoot sensitivity, sources and limitations |
| **Carbon Excel** | Carbon summary, Carbon pools (with chart and sensitivity table), Carbon maps, **Carbon per cell** table, Method & sources |
| `Carbon.tif` | 5 bands for GIS: AGC, BGC, SOC, total carbon (Mg C/ha), CO₂e (Mg/ha) |
| `Map_Carbon.png`, `Map_CO2e.png`, `Map_Carbon_Pools.png` | Carbon map images |
| `Carbon_Summary.txt` | Carbon results, equations and sources as text |

## The predictors (calculated for every 20 m cell)

| Predictor | Unit | Meaning | In biomass equation |
|---|---|---|---|
| Mean canopy height | m | Average tree height in the cell | **Yes** |
| Canopy cover | % | Share of the cell that is mangrove | **Yes** |
| Maximum canopy height | m | Tallest tree | reference |
| Top canopy height (P90) | m | Height 90% of the canopy is below | reference |
| Height variability | m | How uneven the canopy is | reference |
| Mean NDVI | index | Greenness / leaf density | reference |
| Ground elevation | m | Ground height, linked to tidal flooding | reference |
| Height × NDVI | – | Tall and dense together | reference |
| Mean GNDVI *(if given)* | index | Chlorophyll content of the canopy | reference |
| Mean NDRE *(if given)* | index | Canopy vigour; works where NDVI saturates | reference |

The reference predictors are included so a local model can be built later if field data becomes available.

## Advanced settings (click "▸ Advanced settings")

| Setting | Default | When to change |
|---|---|---|
| NDVI threshold | 0.30 | Raise to 0.4–0.5 if mudflats or water show as mangrove |
| Min canopy height | 1.0 m | Lower (e.g. 0.5) for very young / dwarf mangrove |
| Max valid height | 60 m | Removes spikes (birds, errors) |
| Biomass cell size | 20 m | Size of the cells in the biomass map and Excel table |
| Processing resolution | 0.5 m | Raise to 1.0 m if a large site runs out of memory |
| Biomass equation a, b | 2.248, 1.81 | Only if you have a local mangrove equation |
| Climate zone (root:shoot) | Tropical dry (0.29) | Match the site's IPCC climate domain, or "Custom" |
| Carbon fraction of AGB | 0.451 | Only if you have a local value |
| Carbon fraction of roots | 0.39 | Only if you have a local value |
| Soil carbon (Mg C/ha) | 0 (off) | Enter a soil carbon stock to include soil carbon |

## Notes
- Biomass comes from a published equation, not from field measurements at this site, so it is an estimate.
- Carbon uses IPCC default factors on that biomass, so it is also an estimate, not a verified carbon credit.
- If the DTM came from drone photos, check it under dense canopy: a ground surface that sits
  too high makes the canopy look shorter than it is.

---

## For the developer: building the installer

**Once, on your Windows PC:**
1. Install **Python 3.10–3.12** (tick "Add Python to PATH").
2. Install **Inno Setup 6.3 or newer** (free): https://jrsoftware.org/isdl.php

**Every time you want a new installer:**
1. Double-click **`build_installer.bat`** (takes ~10 minutes).
2. Send the client the single file **`installer\MangroveTool_Setup_v1.0.exe`**.

The client double-clicks it, clicks Next → Install, and starts the tool from the
Start menu or desktop. No admin rights needed. It can be removed via
Windows Settings → Apps.

For a new version, change `AppVersion` at the top of `installer.iss`; installing the
new setup upgrades the old one.

To test without building, double-click **`run_from_python.bat`**.
