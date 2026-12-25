"""Car Manager: винилы и тюнинг-детали машины из файлов игры. Отдельная вкладка Car Manager"""
import collections
import importlib
import math
import os
import re

import bpy
from bpy.props import BoolProperty, EnumProperty, FloatProperty, FloatVectorProperty, IntProperty, StringProperty
from bpy.types import Operator, Panel, PropertyGroup
from mathutils import Matrix

from . import carmgr_data, colors, game_textures, transparency, txd_reader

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
    m.hl_apply(scene)
    colors.apply(scene)
    if scene.vsim_cm.tint_on:
        tint_apply(scene)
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
    for t in list(_installed(scene)):
        part_remove(scene, t)
    if scene.vsim_cm.wheel:
        part_remove(scene, "WHEELS")


def _name_key(name):
    """Числа в названии сравниваются как числа: 2 раньше 10"""
    return [int(x) if x.isdecimal() else x for x in re.split(r"([0-9]+)", name.lower())]


def _order(comp):
    """Порядок деталей: _t1, _t2, _t10 по имени DFF. У дисков в имени DFF другой номер, поэтому они идут по названию"""
    return _name_key(comp["n"] if comp["t"] == "WHEELS" else comp["dff"])


def car_parts(dff_name):
    """{тип: [(comp_id, имя, цена)]} деталей машины: строка CARMODS.DAT и все диски"""
    d = data()
    ids = set(d["generic"])
    for stem in d["carmods"].get(dff_name.lower(), ()):
        ids.update(_by_dff().get(stem.lower(), ()))
    out = {}
    for cid in ids:
        c = component(cid)
        if c is not None:
            out.setdefault(c["t"], []).append((_order(c), cid, c["n"], c["p"]))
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
    for k, v in vals.items():
        if k in bsdf.inputs:
            bsdf.inputs[k].default_value = v
    return kind


def apply_presets(scene):
    """Конвертирует материалы сцены (кроме стекла и фар). Возвращает {тип: число}"""
    used = {}
    for o in scene.objects:
        if o.type == 'MESH':
            for slot in o.material_slots:
                if slot.material is not None and slot.material.node_tree:
                    used[slot.material.name] = slot.material
    counts = {}
    for mt in used.values():
        if is_glass(mt) or "vehiclelights" in _tex_names(mt):
            continue
        kind = convert_material(mt)
        if kind:
            counts[kind] = counts.get(kind, 0) + 1
    return counts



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


TINT_NODE = "VSIM_TINT"


def _glass_materials(scene):
    out, seen = [], set()
    for o in scene.objects:
        if o.type != 'MESH':
            continue
        for slot in o.material_slots:
            mt = slot.material
            if mt is not None and mt.node_tree and mt.name not in seen:
                seen.add(mt.name)
                if is_glass(mt):
                    out.append(mt)
    return out


def tint_clear(scene):
    """Вернуть родную прозрачность стекла"""
    for mt in _glass_materials(scene):
        nt = mt.node_tree
        bsdf = next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
        node = nt.nodes.get(TINT_NODE)
        if node is not None:
            orig = nt.nodes.get(mt.get("vsim_tint_src", ""))
            if bsdf is not None and orig is not None:
                nt.links.new(orig.outputs[0], bsdf.inputs["Alpha"])
            nt.nodes.remove(node)
            if "vsim_tint_src" in mt:
                del mt["vsim_tint_src"]
        if bsdf is not None and "vsim_tint_orig" in mt:
            bsdf.inputs["Alpha"].default_value = mt["vsim_tint_orig"]
            del mt["vsim_tint_orig"]
        if "vsim_tint_blend" in mt:
            mt.blend_method = mt["vsim_tint_blend"]
            del mt["vsim_tint_blend"]


