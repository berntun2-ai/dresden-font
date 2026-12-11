import copy
import glob
import glyphsLib
import pathops

# Автоматически находим загруженный .glyphs файл в репозитории
glyphs_files = [f for f in glob.glob("*.glyphs") if f != "Dresden-Family.glyphs"]
if not glyphs_files:
    raise FileNotFoundError("В репозитории не найден исходный .glyphs файл!")

SOURCE_FILE = glyphs_files[0]
OUTPUT_FILE = "Dresden-Family.glyphs"
print(f"Найден исходный файл: {SOURCE_FILE}")

# Приводим .formatVersion = 4 к 3 для совместимости с glyphsLib, если нужно
with open(SOURCE_FILE, "r", encoding="utf-8") as f:
    content = f.read()
if ".formatVersion = 4;" in content:
    content = content.replace(".formatVersion = 4;", ".formatVersion = 3;")
    with open(SOURCE_FILE, "w", encoding="utf-8") as f:
        f.write(content)

def get_glyph_outline(layer):
    path = pathops.Path()
    pen = path.getPen()
    for shape in layer.shapes:
        if not hasattr(shape, "nodes") or not shape.nodes:
            continue
        nodes = shape.nodes
        n = len(nodes)
        start_idx = next((i for i, node in enumerate(nodes) if node.type != "offcurve"), 0)
        pen.moveTo((nodes[start_idx].position.x, nodes[start_idx].position.y))
        i = 1
        while i <= n:
            curr = nodes[(start_idx + i) % n]
            if curr.type == "line":
                pen.lineTo((curr.position.x, curr.position.y))
                i += 1
            elif curr.type == "offcurve":
                p1 = nodes[(start_idx + i) % n].position
                p2 = nodes[(start_idx + i + 1) % n].position
                p3 = nodes[(start_idx + i + 2) % n].position
                pen.curveTo((p1.x, p1.y), (p2.x, p2.y), (p3.x, p3.y))
                i += 3
            else:
                pen.lineTo((curr.position.x, curr.position.y))
                i += 1
        pen.closePath()
    return path

def apply_path_to_layer(layer, skia_path):
    layer.shapes = []
    for contour in skia_path.contours:
        gs_path = glyphsLib.classes.GSPath()
        gs_path.closed = True
        for verb, pts in contour.verbs:
            if verb == pathops.PathVerb.LINE:
                gs_path.nodes.append(glyphsLib.classes.GSNode(pts[1], type="line"))
            elif verb == pathops.PathVerb.CUBIC:
                gs_path.nodes.append(glyphsLib.classes.GSNode(pts[1], type="offcurve"))
                gs_path.nodes.append(glyphsLib.classes.GSNode(pts[2], type="offcurve"))
                gs_path.nodes.append(glyphsLib.classes.GSNode(pts[3], type="curve", smooth=True))
            elif verb == pathops.PathVerb.QUAD:
                p0, p1, p2 = pts
                c1 = (p0[0] + 2/3*(p1[0]-p0[0]), p0[1] + 2/3*(p1[1]-p0[1]))
                c2 = (p2[0] + 2/3*(p1[0]-p2[0]), p2[1] + 2/3*(p1[1]-p2[1]))
                gs_path.nodes.append(glyphsLib.classes.GSNode(c1, type="offcurve"))
                gs_path.nodes.append(glyphsLib.classes.GSNode(c2, type="offcurve"))
                gs_path.nodes.append(glyphsLib.classes.GSNode(p2, type="curve", smooth=True))
        if gs_path.nodes:
            layer.shapes.append(gs_path)

def transform_master(font, base_master_id, new_master, scale_x=1.0, offset=0.0):
    for glyph in font.glyphs:
        base_layer = glyph.layers[base_master_id]
        new_layer = glyphsLib.classes.GSLayer()
        new_layer.layerId = new_master.id
        new_layer.associatedMasterId = new_master.id
        new_layer.width = round(base_layer.width * scale_x + offset * 2)

        for anchor in base_layer.anchors:
            new_anchor = copy.deepcopy(anchor)
            new_anchor.position = (round(anchor.position.x * scale_x), anchor.position.y)
            new_layer.anchors.append(new_anchor)

        if base_layer.components:
            for comp in base_layer.components:
                new_comp = copy.deepcopy(comp)
                new_comp.position = (round(comp.position.x * scale_x), comp.position.y)
                new_layer.components.append(new_comp)
        elif base_layer.paths:
            skia_path = get_glyph_outline(base_layer)
            if scale_x != 1.0:
                skia_path.transform(scale_x, 0, 0, 1.0, 0, 0)
            if offset != 0.0:
                skia_path.stroke(abs(offset) * 2, pathops.LineCap.BUTT_CAP, pathops.LineJoin.MITER_JOIN, 4.0)
                base_scaled = get_glyph_outline(base_layer)
                if scale_x != 1.0:
                    base_scaled.transform(scale_x, 0, 0, 1.0, 0, 0)
                if offset > 0:
                    skia_path = pathops.op(base_scaled, skia_path, pathops.PathOp.UNION)
                else:
                    skia_path = pathops.op(base_scaled, skia_path, pathops.PathOp.DIFFERENCE)
            skia_path.simplify(fix_winding=True)
            apply_path_to_layer(new_layer, skia_path)

        glyph.layers[new_master.id] = new_layer

font = glyphsLib.load(SOURCE_FILE)
base_master = font.masters[0]
base_master.name = "Regular"
base_master.axesValues = [400, 100]

font.axes = [
    glyphsLib.classes.GSAxis(name="Weight", axisTag="wght"),
    glyphsLib.classes.GSAxis(name="Width", axisTag="wdth"),
]

configs = [
    ("Light", 300, 100, 1.0, -14.0),
    ("Bold", 700, 100, 1.0, 18.0),
    ("Condensed Light", 300, 80, 0.80, -10.0),
    ("Condensed Regular", 400, 80, 0.80, 4.0),
    ("Condensed Bold", 700, 80, 0.80, 20.0),
]

created_masters = {"Regular": base_master}

for name, wght, wdth, sx, off in configs:
    m = copy.deepcopy(base_master)
    m.id = f"MASTER-{wght}-{wdth}"
    m.name = name
    m.axesValues = [wght, wdth]
    font.masters.append(m)
    transform_master(font, base_master.id, m, scale_x=sx, offset=off)
    created_masters[name] = m

font.instances = []
for name, m in created_masters.items():
    inst = glyphsLib.classes.GSInstance()
    inst.name = name
    inst.axesValues = m.axesValues
    inst.instanceInterpolations = {m.id: 1.0}
    font.instances.append(inst)

font.save(OUTPUT_FILE)
print("Успешно сгенерирован мастер-файл:", OUTPUT_FILE)
