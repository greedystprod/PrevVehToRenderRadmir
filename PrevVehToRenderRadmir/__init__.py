bl_info = {
    "name": "PrevVehToRenderRadmir",
    "author": "Stanislav B.",
    "version": (1, 25),
    "blender": (4, 0, 0),
    "location": "View3D > Sidebar > PrevVehToRenderRadmir",
    "description": "Превью машины по handling.cfg и vehicles.ide: флаги, колёса, открытие дверей, капота и багажника",
    "category": "Object",
}

# PrevVehToRenderRadmir (раньше Vehicle Sim): превью машины по handling.cfg и vehicles.ide: флаги, ширина и размер колёс, плеер открытия дверей, капота, багажника.
# Ничего не пишет в игровые файлы: строки handling и ide копируются в буфер обмена и вставляются руками.
import bpy
import math
import os
import re
import time
from bpy.props import (BoolProperty, EnumProperty, FloatProperty, IntProperty, PointerProperty,
                       StringProperty)
from bpy.types import AddonPreferences, Operator, Panel, PropertyGroup
from mathutils import Euler, Matrix, Quaternion, Vector

# ---------------------------------------------------------------- данные о флагах

# (бит, подпись, подсказка)
MODEL_FLAGS = [
    (0, "IS_VAN", "Фургон: задние двери открываются на 90°, остальные на 72°"),
    (1, "IS_BUS", "Автобус: все двери открываются на 90° вместо 72°"),
    (2, "IS_LOW", "Низкая машина: другая, более низкая анимация посадки и езды персонажа (спорткары)"),
    (3, "IS_BIG", "Большая машина"),
    (4, "REVERSE_BONNET", "Капот открывается наоборот, петли спереди, угол -54° вместо +54°"),
    (5, "HANGING_BOOT", "Багажник открывается вверх, петля сверху (задняя дверь джипов и универсалов), угол -72°"),
    (6, "TAILGATE_BOOT", "Багажник открывается вниз, петля снизу (борт пикапа), угол +90°"),
    (7, "NOSWING_BOOT", "Багажник не открывается"),
    (8, "NO_DOORS", "Двери отсутствуют, не открываются"),
    (9, "TANDEM_SEATS", "Сиденья друг за другом"),
    (10, "SIT_IN_BOAT", "Посадка как в лодке"),
    (11, "CONVERTIBLE", "Кабриолет"),
    (12, "NO_EXHAUST", "Без выхлопа"),
    (13, "DOUBLE_EXHAUST", "Двойной выхлоп"),
    (14, "NO1FPS_LOOK_BEHIND", "Нет вида назад от первого лица"),
    (15, "FORCE_DOOR_CHECK", "Принудительная проверка дверей"),
    (16, "AXLE_F_NOTILT", "Передняя ось не наклоняется"),
    (17, "AXLE_F_SOLID", "Передняя ось неразрезная"),
    (18, "AXLE_F_MCPHERSON", "Передняя подвеска McPherson"),
    (19, "AXLE_F_REVERSE", "Передняя ось обратная"),
    (20, "AXLE_R_NOTILT", "Задняя ось не наклоняется"),
    (21, "AXLE_R_SOLID", "Задняя ось неразрезная"),
    (22, "AXLE_R_MCPHERSON", "Задняя подвеска McPherson"),
    (23, "AXLE_R_REVERSE", "Задняя ось обратная"),
    (24, "IS_BIKE", "Мотоцикл"),
    (25, "IS_HELI", "Вертолёт"),
    (26, "IS_PLANE", "Самолёт"),
    (27, "IS_BOAT", "Лодка"),
    (28, "BOUNCE_PANELS", "Панели подпрыгивают"),
    (29, "DOUBLE_RWHEELS", "Сдвоенные задние колёса: внутрь от каждого заднего ставится второе. Не действует на тюнинг-диски и на машины со своими колёсами в модели"),
    (30, "FORCE_GROUND_CLEARANCE", "Корпус не цепляет землю"),
    (31, "IS_HATCHBACK", "Хэтчбек"),
]

HANDLING_FLAGS = [
    (0, "1G_BOOST", ""),
    (1, "2G_BOOST", ""),
    (2, "NPC_ANTI_ROLL", ""),
    (3, "NPC_NEUTRAL_HANDL", ""),
    (4, "NO_HANDBRAKE", ""),
    (5, "STEER_REARWHEELS", ""),
    (6, "HB_REARWHEEL_STEER", ""),
    (7, "ALT_STEER_OPT", ""),
    (8, "WHEEL_F_NARROW2", "Передние колёса уже, ширина x0.65"),
    (9, "WHEEL_F_NARROW", "Передние колёса уже, ширина x0.80"),
    (10, "WHEEL_F_WIDE", "Передние колёса шире, ширина x1.10"),
    (11, "WHEEL_F_WIDE2", "Передние колёса шире, ширина x1.25"),
    (12, "WHEEL_R_NARROW2", "Задние колёса уже, ширина x0.65"),
    (13, "WHEEL_R_NARROW", "Задние колёса уже, ширина x0.80"),
    (14, "WHEEL_R_WIDE", "Задние колёса шире, ширина x1.10"),
    (15, "WHEEL_R_WIDE2", "Задние колёса шире, ширина x1.25"),
    (16, "HYDRAULIC_GEOM", ""),
    (17, "HYDRAULIC_INST", ""),
    (18, "HYDRAULIC_NONE", ""),
    (19, "NOS_INST", ""),
    (20, "OFFROAD_ABILITY", ""),
    (21, "OFFROAD_ABILITY2", ""),
    (22, "HALOGEN_LIGHTS", ""),
    (23, "PROC_REARWHEEL_1ST", ""),
    (24, "USE_MAXSP_LIMIT", ""),
    (25, "LOW_RIDER", ""),
    (26, "STREET_RACER", ""),
    (28, "SWINGING_CHASSIS", ""),
]

WHEEL_MULT = {8: 0.65, 9: 0.80, 10: 1.10, 11: 1.25}   # у задних те же значения на битах 12..15

STD_WHEEL_SCALE = 0.7
STD_WHEEL_WIDTH = 0.25
DOUBLE_WHEEL_SHIFT = 0.2875     # сдвиг второго заднего колеса внутрь, умножается на масштаб колеса по ширине

H_MODEL_FLAGS = 31      # индекс токена modelFlags в строке handling
H_HANDLING_FLAGS = 32   # индекс токена handlingFlags
H_MIN_TOKENS = 33
H_ANIM_GROUP = 35
IDE_FRONT, IDE_REAR = 12, 13
H_SUSP_FORCE, H_SUSP_UPPER, H_SUSP_LOWER, H_SUSP_BIAS = 21, 24, 25, 26


# ---------------------------------------------------------------- разбор строк

def _hex_ok(text):
    try:
        int(text, 16)
        return True
    except ValueError:
        return False


def get_flags(line):
    toks = line.split()
    if len(toks) < H_MIN_TOKENS or not _hex_ok(toks[H_MODEL_FLAGS]) or not _hex_ok(toks[H_HANDLING_FLAGS]):
        return None
    return int(toks[H_MODEL_FLAGS], 16), int(toks[H_HANDLING_FLAGS], 16)


def set_flags(line, mf, hf):
    """Подставить флаги в строку handling, сохранив остальные пробелы и ширину числа"""
    spans = list(re.finditer(r"\S+", line))
    if len(spans) < H_MIN_TOKENS:
        return line
    out = line
    for idx, val in ((H_HANDLING_FLAGS, hf), (H_MODEL_FLAGS, mf)):   # с конца, чтобы не сбить смещения
        m = spans[idx]
        old = m.group(0)
        txt = ("%0" + str(len(old)) + ("X" if old.upper() == old and any(c.isalpha() for c in old) else "x")) % val
        out = out[:m.start()] + txt + out[m.end():]
    return out


def get_susp(line):
    """(upper, lower, bias, force) из строки handling или None"""
    toks = line.split()
    if len(toks) < H_MIN_TOKENS:
        return None
    try:
        return (float(toks[H_SUSP_UPPER]), float(toks[H_SUSP_LOWER]),
                float(toks[H_SUSP_BIAS]), float(toks[H_SUSP_FORCE]))
    except ValueError:
        return None


def set_susp(line, upper, lower):
    spans = list(re.finditer(r"\S+", line))
    if len(spans) < H_MIN_TOKENS:
        return line
    out = line
    for idx, val in ((H_SUSP_LOWER, lower), (H_SUSP_UPPER, upper)):
        m = spans[idx]
        out = out[:m.start()] + _fmt(val) + out[m.end():]
    return out


PARAM_TOKENS = {"susp_bias": (26, float), "seat_offset": (28, float)}


def get_tok(line, idx, kind):
    toks = line.split()
    if len(toks) < H_MIN_TOKENS or idx >= len(toks):
        return None
    try:
        return kind(float(toks[idx]))
    except ValueError:
        return None


def set_tok(line, idx, val):
    spans = list(re.finditer(r"\S+", line))
    if len(spans) <= idx:
        return line
    m = spans[idx]
    txt = _fmt(val) if isinstance(val, float) else str(int(val))
    return line[:m.start()] + txt + line[m.end():]


ANIM_GROUPS = [
    (0, "Standard", "обычные машины: Landstalker, Buffalo, Sentinel"),
    (1, "Low / sport", "низкие спорткары: Cheetah, Moonbeam, Mazda MX, Volga"),
    (2, "Truck", "грузовики: Linerunner, Dumper, Barracks, Packer"),
    (3, "Group 3", ""),
    (4, "Bike", "мотоциклы: Bike, NRG500, PCJ600"),
    (5, "Moped", "Moped, Pizzaboy"),
    (6, "Chopper", "Freeway"),
    (7, "Dirt bike", "Dirtbike, BikeCross"),
    (8, "Sport bike", "FCR900, HPV1000, Wayfarer"),
    (9, "BMX", ""),
    (10, "MTB", ""),
    (11, "Group 11", "Chopperb"),
    (12, "Quad", "Quadbike, BikeIZH, Motoblock"),
    (13, "Van", "фургоны: Bravura, Mule, Ambulance, Patriot"),
    (14, "Group 14", "Cropdust, Stunt"),
    (15, "Coach", "Coach, Freiflat, AT400"),
    (16, "Bus", "автобус"),
    (17, "Dozer", "бульдозер"),
    (18, "Kart", "карты: Kart, Azlkart, Porkart"),
    (19, "Roadster", "кабриолеты: Shelby Cobra, Merc 280SL, BMW 8Z, Napier"),
    (20, "Group 20", ""),
    (21, "Group 21", "CStreak"),
    (22, "Group 22", "Sandking"),
    (23, "Group 23", "Vortex"),
    (24, "Tank", "Rhino"),
    (25, "BF Injection", "BFInject"),
    (26, "Group 26", "Shamal"),
    (27, "Group 27", "Rustler, Hydra"),
    (28, "Group 28", "Streak, Damas, Mower"),
    (29, "Group 29", "Nevada"),
]
# какое значение поля Anims в vehicles.ide соответствует группе (по файлам Radmir), остальные группы это null
ANIM_IDE = {2: "truck", 13: "van", 15: "coach", 16: "bus", 17: "dozer", 18: "kart", 24: "tank", 25: "bf_injection"}
IDE_ANIMS = 6


def get_ide_anims(line):
    parts = line.split(",")
    return parts[IDE_ANIMS].strip() if len(parts) > IDE_ANIMS else None


def set_ide_anims(line, value):
    parts = line.split(",")
    if len(parts) <= IDE_ANIMS:
        return line
    lead = re.match(r"\s*", parts[IDE_ANIMS]).group(0)
    trail = re.search(r"\s*$", parts[IDE_ANIMS]).group(0)
    parts[IDE_ANIMS] = lead + value + trail
    return ",".join(parts)


def expected_ide_anims(group):
    return ANIM_IDE.get(group, "null")


def get_ide_scales(line):
    parts = line.split(",")
    if len(parts) <= IDE_REAR:
        return None
    try:
        return float(parts[IDE_FRONT]), float(parts[IDE_REAR])
    except ValueError:
        return None


def _fmt(v):
    s = ("%.4f" % v).rstrip("0")
    if s.endswith("."):
        s += "0"
    return s


def set_ide_scales(line, front, rear):
    parts = line.split(",")
    if len(parts) <= IDE_REAR:
        return line
    for idx, v in ((IDE_FRONT, front), (IDE_REAR, rear)):
        lead = re.match(r"\s*", parts[idx]).group(0)
        trail = re.search(r"\s*$", parts[idx]).group(0)
        parts[idx] = lead + _fmt(v) + trail
    return ",".join(parts)


_DB = {"handling": {}, "ide": {}, "ide_by_id": {}}


# ---------------------------------------------------------------- папка игры и поиск файлов

DEFAULT_GAME_DIR = ""
_FIND_CACHE = {}


def dumps_dir():
    """Папка с дампами SQL для Car Manager"""
    from . import carmgr_data
    addon = bpy.context.preferences.addons.get(__name__)
    own = bpy.path.abspath(addon.preferences.dumps_dir).strip() if addon else ""
    return own or carmgr_data.default_dir()


def game_dir():
    """Папка игры из настроек аддона"""
    try:
        d = bpy.context.preferences.addons[__name__].preferences.game_dir
    except (KeyError, AttributeError):
        d = DEFAULT_GAME_DIR
    return bpy.path.abspath(d).strip()


def find_in_game(root, fname, prefer=()):
    """Ищет файл по имени в папке игры (глубина до 6, не дольше 4 секунд).
    Пути с подстрокой из prefer выбираются в первую очередь"""
    if not root or not os.path.isdir(root):
        return None
    key = (root.lower(), fname.lower())
    hit = _FIND_CACHE.get(key)
    if hit and os.path.isfile(hit):
        return hit
    quick = [os.path.join(root, *p) for p in (
        ("customSAA2", fname), ("game", "customSAA2", fname), ("data", fname), (fname,),
        ("models", "img", "cars", fname), ("models", "cars", fname))]
    for q in quick:
        if os.path.isfile(q):
            _FIND_CACHE[key] = q
            return q
    best, t0 = None, time.time()
    base_depth = root.rstrip("\\/").count(os.sep)
    for dp, dns, fns in os.walk(root):
        if dp.count(os.sep) - base_depth >= 6:
            dns[:] = []
        dns[:] = [d for d in dns if not d.startswith(".") and d.lower() != "__pycache__"]
        for f in fns:
            if f.lower() == fname.lower():
                p = os.path.join(dp, f)
                if any(k in p.lower() for k in prefer):
                    _FIND_CACHE[key] = p
                    return p
                if best is None:
                    best = p
        if time.time() - t0 > 4.0:
            break
    if best:
        _FIND_CACHE[key] = best
    return best


def resolve_game_files(vs):
    """(handling.cfg, vehicles.ide): сначала ищем в папке игры, иначе пути из сцены"""
    root = game_dir()
    h = find_in_game(root, "handling.cfg", ("customsaa2",))
    i = find_in_game(root, "vehicles.ide", ("customsaa2",))
    if not h and os.path.isfile(bpy.path.abspath(vs.handling_path)):
        h = bpy.path.abspath(vs.handling_path)
    if not i and os.path.isfile(bpy.path.abspath(vs.ide_path)):
        i = bpy.path.abspath(vs.ide_path)
    return h, i


def resolve_wheel_file(value):
    """Путь к DFF диска: полный путь, либо имя, которое ищется в папке игры"""
    v = bpy.path.abspath(value).strip()
    if not v:
        return None
    if os.path.isfile(v):
        return v
    if not v.lower().endswith(".dff"):
        v += ".dff"
        if os.path.isfile(v):
            return v
    return find_in_game(game_dir(), os.path.basename(v), ("cars", "img"))


TUNING_WHEEL = "wheel_sr6"   # единственный тюнинг-диск, который ставит аддон


def wheels_dir(root):
    """Папка с DFF дисков внутри папки игры (обычно models/img/cars)"""
    if not root or not os.path.isdir(root):
        return None
    for p in (("models", "img", "cars"), ("models", "cars"), ("cars",), ()):
        d = os.path.join(root, *p)
        if os.path.isdir(d) and any(f.lower().startswith("wheel") and f.lower().endswith(".dff") for f in os.listdir(d)):
            return d
    base_depth = root.rstrip("\\/").count(os.sep)
    t0 = time.time()
    for dp, dns, fns in os.walk(root):
        if dp.count(os.sep) - base_depth >= 6:
            dns[:] = []
        if any(f.lower().startswith("wheel_") and f.lower().endswith(".dff") for f in fns):
            return dp
        if time.time() - t0 > 4.0:
            break
    return None


