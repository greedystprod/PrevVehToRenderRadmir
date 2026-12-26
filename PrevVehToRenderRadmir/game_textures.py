"""Текстуры из TXD игры. После импорта DFF подставляются сами, вместо тех, которых DragonFF не нашёл"""
import os
import re

import bpy
from bpy.app.handlers import persistent

from . import txd_reader

SHARED = (("CustomSAA2",), ("game", "CustomSAA2"), ("models", "generic"))              # где лежит vehicle.txd
CAR_TXD = (("models", "img", "cars_t"), ("models", "img", "cars"), ("models", "img", "cars2"))
KEY = "vsim_txd"            # пометка на картинке: из какого TXD и какая текстура
TAIL = re.compile(r"(\.(\d{3}|png|tga|dds|bmp|jpe?g|alphatexture))+$")     # .001 от Blender, расширение, пометка DragonFF
RUN_DELAY = 0.1             # секунд от импорта до подстановки: DragonFF успевает закончить

_index_cache = {}           # путь TXD: (время изменения, {имя: текстура})
_ide_cache = {}             # путь IDE: (время изменения, ({модель: TXD}, {TXD: родительский TXD}))
_seen = {"materials": 0, "objects": 0}
missing = []                # имена текстур, которых не нашлось при последней подстановке


def _cached(cache, path, read, empty):
    try:
        mtime = os.path.getmtime(path)
    except OSError:
        return empty
    hit = cache.get(path)
    if hit is None or hit[0] != mtime:
        try:
            value = read(path)
        except (OSError, ValueError) as e:
            print("[Textures] не прочитал %s: %s" % (path, e))
            value = empty
        hit = cache[path] = (mtime, value)
    return hit[1]


def _txd_index(path):
    return _cached(_index_cache, path, txd_reader.read_txd_index, {})


def _find(root, places, fname):
    for place in places:
        path = os.path.join(root, *place, fname)
        if os.path.isfile(path):
            return path
    return None


def txd_paths(root, model, find):
    """TXD модели в том порядке, в котором их смотрит игра: общий vehicle.txd, свой TXD из IDE и его родители"""
    names = [model]
    for ide in (find(root, "vehicles.ide", ("customsaa2",)), find(root, "veh_mods.ide", ("veh_mods",))):
        models, parents = _cached(_ide_cache, ide, txd_reader.read_ide_txd_names, ({}, {})) if ide else ({}, {})
        if model in models:
            names = []
            name = models[model]
            while name and name not in names:
                names.append(name)
                name = parents.get(name)
            if model not in names:
                names.append(model)
            break
    paths = [_find(root, SHARED, "vehicle.txd")] + [_find(root, CAR_TXD, name + ".txd") for name in names]
    return [p for p in paths if p]


def texture_names(material):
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


def _is_missing(image):
    """Картинки нет, либо DragonFF поставил пустую заглушку на файл, которого нет"""
    if image is None:
        return True
    return (image.source == 'FILE' and image.packed_file is None
            and not os.path.isfile(bpy.path.abspath(image.filepath, library=image.library)))


def _missing_nodes(objects):
    """[(узел, имя текстуры)] узлов без картинки"""
    out, seen = [], set()
    for o in objects:
        for slot in o.material_slots:
            mt = slot.material
            if mt is None or mt.name in seen or not mt.node_tree or mt.library is not None:
                continue
            seen.add(mt.name)
            for node in mt.node_tree.nodes:
                if node.type != 'TEX_IMAGE' or node.name.startswith("VSIM") or not _is_missing(node.image):
                    continue
                name = node.label.removesuffix(".alphatexture")
                if name:
                    out.append((node, name))
    return out


def _load(path, tex):
    import numpy as np
    w, h, rgba = tex.decode()
    image = bpy.data.images.new(tex.name, w, h, alpha=True)
    image.pixels.foreach_set((np.ascontiguousarray(rgba[::-1], dtype=np.float32) / 255.0).ravel())
    image.pack()            # картинка хранится в .blend, файл можно отдать другому человеку
    image[KEY] = "%s/%s" % (os.path.basename(path).lower(), tex.name.lower())
    return image


