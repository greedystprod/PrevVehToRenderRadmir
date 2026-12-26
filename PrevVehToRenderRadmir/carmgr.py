"""Car Manager: винилы и тюнинг-детали машины из файлов игры. Отдельная вкладка Car Manager"""
import collections
import importlib
import math
import os
import re
import subprocess

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, StringProperty
from bpy.types import Operator, Panel, PropertyGroup
from mathutils import Matrix

from . import carmgr_data, colors, game_textures, plates, tint, transparency, txd_reader

CAT = "Car Manager"

# Место детали, как в игре: начало имени DFF -> узел модели машины.
# ug_* это точки крепления, деталь добавляется к кузову
UPGRADE_FRAMES = {"bnt": "ug_bonnet", "bntl": "ug_bonnet_left", "bntr": "ug_bonnet_right", "spl": "ug_spoiler",
                  "wg_l": "ug_wing_left", "wg_r": "ug_wing_right", "fbb": "ug_frontbullbar", "bbb": "ug_backbullbar",
                  "lgt": "ug_lights", "rf": "ug_roof", "nto": "ug_nitro"}
# эти детали заменяют собой всё, что висит на узле
REPLACE_FRAMES = {"fbmp": "bump_front_dummy", "rbmp": "bump_rear_dummy", "exh": "exhaust_ok"}
TYPE_TITLES = (
    ("FRONT_BUMPER", "Передний бампер"), ("REAR_BUMPER", "Задний бампер"), ("SPOILER", "Спойлер"),
    ("EXHAUST", "Обвес exh (юбки, кузов, выхлоп)"), ("ROOF", "Крыша"), ("HOOD", "Капот"), ("SIDESKIRT", "Пороги"),
    ("WHEELS", "Диски"),
)


def main():
    return importlib.import_module(__package__)


def data():
    """Дампы и файлы игры в виде словарей. Изменённые файлы перечитываются сами"""
    m = main()
    return carmgr_data.load(m.dumps_dir(), m.game_dir(), m.find_in_game)


def model_id(vs):
    """ID модели из строки vehicles.ide загруженной машины или 0"""
    try:
        return int(vs.ide_line.split(",")[0].strip())
    except (ValueError, IndexError):
        return 0


def _root(scene):
    m = main()
    for o in scene.objects:
        if m._base(o.name) in m.WHEEL_DUMMIES:
            return m._top_parent(o)
    return None


def _walk(obj):
    yield obj
    for c in obj.children_recursive:
        yield c


# ------------------------------------------------------------------ файлы игры

def _game_find(fname, *subdirs):
    m = main()
    root = m.game_dir()
    for sd in subdirs:
        p = os.path.join(root, *sd, fname)
        if os.path.isfile(p):
            return p
    return None


def part_files(comp_id):
    """(путь DFF, путь TXD) детали или None"""
    mod = data()["mods"].get(str(comp_id))
    if not mod:
        return None, None
    m = main()
    dff = _game_find(mod[0] + ".dff", ("models", "img", "cars2"), ("models", "img", "cars"))
    if dff is None:
        dff = m.find_in_game(m.game_dir(), mod[0] + ".dff", ("cars2", "img"))
    return dff, mod[1]


# ------------------------------------------------------------------ винилы

INDIVIDUAL = ("models", "paintjobs", "individual")     # <ID машины>.txd, каждая текстура внутри это винил
COMMON = ("models", "paintjobs", "common")             # каждый TXD это винил для любой машины

Vinyl = collections.namedtuple("Vinyl", "key name path ids price")     # ids и price из дампов, без них [] и None


def vinyl_folder():
    """Папка models/paintjobs или None"""
    path = os.path.join(main().game_dir(), *COMMON[:-1])
    return path if os.path.isdir(path) else None


def _common_names():
    """Имена TXD общих винилов. Папка перечитывается, когда меняется"""
    path = os.path.join(main().game_dir(), *COMMON)
    try:
        mtime = os.path.getmtime(path)
        if _common["key"] != (path, mtime):
            _common["names"] = sorted((f[:-4] for f in os.listdir(path) if f.lower().endswith(".txd")), key=_name_key)
            _common["key"] = (path, mtime)
    except OSError:
        return []
    return _common["names"]


_common = {"key": None, "names": []}


def _vinyl(kind, name, path, mid):
    """Винил из файла игры, дополненный ID и ценой из дампов"""
    d = data()
    index = d.get("_pj_names")
    if index is None:
        index = d["_pj_names"] = {}
        for pid, p in d["pjs"].items():
            index.setdefault((p["t"], p["n"].lower()), []).append(int(pid))
    ids = index.get((1 if kind == "individual" else 0, name.lower()), [])
    linked = d["links"].get(str(mid), ())
    ids = sorted(ids, key=lambda i: (i not in linked, i))       # одно имя бывает у нескольких ID, привязанный к машине первый
    return Vinyl("%s/%s" % (kind, name), name, path, ids, d["pjs"][str(ids[0])]["p"] if ids else None)


def car_vinyls(mid):
    """(индивидуальные, общие) винилы машины по файлам игры"""
    path = _game_find("%d.txd" % mid, INDIVIDUAL)
    own = [_vinyl("individual", tex.name, path, mid) for tex in game_textures._txd_index(path).values()] if path else []
    own.sort(key=lambda v: _name_key(v.name))
    folder = os.path.join(main().game_dir(), *COMMON)
    return own, [_vinyl("common", name, os.path.join(folder, name + ".txd"), mid) for name in _common_names()]


def lost_vinyls(mid, own):
    """Имена винилов, которые в базе привязаны к машине, а в её TXD их нет"""
    d = data()
    have = {v.name.lower() for v in own}
    names = {d["pjs"][str(p)]["n"] for p in d["links"].get(str(mid), ()) if d["pjs"][str(p)]["t"] == 1}
    return sorted((n for n in names if n.lower() not in have), key=_name_key)


def find_vinyl(key, mid):
    own, common = car_vinyls(mid)
    return next((v for v in own + common if v.key == key), None)


def _load_image(path, tex_name):
    """TXD -> картинка Blender (RGBA). Повторно не декодируется"""
    import numpy as np
    key = "VSIMPJ_%s_%s" % (os.path.basename(path), tex_name)
    img = bpy.data.images.get(key)
    if img is not None and img.size[0] > 0:
        return img
    texs = txd_reader.read_txd_index(path)
    tex = texs.get(tex_name.lower()) or next(iter(texs.values()), None)
    if tex is None:
        return None
    w, h, rgba = tex.decode()
    img = bpy.data.images.new(key, w, h, alpha=True)
    arr = np.ascontiguousarray(rgba[::-1], dtype=np.float32) / 255.0
    img.pixels.foreach_set(arr.ravel())
    img.pack()
    img.update()
    return img