def load_files(handling_path, ide_path):
    hand, ide, by_id = {}, {}, {}
    with open(handling_path, "r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            line = raw.rstrip("\r\n")
            toks = line.split()
            if len(toks) >= H_MIN_TOKENS and toks[0][:1].isalpha() and not line.lstrip().startswith(("#", ";")):
                hand[toks[0].upper()] = line
    with open(ide_path, "r", encoding="utf-8", errors="replace") as f:
        for raw in f:
            line = raw.rstrip("\r\n")
            parts = [p.strip() for p in line.split(",")]
            if len(parts) > IDE_REAR and parts[0].lstrip("-").isdigit() and parts[3].lower() in (
                    "car", "mtruck", "quad", "bike", "bmx", "trailer", "heli", "plane", "boat"):
                ide[parts[1].lower()] = line
                by_id[parts[0]] = line
    _DB["handling"], _DB["ide"], _DB["ide_by_id"] = hand, ide, by_id
    return len(hand), len(ide)


# ---------------------------------------------------------------- свойства

_BUSY = [False]


def _wheel_mults(hf):
    front = rear = 1.0
    for bit, m in WHEEL_MULT.items():
        if hf & (1 << bit):
            front *= m
        if hf & (1 << (bit + 4)):
            rear *= m
    return front, rear


WHEEL_WIDTH_KEYS = ("NARROW2", "NARROW", "WIDE", "WIDE2")


def _live(vs, context):
    """Сразу показать изменение на колёсах, если включено автоприменение"""
    if vs.auto_wheels and (vs.car_name or get_flags(vs.handling_line) is not None):
        apply_wheels(context)


def sync_ui(vs):
    """Перенести значения из строки handling в чекбоксы и hex"""
    flags = get_flags(vs.handling_line)
    _BUSY[0] = True
    try:
        if flags is None:
            vs.mf_hex = vs.hf_hex = ""
            return
        mf, hf = flags
        vs.mf_hex = "%08X" % mf
        vs.hf_hex = "%08X" % hf
        for bit, _n, _d in MODEL_FLAGS:
            setattr(vs, "mf_%d" % bit, bool(mf & (1 << bit)))
        for bit, _n, _d in HANDLING_FLAGS:
            setattr(vs, "hf_%d" % bit, bool(hf & (1 << bit)))
        su = get_susp(vs.handling_line)
        if su:
            vs.susp_upper, vs.susp_lower = su[0], su[1]
        ag = get_tok(vs.handling_line, H_ANIM_GROUP, int)
        if ag is not None and 0 <= ag < len(ANIM_GROUPS):
            vs.anim_group = str(ag)
        for attr, (idx, kind) in PARAM_TOKENS.items():
            v = get_tok(vs.handling_line, idx, kind)
            if v is not None:
                setattr(vs, attr, v)
        for attr, base in (("wheel_front_w", 8), ("wheel_rear_w", 12)):
            key = "STOCK"
            for i, k in enumerate(WHEEL_WIDTH_KEYS):
                if hf & (1 << (base + i)):
                    key = k
                    break
            setattr(vs, attr, key)
    finally:
        _BUSY[0] = False


def _on_line(self, context):
    if not _BUSY[0]:
        sync_ui(self)
        _live(self, context)


def _flag_update(kind, bit):
    def upd(self, context):
        if _BUSY[0]:
            return
        flags = get_flags(self.handling_line)
        if flags is None:
            return
        mf, hf = flags
        if kind == "mf" and self.pose_active:
            close_all(self)   # флаги модели поменялись, закрываем всё и считаем позу заново
        on = getattr(self, "%s_%d" % (kind, bit))
        if kind == "mf":
            mf = (mf | (1 << bit)) if on else (mf & ~(1 << bit))
        else:
            hf = (hf | (1 << bit)) if on else (hf & ~(1 << bit))
        _BUSY[0] = True
        try:
            self.handling_line = set_flags(self.handling_line, mf, hf)
        finally:
            _BUSY[0] = False
        sync_ui(self)
        _live(self, context)
    return upd


def _wheel_width_update(axle):
    base = 8 if axle == "front" else 12

    def upd(self, context):
        if _BUSY[0]:
            return
        flags = get_flags(self.handling_line)
        if flags is None:
            return
        mf, hf = flags
        hf &= ~(0xF << base)
        key = getattr(self, "wheel_%s_w" % axle)
        if key in WHEEL_WIDTH_KEYS:
            hf |= 1 << (base + WHEEL_WIDTH_KEYS.index(key))
        _BUSY[0] = True
        try:
            self.handling_line = set_flags(self.handling_line, mf, hf)
        finally:
            _BUSY[0] = False
        sync_ui(self)
        _live(self, context)
    return upd


def _hex_update(kind):
    def upd(self, context):
        if _BUSY[0]:
            return
        flags = get_flags(self.handling_line)
        txt = getattr(self, kind + "_hex").strip()
        if flags is None or not _hex_ok(txt):
            sync_ui(self)
            return
        val = int(txt, 16) & 0xFFFFFFFF
        mf, hf = flags
        if kind == "mf" and self.pose_active:
            close_all(self)
        if kind == "mf":
            mf = val
        else:
            hf = val
        _BUSY[0] = True
        try:
            self.handling_line = set_flags(self.handling_line, mf, hf)
        finally:
            _BUSY[0] = False
        sync_ui(self)
        _live(self, context)
    return upd


def _on_ide_scale(self, context):
    if _BUSY[0] or not self.ide_line:
        return
    _BUSY[0] = True
    try:
        self.ide_line = set_ide_scales(self.ide_line, self.front_scale, self.rear_scale)
    finally:
        _BUSY[0] = False
    _live(self, context)


def _on_ide_line(self, context):
    if _BUSY[0]:
        return
    sc = get_ide_scales(self.ide_line)
    if sc:
        _BUSY[0] = True
        try:
            self.front_scale, self.rear_scale = sc
        finally:
            _BUSY[0] = False
        _live(self, context)


def _on_susp(self, context):
    if _BUSY[0] or get_susp(self.handling_line) is None:
        return
    if abs(self.susp_upper - self.susp_lower) < 1e-4:
        return
    _BUSY[0] = True
    try:
        self.handling_line = set_susp(self.handling_line, self.susp_upper, self.susp_lower)
    finally:
        _BUSY[0] = False
    _live(self, context)


def _on_param(attr):
    def upd(self, context):
        if _BUSY[0] or get_flags(self.handling_line) is None:
            return
        idx, kind = PARAM_TOKENS[attr]
        _BUSY[0] = True
        try:
            self.handling_line = set_tok(self.handling_line, idx, kind(getattr(self, attr)))
        finally:
            _BUSY[0] = False
        if attr == "susp_bias":
            _live(self, context)
    return upd


def _on_snap(self, context):
    if _BUSY[0]:
        return
    if not self.ground_snap:
        restore_root_pose(context.scene)
    _live(self, context)


def _on_anim(self, context):
    if _BUSY[0] or get_flags(self.handling_line) is None:
        return
    g = int(self.anim_group)
    _BUSY[0] = True
    try:
        self.handling_line = set_tok(self.handling_line, H_ANIM_GROUP, g)
        cur = get_ide_anims(self.ide_line)
        exp = expected_ide_anims(g)
        if cur is not None:
            if exp != "null" and cur.lower() != exp:
                self.ide_line = set_ide_anims(self.ide_line, exp)
            elif exp == "null" and cur.lower() in ANIM_IDE.values():
                self.ide_line = set_ide_anims(self.ide_line, "null")
    finally:
        _BUSY[0] = False


def _on_wheel_set(self, context):
    if _BUSY[0]:
        return
    if self.wheel_set == "TUNING":
        level, msg = tuning_install(context)
        if level == 'ERROR':
            _BUSY[0] = True
            try:
                self.wheel_set = "STOCK"
            finally:
                _BUSY[0] = False
    else:
        level, msg = tuning_stock(context)
    self.status = msg


def _on_tuning_path(self, context):
    if not _BUSY[0] and self.wheel_set == "TUNING":
        _on_wheel_set(self, context)


def _poll_mesh(self, obj):
    return obj.type == 'MESH'


def _on_hide_plate(self, context):
    from . import plates
    plates.on_toggle(self, context)


def _on_rest(self, context):
    _live(self, context)


def _on_open(self, context):
    apply_open(context.scene, self)


STEER_MAX = 90


def _steer_prop(lock):
    """Ползунок угла колёс с пределами от -lock до +lock. Пределы свойства в Blender меняться не могут,
    поэтому на каждый steeringLock свой ползунок, а угол у них общий, steer_angle"""
    def read(self):
        limit = min(steer_lock_deg(self), lock)
        return max(-limit, min(limit, self.steer_angle))

    def write(self, value):
        self.steer_angle = value

    return FloatProperty(name="Steer angle", min=-lock, max=lock, precision=1, step=100, get=read, set=write,
                         update=lambda self, ctx: steer_apply(ctx.scene),
                         description="Угол поворота передних колёс в градусах, предел из steeringLock в handling.cfg. Минус влево, плюс вправо")


TURN_STRENGTH = 32.0     # ambient горящей линзы в клиенте, diffuse и specular там 0, альфа 255


def _build_group():
    ann = {
        "handling_path": StringProperty(
            name="handling.cfg", subtype='FILE_PATH',
            description="Путь к handling.cfg сборки",
            default=""),
        "ide_path": StringProperty(
            name="vehicles.ide", subtype='FILE_PATH',
            description="Путь к vehicles.ide сборки",
            default=""),
        "car_name": StringProperty(
            name="Model", description="Имя модели из vehicles.ide, например bmw5m. Если пусто, берётся из имени активного объекта"),
        "car_query": StringProperty(
            name="ID or DFF", description="ID машины из vehicles.ide или имя её DFF, например 411 или infernus",
            update=lambda self, ctx: setattr(self, "query_typed", True)),
        "clear_cache": BoolProperty(
            name="Clear cache", default=False,
            description="Перед Import car убрать из сцены все машины, детали и диски, в том числе импортированные вручную, "
                        "и неиспользуемые меши, материалы и текстуры. "
                        "Камеры, свет, HDRI, Ground_Render и другие твои объекты остаются. Ctrl+Z возвращает удалённое"),
        "hide_plate": BoolProperty(
            name="Hide plate", default=False, update=_on_hide_plate,
            description="Скрыть номерной знак в окне и на рендере, без тени и отражения. "
                        "Номер остаётся в модели: сними галочку, и он вернётся"),
        "query_typed": BoolProperty(
            description="Поле ID or DFF name заполнили после прошлой загрузки", default=False, options={'HIDDEN'}),
        "handling_line": StringProperty(
            name="handling", description="Строка handling.cfg, можно править вручную или вставить из буфера", update=_on_line),
        "ide_line": StringProperty(
            name="ide", description="Строка vehicles.ide, можно править вручную или вставить из буфера", update=_on_ide_line),
        "front_scale": FloatProperty(
            name="Front", description="Размер передних колёс из vehicles.ide", default=0.7, min=0.05, max=5.0,
            precision=3, step=1, update=_on_ide_scale),
        "rear_scale": FloatProperty(
            name="Rear", description="Размер задних колёс из vehicles.ide", default=0.7, min=0.05, max=5.0,
            precision=3, step=1, update=_on_ide_scale),
        "open_doors": FloatProperty(
            name="Doors", description="Степень открытия дверей", default=0.0, min=0.0, max=1.0,
            subtype='FACTOR', update=_on_open),
        "open_bonnet": FloatProperty(
            name="Bonnet", description="Степень открытия капота", default=0.0, min=0.0, max=1.0,
            subtype='FACTOR', update=_on_open),
        "open_boot": FloatProperty(
            name="Boot", description="Степень открытия багажника", default=0.0, min=0.0, max=1.0,
            subtype='FACTOR', update=_on_open),
        "pose_active": BoolProperty(default=False),
        "playing_group": StringProperty(default=""),
        "wheel_set": EnumProperty(
            name="Wheels", items=[("STOCK", "Stock", "Обычные колёса машины", 'LOOP_BACK', 0),
                                  ("TUNING", "Tuning", "Тюнинг-диск из указанного файла", 'MOD_BUILD', 1)],
            default="STOCK", update=_on_wheel_set),
        "tuning_path": StringProperty(
            name="Wheel file", subtype='FILE_PATH', default="",
            description="Диск для тюнинга: имя файла (ищется в папке игры) или полный путь к DFF. Загружается сам при выборе Tuning", update=_on_tuning_path),
        "wheels_dir": StringProperty(
            name="Wheels folder", subtype='DIR_PATH', default="",
            description="Папка, где лежат DFF тюнинг-дисков"),
        "tuning_name": StringProperty(
            name="Wheel", default="",
            description="Имя DFF диска без расширения"),
        "tune_flip": BoolProperty(
            name="Flip face", default=True, update=lambda self, ctx: _live(self, ctx),
            description="Перевернуть лицевую сторону тюнинг-дисков, если рисунок диска смотрит внутрь машины"),
        "tune_stretch": BoolProperty(
            name="Game scale", default=True, update=lambda self, ctx: _live(self, ctx),
            description="Как в игре: масштаб по коду игры: (fWidth * размер, размер, размер), где с тюнинг-колёсами fWidth = 1 / 0.7, умноженное на флаги handling. Диаметр диска (около 1 м в меше) = размер из vehicles.ide"),
        "tuning_wheel": PointerProperty(
            name="Tuning", type=bpy.types.Object, poll=_poll_mesh,
            description="Меш тюнинг-диска из DFF диска. Колёса машины заменяются его копиями"),
        "auto_wheels": BoolProperty(
            name="Auto apply to wheels", description="Сразу применять к колёсам после Load car и после любой правки флагов и размера", default=True),
        "wheel_front_w": EnumProperty(
            name="Front width", description="Ширина передних колёс, флаги WHEEL_F_*", items=[("NARROW2", "-2", "Колёса уже, ширина x0.65"),
                   ("NARROW", "-1", "Колёса уже, ширина x0.80"),
                   ("STOCK", "0", "Стандартная ширина"),
                   ("WIDE", "+1", "Колёса шире, ширина x1.10"),
                   ("WIDE2", "+2", "Колёса шире, ширина x1.25")],
            default="STOCK", update=_wheel_width_update("front")),
        "wheel_rear_w": EnumProperty(
            name="Rear width", description="Ширина задних колёс, флаги WHEEL_R_*", items=[("NARROW2", "-2", "Колёса уже, ширина x0.65"),
                   ("NARROW", "-1", "Колёса уже, ширина x0.80"),
                   ("STOCK", "0", "Стандартная ширина"),
                   ("WIDE", "+1", "Колёса шире, ширина x1.10"),
                   ("WIDE2", "+2", "Колёса шире, ширина x1.25")],
            default="STOCK", update=_wheel_width_update("rear")),
        "susp_bias": FloatProperty(
            name="Наклон подвески", default=0.5, min=0.0, max=1.0, precision=3, step=1, subtype='FACTOR', update=_on_param("susp_bias"),
            description="SuspensionBias из handling, пропорция подвески: как нагрузка и ход делятся между передней и задней осью, 0.5 поровну, больше значит жёстче спереди (проверить по игре)"),
        "seat_offset": FloatProperty(
            name="Seat offset", default=0.0, min=-5.0, max=5.0, precision=3, step=1, update=_on_param("seat_offset"),
            description="SeatOffsetDistance из handling, смещение посадки в метрах. По файлу Radmir: 0.44 обычные машины, 0.4 суперкары, 0.5 современные седаны, 0.65 грузовики и ВАЗ, 1.0 ЖДМ-спорт (Chaser, Mark II, Evo, Skyline, RX-7, RX-8, IS300)"),
        "anim_group": EnumProperty(
            name="Anim group", items=[(str(i), "%d  %s" % (i, t), d or t) for i, t, d in ANIM_GROUPS],
            default="0", update=_on_anim,
            description="Группа анимаций из handling (список ^ в конце handling.cfg): как персонаж садится, сидит, открывает дверь. Поле Anims в vehicles.ide подстраивается под неё"),
        "susp_upper": FloatProperty(
            name="Upper", description="Верхний предел подвески, насколько колесо может подняться от точки дамми, в метрах",
            default=0.2, min=-5.0, max=5.0, precision=3, step=1, update=_on_susp),
        "susp_lower": FloatProperty(
            name="Lower", description="Нижний предел подвески, насколько колесо может опуститься от точки дамми, в метрах",
            default=-0.1, min=-5.0, max=5.0, precision=3, step=1, update=_on_susp),
        "rest_k": FloatProperty(
            name="Rest position", description="Где колесо стоит в покое между пределами: 0 это нижний предел, 1 это верхний. Подбирается по игре",
            default=0.0, min=0.0, max=1.0, subtype='FACTOR', update=_on_rest),
        "use_rest": BoolProperty(
            name="Rest position on wheels", description="Сдвигать колёса в положение покоя подвески, как в игре, а не оставлять в точке дамми",
            default=False, update=_on_rest),
        "turn_left": BoolProperty(
            name="Left", default=False, update=lambda self, ctx: _on_turn(self, ctx),
            description="Левый поворотник: линзы с текстурой leftflash светятся цветом 255/51/0. Прозрачные линзы на это время становятся видимыми"),
        "turn_right": BoolProperty(
            name="Right", default=False, update=lambda self, ctx: _on_turn(self, ctx),
            description="Правый поворотник: линзы с текстурой rightflash. Оба включены это аварийка"),
        "hl_fl": BoolProperty(name="Front L", description="Передняя левая оптика (маркер FL)", default=False, update=lambda self, ctx: _on_hl_part(self, ctx)),
        "hl_fr": BoolProperty(name="Front R", description="Передняя правая оптика (маркер FR)", default=False, update=lambda self, ctx: _on_hl_part(self, ctx)),
        "hl_rl": BoolProperty(name="Rear L", description="Задняя левая оптика (маркер RL)", default=False, update=lambda self, ctx: _on_hl_part(self, ctx)),
        "hl_rr": BoolProperty(name="Rear R", description="Задняя правая оптика (маркер RR)", default=False, update=lambda self, ctx: _on_hl_part(self, ctx)),
        "hl_strength": FloatProperty(
            name="Light power", default=4.0, min=0.0, soft_max=20.0, max=1000.0, step=10, precision=1,
            update=lambda self, ctx: _on_hl_part(self, ctx),
            description="Сила свечения линз vehiclelights128, одна на все включённые фары и фонари"),
        "turn_strength": FloatProperty(
            name="Turn power", default=TURN_STRENGTH, min=0.0, soft_max=64.0, max=1000.0, step=10, precision=1,
            update=lambda self, ctx: _on_turn(self, ctx), description="Сила свечения поворотников. 32 как в клиенте игры"),
        "headlights": BoolProperty(
            name="Headlights", default=False, update=lambda self, ctx: _on_headlights(self, ctx),
            description="Фары: линзы vehiclelights128 светятся текстурой vehiclelightson128 из CustomSAA2/vehicle.txd. После Load car линзы показываются без окраски маркерным цветом DFF. Свечение идёт в Emission самого Principled BSDF, при выключении прежние значения возвращаются"),
        "turn_blink": BoolProperty(
            name="Blink", default=True, update=lambda self, ctx: _on_turn(self, ctx),
            description="Мигание как в игре: 0.375 с включено, 0.375 с выключено"),
        "ground_snap": BoolProperty(
            name="Game ride height", default=False, update=_on_snap,
            description="Как машина стоит в игре: колёса в положении покоя подвески (по Force level, Upper, Lower и Bias из handling) и машина на земле z=0. Кузов сдвигается по высоте и наклоняется. При выключении поза возвращается"),
        "show_ground": BoolProperty(
            name="Show ground", description="Показывать плоскость земли под колёсами", default=False, update=_on_rest),
        "show_travel": BoolProperty(
            name="Show travel", description="Показывать круги верхнего и нижнего положения колёс", default=False, update=_on_rest),
        "look_mode": EnumProperty(
            name="Graphics", items=[
                ('STD', "Standard graphics", "ENV3/4/7/20: у каждого уровня своя env-карта и сила. До ENV7 мягкая euros86speca, от ENV7 резкая chrome_07"),
                ('CUSTOM', "Custom graphics", "Кастомная графика (car.fx): у всех материалов с ENV и у стёкол одно и то же отражение, сила по Френелю 0.075 + (1-N.V)^6")],
            default='STD'),
        "look_strength": FloatProperty(
            name="Reflection", description="Общий множитель силы отражения", default=1.0, min=0.0, max=4.0, precision=2),
        "look_info": StringProperty(default=""),
        "wheel_spin": BoolProperty(default=False),
        "wheel_steer": BoolProperty(default=False),
        "spin_kmh": FloatProperty(
            name="Speed", description="Скорость вращения колёс, км/ч: угловая скорость = скорость / радиус из vehicles.ide",
            default=30.0, min=0.0, max=400.0, precision=0, subtype='NONE'),
        "steer_angle": FloatProperty(default=0.0),      # градусы, меняется ползунками steer_1..steer_90
        "steer_time": FloatProperty(
            name="Steer time", description="Время поворота колёс от прямого положения до упора, секунды (меньше значит быстрее)",
            default=1.0, min=0.1, max=10.0, precision=2, unit='TIME'),
        "clearance_text": StringProperty(default=""),
        "status": StringProperty(default=""),
        "mf_hex": StringProperty(name="Model flags", description="Флаги модели в hex", update=_hex_update("mf")),
        "hf_hex": StringProperty(name="Handling flags", description="Флаги хендлинга в hex", update=_hex_update("hf")),
    }
    for bit, name, desc in MODEL_FLAGS:
        ann["mf_%d" % bit] = BoolProperty(name=name, description=desc, update=_flag_update("mf", bit))
    for bit, name, desc in HANDLING_FLAGS:
        ann["hf_%d" % bit] = BoolProperty(name=name, description=desc, update=_flag_update("hf", bit))
    for lock in range(1, STEER_MAX + 1):
        ann["steer_%d" % lock] = _steer_prop(lock)
    return type("VSIM_VehSimProps", (PropertyGroup,), {"__annotations__": ann})


VSIM_VehSimProps = _build_group()


# ---------------------------------------------------------------- поиск объектов

def _base(name):
    return re.sub(r"\.\d{3}$", "", name).lower()


def _find(scene, base_name):
    for obj in scene.objects:
        if _base(obj.name) == base_name:
            return obj
    return None


def _mesh_descendants(obj):
    out = []
    for ch in obj.children_recursive:
        if ch.type == 'MESH':
            out.append(ch)
    if obj.type == 'MESH':
        out.append(obj)
    return out


def _center_world(obj):
    pts = []
    for m in _mesh_descendants(obj):
        pts.extend(m.matrix_world @ Vector(c) for c in m.bound_box)
    if not pts:
        return None
    return sum(pts, Vector()) / len(pts)


# ---------------------------------------------------------------- превью колёс

_EXTRA_AXLE_RE = re.compile(r"^wheel_([lr])([fmb])(\d+)_dummy$")
_EXTRA_AXLE_OLD = {"wheel_lmf_dummy": True, "wheel_rmf_dummy": True,      # старые имена: = f1
                   "wheel_lr1_dummy": False, "wheel_rr1_dummy": False}    # = b1


def is_extra_axle(name):
    """Дамми доп. оси грузовика (vehaxles): wheel_[l|r][f|m|b]<номер>_dummy. Без номера это колёса самой игры"""
    return bool(_EXTRA_AXLE_RE.match(name)) or name in _EXTRA_AXLE_OLD


class _WheelDummies(dict):
    """Дамми колёс -> переднее ли колесо. Кроме основных, понимает доп. оси: f = переднее (руль), m и b = заднее"""
    def _extra(self, key):
        if not isinstance(key, str):
            return None
        m = _EXTRA_AXLE_RE.match(key)
        if m:
            return m.group(2) == "f"
        return _EXTRA_AXLE_OLD.get(key)

    def __contains__(self, key):
        return dict.__contains__(self, key) or self._extra(key) is not None

    def get(self, key, default=None):
        if dict.__contains__(self, key):
            return dict.__getitem__(self, key)
        v = self._extra(key)
        return default if v is None else v

    def __getitem__(self, key):
        v = self.get(key)
        if v is None:
            raise KeyError(key)
        return v


WHEEL_DUMMIES = _WheelDummies({
    "wheel_lf_dummy": True, "wheel_rf_dummy": True,
    "wheel_lb_dummy": False, "wheel_rb_dummy": False,
    "wheel_lr_dummy": False, "wheel_rr_dummy": False,
    "wheel_lm_dummy": False, "wheel_rm_dummy": False,      # средняя ось игры
})


def _dummy_of(obj):
    """Дамми колеса, внутри которого лежит объект, или None"""
    p = obj.parent
    while p is not None:
        if _base(p.name) in WHEEL_DUMMIES:
            return p
        p = p.parent
    return None


def _is_right(dummy):
    return re.match(r"wheel_r", _base(dummy.name)) is not None


HALF_TURN = "vsim_half_turn"       # пометка: левое колесо уже развёрнуто


def _half_turn(obj):
    """Поворот на 180° вокруг вертикали дамми, вместе со смещением колеса от его центра"""
    pinv = obj.matrix_parent_inverse
    loc, rot, _scale = (pinv.inverted_safe() @ Matrix.Rotation(math.pi, 4, 'Z') @ pinv
                        @ Matrix.LocRotScale(obj.location, obj.matrix_basis.to_quaternion(), None)).decompose()
    if obj.rotation_mode == 'QUATERNION':
        obj.rotation_quaternion = rot
    else:
        obj.rotation_euler = rot.to_euler(obj.rotation_mode)
    obj.location = loc


def turn_own_wheels(scene):
    """У части грузовиков узел wheel пустой, а в дамми лежат свои колёса wheel_lf, wheel_rf и т. д.
    Все они сделаны как правые, левые игра разворачивает. Повторный вызов уже развёрнутые не трогает"""
    if not any(o.type != 'MESH' and _base(o.name) == "wheel" for o in scene.objects):
        return
    for dummy in [o for o in scene.objects if _base(o.name) in WHEEL_DUMMIES and not _is_right(o)]:
        for obj in dummy.children:
            if obj.type == 'MESH' and "vsim_clone" not in obj and _base(obj.name).startswith("wheel_") and HALF_TURN not in obj:
                _half_turn(obj)
                obj[HALF_TURN] = True


def wheel_sources(scene):
    """Откуда брать колесо для пустых дамми: (вид, список мешей, правое ли исходное).
    1) шаблоны wheel и wheel_alpha вне дамми, как в DFF, 2) меши внутри любого дамми, 3) одиночный меш wheel* вне дамми"""
    templates = [o for o in scene.objects
                 if o.type == 'MESH' and "vsim_clone" not in o and re.match(r"^wheel(_alpha)?$", _base(o.name))
                 and _dummy_of(o) is None]
    if templates:
        return "template", templates, False
    for dummy in sorted([o for o in scene.objects if _base(o.name) in WHEEL_DUMMIES], key=lambda o: o.name):
        meshes = [m for m in dummy.children_recursive if m.type == 'MESH' and "vsim_clone" not in m]
        if meshes:
            return "dummy", meshes, _is_right(dummy)
    loose = [o for o in scene.objects
             if o.type == 'MESH' and "vsim_clone" not in o and _base(o.name).startswith("wheel")
             and not any(k in _base(o.name) for k in ("vlo", "dam", "col", "dummy")) and _dummy_of(o) is None]
    if loose:
        return "loose", loose[:1], False
    return None, [], False


def ensure_wheel_clones(scene):
    """Как в игре: на каждое дамми колеса без меша ставится копия колеса. Возвращает (число копий, имена источников)"""
    kind, sources, src_right = wheel_sources(scene)
    if not sources:
        return 0, ""
    created = 0
    for dummy in [o for o in scene.objects if _base(o.name) in WHEEL_DUMMIES]:
        if any(m.type == 'MESH' and TWIN not in m for m in dummy.children_recursive):
            continue
        right = _is_right(dummy)
        flip = math.pi if (right != src_right) else 0.0
        cols = dummy.users_collection or [scene.collection]
        for src in sources:
            clone = bpy.data.objects.new("VSIM_%s_%s" % (_base(src.name), _base(dummy.name)), src.data)
            for col in cols:
                col.objects.link(clone)
            clone.parent = dummy
            clone.matrix_parent_inverse = Matrix.Identity(4)
            if kind == "dummy" and src.parent is not None and _base(src.parent.name) in WHEEL_DUMMIES:
                # берём родную позу источника, без добавок развала и посадки: их apply_wheels наложит заново
                clone.location = Vector(src["vsim_rest_loc"]) if "vsim_rest_loc" in src else src.location
                roty = src["vsim_rest_roty"] if "vsim_rest_roty" in src else src.rotation_euler.y
                clone.rotation_euler = (src.rotation_euler.x, roty, src.rotation_euler.z + flip)
            else:
                clone.location = (0.0, 0.0, 0.0)
                clone.rotation_euler = (0.0, 0.0, flip)
            clone.scale = src.scale
            clone["vsim_clone"] = True
            for slot_src, slot_dst in zip(src.material_slots, clone.material_slots):
                slot_dst.link = slot_src.link
            created += 1
    if kind in ("template", "loose"):
        for src in sources:
            if not src.hide_get():
                src["vsim_hidden"] = True
                src.hide_set(True)
    return created, ", ".join(o.name for o in sources[:3])


def remove_wheel_clones(scene):
    n = 0
    for obj in list(bpy.data.objects):
        if "vsim_clone" in obj:
            bpy.data.objects.remove(obj, do_unlink=True)
            n += 1
    for obj in scene.objects:
        if "vsim_hidden" in obj:
            obj.hide_set(False)
            del obj["vsim_hidden"]
        if "vsim_stock_hidden" in obj:
            if bpy.context.view_layer.objects.get(obj.name) is obj:     # в исключённой коллекции hide_set падает
                obj.hide_set(False)
            del obj["vsim_stock_hidden"]
    return n


TWIN = "vsim_twin"      # второе заднее колесо по флагу DOUBLE_RWHEELS


def sync_twins(scene, on):
    """DOUBLE_RWHEELS, как в CVehicleModelInfo::PreprocessHierarchy: у копий колеса на задних и средних дамми игры
    появляется вторая, сдвинутая внутрь на 0.2875 * масштаб по ширине. Колёса, которые лежат в модели сами,
    тюнинг-диски и доп. оси vehaxles игра и плагин не сдваивают"""
    old = {o.name: o for o in scene.objects if TWIN in o}
    if on:
        for obj, front in wheel_meshes(scene):
            dummy = _dummy_of(obj)
            if front or "vsim_clone" not in obj or obj.name.startswith("VSIM_tune_") or is_extra_axle(_base(dummy.name)):
                continue
            name = "VSIM_twin_" + obj.name[len("VSIM_"):]
            twin = old.pop(name, None)
            if twin is None:
                twin = bpy.data.objects.new(name, obj.data)
                for col in (obj.users_collection or [scene.collection]):
                    col.objects.link(twin)
                twin.parent = obj.parent
                twin["vsim_clone"] = True
                twin[TWIN] = True
            for slot_src, slot_dst in zip(obj.material_slots, twin.material_slots):
                slot_dst.link = slot_src.link
                if slot_src.link == 'OBJECT':
                    slot_dst.material = slot_src.material
            twin.matrix_parent_inverse = obj.matrix_parent_inverse.copy()
            twin.rotation_mode = obj.rotation_mode
            axle = obj.matrix_basis.to_quaternion() @ Vector((1.0, 0.0, 0.0))     # сдвиг вдоль оси, вместе с развалом
            if (axle.x > 0.0) == _is_right(dummy):
                axle.negate()
            twin.matrix_basis = Matrix.Translation(axle * (DOUBLE_WHEEL_SHIFT * abs(obj.scale.x))) @ obj.matrix_basis
    for obj in old.values():
        bpy.data.objects.remove(obj, do_unlink=True)


def wheel_meshes(scene, twins=False):
    """Меши, лежащие внутри дамми колёс: список (меш, это переднее колесо). Вторые задние колёса только с twins"""
    out, seen = [], set()
    for obj in scene.objects:
        front = WHEEL_DUMMIES.get(_base(obj.name))
        if front is None:
            continue
        for m in _mesh_descendants(obj):
            if m.name not in seen and "vsim_stock_hidden" not in m and (twins or TWIN not in m):
                seen.add(m.name)
                out.append((m, front))
    return out


def clean_car_extras(scene):
    """Удаляет из сцены коллизию, лоды (_vlo, _lod) и повреждённые части (_dam). Возвращает (коллизия, лоды, повреждения)"""
    kinds = {"col": [], "lod": [], "dam": []}
    for obj in scene.objects:
        if "vsim_part" in obj or "vsim_clone" in obj or obj.name.startswith("VSIM_"):
            continue
        n = _base(obj.name).lower()
        in_col = any("collision" in c.name.lower() for c in obj.users_collection)
        dff = getattr(obj, "dff", None)
        if in_col or (dff is not None and getattr(dff, "type", "") == 'COL'):
            kinds["col"].append(obj)
        elif obj.type == 'MESH' and n not in WHEEL_DUMMIES:
            if "_vlo" in n or "_lod" in n:
                kinds["lod"].append(obj)
            elif "_dam" in n:
                kinds["dam"].append(obj)
    for lst in kinds.values():
        for obj in lst:
            data = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if isinstance(data, bpy.types.Mesh) and data.users == 0:
                bpy.data.meshes.remove(data)
    return len(kinds["col"]), len(kinds["lod"]), len(kinds["dam"])


class VSIM_OT_vs_load(Operator):
    bl_idname = "vsim.vs_load"
    bl_label = "Load car"
    bl_description = "Подготовить машину, импортированную вручную: колёса, текстуры, фары. Машина узнаётся по имени DFF"
    bl_options = {'REGISTER', 'UNDO'}

    detect: BoolProperty(default=False, options={'SKIP_SAVE', 'HIDDEN'},
                         description="Искать машину в сцене, а не брать прошлую")

    def execute(self, context):
        vs = context.scene.vsim
        try:
            hp, ip = resolve_game_files(vs)
            if not hp or not ip:
                self.report({'ERROR'}, "Не нашёл %s в папке игры %s. Укажи папку в настройках аддона" % (
                    "handling.cfg" if not hp else "vehicles.ide", game_dir()))
                return {'CANCELLED'}
            n_h, n_i = load_files(hp, ip)
        except OSError as e:
            self.report({'ERROR'}, "Не удалось прочитать файлы: %s" % e)
            return {'CANCELLED'}
        from . import carload, carmgr, colors, game_textures, plates, tint, transparency
        carload.remove_leftovers(context.scene)
        car = carload.current_car(context)
        name, by_query = vs.car_name.strip().lower(), False
        if self.detect or not name:
            name, by_query = carload.detect_name(context, car)
            if not name:
                self.report({'ERROR'}, "Не нашёл машину в сцене. Импортируй DFF или впиши ID в поле ID or DFF name и нажми Import car")
                return {'CANCELLED'}
        same = name == vs.car_name and any(o.get(carload.MODEL) == name for o in (car.objects if car else context.scene.objects))
        if not same:
            carload.reset(context.scene)        # ничего от прошлой машины: ни строк, ни винила, ни дисков
        vs.query_typed = False
        vs.car_name = name
        ide = _DB["ide"].get(name)
        parts = [p.strip() for p in ide.split(",")] if ide else []
        hline = _DB["handling"].get(parts[4].upper()) if parts else None
        problem = ""
        if ide is None:
            problem = "Машины %s нет в vehicles.ide" % name
        elif hline is None:
            problem = "Handling %s не найден в handling.cfg" % parts[4]
        if not problem or not same:             # у неизвестной машины строки могли вставить руками, их не стираем
            _BUSY[0] = True
            try:
                vs.ide_line = ide or ""
                vs.handling_line = hline or ""
                sc = get_ide_scales(ide) if ide else None
                if sc:
                    vs.front_scale, vs.rear_scale = sc
            finally:
                _BUSY[0] = False
        carload.mark(context.scene, car, name)
        sync_ui(vs)
        vs.status = problem or "%s: handling %s, ID %s" % (name, parts[4], parts[0])
        n_col, n_lod, n_dam = clean_car_extras(context.scene)
        if n_col or n_lod or n_dam:
            self.report({'INFO'}, "Удалено: коллизия %d, лоды %d, повреждения %d" % (n_col, n_lod, n_dam))
        if vs.auto_wheels:
            level, msg = apply_wheels(context)
            self.report({level}, msg)
        if game_textures.enabled():
            game_textures.fill()    # модель могли импортировать раньше, чем указали папку игры
        transparency.apply()
        hl_apply(context.scene)     # линзы vehiclelights128 без окраски маркерным цветом
        colors.apply(context.scene)
        tint.sync(context.scene)
        carmgr.convert_new(context.scene)
        plates.apply(context.scene)
        if not any(o.name.startswith("VSIM_tune_") for o in context.scene.objects):
            context.scene.vsim_cm.wheel = 0     # машину с диском удалили руками
        others = [c.name for c in carload.scene_cars(context.scene) if car is not None and c.root is not car.root]
        if problem:
            self.report({'WARNING'}, "%s. Колёса оставлены как в модели, остальное работает" % problem)
        elif by_query:
            self.report({'INFO'}, "Машина взята из поля ID or DFF name: %s" % name)
        if others:
            self.report({'WARNING'}, "В сцене есть ещё машина: %s. Удали её, иначе колёса и цвета меняются у обеих" % ", ".join(others))
        return {'FINISHED'}


class VSIM_OT_vs_copy(Operator):
    bl_idname = "vsim.vs_copy"
    bl_label = "Copy line"
    bl_description = "Скопировать строку в буфер обмена"
    which: StringProperty(default="handling")

    def execute(self, context):
        vs = context.scene.vsim
        text = vs.handling_line if self.which == "handling" else vs.ide_line
        if not text:
            self.report({'WARNING'}, "Строка пустая, сначала нажми Load car")
            return {'CANCELLED'}
        context.window_manager.clipboard = text
        self.report({'INFO'}, "Строка %s скопирована" % self.which)
        return {'FINISHED'}


class VSIM_OT_vs_paste(Operator):
    bl_idname = "vsim.vs_paste"
    bl_label = "Paste line"
    bl_description = "Вставить строку из буфера обмена"
    bl_options = {'REGISTER', 'UNDO'}
    which: StringProperty(default="handling")

    def execute(self, context):
        vs = context.scene.vsim
        lines = [l for l in context.window_manager.clipboard.splitlines() if l.strip()]
        if not lines:
            self.report({'WARNING'}, "Буфер обмена пуст")
            return {'CANCELLED'}
        line = lines[0]
        if self.which == "handling":
            if get_flags(line) is None:
                self.report({'ERROR'}, "Это не похоже на строку handling.cfg (нужно минимум %d значений, флаги в hex)" % H_MIN_TOKENS)
                return {'CANCELLED'}
            vs.handling_line = line
        else:
            if get_ide_scales(line) is None:
                self.report({'ERROR'}, "Это не похоже на строку vehicles.ide")
                return {'CANCELLED'}
            vs.ide_line = line
        return {'FINISHED'}


BODY_SKIP = ("wheel", "vlo", "dam", "col", "shadow", "vsim", "dummy", "alpha_dmg")


def _body_lowest_z(scene, wheel_objs):
    """Самая нижняя точка видимых мешей кузова в мировых координатах или None"""
    import numpy as np
    skip = {o.name for o in wheel_objs}
    low = None
    for obj in scene.objects:
        if obj.type != 'MESH' or obj.name in skip or "vsim_clone" in obj or "vsim_ground" in obj:
            continue
        n = _base(obj.name)
        if any(k in n for k in BODY_SKIP) or obj.hide_get() or obj.hide_viewport:
            continue
        if any("collision" in c.name.lower() for c in obj.users_collection):
            continue
        p, inside = obj.parent, False
        while p is not None:
            if _base(p.name) in WHEEL_DUMMIES:
                inside = True
                break
            p = p.parent
        if inside or not len(obj.data.vertices):
            continue
        co = np.empty(len(obj.data.vertices) * 3, dtype=np.float32)
        obj.data.vertices.foreach_get("co", co)
        co = co.reshape(-1, 3)
        mw = np.array(obj.matrix_world, dtype=np.float32)
        z = co @ mw[2, :3] + mw[2, 3]
        zmin = float(z.min())
        low = zmin if low is None else min(low, zmin)
    return low


def _remove_helpers(prefix):
    for obj in list(bpy.data.objects):
        if obj.name.startswith(prefix) and "vsim_helper" in obj:
            data = obj.data
            bpy.data.objects.remove(obj, do_unlink=True)
            if data is not None and getattr(data, "users", 1) == 0:
                bpy.data.meshes.remove(data)


def _top_parent(obj):
    while obj.parent is not None:
        obj = obj.parent
    return obj


def restore_root_pose(scene):
    """Вернуть машине позу, которая была до посадки на землю"""
    for obj in scene.objects:
        if "vsim_root_rest" in obj:
            vals = list(obj["vsim_root_rest"])
            obj.matrix_world = Matrix([vals[0:4], vals[4:8], vals[8:12], vals[12:16]])
            del obj["vsim_root_rest"]


def snap_to_ground(context, wheels):
    """Ставит машину колёсами на землю z=0: сдвиг по высоте и наклон вперёд-назад и вбок.
    Возвращает текст для сообщения"""
    import numpy as np
    if not wheels:
        return ""
    roots = {_top_parent(w).name: _top_parent(w) for w, _f in wheels}
    if len(roots) != 1:
        return "Не смог посадить на землю: у колёс разные корневые объекты"
    root = next(iter(roots.values()))
    if "vsim_root_rest" not in root:
        root["vsim_root_rest"] = [v for row in root.matrix_world for v in row]
    resid = 0.0
    for _ in range(3):
        context.view_layer.update()
        pts = []
        for obj, _front in wheels:
            bb = [Vector(c) for c in obj.bound_box]
            ctr = obj.matrix_world @ (sum(bb, Vector()) / 8.0)
            dims = [max(c[i] for c in bb) - min(c[i] for c in bb) for i in range(3)]
            sc = obj.matrix_world.to_scale()
            radius = max(dims[1] * abs(sc.y), dims[2] * abs(sc.z)) / 2.0
            pts.append((ctr, radius))
        px = sum(p[0].x for p in pts) / len(pts)
        py = sum(p[0].y for p in pts) / len(pts)
        A = np.array([[c.y - py, -(c.x - px), 1.0] for c, _r in pts])
        y = np.array([r - c.z for c, r in pts])
        sol, *_ = np.linalg.lstsq(A, y, rcond=None)
        a, b, h = (float(v) for v in sol)
        resid = float(np.abs(A @ sol - y).max())
        piv = Matrix.Translation((px, py, 0.0))
        delta = (Matrix.Translation((0.0, 0.0, h)) @ piv @ Matrix.Rotation(a, 4, 'X')
                 @ Matrix.Rotation(b, 4, 'Y') @ piv.inverted())
        root.matrix_world = delta @ root.matrix_world
    context.view_layer.update()
    return "Машина на земле, остаточный перекос колёс %.3f м" % resid


def update_ground(context, wheels):
    """Плоскость земли под колёсами, клиренс и круги хода подвески"""
    vs = context.scene.vsim
    scene = context.scene
    context.view_layer.update()
    flags = get_flags(vs.handling_line)
    su = get_susp(vs.handling_line)
    vs.clearance_text = ""
    _remove_helpers("VSIM_ground")
    _remove_helpers("VSIM_travel")
    if not wheels:
        return
    grounds, cx, cy = [], 0.0, 0.0
    for obj, front in wheels:
        bb = [Vector(c) for c in obj.bound_box]
        ctr = obj.matrix_world @ (sum(bb, Vector()) / 8.0)
        dims = [max(c[i] for c in bb) - min(c[i] for c in bb) for i in range(3)]
        sc = obj.matrix_world.to_scale()
        radius = max(dims[1] * abs(sc.y), dims[2] * abs(sc.z)) / 2.0
        grounds.append(ctr.z - radius)
        cx += ctr.x
        cy += ctr.y
    g = sum(grounds) / len(grounds)
    cx /= len(wheels)
    cy /= len(wheels)
    skew = max(grounds) - min(grounds)
    low = _body_lowest_z(scene, [w for w, _f in wheels])
    parts = []
    if low is not None:
        parts.append("Клиренс кузова %.3f м" % (low - g))
    if skew > 0.005:
        parts.append("перекос между осями %.3f м" % skew)
    vs.clearance_text = ", ".join(parts)
    if vs.show_ground:
        me = bpy.data.meshes.new("VSIM_ground")
        h = 4.0
        me.from_pydata([(-h, -h, 0), (h, -h, 0), (h, h, 0), (-h, h, 0)], [], [(0, 1, 2, 3)])
        gnd = bpy.data.objects.new("VSIM_ground", me)
        gnd.location = (cx, cy, g)
        gnd.display_type = 'WIRE'
        gnd.hide_render = True
        gnd.hide_select = True
        gnd["vsim_helper"] = True
        gnd["vsim_ground"] = True
        scene.collection.objects.link(gnd)
    if vs.show_travel and su:
        for dummy in [o for o in scene.objects if _base(o.name) in WHEEL_DUMMIES]:
            front = WHEEL_DUMMIES[_base(dummy.name)]
            size = vs.front_scale if front else vs.rear_scale
            for tag, dz in (("up", su[0]), ("low", su[1])):
                e = bpy.data.objects.new("VSIM_travel_%s_%s" % (tag, _base(dummy.name)), None)
                e.empty_display_type = 'CIRCLE'
                e.empty_display_size = size / 2.0
                scene.collection.objects.link(e)
                e.parent = dummy
                e.matrix_parent_inverse = Matrix.Identity(4)
                e.location = (0.0, 0.0, dz)
                e.rotation_euler = (0.0, math.pi / 2, 0.0)
                e["vsim_helper"] = True


def rest_offsets(context):
    """Смещение центра колеса от точки дамми в положении покоя (формулы из кода игры).
    Возвращает (dz передних, dz задних, текст) или None.
    z_rest = wp.z + U - S * max(0, 1 - c), S = U - Lw, c = 1 / (4F).
    Для разных осей c уточняется по Bias и центру масс (вывод из кода, в игре не измерялся)."""
    vs = context.scene.vsim
    su = get_susp(vs.handling_line)
    if su is None:
        return None
    upper, lower, bias, force = su
    span = upper - lower
    c0 = 1.0 / (4.0 * force) if force > 1e-6 else 99.0
    c_f = c_r = c0
    com_y = get_tok(vs.handling_line, 5, float)
    fy, ry = [], []
    for obj in context.scene.objects:
        front = WHEEL_DUMMIES.get(_base(obj.name))
        if front is None or is_extra_axle(_base(obj.name)) or _base(obj.name) in ("wheel_lm_dummy", "wheel_rm_dummy"):
            continue       # доп. оси только визуал: физика по основным колёсам
        root = _top_parent(obj)
        y = (root.matrix_world.inverted() @ obj.matrix_world.translation).y
        (fy if front else ry).append(y)
    note = ""
    if fy and ry and com_y is not None and 0.0 < bias < 1.0:
        d_f = sum(fy) / len(fy) - com_y
        d_r = com_y - sum(ry) / len(ry)
        if d_f > 1e-3 and d_r > 1e-3:
            c_f = c0 * d_r / ((d_f + d_r) * bias)
            c_r = c0 * d_f / ((d_f + d_r) * (1.0 - bias))
            note = "по Bias и центру масс"
    dz_f = upper - span * max(0.0, 1.0 - c_f)
    dz_r = upper - span * max(0.0, 1.0 - c_r)
    text = "Подвеска в покое: перед %+.3f м, зад %+.3f м от точки дамми%s" % (
        dz_f, dz_r, " (%s)" % note if note else "")
    return dz_f, dz_r, text


CAMBER_SIGN = 1.0   # знак развала: в спецификации сказано подобрать по виду, при обратном наклоне поставить -1.0


def apply_camber(context, wheels, rest_pose):
    """Развал колёс по формуле из кода игры: angle = asin(-rhs * offset),
    offset = z_колеса_в_покое + H_перед - R_оси. У передних колёс в покое offset = 0,
    у задних он зависит от разницы посадки осей (Bias, дамми, радиус). Возвращает текст"""
    vs = context.scene.vsim
    flags = get_flags(vs.handling_line)
    if flags is None:
        return ""
    mf, hf = flags
    infos = []
    for obj, front in wheels:
        if obj.rotation_mode == 'QUATERNION':
            # DragonFF кладёт часть объектов в кватернионы: переводим в углы без изменения позы, иначе у такого колеса не будет развала
            obj.rotation_euler = obj.rotation_quaternion.to_euler('XYZ')
            obj.rotation_mode = 'XYZ'
        elif obj.rotation_mode != 'XYZ':
            continue
        dummy = _dummy_of(obj)
        if dummy is None:
            continue
        root = _top_parent(dummy)
        wp_z = (root.matrix_world.inverted() @ dummy.matrix_world.translation).z
        infos.append((obj, front, dummy, wp_z))
    for obj, _f, _d, _z in infos:
        if "vsim_rest_roty" not in obj:
            obj["vsim_rest_roty"] = obj.rotation_euler.y
    if not rest_pose or not infos:
        for obj, _f, _d, _z in infos:
            obj.rotation_euler.y = obj["vsim_rest_roty"]
        return ""
    dz = {True: rest_pose[0], False: rest_pose[1]}
    rad = {True: vs.front_scale * 0.5, False: vs.rear_scale * 0.5}
    ref = next((i for i in infos if i[1] and _base(i[2].name) == "wheel_lf_dummy"), None) or \
        next((i for i in infos if i[1]), None)
    if ref is None:
        return ""
    # H_front игра считает один раз по 1/(4F) (без Bias), а реальная посадка колёс зависит от Bias и центра масс:
    # из-за этой разницы у передних колёс появляется развал
    su = get_susp(vs.handling_line)
    if su is not None and su[3] > 1e-6:
        dz0 = su[0] - (su[0] - su[1]) * max(0.0, 1.0 - 1.0 / (4.0 * su[3]))
    else:
        dz0 = dz[True]
    h_front = rad[True] - (ref[3] + dz0)
    hydraulic = bool(hf & (1 << 17))
    notes = []
    for obj, front, dummy, wp_z in infos:
        bits = (16, 17, 19) if front else (20, 21, 23)
        notilt, solid, reverse = (bool(mf & (1 << b)) for b in bits)
        angle = 0.0
        if not (notilt or solid or hydraulic):
            rhs = 1.0 if _is_right(dummy) else -1.0
            offset = (wp_z + dz[front]) + h_front - rad[front]
            angle = math.asin(max(-1.0, min(1.0, -rhs * offset)))
            if reverse:
                angle = -angle
        flipped = abs(obj.rotation_euler.z) > 1.5
        obj.rotation_euler.y = obj["vsim_rest_roty"] + CAMBER_SIGN * angle * (-1.0 if flipped else 1.0)
        if abs(angle) > 1e-4:
            notes.append("%s %.1f°" % (_base(dummy.name).replace("wheel_", "").replace("_dummy", ""), math.degrees(angle)))
    return ("Развал: " + ", ".join(notes)) if notes else ""


def apply_wheels(context):
    result = _apply_wheels(context)
    steer_apply(context.scene)
    return result


def _model_wheel_sizes(vs, wheels):
    """Размер дисков для машины без строки vehicles.ide: диаметр штатных колёс её модели"""
    sizes = {}
    for obj, front in wheels:
        if obj.name.startswith("VSIM_tune_"):
            continue
        rest = obj["vsim_rest_scale"] if "vsim_rest_scale" in obj else obj.scale
        bb = [Vector(c) for c in obj.bound_box]
        dims = [(max(c[i] for c in bb) - min(c[i] for c in bb)) * abs(rest[i]) for i in (1, 2)]
        sizes[front] = max(sizes.get(front, 0.0), *dims)
    if not sizes or vs.ide_line:
        return
    busy, _BUSY[0] = _BUSY[0], True
    try:
        vs.front_scale = sizes.get(True) or sizes[False]
        vs.rear_scale = sizes.get(False) or sizes[True]
    finally:
        _BUSY[0] = busy


def _apply_wheels(context):
    """Масштабирует меши колёс по строкам handling и ide. Возвращает (уровень, сообщение)"""
    vs = context.scene.vsim
    spin_stop(context.scene)       # поза колёс возвращается к родной, потом пересчитывается
    flags = get_flags(vs.handling_line)
    known = flags is not None
    if not known:
        if not vs.car_name:
            return 'ERROR', "Сначала нажми Load car"
        flags = (0, 0)          # машины нет в файлах игры: штатные колёса остаются как в модели
    mult_f, mult_r = _wheel_mults(flags[1])
    rest_pose = rest_offsets(context) if vs.ground_snap else None
    restore_root_pose(context.scene)
    turn_own_wheels(context.scene)
    placed, src_names = ensure_wheel_clones(context.scene)
    wheels = wheel_meshes(context.scene)
    if not wheels:
        return 'WARNING', "Не нашёл меши внутри дамми колёс (wheel_lf_dummy, wheel_rf_dummy, wheel_lb_dummy, wheel_rb_dummy)"
    if not known:
        _model_wheel_sizes(vs, wheels)
    off_center = []
    front_names, rear_names = [], []
    for obj, front in wheels:
        if "vsim_rest_scale" not in obj:
            obj["vsim_rest_scale"] = list(obj.scale)
        rest = Vector(obj["vsim_rest_scale"])
        (front_names if front else rear_names).append(obj.name)
        size = vs.front_scale if front else vs.rear_scale
        mult = mult_f if front else mult_r
        bb = [Vector(c) for c in obj.bound_box]
        dims = [max(c[i] for c in bb) - min(c[i] for c in bb) for i in range(3)]
        diam = max(dims[1], dims[2]) or 1.0
        s = size / diam   # игра растягивает меш колеса до диаметра из vehicles.ide
        sx = math.copysign(1.0, rest.x or 1.0)
        sy = math.copysign(1.0, rest.y or 1.0)
        sz = math.copysign(1.0, rest.z or 1.0)
        if obj.name.startswith("VSIM_tune_") and obj.parent is not None:
            # лицевая сторона тюнинг-диска: переворот по чекбоксу
            obj.rotation_euler = (0.0, 0.0, math.pi if (_is_right(obj.parent) != vs.tune_flip) else 0.0)
        if obj.name.startswith("VSIM_tune_") and vs.tune_stretch:
            # тюнинг-диск: меш с диаметром ~1.0 м, масштаб как в игре: (множитель ширины * размер, размер, размер)
            wi = min(range(3), key=lambda i: dims[i])           # самая тонкая ось = ширина диска
            di = [i for i in range(3) if i != wi]
            dd = max(dims[i] for i in di) or 1.0
            sc = [size / dd] * 3
            # спек, строка про m_wheelScale: с тюнинг-колёсами m_wheelScale = wheelScaleFront, поэтому
            # fWidth = wheelScaleFront / (0.7 * m_wheelScale) = 1 / 0.7, масштаб (fWidth * размер, размер, размер)
            sc[wi] = size / dd * mult * (1.0 / STD_WHEEL_SCALE)
            obj.scale = (sx * sc[0], sy * sc[1], sz * sc[2])
        elif not known:
            obj.scale = rest
        else:
            # по коду игры у штатного колеса ширина (X) = wheelScale переда / 0.7, диаметр от этого не зависит
            obj.scale = (sx * s * mult * (vs.front_scale / STD_WHEEL_SCALE), sy * s, sz * s)
        if "vsim_rest_loc" not in obj:
            obj["vsim_rest_loc"] = list(obj.location)
        rest_dz = (rest_pose[0] if front else rest_pose[1]) if rest_pose else 0.0
        obj.location = Vector(obj["vsim_rest_loc"]) + Vector((0.0, 0.0, rest_dz))
        ctr = sum(bb, Vector()) / 8.0
        if ctr.length > 0.05 * max(dims[1], dims[2], 1e-6):
            off_center.append(obj.name)
    msg = "Колёса: front %s, rear %s. Ширина front x%.2f, rear x%.2f" % (
        ", ".join(front_names[:3]) or "нет", ", ".join(rear_names[:3]) or "нет", mult_f, mult_r)
    if placed:
        msg += ". Поставлено копий колеса: %d (источник: %s)" % (placed, src_names)
    camber_text = apply_camber(context, wheels, rest_pose or rest_offsets(context))
    if camber_text:
        msg += ". " + camber_text
    sync_twins(context.scene, bool(flags[0] & (1 << 29)))
    if vs.ground_snap:
        if rest_pose:
            msg += ". " + rest_pose[2]
        msg += ". " + snap_to_ground(context, wheels)
    update_ground(context, wheels)
    if vs.clearance_text:
        msg += ". " + vs.clearance_text
    if off_center:
        msg += ". Начало координат не в центре у: " + ", ".join(off_center[:4])
        return 'WARNING', msg
    return 'INFO', msg


class VSIM_OT_vs_wheels_apply(Operator):
    bl_idname = "vsim.vs_wheels_apply"
    bl_label = "Apply to wheels"
    bl_description = "Показать размер и ширину колёс по строкам handling и vehicles.ide, колёса масштабируются от начала координат меша"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        level, msg = apply_wheels(context)
        self.report({level}, msg)
        return {'CANCELLED'} if level == 'ERROR' else {'FINISHED'}


def _tune_clean(scene):
    """Убрать копии тюнинг-диска и вернуть стоковые колёса"""
    for obj in list(bpy.data.objects):
        if obj.name.startswith("VSIM_tune_") and "vsim_clone" in obj:
            bpy.data.objects.remove(obj, do_unlink=True)
    for obj in scene.objects:
        if "vsim_stock_hidden" in obj:
            if bpy.context.view_layer.objects.get(obj.name) is obj:     # в исключённой коллекции hide_set падает
                obj.hide_set(False)
            del obj["vsim_stock_hidden"]


def tuning_install(context):
    """Поставить тюнинг-диск из vs.tuning_path на все колёса. Возвращает (уровень, сообщение)"""
    scene = context.scene
    vs = scene.vsim
    spin_stop(scene)
    src, msg = import_tuning_wheel(context)
    if src is None:
        return 'ERROR', msg
    dummies = [o for o in scene.objects if _base(o.name) in WHEEL_DUMMIES]
    if not dummies:
        return 'ERROR', "Не нашёл дамми колёс (wheel_lf_dummy и остальные)"
    _tune_clean(scene)
    # стоковые колёса прячем: и копии этого аддона, и родные меши внутри дамми
    for obj in list(bpy.data.objects):
        if "vsim_clone" in obj:
            bpy.data.objects.remove(obj, do_unlink=True)
    for dummy in dummies:
        for m in dummy.children_recursive:
            if m.type == 'MESH' and m is not src and "vsim_stock_hidden" not in m:
                if not m.hide_get():
                    m["vsim_stock_hidden"] = True
                    m.hide_set(True)
    for dummy in dummies:
        right = _is_right(dummy)
        clone = bpy.data.objects.new("VSIM_tune_%s" % _base(dummy.name), src.data)
        for col in (dummy.users_collection or [scene.collection]):
            col.objects.link(clone)
        clone.parent = dummy
        clone.matrix_parent_inverse = Matrix.Identity(4)
        clone.location = (0.0, 0.0, 0.0)
        clone.rotation_euler = (0.0, 0.0, math.pi if (right != vs.tune_flip) else 0.0)
        clone.scale = (1.0, 1.0, 1.0)
        clone["vsim_clone"] = True
        for slot_src, slot_dst in zip(src.material_slots, clone.material_slots):
            slot_dst.link = slot_src.link
    if not src.hide_get():
        src["vsim_hidden"] = True
        src.hide_set(True)
    level, msg = apply_wheels(context)
    from . import carmgr, colors
    carmgr.convert_new(scene)
    colors.apply(scene)         # цвета Primary и Secondary из Car Manager ложатся и на новый диск
    return level, "Тюнинг-диск %s установлен. %s" % (src.name, msg)


def tuning_stock(context):
    spin_stop(context.scene)
    _tune_clean(context.scene)
    level, msg = apply_wheels(context)
    return level, "Стоковые колёса. " + msg


class VSIM_OT_vs_tuning_install(Operator):
    bl_idname = "vsim.vs_tuning_install"
    bl_label = "Install tuning wheels"
    bl_description = "Заменить колёса машины копиями тюнинг-диска, размер и ширина считаются как у обычных колёс"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        level, msg = tuning_install(context)
        self.report({level}, msg)
        return {'CANCELLED'} if level == 'ERROR' else {'FINISHED'}


class VSIM_OT_vs_tuning_stock(Operator):
    bl_idname = "vsim.vs_tuning_stock"
    bl_label = "Stock wheels"
    bl_description = "Убрать тюнинг-диски и вернуть обычные колёса машины"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        level, msg = tuning_stock(context)
        self.report({level}, msg)
        return {'FINISHED'}


def import_tuning_wheel(context):
    """Импорт DFF диска по пути vs.tuning_path. Если этот файл уже импортирован, берёт готовый меш.
    Возвращает (меш или None, сообщение)"""
    import os
    vs = context.scene.vsim
    wd = wheels_dir(game_dir())
    path = os.path.join(wd, TUNING_WHEEL + ".dff") if wd and os.path.isfile(os.path.join(wd, TUNING_WHEEL + ".dff")) else resolve_wheel_file(TUNING_WHEEL)
    if not path:
        return None, "Не нашёл файл диска %s.dff в папке игры %s" % (TUNING_WHEEL, game_dir())
    key = os.path.normcase(os.path.abspath(path))
    for o in bpy.data.objects:
        if o.type == 'MESH' and o.get("vsim_tune_src") == key:
            vs.tuning_wheel = o
            return o, "Диск %s уже загружен" % os.path.basename(path)
    before = set(bpy.data.objects.keys())
    before_mats = set(bpy.data.materials.keys())
    before_imgs = set(bpy.data.images.keys())
    try:
        bpy.ops.import_scene.dff(filepath=path)
    except Exception as e:
        return None, "Не удалось импортировать через DragonFF: %s" % e
    new = [bpy.data.objects[n] for n in bpy.data.objects.keys() if n not in before]
    from . import carmgr, game_textures, transparency
    carmgr.dedupe_materials(new, before_mats, before_imgs)
    if game_textures.enabled():
        game_textures.fill()
    transparency.apply()
    meshes = [o for o in new if o.type == 'MESH']
    if not meshes:
        return None, "В %s нет мешей" % os.path.basename(path)
    pick = next((m for m in meshes if _base(m.name).startswith("wheel")), meshes[0])
    pick["vsim_tune_src"] = key
    # импортированный диск не должен торчать в сцене, прячем его
    pick["vsim_hidden"] = True
    pick.hide_set(True)
    vs.tuning_wheel = pick
    return pick, "Загружен %s" % os.path.basename(path)


class VSIM_OT_vs_tuning_import(Operator):
    bl_idname = "vsim.vs_tuning_import"
    bl_label = "Load wheel"
    bl_description = "Загрузить DFF диска по указанному пути"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        pick, msg = import_tuning_wheel(context)
        if pick is None:
            self.report({'ERROR'}, msg)
            return {'CANCELLED'}
        self.report({'INFO'}, msg + ", меш " + pick.name)
        return {'FINISHED'}


SEAT_LHD = 0.44   # самое частое значение в handling.cfg (197 машин)
SEAT_RHD = 1.0    # у праворульных ЖДМ-машин


class VSIM_OT_vs_seat_preset(Operator):
    bl_idname = "vsim.vs_seat_preset"
    bl_label = "Seat offset preset"
    bl_description = "Поставить типичное смещение посадки: LHD (левый руль) 0.44, RHD (правый руль) 1.0"
    bl_options = {'REGISTER', 'UNDO'}

    side: StringProperty(default="LHD")

    def execute(self, context):
        context.scene.vsim.seat_offset = SEAT_RHD if self.side == "RHD" else SEAT_LHD
        return {'FINISHED'}


class VSIM_OT_vs_wheels_reset(Operator):
    bl_idname = "vsim.vs_wheels_reset"
    bl_label = "Reset wheels"
    bl_description = "Вернуть колёсам масштаб, который был до превью, и убрать поставленные копии колеса"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        n = 0
        for obj in context.scene.objects:
            if "vsim_rest_loc" in obj:
                obj.location = Vector(obj["vsim_rest_loc"])
                del obj["vsim_rest_loc"]
            if "vsim_rest_roty" in obj:
                obj.rotation_euler.y = obj["vsim_rest_roty"]
                del obj["vsim_rest_roty"]
            if "vsim_rest_scale" in obj:
                obj.scale = Vector(obj["vsim_rest_scale"])
                del obj["vsim_rest_scale"]
                n += 1
            if HALF_TURN in obj:
                _half_turn(obj)
                del obj[HALF_TURN]
        restore_root_pose(context.scene)
        _BUSY[0] = True
        try:
            context.scene.vsim.wheel_set = "STOCK"
        finally:
            _BUSY[0] = False
        removed = remove_wheel_clones(context.scene)
        _remove_helpers("VSIM_ground")
        _remove_helpers("VSIM_travel")
        context.scene.vsim.clearance_text = ""
        self.report({'INFO'}, "Возвращено колёс: %d, удалено копий: %d" % (n, removed))
        return {'FINISHED'}


# ---------------------------------------------------------------- открытие дверей, капота, багажника

DOOR_RE = re.compile(r"door_[lr][a-z0-9_]*_dummy$")      # door_lf_dummy, door_rr_dummy и дополнительные пары: door_lm_dummy и подобные


def door_names(scene):
    """Имена дамми всех дверей машины, сколько бы пар ни было. Дверь внутри другой двери открывается вместе с ней"""
    out = []
    for obj in scene.objects:
        name = _base(obj.name)
        if name in out or not DOOR_RE.match(name):
            continue
        up = obj.parent
        while up is not None and not DOOR_RE.match(_base(up.name)):
            up = up.parent
        if up is None:
            out.append(name)
    return out


GROUPS = (("doors", "Doors"), ("bonnet", "Bonnet"), ("boot", "Boot"))


def part_specs(scene, mf):
    """Список (имя фрейма, угол в радианах, ось, вид, группа) по флагам модели.
    Капот и багажник крутятся по таблице из реверса: знак угла берётся из флага, а не из геометрии.
    Двери: сторона открытия выбирается по положению дамми"""
    specs = []
    door_angle = math.radians(90 if mf & 2 else 72)
    if not mf & (1 << 8):
        for n in door_names(scene):
            ang = math.radians(90) if (mf & 1 and n.startswith(("door_lr", "door_rr"))) else door_angle
            specs.append((n, ang, 'Z', 'door', 'doors'))
    bonnet = -54.0 if mf & (1 << 4) else 54.0
    specs.append(("bonnet_dummy", math.radians(bonnet), 'X', 'fixed', 'bonnet'))
    if not mf & (1 << 7):
        if mf & (1 << 6):
            boot = 90.0
        elif mf & (1 << 5):
            boot = -72.0
        else:
            boot = -54.0
        specs.append(("boot_dummy", math.radians(boot), 'X', 'fixed', 'boot'))
    return specs


def angle_text(mf, group):
    """Подпись с углом и флагом, из-за которого он такой"""
    if group == "doors":
        if mf & (1 << 8):
            return "нет дверей (NO_DOORS)"
        if mf & 2:
            return "90° (IS_BUS)"
        if mf & 1:
            return "передние 72°, задние 90° (IS_VAN)"
        return "72° (по умолчанию)"
    if group == "bonnet":
        return "-54° (REVERSE_BONNET)" if mf & (1 << 4) else "+54° (по умолчанию)"
    if mf & (1 << 7):
        return "не открывается (NOSWING_BOOT)"
    if mf & (1 << 6):
        return "+90° (TAILGATE_BOOT)"
    if mf & (1 << 5):
        return "-72° (HANGING_BOOT)"
    return "-54° (по умолчанию)"


def hinge_hint(scene, mf):
    """Подсказка, если положение петли капота или багажника не сходится с флагом"""
    obj = _find(scene, "bonnet_dummy")
    if obj is not None:
        ctr = _center_world(obj)
        if ctr is not None:
            hinge_front = ctr.y < obj.matrix_world.translation.y      # центр капота позади петли
            if hinge_front and not mf & (1 << 4):
                return "Петля капота спереди, а флага REVERSE_BONNET нет"
            if not hinge_front and mf & (1 << 4):
                return "Флаг REVERSE_BONNET стоит, а петля капота сзади"
    boot = _find(scene, "boot_dummy")
    if boot is not None and not mf & (1 << 7):
        ctr = _center_world(boot)
        if ctr is not None:
            dz = ctr.z - boot.matrix_world.translation.z
            if mf & (1 << 5) and dz > 0.05:
                return "HANGING_BOOT: петля багажника должна быть сверху"
            if mf & (1 << 6) and dz < -0.05:
                return "TAILGATE_BOOT: петля багажника должна быть снизу"
    return ""


def _car_center(scene):
    pts = []
    for n in ("wheel_lf_dummy", "wheel_rf_dummy", "wheel_lb_dummy", "wheel_rb_dummy"):
        o = _find(scene, n)
        if o:
            pts.append(o.matrix_world.translation.copy())
    if pts:
        return sum(pts, Vector()) / len(pts)
    o = _find(scene, "chassis_dummy")
    return o.matrix_world.translation.copy() if o else Vector()


def _best_sign(obj, ang, axis, kind, car_c):
    if kind == 'fixed':
        return 1.0
    ctr = _center_world(obj)
    if ctr is None:
        return 1.0
    mw = obj.matrix_world
    inv = mw.inverted_safe()
    side = -1.0 if re.match(r"door_l", _base(obj.name)) else 1.0
    if kind == 'door' and abs(mw.translation.x - car_c.x) > 1e-4:
        side = 1.0 if mw.translation.x > car_c.x else -1.0

    def score(sign):
        p = mw @ Matrix.Rotation(sign * ang, 4, axis) @ inv @ ctr
        if kind == 'door':
            return (p.x - car_c.x) * side
        return p.z if kind == 'up' else -p.z

    return 1.0 if score(1.0) >= score(-1.0) else -1.0


def _clear_pose(scene):
    for obj in scene.objects:
        if "vsim_rest" in obj:
            r = obj["vsim_rest"]
            obj.matrix_basis = Matrix([r[0:4], r[4:8], r[8:12], r[12:16]])
            del obj["vsim_rest"]


def _amounts(vs):
    return {"doors": vs.open_doors, "bonnet": vs.open_bonnet, "boot": vs.open_boot}


def close_all(vs):
    vs.playing_group = ""
    vs.open_doors = 0.0
    vs.open_bonnet = 0.0
    vs.open_boot = 0.0


def apply_open(scene, vs):
    amounts = _amounts(vs)
    flags = get_flags(vs.handling_line)
    mf = flags[0] if flags else 0
    if not any(v > 0.0 for v in amounts.values()):
        if vs.pose_active:
            _clear_pose(scene)
            vs.pose_active = False
        return
    car_c = _car_center(scene)
    specs = part_specs(scene, mf)
    if not vs.pose_active:
        for name, ang, axis, kind, group in specs:
            obj = _find(scene, name)
            if obj is None or "vsim_rest" in obj:
                continue
            m = obj.matrix_basis
            obj["vsim_rest"] = [m[i][j] for i in range(4) for j in range(4)]
            obj["vsim_sign"] = _best_sign(obj, ang, axis, kind, car_c)
        vs.pose_active = True
    for name, ang, axis, kind, group in specs:
        obj = _find(scene, name)
        if obj is None or "vsim_rest" not in obj:
            continue
        r = obj["vsim_rest"]
        rest = Matrix([r[0:4], r[4:8], r[8:12], r[12:16]])
        obj.matrix_basis = rest @ Matrix.Rotation(obj["vsim_sign"] * ang * amounts[group], 4, axis)


_PLAY = {"scene": None, "dir": 1.0, "last": 0.0}


# ---------------------------------------------------------------- фары (vehiclelights128)

HL_MARKERS = (            # маркерные цвета линз в DFF, как их ищет игра: FL, FR, RL, RR
    ("FL", (1.0, 0.43, 0.0)),       # наш DragonFF переводит цвет в линейный
    ("FR", (0.0, 1.0, 0.58)),
    ("RL", (0.49, 1.0, 0.0)),
    ("RR", (1.0, 0.05, 0.0)),
    ("FL", (1.0, 0.686, 0.0)),      # обычный DragonFF с GitHub оставляет цвет как в файле: 255,175,0 и т.д.
    ("FR", (0.0, 1.0, 0.784)),
    ("RL", (0.725, 1.0, 0.0)),
    ("RR", (1.0, 0.235, 0.0)),
)
HL_ON_TEX = "vehiclelightson128"      # текстура включённых фар, лежит в CustomSAA2/vehicle.txd
HL_ON_NODE = "VSIM_HL_ON"
HL_OLD_NODES = ("VSIM_HL_DIFF", "VSIM_HL_TINT", "VSIM_HL_EMIT", "VSIM_HL_ADD", "VSIM_HL_TRANSP", "VSIM_HL_ALPHA", "VSIM_HL_MIX", "VSIM_HL_COLOR")


def _hl_materials(scene):
    """[(материал, узел текстуры)] с текстурой vehiclelights*"""
    out, seen = [], set()
    for obj in scene.objects:
        if obj.type != 'MESH':
            continue
        for slot in obj.material_slots:
            mat = slot.material
            if mat is None or mat.name in seen or not mat.use_nodes or mat.node_tree is None:
                continue
            seen.add(mat.name)
            for node in mat.node_tree.nodes:
                if node.type == 'TEX_IMAGE' and node.image is not None and node.name != HL_ON_NODE:
                    stem = os.path.splitext(node.image.name)[0].lower().split(".")[0]
                    if stem.startswith("vehiclelights"):
                        out.append((mat, node))
                        break
    return out


def _hl_tag(mat):
    """Метка линзы по маркерному цвету: FL, FR, RL, RR или None"""
    node = mat.node_tree.nodes.get("DragonFF_BaseColorConst")
    c = tuple(node.outputs[0].default_value[:3]) if node is not None else tuple(mat.diffuse_color[:3])
    for tag, marker in HL_MARKERS:
        if max(abs(c[i] - marker[i]) for i in range(3)) < 0.06:
            return tag
    return None


def _hl_on_image():
    """Картинка vehiclelightson128 из CustomSAA2/vehicle.txd или None"""
    from . import carmgr
    path = carmgr._game_find("vehicle.txd", ("CustomSAA2",), ("game", "CustomSAA2"))
    if path is None:
        return None
    key = "VSIMPJ_%s_%s" % (os.path.basename(path), HL_ON_TEX)
    if key not in bpy.data.images and HL_ON_TEX not in carmgr.txd_reader.read_txd_index(path):
        return None
    return carmgr._load_image(path, HL_ON_TEX)


def _hl_drop_nodes(nt, *names):
    for name in names:
        node = nt.nodes.get(name)
        if node is not None:
            nt.nodes.remove(node)


def _hl_principled(mat):
    return next((n for n in mat.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)


def _hl_emission_input(bsdf):
    return bsdf.inputs.get("Emission Color") or bsdf.inputs.get("Emission")     # в Blender 3.x вход назывался Emission


def _hl_save_link(mat, key, socket):
    """Запоминает, что было подключено ко входу: [узел, номер выхода] или пустой список"""
    if socket.links:
        src = socket.links[0].from_socket
        mat[key] = [src.node.name, str(list(src.node.outputs).index(src))]
    else:
        mat[key] = []


def _hl_restore_link(mat, key, socket):
    """Возвращает вход как был до _hl_save_link"""
    nt = mat.node_tree
    saved = list(mat[key])
    del mat[key]
    for link in list(socket.links):
        nt.links.remove(link)
    node = nt.nodes.get(saved[0]) if saved else None
    if node is not None:
        nt.links.new(node.outputs[int(saved[1])], socket)


def _hl_untint(mat, tex_node, bsdf):
    """Base Color берётся прямо из текстуры, чтобы маркерный цвет DFF не красил линзу. Сам цвет в DFF не меняется"""
    if "vsim_hl_base" in mat:
        return
    base = bsdf.inputs["Base Color"]
    _hl_save_link(mat, "vsim_hl_base", base)
    mat.node_tree.links.new(tex_node.outputs["Color"], base)


def _hl_emit_save(mat, bsdf):
    """Запоминает родной Emission материала, пока он не светится"""
    if "vsim_hl_emit" in mat:
        return
    strength = bsdf.inputs["Emission Strength"]
    mat["vsim_hl_emit_strength"] = strength.default_value
    _hl_save_link(mat, "vsim_hl_emit", _hl_emission_input(bsdf))
    _hl_save_link(mat, "vsim_hl_emit_str", strength)
    for link in list(strength.links):
        mat.node_tree.links.remove(link)


def _hl_emit_on(mat, tex_node, bsdf, image, power):
    """Свечение в самом Principled BSDF: Emission Color = текстура включённых фар, Emission Strength = power"""
    nt = mat.node_tree
    color, strength = _hl_emission_input(bsdf), bsdf.inputs["Emission Strength"]
    _hl_emit_save(mat, bsdf)
    _hl_drop_nodes(nt, "VSIM_HL_TINT")
    node = nt.nodes.get(HL_ON_NODE)
    if node is None:
        node = nt.nodes.new("ShaderNodeTexImage")
        node.name = HL_ON_NODE
        node.label = HL_ON_TEX
        node.location = (bsdf.location.x - 320, bsdf.location.y - 700)
        node.interpolation, node.extension = tex_node.interpolation, tex_node.extension
        if tex_node.inputs["Vector"].links:         # та же развёртка, что у выключенной линзы
            nt.links.new(tex_node.inputs["Vector"].links[0].from_socket, node.inputs["Vector"])
    node.image = image
    if not any(link.from_node == node for link in color.links):
        nt.links.new(node.outputs["Color"], color)
    strength.default_value = power


def _hl_emit_off(mat, bsdf):
    """Возвращает Emission таким, каким он был до включения фары"""
    if "vsim_hl_emit" not in mat:
        return
    nt = mat.node_tree
    _hl_drop_nodes(nt, HL_ON_NODE, "VSIM_HL_TINT")
    _hl_restore_link(mat, "vsim_hl_emit", _hl_emission_input(bsdf))
    strength = bsdf.inputs["Emission Strength"]
    _hl_restore_link(mat, "vsim_hl_emit_str", strength)
    strength.default_value = mat["vsim_hl_emit_strength"]
    del mat["vsim_hl_emit_strength"]


def _hl_remove_old_layer(mat):
    """Убирает слой перед Material Output, который ставили прошлые версии"""
    nt = mat.node_tree
    mix = nt.nodes.get("VSIM_HL_MIX")
    if mix is None:
        return
    src = mix.inputs[1].links[0].from_socket if mix.inputs[1].links else None
    for link in list(mix.outputs[0].links):
        if src is not None:
            nt.links.new(src, link.to_socket)
    _hl_drop_nodes(nt, *HL_OLD_NODES)


def hl_apply(scene, on=None):
    """Убирает с линз vehiclelights маркерный цвет и включает или гасит свечение по кнопкам FL/FR/RL/RR.
    Возвращает число материалов"""
    vs = scene.vsim
    state = {"FL": vs.hl_fl, "FR": vs.hl_fr, "RL": vs.hl_rl, "RR": vs.hl_rr}
    lenses = _hl_materials(scene)
    image = _hl_on_image() if lenses and any(state.values()) else None
    if lenses and any(state.values()) and image is None:
        vs.status = "Нет %s в CustomSAA2/vehicle.txd, фары светят обычной текстурой" % HL_ON_TEX
    n = 0
    for mat, tex in lenses:
        _hl_remove_old_layer(mat)
        bsdf = _hl_principled(mat)
        if bsdf is None:
            continue
        _hl_untint(mat, tex, bsdf)
        if state.get(_hl_tag(mat)):
            _hl_emit_on(mat, tex, bsdf, image or tex.image, vs.hl_strength)
        else:
            _hl_emit_off(mat, bsdf)
        n += 1
    return n


def hl_clear(scene):
    """Возвращает материалы линз как были до hl_apply"""
    for mat, _tex in _hl_materials(scene):
        _hl_remove_old_layer(mat)
        bsdf = _hl_principled(mat)
        if bsdf is None:
            continue
        _hl_emit_off(mat, bsdf)
        if "vsim_hl_base" in mat:
            _hl_restore_link(mat, "vsim_hl_base", bsdf.inputs["Base Color"])


def _on_headlights(self, context):
    """Общая кнопка: включает или гасит все четыре"""
    _BUSY[0] = True
    try:
        self.hl_fl = self.hl_fr = self.hl_rl = self.hl_rr = self.headlights
    finally:
        _BUSY[0] = False
    _on_hl_part(self, context, force=True)


def _on_hl_part(self, context, force=False):
    if _BUSY[0] and not force:
        return
    hl_apply(context.scene)
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()


# ---------------------------------------------------------------- поворотники (ноды)

TURN_COLOR = (1.0, 0.2, 0.0, 1.0)      # RGBA(255, 51, 0), как в клиенте
TURN_CLEAR = 0.1        # альфа линзы ниже этой: в выключенном виде её не видно, при включении она становится 1
TURN_TEX = ("leftflash", "rightflash")  # материал ищется по имени текстуры: 0 левый, 1 правый
TURN_ALPHA = "VSIM_TURN_ALPHA"
_TURN = {"scene": None, "t0": 0.0}


def _turn_stem(node):
    return os.path.splitext(node.image.name)[0].lower().split(".")[0]


def is_clear_turn(mat, tex_node, alpha):
    """Прозрачная линза поворотника поверх белой оптики. Её альфой управляет только сам поворотник"""
    return tex_node is not None and _turn_stem(tex_node) in TURN_TEX and alpha < TURN_CLEAR


def _turn_materials(scene):
    """{0: [(материал, узел текстуры)], 1: [...]} по именам текстур leftflash и rightflash"""
    found = {0: [], 1: []}
    seen = set()
    for obj in scene.objects:
        if obj.type != 'MESH':
            continue
        for slot in obj.material_slots:
            mat = slot.material
            if mat is None or mat.name in seen or not mat.use_nodes or mat.node_tree is None:
                continue
            seen.add(mat.name)
            for node in mat.node_tree.nodes:
                if node.type == 'TEX_IMAGE' and node.image is not None:
                    stem = _turn_stem(node)
                    if stem in TURN_TEX:
                        found[TURN_TEX.index(stem)].append((mat, node))
                        break
    return found


def _turn_setup(mat, tex_node):
    """Свечение в самом Principled BSDF, как у фар: Emission Color = текстура линзы * TURN_COLOR.
    Прозрачной линзе перед Alpha ставится узел, который при включении поднимает её до 1. Возвращает BSDF"""
    from . import transparency
    nt = mat.node_tree
    bsdf = _hl_principled(mat)
    if bsdf is None:
        return None
    if nt.nodes.get("VSIM_TURN_COLOR") is None:
        _turn_remove_old(nt)
        _hl_emit_save(mat, bsdf)
        node = nt.nodes.new("ShaderNodeMixRGB")
        node.name = node.label = "VSIM_TURN_COLOR"
        node.blend_type = 'MULTIPLY'
        node.inputs[0].default_value = 1.0
        node.inputs[2].default_value = TURN_COLOR
        node.location = (bsdf.location.x - 220, bsdf.location.y - 700)
        nt.links.new(tex_node.outputs["Color"], node.inputs[1])
        nt.links.new(node.outputs[0], _hl_emission_input(bsdf))
    if nt.nodes.get(TURN_ALPHA) is None and is_clear_turn(mat, tex_node, transparency.color_alpha(mat, bsdf)):
        socket = bsdf.inputs["Alpha"]
        node = nt.nodes.new("ShaderNodeMath")
        node.name = node.label = TURN_ALPHA
        node.operation = 'MAXIMUM'
        node.location = (bsdf.location.x - 220, bsdf.location.y - 520)
        if socket.is_linked:
            nt.links.new(socket.links[0].from_socket, node.inputs[0])
        else:
            node.inputs[0].default_value = socket.default_value
        nt.links.new(node.outputs[0], socket)
    return bsdf


def _turn_remove(mat):
    """Возвращает линзе родные Emission и Alpha"""
    nt = mat.node_tree
    _turn_remove_old(nt)
    bsdf = _hl_principled(mat)
    if bsdf is None or nt.nodes.get("VSIM_TURN_COLOR") is None:
        return
    _hl_drop_nodes(nt, "VSIM_TURN_COLOR")
    _hl_emit_off(mat, bsdf)
    node = nt.nodes.get(TURN_ALPHA)
    if node is not None:
        source = node.inputs[0].links[0].from_socket if node.inputs[0].is_linked else None
        nt.nodes.remove(node)
        if source is not None:
            nt.links.new(source, bsdf.inputs["Alpha"])


def _turn_remove_old(nt):
    """Убирает слой перед Material Output, который ставили версии до 1.15"""
    add = nt.nodes.get("VSIM_TURN_ADD")
    if add is None:
        return
    out = next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL' and
                any(l.from_node == add for l in n.inputs["Surface"].links)), None)
    src = add.inputs[0].links[0].from_socket if add.inputs[0].links else None
    if out is not None and src is not None:
        nt.links.new(src, out.inputs["Surface"])
    for name in ("VSIM_TURN_ADD", "VSIM_TURN_EMIT", "VSIM_TURN_TINT"):
        node = nt.nodes.get(name)
        if node is not None:
            nt.nodes.remove(node)


