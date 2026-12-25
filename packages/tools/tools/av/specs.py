"""Audio con FFmpeg (7.8): conversiones a MP3 y WAV, cortar, unir, normalizar y cambiar la velocidad; transcripción
local (7.10) y voz local de pdf-a-audio (7.6)."""
from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, field_validator, model_validator

from core.options import opt
from core.registry import NoOptions, ToolSpec
from tools.office.specs import DiapositivasVideoOptions

CHANNELS = {"original": ("Como el original", "As original"), "mono": ("Mono", "Mono"), "estereo": ("Estéreo", "Stereo")}
OUTPUTS = {"mismo": ("Mismo formato que el original", "Same format as the original"), "mp3": ("MP3", "MP3"), "wav": ("WAV", "WAV")}
TIME = re.compile(r"^\s*(?:(\d+):)?(?:(\d{1,2}):)?(\d+(?:[.,]\d+)?)\s*$")


def parse_time(text: str) -> float | None:
    """«90», «1:30», «01:01:30,5» → segundos; cadena vacía → None."""
    if not text or not text.strip():
        return None
    m = TIME.match(text)
    if not m:
        raise ValueError(f"Tiempo no válido: {text}")
    a, b, c = m.groups()
    seconds = float(c.replace(",", "."))
    if b is not None:  # h:mm:ss
        return int(a) * 3600 + int(b) * 60 + seconds
    if a is not None:  # mm:ss
        return int(a) * 60 + seconds
    return seconds


class AudioOptions(BaseModel):
    calidad: Literal["128", "192", "320", "vbr"] = opt("192", "Calidad MP3", "MP3 quality",
                                                      labels={"128": ("128 kbps", "128 kbps"), "192": ("192 kbps", "192 kbps"),
                                                              "320": ("320 kbps", "320 kbps"), "vbr": ("VBR (variable)", "VBR (variable)")})
    canales: Literal["original", "mono", "estereo"] = opt("original", "Canales", "Channels", labels=CHANNELS)
    normalizar: bool = opt(False, "Normalizar volumen", "Normalize volume", advanced=True)


def sound_track() -> int | None:
    """La pista de un vídeo con varias (dos idiomas, comentarios del director); vacía, la que suena al abrirlo (D-436)."""
    return opt(None, "Pista de sonido, si hay varias (vacío: la principal)", "Audio track, if there are several (empty: the main one)", ge=1,
               le=99, advanced=True)


class AudioDeVideoOptions(AudioOptions):
    pista: int | None = sound_track()


class WavOptions(BaseModel):
    frecuencia: Literal["44100", "48000"] = opt("44100", "Frecuencia de muestreo", "Sample rate",
                                                labels={"44100": ("44,1 kHz", "44.1 kHz"), "48000": ("48 kHz", "48 kHz")})
    canales: Literal["original", "mono", "estereo"] = opt("original", "Canales", "Channels", labels=CHANNELS)
    normalizar: bool = opt(False, "Normalizar volumen", "Normalize volume", advanced=True)


class ComprimirVideoOptions(BaseModel):
    """comprimir-video (7.9, F5-V2, D-242): nivel [ligera] | media | fuerte, resolución máxima [original], 30 fps y sonido."""

    nivel: Literal["ligera", "media", "fuerte"] = opt("media", "Compresión", "Compression", labels={
        "ligera": ("Ligera (casi sin pérdida visible)", "Light (almost no visible loss)"),
        "media": ("Media (recomendada)", "Medium (recommended)"),
        "fuerte": ("Fuerte (el menor tamaño)", "Strong (smallest size)")})
    resolucion: Literal["original", "1080", "720", "480"] = opt("original", "Resolución máxima", "Maximum resolution", labels={
        "original": ("La original", "Original"), "1080": ("1080p", "1080p"), "720": ("720p", "720p"), "480": ("480p", "480p")})
    fps_30: bool = opt(False, "Limitar a 30 fotogramas por segundo", "Limit to 30 frames per second", advanced=True)
    sonido: bool = opt(True, "Conservar el sonido", "Keep the sound", advanced=True)


class RecortarVideoOptions(BaseModel):
    """recortar-video (7.9, F5-V2, D-242): inicio y final (h:mm:ss) y modo [rápido sin recodificar] | preciso."""

    inicio: str = opt("0:00", "Inicio (h:mm:ss)", "Start (h:mm:ss)", max_length=20)
    fin: str = opt("", "Final (vacío: hasta el final)", "End (empty: until the end)", max_length=20)
    modo: Literal["rapido", "preciso"] = opt("rapido", "Modo", "Mode", labels={
        "rapido": ("Rápido, sin recodificar (empieza en el fotograma clave anterior)", "Fast, no re-encoding (starts at the previous keyframe)"),
        "preciso": ("Preciso, al fotograma (recodifica)", "Precise, to the frame (re-encodes)")})

    @field_validator("inicio", "fin")
    @classmethod
    def _time(cls, v: str) -> str:
        parse_time(v)
        return v

    @model_validator(mode="after")
    def _order(self):
        start, end = parse_time(self.inicio) or 0, parse_time(self.fin)
        if end is not None and end <= start:
            raise ValueError("El final tiene que ir después del inicio")
        return self


