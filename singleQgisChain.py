'''
Given a GDB file and LAYERS. Determines the intersections between the polygons of the various layers.  
In the original application, each layer represents a year. 
The script outputs several files through it's execution:
  y1_.._yn_singletons
  y1_..yn_hm        
  y1_..yn_ove       
  y1_..yn_non_ove   
  y1_..yn - contains the polygons from all of the above, classified as hm, ove, non_ove, singletons 

  Naming convention. Assuming the rectangle is year1 and "circle" is year2.  On y1_y2

  +=================+
  | hm      ________|_
  |        / ove    |  \
  +=======|=========+   |
          | non-ove     |
           \___________/

  Naming convention.  On y1_y2_y3 if no polygon in y3 intersects those two, then

  +=================+
  | hm-NR   ________|_
  |        / ove-NR |  \
  +=======|=========+   |
          | non-ove-NR  |
           \___________/
           
'''


import os
import sys
import shutil

APP = "/Applications/QGIS-final-4_2_3.app"

# Must be set before importing qgis
os.environ.setdefault("PROJ_DATA", f"{APP}/Contents/Resources/qgis/proj")
os.environ.setdefault("PROJ_LIB", os.environ["PROJ_DATA"])
sys.path.append(f"{APP}/Contents/Resources/qgis/python/plugins")

from qgis.core import (QgsApplication, QgsVectorLayer, QgsVectorFileWriter,
                       QgsCoordinateTransformContext, QgsFeature, QgsField,
                       QgsSpatialIndex, QgsGeometry, NULL)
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
GDB = "/Users/rafaelarce/uprrp/proyectosLocal/carla/landslides.gpkg"
# GDB = "./test_shapes.gdb"
LAYERS = ["landslides_1973", "landslides_1979", "landslides_1998", "landslides_2006"]
# LAYERS = ["y1", "y2", "y3", "y4"]
OUT_DIR = "./tmp/chain"


INPUTS = [f"{GDB}|layername={n}" for n in LAYERS]

os.makedirs(OUT_DIR, exist_ok=True)
GPKG = f"{OUT_DIR}/landslide_chain.gpkg"   # the single output file
SCRATCH = f"{OUT_DIR}/_scratch"            # intermediate files, deleted at the end
os.makedirs(SCRATCH, exist_ok=True)

if os.path.exists(GPKG):                   # start from a clean output file
    os.remove(GPKG)

MIN_AREA = 0.0      # pieces with area <= MIN_AREA are dropped as slivers
EPS = 1e-6          # overlaps smaller than this (in area units) are ignored
# A piece takes an original feature's ID by area if the two share at least this
# fraction of the piece's area. This ignores slivers from rounding.
OVERLAP_FRAC = 0.001


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def run(alg, params):
    return processing.run(alg, params)["OUTPUT"]


def safe(name):
    """'y1|y2:hm' -> 'y1_y2_hm' (valid GeoPackage layer name)."""
    return name.replace("|", "_").replace(":", "_").replace("-", "_")


def sp(name, stage):
    """Scratch file for one intermediate step (one layer per file)."""
    return f"{SCRATCH}/{safe(name)}_{stage}.gpkg"


def write_layer(layer, path, layername):
    """Write a QgsVectorLayer object to a GeoPackage as layer `layername`."""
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


def count(path):
    return QgsVectorLayer(path, "c", "ogr").featureCount()


def total_area(path):
    layer = QgsVectorLayer(path, "a", "ogr")
    return sum(f.geometry().area() for f in layer.getFeatures())


def overlaps(a, b):
    """True if a and b share area (not just a boundary) above EPS."""
    if not a.intersects(b):
        return False
    return a.intersection(b).area() > EPS


def fmt(prov):
    """frozenset({'y1:12', 'y1:15', 'y2:47'}) -> 'y1:12,15;y2:47'."""
    groups = {}
    for s in prov:
        y, fid = s.split(":")
        groups.setdefault(y, []).append(int(fid))
    return ";".join(
        f"{y}:{','.join(str(i) for i in sorted(ids))}"
        for y, ids in sorted(groups.items(), key=lambda kv: int(kv[0][1:])))