CORONA_COLOR = (1.0, 0.5, 0.0, 1.0)   # корона (255, 128, 0), радиус 0.2 м по спецификации
CORONA_PREFIX = "VSIM_corona_"


def _turn_frames(scene):
    """Дамми dummy_turnlight*: сторона по последнему символу имени (l или a слева, иначе справа)"""
    import re
    out = {0: [], 1: []}
    for obj in scene.objects:
        if obj.name.startswith(CORONA_PREFIX):
            continue
        base = re.sub(r"\.\d+$", "", obj.name)
        if "dummy_turnlight" in base and obj.type == 'EMPTY':
            out[0 if base[-1] in ("l", "a") else 1].append(obj)
    return out


def _corona_obj(scene, dummy):
    name = CORONA_PREFIX + dummy.name
    obj = bpy.data.objects.get(name)
    if obj is not None:
        return obj
    mat = bpy.data.materials.get("VSIM_corona_mat")
    if mat is None:
        mat = bpy.data.materials.new("VSIM_corona_mat")
        mat.use_nodes = True
        nt = mat.node_tree
        nt.nodes.clear()
        em = nt.nodes.new("ShaderNodeEmission")
        em.inputs["Color"].default_value = CORONA_COLOR
        em.inputs["Strength"].default_value = 12.0
        out = nt.nodes.new("ShaderNodeOutputMaterial")
        nt.links.new(em.outputs[0], out.inputs[0])
    mesh = bpy.data.meshes.get("VSIM_corona_mesh")
    if mesh is None:
        import bmesh
        mesh = bpy.data.meshes.new("VSIM_corona_mesh")
        bm = bmesh.new()
        bmesh.ops.create_uvsphere(bm, u_segments=12, v_segments=8, radius=0.06)
        bm.to_mesh(mesh)
        bm.free()
        mesh.materials.append(mat)
    obj = bpy.data.objects.new(name, mesh)
    scene.collection.objects.link(obj)
    obj.parent = dummy
    obj.location = (0.0, 0.0, 0.0)
    obj.hide_select = True
    light = bpy.data.lights.get("VSIM_corona_light")
    if light is None:
        light = bpy.data.lights.new("VSIM_corona_light", 'POINT')
        light.color = CORONA_COLOR[:3]
        light.energy = 8.0
        light.shadow_soft_size = 0.2
    lobj = bpy.data.objects.new(name + "_light", light)
    scene.collection.objects.link(lobj)
    lobj.parent = dummy
    lobj.location = (0.0, 0.0, 0.0)
    lobj.hide_select = True
    return obj