class RotarVideoOptions(BaseModel):
    """rotar-video (7.9, F5-V2, D-242): [90°] | 180° | 270° | 0°, voltear [no] y modo [rápido] | recodificar."""

    angulo: Literal["0", "90", "180", "270"] = opt("90", "Girar", "Rotate", labels={
        "0": ("No girar", "Do not rotate"), "90": ("90° a la derecha", "90° clockwise"), "180": ("180°", "180°"),
        "270": ("90° a la izquierda", "90° counter-clockwise")})
    voltear: Literal["no", "horizontal", "vertical"] = opt("no", "Voltear", "Flip", labels={
        "no": ("No", "No"), "horizontal": ("Horizontal (espejo)", "Horizontal (mirror)"), "vertical": ("Vertical", "Vertical")})
    modo: Literal["rapido", "recodificar"] = opt("rapido", "Modo", "Mode", advanced=True, labels={
        "rapido": ("Rápido, sin recodificar (MP4 y MOV)", "Fast, no re-encoding (MP4 and MOV)"),
        "recodificar": ("Girar los píxeles (para reproductores antiguos)", "Rotate the pixels (for old players)")})


class VideoGifOptions(BaseModel):
    """video-a-gif (7.9, F5-V1, D-241): desde [0 s], duración [5 s] (hasta 30), [12] fotogramas por segundo, ancho [480 px],
    calidad [ligera] | alta y en bucle [sí]."""

    inicio: float = opt(0, "Empezar en (segundos)", "Start at (seconds)", ge=0, le=86400)
    duracion: float = opt(5, "Duración (segundos, hasta 30)", "Duration (seconds, up to 30)", ge=0.5, le=30)
    fps: int = opt(12, "Fotogramas por segundo", "Frames per second", ge=5, le=30, advanced=True)
    ancho: Literal[320, 480, 640, 800] = opt(480, "Ancho", "Width", labels={"320": ("320 px", "320 px"), "480": ("480 px", "480 px"),
                                                                         "640": ("640 px", "640 px"), "800": ("800 px", "800 px")})
    calidad: Literal["ligera", "alta"] = opt("ligera", "Calidad", "Quality", advanced=True, labels={
        "ligera": ("Ligera (128 colores, menos peso)", "Light (128 colours, smaller)"), "alta": ("Alta (256 colores)", "High (256 colours)")})
    bucle: bool = opt(True, "Repetir en bucle", "Loop", advanced=True)


class MidiMp3Options(BaseModel):
    """midi-a-mp3 (F6-L, D-228): calidad [192 kbps]."""

    calidad: Literal["128", "192", "320", "vbr"] = opt("192", "Calidad MP3", "MP3 quality",
                                                      labels={"128": ("128 kbps", "128 kbps"), "192": ("192 kbps", "192 kbps"),
                                                              "320": ("320 kbps", "320 kbps"), "vbr": ("VBR (variable)", "VBR (variable)")})


class MidiWavOptions(BaseModel):
    """midi-a-wav (F6-L, D-228): frecuencia [44,1 kHz]."""

    frecuencia: Literal["44100", "48000"] = opt("44100", "Frecuencia de muestreo", "Sample rate",
                                                labels={"44100": ("44,1 kHz", "44.1 kHz"), "48000": ("48 kHz", "48 kHz")})


class CortarAudioOptions(BaseModel):
    inicio: str = opt("0:00", "Inicio (h:mm:ss)", "Start (h:mm:ss)", max_length=20)
    fin: str = opt("", "Final (vacío: hasta el final)", "End (empty: until the end)", max_length=20)
    fundido_entrada: float = opt(0, "Fundido de entrada (s)", "Fade in (s)", ge=0, le=10, advanced=True)
    fundido_salida: float = opt(0, "Fundido de salida (s)", "Fade out (s)", ge=0, le=10, advanced=True)
    salida: Literal["mismo", "mp3", "wav"] = opt("mismo", "Formato de salida", "Output format", labels=OUTPUTS, advanced=True)

    @field_validator("inicio", "fin")
    @classmethod
    def _time(cls, v: str) -> str:
        parse_time(v)
        return v