class Pool:
    """A list of (geometry, provenance, set) items with a spatial index for lookups."""

    def __init__(self, items):
        self.items = items
        self.index = QgsSpatialIndex()
        for i, (g, _, _) in enumerate(items):
            f = QgsFeature(i)
            f.setGeometry(g)
            self.index.addFeature(f)

    def candidates(self, geom):
        return self.index.intersects(geom.boundingBox())


def prov_from(geom, rules):
    """Provenance of geom from a list of (pool, mode) rules.

    mode 'area':  the pool item shares area with geom (geom was made from it)
    mode 'touch': the pool item touches geom (it cut geom's boundary)
    """
    out = set()
    area = geom.area()
    for pool, mode in rules:
        for i in pool.candidates(geom):
            g, p, _ = pool.items[i]
            if mode == "area":
                if g.intersection(geom).area() > OVERLAP_FRAC * area:
                    out |= p
            elif g.intersects(geom):
                out |= p
    return frozenset(out)


def items_from_file(path, rules):
    """Read a layer file as (geometry, provenance, set) items using the given rules.

    The set comes from the file's `set` column. A file without that column (or
    a feature with an empty value) is a first-year file, so its set is 'singles'.
    """
    layer = QgsVectorLayer(path, "x", "ogr")
    set_idx = layer.fields().indexOf("set")
    out = []
    for f in layer.getFeatures():
        g = f.geometry()
        s = f.attribute(set_idx) if set_idx >= 0 else None
        if s is None or s == NULL or s == "":
            s = "singles"
        out.append((g, prov_from(g, rules), s))
    return out


def with_set(items, s):
    """The same items, all with set name s."""
    return [(g, p, s) for g, p, _ in items]


NR = "-NR"   # suffix for pieces that no overlay polygon reached


def nr(s):
    """Set name s with the '-NR' suffix (added only once, never to 'singles')."""
    return s if s == "singles" or s.endswith(NR) else s + NR


def mark_not_reached(items, pool, reached):
    """Rename items by whether any item in pool shares area with them.

    Reached items get the set name `reached`; the others keep their old name
    with '-NR' appended (see nr). Multipart geometries are split first, so
    each part is judged on its own.
    """
    out = []
    for g, p, s in items:
        parts = g.asGeometryCollection() if g.isMultipart() else [g]
        for part in parts:
            hit = any(overlaps(part, pool.items[i][0]) for i in pool.candidates(part))
            out.append((part, p, reached if hit else nr(s)))
    return out


def write_items(items, name, crs, path=None):
    """Write (geometry, provenance, set) items as one layer.

    Fields: label (the layer name), src_fids (source feature IDs), AREA,
    set ('hm', 'ove', 'non' or 'singles').
    Writes to the single GeoPackage unless `path` is given.
    """
    if not items:
        return
    target = path or GPKG
    mem = QgsVectorLayer("Polygon", safe(name), "memory")
    mem.setCrs(crs)
    mem.dataProvider().addAttributes([
        QgsField("label", QVariant.String),
        QgsField("src_fids", QVariant.String),
        QgsField("AREA", QVariant.Double),
        QgsField("set", QVariant.String),
    ])
    mem.updateFields()
    feats = []
    for g, p, s in items:
        f = QgsFeature(mem.fields())
        f.setGeometry(g)
        f.setAttributes([name, fmt(p), g.area(), s])
        feats.append(f)
    mem.dataProvider().addFeatures(feats)
    write_layer(mem, target, safe(name))


