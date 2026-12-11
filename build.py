import copy
import glob
import os
import glyphsLib
from fontTools.pens.recordingPen import RecordingPen
from fontTools.pens.pointPen import ReverseContourPointPen

print("=== 1. ПОИСК И ПРОВЕРКА ИСХОДНОГО ФАЙЛА ===")
glyphs_files = [f for f in glob.glob("*.glyphs") if f != "Dresden-Family-Out.glyphs"]
if not glyphs_files:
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
    print("[FIX] Заголовок .formatVersion = 4 переведен в 3.")

font = glyphsLib.load(SOURCE_FILE)
print(f"[OK] Файл прочитан. Глифов: {len(font.glyphs)}")

base_master = font.masters[0]
base_master_id = base_master.id

# Исправляем надстрочные знаки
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

def offset_contour_fast(nodes, offset):
    """Быстрый и безопасный геометрический сдвиг контура по нормалям (без зависаний Skia)"""
    if offset == 0 or len(nodes) < 3:
        return [(n.position.x, n.position.y) for n in nodes]
    
    pts = [(n.position.x, n.position.y) for n in nodes]
    n = len(pts)
    # Определяем направление обхода (площадь со знаком)
    area = sum((pts[i][0] * pts[(i + 1) % n][1] - pts[(i + 1) % n][0] * pts[i][1]) for i in range(n))
    sign = 1.0 if area < 0 else -1.0  # В Glyphs внешний контур идет против часовой стрелки (area > 0)
    
    new_pts = []
    for i in range(n):
        p_prev = pts[(i - 1) % n]
        p_curr = pts[i]
        p_next = pts[(i + 1) % n]
        
        dx1, dy1 = p_curr[0] - p_prev[0], p_curr[1] - p_prev[1]
        dx2, dy2 = p_next[0] - p_curr[0], p_next[1] - p_curr[1]
        
        l1 = (dx1**2 + dy1**2)**0.5 or 1.0
        l2 = (dx2**2 + dy2**2)**0.5 or 1.0
        
        # Нормали влево от вектора движения
        nx1, ny1 = -dy1 / l1, dx1 / l1
        nx2, ny2 = -dy2 / l2, dx2 / l2
        
        nx, ny = nx1 + nx2, ny1 + ny2
        nl = (nx**2 + ny**2)**0.5
        if nl > 0.001:
            nx, ny = nx / nl, ny / nl
            # Ограничиваем острые углы
            dot = max(0.5, nx * nx1 + ny * ny1)
            dist = (offset * sign) / dot
        else:
            nx, ny = nx1, ny1
            dist = offset * sign
            
        new_pts.append((round(p_curr[0] + nx * dist), round(p_curr[1] + ny * dist)))
    return new_pts

def transform_master(font, base_master_id, new_master, scale_x=1.0, offset=0.0):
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
            for p in base_layer.paths:
                new_p = copy.deepcopy(p)
                # Сначала сжимаем по X
                for node in new_p.nodes:
                    node.position = (round(node.position.x * scale_x), node.position.y)
                # Затем применяем быстрый офсет толщины
                if offset != 0.0:
                    shifted = offset_contour_fast(new_p.nodes, offset)
                    for idx, node in enumerate(new_p.nodes):
                        node.position = shifted[idx]
                new_layer.shapes.append(new_p)

        glyph.layers[new_master.id] = new_layer

print("=== 2. ГЕНЕРАЦИЯ НАЧЕРТАНИЙ ===")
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
    ("Light", 300, 100, 1.0, -12.0),
    ("Bold", 700, 100, 1.0, 16.0),
    ("Condensed Light", 300, 80, 0.80, -10.0),
    ("Condensed Regular", 400, 80, 0.80, 4.0),
    ("Condensed Bold", 700, 80, 0.80, 18.0),
]

created_masters = {"Regular": base_master}

for name, wght, wdth, sx, off in configs:
    m = copy.deepcopy(base_master)
    m.id = f"MASTER-{wght}-{wdth}"
    m.name = name
    m.axesValues = [wght, wdth]
    font.masters.append(m)
    transform_master(font, base_master_id, m, scale_x=sx, offset=off)
    created_masters[name] = m
    print(f"[OK] Создан мастер '{name}'")

font.instances = []
for name, m in created_masters.items():
    inst = glyphsLib.classes.GSInstance()
    inst.name = name
    inst.axesValues = m.axesValues
    inst.instanceInterpolations = {m.id: 1.0}
    font.instances.append(inst)

font.save(OUTPUT_FILE)
print(f"=== 3. ГОТОВО! СОХРАНЕН {OUTPUT_FILE} ===")