class UnirAudiosOptions(BaseModel):
    pausa: float = opt(0, "Silencio entre pistas (s)", "Silence between tracks (s)", ge=0, le=10)
    fundido_cruzado: float = opt(0, "Fundido cruzado (s; sustituye al silencio)", "Crossfade (s; replaces the silence)", ge=0, le=10,
                                 advanced=True)
    normalizar: bool = opt(False, "Igualar el volumen de todas las pistas", "Even out the volume of all the tracks", advanced=True)
    capitulos: bool = opt(False, "Un capítulo por pista, con el nombre de su archivo", "One chapter per track, named after its file",
                          advanced=True)
    salida: Literal["mismo", "mp3", "wav"] = opt("mp3", "Formato de salida", "Output format",
                                                 labels={**OUTPUTS, "mismo": ("Mismo formato que el primero", "Same format as the first")})


class ConvertirAudioOptions(BaseModel):
    """convertir-audio (D-466)."""

    formato: Literal["mp3", "m4a", "wav", "flac", "ogg", "opus", "aiff"] = opt("mp3", "Convertir a", "Convert to", labels={
        "mp3": ("MP3 (se abre en todas partes)", "MP3 (opens everywhere)"), "m4a": ("M4A (AAC, el del iPhone)", "M4A (AAC, the iPhone one)"),
        "wav": ("WAV (sin comprimir, para editar)", "WAV (uncompressed, for editing)"), "flac": ("FLAC (sin pérdida)", "FLAC (lossless)"),
        "ogg": ("OGG (Vorbis)", "OGG (Vorbis)"), "opus": ("OPUS (el que menos ocupa)", "OPUS (the smallest)"),
        "aiff": ("AIFF (sin comprimir, de Mac)", "AIFF (uncompressed, for Mac)")})
    calidad: Literal["alta", "normal", "baja"] = opt("normal", "Calidad", "Quality", show_if={"formato": ("mp3", "m4a", "ogg", "opus")}, labels={
        "alta": ("Alta", "High"), "normal": ("Normal (recomendada)", "Normal (recommended)"), "baja": ("Baja (ocupa poco)", "Low (small file)")})
    canales: Literal["original", "mono", "estereo"] = opt("original", "Canales", "Channels", labels=CHANNELS, advanced=True)
    normalizar: bool = opt(False, "Normalizar volumen", "Normalize volume", advanced=True)
    pista: int | None = sound_track()


class ComprimirAudioOptions(BaseModel):
    """comprimir-audio (D-465): por niveles o hasta que quepa en un tamaño."""

    nivel: Literal["ligera", "media", "fuerte", "tamano"] = opt("media", "Compresión", "Compression", labels={
        "ligera": ("Ligera (la música suena casi igual)", "Light (music sounds almost the same)"),
        "media": ("Media (recomendada)", "Medium (recommended)"),
        "fuerte": ("Fuerte (solo para voz: clases, reuniones, notas)", "Strong (voice only: classes, meetings, notes)"),
        "tamano": ("Que quepa en un tamaño", "Fit in a given size")})
    tamano_mb: float = opt(10, "Tamaño máximo de cada audio (MB)", "Maximum size of each audio file (MB)", ge=0.1, le=1000, show_if={"nivel": ("tamano",)})
    formato: Literal["mp3", "m4a", "opus"] = opt("mp3", "Formato de salida", "Output format", advanced=True, labels={
        "mp3": ("MP3 (se abre en todas partes)", "MP3 (opens everywhere)"),
        "m4a": ("M4A (algo mejor que el MP3 con pocos kbps)", "M4A (somewhat better than MP3 at low kbps)"),
        "opus": ("OPUS (el que menos ocupa; no se abre en todas partes)", "OPUS (the smallest; not everything opens it)")})


class NormalizarOptions(BaseModel):
    objetivo: Literal["-16", "-14", "-23"] = opt(
        "-16", "Volumen objetivo", "Target loudness",
        labels={"-16": ("Web y pódcast (−16 LUFS)", "Web and podcasts (−16 LUFS)"),
                "-14": ("Música en plataformas (−14 LUFS)", "Music on streaming platforms (−14 LUFS)"),
                "-23": ("Radio y televisión, EBU R128 (−23 LUFS)", "Radio and TV, EBU R128 (−23 LUFS)")})
    salida: Literal["mismo", "mp3", "wav"] = opt("mismo", "Formato de salida", "Output format", labels=OUTPUTS, advanced=True)


