import copy
import glob
import os
import traceback
import glyphsLib
import pathops

print("=== 1. ПОИСК И ПРОВЕРКА ИСХОДНОГО ФАЙЛА ===")
glyphs_files = [f for f in glob.glob("*.glyphs") if f != "Dresden-Family-Out.glyphs"]
if not glyphs_files:
    print("Файлы в папке:", os.listdir("."))
    raise FileNotFoundError("В репозитории не найден исходный .glyphs файл!")

SOURCE_FILE = glyphs_files[0]
OUTPUT_FILE = "Dresden-Family-Out.glyphs"
print(f"[OK] Найден файл: {SOURCE_FILE}")

with open(SOURCE_FILE, "r", encoding="utf-8") as f:
    content = f.read()

if ".formatVersion = 4;" in content:
    content = content.replace(".formatVersion = 4;", ".formatVersion = 3;")
    with open(SOURCE_FILE, "w", encoding="utf-8") as f:
        f.write(content)
    print("[FIX] Заголовок .formatVersion = 4 переведен в 3 для совместимости с glyphsLib.")

font = glyphsLib.load(SOURCE_FILE)
print(f"[OK] Файл успешно прочитан. Всего глифов: {len(font.glyphs)}")

base_master = font.masters[0]
base_master_id = base_master.id

# Проверка и автоисправление мелких дефектов в базе
print("=== 2. АВТОИСПРАВЛЕНИЕ МЕЛКИХ ДЕФЕКТОВ ===")
fixes_count = 0

# Чиним надстрочные цифры и ординалы (масштабируем до 60% и поднимаем вверх)
superscripts = {
    "onesuperior": 340,
    "twosuperior": 340,
    "threesuperior": 340,
    "ordfeminine": 400,
    "ordmasculine": 400,
}

for gname, y_offset in superscripts.items():
    if gname in font.glyphs:
        layer = font.glyphs[gname].layers[base_master_id]
        if layer.components and layer.components[0].scale == (1.0, 1.0):
            comp = layer.components[0]
            comp.scale = (0.6, 0.6)
            comp.position = (round(comp.position.x * 0.6), y_offset)
            layer.width = round(layer.width * 0.6)
            fixes_count += 1
            print(f"[FIX] {gname}: уменьшен до 60% и поднят на {y_offset} юнитов.")

# Проверка контуров на незамкнутость или пустоту
for g in font.glyphs:
    layer = g.layers[base_master_id]
    for p in layer.paths:
        if not p.closed and len(p.nodes) > 2:
            p.closed = True
            fixes_count += 1
            print(f"[FIX] {g.name}: замкнут открытый контур.")

print(f"Всего выполнено автоисправлений: {fixes_count}")

# Функции трансформации контуров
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
    errors = []
    for glyph in font.glyphs:
        base_layer = glyph.layers[base_master_id]
        new_layer = glyphsLib.classes.GSLayer()
        new_layer.layerId = new_master.id
        new_layer.associatedMasterId = new_master.id
        new_layer.width = max(0, round(base_layer.width * scale_x + offset * 2)) if base_layer.width > 0 else 0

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
            try:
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
            except Exception as e:
                errors.append(f"{glyph.name}: {e}")
                # Fallback: просто копируем контур со сжатием без офсета
                for p in base_layer.paths:
                    np = copy.deepcopy(p)
                    for node in np.nodes:
                        node.position = (round(node.position.x * scale_x), node.position.y)
                    new_layer.shapes.append(np)

        glyph.layers[new_master.id] = new_layer
    return errors

print("=== 3. ГЕНЕРАЦИЯ НАЧЕРТАНИЙ ===")
base_master.name = "Regular"
base_master.axesValues = [400, 100]

ax_wght = glyphsLib.classes.GSAxis()
ax_wght.name = "Weight"
ax_wght.axisTag = "wght"

ax_wdth = glyphsLib.classes.GSAxis()
ax_wdth.name = "Width"
ax_wdth.axisTag = "wdth"

font.axes = [ax_wght, ax_wdth]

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
    errs = transform_master(font, base_master_id, m, scale_x=sx, offset=off)
    created_masters[name] = m
    print(f"[OK] Создан мастер '{name}' (ошибок контуров: {len(errs)})")

font.instances = []
for name, m in created_masters.items():
    inst = glyphsLib.classes.GSInstance()
    inst.name = name
    inst.axesValues = m.axesValues
    inst.instanceInterpolations = {m.id: 1.0}
    font.instances.append(inst)

font.save(OUTPUT_FILE)
print(f"=== 4. ГОТОВО! СОХРАНЕН {OUTPUT_FILE} ===")
