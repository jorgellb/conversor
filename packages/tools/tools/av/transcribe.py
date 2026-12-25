"""transcribir-audio y video-a-subtitulos (7.10): faster-whisper local en CPU (6.4), sin red y sin PyAV.

- FFmpeg (proceso aparte, la compilación LGPL de la imagen) decodifica la pista de audio a PCM mono de 16 kHz en el
  disco de trabajo; faster-whisper recibe las muestras. Así no hace falta PyAV, cuyas ruedas traen x264 y x265 (GPL)
  dentro de libavcodec (D-111).
- El modelo (`WHISPER_MODEL`, small en int8 por defecto; medium opcional) está en la imagen, en `WHISPER_HOME`, con su
  SHA-256 comprobado al construirla; nunca se descarga al ejecutar.
- El audio largo se transcribe por tramos de unos 20 minutos cortados en el momento más silencioso, para que la memoria
  no crezca con la duración (4 h de audio son 460 MB en PCM de 16 bits).
"""
from __future__ import annotations

import re
import sys
import threading
import types
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from core.errors import ErrorCode, ToolError
from core.settings import Settings
from tools import word
from tools.av import rotulos
from tools.av.audio import BASE, LIMITS, checked_input, ffmpeg, threads
from tools.av.rotulos import Cue, Word
from tools.base import InputFile, ToolContext, derived_name, run_engine
from tools.pdf.common import with_batch_zip

RATE = 16_000
CHUNK_SECONDS = 20 * 60
SEARCH_SECONDS = 15
MODELS = ("tiny", "base", "small", "medium")

LANGUAGE_NAMES = {
    "es": ("español", "Spanish"), "en": ("inglés", "English"), "ca": ("catalán", "Catalan"), "eu": ("euskera", "Basque"),
    "gl": ("gallego", "Galician"), "fr": ("francés", "French"), "de": ("alemán", "German"), "it": ("italiano", "Italian"),
    "pt": ("portugués", "Portuguese"), "nl": ("neerlandés", "Dutch"), "pl": ("polaco", "Polish"), "ro": ("rumano", "Romanian"),
    "ru": ("ruso", "Russian"), "uk": ("ucraniano", "Ukrainian"), "ar": ("árabe", "Arabic"), "zh": ("chino", "Chinese"),
    "ja": ("japonés", "Japanese"), "ko": ("coreano", "Korean"), "hi": ("hindi", "Hindi"), "tr": ("turco", "Turkish"),
}


@dataclass
class Segment:
    start: float
    end: float
    text: str
    words: list[Word] = field(default_factory=list)


@dataclass
class Transcript:
    segments: list[Segment]
    language: str
    probability: float
    duration: float
    model: str
    others: list[str] = field(default_factory=list)  # otros idiomas que también se hablan


# ——— Modelo ———

_MODELS: dict[tuple, object] = {}
_LOCK = threading.Lock()


def _whisper_class():
    """faster-whisper sin PyAV: su `audio.py` hace `import av`, que aquí no se usa (decodifica FFmpeg aparte)."""
    if "av" not in sys.modules:
        stub = types.ModuleType("av")
        stub.__doc__ = "Sustituto vacío: PyAV no se instala (sus ruedas traen x264 y x265, GPL; D-111)."
        sys.modules["av"] = stub
    from faster_whisper import WhisperModel

    return WhisperModel


def model_dir(settings: Settings, name: str) -> Path:
    if name not in MODELS:
        raise ToolError(ErrorCode.INTERNAL, f"Modelo de transcripción desconocido: {name}")
    return Path(settings.WHISPER_HOME) / f"faster-whisper-{name}"


def available(settings: Settings, name: str) -> bool:
    try:
        return (model_dir(settings, name) / "model.bin").is_file()
    except ToolError:
        return False


def release() -> None:
    """Suelta el modelo de la memoria (lo pide la voz de pdf-a-audio, que comparte los 3 GB de `workeravheavy`)."""
    with _LOCK:
        _MODELS.clear()


