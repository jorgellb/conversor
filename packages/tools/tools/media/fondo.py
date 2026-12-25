"""quitar-fondo (7.11): el modelo de `REMBG_MODEL` (6.4), ya descargado en la imagen; nunca bria-rmbg.

Se usan los modelos que publica rembg, pero no su biblioteca: importarla ocupa 480 MB, y con el modelo cargado una foto de
móvil no cabía en la memoria del worker. Aquí se llama a onnxruntime y el borde lo decide `recorte`.
"""
from __future__ import annotations

import threading
from pathlib import Path

import numpy as np

from core.errors import ErrorCode, ToolError
from core.settings import Settings
from tools.base import ToolContext, derived_name, open_image
from tools.modos import screen
from tools.pdf.common import with_batch_zip

# Lado de la imagen que espera cada modelo, y media y desviación de cada color con las que se entrenó.
MODELS = {"u2net": (320, (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)),
          "isnet-general-use": (1024, (0.5, 0.5, 0.5), (1.0, 1.0, 1.0))}
# El WEBP no pasa de 16.383 puntos por lado, y sin pérdida necesita 13 bytes por punto para codificarse.
WEBP_SIDE, WEBP_PIXELS = 16_383, 60_000_000
_models: dict[str, Model] = {}
_lock = threading.Lock()

NOTES = {
    "es": {"jpg_background": "El JPG no admite transparencia: el fondo va en {color}.",
           "webp_size": "La imagen es demasiado grande para WEBP: se entrega en PNG, que también guarda la transparencia."},
    "en": {"jpg_background": "JPG has no transparency: the background is {color}.",
           "webp_size": "The image is too big for WEBP: it is delivered as PNG, which also keeps the transparency."},
}


def model_path(settings: Settings) -> Path:
    name = settings.REMBG_MODEL.strip()
    if "bria" in name.lower() or name not in MODELS:
        # 11 y 6.4: bria-rmbg exige un acuerdo de pago para uso comercial; solo se admiten u2net e isnet-general-use.
        raise ToolError(ErrorCode.ENGINE_FAILED, f"Modelo de rembg no admitido: {name}")
    path = Path(settings.REMBG_HOME) / "models" / name / f"{name}.onnx"
    if not path.is_file():
        raise ToolError(ErrorCode.ENGINE_FAILED, f"Falta el modelo {name} en {settings.REMBG_HOME}")
    return path


class Model:
    """Dice qué puntos de una imagen son la figura: una máscara cuadrada de `side` puntos, de 0 a 1."""

    def __init__(self, path: Path, threads: int):
        import onnxruntime

        self.path = path
        self.side, mean, deviation = MODELS[path.stem]
        self.mean, self.deviation = np.array(mean, np.float32), np.array(deviation, np.float32)
        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads, options.inter_op_num_threads = max(1, threads), 1
        # Sin guardarse la memoria de una vez para otra ni duplicar los pesos: 340 MB en vez de 770.
        options.enable_cpu_mem_arena = options.enable_mem_pattern = False
        options.graph_optimization_level = onnxruntime.GraphOptimizationLevel.ORT_ENABLE_BASIC
        options.add_session_config_entry("session.disable_prepacking", "1")
        self.session = onnxruntime.InferenceSession(str(path), options, providers=["CPUExecutionProvider"])

    def __call__(self, img) -> np.ndarray:
        from PIL import Image

        dots = np.asarray(img.convert("RGB").resize((self.side, self.side), Image.LANCZOS), np.float32)
        dots = (dots / max(float(dots.max()), 1e-6) - self.mean) / self.deviation
        found = self.session.run(None, {self.session.get_inputs()[0].name: dots.transpose(2, 0, 1)[None]})[0][0, 0]
        low, high = float(found.min()), float(found.max())
        return (found - low) / max(high - low, 1e-6)


def loaded_model(settings: Settings) -> Model:
    """El modelo configurado, uno por proceso (cargarlo cuesta un par de segundos)."""
    path = model_path(settings)
    with _lock:
        if path.stem not in _models:
            _models[path.stem] = Model(path, settings.THREADS)
        return _models[path.stem]


def _hex(color: str) -> tuple[int, int, int]:
    c = color.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def _backed(img):
    """La imagen en RGB y, si traía partes transparentes, su transparencia: el modelo las ve sobre blanco, o sobre negro
    si el dibujo es claro (un logotipo blanco sobre blanco no se ve)."""
    from PIL import Image, ImageStat

    if not img.has_transparency_data:
        return img if img.mode == "RGB" else img.convert("RGB"), None
    img = img if img.mode == "RGBA" else img.convert("RGBA")
    clear = img.getchannel("A")
    if clear.getextrema()[0] == 255:
        return img.convert("RGB"), None
    small = img.copy() if max(img.size) <= 500 else img.resize((500, max(1, round(500 * img.height / img.width))), Image.NEAREST)
    light = ImageStat.Stat(small.convert("L"), mask=small.getchannel("A").point(lambda v: 255 if v > 127 else 0))
    back = Image.new("RGB", img.size, "black" if light.count[0] and light.mean[0] > 170 else "white")
    back.paste(img, mask=clear)
    return back, clear


def _seen(img, settings: Settings):
    """La foto derecha y con los colores de la pantalla, sin copiarla: a 100 megapíxeles cada copia son 300 MB, y el worker
    tiene 1,5 GB para todo."""
    from PIL import ImageOps

    try:
        ImageOps.exif_transpose(img, in_place=True)
    except (ValueError, TypeError, SyntaxError):  # EXIF ilegible: se deja como está
        pass
    return screen(img, settings.CMYK_ICC_PROFILE, in_place=True)


def run(ctx: ToolContext) -> list[dict]:
    from tools.media.recorte import cut_out

    o = ctx.options
    color = o.color if (o.fondo == "color" or o.formato == "jpg") else None
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        notes = []
        model = loaded_model(ctx.settings)
        with open_image(inp.path, ctx.settings.IMAGE_MAX_PIXELS) as img:
            photo, clear = _backed(_seen(img, ctx.settings))
            cut = cut_out(model, photo, o.bordes_finos, _hex(color) if color else None, o.recortar, clear)
            del photo, clear
        ext = o.formato
        if ext == "webp" and (max(cut.size) > WEBP_SIDE or cut.width * cut.height > WEBP_PIXELS):
            ext = "png"
            notes.append(NOTES.get(ctx.locale, NOTES["es"])["webp_size"])
        elif ext == "webp" and cut.width * cut.height > WEBP_PIXELS // 2:  # al codificador le hace falta el sitio del modelo
            _models.clear()
            model = None
        name = derived_name(inp.name, "-sin-fondo", ext)
        dst = ctx.output(name)
        if ext == "jpg":
            cut.save(dst, format="JPEG", quality=92, optimize=True)
        elif ext == "webp":
            cut.save(dst, format="WEBP", lossless=True)
        else:
            cut.save(dst, format="PNG")
        entry = {"path": str(dst), "name": name}
        if ext == "jpg" and o.fondo != "color":
            notes.append(NOTES.get(ctx.locale, NOTES["es"])["jpg_background"].format(color=o.color))
        if notes:
            entry["note"] = " ".join(notes)
        outputs.append(entry)
    return with_batch_zip(ctx, outputs, "imagenes-sin-fondo.zip")