def corona_apply(scene, lit):
    """Корон у поворотников нет: линзы светятся сами. Остатки от старых версий убираются"""
    if any(o.name.startswith(CORONA_PREFIX) for o in scene.objects):
        corona_clear(scene)


def corona_clear(scene):
    for obj in list(bpy.data.objects):
        if obj.name.startswith(CORONA_PREFIX):
            bpy.data.objects.remove(obj, do_unlink=True)


def turn_apply(scene, lit):
    """lit = (левый горит, правый горит) в этот момент"""
    mats = _turn_materials(scene)
    corona_apply(scene, lit)
    for side in (0, 1):
        for mat, tex in mats[side]:
            bsdf = _turn_setup(mat, tex)
            if bsdf is None:
                continue
            bsdf.inputs["Emission Strength"].default_value = scene.vsim.turn_strength if lit[side] else 0.0
            node = mat.node_tree.nodes.get(TURN_ALPHA)
            if node is not None:
                node.inputs[1].default_value = 1.0 if lit[side] else 0.0
    return len(mats[0]), len(mats[1])


def turn_clear(scene):
    corona_clear(scene)
    for side in _turn_materials(scene).values():
        for mat, _tex in side:
            _turn_remove(mat)


def _turn_tick():
    import time
    scene = bpy.data.scenes.get(_TURN["scene"]) if _TURN["scene"] else None
    if scene is None:
        return None
    vs = scene.vsim
    if not (vs.turn_left or vs.turn_right):
        turn_clear(scene)
        return None
    phase = (time.time() - _TURN["t0"]) % 0.75
    on = phase < 0.375 if vs.turn_blink else True
    turn_apply(scene, (vs.turn_left and on, vs.turn_right and on))
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()
    return 0.05 if vs.turn_blink else None


