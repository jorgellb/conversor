"""Con qué codificación se guarda un audio editado para que no pierda nada que nadie haya pedido (D-431).

Lo que venía sin pérdida sigue sin pérdida y con sus bits: antes, cortar un WAV de 24 bits lo dejaba en 16 y un M4A en ALAC (el de
las notas de voz del iPhone en máxima calidad) salía en AAC. Lo que venía comprimido sale con algo más de tasa que el original, que
compensa la segunda compresión: un MP3 de 320 kbps no baja a 190 ni una nota de voz de 16 kbps se multiplica por seis.
"""
from __future__ import annotations

# (contenedor, codificación, extensión)
Format = tuple[str, list[str], str]

STEPS = (24, 32, 40, 48, 56, 64, 80, 96, 112, 128, 160, 192, 224, 256, 320)
# Calidad de Vorbis que da cada tasa en estéreo a 44,1 kHz.
VORBIS = ((96, 2), (112, 3), (128, 4), (160, 5), (192, 6), (224, 7), (256, 8))
LOSSLESS = {"flac", "alac", "wmalossless", "ape", "tta", "wavpack"}


def bits_of(stream: dict) -> int:
    """Bits por muestra de un audio sin pérdida; 0 si viene comprimido con pérdida, donde no significan nada."""
    if not is_lossless(stream):
        return 0
    return max(int(stream.get(k) or 0) for k in ("bits_per_raw_sample", "bits_per_sample"))


def is_lossless(stream: dict) -> bool:
    codec = str(stream.get("codec_name") or "")
    return codec in LOSSLESS or codec.startswith("pcm_")


def _pcm(stream: dict, order: str) -> list[str]:
    codec, bits = str(stream.get("codec_name") or ""), bits_of(stream)
    if codec.startswith(("pcm_f32", "pcm_f64")):
        kind = codec[4:7]
    elif codec in ("pcm_alaw", "pcm_mulaw") and order == "le":  # grabaciones de centralitas
        return ["-c:a", codec]
    else:
        kind = "s32" if bits > 24 else "s24" if bits > 16 else "s16"
    return ["-c:a", f"pcm_{kind}{order}"]


def rate_for(stream: dict, low: int, high: int) -> int | None:
    """Los kbps de salida: un escalón por encima de los del original, entre `low` por canal y `high`. None si no se saben o el
    original es sin pérdida, cuya tasa no dice nada."""
    kbps = float(stream.get("kbps") or 0)
    if kbps <= 0 or bits_of(stream):
        return None
    channels = min(2, int(stream.get("channels") or 2))
    wanted = max(kbps * 1.15, low * channels)
    return min(high, next((s for s in STEPS if s >= wanted), STEPS[-1]))


def mp3(stream: dict) -> Format:
    rate = int(stream.get("sample_rate") or 44100)
    kbps = rate_for(stream, 48, 64 if rate <= 12000 else 160 if rate <= 24000 else 320)  # lo más que admite el MP3 a esa frecuencia
    return "mp3", ["-c:a", "libmp3lame", *(["-b:a", f"{kbps}k"] if kbps else ["-q:a", "2"])], "mp3"


def wav(stream: dict) -> Format:
    return "wav", _pcm(stream, "le"), "wav"


def _aac(stream: dict) -> list[str]:
    return ["-c:a", "aac", "-b:a", f"{rate_for(stream, 64, 320) or 192}k"]


def vorbis_quality(kbps: float, stream: dict, channels: int) -> int:
    kbps *= (2 if channels == 1 else 1) * (44100 / int(stream.get("sample_rate") or 44100)) ** 0.5
    return next((q for k, q in VORBIS if kbps <= k), 9)


def _ogg(stream: dict) -> list[str]:
    codec = stream.get("codec_name")
    if codec == "opus":
        return ["-c:a", "libopus", "-b:a", f"{rate_for(stream, 24, 256) or 96}k"]
    if codec == "flac":
        return _flac(stream)
    return ["-c:a", "libvorbis", "-q:a", str(vorbis_quality(rate_for(stream, 48, 320) or 160, stream, int(stream.get("channels") or 2)))]


def _flac(stream: dict) -> list[str]:
    return ["-c:a", "flac", *(["-sample_fmt", "s32", "-bits_per_raw_sample", "24"] if bits_of(stream) > 16 else ["-sample_fmt", "s16"])]


def same(ext: str, stream: dict) -> Format | None:
    """La codificación del propio original, o None si FFmpeg no sabe escribirla (AMR)."""
    if ext == "mp3":
        return mp3(stream)
    if ext == "wav":
        return wav(stream)
    if ext == "aiff":
        return "aiff", _pcm(stream, "be"), "aiff"
    if ext == "flac":
        return "flac", _flac(stream), "flac"
    if ext in ("m4a", "mp4"):
        deep = bits_of(stream) > 16
        alac = ["-c:a", "alac", "-sample_fmt", "s32p" if deep else "s16p", *(["-bits_per_raw_sample", "24"] if deep else [])]
        return "ipod", alac if stream.get("codec_name") == "alac" else _aac(stream), "m4a"
    if ext == "aac":
        return "adts", _aac(stream), "aac"
    if ext in ("ogg", "opus"):
        return "ogg", ["-c:a", "libopus", "-b:a", f"{rate_for(stream, 24, 256) or 96}k"] if ext == "opus" else _ogg(stream), ext
    if ext == "wma":
        return "asf", ["-c:a", "wmav2", "-b:a", f"{rate_for(stream, 64, 320) or 192}k"], "wma"
    return None


# Lo que se puede cortar sin volver a comprimir → cuánto antes hay que empezar y cuánto después acabar para que no falte nada de
# lo pedido, en muestras: el primer trozo de cada formato necesita al anterior, y los MP3 llevan además el retardo del codificador.
COPYABLE = {"mp3": (1105 + 1152, 0), "aac": (1024, 0), "opus": (1300, 0), "vorbis": (2048, 0), "wmav1": (2048, 2048), "wmav2": (2048, 2048)}
CONTAINERS = {"mp3": {"mp3"}, "m4a": {"aac"}, "mp4": {"aac"}, "aac": {"aac"}, "ogg": {"vorbis", "opus"}, "opus": {"opus"}, "wma": {"wmav1", "wmav2"}}


def copy_margin(ext: str, stream: dict) -> tuple[float, float] | None:
    """Los segundos que hay que ensanchar por delante y por detrás un corte sin recodificar, o None si ese audio no se puede cortar así."""
    codec = str(stream.get("codec_name") or "")
    if codec not in CONTAINERS.get(ext, ()):
        return None
    before, after = COPYABLE[codec]
    rate = int(stream.get("sample_rate") or 44100)
    return before / rate, after / rate