class VelocidadOptions(BaseModel):
    velocidad: float = opt(1.5, "Velocidad (1 = igual; 2 = el doble de rápido)", "Speed (1 = same; 2 = twice as fast)", ge=0.25, le=4)
    conservar_tono: bool = opt(True, "Conservar el tono de voz", "Keep the pitch")
    salida: Literal["mismo", "mp3", "wav"] = opt("mismo", "Formato de salida", "Output format", labels=OUTPUTS, advanced=True)


AUDIO_INPUTS = ("mp3", "wav", "ogg", "opus", "m4a", "aac", "flac", "aiff", "wma", "amr")
VIDEO_INPUTS = ("mp4", "mov", "mkv", "webm", "avi")

# ——— Transcripción local (7.10): faster-whisper en CPU, sin IA externa ni consentimiento (6.3: 0 peticiones) ———

Language = Literal["auto", "es", "en", "ca", "eu", "gl", "fr", "de", "it", "pt", "nl", "pl", "ro", "ru", "uk", "ar", "zh", "ja", "ko",
                   "hi", "tr"]
LANGUAGES = {
    "auto": ("Detectar el idioma", "Detect the language"), "es": ("Español", "Spanish"), "en": ("Inglés", "English"),
    "ca": ("Catalán", "Catalan"), "eu": ("Euskera", "Basque"), "gl": ("Gallego", "Galician"), "fr": ("Francés", "French"),
    "de": ("Alemán", "German"), "it": ("Italiano", "Italian"), "pt": ("Portugués", "Portuguese"), "nl": ("Neerlandés", "Dutch"),
    "pl": ("Polaco", "Polish"), "ro": ("Rumano", "Romanian"), "ru": ("Ruso", "Russian"), "uk": ("Ucraniano", "Ukrainian"),
    "ar": ("Árabe", "Arabic"), "zh": ("Chino", "Chinese"), "ja": ("Japonés", "Japanese"), "ko": ("Coreano", "Korean"),
    "hi": ("Hindi", "Hindi"), "tr": ("Turco", "Turkish"),
}
PRECISION = {"normal": ("Normal (modelo small)", "Normal (small model)"),
             "alta": ("Alta, más lenta (modelo medium, si está instalado)", "High, slower (medium model, if installed)")}


class TranscribirOptions(BaseModel):
    idioma: Language = opt("auto", "Idioma del audio", "Audio language", labels=LANGUAGES)
    formato: Literal["txt", "docx", "srt", "todos"] = opt(
        "txt", "Formato", "Format",
        labels={"txt": ("Texto (TXT)", "Text (TXT)"), "docx": ("Word (DOCX)", "Word (DOCX)"), "srt": ("Subtítulos (SRT)", "Subtitles (SRT)"),
                "todos": ("Los tres: TXT, DOCX y SRT", "All three: TXT, DOCX and SRT")})
    marcas_de_tiempo: bool = opt(False, "Minuto de cada párrafo", "Time of each paragraph", show_if={"formato": ("txt", "docx", "todos")})
    precision: Literal["normal", "alta"] = opt("normal", "Precisión", "Accuracy", labels=PRECISION, advanced=True)
    pista: int | None = sound_track()


class SubtitulosOptions(BaseModel):
    idioma: Language = opt("auto", "Idioma del vídeo", "Video language", labels=LANGUAGES)
    formato: Literal["srt", "vtt", "ambos"] = opt("srt", "Formato", "Format",
                                                  labels={"srt": ("SRT", "SRT"), "vtt": ("WebVTT (VTT)", "WebVTT (VTT)"),
                                                          "ambos": ("SRT y VTT", "SRT and VTT")})
    caracteres_por_linea: int = opt(42, "Caracteres por línea (dos líneas como mucho)", "Characters per line (two lines at most)",
                                    ge=30, le=60, advanced=True)
    precision: Literal["normal", "alta"] = opt("normal", "Precisión", "Accuracy", labels=PRECISION, advanced=True)
    pista: int | None = sound_track()


# ——— Voz local (7.6): pdf-a-audio con Kokoro y espeak-ng, sin IA externa (6.3: 0 peticiones) ———