def _remap_nodes(scene):
    """Узлы-текстуры, в названии которых есть remap (remap, remap_chrome и т.д.)"""
    root = _root(scene)
    if root is None:
        return []
    out, seen = [], set()
    for o in _walk(root):
        if o.type != 'MESH':
            continue
        for slot in o.material_slots:
            mt = slot.material
            if mt is None or mt.name in seen or not mt.node_tree:
                continue
            seen.add(mt.name)
            for n in mt.node_tree.nodes:
                if n.type != 'TEX_IMAGE':
                    continue
                name = ((n.label or "") + " " + (n.image.name if n.image else "")).lower()
                if "remap" in name or "vsim_pj_orig" in n:
                    out.append(n)
    return out


def vinyl_clear(scene):
    n = 0
    for node in _remap_nodes(scene):
        if "vsim_pj_orig" in node:
            orig = bpy.data.images.get(node["vsim_pj_orig"])
            node.image = orig
            del node["vsim_pj_orig"]
            n += 1
    scene.vsim_cm.vinyl_key = ""
    return n


def vinyl_apply(scene, key):
    cm = scene.vsim_cm
    v = find_vinyl(key, model_id(scene.vsim))
    if v is None:
        return 'ERROR', "Винила %s нет в файлах игры" % key.split("/")[-1]
    nodes = _remap_nodes(scene)
    if not nodes:
        return 'ERROR', "В машине нет материала с текстурой remap (кузов)"
    img = _load_image(v.path, v.name)
    if img is None:
        return 'ERROR', "В %s нет текстуры" % os.path.basename(v.path)
    for node in nodes:
        if "vsim_pj_orig" not in node:
            node["vsim_pj_orig"] = node.image.name if node.image else ""
        node.image = img
    cm.vinyl_key = key
    return 'INFO', "Винил %s установлен" % v.name


# ------------------------------------------------------------------ детали

def _ser(pg):
    out = []
    for p in pg.bl_rna.properties:
        ident = p.identifier
        if ident in ("rna_type", "name"):
            continue
        v = getattr(pg, ident)
        if isinstance(v, float):
            v = round(v, 4)
        elif hasattr(v, "__len__") and not isinstance(v, str):
            v = tuple(round(x, 4) if isinstance(x, float) else x for x in v)
        out.append((ident, v))
    return tuple(out)


MARKERS = ("(60, 255, 0, 255)", "(255, 60, 0, 255)", "(0, 175, 255, 255)", "(255, 0, 175, 255)")   # цвета кузова 1..4


def material_parts(mt):
    """Что сравниваем у материала: {поле: значение}"""
    if mt is None or not mt.node_tree:
        return None
    nt = mt.node_tree
    parts = {"texture": tuple(sorted((n.label or (n.image.name if n.image else "")).lower() for n in nt.nodes
                                     if n.type == 'TEX_IMAGE' and n.name != main().HL_ON_NODE))}
    marker = mt.dff.preset_mat_cols if hasattr(mt, "dff") and mt.dff.preset_mat_cols in MARKERS else None
    if marker:
        parts["color"] = marker
    else:
        base = nt.nodes.get("DragonFF_BaseColorConst")
        parts["color"] = (tuple(round(x, 3) for x in base.outputs[0].default_value) if base is not None else (),
                          tuple(round(x, 3) for x in mt.diffuse_color))
    for k, v in mt.items():
        if k.startswith("dragonff_rw_") and k != "dragonff_rw_texture_name":
            parts["rw:" + k[12:]] = round(v, 4) if isinstance(v, float) else v
    if hasattr(mt, "dff"):
        for k, v in _ser(mt.dff):
            if k != "preset_mat_cols":
                parts["dff:" + k] = v
    return parts


def material_signature(mt):
    parts = material_parts(mt)
    return None if parts is None else tuple(sorted(parts.items(), key=lambda kv: kv[0]))


def _diff(a, b):
    pa, pb = material_parts(a), material_parts(b)
    return [k for k in sorted(set(pa) | set(pb)) if pa.get(k) != pb.get(k)]


def dedupe_materials(objs, before_materials, before_images=()):
    """Материалы нового импорта, совпадающие с уже существующими, заменяются существующими, лишние удаляются.
    Возвращает (число замен, список строк о материалах, которые с текстурой как у имеющихся, но не совпали)"""
    known = {}
    by_tex = {}
    for mt in bpy.data.materials:
        if mt.name in before_materials:
            sig = material_signature(mt)
            if sig is not None:
                known.setdefault(sig, mt)
                by_tex.setdefault(material_parts(mt)["texture"], mt)
    swapped = 0
    notes = []
    for o in objs:
        if o.type != 'MESH':
            continue
        for slot in o.material_slots:
            mt = slot.material
            if mt is None or mt.name in before_materials:
                continue
            sig = material_signature(mt)
            if sig is None:
                continue
            keep = known.setdefault(sig, mt)
            if keep is not mt:
                slot.material = keep
                swapped += 1
            else:
                twin = by_tex.get(material_parts(mt)["texture"])
                if twin is not None and twin is not mt:
                    notes.append("%s != %s: %s" % (mt.name, twin.name, ", ".join(_diff(mt, twin)[:4])))
    for mt in list(bpy.data.materials):
        if mt.name not in before_materials and mt.users == 0:     # заменённые и оставшиеся от удалённых _dam/Collision
            bpy.data.materials.remove(mt)
    for img in list(bpy.data.images):
        if img.name not in before_images and img.users == 0 and not img.name.startswith("VSIMPJ_"):
            bpy.data.images.remove(img)
    return swapped, notes


def _in_view_layer(obj):
    """hide_set/hide_get работают только для объектов во view layer (не в исключённой коллекции)"""
    return bpy.context.view_layer.objects.get(obj.name) is obj


def _drop(obj):
    """Удалить объект вместе с его мешем, если мешем больше никто не пользуется"""
    data_ = obj.data
    bpy.data.objects.remove(obj, do_unlink=True)
    if data_ is not None and getattr(data_, "users", 1) == 0 and isinstance(data_, bpy.types.Mesh):
        bpy.data.meshes.remove(data_)


def _installed(scene):
    """{тип: (comp_id, [объекты])}"""
    out = {}
    for o in scene.objects:
        if "vsim_part" in o:
            t = o["vsim_part_type"]
            out.setdefault(t, (o["vsim_part"], []))[1].append(o)
    return out


