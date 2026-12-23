"""Car Manager: винилы и тюнинг-детали машины из файлов игры. Отдельная вкладка Car Manager"""
import importlib
import json
import math
import os
import re

import bpy
from bpy.props import BoolProperty, FloatProperty, FloatVectorProperty, IntProperty, StringProperty
from bpy.types import Operator, Panel, PropertyGroup
from mathutils import Matrix

from . import txd_reader

_DATA = {}
DATA_FILES = tuple(os.path.join(os.path.dirname(__file__), f) for f in (
    "carmgr_data.json",       # своя база с ценами: если лежит рядом, берётся она. В репозиторий и обновления не входит
    "carmgr_base.json"))      # база из аддона, без цен
DATA_KEYS = ("cars", "pjs", "links", "comps", "generic", "compat", "mods", "carmods")
CAT = "Car Manager"

# тип детали -> какие родные узлы кузова она заменяет (по началу имени объекта)
TYPE_HIDES = {
    "FRONT_BUMPER": ("bump_front_ok", "bump_front_dam"),
    "REAR_BUMPER": ("bump_rear_ok", "bump_rear_dam"),
}
TYPE_TITLES = (
    ("FRONT_BUMPER", "Передний бампер"), ("REAR_BUMPER", "Задний бампер"), ("SPOILER", "Спойлер"),
    ("EXHAUST", "Обвес exh (юбки, кузов, выхлоп)"), ("ROOF", "Крыша"), ("HOOD", "Капот"), ("SIDESKIRT", "Пороги"),
    ("WHEELS", "Диски"),
)


def main():
    return importlib.import_module(__package__)


def _data_file():
    return next((f for f in DATA_FILES if os.path.isfile(f)), None)


def has_data():
    """Без базы списки винилов и деталей скрыты"""
    return _data_file() is not None


def data():
    path = _data_file()
    if path is None:
        return {k: {} for k in DATA_KEYS}
    if not _DATA:
        with open(path, "r", encoding="utf-8") as f:
            raw = json.load(f)
        for c in raw["cars"].values():
            c["n"] = (c.get("n") or "").strip()
        for p in raw["pjs"].values():
            p["n"] = (p.get("n") or "").strip()
        _DATA.update(raw)
    return _DATA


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


def pj_file(pj_id, mid):
    """Путь к TXD винила и имя текстуры в нём, либо (None, имя)"""
    p = data()["pjs"].get(str(pj_id))
    if p is None:
        return None, ""
    if p["t"] == 1:
        path = _game_find("%d.txd" % mid, ("models", "paintjobs", "individual"))
    else:
        path = _game_find(p["n"] + ".txd", ("models", "paintjobs", "common"))
    return path, p["n"]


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
    scene.vsim_cm.vinyl = 0
    return n


def vinyl_apply(scene, pj_id):
    cm = scene.vsim_cm
    mid = model_id(scene.vsim)
    path, tname = pj_file(pj_id, mid)
    if path is None:
        return 'ERROR', "Нет файла винила для %s" % tname
    nodes = _remap_nodes(scene)
    if not nodes:
        return 'ERROR', "В машине нет материала с текстурой remap (кузов)"
    img = _load_image(path, tname)
    if img is None:
        return 'ERROR', "В %s нет текстуры" % os.path.basename(path)
    for node in nodes:
        if "vsim_pj_orig" not in node:
            node["vsim_pj_orig"] = node.image.name if node.image else ""
        node.image = img
    cm.vinyl = int(pj_id)
    return 'INFO', "Винил %s установлен" % tname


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


