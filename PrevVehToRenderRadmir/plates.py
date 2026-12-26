"""Галочка Hide plate: номерной знак пропадает из окна и с рендера, но остаётся в модели.
Полигоны номера убирает модификатор Geometry Nodes, поэтому от номера нет ни тени, ни отражения, а сам меш не меняется"""
import re

import bpy

from .game_textures import texture_names

NAME = "VSIM_HIDE_PLATE"
PLATE = re.compile(r"dm_no$|carplate$|(.+_)?license_plate(_.+)?$")     # dm_no общий, у некоторых машин номер на своей текстуре


def _is_plate(material):
    return any(PLATE.match(name) for name in texture_names(material))


def _tree(materials):
    """Группа узлов: удалить полигоны с этими материалами"""
    tree = bpy.data.node_groups.get(NAME) or bpy.data.node_groups.new(NAME, 'GeometryNodeTree')
    used = {n.inputs["Material"].default_value for n in tree.nodes if n.type == 'MATERIAL_SELECTION'}
    if used == materials and tree.nodes:
        return tree
    tree.nodes.clear()
    if not tree.interface.items_tree:
        tree.interface.new_socket("Geometry", in_out='INPUT', socket_type='NodeSocketGeometry')
        tree.interface.new_socket("Geometry", in_out='OUTPUT', socket_type='NodeSocketGeometry')
    start, end = tree.nodes.new('NodeGroupInput'), tree.nodes.new('NodeGroupOutput')
    delete = tree.nodes.new('GeometryNodeDeleteGeometry')
    delete.domain = 'FACE'
    found = None
    for material in sorted(materials, key=lambda m: m.name):
        node = tree.nodes.new('GeometryNodeMaterialSelection')
        node.inputs["Material"].default_value = material
        if found is None:
            found = node.outputs[0]
            continue
        both = tree.nodes.new('FunctionNodeBooleanMath')
        both.operation = 'OR'
        tree.links.new(found, both.inputs[0])
        tree.links.new(node.outputs[0], both.inputs[1])
        found = both.outputs[0]
    tree.links.new(start.outputs[0], delete.inputs["Geometry"])
    tree.links.new(found, delete.inputs["Selection"])
    tree.links.new(delete.outputs[0], end.inputs[0])
    return tree


def apply(scene):
    """Прячет или возвращает номера по галочке. Возвращает, сколько объектов изменилось"""
    plates = {}
    if scene.vsim.hide_plate:
        known = {}
        for o in scene.objects:
            if o.type != 'MESH' or o.library is not None:
                continue
            for slot in o.material_slots:
                mt = slot.material
                if mt is None:
                    continue
                if mt not in known:
                    known[mt] = _is_plate(mt)
                if known[mt]:
                    plates.setdefault(o, set()).add(mt)
    changed = 0
    for o in scene.objects:
        mod = o.modifiers.get(NAME)
        if mod is not None and o not in plates:
            o.modifiers.remove(mod)
            changed += 1
    if plates:
        from . import colors
        colors.guard_export()
        tree = _tree(set().union(*plates.values()))
        for o in plates:
            if NAME not in o.modifiers:
                o.modifiers.new(NAME, 'NODES').node_group = tree
                changed += 1
    else:
        tree = bpy.data.node_groups.get(NAME)
        if tree is not None and not tree.users:
            bpy.data.node_groups.remove(tree)       # иначе она держала бы материалы удалённой машины
    return changed


def on_toggle(_self, context):
    apply(context.scene)


def pause_for_export():
    """В DFF номер должен попасть, даже когда он скрыт. Возвращает модификаторы, которые потом надо включить"""
    mods = [o.modifiers[NAME] for o in bpy.data.objects if NAME in o.modifiers]
    mods = [mod for mod in mods if mod.show_viewport]
    for mod in mods:
        mod.show_viewport = False
    return mods