def load_model(settings: Settings, name: str, threads: int):
    """El modelo en memoria se reutiliza entre trabajos del mismo proceso (cargarlo tarda unos segundos)."""
    path = model_dir(settings, name)
    if not (path / "model.bin").is_file():
        raise ToolError(ErrorCode.TOOL_DISABLED, f"Falta el modelo de transcripción {name} en {path}")
    key = (str(path), settings.WHISPER_DEVICE, settings.WHISPER_COMPUTE_TYPE, max(1, threads))
    if key not in _MODELS:
        from tools.av import kokoro

        kokoro.release()  # la voz de pdf-a-audio, si estaba cargada (fuera del cerrojo de aquí)
    with _LOCK:
        model = _MODELS.get(key)
        if model is None:
            whisper = _whisper_class()
            _MODELS.clear()
            model = whisper(str(path), device=settings.WHISPER_DEVICE, compute_type=settings.WHISPER_COMPUTE_TYPE,
                            cpu_threads=max(1, threads), num_workers=1, local_files_only=True)
            _MODELS[key] = model
    return model


# ——— Audio ———

def decode_pcm(ctx: ToolContext, inp: InputFile, demuxer: str, duration: float, dst: Path, start: float = 0.0,
               length: float | None = None) -> np.ndarray:
    """La primera pista de audio en PCM de 16 bits, mono y 16 kHz, en el disco (se lee por tramos con memmap). Con
    `start` y `length` (segundos), solo ese tramo (traducir-subtitulos y resumir-reunion, F3-E).

    Nunca se decodifica más de lo que permite el plan (D-263): la duración del contenedor la escribe quien lo crea y
    puede mentir (o faltar, como en las grabaciones WebM del navegador), así que ffmpeg lleva siempre `-t` y un tope de
    tamaño, y al acabar se mide lo decodificado de verdad."""
    limit = float(ctx.plan.audio_minutes) * 60
    wanted = length if length is not None else (duration - start if duration > start else limit)
    cap = min(wanted, limit) + 1.0  # un segundo de margen: así se nota si había más audio que el permitido
    span = ["-ss", f"{start:.3f}"] if start > 0 else []
    max_mb = int(cap * RATE * 2 / (1024 * 1024)) + 2
    run_engine([ffmpeg(), *BASE, *threads(ctx), *span, "-f", demuxer, "-i", str(inp.path), "-t", f"{cap:.3f}", "-map", "0:a:0", "-vn", "-sn", "-dn",
                "-ac", "1", "-ar", str(RATE), "-c:a", "pcm_s16le", "-f", "s16le", "-threads", str(max(1, ctx.threads)), "-y",
                str(dst)], cwd=ctx.work, timeout=int(max(120, cap + 120)), max_file_mb=max_mb, **LIMITS)
    if not dst.exists() or dst.stat().st_size < 2:
        raise ToolError(ErrorCode.CORRUPT_FILE, "Sin audio que transcribir")
    real = dst.stat().st_size / 2 / RATE
    if real > limit + 0.5:
        dst.unlink(missing_ok=True)
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"audio_minutes:{int(real // 60)}>{ctx.plan.audio_minutes}")
    return np.memmap(dst, dtype=np.int16, mode="r")