def part_install(scene, comp_id):
    comps = data()["comps"].get(str(comp_id))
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
    m.hl_apply(scene)
    apply_colors(scene)
    if scene.vsim_cm.tint_on:
        tint_apply(scene)
    if scene.vsim_cm.vinyl:
        vinyl_apply(scene, scene.vsim_cm.vinyl)     # материалы remap новой детали тоже получают винил
    # части лежат в координатах машины: цепляем верхние объекты к корню без смещения
    for o in new:
        o["vsim_part"] = int(comp_id)
        o["vsim_part_type"] = ptype
        if o.parent is None or o.parent not in new:
            o.parent = root
            o.matrix_parent_inverse = Matrix.Identity(4)
    prefixes = TYPE_HIDES.get(ptype, ())
    hidden = 0
    if prefixes:
        for o in _walk(root):
            if "vsim_part" in o or o.type != 'MESH':
                continue
            if any(m._base(o.name).lower().startswith(p) for p in prefixes) and _in_view_layer(o) and not o.hide_get():
                o["vsim_part_hidden"] = ptype
                o.hide_set(True)
                hidden += 1
    return 'INFO', "Деталь %s установлена%s%s" % (comps["n"], ", родных узлов скрыто: %d" % hidden if hidden else "",
                                              ", материалов заменено на уже имеющиеся: %d" % swapped if swapped else "")


def parts_clear(scene):
    for t in list(_installed(scene)):
        part_remove(scene, t)
    if scene.vsim_cm.wheel:
        part_remove(scene, "WHEELS")


PREFIX_TYPES = {"fbmp": "FRONT_BUMPER", "rbmp": "REAR_BUMPER", "spl": "SPOILER", "exh": "EXHAUST", "rf": "ROOF",
                "bnt": "HOOD", "wg": "SIDESKIRT", "wheel": "WHEELS"}


def car_parts(mid, dff_name=""):
    """{тип: [(comp_id, имя, цена)]} деталей, подходящих машине: связи из БД, общие и список машины из CARMODS.DAT"""
    d = data()
    ids = set(d["compat"].get(str(mid), [])) | set(d["generic"])
    by_dff = d.get("_by_dff")
    if by_dff is None:
        by_dff = d["_by_dff"] = {}
        for cid, mod in d["mods"].items():
            by_dff.setdefault(mod[0].lower(), []).append(int(cid))
    for stem in d["carmods"].get((dff_name or "").lower(), []):
        ids.update(by_dff.get(stem.lower(), []))
    out = {}
    for cid in ids:
        c = d["comps"].get(str(cid))
        if c is None:
            mod = d["mods"].get(str(cid))
            if not mod or mod[0].split("_")[0] not in PREFIX_TYPES:
                continue
            c = {"n": mod[0], "t": PREFIX_TYPES[mod[0].split("_")[0]]}
        out.setdefault(c["t"], []).append((cid, c["n"], c.get("p")))
    for v in out.values():
        v.sort(key=lambda r: (r[1], r[0]))
    return out


def car_vinyls(mid):
    """(индивидуальные, общие): списки (pj_id, имя, цена)"""
    d = data()
    own = [(p, d["pjs"][str(p)]["n"], d["pjs"][str(p)].get("p")) for p in d["links"].get(str(mid), []) if str(p) in d["pjs"]]
    car = d["cars"].get(str(mid), {})
    common = []
    if not car.get("nopj"):
        common = [(int(k), v["n"], v.get("p")) for k, v in d["pjs"].items() if v["t"] == 0 and v["n"] != "none"]
        common.sort(key=lambda r: (len(r[1]), r[1]))
    return own, common


# ------------------------------------------------------------------ интерфейс

# цвет красит материалы, у которых в названии есть prim (primary) или sec (secondary)
COLOR_WORDS = {"primary": "prim", "secondary": "sec"}
COLOR_DEFAULT = {"primary": (0.0452, 1.0, 0.0), "secondary": (1.0, 0.0452, 0.0)}


def apply_colors(scene):
    """Красит все материалы сцены, у которых в названии prim или sec. Возвращает число материалов"""
    cm = scene.vsim_cm
    n = 0
    for mt in bpy.data.materials:
        if not mt.node_tree:
            continue
        for key, word in COLOR_WORDS.items():
            if word not in mt.name.lower():
                continue
            col = tuple(getattr(cm, key)) + (1.0,)
            mt.diffuse_color = col
            node = mt.node_tree.nodes.get("DragonFF_BaseColorConst")
            if node is not None:
                node.outputs[0].default_value = col
            n += 1
    return n


