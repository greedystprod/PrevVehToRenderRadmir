"""Данные Car Manager. В аддоне их нет: винилы и машины берутся из дампов SQL, детали и диски из файлов игры"""
import json
import os
import re
import time

TABLES = ("vehicle_info", "paintjobs", "paintjobs_vehicle")     # дампы, которые нужны в папке
TUNING_FILE = "tuning.json"     # необязательный файл в той же папке: только названия и цены деталей
BRANDS_FILE = "brands.txt"      # необязательный файл там же: номер марки из vehicle_info и её название, в строке "1 Марка"
FOLDER = "BlenderHassleAddons"
CHECK_EVERY = 2.0               # секунд между проверками, не изменились ли файлы
MAX_DUMP = 50 * 1024 * 1024     # файл больше не читаем: это не дамп одной таблицы

# начало имени DFF -> тип детали
PREFIX_TYPES = {"fbmp": "FRONT_BUMPER", "rbmp": "REAR_BUMPER", "spl": "SPOILER", "exh": "EXHAUST", "rf": "ROOF",
                "bnt": "HOOD", "wg": "SIDESKIRT", "wheel": "WHEELS"}

_DATA = {}
_state = {"key": None, "sig": None, "time": 0.0, "game": {}}

_ROW = re.compile(r"\s*,?\s*\(((?:'(?:[^'\\]|\\.|'')*'|[^'()])*)\)", re.S)
_VALUE = re.compile(r"'((?:[^'\\]|\\.|'')*)'|([^\s,']+)", re.S)


def documents_dir():
    """Папка «Документы». В Windows её могли перенести, поэтому путь спрашиваем у системы"""
    if os.name == "nt":
        import ctypes
        buf = ctypes.create_unicode_buffer(1024)
        if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0 and buf.value:     # 5 = CSIDL_PERSONAL
            return buf.value
    return os.path.join(os.path.expanduser("~"), "Documents")


def default_dir():
    return os.path.join(documents_dir(), FOLDER)


# ------------------------------------------------------------------ дампы SQL

def _value(m):
    if m[1] is not None:
        return re.sub(r"\\(.)", r"\1", m[1].replace("''", "'"))
    return None if m[2].upper() == "NULL" else m[2]


def read_dump(text):
    """{таблица: [{столбец: значение}]} из INSERT нужных таблиц"""
    out = {}
    for head in re.finditer(r"INSERT INTO `?(\w+)`?\s*(?:\(([^)]*)\))?\s*VALUES", text):
        table = head[1]
        if table not in TABLES:
            continue
        if head[2]:
            cols = re.findall(r"\w+", head[2])
        else:
            create = re.search(r"CREATE TABLE[^(]*`%s` \((.*?)\n\)" % table, text, re.S)
            cols = re.findall(r"^\s*`(\w+)`", create[1], re.M) if create else []
        rows = out.setdefault(table, [])
        pos = head.end()
        while True:
            m = _ROW.match(text, pos)
            if m is None:
                break
            pos = m.end()
            values = [_value(v) for v in _VALUE.finditer(m[1])]
            if len(values) == len(cols):
                rows.append(dict(zip(cols, values)))
    return {t: rows for t, rows in out.items() if rows}


def _read_text(path, encoding="utf-8-sig"):
    with open(path, "r", encoding=encoding, errors="replace") as f:
        return f.read()


def _dump_files(folder):
    """[(время изменения, размер, путь)] дампов в папке, самые свежие первыми"""
    try:
        with os.scandir(folder) as it:
            files = [(e.stat().st_mtime, e.stat().st_size, e.path) for e in it if e.name.lower().endswith(".sql") and e.is_file()]
    except OSError:
        return []
    return sorted((f for f in files if f[1] <= MAX_DUMP), reverse=True)


def _load_dumps(files):
    """Самый свежий файл каждой таблицы. Таблица узнаётся по содержимому, а не по имени файла"""
    tables, sources = {}, {}
    for _mtime, _size, path in files:
        if len(tables) == len(TABLES):
            break
        try:
            found = read_dump(_read_text(path))
        except OSError:
            continue
        for table, rows in found.items():
            if table not in tables:
                tables[table], sources[table] = rows, path
    return tables, sources


def _int(row, col):
    """Число из дампа или None, если такого столбца нет"""
    v = row.get(col)
    try:
        return None if v is None else int(v)
    except ValueError:
        return None


def _from_tables(tables):
    cars = {r["modelid"]: {"n": (r.get("name") or "").strip(), "p": _int(r, "price"), "nopj": _int(r, "is_disable_paintjobs"),
                         "brand": _int(r, "brand"), "year": _int(r, "year_issue"), "seats": _int(r, "max_seats"),
                         "tank": _int(r, "fuel_max"), "trunk": _int(r, "capacity"), "class": _int(r, "class_type"),
                         "fake": "" if r.get("fake_name") in (None, "NULL") else r["fake_name"].strip()}
            for r in tables.get("vehicle_info", ())}
    pjs = {r["id"]: {"n": (r.get("name") or "").strip(), "t": _int(r, "type"), "p": _int(r, "price")}
           for r in tables.get("paintjobs", ())}
    links = {}
    for r in tables.get("paintjobs_vehicle", ()):
        ids = links.setdefault(r["model"], [])
        if r["paintjob"] in pjs and int(r["paintjob"]) not in ids:
            ids.append(int(r["paintjob"]))
    return cars, pjs, links


