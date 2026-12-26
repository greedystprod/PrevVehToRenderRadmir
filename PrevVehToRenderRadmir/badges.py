"""Кнопка Delete badges: убирает с машины полигоны с текстурами значков"""
import re

import bmesh
import bpy
from bpy.types import Operator

from . import carload

BADGES = {"badge_ind", "badge_ind_1", "badge_ind_2"}
TAIL = re.compile(r"(\.(\d{3}|png|tga|dds|bmp|jpe?g|alphatexture))+$")     # .001 от Blender, расширение, пометка DragonFF


def _textures(material):
    """Имена текстур материала. Подпись узла остаётся от DFF, даже если сама картинка не нашлась"""
    if material is None or material.node_tree is None:
        return set()
    names = set()
    for node in material.node_tree.nodes:
        if node.type == 'TEX_IMAGE':
            names.add(node.label)
            if node.image is not None:
                names.add(node.image.name)
    return {TAIL.sub("", name.strip().lower()) for name in names}


def _delete_faces(mesh, slots):
    """Удаляет полигоны с материалами из этих слотов. Нормали остальных полигонов остаются как были"""
    import numpy as np
    count = len(mesh.polygons)
    index = np.empty(count, dtype=np.int32)
    mesh.polygons.foreach_get("material_index", index)
    doomed = np.isin(index, list(slots))
    if not doomed.any():
        return 0
    normals = None
    if mesh.has_custom_normals:
        sizes = np.empty(count, dtype=np.int32)
        mesh.polygons.foreach_get("loop_total", sizes)
        mesh.calc_normals_split()
        normals = np.empty(len(mesh.loops) * 3, dtype=np.float32)
        mesh.loops.foreach_get("normal", normals)
        normals = normals.reshape(-1, 3)[np.repeat(~doomed, sizes)]
    bm = bmesh.new()
    bm.from_mesh(mesh)
    bmesh.ops.delete(bm, geom=[f for f in bm.faces if doomed[f.index]], context='FACES')
    bm.to_mesh(mesh)
    bm.free()
    if normals is not None and len(normals):
        mesh.normals_split_custom_set(normals)
    mesh.update()
    return int(doomed.sum())


def delete_badges(objects):
    """Возвращает (сколько полигонов удалено, имена других значков, которые остались)"""
    removed, others, done = 0, set(), set()
    for o in objects:
        if o.type != 'MESH' or o.data.library is not None or o.data.name in done:
            continue
        done.add(o.data.name)           # колёса делят один меш на всех
        slots = set()
        for i, slot in enumerate(o.material_slots):
            names = _textures(slot.material)
            if names & BADGES:
                slots.add(i)
            else:
                others |= {n for n in names if "badge" in n}
        if slots:
            removed += _delete_faces(o.data, slots)
    return removed, sorted(others)


class VSIM_OT_delete_badges(Operator):
    bl_idname = "vsim.delete_badges"
    bl_label = "Delete badges"
    bl_description = ("Удалить у машины полигоны с текстурами badge_ind, badge_ind_1 и badge_ind_2. "
                      "Другие значки остаются. Файлы игры не меняются, Ctrl+Z возвращает удалённое")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        car = carload.current_car(context)
        if car is None:
            self.report({'ERROR'}, "В сцене нет машины")
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        removed, others = delete_badges(car.objects)
        text = "%s: удалено полигонов со значками: %d" % (car.name, removed) if removed else (
            "%s: полигонов с badge_ind, badge_ind_1 и badge_ind_2 нет" % car.name)
        if others:
            text += ". Другие значки не тронуты: " + ", ".join(others)
        self.report({'INFO'}, text)
        return {'FINISHED'} if removed else {'CANCELLED'}


def register():
    bpy.utils.register_class(VSIM_OT_delete_badges)


def unregister():
    bpy.utils.unregister_class(VSIM_OT_delete_badges)
