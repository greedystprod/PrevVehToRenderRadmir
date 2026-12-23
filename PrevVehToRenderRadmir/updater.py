# updater: проверка и установка обновлений аддона из релизов GitHub.
# Токенов в аддоне нет и быть не должно: репозиторий с релизами открытый.
import ast
import json
import os
import re
import shutil
import tempfile
import threading
import urllib.error
import urllib.request
import zipfile

import bpy
from bpy.types import Operator, Panel

GITHUB_REPO = "greedystprod/PrevVehToRenderRadmir"        # "владелец/репозиторий"
API_URL = "https://api.github.com/repos/%s/releases/latest"
TIMEOUT = 15            # секунд на запрос
AUTO_DELAY = 5.0        # секунд от запуска Blender до проверки

ADDON_ID = __package__
ADDON_DIR = os.path.dirname(os.path.abspath(__file__))
ASSET_NAME = "PrevVehToRenderRadmir.zip"
ZIP_ROOT = "PrevVehToRenderRadmir/"     # папка аддона внутри архива релиза

# state: idle, busy, latest, available, installed, error
_status = {"state": "idle", "text": "", "tag": "", "url": "", "notes": ""}


class UpdateError(Exception):
    pass


def _read_version(source):
    """version из bl_info. Код аддона при этом не запускается"""
    for node in ast.parse(source).body:
        if isinstance(node, ast.Assign) and any(getattr(t, "id", "") == "bl_info" for t in node.targets):
            return tuple(ast.literal_eval(node.value)["version"])
    raise UpdateError("В архиве нет bl_info")


def current_version():
    """Версия файлов на диске: после обновления она новая ещё до перезапуска"""
    with open(os.path.join(ADDON_DIR, "__init__.py"), encoding="utf-8") as f:
        return _read_version(f.read())


def _tag_version(tag):
    m = re.fullmatch(r"v?(\d+(?:\.\d+)*)", tag.strip())
    if m is None:
        raise UpdateError("Непонятный номер релиза: %s" % tag)
    return tuple(int(x) for x in m.group(1).split("."))


def _is_newer(a, b):
    n = max(len(a), len(b))
    return a + (0,) * (n - len(a)) > b + (0,) * (n - len(b))


def _text(version):
    return ".".join(str(x) for x in version)


