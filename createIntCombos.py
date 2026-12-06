import math
from qgis.core import (
    QgsVectorLayer, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsField
)
from qgis.PyQt.QtCore import QVariant

def create_rectangle(cx, cy, w=12, h=8):
    hw, hh = w / 2.0, h / 2.0
    pts = [
        QgsPointXY(cx - hw, cy - hh),
        QgsPointXY(cx + hw, cy - hh),
        QgsPointXY(cx + hw, cy + hh),
        QgsPointXY(cx - hw, cy + hh),
        QgsPointXY(cx - hw, cy - hh)
    ]
    return QgsGeometry.fromPolygonXY([pts])

def create_circle(cx, cy, r=6, segments=36):
    pts = []
    for i in range(segments + 1):
        angle = 2 * math.pi * i / segments
        pts.append(QgsPointXY(cx + r * math.cos(angle), cy + r * math.sin(angle)))
    return QgsGeometry.fromPolygonXY([pts])

def create_triangle(cx, cy, size=14):
    h = size * math.sqrt(3) / 2.0
    pts = [
        QgsPointXY(cx, cy + 2 * h / 3.0),
        QgsPointXY(cx - size / 2.0, cy - h / 3.0),
        QgsPointXY(cx + size / 2.0, cy - h / 3.0),
        QgsPointXY(cx, cy + 2 * h / 3.0)
    ]
    return QgsGeometry.fromPolygonXY([pts])

def create_diamond(cx, cy, w=12, h=14):
    hw, hh = w / 2.0, h / 2.0
    pts = [
        QgsPointXY(cx, cy + hh),
        QgsPointXY(cx + hw, cy),
        QgsPointXY(cx, cy - hh),
        QgsPointXY(cx - hw, cy),
        QgsPointXY(cx, cy + hh)
    ]
    return QgsGeometry.fromPolygonXY([pts])

# Create 4 memory layers (EPSG:3857 metric grid for clean proportions)
layer_specs = {
    'y1': ('Rectangles', create_rectangle, (-2.0,  2.0)),
    'y2': ('Circles',    create_circle,    ( 2.0,  2.0)),
    'y3': ('Triangles',  create_triangle,  (-2.0, -2.0)),
    'y4': ('Diamonds',   create_diamond,   ( 2.0, -2.0)),
}

layers = {}
for name, (shape_type, _, _) in layer_specs.items():
    vl = QgsVectorLayer("Polygon?crs=EPSG:3857", name, "memory")
    pr = vl.dataProvider()
    pr.addAttributes([
        QgsField("id", QVariant.Int),
        QgsField("shape", QVariant.String),
        QgsField("combo", QVariant.String)
    ])
    vl.updateFields()
    layers[name] = vl

# Generate all 15 non-empty combinations (binary masks 1 to 15)
keys = ['y1', 'y2', 'y3', 'y4']
spacing = 35.0
cols = 5

for mask in range(1, 16):
    # Grid position for this test cluster
    idx = mask - 1
    base_x = (idx % cols) * spacing
    base_y = -(idx // cols) * spacing
    
    active_layers = [keys[i] for i in range(4) if (mask & (1 << i))]
    combo_label = "+".join(active_layers)
    
    for name in active_layers:
        shape_type, geom_func, (dx, dy) = layer_specs[name]
        # Slight offset keeps shapes distinct while guaranteeing mutual overlap
        geom = geom_func(base_x + dx, base_y + dy)
        
        feat = QgsFeature(layers[name].fields())
        feat.setGeometry(geom)
        feat.setAttributes([mask, shape_type, combo_label])
        layers[name].dataProvider().addFeature(feat)

# Add all 4 layers to the QGIS map
for name in keys:
    layers[name].updateExtents()
    QgsProject.instance().addMapLayer(layers[name])

print("Generated y1, y2, y3, and y4 with all 15 intersection combinations.")


import os
from qgis.core import QgsVectorFileWriter, QgsCoordinateTransformContext

gdb_path = r"./test_shapes.gdb"  # Folder path ending in .gdb

for name in ['y1', 'y2', 'y3', 'y4']:
    options = QgsVectorFileWriter.SaveVectorOptions()
    options.driverName = "OpenFileGDB"
    options.layerName = name
    options.fileEncoding = "UTF-8"
    
    # Create the .gdb on the first layer, then append/overwrite subsequent layers inside it
    if os.path.exists(gdb_path):
        options.actionOnExistingFile = QgsVectorFileWriter.CreateOrOverwriteLayer
    else:
        options.actionOnExistingFile = QgsVectorFileWriter.CreateOrOverwriteFile

    error, msg, new_file, new_layer = QgsVectorFileWriter.writeAsVectorFormatV3(
        layers[name],
        gdb_path,
        QgsCoordinateTransformContext(),
        options
    )
    
    if error == QgsVectorFileWriter.NoError:
        print(f"Saved layer '{name}' to {gdb_path}")
    else:
        print(f"Error saving '{name}': {msg}")


# import os
# from qgis.core import QgsVectorFileWriter, QgsCoordinateTransformContext

# output_folder = "./test_shapes"  # Windows example: r"C:\Users\Name\Documents\test_shapes"

# for name in ['y1', 'y2', 'y3', 'y4']:
#     shp_path = os.path.join(output_folder, f"{name}.shp")
    
#     options = QgsVectorFileWriter.SaveVectorOptions()
#     options.driverName = "ESRI Shapefile"
#     options.fileEncoding = "UTF-8"
    
#     QgsVectorFileWriter.writeAsVectorFormatV3(
#         layers[name],
#         shp_path,
#         QgsCoordinateTransformContext(),
#         options
#     )
#     print(f"Saved: {shp_path}")
