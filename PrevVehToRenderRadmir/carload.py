"""Загрузка машины из папки игры по ID или имени DFF, без ручного импорта"""
import os
import re
from collections import namedtuple

import bpy
from bpy.types import Operator

from . import carmgr, game_textures, plates, tint
from .carmgr import main

MARK = "vsim_car"       # пометка на объектах машины, которую загрузила кнопка Import car
MODEL = "vsim_model"    # на корне машины: под каким именем она загружена кнопкой Load car или Import car
CAR_COLLECTION = re.compile(r"(.+)\.dff(\.\d+)?$")
Car = namedtuple("Car", "name root objects from_file")      # from_file: имя взято из имени файла DFF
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
    if not text.isdigit() and find_dff(text) is not None:
        return text, ""         # модель в игре лежит, а строки ещё нет: Load car об этом скажет
    return None, "Машины %s нет в vehicles.ide" % text


def find_dff(name):
    m = main()
    return carmgr._game_find(name + ".dff", *CAR_DIRS) or m.find_in_game(m.game_dir(), name + ".dff", ("cars",))


def scene_cars(scene):
    """Машины сцены в порядке импорта, новая последней. Машина это корень, внутри которого есть дамми колёс.
    Имя берётся из имени файла DFF: имена внутри файла часто остаются от модели, с которой машину делали"""
    m = main()
    in_scene = {o.name for o in scene.objects}
    out, seen = [], set()

    def add(objects, name):
        for o in objects:
            if o.name not in in_scene or m._base(o.name) not in m.WHEEL_DUMMIES:
                continue
            root = m._top_parent(o)
            if root.name in seen:
                continue
            seen.add(root.name)
            out.append(Car(root.get(MODEL) or name or m._base(root.name), root, [root, *root.children_recursive], bool(name)))

    for col in scene.collection.children_recursive:
        found = CAR_COLLECTION.match(col.name.lower())
        if found:
            add(col.all_objects, found[1])
    add(scene.objects, "")
    return out


def current_car(context):
    """Машина, к которой относится активный выделенный объект, иначе последняя импортированная, иначе None"""
    m = main()
    cars = scene_cars(context.scene)
    obj = context.view_layer.objects.active
    if obj is not None and obj.select_get():
        root = m._top_parent(obj)
        for car in cars:
            if car.root is root or car.root == root:
                return car
    return cars[-1] if cars else None


def detect_name(context, car):
    """(имя модели, взято ли оно из поля ID or DFF name). Прошлая машина сюда не попадает никогда"""
    m = main()
    vs, ide = context.scene.vsim, m._DB["ide"]
    names = []
    if car is not None:
        names.append(car.name)
        if not car.from_file and MODEL not in car.root:
            names += [m._base(c.name) for o in car.objects for c in o.users_collection]
    else:                       # без дамми колёс: лодка, прицеп или часть машины
        in_scene = {o.name for o in context.scene.objects}
        obj = context.view_layer.objects.active
        while obj is not None:
            names.append(m._base(obj.name))
            obj = obj.parent
        for col in reversed(context.scene.collection.children_recursive):
            found = CAR_COLLECTION.match(col.name.lower())
            if found and any(o.name in in_scene and "vsim_tune_src" not in o for o in col.all_objects):
                names.insert(0, found[1])
        names += [m._base(o.name) for o in context.scene.objects if o.parent is None]
    names = [re.sub(r"\.(dff|obj)$", "", n) for n in names]
    known = next((n for n in names if n in ide), None)
    if known:
        return known, False
    if vs.query_typed:          # поле заполнили после прошлой загрузки: человек сам говорит, что это за машина
        name, _error = find_model(vs.car_query)
        if name:
            return name, True
    return (names[0] if car is not None else None), False


def mark(scene, car, name):
    """Запомнить на самой машине, под каким именем она загружена"""
    m = main()
    if car is not None:
        car.root[MODEL] = name
        return
    for o in scene.objects:
        if o.parent is None and not o.name.startswith("VSIM") and "vsim_tune_src" not in o:
            o[MODEL] = name