class PdfAudioOptions(BaseModel):
    """pdf-a-audio (7.6 y 6.4). El Anexo A no fija opciones: páginas (A.0), idioma, voz, velocidad, calidad del MP3,
    pausa entre párrafos, saltar cabeceras y OCR de las páginas escaneadas (D-166)."""

    paginas: str = opt("todas", "Páginas", "Pages", max_length=200)
    idioma: Literal["auto", "es", "en"] = opt("auto", "Idioma del texto", "Text language",
                                              labels={"auto": ("Detectar el idioma", "Detect the language"),
                                                      "es": ("Español", "Spanish"), "en": ("Inglés", "English")})
    voz: Literal["predeterminada", "mujer", "hombre"] = opt(
        "predeterminada", "Voz", "Voice",
        labels={"predeterminada": ("La recomendada", "The recommended one"), "mujer": ("Voz de mujer", "Female voice"),
                "hombre": ("Voz de hombre", "Male voice")})
    velocidad: float = opt(1.0, "Velocidad (1 = normal; 2 = el doble de rápido)", "Speed (1 = normal; 2 = twice as fast)",
                           ge=0.5, le=2.0)
    calidad: Literal["128", "192"] = opt("128", "Calidad MP3", "MP3 quality",
                                         labels={"128": ("128 kbps", "128 kbps"), "192": ("192 kbps", "192 kbps")})
    pausa: float = opt(0.6, "Pausa entre párrafos (s)", "Pause between paragraphs (s)", ge=0, le=3, advanced=True)
    saltar_cabeceras: bool = opt(True, "Saltar cabeceras, pies y números de página", "Skip headers, footers and page numbers",
                                 advanced=True)
    ocr: bool = opt(True, "Leer las páginas escaneadas con OCR (cuenta como tarea pesada)",
                    "Read scanned pages with OCR (counts as a heavy task)", advanced=True)


def transcription(slug_es, slug_en, name_es, name_en, category, inputs, outputs, options, impl, summary_es, summary_en, related) -> ToolSpec:
    # Cola `av.heavy` (5.4): con `small` en int8 y 2 hilos va a unos 0,7 veces la duración (D-112), así que 4 h de
    # audio del plan Pro tardan unas 3 h; el límite de tiempo deja margen.
    return ToolSpec(slug_es=slug_es, slug_en=slug_en, name_es=name_es, name_en=name_en, category=category, where="server",
                    inputs=inputs, outputs=outputs, options=options, worker_group="av", cost_class="heavy", queue_kind="heavy",
                    impl=impl, launch=True, phase="F5", time_limit=4 * 3600, summary_es=summary_es, summary_en=summary_en,
                    related=related)


def audio(slug_es, slug_en, name_es, name_en, inputs, summary_es, summary_en, options=AudioOptions, outputs=("mp3", "zip"),
          impl="tools.av.audio:run", **kw) -> ToolSpec:
    return ToolSpec(slug_es=slug_es, slug_en=slug_en, name_es=name_es, name_en=name_en, category="audio", where="server",
                    inputs=inputs, outputs=outputs, options=options, worker_group="av", cost_class="light",
                    queue_kind="light", impl=impl, launch=True, phase=kw.pop("phase", "F5"), time_limit=kw.pop("time_limit", 1800),
                    summary_es=summary_es, summary_en=summary_en, related=kw.pop("related", ("ogg-a-mp3", "m4a-a-mp3")), **kw)


