"""Прозрачность материалов как в игре: альфа цвета из DragonFF, умноженная на альфу текстуры, и подходящий Blend Mode"""
import re

import bpy

NODE = "VSIM_ALPHA"         # узел: альфа текстуры * альфа цвета
CUT_SHARE = 0.01            # доля точек с альфой, меньше которой материал считается непрозрачным
KEY = "vsim_alpha"          # пометка на материале: для какой альфы и текстуры он уже настроен
SAMPLES = 200000            # точек на материал: проверяются только те места текстуры, что есть на развёртке
OPAQUE_FROM = 0.98          # альфа цвета 254 из 255 в DFF только включает прозрачность текстуры, сама она ничего не меняет
SEMI_SHARE = 0.1            # доля полупрозрачных точек, с которой материалу нужен Blend. Меньше бывает у вырезов по краю


def _parts(mt):
    """(BSDF, узел текстуры с картинкой или None)"""
    bsdf = next((n for n in mt.node_tree.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if bsdf is None:
        return None, None
    nodes = [link.from_node for link in bsdf.inputs["Base Color"].links] + list(mt.node_tree.nodes)
    return bsdf, next((n for n in nodes if n.type == 'TEX_IMAGE' and n.image is not None
                       and not n.name.startswith("VSIM")), None)


def _alpha_map(image, cache):
    """Альфа картинки массивом [y, x], None если она везде 1 или картинка не читается"""
    import numpy as np
    if image.name not in cache:
        w, h = image.size
        cache[image.name] = None
        if w and h and image.channels == 4:
            px = np.empty(w * h * 4, dtype=np.float32)
            image.pixels.foreach_get(px)
            alpha = px[3::4]
            if alpha.min() < 0.99:
                cache[image.name] = alpha.reshape(h, w).copy()
    return cache[image.name]


def _shares(mt, objects, alpha):
    """(доля полупрозрачных точек, доля пустых) на тех кусках текстуры, которые видны на модели"""
    import numpy as np
    tris = []
    for o in objects:
        me = o.data
        slots = [i for i, s in enumerate(o.material_slots) if s.material is mt]
        if not slots or not me.uv_layers:
            continue
        me.calc_loop_triangles()
        n = len(me.loop_triangles)
        loops, mats = np.empty(n * 3, dtype=np.int32), np.empty(n, dtype=np.int32)
        me.loop_triangles.foreach_get("loops", loops)
        me.loop_triangles.foreach_get("material_index", mats)
        uv = np.empty(len(me.loops) * 2, dtype=np.float32)
        me.uv_layers[0].data.foreach_get("uv", uv)
        tris.append(uv.reshape(-1, 2)[loops.reshape(-1, 3)[np.isin(mats, slots)]])
    tris = np.concatenate(tris) if tris else np.empty((0, 3, 2), dtype=np.float32)
    if not len(tris):
        return 0.0, 0.0
    per = max(4, min(500, SAMPLES // len(tris)))
    r = np.random.default_rng(0).random((per, 2))
    r[r.sum(axis=1) > 1] = 1 - r[r.sum(axis=1) > 1]
    weights = np.column_stack((1 - r.sum(axis=1), r))
    uv = np.nan_to_num(np.einsum("pc,tcd->tpd", weights, tris).reshape(-1, 2))
    h, w = alpha.shape
    a = alpha[np.floor(uv[:, 1] * h).astype(np.int64) % h, np.floor(uv[:, 0] * w).astype(np.int64) % w]
    return float(((a > 0.05) & (a < 0.95)).mean()), float((a <= 0.05).mean())


def _set_mode(mt, mode):
    if "vsim_look_blend" in mt:         # включена проверка отражений, она вернёт этот режим, когда её выключат
        mt["vsim_look_blend"] = mode
    elif hasattr(mt, "blend_method"):
        mt.blend_method = mode


def color_alpha(mt, bsdf):
    """Альфа цвета из DFF. Её показывает и экспортирует DragonFF, здесь она только читается"""
    const = mt.node_tree.nodes.get("DragonFF_BaseColorConst")       # так её хранит наш DragonFF, стандартный в самом BSDF
    return (const.outputs[0] if const is not None else bsdf.inputs["Base Color"]).default_value[3]


def _state(mt):
    """(BSDF, узел текстуры, альфа цвета, строка состояния), None если настраивать нечего"""
    bsdf, tex = _parts(mt)
    if bsdf is None:
        return None
    color = color_alpha(mt, bsdf)
    if tex is not None and "vsim_pj_orig" in tex:       # стоит винил: считается родная текстура
        name = tex["vsim_pj_orig"]
    else:
        name = tex.image.name if tex is not None else ""
    state = "%.3f|%s" % (color, name)
    return None if mt.get(KEY) == state else (bsdf, tex, color, state)


def _setup(mt, found, objects, cache):
    bsdf, tex, color, state = found
    mt[KEY] = state
    nt, socket = mt.node_tree, bsdf.inputs["Alpha"]
    node = nt.nodes.get(NODE)
    source = socket.links[0].from_node if socket.is_linked else None
    if node is None and source is not None and source.type == 'TEX_IMAGE' and color < OPAQUE_FROM:
        node = nt.nodes.new("ShaderNodeMath")
        node.name = node.label = NODE
        node.operation = 'MULTIPLY'
        node.location = (bsdf.location.x - 220, bsdf.location.y - 320)
        nt.links.new(source.outputs["Alpha"], node.inputs[0])
        nt.links.new(node.outputs[0], socket)
    if node is not None:
        node.inputs[1].default_value = color
    elif source is None:
        socket.default_value = color
    alpha = _alpha_map(tex.image, cache) if tex is not None else None
    semi, empty = _shares(mt, objects, alpha) if alpha is not None and color >= OPAQUE_FROM else (0.0, 0.0)
    _set_mode(mt, 'BLEND' if color < OPAQUE_FROM or semi > SEMI_SHARE else 'CLIP' if semi + empty > CUT_SHARE else 'OPAQUE')


def dff_materials():
    """{материал: {объекты}} моделей из коллекций *.dff"""
    objects = {o for col in bpy.data.collections if re.match(r".+\.dff(\.\d+)?$", col.name.lower())
               for o in col.all_objects if o.type == 'MESH'}
    users = {}
    for o in objects:
        for slot in o.material_slots:
            mt = slot.material
            if mt is not None and mt.node_tree and mt.library is None:
                users.setdefault(mt, set()).add(o)
    return users


def apply():
    """Настраивает материалы моделей из коллекций *.dff. Уже настроенные не трогает, ручной Blend Mode остаётся.
    Возвращает число настроенных"""
    todo = [(mt, found, objs) for mt, objs in dff_materials().items() for found in [_state(mt)] if found]
    if not todo:
        return 0
    from . import tint
    tinted = [s for s in bpy.data.scenes if tint.active(s.vsim_cm)]
    if tinted:                          # тонировка кладётся поверх родной прозрачности
        tint.clear()
    cache = {}
    for mt, found, objs in todo:
        _setup(mt, found, objs, cache)
    for scene in tinted:
        tint.apply(scene)
    return len(todo)
