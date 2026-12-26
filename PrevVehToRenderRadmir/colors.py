"""Цвета материалов как в игре: текстура * цвет из DragonFF, а у материалов кузова текстура * цвет из Car Manager"""
import functools
import sys

import bpy
from mathutils import Color

from . import plates, transparency

NODE = "VSIM_COLOR"         # узел перед Base Color: текстура * цвет, без текстуры просто цвет
KEY = "vsim_color"          # пометка: материал окрашен, следить за его цветом в панели DragonFF
PAINT = {(60, 255, 0): "primary", (255, 0, 175): "secondary"}
PAINT_WORDS = {"prim": "primary", "sec": "secondary"}       # начало названия материала, если маркера в нём нет


def _is_service(rgb):
    """Маркеры фар, поворотников, приборов и 3-го, 4-го цвета кузова. Игра сама заменяет их, красить ими текстуру нельзя"""
    r, g, b = rgb
    return (rgb in {(0, 255, 255), (255, 0, 255), (255, 175, 0), (0, 255, 200), (0, 18, 255), (0, 16, 255), (0, 17, 255),
                    (255, 173, 0), (0, 255, 198), (255, 174, 0), (0, 255, 199)}
            or r == 255 and b == 0 and 56 <= g <= 60 or g == 255 and b == 0 and 181 <= r <= 185
            or r == 255 and g in (199, 200) and b <= 111)


def paint_slot(mt):
    """primary, secondary или None: каким цветом кузова красится материал"""
    bsdf = transparency._parts(mt)[0]
    if bsdf is not None:
        slot = PAINT.get(_dff_rgb(bsdf))
        if slot:
            return slot
    name = mt.name.lower()
    return next((slot for word, slot in PAINT_WORDS.items() if name.startswith(word)), None)


def _dff_rgb(bsdf):
    return tuple(round(c * 255) for c in bsdf.inputs["Base Color"].default_value[:3])


def _setup(mt, scene):
    """Ставит цвет материала. True, если что-то поменялось"""
    bsdf, _tex = transparency._parts(mt)
    if bsdf is None or "vsim_hl_base" in mt:        # линзы фар берут цвет прямо из текстуры
        return False
    nt, base = mt.node_tree, bsdf.inputs["Base Color"]
    slot = paint_slot(mt)
    paint = tuple(getattr(scene.vsim_cm, slot)) if slot else None
    changed = False
    if paint and max(abs(a - b) for a, b in zip(mt.diffuse_color, paint)) > 1e-5:
        mt.diffuse_color = paint + (mt.diffuse_color[3],)
        changed = True
    const = nt.nodes.get("DragonFF_BaseColorConst")
    if const is not None:                           # наш DragonFF сам умножает текстуру на цвет
        if paint and max(abs(a - b) for a, b in zip(const.outputs[0].default_value, paint)) > 1e-5:
            const.outputs[0].default_value = paint + (1.0,)
            changed = True
        return changed
    rgb = _dff_rgb(bsdf)
    if paint:
        color = paint
    elif _is_service(rgb):
        color = None
    elif rgb == (255, 255, 255):                    # перевод в линейный даёт для белого не ровно 1.0
        color = (1.0, 1.0, 1.0)
    else:                                           # в DFF цвет записан в sRGB, а узлы считают в линейном
        color = tuple(Color([c / 255 for c in rgb]).from_srgb_to_scene_linear())
    if mt.get(KEY) != 1:
        mt[KEY] = 1
        changed = True
    node = nt.nodes.get(NODE)
    source = base.links[0].from_socket if base.is_linked else None
    if node is not None and (source is None or source.node != node):
        if source is not None and source.node.type != 'TEX_IMAGE':
            return changed                          # Base Color подключили вручную
        nt.nodes.remove(node)                       # в панели DragonFF поменяли текстуру
        node = None
    if node is not None:
        source = node.inputs[1].links[0].from_socket if node.inputs[1].is_linked else None
    elif source is not None and source.node.type != 'TEX_IMAGE':
        return changed
    # у материала без текстуры DragonFF оставляет пустой узел картинки, сам по себе он чёрный
    textured = source is not None and source.node.image is not None
    if color is None:
        color = (1.0, 1.0, 1.0) if textured else tuple(base.default_value[:3])
    if node is None:
        if textured and max(abs(a - 1.0) for a in color) < 1e-5:
            return changed
        node = nt.nodes.new("ShaderNodeMixRGB")
        node.name = node.label = NODE
        node.location = (bsdf.location.x - 220, bsdf.location.y + 120)
        node.inputs[0].default_value = 1.0
        if source is not None:
            nt.links.new(source, node.inputs[1])
        nt.links.new(node.outputs[0], base)
        changed = True
    mode = 'MULTIPLY' if textured else 'MIX'
    if node.blend_type != mode:
        node.blend_type = mode
        changed = True
    if max(abs(a - b) for a, b in zip(node.inputs[2].default_value, color)) > 1e-5:
        node.inputs[2].default_value = tuple(color) + (1.0,)
        changed = True
    return changed


def _editable(materials):
    return [mt for mt in materials if mt.node_tree and mt.library is None]


def apply(scene):
    """Красит материалы моделей из *.dff и все материалы кузова. Возвращает число изменённых"""
    guard_export()
    mats = set(_editable(transparency.dff_materials())) | {mt for mt in _editable(bpy.data.materials) if paint_slot(mt)}
    return sum(_setup(mt, scene) for mt in mats)


def apply_paint(scene):
    """Только кузов: поменяли Primary или Secondary"""
    guard_export()
    return sum(_setup(mt, scene) for mt in _editable(bpy.data.materials) if paint_slot(mt))


def refresh(scene):
    """Цвет в панели DragonFF могли поменять: обновляет уже окрашенные материалы"""
    return sum(_setup(mt, scene) for mt in _editable(bpy.data.materials) if KEY in mt)


# ------------------------------------------------------------------ экспорт DFF
# Стандартный DragonFF видит текстуру, только когда она подключена прямо к Base Color. На время экспорта узел убирается с пути

def _bypass():
    """Подключает текстуры прямо к Base Color. Возвращает, что вернуть обратно"""
    out = []
    for mt in _editable(bpy.data.materials):
        node = mt.node_tree.nodes.get(NODE)
        if node is None or not node.inputs[1].is_linked:
            continue
        for link in list(node.outputs[0].links):
            socket = link.to_socket
            mt.node_tree.links.new(node.inputs[1].links[0].from_socket, socket)
            out.append((mt.node_tree, node.outputs[0], socket))
    return out


def guard_export():
    """Оборачивает экспорт DragonFF. Аддон могли включить позже нашего, поэтому вызывается при каждой окраске"""
    for name, module in list(sys.modules.items()):
        if not name.endswith(".ops.dff_exporter"):
            continue
        original = getattr(module, "export_dff", None)
        if original is None or hasattr(original, "vsim_original"):
            continue

        def export_dff(*args, _original=original, **kwargs):
            links = _bypass()
            hidden = plates.pause_for_export()
            try:
                return _original(*args, **kwargs)
            finally:
                for tree, output, socket in links:
                    tree.links.new(output, socket)
                for mod in hidden:
                    mod.show_viewport = True

        functools.update_wrapper(export_dff, original)
        export_dff.vsim_original = original
        module.export_dff = export_dff


def unguard_export():
    for name, module in list(sys.modules.items()):
        original = getattr(getattr(module, "export_dff", None), "vsim_original", None) if name.endswith(".ops.dff_exporter") else None
        if original is not None:
            module.export_dff = original