SPECS: list[ToolSpec] = [
    audio("ogg-a-mp3", "ogg-to-mp3", "OGG a MP3", "OGG to MP3", ("ogg", "opus", "oga"),
          "Convierte audios OGG, como las notas de voz de WhatsApp, a MP3.", "Convert OGG audio, like WhatsApp voice notes, to MP3."),
    audio("opus-a-mp3", "opus-to-mp3", "OPUS a MP3", "OPUS to MP3", ("opus", "ogg"),
          "Convierte notas de voz OPUS de WhatsApp a MP3.", "Convert WhatsApp OPUS voice notes to MP3."),
    audio("m4a-a-mp3", "m4a-to-mp3", "M4A a MP3", "M4A to MP3", ("m4a",),
          "Convierte audios M4A del móvil a MP3.", "Convert M4A phone recordings to MP3."),
    audio("mp4-a-mp3", "mp4-to-mp3", "MP4 a MP3", "MP4 to MP3", ("mp4", "m4a", "mov", "m4v", "mkv", "webm", "avi"),
          "Extrae el audio de un vídeo MP4, MOV, MKV, WebM o AVI en MP3.", "Extract the audio of an MP4, MOV, MKV, WebM or AVI video as MP3.",
          options=AudioDeVideoOptions),
    audio("aac-a-mp3", "aac-to-mp3", "AAC a MP3", "AAC to MP3", ("aac", "m4a"),
          "Convierte audios AAC a MP3.", "Convert AAC audio to MP3."),
    audio("flac-a-mp3", "flac-to-mp3", "FLAC a MP3", "FLAC to MP3", ("flac",),
          "Convierte música FLAC sin pérdida a MP3 para el móvil o el coche.", "Convert lossless FLAC music to MP3 for your phone or car."),
    # 7.13 (F6-L, D-228): FluidSynth (LGPL, externo) con FluidR3_GM (MIT) y FFmpeg LGPL.
    # 7.9 (F5-V1, D-241): solo Pro (plan.video); sin recodificar cuando los códecs caben en el contenedor de salida.
    *[ToolSpec(slug_es=f"{a}-a-{b}", slug_en=f"{a}-to-{b}", name_es=f"{a.upper()} a {b.upper()}", name_en=f"{a.upper()} to {b.upper()}",
               category="video", where="server", inputs=(a,) if a != "mov" else ("mov", "m4v"), outputs=(b, "zip"), options=NoOptions,
               worker_group="av", cost_class="heavy", queue_kind="heavy", impl="tools.av.video:run", launch=True, needs_video=True, phase="F5", time_limit=4 * 3600,
               max_files=5, summary_es=f"Convierte vídeos {a.upper()} a {b.upper()}; si los códecs caben, sin recodificar y en segundos.",
               summary_en=f"Convert {a.upper()} videos to {b.upper()}; if the codecs fit, without re-encoding and in seconds.",
               related=("video-a-gif", "mp4-a-webm" if b == "mp4" else "webm-a-mp4"))
      for a, b in (("mp4", "webm"), ("webm", "mp4"), ("mov", "mp4"), ("mkv", "mp4"), ("avi", "mp4"))],
    ToolSpec(slug_es="video-a-gif", slug_en="video-to-gif", name_es="Vídeo a GIF", name_en="Video to GIF", category="video", where="server",
             inputs=VIDEO_INPUTS, outputs=("gif", "zip"), options=VideoGifOptions, worker_group="av", cost_class="heavy", queue_kind="heavy",
             impl="tools.av.video:run_gif", launch=True, needs_video=True, phase="F5", time_limit=1200, max_files=5,
             summary_es="Convierte un trozo de un vídeo en un GIF animado con su propia paleta de colores.",
             summary_en="Turn part of a video into an animated GIF with its own colour palette.", related=("gif-a-mp4", "gif-a-png")),
    ToolSpec(slug_es="gif-a-mp4", slug_en="gif-to-mp4", name_es="GIF a MP4", name_en="GIF to MP4", category="video", where="server",
             inputs=("gif",), outputs=("mp4", "zip"), options=NoOptions, worker_group="av", cost_class="heavy", queue_kind="heavy",
             impl="tools.av.video:run_gif_mp4", launch=True, needs_video=True, phase="F5", time_limit=1200, max_files=10,
             summary_es="Convierte GIF animados en MP4, mucho más ligeros y que se reproducen en cualquier sitio.",
             summary_en="Turn animated GIFs into MP4, much lighter and playable anywhere.", related=("video-a-gif", "gif-a-png")),
    # 7.9 (F5-V2, D-242): sin recodificar cuando la operación lo permite; solo Pro.
    *[ToolSpec(slug_es=es, slug_en=en, name_es=ne, name_en=nn, category="video", where="server", inputs=VIDEO_INPUTS,
               outputs=(*VIDEO_INPUTS, "zip"), options=options, worker_group="av", cost_class="heavy", queue_kind="heavy",
               impl=f"tools.av.video_edicion:{fn}", launch=True, needs_video=True, phase="F5", time_limit=4 * 3600, max_files=5,
               summary_es=se, summary_en=sn, related=rel)
      for es, en, ne, nn, options, fn, se, sn, rel in (
          ("comprimir-video", "compress-video", "Comprimir vídeo", "Compress video", ComprimirVideoOptions, "run_compress",
           "Reduce el tamaño de un vídeo con una calidad constante y, si quieres, una resolución menor.",
           "Reduce a video's size with constant quality and, optionally, a lower resolution.", ("recortar-video", "mp4-a-webm")),
          ("recortar-video", "trim-video", "Recortar vídeo", "Trim video", RecortarVideoOptions, "run_trim",
           "Corta un trozo de un vídeo entre dos tiempos, en segundos y sin recodificar o al fotograma exacto.",
           "Cut a part of a video between two times, in seconds without re-encoding or to the exact frame.", ("comprimir-video", "video-a-gif")),
          ("rotar-video", "rotate-video", "Rotar vídeo", "Rotate video", RotarVideoOptions, "run_rotate",
           "Gira un vídeo 90°, 180° o 270° o lo voltea; en MP4 y MOV, sin recodificar.",
           "Rotate a video 90°, 180° or 270° or flip it; in MP4 and MOV, without re-encoding.", ("recortar-video", "comprimir-video")),
          ("quitar-audio-video", "remove-audio-from-video", "Quitar audio de vídeo", "Remove audio from video", NoOptions, "run_mute",
           "Quita el sonido de un vídeo sin tocar la imagen ni recodificar.",
           "Remove the sound from a video without touching the picture or re-encoding.", ("mp4-a-mp3", "comprimir-video")))],
    # 7.13 (F6-C, D-237): las diapositivas renderizadas en un vídeo con FFmpeg LGPL (VP9 o AV1, sin H.264); solo Pro (plan.video).
    ToolSpec(slug_es="pptx-a-video", slug_en="pptx-to-video", name_es="PowerPoint a vídeo", name_en="PowerPoint to video", category="video",
             where="server", inputs=("pptx", "ppt", "odp"), outputs=("webm", "mp4"), options=DiapositivasVideoOptions, worker_group="av",
             cost_class="heavy", queue_kind="heavy", impl="tools.office.diapositivas:run_video", launch=True, needs_video=True, phase="F6", time_limit=1800,
             max_files=5, summary_es="Convierte una presentación en un vídeo con un tiempo por diapositiva y fundidos, en WebM o MP4.",
             summary_en="Turn a presentation into a video with a time per slide and fades, as WebM or MP4.", related=("pptx-a-imagenes", "ppt-a-pdf")),
    audio("midi-a-mp3", "midi-to-mp3", "MIDI a MP3", "MIDI to MP3", ("mid",),
          "Convierte archivos MIDI en MP3 con un banco de sonidos de instrumentos reales, para escucharlos en cualquier sitio.",
          "Turn MIDI files into MP3 with a bank of real instrument sounds, to listen to them anywhere.",
          options=MidiMp3Options, impl="tools.av.midi:run", phase="F6", related=("midi-a-wav", "midi-a-pdf")),
    audio("midi-a-wav", "midi-to-wav", "MIDI a WAV", "MIDI to WAV", ("mid",),
          "Convierte archivos MIDI en audio WAV sin pérdida, con un banco de sonidos General MIDI completo.",
          "Turn MIDI files into lossless WAV audio, with a complete General MIDI sound bank.",
          options=MidiWavOptions, outputs=("wav", "zip"), impl="tools.av.midi:run", phase="F6", related=("midi-a-mp3", "midi-a-pdf")),
    audio("wav-a-mp3", "wav-to-mp3", "WAV a MP3", "WAV to MP3", ("wav",),
          "Convierte grabaciones WAV a MP3, que ocupan mucho menos.", "Convert WAV recordings to MP3, which take far less space."),
    audio("wma-a-mp3", "wma-to-mp3", "WMA a MP3", "WMA to MP3", ("wma",),
          "Convierte audios WMA de Windows a MP3.", "Convert Windows WMA audio to MP3."),
    audio("amr-a-mp3", "amr-to-mp3", "AMR a MP3", "AMR to MP3", ("amr",),
          "Convierte grabaciones de voz AMR de móviles antiguos a MP3.", "Convert AMR voice recordings from older phones to MP3."),
    audio("aiff-a-mp3", "aiff-to-mp3", "AIFF a MP3", "AIFF to MP3", ("aiff", "aif"),
          "Convierte audios AIFF de Mac a MP3.", "Convert Mac AIFF audio to MP3."),
    audio("ogg-a-wav", "ogg-to-wav", "OGG a WAV", "OGG to WAV", ("ogg", "opus", "oga"),
          "Convierte audios OGG y OPUS a WAV sin compresión para editarlos.", "Convert OGG and OPUS audio to uncompressed WAV for editing.",
          options=WavOptions, outputs=("wav", "zip"), related=("mp3-a-wav", "ogg-a-mp3")),
    audio("mp3-a-wav", "mp3-to-wav", "MP3 a WAV", "MP3 to WAV", ("mp3",),
          "Convierte MP3 a WAV PCM de 16 bits, a 44,1 o 48 kHz.", "Convert MP3 to 16-bit PCM WAV, at 44.1 or 48 kHz.",
          options=WavOptions, outputs=("wav", "zip"), related=("wav-a-mp3", "ogg-a-wav")),
    audio("cortar-audio", "cut-audio", "Cortar audio", "Cut audio", AUDIO_INPUTS,
          "Recorta un audio entre dos momentos, con fundido de entrada y de salida si quieres.",
          "Trim an audio file between two points, with fade in and fade out if you like.",
          options=CortarAudioOptions, outputs=(*AUDIO_INPUTS, "zip"), impl="tools.av.edicion:run_cut",
          related=("unir-audios", "normalizar-volumen")),
    audio("unir-audios", "merge-audio", "Unir audios", "Merge audio files", AUDIO_INPUTS,
          "Une varios audios en uno, en el orden que elijas, con silencio o fundido entre pistas.",
          "Join several audio files into one, in the order you choose, with silence or a crossfade between tracks.",
          options=UnirAudiosOptions, outputs=AUDIO_INPUTS, impl="tools.av.edicion:run_join", related=("cortar-audio",)),
    audio("convertir-audio", "convert-audio", "Convertir audio", "Convert audio", (*AUDIO_INPUTS, "mp4", "mov", "m4v", "mkv", "webm", "avi"),
          "Convierte cualquier audio, o el sonido de un vídeo, a MP3, M4A, WAV, FLAC, OGG, OPUS o AIFF.",
          "Convert any audio file, or the sound of a video, to MP3, M4A, WAV, FLAC, OGG, OPUS or AIFF.",
          options=ConvertirAudioOptions, outputs=("mp3", "m4a", "wav", "flac", "ogg", "opus", "aiff", "zip"), impl="tools.av.conversion:run",
          related=("comprimir-audio", "mp4-a-mp3")),
    audio("comprimir-audio", "compress-audio", "Comprimir audio", "Compress audio", AUDIO_INPUTS,
          "Reduce lo que ocupa un audio, por niveles o hasta que quepa en el tamaño que digas, para enviarlo por correo o subirlo.",
          "Reduce the size of an audio file, by levels or until it fits in the size you say, to send it by email or upload it.",
          options=ComprimirAudioOptions, outputs=(*AUDIO_INPUTS, "zip"), impl="tools.av.compresion:run", related=("cortar-audio", "comprimir-video")),
    audio("normalizar-volumen", "normalize-audio", "Normalizar volumen", "Normalize audio volume", AUDIO_INPUTS,
          "Iguala el volumen de tus audios al nivel de la web, las plataformas de música o la radio (EBU R128).",
          "Even out the loudness of your audio to the level of the web, music platforms or radio (EBU R128).",
          options=NormalizarOptions, outputs=(*AUDIO_INPUTS, "zip"), impl="tools.av.edicion:run_normalize",
          related=("unir-audios", "cortar-audio")),
    audio("cambiar-velocidad-audio", "change-audio-speed", "Cambiar velocidad de audio", "Change audio speed", AUDIO_INPUTS,
          "Acelera o ralentiza un audio conservando el tono de voz.", "Speed up or slow down audio while keeping the pitch.",
          options=VelocidadOptions, outputs=(*AUDIO_INPUTS, "zip"), impl="tools.av.edicion:run_speed", related=("cortar-audio",)),
    # Cola `av.heavy` (5.4). Kokoro va a unas 1,4 veces el tiempo real con 2 hilos (D-168): los 300.000 caracteres del
    # plan Pro son unas 5 h de voz y casi 4 h de trabajo; el límite de tiempo deja margen. La API cuenta los caracteres
    # antes de encolar (9.3).
    ToolSpec(slug_es="pdf-a-audio", slug_en="pdf-to-audio", name_es="PDF a audio", name_en="PDF to audio", category="ai",
             where="server", inputs=("pdf",), outputs=("mp3",), options=PdfAudioOptions, worker_group="av", cost_class="heavy",
             queue_kind="heavy", impl="tools.av.voz:run", precheck="tools.av.voz:precheck", launch=True, phase="F3",
             max_files=1, time_limit=6 * 3600,
             summary_es="Escucha tus PDF: convierte su texto en un MP3 leído en voz alta en español o en inglés, con una voz generada en nuestro servidor.",
             summary_en="Listen to your PDFs: turn their text into an MP3 read aloud in Spanish or English, with a voice generated on our server.",
             related=("pdf-a-txt", "transcribir-audio", "resumir-pdf")),
    transcription("transcribir-audio", "transcribe-audio", "Transcribir audio", "Transcribe audio", "audio", (*AUDIO_INPUTS, *VIDEO_INPUTS),
                  ("txt", "docx", "srt", "zip"), TranscribirOptions, "tools.av.transcribe:run_transcribe",
                  "Pasa a texto entrevistas, clases, reuniones y notas de voz en TXT, Word o SRT. Se transcribe en nuestro servidor, sin IA externa.",
                  "Turn interviews, lectures, meetings and voice notes into text as TXT, Word or SRT. Transcribed on our server, with no external AI.",
                  ("video-a-subtitulos", "ogg-a-mp3")),
    transcription("video-a-subtitulos", "video-to-subtitles", "Vídeo a subtítulos", "Video to subtitles", "video", VIDEO_INPUTS,
                  ("srt", "vtt", "zip"), SubtitulosOptions, "tools.av.transcribe:run_subtitles",
                  "Crea los subtítulos SRT o VTT de un vídeo a partir de lo que se dice, con sus tiempos.",
                  "Create SRT or VTT subtitles for a video from what is said, with their timings.",
                  ("transcribir-audio", "mp4-a-mp3")),
]
