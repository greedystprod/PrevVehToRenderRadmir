"""Загрузка машины из папки игры по ID или имени DFF, без ручного импорта"""
import os

import bpy
from bpy.types import Operator, Panel

from . import carmgr
from .carmgr import main

MARK = "vsim_car"       # пометка на объектах машины, которую загрузила кнопка Import car
CAR_DIRS = (("models", "img", "cars"), ("models", "img", "cars2"))


def find_model(text):
    """(имя модели, ошибка) по ID или имени DFF из vehicles.ide"""
    m = main()
    text = text.strip().lower().removesuffix(".dff")
    if not text:
        return None, "Впиши ID машины или имя DFF, например 411 или infernus"
    hand, ide = m.resolve_game_files(bpy.context.scene.vsim)
    if not hand or not ide:
        return None, "Не нашёл %s в папке игры %s. Укажи папку в настройках аддона" % (
            "vehicles.ide" if not ide else "handling.cfg", m.game_dir())
    m.load_files(hand, ide)
    line = m._DB["ide_by_id"].get(text)
    if line is not None:
        return line.split(",")[1].strip().lower(), ""
    if text in m._DB["ide"]:
        return text, ""
    return None, "Машины %s нет в vehicles.ide" % text


def find_dff(name):
    m = main()
    return carmgr._game_find(name + ".dff", *CAR_DIRS) or m.find_in_game(m.game_dir(), name + ".dff", ("cars",))


def foreign_car(scene):
    """Дамми колеса машины, которую импортировали вручную, или None"""
    m = main()
    return next((o for o in scene.objects if m._base(o.name) in m.WHEEL_DUMMIES and MARK not in o), None)


def remove_car(scene):
    """Убирает машину прошлой загрузки вместе с её тюнингом и дисками. Чужие объекты сцены не трогает"""
    m = main()
    vs, cm = scene.vsim, scene.vsim_cm
    m.spin_stop(scene)
    m.close_all(vs)
    m._BUSY[0] = True
    try:
        vs.wheel_set = "STOCK"
    finally:
        m._BUSY[0] = False
    cm.vinyl = cm.wheel = 0
    doomed = {o for o in scene.objects if MARK in o or "vsim_part" in o or "vsim_clone" in o or "vsim_helper" in o}
    for o in scene.objects:
        if "vsim_tune_src" in o:
            doomed.add(o)
            for col in o.users_collection:
                if ".dff" in col.name.lower():
                    doomed.update(col.objects)
    cols = {c for o in doomed for c in o.users_collection if c is not scene.collection}
    meshes = {o.data for o in doomed if o.type == 'MESH'}
    materials = {s.material for o in doomed for s in o.material_slots if s.material is not None}
    images = {n.image for mt in materials if mt.node_tree for n in mt.node_tree.nodes if n.type == 'TEX_IMAGE' and n.image}
    # DragonFF кладёт коллекции модели внутрь общей: name.dff -> name.dff.name_vlo
    cols |= {c for c in bpy.data.collections if any(ch in cols for ch in c.children) and ".dff" in c.name.lower()}
    cols |= {ch for c in cols for ch in c.children_recursive}
    for o in doomed:
        bpy.data.objects.remove(o, do_unlink=True)
    for col in [c for c in cols if ".dff" in c.name.lower() and not c.all_objects]:
        bpy.data.collections.remove(col)
    for blocks, store in ((meshes, bpy.data.meshes), (materials, bpy.data.materials), (images, bpy.data.images)):
        for block in blocks:
            if block.users == 0:
                store.remove(block)


class VSIM_OT_car_import(Operator):
    bl_idname = "vsim.car_import"
    bl_label = "Import car"
    bl_description = ("Найти DFF машины в папке игры, импортировать и сразу выполнить Load car. "
                      "Машина, загруженная этой кнопкой раньше, заменяется")
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        vs = scene.vsim
        try:
            name, error = find_model(vs.car_query)
        except OSError as e:
            name, error = None, "Не удалось прочитать файлы: %s" % e
        path = find_dff(name) if name else None
        if name and path is None:
            error = "Не нашёл %s.dff в папке игры %s. Машины должны лежать отдельными файлами, архивы .img не читаются" % (
                name, main().game_dir())
        if not error and foreign_car(scene) is not None:
            error = "В сцене уже есть машина, импортированная вручную. Удали её и нажми ещё раз"
        if error:
            self.report({'ERROR'}, error)
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        remove_car(scene)
        before = set(bpy.data.objects.keys())
        # дальше всегда FINISHED: прошлая машина уже убрана, и Ctrl+Z должен её вернуть
        try:
            bpy.ops.import_scene.dff(filepath=path)
        except Exception as e:
            self.report({'ERROR'}, "DragonFF не импортировал %s: %s" % (os.path.basename(path), e))
            return {'FINISHED'}
        for o in bpy.data.objects:
            if o.name not in before:
                o[MARK] = name
        vs.car_name = name
        try:
            bpy.ops.vsim.vs_load()
        except RuntimeError as e:
            self.report({'ERROR'}, str(e).strip())
            return {'FINISHED'}
        self.report({'INFO'}, vs.status)
        return {'FINISHED'}


class VSIM_PT_car_import(Panel):
    bl_label = "Import car"
    bl_idname = "VSIM_PT_car_import"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'PrevVehToRenderRadmir'

    def draw(self, context):
        col = self.layout.column(align=True)
        col.label(text="ID or DFF name")
        col.prop(context.scene.vsim, "car_query", text="")
        col.operator("vsim.car_import", icon='IMPORT')


classes = (VSIM_OT_car_import, VSIM_PT_car_import)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