def clean(raw, name):
    """Repair geometries, split multiparts, drop slivers. Returns a file path."""
    fixed = run("native:fixgeometries", {'INPUT': raw, 'OUTPUT': sp(name, "a")})
    single = run("native:multiparttosingleparts", {'INPUT': fixed, 'OUTPUT': sp(name, "b")})
    return run("native:extractbyexpression", {
        'INPUT': single, 'EXPRESSION': f"area($geometry) > {MIN_AREA}",
        'OUTPUT': sp(name, "c"),
    })


def disjoint(src, name):
    """Turn a year layer into disjoint polygons covering its union. Returns a file path."""
    fixed = run("native:fixgeometries", {'INPUT': src, 'OUTPUT': sp(name, "fix")})
    diss = run("native:dissolve", {
        'INPUT': fixed, 'FIELD': [], 'SEPARATE_DISJOINT': False,
        'OUTPUT': sp(name, "diss"),
    })
    return run("native:multiparttosingleparts", {'INPUT': diss, 'OUTPUT': sp(name, "parts")})


def orig_pool(yname, path):
    """Pool of a year's original features, each tagged with its own ID ('yk:fid')."""
    lyr = QgsVectorLayer(path, yname, "ogr")
    items = []
    for f in lyr.getFeatures():
        g = f.geometry()
        if not g.isGeosValid():
            g = g.makeValid()
        items.append((g, frozenset({f"{yname}:{f.id()}"}), "singles"))
    return Pool(items)


# ---------------------------------------------------------------------------
# Iterative algorithm
# ---------------------------------------------------------------------------
N = len(INPUTS)
names = [f"y{i + 1}" for i in range(N)]
ORIG = [orig_pool(n, p) for n, p in zip(names, INPUTS)]
produced = []

# Year 1
path0 = disjoint(INPUTS[0], names[0])
CRS = QgsVectorLayer(path0, "crs", "ogr").crs()
cur_items = items_from_file(path0, [(ORIG[0], "area")])
cur_name = names[0]
write_items(cur_items, cur_name, CRS)
produced.append(cur_name)



alone = list(cur_items)                   # parts not yet intersected by any later year

singles = alone
seen_geoms = [g for g, _, _ in cur_items]