def reset(scene):
    """Забыть прошлую машину: строки игры, винил, диски, тонировку, позы и список недостающих текстур"""
    m = main()
    vs, cm = scene.vsim, scene.vsim_cm
    m.spin_stop(scene)
    m.close_all(vs)
    vs.steer_angle = 0.0
    m._BUSY[0] = True
    try:
        vs.wheel_set = "STOCK"
        vs.car_name = vs.ide_line = vs.handling_line = ""
        for bit, _n, _d in m.MODEL_FLAGS:
            setattr(vs, "mf_%d" % bit, False)
        for bit, _n, _d in m.HANDLING_FLAGS:
            setattr(vs, "hf_%d" % bit, False)
        vs.wheel_front_w = vs.wheel_rear_w = "STOCK"
    finally:
        m._BUSY[0] = False
    vs.status = vs.clearance_text = ""
    cm.vinyl_key = ""
    cm.wheel = 0
    tint.reset(scene)
    game_textures.missing.clear()


def forget_stale(scene):
    """Сбрасывает данные, если загруженной машины в сцене уже нет или после неё импортировали другую"""
    name = scene.vsim.car_name
    if not name:
        return
    cars = scene_cars(scene)
    if not any(o.get(MODEL) == name for o in scene.objects) or (cars and MODEL not in cars[-1].root):
        reset(scene)


def adopt(scene):
    """Файл из версии до 1.23: у загруженной машины ещё нет пометки"""
    vs = scene.vsim
    if not vs.car_name or any(MODEL in o for o in scene.objects):
        return
    cars = scene_cars(scene)
    if cars and cars[-1].name == vs.car_name:
        cars[-1].root[MODEL] = vs.car_name
    elif not cars and scene.objects:
        mark(scene, None, vs.car_name)


def remove_leftovers(scene):
    """После удаления машины через A и X в её коллекции остаются скрытые колёса, коллизия и лоды.
    Из-за них аддон считал бы, что машина ещё в сцене, а её колесо попало бы на новую"""
    m = main()
    if any(o.name.startswith("VSIM_tune_") for o in scene.objects):
        in_use = {o.name for o in scene.objects if "vsim_tune_src" in o}
    else:
        in_use = set()
    names = {o.name for o in bpy.context.view_layer.objects}
    for col in list(scene.collection.children_recursive):
        if not CAR_COLLECTION.match(col.name.lower()):
            continue
        objects = list(col.all_objects)
        if objects and all(o.name in names and o.name not in in_use and o.hide_get() and _is_extra(m, o) for o in objects):
            for o in objects:
                bpy.data.objects.remove(o, do_unlink=True)


def _is_extra(m, o):
    n = m._base(o.name)
    if n in m.WHEEL_DUMMIES or o.type != 'MESH':
        return False
    return (n.startswith("wheel") or any(k in n for k in ("_vlo", "_lod", "_dam", "_col")) or "vsim_tune_src" in o
            or getattr(getattr(o, "dff", None), "type", "") == 'COL')


def foreign_car(scene):
    """Дамми колеса машины, которую импортировали вручную, или None"""
    m = main()
    return next((o for o in scene.objects if m._base(o.name) in m.WHEEL_DUMMIES and MARK not in o), None)


def remove_car(scene):
    """Убирает машину прошлой загрузки вместе с её тюнингом и дисками. Чужие объекты сцены не трогает"""
    reset(scene)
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
    plates.apply(scene)
    for blocks, store in ((meshes, bpy.data.meshes), (materials, bpy.data.materials), (images, bpy.data.images)):
        for block in blocks:
            if block.users == 0:
                store.remove(block)


KEEP = ("ground_render",)           # объекты рендерщика, которые Clear cache не трогает, даже если они лежат внутри машины
HDR_FILES = (".hdr", ".exr")