def _on_turn(self, context):
    """Любое изменение флагов поворотников сбрасывает фазу мигания, как в клиенте"""
    import time
    scene = context.scene
    _TURN["scene"] = scene.name
    _TURN["t0"] = time.time()
    corona_clear(scene)
    if not (self.turn_left or self.turn_right):
        turn_clear(scene)
        return
    turn_apply(scene, (self.turn_left, self.turn_right))
    if self.turn_blink and not bpy.app.timers.is_registered(_turn_tick):
        bpy.app.timers.register(_turn_tick, first_interval=0.05)


def _tick():
    import time
    scene = bpy.data.scenes.get(_PLAY["scene"]) if _PLAY["scene"] else None
    if scene is None or not scene.vsim.playing_group:
        return None
    vs = scene.vsim
    prop = "open_" + vs.playing_group
    now = time.time()
    dt = now - _PLAY["last"]
    _PLAY["last"] = now
    v = getattr(vs, prop) + _PLAY["dir"] * dt / 1.2
    if v >= 1.0:
        v, _PLAY["dir"] = 1.0, -1.0
    elif v <= 0.0:
        v, _PLAY["dir"] = 0.0, 1.0
    setattr(vs, prop, v)
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()
    return 1.0 / 30.0


class VSIM_OT_vs_play(Operator):
    bl_idname = "vsim.vs_play"
    bl_label = "Play / Stop"
    bl_description = "Запустить или остановить анимацию открытия и закрытия"
    group: StringProperty(default="doors")

    def execute(self, context):
        import time
        vs = context.scene.vsim
        if vs.playing_group == self.group:
            vs.playing_group = ""
            return {'FINISHED'}
        was_idle = not vs.playing_group
        vs.playing_group = self.group
        _PLAY["scene"] = context.scene.name
        _PLAY["dir"] = 1.0 if getattr(vs, "open_" + self.group) < 1.0 else -1.0
        _PLAY["last"] = time.time()
        if was_idle:
            bpy.app.timers.register(_tick, first_interval=0.0)
        return {'FINISHED'}


