import os
import sys
import shutil

from qgis.core import QgsProject, QgsFillSymbol, QgsSingleSymbolRenderer


APP = "/Applications/QGIS-final-4_2_3.app"

# Must be set before importing qgis
os.environ.setdefault("PROJ_DATA", f"{APP}/Contents/Resources/qgis/proj")
os.environ.setdefault("PROJ_LIB", os.environ["PROJ_DATA"])
sys.path.append(f"{APP}/Contents/Resources/qgis/python/plugins")

from qgis.core import (QgsApplication, QgsVectorLayer, QgsVectorFileWriter,
                       QgsCoordinateTransformContext, QgsFeature, QgsField)
from qgis.PyQt.QtCore import QVariant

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
GDB = "/Users/rafaelarce/uprrp/proyectosLocal/carla/RAG/landslidesReprojected.qgz"
GDB = "/Users/rafaelarce/uprrp/proyectosLocal/carla/landslides.gpkg"

LAYERS = ["landslides_1973", "landslides_1979", "landslides_1998", "landslides_2006"]


path = GDB
ok = QgsProject.instance().read(path)
print("opened:", ok, QgsProject.instance().fileName())

for layer in list(QgsProject.instance().mapLayers().values()):
    layerName = layer.name()
    print(layerName)


# LAYERS = ["rep_landslides_1973", "rep_landslides_1979", "rep_landslides_1998", "rep_landslides_2006"]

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
    """Scratch file for one intermediate step (plain path, one layer per file)."""
    return f"{SCRATCH}/{safe(name)}_{stage}.gpkg"


def write_layer(layer, path, layername):
    """Write a QgsVectorLayer object to a GeoPackage file as layer `layername`."""
    opts = QgsVectorFileWriter.SaveVectorOptions()
    opts.driverName = "GPKG"
    opts.layerName = layername
    opts.fileEncoding = "UTF-8"
    opts.actionOnExistingFile = (
        QgsVectorFileWriter.CreateOrOverwriteLayer if os.path.exists(path)
        else QgsVectorFileWriter.CreateOrOverwriteFile)
    result = QgsVectorFileWriter.writeAsVectorFormatV3(
        layer, path, QgsCoordinateTransformContext(), opts)
    if result[0] != QgsVectorFileWriter.NoError:
        raise RuntimeError(f"Could not write {layername}: {result[1]}")


def save(path, name):
    """Copy a file-based layer into the single GeoPackage as layer `safe(name)`."""
    write_layer(QgsVectorLayer(path, name, "ogr"), GPKG, safe(name))


def count(path):
    return QgsVectorLayer(path, "c", "ogr").featureCount()


def total_area(path):
    layer = QgsVectorLayer(path, "a", "ogr")
    return sum(f.geometry().area() for f in layer.getFeatures())


def geoms_of(path):
    """All geometries of a file-based layer, as independent copies."""
    layer = QgsVectorLayer(path, "g", "ogr")
    return [f.geometry() for f in layer.getFeatures()]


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


def write_singletons(items, name, crs):
    """Write (origin_label, geometry) pairs to a scratch file; return its path.

    Every singleton gets label = `name` (the singleton layer's own name),
    the year it came from in 'origin', and its AREA.
    """
    mem = QgsVectorLayer("Polygon", name, "memory")
    mem.setCrs(crs)
    mem.dataProvider().addAttributes([
        QgsField("label", QVariant.String, len=120),
        QgsField("origin", QVariant.String, len=120),
        QgsField("AREA", QVariant.Double),
    ])
    mem.updateFields()
    feats = []
    for origin, geom in items:
        f = QgsFeature(mem.fields())
        f.setGeometry(geom)
        f.setAttributes([safe(name), origin, geom.area()])
        feats.append(f)
    mem.dataProvider().addFeatures(feats)
    path = sp(name, "sing")
    write_layer(mem, path, safe(name))
    return path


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
cur = disjoint(INPUTS[0], names[0])       # current union collection
cur_name = names[0]
seen = [cur]
CRS = QgsVectorLayer(cur, "crs", "ogr").crs()

# Parts of earlier years that no later year has intersected so far.
# Each entry is (origin year label, geometry).
alone = [(names[0], g) for g in geoms_of(cur)]

for k in range(1, N):
    y_name = names[k]
    Y = disjoint(INPUTS[k], y_name)
    seen.append(Y)
    produced.append(y_name)
    Y_geoms = geoms_of(Y)

    hm_name = f"{cur_name}|{y_name}:hm"        # cur minus Y minus singletons
    ove_name = f"{cur_name}_{y_name}:ove"      # cur intersect Y
    non_name = f"{cur_name}_{y_name}:non-ove"  # Y minus cur
    union_name = f"{cur_name}_{y_name}"        # cur union Y
    sing_name = f"{union_name}_singletons"

    # Singletons: earlier-year parts that no polygon of Y intersects.
    singles = [(lbl, g) for lbl, g in alone
               if not any(g.intersects(h) for h in Y_geoms)]
    alone = singles + [(y_name, g) for g in Y_geoms]

    sing_path = None
    if singles:
        sing_path = write_singletons(singles, sing_name, CRS)
        save(sing_path, sing_name)
        produced.append(sing_name)

    # hm excludes the singletons, so no polygon is both hm and singleton.
    hm_raw = run("native:difference", {
        'INPUT': cur, 'OVERLAY': Y, 'OUTPUT': sp(hm_name, "raw"),
    })
    if sing_path:
        hm_raw = run("native:difference", {
            'INPUT': hm_raw, 'OVERLAY': sing_path, 'OUTPUT': sp(hm_name, "raw2"),
        })
    hm = finish(hm_raw, hm_name)

    ove = finish(run("native:intersection", {
        'INPUT': cur, 'OVERLAY': Y, 'OUTPUT': sp(ove_name, "raw"),
    }), ove_name)

    non = finish(run("native:difference", {
        'INPUT': Y, 'OVERLAY': cur, 'OUTPUT': sp(non_name, "raw"),
    }), non_name)

    # Union = hm + ove + non-ove + singletons. These pieces are disjoint and
    # together cover cur union Y, so the union still tiles the whole footprint.
    parts = [hm, ove, non] + ([sing_path] if sing_path else [])
    union = run("native:mergevectorlayers", {
        'LAYERS': parts, 'OUTPUT': sp(union_name, "merge"),
    })
    save(union, union_name)
    cur = union
    cur_name = union_name

    produced += [hm_name, ove_name, non_name, union_name]
    print(f"Step {k}: {hm_name} = {count(hm)}, {ove_name} = {count(ove)}, "
          f"{non_name} = {count(non)}, {sing_name} = {len(singles)}, "
          f"{union_name} = {count(cur)}")

    got = total_area(cur)
    expected = union_area(seen)
    status = "OK" if abs(got - expected) <= 1e-6 * max(expected, 1.0) else "MISMATCH"
    print(f"   area check [{status}]: collection {got:.6f} vs union {expected:.6f}")

shutil.rmtree(SCRATCH, ignore_errors=True)

print(f"\nAll layers written to one file: {GPKG}")
for name in produced:
    layer_path = f"{GPKG}|layername={safe(name)}"
    print(f"  {safe(name):<28} {count(layer_path):>6} polygons  "
          f"total AREA {total_area(layer_path):.2f}")

qgs.exitQgis()