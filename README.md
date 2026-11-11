# Mangrove Canopy Height Tool — Autonomous Pioneer

Double-click **MangroveTool.exe**. No Python needed.

## How to use (3 steps)

1. **Input data**: choose the DSM and DTM GeoTIFFs.
   They must cover the same area and use a coordinate system in metres (e.g. UTM).
   Different resolutions are fine.
   **NDVI** is optional: add it to keep only green (mangrove) canopy, or leave it empty.
2. **Output**: type a site name and choose a folder.
3. Press **RUN**. The height map appears on the right and two files are saved.

No field data is needed.

## Outputs

| File | Contents |
|---|---|
| `CHM.tif` | Canopy height in metres for every pixel (GeoTIFF, for GIS) |
| `Height_Results.xlsx` | Summary + height map, area per 1 m height class (with chart), height per 20 m cell, column guide |

## What is calculated

| Result | How |
|---|---|
| Canopy Height Model | **CHM = DSM − DTM** (negatives → 0, spikes above 60 m removed) |
| Canopy area | CHM ≥ 1 m (and NDVI ≥ 0.30 when NDVI is given → mangrove area) |
| Height statistics | Mean, median, P90, maximum and variability of canopy height |

### Height per cell (Excel sheet "Height per cell")

| Column | Unit | Meaning |
|---|---|---|
| Mean canopy height | m | Average tree height in the cell |
| Maximum canopy height | m | Tallest tree in the cell |
| Top canopy height (P90) | m | Height 90% of the canopy is below |
| Height variability | m | How uneven the canopy is |
| Canopy cover | % | Share of the cell covered by canopy |

## Advanced settings (click "▸ Advanced settings")

| Setting | Default | When to change |
|---|---|---|
| Min canopy height | 1.0 m | Lower (e.g. 0.5) for very young / dwarf mangrove |
| Max valid height | 60 m | Removes spikes (birds, errors) |
| NDVI threshold | 0.30 | Only used with NDVI. Raise to 0.4–0.5 if mudflats show as mangrove |
| Cell size in Excel table | 20 m | Size of the cells in the "Height per cell" sheet |
| Processing resolution | 0.5 m | Raise to 1.0 m if a large site runs out of memory |

## Notes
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

For a new version, change `AppVersion` at the top of `installer.iss`; installing the
new setup upgrades the old one.

To test without building, double-click **`run_from_python.bat`**.
