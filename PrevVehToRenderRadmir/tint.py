"""Прозрачность стёкол. Исходная альфа хранится в цвете материала DragonFF и не меняется, всё считается от неё"""
import bpy

from . import transparency

NODE = "VSIM_TINT"          # узел: альфа материала * множитель тонировки
KEY = "vsim_tint"           # пометка: альфа материала изменена ползунками
LIMIT = 0.95                # Glass tint меняет материалы с исходной альфой ниже этой
TONERS = (("toner_f", "Toner F", "lob_steklo", "лобовое стекло"),
          ("toner_m", "Toner M", "pered_steklo", "передние боковые стёкла"),
          ("toner_r", "Toner R", "zad_steklo", "задние стёкла"))
_busy = [False]


def toner_of(mt):
    """toner_f, toner_m, toner_r или None по текстуре материала"""
    tex = transparency._parts(mt)[1]
    if tex is None:
        return None
    names = (tex.label.lower(), tex.image.name.lower())
    return next((prop for prop, _title, texture, _what in TONERS if any(n.startswith(texture) for n in names)), None)


def _glass():
    """[(материал, BSDF, исходная альфа, ползунок стекла или None)] материалов, на которые действует тонировка"""
    from . import carmgr
    out = []
    for mt in transparency.dff_materials():
        bsdf, tex = transparency._parts(mt)
        if bsdf is None:
            continue
        alpha = transparency.color_alpha(mt, bsdf)
        if carmgr.main().is_clear_turn(mt, tex, alpha):
            continue
        toner = toner_of(mt)
        if toner or alpha < LIMIT:
            out.append((mt, bsdf, alpha, toner))
    return out


def originals():
    """{ползунок: исходная альфа} стёкол, которые есть в машине"""
    out = {}
    for _mt, _bsdf, alpha, toner in _glass():
        if toner:
            out[toner] = max(alpha, out.get(toner, 0.0))
    return out


def _touched(cm):
    return set(filter(None, cm.toners_on.split(",")))


def active(cm):
    return abs(cm.glass_tint - 1.0) > 1e-4 or bool(_touched(cm))


def sync(scene):
    """Ползунки стёкол, которые не трогали, показывают исходную альфу из DFF"""
    cm = scene.vsim_cm
    touched, found = _touched(cm), originals()
    _busy[0] = True
    try:
        for prop, *_rest in TONERS:
            if prop not in touched:
                setattr(cm, prop, found.get(prop, 1.0))
    finally:
        _busy[0] = False


def _clear(mt, bsdf, alpha):
    nt, socket = mt.node_tree, bsdf.inputs["Alpha"]
    node = nt.nodes.get(NODE)
    if node is not None:
        old = nt.nodes.get(mt.get("vsim_tint_src", ""))         # так связь хранили версии до 1.15
        source = old.outputs[0] if old is not None else node.inputs[0].links[0].from_socket if node.inputs[0].is_linked else None
        nt.nodes.remove(node)
        if source is not None:
            nt.links.new(source, socket)
    elif (KEY in mt or "vsim_tint_orig" in mt) and not socket.is_linked:
        socket.default_value = alpha
    if "vsim_tint_blend" in mt:
        mt.blend_method = mt["vsim_tint_blend"]
    for key in (KEY, "vsim_tint_src", "vsim_tint_orig", "vsim_tint_blend"):
        if key in mt:
            del mt[key]


def clear():
    """Исходные альфы всем материалам"""
    for mt in transparency.dff_materials():
        bsdf = transparency._parts(mt)[0]
        if bsdf is not None:
            _clear(mt, bsdf, transparency.color_alpha(mt, bsdf))


def apply(scene):
    cm = scene.vsim_cm
    touched = _touched(cm)
    for mt, bsdf, alpha, toner in _glass():
        if toner:
            factor = getattr(cm, toner) / alpha if toner in touched and alpha > 0 else 1.0
        else:
            factor = min(cm.glass_tint, 1.0 / alpha) if alpha > 0 else 1.0
        if abs(factor - 1.0) < 1e-4:
            _clear(mt, bsdf, alpha)
            continue
        nt, socket = mt.node_tree, bsdf.inputs["Alpha"]
        node = nt.nodes.get(NODE)
        if node is not None and KEY not in mt:                  # узел от версии до 1.15
            _clear(mt, bsdf, alpha)
            node = None
        mt[KEY] = 1
        if node is None and socket.is_linked:
            node = nt.nodes.new("ShaderNodeMath")
            node.name = node.label = NODE
            node.operation = 'MULTIPLY'
            node.use_clamp = True
            node.location = (bsdf.location.x - 220, bsdf.location.y - 520)
            nt.links.new(socket.links[0].from_socket, node.inputs[0])
            nt.links.new(node.outputs[0], socket)
        if node is not None:
            node.inputs[1].default_value = factor
        else:
            socket.default_value = alpha * factor


def reset(scene):
    """Ползунки и альфы как после импорта DFF"""
    cm = scene.vsim_cm
    _busy[0] = True
    try:
        cm.glass_tint = 1.0
        cm.toners_on = ""
    finally:
        _busy[0] = False
    clear()
    sync(scene)


def reset_toner(scene, prop):
    """Одно стекло: альфа и ползунок как в DFF"""
    cm = scene.vsim_cm
    cm.toners_on = ",".join(sorted(_touched(cm) - {prop}))
    apply(scene)
    sync(scene)


def on_glass(_self, context):
    if not _busy[0]:
        apply(context.scene)


def on_toner(prop):
    def update(self, context):
        if not _busy[0]:
            self.toners_on = ",".join(sorted(_touched(self) | {prop}))
            apply(context.scene)
    return update


class VSIM_OT_tint_reset(bpy.types.Operator):
    bl_idname = "vsim.tint_reset"
    bl_label = "Вернуть исходные альфы"
    bl_description = "Вернуть всем материалам альфу, которая была в DFF при импорте, и поставить ползунки на место"
    bl_options = {'REGISTER', 'UNDO'}

    def execute(self, context):
        reset(context.scene)
        return {'FINISHED'}