def _from_dff(o):
    """Объект создан импортом DFF или этим аддоном"""
    if MARK in o or MODEL in o or o.name.startswith("VSIM_") or any(k.startswith("vsim_") for k in o.keys()):
        return True
    dff = getattr(o, "dff", None)
    if dff is None:
        return False
    # frame_index и atomic_index не подходят: их DragonFF ставит любым объектам сцены, а эти только при импорте
    return getattr(dff, "type", "") in ("COL", "SHA", "BRK") or any(
        k in dff.bl_rna.properties and dff.is_property_set(k) for k in ("export_normals", "triangle_strip", "export_frame_name"))


def _keep_image(image):
    """HDRI и служебные картинки Blender"""
    return (image.type in ('RENDER_RESULT', 'COMPOSITING') or image.is_float
            or image.name.lower().endswith(HDR_FILES) or image.filepath.lower().endswith(HDR_FILES))


def clear_cache(scene):
    """Убирает из сцены все машины, детали и диски, а из файла неиспользуемые меши, материалы и текстуры.
    Камеры, свет, World с HDRI, Ground_Render и остальные объекты рендерщика остаются на месте.
    Возвращает (сколько удалено объектов, сколько мешей, материалов и текстур)"""
    m = main()
    frames = {o for car in scene_cars(scene) for o in car.objects if o.type in ('EMPTY', 'ARMATURE')}
    doomed = {o for o in scene.objects if (_from_dff(o) or o in frames)
              and m._base(o.name) not in KEEP and o.type not in ('CAMERA', 'LIGHT', 'LIGHT_PROBE')}
    reset(scene)                        # создаёт и убирает служебные объекты, поэтому список ниже сверяется со сценой
    doomed = [o for o in scene.objects if o in doomed]
    bpy.context.view_layer.update()
    stay = [(o, o.matrix_world.copy()) for o in scene.objects if o.parent in doomed and o not in doomed]
    for o, world in stay:
        o.parent = None
        o.matrix_world = world
    bpy.data.batch_remove(doomed)
    for col in [c for c in bpy.data.collections if CAR_COLLECTION.match(re.sub(r"\.dff\..+$", ".dff", c.name.lower())) and not c.all_objects]:
        bpy.data.collections.remove(col)
    plates.apply(scene)
    unused = 0
    for store in ("meshes", "materials", "images"):
        blocks = [b for b in getattr(bpy.data, store) if b.users == 0 and not (store == "images" and _keep_image(b))]
        unused += len(blocks)
        bpy.data.batch_remove(blocks)
    game_textures.forget()
    m._FIND_CACHE.clear()
    return len(doomed), unused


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
        if not error and not vs.clear_cache and foreign_car(scene) is not None:
            error = "В сцене уже есть машина, импортированная вручную. Включи Clear cache или удали её и нажми ещё раз"
        if error:
            self.report({'ERROR'}, error)
            return {'CANCELLED'}
        if context.mode != 'OBJECT':
            bpy.ops.object.mode_set(mode='OBJECT')
        cleared = clear_cache(scene) if vs.clear_cache else None
        if cleared is None:
            remove_car(scene)
        # не по именам: удалённые через X объекты ещё живут в файле, и Blender отдаёт их имена новым
        before = {o.as_pointer() for o in scene.objects}
        # дальше всегда FINISHED: прошлая машина уже убрана, и Ctrl+Z должен её вернуть
        try:
            bpy.ops.import_scene.dff(filepath=path)
        except Exception as e:
            self.report({'ERROR'}, "DragonFF не импортировал %s: %s" % (os.path.basename(path), e))
            return {'FINISHED'}
        for o in scene.objects:
            if o.as_pointer() not in before:
                o[MARK] = name
        vs.car_name = name
        try:
            bpy.ops.vsim.vs_load()
        except RuntimeError as e:
            self.report({'ERROR'}, str(e).strip())
            return {'FINISHED'}
        note = ". Очищено: объектов %d, мешей, материалов и текстур %d" % cleared if cleared else ""
        self.report({'WARNING'} if not vs.handling_line else {'INFO'}, vs.status + note)
        return {'FINISHED'}


classes = (VSIM_OT_car_import,)


def register():
    for c in classes:
        bpy.utils.register_class(c)


def unregister():
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