def _on_color(self, context):
    apply_colors(context.scene)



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
    primary: FloatVectorProperty(name="Primary", subtype='COLOR', size=3, min=0.0, max=1.0, default=COLOR_DEFAULT["primary"],
                                 description="Цвет всех материалов сцены, в названии которых есть prim (primary)",
                                 update=_on_color)
    secondary: FloatVectorProperty(name="Secondary", subtype='COLOR', size=3, min=0.0, max=1.0, default=COLOR_DEFAULT["secondary"],
                                   description="Цвет всех материалов сцены, в названии которых есть sec (secondary)",
                                   update=_on_color)
    search: StringProperty(name="Search", description="Фильтр списков винилов и деталей по названию или ID", default="")
    vinyl: IntProperty(default=0)
    wheel: IntProperty(default=0)


def _money(v):
    return "{:,}".format(int(v)).replace(",", " ")


def _title(item_id, name, price):
    """Подпись кнопки: ID и название, цена есть только в своей базе"""
    return "%d  %s" % (item_id, name) if price is None else "%d  %s   %s" % (item_id, name, _money(price))


def _cars_of(item_id, table):
    """ID машин, которым винил (table "links") или деталь (table "compat") присвоены в базе"""
    d = data()
    index = d.get("_cars_" + table)
    if index is None:
        index = d["_cars_" + table] = {}
        for mid, ids in d[table].items():
            for i in ids:
                index.setdefault(i, []).append(int(mid))
    return index.get(item_id, [])


def _cars_text(mids):
    """Строки подсказки: ID и название машины"""
    cars = data()["cars"]
    return ["Машина: ID %d, %s" % (m, cars[str(m)]["n"] if str(m) in cars else "нет в базе машин") for m in sorted(mids)]


def vinyl_info(pj_id, mid):
    """Подсказка винила"""
    p = data()["pjs"].get(str(pj_id))
    if p is None:
        return "Винила с ID %d нет в базе" % pj_id
    path = pj_file(pj_id, mid)[0]
    lines = ["Винил %s" % p["n"], "ID винила в базе: %d" % pj_id]
    lines += _cars_text(_cars_of(pj_id, "links")) or (
        ["Общий, к одной машине не привязан"] if p["t"] == 0 else ["Машина в базе не указана"])
    lines.append("Файл: %s" % (os.path.basename(path) if path else "не найден в папке игры"))
    return "\n".join(lines)


def part_info(comp_id, mid, dff_name=""):
    """Подсказка детали или диска"""
    d = data()
    comp = d["comps"].get(str(comp_id))
    mod = d["mods"].get(str(comp_id))
    if comp is None and mod is None:
        return "Детали с ID %d нет в базе" % comp_id
    ptype = comp["t"] if comp else PREFIX_TYPES.get(mod[0].split("_")[0])
    wheel = ptype == "WHEELS"
    lines = ["%s: %s" % ("Диск" if wheel else dict(TYPE_TITLES).get(ptype, "Деталь"), comp["n"] if comp else mod[0]),
             "ID %s в базе: %d" % ("диска" if wheel else "детали", comp_id)]
    if comp is None:
        lines[1] = "ID из veh_mods.ide: %d, в базе деталей её нет" % comp_id
    cars = _cars_text(_cars_of(comp_id, "compat"))
    if not cars and comp_id in d["generic"]:
        cars = ["Подходит всем машинам"]
    elif not cars and mod and mod[0].lower() in (x.lower() for x in d["carmods"].get(dff_name.lower(), [])):
        cars = _cars_text([mid]) + ["Связь взята из CARMODS.DAT, в базе её нет"]
    lines += cars or ["Машина в базе не указана"]
    if mod:
        lines.append("Файл: %s.dff%s" % (mod[0], "" if part_files(comp_id)[0] else ", не найден в папке игры"))
    else:
        lines.append("Файл: в veh_mods.ide не указан")
    return "\n".join(lines)