def part_remove(scene, ptype):
    """Убрать деталь типа ptype и вернуть родные узлы, если их больше никто не прячет"""
    if ptype == "WHEELS":
        main().tuning_stock(bpy.context)
        scene.vsim_cm.wheel = 0
        return
    for o in list(scene.objects):
        if o.get("vsim_part_type") == ptype:
            _drop(o)
    for o in scene.objects:
        if o.get("vsim_part_hidden") == ptype:
            if _in_view_layer(o):
                o.hide_set(False)
            del o["vsim_part_hidden"]


def component(comp_id):
    """Деталь из veh_mods.ide: n название, t тип, p цена, dff имя файла. Название и цена из tuning.json, если он есть.
    None, если такой детали нет или её тип по имени DFF неизвестен"""
    d = data()
    mod = d["mods"].get(str(comp_id))
    ptype = carmgr_data.part_type(mod[0]) if mod else None
    if ptype is None:
        return None
    named = d["comps"].get(str(comp_id), {})
    if named.get("t") != ptype:     # под этим ID в базе записана деталь другого типа, её название сюда не подходит
        named = {}
    return {"n": named.get("n") or mod[0], "t": ptype, "p": named.get("p"), "dff": mod[0]}


def is_installed(scene, comp_id):
    """Стоит ли на машине эта деталь или этот диск"""
    return scene.vsim_cm.wheel == comp_id or any(cid == comp_id for cid, _objs in _installed(scene).values())


def _part_frame(root, dff_name):
    """(объект-узел, заменяет ли деталь родные меши, имя узла) для детали по имени её DFF"""
    low = dff_name.lower()
    prefix = low[:4] if low.startswith(("wg_l", "wg_r")) else low.split("_")[0]
    replaces = prefix in REPLACE_FRAMES
    want = REPLACE_FRAMES.get(prefix) or UPGRADE_FRAMES.get(prefix)
    if want is None:
        return None, False, ""
    base = main()._base
    names = {}
    for o in _walk(root):
        if "vsim_part" not in o:
            names.setdefault(base(o.name).lower(), o)
    if want == "exhaust_ok" and want not in names:
        # меши exh_* сделаны от начала координат chassis, родного выхлопа отдельным мешем у машины нет
        return names.get("chassis"), False, want
    return names.get(want), replaces, want


def part_install(scene, comp_id):
    comps = component(comp_id)
    if comps is None:
        return 'ERROR', "Неизвестная деталь %s" % comp_id
    ptype = comps["t"]
    dff, _txd = part_files(comp_id)
    if dff is None:
        return 'ERROR', "Не нашёл DFF детали %s" % (data()["mods"].get(str(comp_id)) or ["?"])[0]
    m = main()
    if ptype == "WHEELS":
        m.TUNING_WHEEL = os.path.splitext(os.path.basename(dff))[0]
        level, msg = m.tuning_install(bpy.context)
        if level != 'ERROR':
            scene.vsim_cm.wheel = int(comp_id)
        return level, msg
    root = _root(scene)
    if root is None:
        return 'ERROR', "Сначала загрузи машину (нет дамми колёс)"
    dff_name = os.path.splitext(os.path.basename(dff))[0]
    frame, replaces, frame_name = _part_frame(root, dff_name)
    if frame is None:
        return 'ERROR', ("В модели нет узла %s, деталь %s ставить некуда" % (frame_name, dff_name) if frame_name
                         else "Не знаю, куда ставится деталь %s" % dff_name)
    part_remove(scene, ptype)
    before = set(bpy.data.objects.keys())
    before_mats = set(bpy.data.materials.keys())
    before_imgs = set(bpy.data.images.keys())
    try:
        bpy.ops.import_scene.dff(filepath=dff)
    except Exception as e:
        return 'ERROR', "DragonFF не импортировал %s: %s" % (os.path.basename(dff), e)
    new = [bpy.data.objects[n] for n in bpy.data.objects.keys() if n not in before]
    for o in list(new):
        if o.name.lower().startswith("collision") or "_dam" in o.name.lower() and o.type == 'MESH':
            _drop(o)
            new.remove(o)
    if not any(o.type == 'MESH' for o in new):
        for o in new:
            _drop(o)
        return 'ERROR', "В %s нет мешей" % os.path.basename(dff)
    swapped, notes = dedupe_materials(new, before_mats, before_imgs)
    if notes:
        print("[Car Manager] материалы не слиты:\n  " + "\n  ".join(notes))
    if game_textures.enabled():
        game_textures.fill()
    transparency.apply()
    convert_new(scene)
    m.hl_apply(scene)
    colors.apply(scene)
    if tint.active(scene.vsim_cm):
        tint.apply(scene)
    if scene.vsim_cm.vinyl_key:
        vinyl_apply(scene, scene.vsim_cm.vinyl_key)     # материалы remap новой детали тоже получают винил
    # Игра берёт у детали только меш и ставит его ровно в узел машины, положение из DFF детали не учитывается
    bpy.context.view_layer.update()
    meshes = [o for o in new if o.type == 'MESH']
    origin = meshes[0].matrix_world.inverted_safe()
    places = [origin @ o.matrix_world for o in meshes]
    for o, place in zip(meshes, places):
        o["vsim_part"] = int(comp_id)
        o["vsim_part_type"] = ptype
        o.parent = frame
        o.matrix_parent_inverse = Matrix.Identity(4)
        o.matrix_basis = place
    for o in new:
        if o.type != 'MESH':
            _drop(o)
    plates.apply(scene)
    hidden = 0
    if replaces:
        for o in _walk(frame):
            if "vsim_part" in o or o.type != 'MESH':
                continue
            if _in_view_layer(o) and not o.hide_get():
                o["vsim_part_hidden"] = ptype
                o.hide_set(True)
                hidden += 1
    return 'INFO', "Деталь %s установлена на %s%s%s" % (comps["n"], m._base(frame.name), ", родных узлов скрыто: %d" % hidden if hidden else "",
                                              ", материалов заменено на уже имеющиеся: %d" % swapped if swapped else "")


def parts_clear(scene):
    """Снять весь тюнинг, кроме дисков"""
    for t in list(_installed(scene)):
        part_remove(scene, t)


def _name_key(name):
    """Числа в названии сравниваются как числа: 2 раньше 10"""
    return [int(x) if x.isdecimal() else x for x in re.split(r"([0-9]+)", name.lower())]