def tint_apply(scene):
    """Прозрачность стекла = ползунок. Слой не трогает исходные узлы DragonFF"""
    cm = scene.vsim_cm
    if not cm.tint_on:
        tint_clear(scene)
        return 0
    n = 0
    for mt in _glass_materials(scene):
        nt = mt.node_tree
        bsdf = next((x for x in nt.nodes if x.type == 'BSDF_PRINCIPLED'), None)
        if bsdf is None:
            continue
        alpha_in = bsdf.inputs["Alpha"]
        node = nt.nodes.get(TINT_NODE)
        if alpha_in.is_linked:
            if node is None:
                src = alpha_in.links[0].from_node
                mt["vsim_tint_src"] = src.name
                # альфа текстуры (первый вход узла Alpha * BaseAlpha) умножается на ползунок, константу DragonFF обходим
                tex_alpha = None
                if src.type == 'MATH' and src.inputs[0].is_linked:
                    tex_alpha = src.inputs[0].links[0].from_socket
                node = nt.nodes.new("ShaderNodeMath")
                node.name = node.label = TINT_NODE
                node.operation = 'MULTIPLY'
                node.location = (bsdf.location.x - 220, bsdf.location.y - 520)
                if tex_alpha is not None:
                    nt.links.new(tex_alpha, node.inputs[0])
                else:
                    node.inputs[0].default_value = 1.0
                    # источник без текстуры: связь остаётся прежней, только множим результат
                    nt.links.new(alpha_in.links[0].from_socket, node.inputs[0])
                nt.links.new(node.outputs[0], alpha_in)
            node.inputs[1].default_value = cm.tint_alpha
        else:
            if "vsim_tint_orig" not in mt:
                mt["vsim_tint_orig"] = alpha_in.default_value
            alpha_in.default_value = cm.tint_alpha
        if "vsim_tint_blend" not in mt:
            mt["vsim_tint_blend"] = mt.blend_method
        mt.blend_method = 'BLEND' if cm.tint_alpha < 0.999 else mt.blend_method
        n += 1
    return n


def _on_tint(self, context):
    tint_apply(context.scene)


class VSIM_CarMgrProps(PropertyGroup):
    world_on: BoolProperty(name="Game world", default=False, update=_on_world,
                           description="Освещение и отражения из карты окружения игры (euros86speca из vehicle.txd, Mirror Ball) вместо мира Blender")
    tint_on: BoolProperty(name="Glass tint", default=False, update=_on_tint,
                          description="Своя прозрачность стекла вместо родной из DFF. Выключение возвращает родную")
    tint_alpha: FloatProperty(name="Opacity", min=0.0, max=1.0, default=0.7, precision=2, subtype='FACTOR', update=_on_tint,
                              description="Непрозрачность стекла: 0 прозрачное, 1 глухое")
    primary: FloatVectorProperty(name="Primary", subtype='COLOR', size=3, min=0.0, max=1.0, default=COLOR_DEFAULT,
                                 description="Цвет всех материалов сцены, с маркером основного цвета кузова или с названием на prim",
                                 update=_on_color)
    secondary: FloatVectorProperty(name="Secondary", subtype='COLOR', size=3, min=0.0, max=1.0, default=COLOR_DEFAULT,
                                   description="Цвет всех материалов сцены, с маркером второго цвета кузова или с названием на sec",
                                   update=_on_color)
    search: StringProperty(name="Search", description="Фильтр списков винилов и деталей по названию или ID", default="")
    sort: EnumProperty(name="Sort", default='NAME', items=[
        ('ID', "ID", "Детали по порядку ID"),
        ('NAME', "Name", "Детали по номеру в имени DFF: _t1, _t2, _t10. Диски по названию")])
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


def car_facts(mid):
    """Что о машине известно из дампа: (длинные строки, короткие), [(подпись, значение)]. Пустые и нулевые пропускаются"""
    car = data()["cars"].get(str(mid), {})
    wide = [("Другое имя", car.get("fake")), ("Цена", car.get("p") and _money(car["p"])),
            ("Аренда", car.get("rent") and _money(car["rent"]))]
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


def _match(text, row_name, row_id):
    t = text.strip().lower()
    return not t or t in row_name.lower() or t == str(row_id)