def _get(url, accept):
    req = urllib.request.Request(url, headers={"Accept": accept, "User-Agent": "addon-updater"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
            return r.read()
    except urllib.error.HTTPError as e:
        if e.code == 404:
            raise UpdateError("На GitHub нет релиза или репозиторий закрыт")
        if e.code in (403, 429):
            raise UpdateError("GitHub временно ограничил запросы, попробуйте через час")
        raise UpdateError("GitHub ответил ошибкой %d" % e.code)
    except OSError as e:
        raise UpdateError("Нет связи с GitHub: %s" % e)


def fetch_latest():
    """(номер релиза, ссылка на архив, описание) последнего релиза"""
    data = json.loads(_get(API_URL % GITHUB_REPO, "application/vnd.github+json"))
    for asset in data.get("assets", ()):
        if asset["name"] == ASSET_NAME:
            return data["tag_name"], asset["browser_download_url"], data.get("body") or ""
    raise UpdateError("В релизе %s нет файла %s" % (data.get("tag_name"), ASSET_NAME))


def backup_dir():
    """Папка с прошлой версией. Лежит вне папки аддонов, чтобы Blender не принял её за аддон"""
    return os.path.join(bpy.utils.user_resource('DATAFILES'), "PrevVehToRenderRadmir_backup")


def _read_package(path, tag):
    """{имя файла: содержимое} из архива релиза. Всё проверяется до записи на диск"""
    files = {}
    with zipfile.ZipFile(path) as z:
        for info in z.infolist():
            if info.is_dir():
                continue
            name = info.filename
            rel = name[len(ZIP_ROOT):]
            if not name.startswith(ZIP_ROOT) or not re.fullmatch(r"[A-Za-z0-9_.-]+", rel) or rel.startswith("."):
                raise UpdateError("Лишний файл в архиве: %s" % name)
            files[rel] = z.read(info)
    if "__init__.py" not in files:
        raise UpdateError("В архиве нет __init__.py")
    for rel, data in files.items():
        if rel.endswith(".py"):
            try:
                ast.parse(data)
            except (SyntaxError, ValueError) as e:
                raise UpdateError("Ошибка в файле %s: %s" % (rel, e))
    version = _read_version(files["__init__.py"].decode("utf-8"))
    if _is_newer(version, _tag_version(tag)) or _is_newer(_tag_version(tag), version):
        raise UpdateError("Релиз %s, а в bl_info версия %s" % (tag, _text(version)))
    return files


def _addon_files(folder):
    return [f for f in os.listdir(folder) if os.path.isfile(os.path.join(folder, f))]


def _restore(folder):
    """Возвращает папку аддона к копии из folder"""
    keep = set(_addon_files(folder))
    for f in keep:
        shutil.copy2(os.path.join(folder, f), os.path.join(ADDON_DIR, f))
    for f in _addon_files(ADDON_DIR):
        if f not in keep:
            os.remove(os.path.join(ADDON_DIR, f))


def install_files(files):
    """Копирует текущую версию в backup_dir и ставит новую. Если запись сорвалась, возвращает всё как было"""
    backup = backup_dir()
    fresh = backup + "_new"
    shutil.rmtree(fresh, ignore_errors=True)
    os.makedirs(fresh)
    for f in _addon_files(ADDON_DIR):
        shutil.copy2(os.path.join(ADDON_DIR, f), os.path.join(fresh, f))
    shutil.rmtree(backup, ignore_errors=True)
    os.rename(fresh, backup)
    try:
        for rel, data in files.items():
            with open(os.path.join(ADDON_DIR, rel), "wb") as f:
                f.write(data)
    except OSError as e:
        _restore(backup)
        raise UpdateError("Не удалось записать файлы, вернул прошлую версию: %s" % e)


# ---------------------------------------------------------------- фоновая работа: Blender не зависает на запросе

def _job_check(install=False):
    tag, url, notes = fetch_latest()
    if not _is_newer(_tag_version(tag), current_version()):
        _status.update(state="latest", text="Установлена последняя версия")
        return
    _status.update(tag=tag, url=url, notes=notes)
    if install:
        _job_install()
    else:
        _status.update(state="available", text="Есть версия %s" % tag)


def _job_auto():
    """Проверка при запуске: новая версия ставится сразу"""
    _job_check(install=True)


def _job_install():
    tag = _status["tag"]
    with tempfile.TemporaryDirectory() as tmp:
        path = os.path.join(tmp, ASSET_NAME)
        with open(path, "wb") as f:
            f.write(_get(_status["url"], "application/octet-stream"))
        try:
            files = _read_package(path, tag)
        except zipfile.BadZipFile:
            raise UpdateError("Архив скачался битым, попробуйте ещё раз")
    install_files(files)
    _status.update(state="installed", text="Установлена %s, перезапустите Blender" % tag)


def _run(job):
    try:
        job()
    except UpdateError as e:
        _status.update(state="error", text=str(e))
    except Exception as e:
        _status.update(state="error", text="Ошибка обновления: %s" % e)


def _redraw():
    """Перерисовывает панель, пока идёт фоновая работа"""
    for win in bpy.context.window_manager.windows:
        for area in win.screen.areas:
            if area.type in {'VIEW_3D', 'PREFERENCES'}:
                area.tag_redraw()
    return 0.3 if _status["state"] == "busy" else None


def _start(job, text):
    _status.update(state="busy", text=text)
    threading.Thread(target=_run, args=(job,), daemon=True).start()
    if not bpy.app.timers.is_registered(_redraw):
        bpy.app.timers.register(_redraw, first_interval=0.3)


class VSIM_OT_update_check(Operator):
    bl_idname = "vsim.update_check"
    bl_label = "Check for updates"
    bl_description = "Проверить на GitHub, вышла ли новая версия аддона"

    @classmethod
    def poll(cls, context):
        return _status["state"] not in {"busy", "installed"}

    def execute(self, context):
        _start(_job_check, "Проверяю...")
        return {'FINISHED'}


class VSIM_OT_update_install(Operator):
    bl_idname = "vsim.update_install"
    bl_label = "Install update"
    bl_description = "Скачать новую версию с GitHub и поставить. Прошлая версия сохраняется, её можно вернуть"

    @classmethod
    def poll(cls, context):
        return _status["state"] == "available"

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        _start(_job_install, "Скачиваю...")
        return {'FINISHED'}


class VSIM_OT_update_rollback(Operator):
    bl_idname = "vsim.update_rollback"
    bl_label = "Restore previous version"
    bl_description = "Вернуть версию аддона, которая стояла до последнего обновления"

    @classmethod
    def poll(cls, context):
        return _status["state"] != "busy" and os.path.isfile(os.path.join(backup_dir(), "__init__.py"))

    def invoke(self, context, event):
        return context.window_manager.invoke_confirm(self, event)

    def execute(self, context):
        try:
            _restore(backup_dir())
        except OSError as e:
            self.report({'ERROR'}, "Не удалось вернуть прошлую версию: %s" % e)
            return {'CANCELLED'}
        _status.update(state="installed", text="Возвращена %s, перезапустите Blender" % _text(current_version()))
        return {'FINISHED'}


class VSIM_PT_UpdatePanel(Panel):
    bl_label = "Updates"
    bl_idname = "VSIM_PT_UpdatePanel"
    bl_space_type = 'VIEW_3D'
    bl_region_type = 'UI'
    bl_category = 'PrevVehToRenderRadmir'
    bl_options = {'DEFAULT_CLOSED'}
    bl_order = 100

    def draw(self, context):
        col = self.layout.column(align=True)
        col.operator("vsim.update_check", icon='FILE_REFRESH')
        if _status["state"] == "available":
            col.operator("vsim.update_install", icon='IMPORT')
        if _status["text"]:
            col.label(text=_status["text"], icon='ERROR' if _status["state"] == "error" else 'INFO')
        if _status["state"] == "available":
            for line in _status["notes"].splitlines()[:8]:
                col.label(text=line)
        col.operator("vsim.update_rollback", icon='LOOP_BACK')


classes = (VSIM_OT_update_check, VSIM_OT_update_install, VSIM_OT_update_rollback, VSIM_PT_UpdatePanel)


def _auto_update():
    """Один раз после запуска Blender, если в настройках стоит галочка"""
    addon = bpy.context.preferences.addons.get(ADDON_ID)
    if addon is not None and addon.preferences.auto_update and _status["state"] == "idle":
        _start(_job_auto, "Проверяю обновления...")


def register():
    for cls in classes:
        bpy.utils.register_class(cls)
    if not bpy.app.background:
        bpy.app.timers.register(_auto_update, first_interval=AUTO_DELAY)


def unregister():
    if bpy.app.timers.is_registered(_auto_update):
        bpy.app.timers.unregister(_auto_update)
    if bpy.app.timers.is_registered(_redraw):
        bpy.app.timers.unregister(_redraw)
    for cls in reversed(classes):
        bpy.utils.unregister_class(cls)