class VSIM_OT_vs_pose_reset(Operator):
    bl_idname = "vsim.vs_pose_reset"
    bl_label = "Close all"
    bl_description = "Остановить плеер и вернуть двери, капот и багажник на место"

    def execute(self, context):
        close_all(context.scene.vsim)
        return {'FINISHED'}


class VSIM_OT_susp_reset(Operator):
    bl_idname = "vsim.susp_reset"
    bl_label = "Подвеска как в handling"
    bl_description = "Вернуть наклон, Upper и Lower подвески к значениям этой машины из handling.cfg. Остальные правки хендлинга остаются"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        vs = context.scene.vsim
        try:
            hand, ide = resolve_game_files(vs)
            if hand and ide:
                load_files(hand, ide)
        except OSError as e:
            self.report({'ERROR'}, "Не удалось прочитать файлы: %s" % e)
            return {'CANCELLED'}
        source = _DB["handling"].get(vs.handling_line.split()[0].upper()) if vs.handling_line.strip() else None
        if source is None:
            self.report({'ERROR'}, "Строки этой машины нет в handling.cfg")
            return {'CANCELLED'}
        line = vs.handling_line
        for idx in (H_SUSP_UPPER, H_SUSP_LOWER, H_SUSP_BIAS):
            line = set_tok(line, idx, float(source.split()[idx]))
        vs.handling_line = line         # ползунки и колёса обновятся сами
        return {'FINISHED'}