def _match(text, row_name, row_id):
    t = text.strip().lower()
    return not t or t in row_name.lower() or t == str(row_id)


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

    pj: IntProperty()

    @classmethod
    def description(cls, context, properties):
        return vinyl_info(properties.pj, model_id(context.scene.vsim))

    def execute(self, context):
        level, msg = vinyl_apply(context.scene, self.pj)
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
        vs = context.scene.vsim
        return part_info(properties.comp, model_id(vs), vs.car_name)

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
        vs, cm = context.scene.vsim, context.scene.vsim_cm
        mid = model_id(vs)
        if not mid:
            lay.label(text="Загрузи машину во вкладке PrevVehToRenderRadmir (Load car)", icon='INFO')
            return
        car = data()["cars"].get(str(mid), {})
        lay.label(text="%d  %s" % (mid, car.get("n") or vs.car_name), icon='AUTO')
        if car.get("p"):
            lay.label(text="Цена: %s" % _money(car["p"]))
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
        if not has_data():
            return
        lay.prop(cm, "search", icon='VIEWZOOM')
        row = lay.row()
        row.operator("vsim.cm_part_remove", text="Убрать все детали", icon='X').ptype = "ALL"
        row.operator("vsim.cm_vinyl_clear", text="Убрать винил", icon='X')


class VSIM_PT_cm_files(Panel):
    bl_label = "Files"
    bl_idname = "VSIM_PT_cm_files"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CAT
    bl_options = {'DEFAULT_CLOSED'}

    @classmethod
    def poll(cls, context):
        return has_data()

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
        for pid, pname, _p in own:
            rows.append(("Винил " + pname, pj_file(pid, mid)[0]))
        n_parts = sum(len(v) for t, v in car_parts(mid, vs.car_name).items() if t != "WHEELS")
        col = lay.column(align=True)
        for label, path in rows:
            r = col.row()
            r.label(text=label, icon='CHECKMARK' if path else 'ERROR')
            r.label(text=os.path.basename(path) if path else "нет файла")
        lay.label(text="Деталей для машины: %d, общих винилов: %d" % (n_parts, len(common)))


class VSIM_PT_cm_vinyl(Panel):
    bl_label = "Vinyls"
    bl_idname = "VSIM_PT_cm_vinyl"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CAT

    @classmethod
    def poll(cls, context):
        return has_data()

    def _rows(self, lay, rows, mid, cm):
        shown = 0
        for pid, pname, price in rows:
            if not _match(cm.search, pname, pid):
                continue
            shown += 1
            ok = pj_file(pid, mid)[0] is not None
            r = lay.row(align=True)
            r.enabled = ok
            op = r.operator("vsim.cm_vinyl", text=_title(pid, pname, price),
                            icon='CHECKMARK' if cm.vinyl == pid else ('NONE' if ok else 'ERROR'),
                            depress=(cm.vinyl == pid))
            op.pj = pid
        return shown

    def draw(self, context):
        lay = self.layout
        cm = context.scene.vsim_cm
        mid = model_id(context.scene.vsim)
        if not mid:
            return
        own, common = car_vinyls(mid)
        lay.label(text="Индивидуальные (%d)" % len(own))
        col = lay.column(align=True)
        if not self._rows(col, own, mid, cm):
            col.label(text="нет")
        lay.label(text="Общие (%d)" % len(common))
        self._rows(lay.column(align=True), common, mid, cm)


class VSIM_PT_cm_parts(Panel):
    bl_label = "Tuning parts"
    bl_idname = "VSIM_PT_cm_parts"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = CAT

    @classmethod
    def poll(cls, context):
        return has_data()

    def draw(self, context):
        lay = self.layout
        cm = context.scene.vsim_cm
        mid = model_id(context.scene.vsim)
        if not mid:
            return
        parts = car_parts(mid, context.scene.vsim.car_name)
        inst = _installed(context.scene)
        for t, title in TYPE_TITLES:
            rows = [r for r in parts.get(t, []) if _match(cm.search, r[1], r[0])]
            if not rows:
                continue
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
