"""
Compute every region formed by the overlaps of ALL polygon layers in a
File Geodatabase (or any multi-layer OGR source).

Output: one GeoPackage layer with one feature per resulting piece, with
  n_sources - how many input polygons cover the piece
  sources   - which input features cover it, e.g. "y1:12;y3:4"
  area      - area of the piece

Method
  1. Collect every polygon of every polygon layer (reprojected to one CRS).
  2. Take all polygon boundaries, node them together (unary union), and
     polygonize: this yields every face of the arrangement, including the
     overlap regions.
  3. For each face, find the input polygons that contain its interior point.
     Faces covered by no input (holes) are dropped.
"""

import os
import sys

APP = "/Applications/QGIS-final-4_2_3.app"

# Must be set before importing qgis
os.environ.setdefault("PROJ_DATA", f"{APP}/Contents/Resources/qgis/proj")
os.environ.setdefault("PROJ_LIB", os.environ["PROJ_DATA"])
sys.path.append(f"{APP}/Contents/Resources/qgis/python/plugins")

from osgeo import ogr  # GDAL bindings bundled with QGIS

from qgis.core import (
    QgsApplication,
    QgsCoordinateTransform,
    QgsCoordinateTransformContext,
    QgsFeature,
    QgsField,
    QgsGeometry,
    QgsSpatialIndex,
    QgsVectorFileWriter,
    QgsVectorLayer,
    QgsWkbTypes,
)
from qgis.PyQt.QtCore import QVariant

QgsApplication.setPrefixPath(f"{APP}/Contents/MacOS", True)
qgs = QgsApplication([], False)  # False = no GUI
qgs.initQgis()


# ---------------------------------------------------------------------------
# Settings
# ---------------------------------------------------------------------------
GDB = "./test_shapes.gdb"
OUT = "/Users/rafaelarce/tmp/chain/overlap_pieces.gpkg"
OUT_LAYER = "overlap_pieces"
MIN_AREA = 0.0  # faces with area <= this are dropped


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def gdb_layer_names(path):
    """Names of all layers in the dataset, in file order."""
    ds = ogr.Open(path)
    if ds is None:
        raise RuntimeError(f"Cannot open {path}")
    names = [ds.GetLayerByIndex(i).GetName() for i in range(ds.GetLayerCount())]
    ds = None
    return names


def polygonal(geom):
    """Return a valid polygonal geometry (repairs invalid input)."""
    if geom.isGeosValid():
        return geom
    fixed = geom.makeValid()
    if fixed.type() == QgsWkbTypes.PolygonGeometry:
        return fixed
    polys = [
        p
        for p in fixed.asGeometryCollection()
        if p.type() == QgsWkbTypes.PolygonGeometry
    ]
    return QgsGeometry.unaryUnion(polys) if polys else QgsGeometry()


def collect_inputs():
    """All polygons from all polygon layers, in one CRS.

    Returns (labels, geoms, crs) where labels[i] is 'layer:fid' for geoms[i].
    """
    labels, geoms = [], []
    crs = None
    for name in gdb_layer_names(GDB):
        layer = QgsVectorLayer(f"{GDB}|layername={name}", name, "ogr")
        if not layer.isValid() or layer.geometryType() != QgsWkbTypes.PolygonGeometry:
            print(f"  skipping {name} (not a valid polygon layer)")
            continue
        if crs is None:
            crs = layer.crs()
        xform = QgsCoordinateTransform(
            layer.crs(), crs, QgsCoordinateTransformContext()
        )
        count = 0
        for f in layer.getFeatures():
            g = QgsGeometry(f.geometry())
            if g.isNull():
                continue
            if layer.crs() != crs:
                g.transform(xform)
            g = polygonal(g)
            if g.isNull() or g.area() <= 0:
                continue
            labels.append(f"{name}:{f.id()}")
            geoms.append(g)
            count += 1
        print(f"  {name}: {count} polygons")
    return labels, geoms, crs


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
print("Reading layers from", GDB)
labels, geoms, crs = collect_inputs()
if not geoms:
    raise SystemExit("No polygons found.")
print(f"Total input polygons: {len(geoms)}")

# 1. Node all boundaries together and polygonize to get every face.
boundaries = [QgsGeometry(g.constGet().boundary()) for g in geoms]
noded = QgsGeometry.unaryUnion(boundaries)
faces = QgsGeometry.polygonize([noded]).asGeometryCollection()
print(f"Faces from polygonize: {len(faces)}")

# 2. Spatial index over the inputs for fast lookups.
index = QgsSpatialIndex()
for i, g in enumerate(geoms):
    f = QgsFeature(i)
    f.setGeometry(g)
    index.addFeature(f)

# 3. Which inputs cover each face?
pieces = []  # (geometry, [labels])
for face in faces:
    if face.isNull() or face.area() <= MIN_AREA:
        continue
    pt = face.pointOnSurface()
    covering = [
        labels[i]
        for i in index.intersects(face.boundingBox())
        if geoms[i].contains(pt)
    ]
    if covering:  # faces with no cover are holes in the input union
        pieces.append((face, sorted(covering)))
print(f"Pieces covered by at least one input: {len(pieces)}")

# 4. Build an in-memory layer with attributes.
mem = QgsVectorLayer("Polygon", OUT_LAYER, "memory")
mem.setCrs(crs)
mem.dataProvider().addAttributes(
    [
        QgsField("n_sources", QVariant.Int),
        QgsField("sources", QVariant.String),
        QgsField("area", QVariant.Double),
    ]
)
mem.updateFields()

feats = []
for geom, srcs in pieces:
    f = QgsFeature(mem.fields())
    f.setGeometry(geom)
    f.setAttributes([len(srcs), ";".join(srcs), geom.area()])
    feats.append(f)
mem.dataProvider().addFeatures(feats)

# 5. Write to a single GeoPackage layer.
os.makedirs(os.path.dirname(OUT), exist_ok=True)
if os.path.exists(OUT):
    os.remove(OUT)
opts = QgsVectorFileWriter.SaveVectorOptions()
opts.driverName = "GPKG"
opts.layerName = OUT_LAYER
opts.fileEncoding = "UTF-8"
result = QgsVectorFileWriter.writeAsVectorFormatV3(
    mem, OUT, QgsCoordinateTransformContext(), opts
)
if result[0] != QgsVectorFileWriter.NoError:
    raise RuntimeError(f"Write failed: {result[1]}")

# 6. Sanity check: pieces should tile the union of the inputs.
got = sum(g.area() for g, _ in pieces)
expected = QgsGeometry.unaryUnion(geoms).area()
status = "OK" if abs(got - expected) <= 1e-6 * max(expected, 1.0) else "MISMATCH"
print(f"Area check [{status}]: pieces {got:.6f} vs union {expected:.6f}")

by_n = {}
for _, srcs in pieces:
    by_n[len(srcs)] = by_n.get(len(srcs), 0) + 1
for n in sorted(by_n):
    print(f"  covered by {n} input(s): {by_n[n]} pieces")
print(f"Written: {OUT} | layer '{OUT_LAYER}'")

qgs.exitQgis()