def _vinyl_filter(text, vinyls):
    return [v for v in vinyls if _match(text, v.name, "") or text.strip() in map(str, v.ids)]


class VSIM_OT_cm_presets(Operator):
    bl_idname = "vsim.cm_presets"
    bl_label = "Convert materials"
    bl_description = "Выставить блики (Metallic, Roughness, Specular, лак) всех материалов сцены по данным DragonFF: Reflection, Environment Map и Specular. Стекло и фары не трогает"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        counts = apply_presets(context.scene)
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
        return vinyl_info(properties.key, model_id(context.scene.vsim))

    def execute(self, context):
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
        return part_info(properties.comp)

    def execute(self, context):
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
        col.prop(vs, "car_query", text="")
        row = col.row(align=True)
        row.operator("vsim.car_import", icon='IMPORT')
        row.operator("vsim.vs_load", icon='FILE_REFRESH').detect = True
        if not os.path.isdir(m.game_dir()):
            lay.label(text="Укажи папку игры", icon='ERROR')
        mid = model_id(vs)
        if not mid:
            return
        box = lay.box()
        box.label(text=car_title(mid) or vs.car_name, icon='AUTO')
        wide, narrow = car_facts(mid)
        col = box.column(align=True)
        for label, value in wide:
            col.label(text="%s: %s" % (label, value))
        grid = col.grid_flow(row_major=True, columns=2, even_columns=True, align=True)
        for label, value in [("ID", str(mid)), ("DFF", vs.car_name)] + narrow:
            grid.label(text="%s: %s" % (label, value))
        lost = game_textures.missing
        if lost:
            col = lay.box().column(align=True)
            col.label(text="Нет текстур: %d" % len(lost), icon='ERROR')
            for name in lost[:10]:
                col.label(text=name)
            if len(lost) > 10:
                col.label(text="Весь список в консоли")
        row = lay.row(align=True)
        row.prop(cm, "primary")
        row.prop(cm, "secondary")
        row = lay.row(align=True)
        row.prop(cm, "tint_on", text="Glass tint", toggle=True)
        sub = row.row(align=True)
        sub.enabled = cm.tint_on
        sub.prop(cm, "tint_alpha", text="Opacity")
        lay.operator("vsim.cm_presets", icon='MATERIAL')
        lay.prop(cm, "world_on", toggle=True, icon='WORLD')
        lay.prop(cm, "search", icon='VIEWZOOM')
        row = lay.row()
        row.operator("vsim.cm_part_remove", text="Тюнинг", icon='X').ptype = "ALL"
        row.operator("vsim.cm_vinyl_clear", text="Винил", icon='X')


class VSIM_PT_cm_files(Panel):
    bl_label = "Files"
    bl_idname = "VSIM_PT_cm_files"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CAT
    bl_order = 5
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return bool(model_id(context.scene.vsim))

    def draw(self, context):
        lay = self.layout
        vs = context.scene.vsim
        mid = model_id(vs)
        if not mid:
            return
        name = vs.car_name
        rows = [
            ("DFF", _game_find(name + ".dff", ("models", "img", "cars"), ("models", "img", "cars2"))),
            ("TXD", _game_find(name + ".txd", ("models", "img", "cars_t"), ("models", "img", "cars"))),
        ]
        own, common = car_vinyls(mid)
        rows.append(("TXD винилов", _game_find("%d.txd" % mid, INDIVIDUAL)))
        n_parts = sum(len(v) for t, v in car_parts(vs.car_name).items() if t != "WHEELS")
        col = lay.column(align=True)
        for label, path in rows:
            r = col.row()
            r.label(text=label, icon='CHECKMARK' if path else 'ERROR')
            r.label(text=os.path.basename(path) if path else "нет файла")
        missing = carmgr_data.missing_tables(data())
        if missing:
            col.label(text="Нет дампов: " + ", ".join(missing), icon='INFO')
        lay.label(text="Деталей для машины: %d, общих винилов: %d" % (n_parts, len(common)))


