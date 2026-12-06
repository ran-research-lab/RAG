# Landslide overlap chain (QGIS)

Scripts that compare polygon layers from successive years (Y1, Y2, ..., YN) and
split them into pieces according to how the years overlap. The method was built
for landslide inventories and is tested here on a small synthetic dataset
(`test_shapes`).

## The algorithm

Start with Y1 and Y2 and produce these sets:

| Label | Pieces |
|---|---|
| `y1\|y2:hm` | Y1 minus Y2 (minus singletons) |
| `y1_y2:ove` | Y1 intersected with Y2 |
| `y1_y2:non-ove` | Y2 minus Y1, only for Y2 parts that overlap Y1 |
| `y1_y2_singletons` | parts of either year that share no area with the other |
| `y1_y2` | union of the four sets above, used in the next step |

Then repeat with `y1_y2` and Y3, then `y1_y2_y3` and Y4, until YN.
`figureExample.png` shows an example with three years.

Each output piece has these fields:

- `label`: the layer it belongs to
- `src_fids`: the original feature IDs it comes from, e.g. `y1:3;y2:7`
- `AREA`: the piece's area
- `set` (union layers only): `hm`, `ove`, `non` or `singles`

After every step the script checks that the union layer's total area equals the
area of the union of all years seen so far.

## Files

| File | What it is |
|---|---|
| `singleQgisChain.py` | Main script: runs the chain and writes every layer to one GeoPackage |
| `overlapPieces01.py` | Another approach: splits all layers into every overlap region at once |
| `createIntCombos.py` | Builds the synthetic test layers (rectangles, circles, triangles, ...) |
| `symbol01.py` | Gives each layer of a QGIS project its own fill colour |
| `singleQgisChain-old02.py`, `-old03.py` | Earlier versions of the main script |
| `test_shapes.gdb`, `test_shapes/` | Synthetic test data (FileGDB and shapefiles), layers `y1` to `y4` |
| `test_shapes.qgz` | QGIS project for the test data |
| `landslides.qgs`, `landslidesReprojected.qgz`, `singletonProject.qgz` | QGIS projects for the real data (the data itself is not in this repository) |
| `landslideLayers.qml`, `symbology-style.db` | QGIS styles |
| `config` | Shell variables for running scripts with the Python bundled in QGIS |

## Requirements

- QGIS 4.2.3 on macOS (`/Applications/QGIS-final-4_2_3.app`). The scripts use
  the Python, GDAL and Processing framework that ship with QGIS.

## Running

From this folder, load the environment and run the main script with the
Python bundled in QGIS:

```bash
source config
"$APP/Contents/MacOS/python3.12" singleQgisChain.py
```

Before running, edit these settings at the top of `singleQgisChain.py`:

- `GDB` and `LAYERS`: the input data source and its year layers, in order
- `OUT_DIR`: where the output GeoPackage `landslide_chain.gpkg` is written

The script currently has `breakpoint()` calls for debugging. Remove them, or
type `c` at each `(Pdb)` prompt, to run it to the end.

## Data

The real landslide inventory (`EGU_Landslides.gdb`) is not included. Only the
synthetic test data is.