def car_parts(dff_name, sort='DFF'):
    """{тип: [(comp_id, имя, цена)]} деталей машины: строка CARMODS.DAT и все диски. sort: ID, DFF или DB"""
    d = data()
    ids = set(d["generic"])
    for stem in d["carmods"].get(dff_name.lower(), ()):
        ids.update(_by_dff().get(stem.lower(), ()))
    out = {}
    for cid in ids:
        c = component(cid)
        if c is not None:
            name = c["dff"] if sort == 'DFF' else c["n"]
            out.setdefault(c["t"], []).append(([] if sort == 'ID' else _name_key(name), cid, name, c["p"]))
    return {t: [r[1:] for r in sorted(rows, key=lambda r: r[:2])] for t, rows in out.items()}


def _by_dff():
    """{имя DFF детали: [ID]} по veh_mods.ide"""
    d = data()
    index = d.get("_by_dff")
    if index is None:
        index = d["_by_dff"] = {}
        for cid, mod in d["mods"].items():
            index.setdefault(mod[0].lower(), []).append(int(cid))
    return index


def parts_problems(dff_name):
    """Почему тюнинга машины нет или он неполный: [(заголовок, [имена DFF])]. Строки короткие, панель узкая"""
    d = data()
    lost = [name for name, key in (("veh_mods.ide", "mods"), ("CARMODS.DAT", "carmods")) if not d[key]]
    if lost:
        return [("Нет файла игры:", lost)]
    stems = d["carmods"].get(dff_name.lower())
    if stems is None:
        return [("Нет в CARMODS.DAT:", [dff_name])]
    out = [("Нет в veh_mods.ide:", [x for x in stems if x.lower() not in _by_dff()]),
           ("Неизвестный тип:", [x for x in stems if carmgr_data.part_type(x) is None])]
    return [(title, names) for title, names in out if names]


# ------------------------------------------------------------------ интерфейс

# цвет красит материалы, у которых в названии есть prim (primary) или sec (secondary)
COLOR_DEFAULT = (1.0, 1.0, 1.0)     # белый: текстура кузова и винил видны как есть


def _on_color(self, context):
    colors.apply_paint(context.scene)



# ------------------------------------------------------------------ пресеты материалов и прозрачность тонировки

# Конвертер материалов DragonFF -> Principled BSDF: блики берутся из данных самого DFF, а не из набора пресетов.
# Данные материала: Reflection Material (reflection_intensity: 0.03 сатин, 0.04 глянец, 0.07 хром),
# Environment Map (env_map_coef) и Specular Material (specular_level). Коэффициенты ниже подкручиваются по картинке.
REFL_FULL = 0.07        # интенсивность отражения, которая считается полным зеркалом (хром)
SPEC_FULL = 0.2         # specular_level, при котором блик на максимуме
REFL_MAX_VALID = 0.15   # значения Reflection Material выше считаем заглушкой по умолчанию (в DFF у сидений и т.п. стоит 0.5) и игнорируем
ENV_TO_REFL = 0.1       # env_map_coef -> эквивалент Reflection Material, если отражения нет
ROUGH_MATTE = 0.6       # шероховатость материала без отражений
ROUGH_MIRROR = 0.05     # шероховатость полного зеркала
PAINT = {"Metallic": 0.15, "Roughness": 0.35, "Coat Roughness": 0.03}     # краска кузова (remap, prim, sec)
PAINT_COAT_FULL = 0.04  # отражение, при котором лак на максимуме
OVERRIDES = {           # то, чего в данных DFF нет: по названию текстуры
    "tire":  {"Metallic": 0.5, "Roughness": 1.0, "IOR": 1.0},
    "brake": {"Metallic": 0.75, "Roughness": 1.0, "IOR": 1.0},
}


def _tex_names(mt):
    return " ".join((n.label or (n.image.name if n.image else "")) for n in mt.node_tree.nodes if n.type == 'TEX_IMAGE').lower()


def is_glass(mt):
    """Стекло: glass в названии или текстура steklo/glass (но не стекло фар)"""
    name = mt.name.lower()
    if "light" in name or "vehiclelights" in _tex_names(mt):
        return False
    return name.startswith("glass") or "steklo" in _tex_names(mt) or "glass" in _tex_names(mt)


def reflection_strength(mt):
    """Сила отражения материала по данным DFF, в единицах Reflection Material"""
    dff = getattr(mt, "dff", None)
    if dff is None:
        return 0.0
    if dff.export_reflection and 0 < dff.reflection_intensity <= REFL_MAX_VALID:
        return float(dff.reflection_intensity)
    if dff.export_env_map and dff.env_map_coef > 0:
        return float(dff.env_map_coef) * ENV_TO_REFL
    return 0.0


def is_paint(mt):
    texs = _tex_names(mt)
    name = mt.name.lower()
    if "remap_chrome" in texs or "remap_chrome" in name:
        return False
    return "remap" in texs or (("prim" in name or "sec" in name) and not texs.strip())


CONVERTED = "vsim_converted"    # пометка на материале: какие значения были до конвертации