class VSIM_PT_cm_vinyl(Panel):
    bl_label = "Vinyls"
    bl_idname = "VSIM_PT_cm_vinyl"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CAT
    bl_order = 2

    @classmethod
    def poll(cls, context):
        return bool(model_id(context.scene.vsim))

    def _buttons(self, lay, rows, cm, text):
        for v in rows:
            on = cm.vinyl_key == v.key
            op = lay.operator("vsim.cm_vinyl", text=text(v), icon='CHECKMARK' if on else 'NONE', depress=on)
            op.key = v.key
        if not rows:
            lay.label(text="нет")

    def draw(self, context):
        lay = self.layout
        cm = context.scene.vsim_cm
        mid = model_id(context.scene.vsim)
        if vinyl_folder() is None:
            col = lay.column(align=True)
            col.label(text="Нет папки игры:", icon='ERROR')
            col.label(text=os.path.join(*COMMON[:-1]))
            return
        own, common = car_vinyls(mid)
        box = lay.box()
        box.label(text="%d.txd (%d)" % (mid, len(own)), icon='TEXTURE')
        self._buttons(box.column(align=True), _vinyl_filter(cm.search, own), cm,
                      lambda v: "%s   %s" % (v.name, _money(v.price)) if v.price else v.name)
        lost = lost_vinyls(mid, own)
        if lost:
            col = box.column(align=True)
            col.label(text="Есть в базе, нет в TXD:", icon='ERROR')
            for name in lost:
                col.label(text=name)
        box = lay.box()
        box.label(text="Общие (%d)" % len(common), icon='TEXTURE')
        if data()["cars"].get(str(mid), {}).get("nopj"):
            box.label(text="В базе запрещены", icon='INFO')
        self._buttons(box.grid_flow(row_major=True, columns=2, even_columns=True, align=True),
                      _vinyl_filter(cm.search, common), cm, lambda v: v.name)


class VSIM_PT_cm_parts(Panel):
    bl_label = "Tuning parts"
    bl_idname = "VSIM_PT_cm_parts"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CAT
    bl_order = 3

    @classmethod
    def poll(cls, context):
        return bool(model_id(context.scene.vsim))

    def draw(self, context):
        lay = self.layout
        cm = context.scene.vsim_cm
        problems = parts_problems(context.scene.vsim.car_name)
        if problems:
            col = lay.box().column(align=True)
            for title, names in problems:
                col.label(text=title, icon='ERROR')
                for name in names:
                    col.label(text=name)
        parts = car_parts(context.scene.vsim.car_name)
        inst = _installed(context.scene)
        row = lay.row(align=True)
        row.label(text="Sort by")
        row.prop(cm, "sort", expand=True)
        for t, title in TYPE_TITLES:
            rows = [r for r in parts.get(t, []) if _match(cm.search, r[1], r[0])]
            if not rows:
                continue
            if cm.sort == 'ID':
                rows.sort(key=lambda r: r[0])
            box = lay.box()
            cur = cm.wheel if t == "WHEELS" else (inst[t][0] if t in inst else 0)
            head = box.row()
            head.label(text="%s (%d)" % (title, len(rows)))
            if cur:
                head.operator("vsim.cm_part_remove", text="", icon='X').ptype = t
            col = box.column(align=True)
            for cid, cname, price in rows:
                ok = part_files(cid)[0] is not None
                r = col.row(align=True)
                r.enabled = ok
                op = r.operator("vsim.cm_part", text=_title(cid, cname, price),
                                icon='CHECKMARK' if cur == cid else ('NONE' if ok else 'ERROR'),
                                depress=(cur == cid))
                op.comp = cid


classes = (
    VSIM_CarMgrProps,
    VSIM_OT_cm_presets,
    VSIM_OT_cm_vinyl,
    VSIM_OT_cm_vinyl_clear,
    VSIM_OT_cm_part,
    VSIM_OT_cm_part_remove,
    VSIM_PT_cm_main,
    VSIM_PT_cm_vinyl,
    VSIM_PT_cm_parts,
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
