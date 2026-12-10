import random

from qgis.core import QgsProject, QgsFillSymbol, QgsSingleSymbolRenderer

path = "/Users/rafaelarce/uprrp/proyectosLocal/carla/RAG/singletonProject.qgz"

#path = "test_shapes.qgz"

ok = QgsProject.instance().read(path)
print("opened:", ok, QgsProject.instance().fileName())

color = [[255,0,0],[0,255,0],[0,0,255],[255,255,0],[0,255,255,0],[255,0,255]]
ctr = 0
for layer in list(QgsProject.instance().mapLayers().values()):
    layerName = layer.name()

    print(repr(layer.name()))

    r, g, b = random.randint(0, 255), random.randint(0, 255), random.randint(0, 255)

    # if (len(layerName.split(" ")[-1])> 3):
    if (len(layerName.split(" "))> 1):
        symbol = QgsFillSymbol.createSimple({
            'color': f'{r},{g},{b},255',                      # transparent fill (empty inside)
            'outline_color': f'{r},{g},{b},255',     # random border color
            'outline_width': '0.25',
            'outline_style': 'solid',
        })
        
    else:
        myColor = color[ctr]
        symbol = QgsFillSymbol.createSimple({
            'color': f'0,0,0,0',                      # transparent fill (empty inside)
            'outline_color': f'{myColor[0]},{myColor[1]},{myColor[2]},255',    # random border color
            'outline_width': '0.25',
            'outline_style': 'solid',
        })
        ctr = ctr + 1
    layer.setRenderer(QgsSingleSymbolRenderer(symbol))
    layer.triggerRepaint()
    print(f"Styled {layer.name()} with outline {r},{g},{b}")

ok = QgsProject.instance().write()
print("saved:", ok)