# ---------------------------------------------------------------- вращение колёс

_SPIN = {"spin": False, "steer": False, "last": 0.0, "t": 0.0, "scene": ""}
H_STEER_LOCK = 20          # steeringLock в строке handling.cfg (градусы), токен 20 при name = 0


STEER_UNKNOWN = 35.0       # предел угла для машины, которой нет в handling.cfg


def steer_lock_deg(vs):
    val = get_tok(vs.handling_line, H_STEER_LOCK, float)
    if val is None:
        return STEER_UNKNOWN if vs.car_name else 0.0
    return val


def steer_rad(vs):
    """Угол с ползунка в радианах. Плюс на ползунке вправо, а вокруг Z это поворот в минус"""
    limit = steer_lock_deg(vs)
    return -math.radians(max(-limit, min(limit, vs.steer_angle)))


def steer_apply(scene):
    """Поворачивает колёса на угол с ползунка. Пока идёт анимация, это делает она сама"""
    if _SPIN["spin"] or _SPIN["steer"]:
        return
    _spin_reset(scene)
    if steer_rad(scene.vsim):
        _pose_wheels(scene, steer_rad(scene.vsim), 0.0, 0.0)


def _spin_capture(obj):
    """Запомнить родную позу меша колеса в самом объекте (после остановки он вернётся один в один)"""
    if "vsim_spin_rest" not in obj:
        obj["vsim_spin_rest"] = {
            "loc": list(obj.location), "mode": obj.rotation_mode, "eul": list(obj.rotation_euler),
            "quat": list(obj.rotation_quaternion), "scale": list(obj.scale)}


def _spin_rest(obj):
    d = obj["vsim_spin_rest"]
    return (Vector(d["loc"]), d["mode"], Euler(d["eul"]), Quaternion(d["quat"]), Vector(d["scale"]))


def _spin_restore(obj):
    if "vsim_spin_rest" not in obj:
        return                     # колесо не крутилось: чужую позу на него не накладываем
    loc, mode, eul, quat, scale = _spin_rest(obj)
    del obj["vsim_spin_rest"]
    obj.rotation_mode = mode
    obj.location = loc
    obj.rotation_euler = eul
    obj.rotation_quaternion = quat
    obj.scale = scale


def _spin_reset(scene):
    for obj, _front in wheel_meshes(scene, twins=True):
        _spin_restore(obj)
    for key in [k for k in _SPIN if k.startswith(("vsim_spin_", "rest_", "ang_"))]:
        del _SPIN[key]
    for obj in scene.objects:       # метки у объектов, которые уже не колёса (например, снятые тюнинг-диски)
        if "vsim_spin_rest" in obj:
            _spin_restore(obj)


def spin_stop(scene=None):
    _SPIN["spin"] = _SPIN["steer"] = False
    scene = scene or bpy.data.scenes.get(_SPIN["scene"])
    if scene is not None:
        _spin_reset(scene)
        scene.vsim.wheel_spin = scene.vsim.wheel_steer = False


def _spin_tick():
    scene = bpy.data.scenes.get(_SPIN["scene"])
    if scene is None or not (_SPIN["spin"] or _SPIN["steer"]):
        return None
    vs = scene.vsim
    now = time.time()
    dt = min(now - _SPIN["last"], 0.1)
    _SPIN["last"] = now
    _SPIN["t"] += dt
    v = vs.spin_kmh / 3.6                                   # Speed действует и на качение, и при повороте руля
    _SPIN["phase"] = _SPIN.get("phase", 0.0) + 2.0 * math.pi * dt / (4.0 * max(vs.steer_time, 0.05))
    steer = math.radians(steer_lock_deg(vs)) * math.sin(_SPIN["phase"]) if _SPIN["steer"] else steer_rad(vs)
    _pose_wheels(scene, steer, dt, v)
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type == 'VIEW_3D':
                area.tag_redraw()
    return 1.0 / 30.0


def _pose_wheels(scene, steer, dt, v):
    """Ставит колёса: качение за dt секунд при скорости v м/с и поворот руля steer в радианах"""
    vs = scene.vsim
    for obj, front in wheel_meshes(scene, twins=True):
        dummy = _dummy_of(obj)
        if dummy is None:
            continue
        _spin_capture(obj)
        loc, mode, eul, quat, scale = _spin_rest(obj)
        rot = (quat.to_matrix() if mode == 'QUATERNION' else eul.to_matrix()).to_4x4()
        pinv = obj.matrix_parent_inverse
        # ось колеса в её собственной системе (X), куда она смотрит в мире относительно машины
        root = _top_parent(dummy)
        axle = (root.matrix_world.to_3x3().inverted() @ (dummy.matrix_world.to_3x3() @ pinv.to_3x3() @ rot.to_3x3() @ Vector((1.0, 0.0, 0.0))))
        side = 1.0 if axle.x >= 0.0 else -1.0
        radius = max((vs.front_scale if front else vs.rear_scale) * 0.5, 0.05)
        key = "ang_" + obj.name
        ang = _SPIN.get(key, 0.0) + (v / radius) * dt        # накопленный угол качения вперёд
        _SPIN[key] = ang
        # верх колеса идёт к носу (+Y машины): вокруг собственной оси X это поворот на -side*ang
        spin = Matrix.Rotation(-side * ang, 4, 'X')
        smat = Matrix.Diagonal((scale.x, scale.y, scale.z, 1.0))
        basis = Matrix.Translation(loc) @ rot @ spin @ smat
        if front and steer:
            # руль: вокруг вертикали дамми, колесо поворачивается вместе со своим развалом
            basis = pinv.inverted() @ Matrix.Rotation(steer, 4, 'Z') @ pinv @ basis
        obj.matrix_basis = basis


class VSIM_OT_vs_spin(Operator):
    bl_idname = "vsim.vs_spin"
    bl_label = "Wheels animation"
    bl_description = "Spin: колёса катятся со скоростью Speed вокруг собственной оси. Steer: передние колёса поворачиваются на steeringLock из handling и катятся с той же скоростью Speed. Положение, наклон и переворот колёс после остановки возвращаются как были"
    kind: StringProperty(default="spin")

    def execute(self, context):
        vs = context.scene.vsim
        if _SPIN[self.kind]:
            _SPIN[self.kind] = False
            setattr(vs, "wheel_" + self.kind, False)
            if not (_SPIN["spin"] or _SPIN["steer"]):
                steer_apply(context.scene)
            return {'FINISHED'}
        busy = _SPIN["spin"] or _SPIN["steer"]
        _SPIN.update(last=time.time(), scene=context.scene.name)
        _SPIN[self.kind] = True
        setattr(vs, "wheel_" + self.kind, True)
        if not busy:
            _SPIN["t"] = 0.0
            _SPIN["phase"] = 0.0
        if not bpy.app.timers.is_registered(_spin_tick):
            bpy.app.timers.register(_spin_tick, first_interval=0.0)
        return {'FINISHED'}


# ---------------------------------------------------------------- панели

TAB = "Car Manager"         # одна вкладка на весь аддон

class VSIM_Prefs(AddonPreferences):
    bl_idname = __name__

    game_dir: StringProperty(
        name="Game folder", subtype='DIR_PATH', default=DEFAULT_GAME_DIR,
        description="Папка игры. handling.cfg, vehicles.ide и диски аддон ищет в ней сам",
        update=lambda self, ctx: _FIND_CACHE.clear())
    dumps_dir: StringProperty(
        name="SQL dumps folder", subtype='DIR_PATH', default="",
        description="Папка с дампами vehicle_info, paintjobs и paintjobs_vehicle для Car Manager. Пусто: BlenderHassleAddons в папке «Документы»")
    auto_textures: BoolProperty(
        name="Load game textures on DFF import", default=True,
        description="После импорта DFF подставлять текстуры из TXD машины и vehicle.txd в папке игры. Уже назначенные не меняются")
    auto_update: BoolProperty(
        name="Update from GitHub automatically", default=True,
        description="При запуске Blender проверяет новую версию аддона на GitHub и ставит её. Работать она начинает со следующего запуска Blender")

    def draw(self, context):
        lay = self.layout
        from . import updater
        lay.prop(self, "auto_update")
        updater.draw_prefs(lay)
        lay.prop(self, "game_dir")
        root = bpy.path.abspath(self.game_dir).strip()
        col = lay.column(align=True)
        if not os.path.isdir(root):
            col.label(text="Папка не найдена", icon='ERROR')
        else:
            for fname in ("handling.cfg", "vehicles.ide"):
                p = find_in_game(root, fname, ("customsaa2",))
                col.label(text=p if p else "%s: не найден" % fname, icon='CHECKMARK' if p else 'ERROR')
        lay.prop(self, "auto_textures")
        lay.prop(self, "dumps_dir")
        from . import carmgr, carmgr_data
        col = lay.column(align=True)
        col.label(text=dumps_dir(), icon='FILE_FOLDER')
        sources = carmgr.data()["sources"]
        for table in carmgr_data.TABLES:
            col.label(text=os.path.basename(sources[table]) if table in sources else "%s: не найден" % table,
                      icon='CHECKMARK' if table in sources else 'ERROR')
        lay.operator("vsim.vs_rescan", icon='FILE_REFRESH')


class VSIM_OT_vs_rescan(Operator):
    bl_idname = "vsim.vs_rescan"
    bl_label = "Rescan game folder"
    bl_description = "Заново найти файлы в папке игры"

    def execute(self, context):
        from . import carmgr_data
        _FIND_CACHE.clear()
        carmgr_data.reset()
        h, i = resolve_game_files(context.scene.vsim)
        self.report({'INFO'}, "handling.cfg: %s, vehicles.ide: %s" % (h or "нет", i or "нет"))
        return {'FINISHED'}


class VSIM_OT_vs_open_prefs(Operator):
    bl_idname = "vsim.vs_open_prefs"
    bl_label = "Game folder settings"
    bl_description = "Открыть настройки аддона, где указывается папка игры"

    def execute(self, context):
        bpy.ops.preferences.addon_show(module=__name__)
        return {'FINISHED'}


class VSIM_PT_handling(Panel):
    """Всё, что меняет handling.cfg и vehicles.ide. Для рендера не нужно, поэтому свёрнуто и стоит последним"""
    bl_label = "Handling"
    bl_idname = "VSIM_PT_handling"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = TAB
    bl_order = 8
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        vs = context.scene.vsim
        self.layout.prop(vs, "auto_wheels")
        if vs.status:
            self.layout.label(text=vs.status)


def _stock(group, prop):
    """Стоковое значение ползунка: у стёкол альфа из DFF, у остальных значение по умолчанию"""
    from . import tint
    if prop.startswith("toner_"):
        return tint.originals().get(prop, 1.0)
    rna = group.bl_rna.properties[prop]
    return tuple(rna.default_array) if rna.is_array else rna.default


def draw_stock(row, group, prop, slider=True):
    """Ползунок и рядом кнопка возврата к стоку. Кнопка активна, когда значение отличается"""
    row.prop(group, prop, slider=slider)
    now, stock = getattr(group, prop), _stock(group, prop)
    pairs = zip(now, stock) if isinstance(stock, tuple) else ((now, stock),)
    sub = row.row(align=True)
    sub.enabled = any(abs(a - b) > 1e-4 for a, b in pairs)
    sub.operator("vsim.stock", text="", icon='LOOP_BACK').prop = prop


class VSIM_OT_stock(Operator):
    bl_idname = "vsim.stock"
    bl_label = "Вернуть сток"
    bl_description = "Вернуть этому параметру стоковое значение"
    bl_options = {'REGISTER', 'UNDO'}

    prop: StringProperty()

    def execute(self, context):
        from . import tint
        scene = context.scene
        if self.prop.startswith("toner_"):
            tint.reset_toner(scene, self.prop)
            return {'FINISHED'}
        group = scene.vsim if self.prop in scene.vsim.bl_rna.properties else scene.vsim_cm
        setattr(group, self.prop, _stock(group, self.prop))
        return {'FINISHED'}


class VSIM_PT_pose(Panel):
    """То же, что в Handling, но только нужное для рендера и без флагов"""
    bl_label = "Doors, lights, suspension"
    bl_idname = "VSIM_PT_pose"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = TAB
    bl_order = 5

    @classmethod
    def poll(cls, context):
        return bool(context.scene.vsim.car_name)

    def draw(self, context):
        vs = context.scene.vsim
        lay = self.layout
        flags = get_flags(vs.handling_line)
        col = lay.column(align=True)
        for group, title in GROUPS:
            draw_open(col, vs, group, title, flags[0] if flags else 0)
        col.operator("vsim.vs_pose_reset", text="Close all", icon='LOOP_BACK')

        col = lay.column(align=True)
        col.prop(vs, "ground_snap", text="Put on ground", toggle=True, icon='TRIA_DOWN_BAR')
        sub = col.column(align=True)
        sub.enabled = vs.ground_snap and flags is not None      # без постановки на землю колёса стоят в точках дамми
        sub.prop(vs, "susp_bias", slider=True)
        sub.prop(vs, "susp_upper")
        sub.prop(vs, "susp_lower")
        sub.operator("vsim.susp_reset", icon='LOOP_BACK')
        draw_spin(lay.column(align=True), vs)

        col = lay.column(align=True)
        col.prop(vs, "headlights", text="Headlights (all)", toggle=True, icon='LIGHT_SUN')
        for pair in (("hl_fl", "hl_fr"), ("hl_rl", "hl_rr")):
            row = col.row(align=True)
            for prop in pair:
                row.prop(vs, prop, toggle=True)
        draw_stock(col.row(align=True), vs, "hl_strength")

        col = lay.column(align=True)
        col.label(text="Turn signals")
        row = col.row(align=True)
        for prop in ("turn_left", "turn_right", "turn_blink"):
            row.prop(vs, prop, toggle=True)
        draw_stock(col.row(align=True), vs, "turn_strength")


def draw_open(col, vs, group, title, mf):
    """Ползунок открытия двери, капота или багажника и его плеер"""
    row = col.row(align=True)
    row.prop(vs, "open_" + group, text="%s %s" % (title, angle_short(mf, group)), slider=True)
    op = row.operator("vsim.vs_play", text="", icon='PAUSE' if vs.playing_group == group else 'PLAY')
    op.group = group


def draw_spin(col, vs):
    """Вращение и поворот колёс"""
    for kind, title, on, prop in (("spin", "Spin", vs.wheel_spin, "spin_kmh"), ("steer", "Steer", vs.wheel_steer, "steer_time")):
        row = col.row(align=True)
        op = row.operator("vsim.vs_spin", text=title, icon='PAUSE' if on else 'PLAY')
        op.kind = kind
        draw_stock(row, vs, prop, slider=False)
    lock = min(math.ceil(steer_lock_deg(vs)), STEER_MAX)
    if lock > 0:
        row = col.row(align=True)
        row.enabled = not vs.wheel_steer
        draw_stock(row, vs, "steer_%d" % lock)


# флаги модели, которые относятся к открытию двери, капота, багажника
GROUP_BITS = {"doors": (0,), "bonnet": (4,), "boot": (5, 6)}


def angle_short(mf, group):
    return angle_text(mf, group).split(" (")[0]


FAV_MODEL_BITS = ()
FAV_HANDLING_BITS = ()


class VSIM_PT_vs_mflags(Panel):
    bl_label = "Model flags (all)"
    bl_idname = "VSIM_PT_vs_mflags"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = TAB
    bl_parent_id = "VSIM_PT_handling"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        vs = context.scene.vsim
        lay = self.layout
        lay.prop(vs, "mf_hex", text="")
        col = lay.column(align=True)
        for bit, name, _d in MODEL_FLAGS:
            col.prop(vs, "mf_%d" % bit)


class VSIM_PT_vs_hflags(Panel):
    bl_label = "Handling flags (all)"
    bl_idname = "VSIM_PT_vs_hflags"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = TAB
    bl_parent_id = "VSIM_PT_handling"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        vs = context.scene.vsim
        lay = self.layout
        lay.prop(vs, "hf_hex", text="")
        col = lay.column(align=True)
        for bit, name, _d in HANDLING_FLAGS:
            col.prop(vs, "hf_%d" % bit)


