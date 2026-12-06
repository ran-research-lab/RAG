import os
import sys
import shutil

APP = "/Applications/QGIS-final-4_2_3.app"

# Must be set before importing qgis
os.environ.setdefault("PROJ_DATA", f"{APP}/Contents/Resources/qgis/proj")
os.environ.setdefault("PROJ_LIB", os.environ["PROJ_DATA"])
sys.path.append(f"{APP}/Contents/Resources/qgis/python/plugins")

from qgis.core import (QgsApplication, QgsVectorLayer, QgsVectorFileWriter,
                       QgsCoordinateTransformContext)

QgsApplication.setPrefixPath(f"{APP}/Contents/MacOS", True)
qgs = QgsApplication([], False)   # False = no GUI
qgs.initQgis()

import processing
from processing.core.Processing import Processing
Processing.initialize()


# ---------------------------------------------------------------------------
# Inputs: one entry per year, in order (Y1 ... YN)
# ---------------------------------------------------------------------------
GDB = "/Users/rafaelarce/Downloads/GIS_RAFA/EGU_Landslides.gdb"
LAYERS = ["landslides_1973", "landslides_1979", "landslides_1998", "landslides_2006"]
INPUTS = [f"{GDB}|layername={n}" for n in LAYERS]

OUT_DIR = "/Users/rafaelarce/tmp/chain"
os.makedirs(OUT_DIR, exist_ok=True)
GPKG = f"{OUT_DIR}/landslide_chain.gpkg"   # the single output file
SCRATCH = f"{OUT_DIR}/_scratch"            # intermediate files, deleted at the end
os.makedirs(SCRATCH, exist_ok=True)

if os.path.exists(GPKG):                   # start from a clean output file
    os.remove(GPKG)

AREA_FORMULA = "area($geometry)"
MIN_AREA = 0.0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def run(alg, params):
    return processing.run(alg, params)["OUTPUT"]


def safe(name):
    """'y1|y2:hm' -> 'y1_y2_hm' (valid GeoPackage layer name)."""
    return name.replace("|", "_").replace(":", "_").replace("-", "_")


def sp(name, stage):
    """Scratch file for one intermediate step."""
    return f"{SCRATCH}/{safe(name)}_{stage}.gpkg"


def save(path, name):
    """Copy a file-based layer into the single GeoPackage as layer `safe(name)`."""
    src = QgsVectorLayer(path, name, "ogr")
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = "GPKG"
    opts.layerName = safe(name)
    opts.fileEncoding = "UTF-8"
    opts.actionOnExistingFile = (
        QgsVectorFileWriter.CreateOrOverwriteLayer if os.path.exists(GPKG)
        else QgsVectorFileWriter.CreateOrOverwriteFile)
    result = QgsVectorFileWriter.writeAsVectorFormatV3(
        src, GPKG, QgsCoordinateTransformContext(), opts)
    if result[0] != QgsVectorFileWriter.NoError:
        raise RuntimeError(f"Could not save {name}: {result[1]}")


def count(path):
    return QgsVectorLayer(path, "c", "ogr").featureCount()


def total_area(path):
    layer = QgsVectorLayer(path, "a", "ogr")
    return sum(f.geometry().area() for f in layer.getFeatures())


def disjoint(src, name):
    """Turn a year layer into disjoint polygons covering its union, and save it."""
    fixed = run("native:fixgeometries", {'INPUT': src, 'OUTPUT': sp(name, "fix")})
    diss = run("native:dissolve", {
        'INPUT': fixed, 'FIELD': [], 'SEPARATE_DISJOINT': False,
        'OUTPUT': sp(name, "diss"),
    })
    parts = run("native:multiparttosingleparts", {'INPUT': diss, 'OUTPUT': sp(name, "parts")})
    save(parts, name)
    return parts