def fill():
    """Подставляет недостающие текстуры моделям из коллекций *.dff. Назначенные не трогает. Возвращает число узлов"""
    from . import find_in_game, game_dir
    root = game_dir()
    loaded = {i[KEY]: i for i in bpy.data.images if KEY in i}
    count, lost = 0, set()
    for col in bpy.data.collections:
        m = re.match(r"(.+)\.dff(\.\d+)?$", col.name.lower())
        nodes = _missing_nodes(col.all_objects) if m else []
        if not nodes:
            continue
        paths = txd_paths(root, m[1], find_in_game) if os.path.isdir(root) else []
        for node, name in nodes:
            path = next((p for p in paths if name.lower() in _txd_index(p)), None)
            if path is None:
                lost.add(name)
                continue
            key = "%s/%s" % (os.path.basename(path).lower(), name.lower())
            if key not in loaded:
                try:
                    loaded[key] = _load(path, _txd_index(path)[name.lower()])
                except (OSError, ValueError, IndexError) as e:
                    print("[Textures] не распаковал %s из %s: %s" % (name, path, e))
                    lost.add(name)
                    continue
            stub, node.image = node.image, loaded[key]
            if stub is not None and stub.users == 0:
                bpy.data.images.remove(stub)
            count += 1
    missing[:] = sorted(lost, key=str.lower)
    if missing:
        print("[Textures] нет в TXD игры: " + ", ".join(missing))
    return count


def forget():
    """Забыть прочитанные TXD и список недостающих текстур"""
    _index_cache.clear()
    _ide_cache.clear()
    missing.clear()


def enabled():
    addon = bpy.context.preferences.addons.get(__package__)
    return addon is not None and addon.preferences.auto_textures


def _run():
    """После импорта: текстуры, прозрачность, блики. Шаг отмены свой, иначе Ctrl+Z следующего действия убрал бы и текстуры"""
    from . import carmgr, plates, transparency
    if bpy.context.mode != 'OBJECT':
        return None
    count = fill() if enabled() else 0
    if transparency.apply() + carmgr.convert_new(bpy.context.scene) + plates.apply(bpy.context.scene) + count:
        windows = bpy.context.window_manager.windows
        if windows:
            with bpy.context.temp_override(window=windows[0]):
                bpy.ops.ed.undo_push(message="Game materials")
    return None


def _check_car():
    """Машину удалили или импортировали другую: данные прошлой больше не показываем"""
    from . import carload
    if bpy.context.mode == 'OBJECT':
        carload.forget_stale(bpy.context.scene)
    return None


def _refresh():
    """Цвет или альфу поменяли в панели DragonFF"""
    from . import colors, transparency
    if bpy.context.mode == 'OBJECT':
        transparency.apply()
        colors.refresh(bpy.context.scene)
    return None


@persistent
def _on_update(_scene, depsgraph=None):
    n = len(bpy.data.materials)
    objects = len(bpy.data.objects)
    if objects != _seen["objects"] and not bpy.app.timers.is_registered(_check_car):
        bpy.app.timers.register(_check_car, first_interval=RUN_DELAY)
    _seen["objects"] = objects
    if depsgraph is not None and depsgraph.id_type_updated('MATERIAL') and not bpy.app.timers.is_registered(_refresh):
        bpy.app.timers.register(_refresh, first_interval=RUN_DELAY)
    if n > _seen["materials"] and not bpy.app.timers.is_registered(_run):
        bpy.app.timers.register(_run, first_interval=RUN_DELAY)
    _seen["materials"] = n


@persistent
def _on_load(*_args):
    _seen["materials"] = len(bpy.data.materials)
    _seen["objects"] = len(bpy.data.objects)
    missing.clear()
    from . import carload, colors, plates
    for scene in bpy.data.scenes:
        carload.adopt(scene)
        plates.adopt(scene)
    colors.guard_export()       # в файле уже могут быть окрашенные материалы


def register():
    _seen["materials"] = 0
    bpy.app.handlers.depsgraph_update_post.append(_on_update)
    bpy.app.handlers.load_post.append(_on_load)


def unregister():
    bpy.app.handlers.depsgraph_update_post.remove(_on_update)
    bpy.app.handlers.load_post.remove(_on_load)
    for timer in (_run, _refresh, _check_car):
        if bpy.app.timers.is_registered(timer):
            bpy.app.timers.unregister(timer)
    _index_cache.clear()
    _ide_cache.clear()