class VSIM_PT_vs_flags(Panel):
    bl_label = "Favorites: visual and animation"
    bl_idname = "VSIM_PT_vs_flags"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = TAB
    bl_parent_id = "VSIM_PT_handling"

    def draw(self, context):
        vs = context.scene.vsim
        lay = self.layout
        flags = get_flags(vs.handling_line)
        mf = flags[0] if flags else 0

        # ---- флаги модели: у каждой группы флагов свой плеер прямо над строками флагов
        box = lay.box()
        box.label(text="Model flags")
        names = {bit: name for bit, name, _d in MODEL_FLAGS}
        shown = set()
        for group, title in GROUPS:
            col = box.column(align=True)
            draw_open(col, vs, group, title, mf)
            for bit in GROUP_BITS[group]:
                col.prop(vs, "mf_%d" % bit)
                shown.add(bit)
        box.operator("vsim.vs_pose_reset", text="Close all", icon='LOOP_BACK')
        col = box.column(align=True)
        for bit, name, _d in MODEL_FLAGS:
            if bit in shown or bit not in FAV_MODEL_BITS:
                continue
            col.prop(vs, "mf_%d" % bit)

        # ---- флаги хендлинга, ширина колёс, размер
        box = lay.box()
        box.label(text="Handling flags and wheels")
        row = box.row(align=True)
        row.label(text="Front")
        row.prop(vs, "wheel_front_w", expand=True)
        row = box.row(align=True)
        row.label(text="Rear")
        row.prop(vs, "wheel_rear_w", expand=True)
        col = box.column(align=True)
        for bit, name, _d in HANDLING_FLAGS:
            if bit in FAV_HANDLING_BITS:
                col.prop(vs, "hf_%d" % bit)
        row = box.row(align=True)
        row.prop(vs, "front_scale")
        row.prop(vs, "rear_scale")
        row = box.row(align=True)
        if not vs.auto_wheels:
            row.operator("vsim.vs_wheels_apply", text="Apply", icon='MESH_CIRCLE')
        row.operator("vsim.vs_wheels_reset", text="Reset wheels", icon='LOOP_BACK')
        draw_spin(box.column(align=True), vs)

        # ---- тюнинг-диск: путь к DFF и две кнопки
        box = lay.box()
        box.label(text="Tuning wheels")
        row = box.row(align=True)
        row.prop(vs, "wheel_set", expand=True)

        # ---- посадка и параметры из строки handling
        box = lay.box()
        box.label(text="Seat and animation")
        box.prop(vs, "seat_offset")
        row = box.row(align=True)
        o = row.operator("vsim.vs_seat_preset", text="LHD %.2f" % SEAT_LHD)
        o.side = "LHD"
        o = row.operator("vsim.vs_seat_preset", text="RHD %.2f" % SEAT_RHD)
        o.side = "RHD"
        box.prop(vs, "anim_group", text="Anim group")
        ia = get_ide_anims(vs.ide_line)
        if ia is not None:
            ok = ia.lower() == expected_ide_anims(int(vs.anim_group)) or ia.lower() in ("bikes", "quad", "null")
            box.label(text="vehicles.ide Anims: %s" % ia, icon='CHECKMARK' if ok else 'ERROR')
        box.prop(vs, "mf_2")

        # ---- подвеска
        box = lay.box()
        box.label(text="Suspension")
        su = get_susp(vs.handling_line)
        row = box.row(align=True)
        row.prop(vs, "susp_upper")
        row.prop(vs, "susp_lower")
        box.prop(vs, "susp_bias", slider=True)
        if su:
            box.label(text="Force level %.2f" % su[3])
        col = box.column(align=True)
        col.prop(vs, "ground_snap")
        col.prop(vs, "show_ground")
        col.prop(vs, "show_travel")
        if vs.clearance_text:
            box.label(text=vs.clearance_text, icon='INFO')


class VSIM_PT_vs_lines(Panel):
    bl_label = "Lines"
    bl_idname = "VSIM_PT_vs_lines"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = TAB
    bl_parent_id = "VSIM_PT_handling"
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        vs = context.scene.vsim
        lay = self.layout
        for key, prop in (("handling", "handling_line"), ("ide", "ide_line")):
            box = lay.box()
            box.label(text="handling.cfg" if key == "handling" else "vehicles.ide")
            box.prop(vs, prop, text="")
            row = box.row(align=True)
            op = row.operator("vsim.vs_copy", text="Copy", icon='COPYDOWN')
            op.which = key
            op = row.operator("vsim.vs_paste", text="Paste", icon='PASTEDOWN')
            op.which = key


# ---------------------------------------------------------------- Game look: материалы как в игре

LOOK_TEX_B64 = {
    "euros86speca": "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",
    "chrome_07": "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",
}
LOOK_PREFIX = "VSIM_LOOK_"
ENV_SHARP_FROM = 7          # ENV от 7 и выше: резкая хромовая карта chrome_07, ниже: мягкая euros86speca
# ENV -> сила отражения для стандартной графики (по шагам, между ними линейно)
ENV_STRENGTH = ((1, 0.02), (3, 0.04), (4, 0.05), (5, 0.09), (6, 0.14), (7, 0.28), (10, 0.5), (15, 0.8), (20, 1.0))
ENV_ROT_X = math.radians(60.0)   # env-рамка машины в игре повёрнута на 60 градусов вокруг X
GLASS_WORDS = ("steklo", "glass", "window")


def env_strength(n):
    pts = ENV_STRENGTH
    if n <= pts[0][0]:
        return pts[0][1]
    for (a, va), (b, vb) in zip(pts, pts[1:]):
        if n <= b:
            return va + (vb - va) * (n - a) / float(b - a)
    return pts[-1][1]


def look_env_level(mat):
    """Номер ENV материала или None. Источники: имя (ENV7), env-текстура DragonFF (chrome_07), флаг env map"""
    m = re.search(r"env\s*[_-]?(\d+)", mat.name, re.I)
    if m:
        return int(m.group(1))
    dff = getattr(mat, "dff", None)
    if dff is not None and getattr(dff, "export_env_map", False):
        tex = getattr(dff, "env_map_tex", None)
        name = (getattr(tex, "name", "") or "").lower()
        m = re.search(r"chrome[_-]?(\d+)", name)
        if m:
            return int(m.group(1))
        return 4
    return None


def look_is_glass(mat):
    low = mat.name.lower()
    return any(w in low for w in GLASS_WORDS)


def _look_image(key):
    img = bpy.data.images.get(LOOK_PREFIX + key)
    if img is not None:
        return img
    import base64, tempfile
    path = os.path.join(tempfile.gettempdir(), "vsim_look_%s.jpg" % key)
    with open(path, "wb") as f:
        f.write(base64.b64decode(LOOK_TEX_B64[key]))
    img = bpy.data.images.load(path)
    img.name = LOOK_PREFIX + key
    img.pack()
    img.colorspace_settings.name = 'sRGB'
    return img


def look_clear_material(mat):
    if mat is None or not mat.use_nodes or mat.node_tree is None:
        return False
    nt = mat.node_tree
    root = nt.nodes.get(LOOK_PREFIX + "FINAL")
    if root is None:
        return False
    out = next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL' and
                any(l.from_node == root for l in n.inputs["Surface"].links)), None)
    src = root.inputs[0].links[0].from_socket if root.inputs[0].links else None
    if out is not None and src is not None:
        nt.links.new(src, out.inputs["Surface"])
    for n in [n for n in nt.nodes if n.name.startswith(LOOK_PREFIX)]:
        nt.nodes.remove(n)
    if hasattr(mat, "blend_method") and mat.get("vsim_look_blend") is not None:
        mat.blend_method = mat["vsim_look_blend"]
        del mat["vsim_look_blend"]
    return True


def _n(nt, kind, name, loc, **props):
    node = nt.nodes.new(kind)
    node.name = node.label = LOOK_PREFIX + name
    node.location = loc
    for k, v in props.items():
        setattr(node, k, v)
    return node


def _fresnel_custom(nt, x, y):
    """car.fx: fresnel = 0.075 + (1 - N.V)^6. Возвращает сокет"""
    geo = _n(nt, "ShaderNodeNewGeometry", "GEO", (x, y))
    dot = _n(nt, "ShaderNodeVectorMath", "DOT", (x + 200, y), operation='DOT_PRODUCT')
    nt.links.new(geo.outputs["Normal"], dot.inputs[0])
    nt.links.new(geo.outputs["Incoming"], dot.inputs[1])
    inv = _n(nt, "ShaderNodeMath", "INV", (x + 400, y), operation='SUBTRACT')   # 1 - N.V, Incoming смотрит на камеру
    inv.inputs[0].default_value = 1.0
    nt.links.new(dot.outputs["Value"], inv.inputs[1])
    clamp = _n(nt, "ShaderNodeMath", "CLAMP", (x + 600, y), operation='MAXIMUM')
    clamp.inputs[1].default_value = 0.0
    nt.links.new(inv.outputs[0], clamp.inputs[0])
    powr = _n(nt, "ShaderNodeMath", "POW", (x + 800, y), operation='POWER')
    powr.inputs[1].default_value = 6.0
    nt.links.new(clamp.outputs[0], powr.inputs[0])
    add = _n(nt, "ShaderNodeMath", "F", (x + 1000, y), operation='ADD', use_clamp=True)
    add.inputs[1].default_value = 0.075
    nt.links.new(powr.outputs[0], add.inputs[0])
    return add.outputs[0]


def _matcap(nt, img, x, y):
    """Сферическая env-карта как в игре: нормаль в системе камеры, поворот на 60 градусов вокруг X, uv = xy*0.5+0.5"""
    geo = _n(nt, "ShaderNodeNewGeometry", "MGEO", (x, y))
    tr = _n(nt, "ShaderNodeVectorTransform", "VIEWN", (x + 200, y), vector_type='NORMAL',
            convert_from='WORLD', convert_to='CAMERA')
    nt.links.new(geo.outputs["Normal"], tr.inputs[0])
    rot = _n(nt, "ShaderNodeVectorRotate", "ROTX", (x + 400, y), rotation_type='X_AXIS')
    rot.inputs["Angle"].default_value = ENV_ROT_X
    nt.links.new(tr.outputs[0], rot.inputs["Vector"])
    sep = _n(nt, "ShaderNodeSeparateXYZ", "SEP", (x + 600, y))
    nt.links.new(rot.outputs[0], sep.inputs[0])
    comb = _n(nt, "ShaderNodeCombineXYZ", "UV", (x + 800, y))
    for i, ch in enumerate(("X", "Y")):
        m = _n(nt, "ShaderNodeMath", "UV" + ch, (x + 700, y - 100 - 100 * i), operation='MULTIPLY_ADD')
        m.inputs[1].default_value = 0.5
        m.inputs[2].default_value = 0.5
        nt.links.new(sep.outputs[ch], m.inputs[0])
        nt.links.new(m.outputs[0], comb.inputs[ch])
    tex = _n(nt, "ShaderNodeTexImage", "TEX", (x + 1000, y), image=img, extension='EXTEND')
    nt.links.new(comb.outputs[0], tex.inputs["Vector"])
    return tex.outputs["Color"]


def look_apply_material(mat, mode, strength):
    """Не ломает материал DragonFF: вставляет слой отражения перед выходом. Повторный вызов пересобирает слой"""
    if mat is None or not mat.use_nodes or mat.node_tree is None:
        return None
    look_clear_material(mat)
    glass = look_is_glass(mat)
    level = look_env_level(mat)
    if level is None and not glass:
        return None
    nt = mat.node_tree
    out = next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL' and n.is_active_output), None) or \
        next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL'), None)
    if out is None or not out.inputs["Surface"].links:
        return None
    base = out.inputs["Surface"].links[0].from_socket
    x, y = out.location.x - 1900, out.location.y - 700
    if mode == 'CUSTOM':
        # car.fx: одно отражение для любого env и стекла, сила только от Френеля
        fac = _fresnel_custom(nt, x, y)
        glossy = _n(nt, "ShaderNodeBsdfGlossy", "GLOSSY", (out.location.x - 500, y), distribution='MULTI_GGX')
        glossy.inputs["Roughness"].default_value = 0.05
        glossy.inputs["Color"].default_value = (1, 1, 1, 1)
        scale = _n(nt, "ShaderNodeMath", "STR", (x + 1200, y), operation='MULTIPLY', use_clamp=True)
        scale.inputs[1].default_value = strength
        nt.links.new(fac, scale.inputs[0])
        mix = _n(nt, "ShaderNodeMixShader", "FINAL", (out.location.x - 200, out.location.y))
        nt.links.new(scale.outputs[0], mix.inputs[0])
        nt.links.new(base, mix.inputs[1])
        nt.links.new(glossy.outputs[0], mix.inputs[2])
        label = "custom"
    else:
        n = level if level is not None else 4
        sharp = n >= ENV_SHARP_FROM
        img = _look_image("chrome_07" if sharp else "euros86speca")
        col = _matcap(nt, img, x, y)
        emit = _n(nt, "ShaderNodeEmission", "EMIT", (out.location.x - 500, y))
        emit.inputs["Strength"].default_value = env_strength(n) * strength * (1.0 if sharp else 2.0)
        nt.links.new(col, emit.inputs["Color"])
        mix = _n(nt, "ShaderNodeAddShader", "FINAL", (out.location.x - 200, out.location.y))
        nt.links.new(base, mix.inputs[0])
        nt.links.new(emit.outputs[0], mix.inputs[1])
        label = "ENV%d %s" % (n, "sharp" if sharp else "soft")
    nt.links.new(mix.outputs[0], out.inputs["Surface"])
    if glass and hasattr(mat, "blend_method"):
        mat["vsim_look_blend"] = mat.blend_method
        mat.blend_method = 'BLEND'
    return label


def look_materials(scene):
    seen = {}
    for obj in scene.objects:
        if obj.type != 'MESH':
            continue
        for slot in obj.material_slots:
            if slot.material is not None:
                seen[slot.material.name] = slot.material
    return list(seen.values())


def look_sky(scene, on):
    """Кастомная графика отражает небо. Если мир плоский, на время режима добавляется Nishita sky. Убирается вместе со слоем"""
    world = scene.world
    if world is None or not world.use_nodes:
        return
    nt = world.node_tree
    sky = nt.nodes.get(LOOK_PREFIX + "SKY")
    bg = next((n for n in nt.nodes if n.type == 'BACKGROUND'), None)
    if not on:
        if sky is not None:
            if bg is not None and world.get("vsim_look_bg") is not None:
                bg.inputs["Color"].default_value = tuple(world["vsim_look_bg"])
                del world["vsim_look_bg"]
            nt.nodes.remove(sky)
        return
    if sky is not None or bg is None or bg.inputs["Color"].links:
        return
    world["vsim_look_bg"] = tuple(bg.inputs["Color"].default_value)
    sky = _n(nt, "ShaderNodeTexSky", "SKY", (bg.location.x - 300, bg.location.y))
    try:
        sky.sky_type = 'NISHITA'      # в Blender 4.0 так, в новых версиях типы названы иначе
    except TypeError:
        pass
    sky.sun_elevation = math.radians(35.0)
    sky.sun_rotation = math.radians(150.0)
    nt.links.new(sky.outputs["Color"], bg.inputs["Color"])


def look_apply(context):
    vs = context.scene.vsim
    look_sky(context.scene, vs.look_mode == 'CUSTOM')
    done = {}
    for mat in look_materials(context.scene):
        label = look_apply_material(mat, vs.look_mode, vs.look_strength)
        if label:
            done[label] = done.get(label, 0) + 1
    return done


def look_clear(context):
    look_sky(context.scene, False)
    return sum(1 for mat in look_materials(context.scene) if look_clear_material(mat))


class VSIM_OT_vs_look_apply(Operator):
    bl_idname = "vsim.vs_look_apply"
    bl_label = "Apply game look"
    bl_description = "Добавляет к материалам с ENV и к стёклам слой отражения как в игре. Исходные материалы не меняются, слой можно убрать"

    def execute(self, context):
        done = look_apply(context)
        if not done:
            self.report({'WARNING'}, "Материалов с ENV или стёкол не найдено")
            return {'CANCELLED'}
        context.scene.vsim.look_info = ", ".join("%s x%d" % kv for kv in sorted(done.items()))
        return {'FINISHED'}


class VSIM_OT_vs_look_clear(Operator):
    bl_idname = "vsim.vs_look_clear"
    bl_label = "Remove game look"
    bl_description = "Убирает слой отражения, материалы возвращаются как были"

    def execute(self, context):
        look_clear(context)
        context.scene.vsim.look_info = ""
        return {'FINISHED'}


class VSIM_PT_vs_look(Panel):
    bl_label = "Game look"
    bl_idname = "VSIM_PT_vs_look"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = TAB
    bl_order = 6
    bl_options = {'DEFAULT_CLOSED'}

    def draw(self, context):
        vs = context.scene.vsim
        col = self.layout.column(align=True)
        col.prop(vs, "look_mode", text="")
        draw_stock(col.row(align=True), vs, "look_strength")
        row = col.row(align=True)
        row.operator("vsim.vs_look_apply", text="Apply", icon='MATERIAL')
        row.operator("vsim.vs_look_clear", text="Remove", icon='X')
        if vs.look_info:
            col.label(text=vs.look_info)


classes = (
    VSIM_Prefs,
    VSIM_OT_vs_rescan,
    VSIM_OT_vs_open_prefs,
    VSIM_VehSimProps,
    VSIM_OT_vs_load,
    VSIM_OT_vs_copy,
    VSIM_OT_vs_paste,
    VSIM_OT_vs_wheels_apply,
    VSIM_OT_vs_wheels_reset,
    VSIM_OT_vs_seat_preset,
    VSIM_OT_vs_tuning_install,
    VSIM_OT_vs_tuning_stock,
    VSIM_OT_vs_tuning_import,
    VSIM_OT_vs_play,
    VSIM_OT_vs_pose_reset,
    VSIM_OT_susp_reset,
    VSIM_OT_stock,
    VSIM_OT_vs_spin,
    VSIM_OT_vs_look_apply,
    VSIM_OT_vs_look_clear,
    VSIM_PT_handling,
    VSIM_PT_pose,
    VSIM_PT_vs_flags,
    VSIM_PT_vs_mflags,
    VSIM_PT_vs_hflags,
    VSIM_PT_vs_look,
    VSIM_PT_vs_lines,
)


OLD_ADDON = "vehicle_sim"      # так аддон назывался раньше


def _replace_old_addon():
    """Выключает прошлый Vehicle Sim: у обоих одни и те же панели и кнопки. Возвращает его папку игры"""
    old = bpy.context.preferences.addons.get(OLD_ADDON)
    if old is None:
        return ""
    old_dir = getattr(old.preferences, "game_dir", "")
    import addon_utils
    addon_utils.disable(OLD_ADDON, default_set=True)
    return old_dir


def register():
    old_dir = _replace_old_addon()
    for cls in classes:
        bpy.utils.register_class(cls)
    bpy.types.Scene.vsim = PointerProperty(type=VSIM_VehSimProps)
    from . import badges, carload, carmgr, carmgr_data, game_textures, updater
    carmgr_data.remove_bundled_base()
    carmgr.register()
    carload.register()
    badges.register()
    game_textures.register()
    updater.register()
    addon = bpy.context.preferences.addons.get(__name__)
    if old_dir and addon is not None and not addon.preferences.game_dir:
        addon.preferences.game_dir = old_dir


def unregister():
    from . import badges, carload, carmgr, colors, game_textures, updater
    colors.unguard_export()
    updater.unregister()
    game_textures.unregister()
    badges.unregister()
    carload.unregister()
    carmgr.unregister()
    del bpy.types.Scene.vsim
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