def convert_material(mt):
    """Выставляет Principled BSDF по данным DragonFF. Возвращает метку для отчёта или None"""
    bsdf = next((n for n in mt.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if bsdf is None:
        return None
    dff = getattr(mt, "dff", None)
    refl = min(reflection_strength(mt) / REFL_FULL, 1.0)
    spec = min((float(dff.specular_level) if dff is not None and dff.export_specular else 0.0) / SPEC_FULL, 1.0)
    vals = {
        "Metallic": refl,
        "Roughness": ROUGH_MATTE + (ROUGH_MIRROR - ROUGH_MATTE) * refl,
        "IOR": 1.45,
        "Specular IOR Level": spec,
        "Coat Weight": 0.0,
    }
    kind = "data"
    texs = _tex_names(mt)
    for key, ov in OVERRIDES.items():
        if key in texs or key in mt.name.lower():
            vals.update(ov)
            kind = key
            break
    else:
        if is_paint(mt):
            vals.update(PAINT)
            vals["Coat Weight"] = min(reflection_strength(mt) / PAINT_COAT_FULL, 1.0)
            kind = "paint"
    vals = {k: v for k, v in vals.items() if k in bsdf.inputs}
    if CONVERTED not in mt:
        mt[CONVERTED] = {k: bsdf.inputs[k].default_value for k in vals}
    for k, v in vals.items():
        bsdf.inputs[k].default_value = v
    return kind


def apply_presets(scene, only_new=False):
    """Конвертирует материалы сцены (кроме стекла и фар), only_new: лишь ещё не конвертированные. Возвращает {тип: число}"""
    used = {}
    for o in scene.objects:
        if o.type == 'MESH':
            for slot in o.material_slots:
                if slot.material is not None and slot.material.node_tree:
                    used[slot.material.name] = slot.material
    counts = {}
    for mt in used.values():
        if only_new and CONVERTED in mt or is_glass(mt) or "vehiclelights" in _tex_names(mt):
            continue
        kind = convert_material(mt)
        if kind:
            counts[kind] = counts.get(kind, 0) + 1
    return counts


def convert_new(scene):
    """Convert materials включён: конвертирует материалы, которые появились после прошлого раза. Возвращает их число"""
    return sum(apply_presets(scene, only_new=True).values()) if scene.vsim_cm.convert_on else 0


def convert_clear():
    """Возвращает материалам значения, которые были до конвертации"""
    for mt in bpy.data.materials:
        if CONVERTED not in mt:
            continue
        bsdf = next((n for n in mt.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None) if mt.node_tree else None
        for k, v in mt[CONVERTED].items():
            if bsdf is not None and k in bsdf.inputs:
                bsdf.inputs[k].default_value = v
        del mt[CONVERTED]


def _on_convert(self, context):
    if self.convert_on:
        apply_presets(context.scene)
    else:
        convert_clear()


# ------------------------------------------------------------------ мир как в игре

WORLD_NAME = "VSIM_GameWorld"
WORLD_DEFAULT_TEX = "euros86speca"


def _env_texture_name(scene):
    """Текстура Environment Map материала кузова (remap) или euros86speca"""
    for o in scene.objects:
        if o.type != 'MESH':
            continue
        for slot in o.material_slots:
            mt = slot.material
            if mt is not None and mt.node_tree and hasattr(mt, "dff") and "remap" in _tex_names(mt) \
                    and mt.dff.export_env_map and mt.dff.env_map_tex:
                return mt.dff.env_map_tex
    return WORLD_DEFAULT_TEX


def world_apply(scene):
    """Включает или выключает мир из карты окружения игры (сферическая карта, проекция Mirror Ball)"""
    cm = scene.vsim_cm
    old = bpy.data.worlds.get(WORLD_NAME)
    if not cm.world_on:
        orig = bpy.data.worlds.get(scene.get("vsim_world_orig", ""))
        if scene.world is not None and scene.world.name == WORLD_NAME:
            scene.world = orig
        if "vsim_world_orig" in scene:
            del scene["vsim_world_orig"]
        if old is not None:
            bpy.data.worlds.remove(old)
        return 'INFO', "Мир возвращён"
    m = main()
    tex = _env_texture_name(scene)
    path = _game_find("vehicle.txd", ("models", "generic"), ("CustomSAA2",))
    if path is None:
        path = m.find_in_game(m.game_dir(), "vehicle.txd", ("generic",))
    if path is None:
        cm.world_on = False
        return 'ERROR', "Не нашёл vehicle.txd в папке игры"
    if tex.lower() not in txd_reader.read_txd_index(path):
        cm.world_on = False
        return 'ERROR', "В vehicle.txd нет текстуры %s" % tex
    img = _load_image(path, tex)
    img.colorspace_settings.name = 'sRGB'
    if old is not None:
        bpy.data.worlds.remove(old)
    if scene.world is not None and scene.world.name != WORLD_NAME:
        scene["vsim_world_orig"] = scene.world.name
    w = bpy.data.worlds.new(WORLD_NAME)
    w.use_nodes = True
    nt = w.node_tree
    nt.nodes.clear()
    env = nt.nodes.new("ShaderNodeTexEnvironment")
    env.image = img
    env.projection = 'MIRROR_BALL'
    env.location = (-300, 0)
    bg = nt.nodes.new("ShaderNodeBackground")
    bg.location = (0, 0)
    out = nt.nodes.new("ShaderNodeOutputWorld")
    out.location = (200, 0)
    nt.links.new(env.outputs["Color"], bg.inputs["Color"])
    nt.links.new(bg.outputs["Background"], out.inputs["Surface"])
    scene.world = w
    return 'INFO', "Мир: карта окружения %s из vehicle.txd" % tex


def _on_world(self, context):
    level, msg = world_apply(context.scene)
    if level == 'ERROR':
        print("[Car Manager]", msg)


class VSIM_CarMgrProps(PropertyGroup):
    convert_on: BoolProperty(name="Convert materials", default=False, update=_on_convert,
                             description="Блики (Metallic, Roughness, Specular, лак) по данным DragonFF: Reflection, Environment Map и Specular. "
                                         "Пока включено, новые машины, детали и диски конвертируются сами. Стекло и фары не трогает")
    world_on: BoolProperty(name="Game world", default=False, update=_on_world,
                           description="Освещение и отражения из карты окружения игры (euros86speca из vehicle.txd, Mirror Ball) вместо мира Blender")
    glass_tint: FloatProperty(name="Glass tint", min=0.0, max=2.0, default=1.0, precision=2, subtype='FACTOR', update=tint.on_glass,
                              description="Множитель альфы всех материалов, у которых она в DFF ниже 0.95, кроме стёкол Toner. "
                                          "1 как в DFF, меньше прозрачнее, больше темнее")
    toner_f: FloatProperty(name="Toner F", min=0.0, max=1.0, default=1.0, precision=2, subtype='FACTOR',
                           update=tint.on_toner("toner_f"), description="Альфа лобового стекла, текстура lob_steklo")
    toner_m: FloatProperty(name="Toner M", min=0.0, max=1.0, default=1.0, precision=2, subtype='FACTOR',
                           update=tint.on_toner("toner_m"), description="Альфа передних боковых стёкол, текстура pered_steklo")
    toner_r: FloatProperty(name="Toner R", min=0.0, max=1.0, default=1.0, precision=2, subtype='FACTOR',
                           update=tint.on_toner("toner_r"), description="Альфа задних стёкол, текстура zad_steklo")
    toners_on: StringProperty(default="")       # какие Toner двигали, остальные показывают альфу из DFF
    primary: FloatVectorProperty(name="Primary", subtype='COLOR', size=3, min=0.0, max=1.0, default=COLOR_DEFAULT,
                                 description="Цвет всех материалов сцены, с маркером основного цвета кузова или с названием на prim",
                                 update=_on_color)
    secondary: FloatVectorProperty(name="Secondary", subtype='COLOR', size=3, min=0.0, max=1.0, default=COLOR_DEFAULT,
                                   description="Цвет всех материалов сцены, с маркером второго цвета кузова или с названием на sec",
                                   update=_on_color)
    search: StringProperty(name="Search", description="Фильтр списков винилов и деталей по названию или ID", default="")
    sort: EnumProperty(name="Sort", default='DFF', items=[
        ('ID', "ID", "По порядку ID"),
        ('DFF', "DFF", "По имени DFF: _t1, _t2, _t10"),
        ('DB', "Name", "По названию из базы, без базы по имени DFF")])
    vinyl_key: StringProperty(default="")
    wheel: IntProperty(default=0)


def _money(v):
    return "{:,}".format(int(v)).replace(",", " ")


def _title(item_id, name, price):
    """Подпись кнопки: ID, название и цена, если она есть в дампе"""
    return "%d  %s" % (item_id, name) if price is None else "%d  %s   %s" % (item_id, name, _money(price))


def _cars_of(item_id, table):
    """ID машин, которым винил (table "links") или деталь (table "compat") присвоены"""
    d = data()
    index = d.get("_cars_" + table)
    if index is None:
        index = d["_cars_" + table] = {}
        for mid, ids in d[table].items():
            for i in ids:
                index.setdefault(i, []).append(int(mid))
    return index.get(item_id, [])


def car_title(mid):
    """Марка и модель машины из дампа или пустая строка"""
    d = data()
    car = d["cars"].get(str(mid))
    if car is None:
        return ""
    brand = d["brands"].get(car["brand"], "")
    return car["n"] if car["n"].lower().startswith(brand.lower()) else "%s %s" % (brand, car["n"])


CLASS_TITLES = {0: "Эксклюзив", 1: "Низкий класс", 2: "Средний класс", 3: "Высокий класс", 4: "Мото",
                5: "Воздушный транспорт", 6: "Водный транспорт", 7: "Служебный", 8: "Грузовики", 9: "Кемперы"}    # class_type


def car_facts(mid):
    """Что о машине известно из дампа: (длинные строки, короткие), [(подпись, значение)]. Пустые и нулевые пропускаются"""
    car = data()["cars"].get(str(mid), {})
    wide = [("Другое имя", car.get("fake")), ("Цена", car.get("p") and _money(car["p"])),
            ("Автосалон", CLASS_TITLES.get(car.get("class")))]
    narrow = [("Год", car.get("year")), ("Мест", car.get("seats")), ("Бак", car.get("tank")), ("Багажник", car.get("trunk"))]
    return tuple([(label, str(value)) for label, value in rows if value] for rows in (wide, narrow))


def _cars_text(mids):
    """Строки подсказки: ID и название машины"""
    return ["Машина: ID %d, %s" % (m, car_title(m) or "нет в дампе vehicle_info") for m in sorted(mids)]


def vinyl_info(key, mid):
    """Подсказка винила"""
    v = find_vinyl(key, mid)
    if v is None:
        return "Винила нет в файлах игры"
    lines = ["Винил %s" % v.name, "Файл: %s" % os.path.basename(v.path)]
    if v.ids:
        lines.append("ID в базе: " + ", ".join(map(str, v.ids)))
        if v.price:
            lines.append("Цена: " + _money(v.price))
    elif data()["pjs"]:
        lines.append("В базе такого винила нет")
    if key.startswith("common/"):
        lines.append("Общий, подходит любой машине")
    elif v.ids:
        lines += _cars_text({m for i in v.ids for m in _cars_of(i, "links")}) or ["В базе не привязан ни к одной машине"]
    return "\n".join(lines)


def part_info(comp_id):
    """Подсказка детали или диска"""
    d = data()
    comp = component(comp_id)
    mod = d["mods"].get(str(comp_id))
    if comp is None:
        return "Детали с ID %d нет в файлах игры" % comp_id
    ptype = comp["t"]
    lines = ["%s: %s" % ("Диск" if ptype == "WHEELS" else dict(TYPE_TITLES).get(ptype, "Деталь"), comp["n"]),
             "ID %s: %d" % ("диска" if ptype == "WHEELS" else "детали", comp_id)]
    lines += _cars_text(_cars_of(comp_id, "compat")) or (
        ["Подходит всем машинам"] if comp_id in d["generic"] else ["Машина не указана"])
    if mod:
        lines.append("Файл: %s.dff%s" % (mod[0], "" if part_files(comp_id)[0] else ", не найден в папке игры"))
    else:
        lines.append("Файл: в veh_mods.ide не указан")
    return "\n".join(lines)


def used_files(scene):
    """[(раздел, [(подпись, путь или None)])] файлов, из которых собрана машина в сцене"""
    from . import carload
    m = main()
    vs, cm = scene.vsim, scene.vsim_cm
    mid = model_id(vs)
    root = m.game_dir()
    models = [("Импорт вручную" if carload.foreign_car(scene) else "Машина", carload.find_dff(vs.car_name))]
    models += [(dict(TYPE_TITLES).get(t, t), part_files(cid)[0]) for t, (cid, _objs) in sorted(_installed(scene).items())]
    if any("vsim_clone" in o and o.name.startswith("VSIM_tune_") for o in scene.objects) and vs.tuning_wheel is not None:
        models.append(("Диски", vs.tuning_wheel.get("vsim_tune_src")))
    names = set()
    for mt in {s.material for o in scene.objects if o.type == 'MESH' for s in o.material_slots if s.material is not None}:
        for node in mt.node_tree.nodes if mt.node_tree else ():
            if node.type == 'TEX_IMAGE' and node.image is not None and game_textures.KEY in node.image:
                names.add(node.image[game_textures.KEY].split("/")[0])
    textures = [("", game_textures._find(root, game_textures.SHARED + game_textures.CAR_TXD, n)) for n in sorted(names)]
    vinyl = find_vinyl(cm.vinyl_key, mid) if cm.vinyl_key else None
    if vinyl is not None:
        textures.append(("Винил", vinyl.path))
    game = carmgr_data.game_files()
    config = [("", m.find_in_game(root, "handling.cfg", ("customsaa2",)))]
    config += [("", game.get(n) or None) for n in ("vehicles.ide", "CARMODS.DAT", "veh_mods.ide")]
    base = [("", p) for p in sorted(set(data()["sources"].values()))]
    return [(title, rows) for title, rows in (("DFF", models), ("TXD", textures), ("Настройки игры", config), ("База", base)) if rows]


class VSIM_OT_show_file(Operator):
    bl_idname = "vsim.show_file"
    bl_label = "Show in folder"
    bl_description = "Открыть папку, в которой лежит файл"

    path: StringProperty(options={'SKIP_SAVE'})

    @classmethod
    def description(cls, context, properties):
        return "Показать в папке:\n" + properties.path

    def execute(self, context):
        path = os.path.normpath(self.path)
        if not os.path.isfile(path):
            self.report({'ERROR'}, "Файла уже нет: %s" % path)
            return {'CANCELLED'}
        if os.name == "nt":
            subprocess.Popen('explorer /select,"%s"' % path)        # проводник сам выделит файл
        else:
            bpy.ops.wm.path_open(filepath=os.path.dirname(path))
        return {'FINISHED'}


def _match(text, row_name, row_id):
    t = text.strip().lower()
    return not t or t in row_name.lower() or t == str(row_id)


def _vinyl_filter(text, vinyls):
    return [v for v in vinyls if _match(text, v.name, "") or text.strip() in map(str, v.ids)]


class VSIM_OT_cm_presets(Operator):
    bl_idname = "vsim.cm_presets"
    bl_label = "Refresh materials"
    bl_description = "Заново подставить текстуры и конвертировать материалы машины, деталей и дисков. Включает Convert materials"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        scene = context.scene
        if game_textures.enabled():
            game_textures.fill()
        transparency.apply()
        colors.apply(scene)
        if not scene.vsim_cm.convert_on:
            scene.vsim_cm.convert_on = True
        counts = apply_presets(scene)
        self.report({'INFO'}, "Материалы: " + ", ".join("%s %d" % kv for kv in sorted(counts.items())))
        return {'FINISHED'}


class VSIM_OT_cm_vinyl(Operator):
    bl_idname = "vsim.cm_vinyl"
    bl_label = "Apply vinyl"
    bl_description = "Заменить текстуру remap кузова на винил из файлов игры, родная текстура запоминается"
    bl_options = {'REGISTER', 'UNDO'}

    key: StringProperty()

    @classmethod
    def description(cls, context, properties):
        info = vinyl_info(properties.key, model_id(context.scene.vsim))
        return info + "\nНажми, чтобы снять" if properties.key == context.scene.vsim_cm.vinyl_key else info

    def execute(self, context):
        if self.key == context.scene.vsim_cm.vinyl_key:     # второе нажатие снимает
            vinyl_clear(context.scene)
            return {'FINISHED'}
        level, msg = vinyl_apply(context.scene, self.key)
        self.report({level}, msg)
        return {'CANCELLED'} if level == 'ERROR' else {'FINISHED'}


class VSIM_OT_cm_vinyl_clear(Operator):
    bl_idname = "vsim.cm_vinyl_clear"
    bl_label = "Remove vinyl"
    bl_description = "Вернуть родную текстуру кузова"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        vinyl_clear(context.scene)
        return {'FINISHED'}


class VSIM_OT_cm_part(Operator):
    bl_idname = "vsim.cm_part"
    bl_label = "Install part"
    bl_description = "Поставить деталь тюнинга из файлов игры на машину"
    bl_options = {'REGISTER', 'UNDO'}

    comp: IntProperty()

    @classmethod
    def description(cls, context, properties):
        info = part_info(properties.comp)
        return info + "\nНажми, чтобы снять" if is_installed(context.scene, properties.comp) else info

    def execute(self, context):
        if is_installed(context.scene, self.comp):      # второе нажатие снимает
            part_remove(context.scene, component(self.comp)["t"])
            return {'FINISHED'}
        level, msg = part_install(context.scene, self.comp)
        self.report({level}, msg)
        return {'CANCELLED'} if level == 'ERROR' else {'FINISHED'}


class VSIM_OT_cm_part_remove(Operator):
    bl_idname = "vsim.cm_part_remove"
    bl_label = "Remove part"
    bl_description = "Убрать деталь этого типа и вернуть родную"
    bl_options = {'REGISTER', 'UNDO'}

    ptype: StringProperty()

    def execute(self, context):
        if self.ptype == "ALL":
            parts_clear(context.scene)
        else:
            part_remove(context.scene, self.ptype)
        return {'FINISHED'}


class VSIM_PT_cm_main(Panel):
    bl_label = "Car Manager"
    bl_idname = "VSIM_PT_cm_main"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CAT

    def draw(self, context):
        lay = self.layout
        m = main()
        vs, cm = context.scene.vsim, context.scene.vsim_cm
        row = lay.row(align=True)
        row.label(text="ID or DFF name")
        row.operator("vsim.vs_open_prefs", text="", icon='PREFERENCES')
        col = lay.column(align=True)
        col.prop(vs, "clear_cache")
        col.prop(vs, "car_query", text="")
        row = col.row(align=True)
        row.operator("vsim.car_import", icon='IMPORT')
        row.operator("vsim.vs_load", icon='FILE_REFRESH').detect = True
        col.operator("vsim.delete_badges", icon='TRASH')
        col.prop(vs, "hide_plate", toggle=True, icon='HIDE_ON' if vs.hide_plate else 'HIDE_OFF')
        if not os.path.isdir(m.game_dir()):
            lay.label(text="Укажи папку игры", icon='ERROR')
        mid = model_id(vs)
        if not vs.car_name:
            return
        box = lay.box()
        box.label(text=car_title(mid) or vs.car_name, icon='AUTO')
        if not mid:
            col = box.column(align=True)
            col.label(text="Нет в vehicles.ide", icon='ERROR')
            col.label(text="Колёса как в модели")
        wide, narrow = car_facts(mid)
        col = box.column(align=True)
        for label, value in wide:
            col.label(text="%s: %s" % (label, value))
        grid = col.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
        for label, value in [("ID", str(mid) if mid else "нет"), ("DFF", vs.car_name)] + narrow:
            grid.label(text="%s: %s" % (label, value))
        lost = game_textures.missing
        if lost:
            col = lay.box().column(align=True)
            col.label(text="Нет текстур: %d" % len(lost), icon='ERROR')
            for name in lost[:10]:
                col.label(text=name)
            if len(lost) > 10:
                col.label(text="Весь список в консоли")
        col = lay.column(align=True)
        m.draw_stock(col.row(align=True), cm, "primary")
        m.draw_stock(col.row(align=True), cm, "secondary")
        lay.prop(cm, "convert_on", toggle=True, icon='MATERIAL')
        lay.prop(cm, "world_on", toggle=True, icon='WORLD')
        col = lay.column(align=True)
        m.draw_stock(col.row(align=True), cm, "glass_tint")
        found = tint.originals()
        for prop, _title, _texture, _what in tint.TONERS:
            sub = col.row(align=True)
            sub.enabled = prop in found
            m.draw_stock(sub, cm, prop)
        col.operator("vsim.tint_reset", icon='LOOP_BACK')
        col = lay.column(align=True)
        for text, op, ptype, on in (("Снять винил", "vsim.cm_vinyl_clear", None, cm.vinyl_key),
                                    ("Снять диски", "vsim.cm_part_remove", "WHEELS", cm.wheel),
                                    ("Снять тюнинг", "vsim.cm_part_remove", "ALL", _installed(context.scene))):
            sub = col.row(align=True)
            sub.enabled = bool(on)
            button = sub.operator(op, text=text, icon='X')
            if ptype:
                button.ptype = ptype
        lay.prop(cm, "search", icon='VIEWZOOM')


class _CarPanel:
    """Общее у списков: вкладка и то, что без машины они не нужны"""
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CAT

    @classmethod
    def poll(cls, context):
        return bool(context.scene.vsim.car_name)


class VSIM_PT_cm_files(_CarPanel, Panel):
    bl_label = "Files"
    bl_idname = "VSIM_PT_cm_files"
    bl_order = 7
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        for title, rows in used_files(context.scene):
            col = self.layout.box().column(align=True)
            col.label(text=title)
            for label, path in rows:
                row = col.row(align=True)
                if label:
                    row.label(text=label)
                row.label(text=os.path.basename(path) if path else "нет файла", icon='NONE' if path else 'ERROR')
                if path:
                    row.operator("vsim.show_file", text="", icon='FILE_FOLDER').path = path
        missing = carmgr_data.missing_tables(data())
        if missing:
            self.layout.label(text="Нет дампов: " + ", ".join(missing), icon='INFO')


def _vinyl_buttons(lay, rows, cm, text):
    for v in rows:
        on = cm.vinyl_key == v.key
        lay.operator("vsim.cm_vinyl", text=text(v), icon='X' if on else 'NONE', depress=on).key = v.key
    if not rows:
        lay.label(text="нет")


def _vinyl_folder_missing(lay):
    if vinyl_folder() is not None:
        return False
    col = lay.column(align=True)
    col.label(text="Нет папки игры:", icon='ERROR')
    col.label(text=os.path.join(*COMMON[:-1]))
    return True


class VSIM_PT_livery_own(_CarPanel, Panel):
    bl_label = "Livery Individual"
    bl_idname = "VSIM_PT_livery_own"
    bl_order = 1

    @classmethod
    def poll(cls, context):
        return bool(model_id(context.scene.vsim))

    def draw(self, context):
        lay = self.layout
        cm = context.scene.vsim_cm
        mid = model_id(context.scene.vsim)
        if _vinyl_folder_missing(lay):
            return
        own = car_vinyls(mid)[0]
        lay.label(text="%d.txd (%d)" % (mid, len(own)), icon='TEXTURE')
        _vinyl_buttons(lay.column(align=True), _vinyl_filter(cm.search, own), cm,
                       lambda v: "%s   %s" % (v.name, _money(v.price)) if v.price else v.name)
        lost = lost_vinyls(mid, own)
        if lost:
            col = lay.column(align=True)
            col.label(text="Есть в базе, нет в TXD:", icon='ERROR')
            for name in lost:
                col.label(text=name)


class VSIM_PT_livery_common(_CarPanel, Panel):
    bl_label = "Livery Common"
    bl_idname = "VSIM_PT_livery_common"
    bl_order = 2
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        lay = self.layout
        cm = context.scene.vsim_cm
        mid = model_id(context.scene.vsim)
        if _vinyl_folder_missing(lay):
            return
        if data()["cars"].get(str(mid), {}).get("nopj"):
            lay.label(text="В базе запрещены", icon='INFO')
        _vinyl_buttons(lay.grid_flow(row_major=True, columns=2, even_columns=True, align=True),
                       _vinyl_filter(cm.search, car_vinyls(mid)[1]), cm, lambda v: v.name)


def _part_buttons(lay, rows, cur):
    col = lay.column(align=True)
    for cid, name, price in rows:
        ok = part_files(cid)[0] is not None
        row = col.row(align=True)
        row.enabled = ok
        row.operator("vsim.cm_part", text=_title(cid, name, price), icon='X' if cur == cid else ('NONE' if ok else 'ERROR'),
                     depress=cur == cid).comp = cid


def _part_rows(context, types):
    """[(тип, заголовок, строки)] деталей с учётом поиска и сортировки"""
    cm = context.scene.vsim_cm
    parts = car_parts(context.scene.vsim.car_name, cm.sort)
    out = [(t, title, [r for r in parts.get(t, ()) if _match(cm.search, r[1], r[0])]) for t, title in TYPE_TITLES if t in types]
    return [row for row in out if row[2]]


class VSIM_PT_cm_parts(_CarPanel, Panel):
    bl_label = "Tuning"
    bl_idname = "VSIM_PT_cm_parts"
    bl_order = 3

    def draw(self, context):
        lay = self.layout
        problems = parts_problems(context.scene.vsim.car_name)
        if problems:
            col = lay.box().column(align=True)
            for title, names in problems:
                col.label(text=title, icon='ERROR')
                for name in names:
                    col.label(text=name)
        lay.operator("vsim.cm_presets", icon='FILE_REFRESH')
        lay.row(align=True).prop(context.scene.vsim_cm, "sort", expand=True)
        inst = _installed(context.scene)
        for t, title, rows in _part_rows(context, {t for t, _title in TYPE_TITLES} - {"WHEELS"}):
            box = lay.box()
            head = box.row()
            head.label(text="%s (%d)" % (title, len(rows)))
            if t in inst:
                head.operator("vsim.cm_part_remove", text="", icon='X').ptype = t
            _part_buttons(box, rows, inst[t][0] if t in inst else 0)


class VSIM_PT_rims(_CarPanel, Panel):
    bl_label = "Rims"
    bl_idname = "VSIM_PT_rims"
    bl_order = 4
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        lay = self.layout
        cm = context.scene.vsim_cm
        lay.operator("vsim.cm_presets", icon='FILE_REFRESH')
        lay.row(align=True).prop(cm, "sort", expand=True)
        for _t, _title, rows in _part_rows(context, {"WHEELS"}):
            _part_buttons(lay, rows, cm.wheel)


classes = (
    VSIM_CarMgrProps,
    tint.VSIM_OT_tint_reset,
    VSIM_OT_show_file,
    VSIM_OT_cm_presets,
    VSIM_OT_cm_vinyl,
    VSIM_OT_cm_vinyl_clear,
    VSIM_OT_cm_part,
    VSIM_OT_cm_part_remove,
    VSIM_PT_cm_main,
    VSIM_PT_livery_own,
    VSIM_PT_livery_common,
    VSIM_PT_cm_parts,
    VSIM_PT_rims,
    VSIM_PT_cm_files,
)


def register():
    for c in classes:
        bpy.utils.register_class(c)
    bpy.types.Scene.vsim_cm = bpy.props.PointerProperty(type=VSIM_CarMgrProps)


def unregister():
    del bpy.types.Scene.vsim_cm
    for c in reversed(classes):
        bpy.utils.unregister_class(c)