# ------------------------------------------------------------------ файлы игры

def _lines(path):
    if not path:
        return
    for line in _read_text(path, "cp1251").splitlines():
        line = line.split("#")[0].strip()
        if line:
            yield line, [w.strip() for w in line.split(",")]


def _read_ide(path):
    """[(ID, имя DFF, имя TXD)]"""
    return [(w[0], w[1], w[2]) for _line, w in _lines(path) if len(w) > 2 and w[0].isdigit()]


def _read_carmods(path):
    """{имя DFF машины: [имена DFF деталей]} из раздела mods. Имена делятся запятой или пробелом, как в игре"""
    out, inside = {}, False
    for line, _w in _lines(path):
        if line.lower() == "mods":
            inside = True
        elif line.lower() == "end":
            inside = False
        elif inside:
            car, *parts = [x for x in re.split(r"[\s,]+", line) if x] or [""]
            out[car.lower()] = parts
    return out


def _game_files(root, find):
    """Пути файлов игры. Долгий поиск по папке делается один раз, пока папку не сменили"""
    if _state["game"].get("root") != root:
        _state["game"] = {"root": root}
        for fname, prefer, usual in (("veh_mods.ide", "veh_mods", ("data", "maps", "veh_mods")),
                                     ("CARMODS.DAT", "customsaa2", ("CustomSAA2",)),
                                     ("vehicles.ide", "customsaa2", ("CustomSAA2",))):
            path = os.path.join(root, *usual, fname) if root else ""
            _state["game"][fname] = path if os.path.isfile(path) else find(root, fname, (prefer,))
    return _state["game"]


def game_files():
    """{имя файла: путь} найденных файлов игры"""
    return {k: v for k, v in _state["game"].items() if k != "root"}


def _stat(path):
    try:
        st = os.stat(path)
        return path, st.st_mtime, st.st_size
    except (OSError, TypeError):
        return path, 0, 0


def _load_tuning(path):
    """{ID детали: {n: название, p: цена, t: тип}}"""
    try:
        return json.loads(_read_text(path))["comps"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def _load_brands(path):
    """{номер марки: название}"""
    try:
        text = _read_text(path)
    except OSError:
        return {}
    return {int(m[1]): m[2].strip() for m in re.finditer(r"^[ \t]*(\d+)[ \t=;,]+(\S.*)$", text, re.M)}


def part_type(dff):
    """Тип детали по началу имени её DFF или None"""
    return PREFIX_TYPES.get(dff.lower().split("_")[0])


def load(folder, root, find):
    """Все данные Car Manager. Файлы перечитываются, когда меняются их время или размер"""
    now = time.monotonic()
    if _DATA and _state["key"] == (folder, root) and now - _state["time"] < CHECK_EVERY:
        return _DATA
    files = _dump_files(folder)
    tuning = os.path.join(folder, TUNING_FILE)
    brands = os.path.join(folder, BRANDS_FILE)
    game = _game_files(root, find)
    sig = (root, files, [_stat(p) for p in (tuning, brands, game["veh_mods.ide"], game["CARMODS.DAT"], game["vehicles.ide"])])
    _state.update(key=(folder, root), time=now)
    if _DATA and sig == _state["sig"]:
        return _DATA
    _state["sig"] = sig

    tables, sources = _load_dumps(files)
    cars, pjs, links = _from_tables(tables)
    comps = _load_tuning(tuning)
    mods = {i: (dff, txd) for i, dff, txd in _read_ide(game["veh_mods.ide"])}
    carmods = _read_carmods(game["CARMODS.DAT"])
    # диски подходят всем машинам, остальные детали только тем, у кого они прописаны в CARMODS.DAT
    generic = {int(i) for i, m in mods.items() if part_type(m[0]) == "WHEELS"}
    compat = {}
    by_dff = {m[0].lower(): int(i) for i, m in mods.items()}
    for mid, dff, _txd in _read_ide(game["vehicles.ide"]):
        ids = {by_dff[x.lower()] for x in carmods.get(dff.lower(), ()) if x.lower() in by_dff}
        if ids:
            compat[mid] = ids
    _DATA.clear()
    _DATA.update(cars=cars, pjs=pjs, links=links, comps=comps, generic=generic, compat=compat, mods=mods, carmods=carmods,
                 sources=sources, brands=_load_brands(brands))
    return _DATA


def reset():
    """Забыть найденное: файлы ищутся и читаются заново"""
    _DATA.clear()
    _state["game"] = {}


def remove_bundled_base():
    """Версии 1.2-1.4 привозили базу внутри аддона. Обновление лишние файлы не удаляет, поэтому убираем её здесь"""
    try:
        os.remove(os.path.join(os.path.dirname(os.path.abspath(__file__)), "carmgr_base.json"))
    except OSError:
        pass


def missing_tables(d):
    return [t for t in TABLES if t not in d["sources"]]