def finish(raw, name):
    """Clean an overlay result, add 'label' and 'AREA', save it, return its path."""
    fixed = run("native:fixgeometries", {'INPUT': raw, 'OUTPUT': sp(name, "a")})
    single = run("native:multiparttosingleparts", {'INPUT': fixed, 'OUTPUT': sp(name, "b")})
    kept = run("native:extractbyexpression", {
        'INPUT': single, 'EXPRESSION': f"area($geometry) > {MIN_AREA}",
        'OUTPUT': sp(name, "c"),
    })
    bare = run("native:refactorfields", {
        'INPUT': kept, 'FIELDS_MAPPING': [], 'OUTPUT': sp(name, "d"),
    })
    labeled = run("native:fieldcalculator", {
        'INPUT': bare, 'FIELD_NAME': 'label', 'FIELD_TYPE': 2,
        'FIELD_LENGTH': 120, 'FIELD_PRECISION': 0,
        'FORMULA': f"'{name}'", 'OUTPUT': sp(name, "e"),
    })
    final = run("native:fieldcalculator", {
        'INPUT': labeled, 'FIELD_NAME': 'AREA', 'FIELD_TYPE': 0,
        'FIELD_LENGTH': 24, 'FIELD_PRECISION': 6,
        'FORMULA': AREA_FORMULA, 'OUTPUT': sp(name, "f"),
    })
    save(final, name)
    return final


def union_area(paths):
    """Planar area of the geometric union of several layers (for checking)."""
    merged = run("native:mergevectorlayers", {'LAYERS': paths, 'OUTPUT': sp("check", "m")})
    diss = run("native:dissolve", {
        'INPUT': merged, 'FIELD': [], 'SEPARATE_DISJOINT': False,
        'OUTPUT': sp("check", "d"),
    })
    return total_area(diss)


# ---------------------------------------------------------------------------
# Iterative algorithm
# ---------------------------------------------------------------------------
N = len(INPUTS)
names = [f"y{i + 1}" for i in range(N)]

produced = [names[0]]
cur = disjoint(INPUTS[0], names[0])
cur_name = names[0]
seen = [cur]

for k in range(1, N):
    y_name = names[k]
    Y = disjoint(INPUTS[k], y_name)
    seen.append(Y)
    produced.append(y_name)

    hm_name = f"{cur_name}|{y_name}:hm"        # cur minus Y
    ove_name = f"{cur_name}_{y_name}:ove"      # cur intersect Y
    non_name = f"{cur_name}_{y_name}:non-ove"  # Y minus cur
    union_name = f"{cur_name}_{y_name}"        # cur union Y

    hm = finish(run("native:difference", {
        'INPUT': cur, 'OVERLAY': Y, 'OUTPUT': sp(hm_name, "raw"),
    }), hm_name)

    ove = finish(run("native:intersection", {
        'INPUT': cur, 'OVERLAY': Y, 'OUTPUT': sp(ove_name, "raw"),
    }), ove_name)

    non = finish(run("native:difference", {
        'INPUT': Y, 'OVERLAY': cur, 'OUTPUT': sp(non_name, "raw"),
    }), non_name)

    # The union collection: the three pieces are disjoint and cover cur union Y.
    union = run("native:mergevectorlayers", {
        'LAYERS': [hm, ove, non], 'OUTPUT': sp(union_name, "merge"),
    })
    save(union, union_name)
    cur = union
    cur_name = union_name

    produced += [hm_name, ove_name, non_name, union_name]
    print(f"Step {k}: {hm_name} = {count(hm)}, {ove_name} = {count(ove)}, "
          f"{non_name} = {count(non)}, {union_name} = {count(cur)}")

    got = total_area(cur)
    expected = union_area(seen)
    status = "OK" if abs(got - expected) <= 1e-6 * max(expected, 1.0) else "MISMATCH"
    print(f"   area check [{status}]: collection {got:.6f} vs union {expected:.6f}")

shutil.rmtree(SCRATCH, ignore_errors=True)

print(f"\nAll layers written to one file: {GPKG}")
for name in produced:
    layer_path = f"{GPKG}|layername={safe(name)}"
    print(f"  {safe(name):<22} {count(layer_path):>6} polygons  "
          f"total AREA {total_area(layer_path):.2f}")

qgs.exitQgis()