def chunk_bounds(samples: np.ndarray, rate: int = RATE, chunk: int = CHUNK_SECONDS, search: int = SEARCH_SECONDS) -> list[tuple[int, int]]:
    """Tramos de unos `chunk` segundos que terminan en el cuarto de segundo más silencioso cerca de cada corte."""
    n = len(samples)
    bounds: list[tuple[int, int]] = []
    start = 0
    window = rate // 4
    while n - start > int(chunk * rate * 1.1):
        target = start + chunk * rate
        lo = max(start + rate, target - search * rate)
        hi = min(n - rate, target + search * rate)
        frames = max(1, (hi - lo) // window)
        seg = np.asarray(samples[lo:lo + frames * window], dtype=np.float32).reshape(frames, window)
        cut = lo + int(np.argmin((seg * seg).mean(axis=1))) * window + window // 2
        bounds.append((start, cut))
        start = cut
    bounds.append((start, n))
    return bounds


def spoken_languages(model, pcm: np.ndarray, samples: int = 8) -> list[tuple[str, float]]:
    """Los idiomas que se hablan, del que más al que menos, con su parte: se oyen varios momentos repartidos por la grabación.

    Whisper solo oye el primer medio minuto de voz, y con una presentación en inglés traducía al inglés todo lo demás (D-428).
    Vacía si la grabación dura poco o no se oye voz."""
    from faster_whisper.vad import get_speech_timestamps

    window = 30 * RATE
    if len(pcm) < 3 * window:
        return []
    heard: dict[str, float] = {}
    clear = set()
    for start in np.linspace(0, len(pcm) - window, min(samples, len(pcm) // window), dtype=int):
        audio = np.asarray(pcm[start:start + window], dtype=np.float32) / 32768.0
        speech = [audio[c["start"]:c["end"]] for c in get_speech_timestamps(audio)]
        seconds = sum(map(len, speech)) / RATE
        if seconds < 2:
            continue
        code, sure, found = model.detect_language(np.concatenate(speech), language_detection_threshold=0.0)
        if sure >= 0.8 and seconds >= 5:
            clear.add(code)
        for other, probability in found:
            heard[other] = heard.get(other, 0.0) + probability * seconds
    total = sum(heard.values())
    ranked = sorted(((code, share / total) for code, share in heard.items()), key=lambda x: -x[1])
    return [pair for i, pair in enumerate(ranked) if i == 0 or pair[0] in clear]


def stuck_at(segments: list[Segment]) -> int | None:
    """El segmento donde empieza una repetición en bucle («P. P. P. P.…»), o None: la misma palabra cinco veces seguidas, dos
    palabras cuatro veces o una frase de hasta doce tres veces."""
    words, owner = [], []
    for i, segment in enumerate(segments):
        for w in rotulos.split(segment.text):
            for token in re.findall(r"\w+", w.text.lower()):
                words.append(token)
                owner.append(i)
    for start in range(len(words)):
        for n in range(1, 13):
            times = {1: 5, 2: 4}.get(n, 3)
            if start + n * times > len(words):
                break
            if all(words[start + k * n:start + (k + 1) * n] == words[start:start + n] for k in range(1, times)):
                return owner[start]
    return None


def transcribe(ctx: ToolContext, pcm: np.ndarray, language: str | None, model_name: str, share: tuple[float, float] = (0.0, 1.0),
               words: bool = True) -> Transcript:
    """Transcribe las muestras con el filtro de silencios de Silero (y marcas por palabra si hacen falta para los
    subtítulos) e informa del avance.

    El modelo recibe lo que acaba de escribir: así puntúa mejor y repite los nombres igual, pero a veces se atasca y repite lo mismo
    hasta el final. Al notarlo se vuelve al principio del atasco y se sigue desde ahí sin ese texto (D-428). Si se atasca otra vez en
    el mismo sitio, se da por bueno: una canción también repite."""
    model = load_model(ctx.settings, model_name, ctx.threads)
    total = len(pcm) / RATE
    segments: list[Segment] = []
    spoken = [(language, 1.0)] if language else spoken_languages(model, pcm)
    detected, probability = spoken[0] if spoken else (None, 0.0)
    begin, span = share
    for a, b in chunk_bounds(pcm, chunk=CHUNK_SECONDS, search=SEARCH_SECONDS):
        audio = np.asarray(pcm[a:b], dtype=np.float32) / 32768.0
        start, checked = 0.0, 0.0  # segundos de este tramo: por dónde se sigue y hasta dónde ya se ha repetido
        while start is not None:
            offset = a / RATE + start
            # Con varios idiomas, cada medio minuto en el suyo; si no, en uno solo, que entre lenguas parecidas se confundiría.
            parts, info = model.transcribe(audio[int(start * RATE):], language=detected, multilingual=len(spoken) > 1, task="transcribe",
                                           vad_filter=True, word_timestamps=words, beam_size=5, condition_on_previous_text=True)
            if detected is None:
                detected, probability = info.language, float(info.language_probability)
            first, start = len(segments), None
            for s in parts:
                timed = rotulos.units((offset + float(w.start), offset + float(w.end), w.word) for w in s.words or [])
                text = re.sub(r"\s+", " ", s.text).strip()
                if text:
                    segments.append(Segment(offset + float(s.start), offset + float(s.end), text, timed))
                ctx.report(begin + span * min(0.99, (offset + float(s.end)) / max(total, 1e-6)), None)
                recent = max(first, len(segments) - 12)
                stuck = stuck_at(segments[recent:])
                if stuck and segments[recent + stuck].start - a / RATE >= checked:
                    checked = segments[-1].end - a / RATE
                    start = segments[recent + stuck].start - a / RATE
                    del segments[recent + stuck:]
                    break
    return Transcript(segments, detected or "", probability, total, model_name, [code for code, _ in spoken[1:]])


# ——— Texto ———

def clock(seconds: float) -> str:
    s = int(seconds)
    h, rest = divmod(s, 3600)
    m, s = divmod(rest, 60)
    return f"{h}:{m:02d}:{s:02d}" if h else f"{m:02d}:{s:02d}"


def timestamp(seconds: float, sep: str = ",") -> str:
    ms = max(0, int(round(seconds * 1000)))
    h, ms = divmod(ms, 3_600_000)
    m, ms = divmod(ms, 60_000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d}{sep}{ms:03d}"


def _joined(texts: list[str]) -> str:
    """Frases seguidas: con un espacio, salvo tras un signo chino o japonés, que ya lleva el suyo."""
    return rotulos.join([Word(0, 0, t) for t in texts])


def paragraphs(segments: list[Segment], pause: float = 1.5, max_chars: int = 700) -> list[tuple[float, str]]:
    """Párrafos: se empieza otro tras una pausa larga o cuando el párrafo ya es largo y acaba una frase."""
    out: list[tuple[float, str]] = []
    current: list[str] = []
    start = 0.0
    last_end = 0.0
    length = 0
    for s in segments:
        sentence_end = bool(current) and rotulos.ends_sentence(current[-1])
        if current and (s.start - last_end >= pause or (length >= max_chars and sentence_end)):
            out.append((start, _joined(current)))
            current, length = [], 0
        if not current:
            start = s.start
        current.append(s.text)
        length += len(s.text) + 1
        last_end = s.end
    if current:
        out.append((start, _joined(current)))
    return out


def as_text(paras: list[tuple[float, str]], stamps: bool) -> str:
    return "\n\n".join(f"[{clock(t)}] {p}" if stamps else p for t, p in paras) + "\n"


def words_of(segment: Segment) -> list[Word]:
    """Las palabras con su tiempo; si el modelo no las dio, se reparte el del segmento según la longitud de cada una."""
    if segment.words:
        return segment.words
    found = rotulos.split(segment.text)
    total = sum(len(w.text) for w in found)
    t = segment.start
    for w in found:
        w.start, t = t, t + (segment.end - segment.start) * len(w.text) / total
        w.end = t
    return found


def cues(segments: list[Segment], max_chars: int = 42) -> list[Cue]:
    """Los subtítulos de la transcripción (tools/av/rotulos.py)."""
    return rotulos.cues([w for s in segments for w in words_of(s)], max_chars)


def as_srt(items: list[Cue]) -> str:
    return "".join(f"{i}\n{timestamp(c.start)} --> {timestamp(c.end)}\n" + "\n".join(c.lines) + "\n\n" for i, c in enumerate(items, 1))


def as_vtt(items: list[Cue]) -> str:
    return "WEBVTT\n\n" + "".join(f"{timestamp(c.start, '.')} --> {timestamp(c.end, '.')}\n" + "\n".join(c.lines) + "\n\n" for c in items)


def write_docx(dst: Path, title: str, paras: list[tuple[float, str]], stamps: bool, subtitle: str, language: str) -> None:
    """DOCX con un título, una línea con el idioma y la duración, y los párrafos (con su minuto, si se pide)."""
    from docx.shared import Pt, RGBColor

    doc = word.new(title, language)
    info = doc.add_paragraph()
    run = info.add_run(subtitle)
    run.font.size = Pt(9)
    run.font.color.rgb = RGBColor(0x6B, 0x72, 0x80)
    for t, text in paras:
        p = doc.add_paragraph()
        if stamps:
            r = p.add_run(f"[{clock(t)}] ")
            r.font.color.rgb = RGBColor(0x6B, 0x72, 0x80)
        p.add_run(text)
    word.save(doc, dst)


# ——— Herramientas ———

def language_label(code: str, locale: str) -> str:
    names = LANGUAGE_NAMES.get(code)
    return (names[0] if locale == "es" else names[1]) if names else code


def pick_model(ctx: ToolContext, precision: str, notes: list[str]) -> str:
    """«Alta» usa medium si la imagen lo trae (es opcional, 6.4); si no, el de siempre, con un aviso."""
    default = ctx.settings.WHISPER_MODEL
    if precision != "alta" or default == "medium":
        return default
    if available(ctx.settings, "medium"):
        return "medium"
    notes.append("La precisión alta (modelo medium) no está instalada en este servidor: se ha usado la normal."
                 if ctx.locale == "es" else "High accuracy (medium model) is not installed on this server: normal accuracy was used.")
    return default


def _prepare(ctx: ToolContext, n: int, inp: InputFile, language: str, model: str, words: bool) -> Transcript:
    demuxer, duration, _ = checked_input(ctx, inp)
    pcm_path = ctx.work / f"audio-{n}.pcm"
    pcm = decode_pcm(ctx, inp, demuxer, duration, pcm_path)
    try:
        share = (n / len(ctx.inputs), 1 / len(ctx.inputs))
        result = transcribe(ctx, pcm, None if language == "auto" else language, model, share, words)
    finally:
        del pcm
        pcm_path.unlink(missing_ok=True)
    if not result.segments:
        raise ToolError(ErrorCode.NO_SPEECH)
    return result


def _summary(ctx: ToolContext, inp: InputFile, t: Transcript, detected: bool) -> str:
    spanish = ctx.locale == "es"
    lang = language_label(t.language, ctx.locale)
    if t.others:
        rest = ", ".join(language_label(code, ctx.locale) for code in t.others)
        lang += f" y también {rest} (detectados)" if spanish else f" and also {rest} (detected)"
    elif detected:
        lang += f" ({'detectado' if spanish else 'detected'}, {t.probability:.0%})"
    return f"{inp.name}: {lang}, {clock(t.duration)}."


def run_transcribe(ctx: ToolContext) -> list[dict]:
    """transcribir-audio: TXT, DOCX o SRT (o los tres), con el minuto de cada párrafo si se pide."""
    o = ctx.options
    notes: list[str] = []
    model = pick_model(ctx, o.precision, notes)
    formats = ["txt", "docx", "srt"] if o.formato == "todos" else [o.formato]
    outputs: list[dict] = []
    for n, inp in enumerate(ctx.inputs):
        t = _prepare(ctx, n, inp, o.idioma, model, words="srt" in formats)
        note = " ".join([*notes, _summary(ctx, inp, t, o.idioma == "auto")])
        paras = paragraphs(t.segments)
        for fmt in formats:
            name = derived_name(inp.name, "", fmt)
            dst = ctx.output(name)
            if fmt == "txt":
                dst.write_text(as_text(paras, o.marcas_de_tiempo), encoding="utf-8")
            elif fmt == "srt":
                dst.write_text(as_srt(cues(t.segments)), encoding="utf-8")
            else:
                subtitle = (f"Transcripción automática · {language_label(t.language, 'es')} · {clock(t.duration)}" if ctx.locale == "es"
                            else f"Automatic transcription · {language_label(t.language, 'en')} · {clock(t.duration)}")
                write_docx(dst, Path(inp.name).stem, paras, o.marcas_de_tiempo, subtitle, t.language)
            outputs.append({"path": str(dst), "name": name, "note": note})
    return with_batch_zip(ctx, outputs, "transcripciones.zip")


def run_subtitles(ctx: ToolContext) -> list[dict]:
    """video-a-subtitulos: SRT o VTT (o los dos) con líneas del ancho pedido."""
    o = ctx.options
    notes: list[str] = []
    model = pick_model(ctx, o.precision, notes)
    formats = ["srt", "vtt"] if o.formato == "ambos" else [o.formato]
    outputs: list[dict] = []
    for n, inp in enumerate(ctx.inputs):
        t = _prepare(ctx, n, inp, o.idioma, model, words=True)
        note = " ".join([*notes, _summary(ctx, inp, t, o.idioma == "auto")])
        items = cues(t.segments, max_chars=o.caracteres_por_linea)
        for fmt in formats:
            name = derived_name(inp.name, "", fmt)
            dst = ctx.output(name)
            dst.write_text(as_srt(items) if fmt == "srt" else as_vtt(items), encoding="utf-8")
            outputs.append({"path": str(dst), "name": name, "note": note})
    return with_batch_zip(ctx, outputs, "subtitulos.zip")