for k in range(1, N):
    names = ['y1', 'y2', 'y3', 'y4']
    y_name = names[k]

    # Year k
    y_path = disjoint(INPUTS[k], y_name)
    Y_items = items_from_file(y_path, [(ORIG[k], "area")])
    write_items(Y_items, y_name, CRS)

    
    # produced is a list that [y1,y2] during k = 1, [y1,y2,y3] during k=2, and so forth
    produced.append(y_name) 
    Y_pool = Pool(Y_items)

    seen_geoms += [g for g, _, _ in Y_items]

    # Overlay inputs must be files
    cur_file = sp(cur_name, "cur")
    write_items(cur_items, cur_name, CRS, path=cur_file)
    cur_pool = Pool(cur_items)

    hm_name = f"{cur_name}|{y_name}:hm"        # cur minus Y minus singletons
    ove_name = f"{cur_name}_{y_name}:ove"      # cur intersect Y
    non_name = f"{cur_name}_{y_name}:non-ove"  # Y minus cur
    union_name = f"{cur_name}_{y_name}"        # cur union Y
    sing_name = f"{union_name}_singletons"

    # Earlier-year singletons: parts that share no area with any polygon of year k
    # Creo que aquí está el problema.
    # Y_pool.items are the items from the current year.

    old_kept = [(g, p, s) for g, p, s in singles #alone
                if not any(overlaps(g, Y_pool.items[i][0]) for i in Y_pool.candidates(g))]

    
    # Year-k singletons: year-k parts that share no area with any earlier polygon
    Y_lone = [(g, p, s) for g, p, s in Y_items
              if not any(overlaps(g, cur_pool.items[i][0]) for i in cur_pool.candidates(g))]
    
    # Year-k overlaps: year-k part that are overlapped by other items
    Y_over = [(g, p, s) for g, p, s in Y_items
              if any(overlaps(g, cur_pool.items[i][0]) for i in cur_pool.candidates(g))]


    singles = old_kept + Y_lone
    alone = old_kept + Y_items             # candidates for later steps

    sing_file = None
    if singles:
        sing_file = sp(sing_name, "file")
        write_items(singles, sing_name, CRS, path=sing_file)
        write_items(singles, sing_name, CRS)
        produced.append(sing_name)


    # hm: cur − Y − singletons
    # cur pieces that a Y polygon intersects become 'hm'; the others keep their
    # old set name with '-NR' appended (e.g. 'ove' -> 'ove-NR').
    cur_hm_file = sp(hm_name, "cur_nr")
    write_items(mark_not_reached(cur_items, Y_pool, "hm"), hm_name, CRS, path=cur_hm_file)
    hm_raw = run("native:difference", {
        'INPUT': cur_hm_file, 'OVERLAY': y_path, 'OUTPUT': sp(hm_name, "raw"),
    })


    if sing_file:
        hm_raw = run("native:difference", {
            'INPUT': hm_raw, 'OVERLAY': sing_file, 'OUTPUT': sp(hm_name, "raw2"),
        })
    hm_items = items_from_file(clean(hm_raw, hm_name),
                               [(cur_pool, "area"), (Y_pool, "touch")])
    
    # ove: cur ∩ Y
    ove_raw = run("native:intersection", {
        'INPUT': cur_file, 'OVERLAY': y_path, 'OUTPUT': sp(ove_name, "raw"),
    })
    ove_items = items_from_file(clean(ove_raw, ove_name),
                                [(cur_pool, "area"), (Y_pool, "area")])

    # non-ove: Y_over − cur. Year-k parts with no earlier overlap are singletons instead.
    if Y_over:
        over_file = sp(non_name, "over")
        write_items(Y_over, non_name, CRS, path=over_file)
        non_raw = run("native:difference", {
            'INPUT': over_file, 'OVERLAY': cur_file, 'OUTPUT': sp(non_name, "raw"),
        })
        non_items = items_from_file(clean(non_raw, non_name),
                                    [(Y_pool, "area"), (cur_pool, "touch")])
    else:
        non_items = []


    # The ove and non-ove layers keep the parent's set (read back from cur_file /
    # over_file). The hm layer has 'hm' or '<old set>-NR' (see cur_hm_file).
    for nm, items in ((hm_name, hm_items), (ove_name, ove_items), (non_name, non_items)):
        write_items(items, nm, CRS)
        produced.append(nm)


    # Union for the next step: hm + ove + non-ove + singletons (disjoint, same footprint)
    # Each piece is tagged with the set it comes from in this step. hm pieces
    # already carry 'hm' or '<old set>-NR' from cur_hm_file.
    new_items = (hm_items + with_set(ove_items, "ove")
                 + with_set(non_items, "non") + with_set(singles, "singles"))
    write_items(new_items, union_name, CRS)
    produced.append(union_name)
    cur_items = new_items
    cur_name = union_name


    print(f"Step {k}: {hm_name} = {len(hm_items)}, {ove_name} = {len(ove_items)}, "
          f"{non_name} = {len(non_items)}, {sing_name} = {len(singles)} "
          f"(earlier {len(old_kept)}, {y_name} {len(Y_lone)}), "
          f"{union_name} = {len(cur_items)}")

    got = sum(g.area() for g, _, _ in cur_items)
    expected = QgsGeometry.unaryUnion(seen_geoms).area()
    status = "OK" if abs(got - expected) <= 1e-6 * max(expected, 1.0) else "MISMATCH"
    print(f"   area check [{status}]: collection {got:.6f} vs union {expected:.6f}")


shutil.rmtree(SCRATCH, ignore_errors=True)

print(f"\nAll layers written to one file: {GPKG}")
for name in produced:
    layer_path = f"{GPKG}|layername={safe(name)}"
    print(f"  {safe(name):<28} {count(layer_path):>6} polygons  "
          f"total AREA {total_area(layer_path):.2f}")

qgs.exitQgis()