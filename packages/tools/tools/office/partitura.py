"""musicxml-a-pdf y midi-a-pdf (7.13, F6-L, D-228): MuseScore 3 (GPL) como programa externo y sin interfaz.

`mscore3 -o salida.pdf entrada` con `QT_QPA_PLATFORM=offscreen` y su configuración dentro del directorio del trabajo.
MusicXML se comprueba antes con defusedxml (sin entidades ni DTD externos, 16.4); el .mxl es un ZIP con su
META-INF/container.xml y pasa por `check_zip`. MIDI: MuseScore lo transcribe a partitura (cuantización automática).
"""
from __future__ import annotations

import shutil
import zipfile
import zlib
from pathlib import Path

from core.errors import ErrorCode, ToolError
from core.zipguard import check_zip
from tools.base import ToolContext, derived_name, run_engine
from tools.office import musicxml
from tools.pdf.common import with_batch_zip

MAX_BYTES = 20 * 1024 * 1024
MAX_MXL_UNCOMPRESSED = 25 * 1024 * 1024
MAX_MIDI_PDF_BYTES = 2 * 1024 * 1024
MAX_MIDI_PDF_SECONDS = 30 * 60
MSCORE_MEM_MB = 1200  # por debajo del límite del contenedor de workeroffice (1536 MB): si no, el límite no saltaría nunca


def _check_other(stream) -> None:
    """Los demás XML de un .mxl (particellas, restos de macOS): MuseScore no los abre, pero sin entidades ni nada externo."""
    import defusedxml.ElementTree as DET
    from defusedxml import DefusedXmlException

    try:
        for _event, elem in DET.iterparse(stream, events=("end",), forbid_dtd=False, forbid_entities=True, forbid_external=True):
            elem.clear()
    except (DefusedXmlException, ValueError) as exc:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "xml_entities") from exc
    except SyntaxError:  # ni siquiera es XML: los «._partitura.xml» que añade macOS al comprimir
        pass


def _rootfile(zf: zipfile.ZipFile) -> str | None:
    """La partitura que dice META-INF/container.xml (la que abre MuseScore)."""
    import defusedxml.ElementTree as DET

    try:
        raw = zf.read("META-INF/container.xml")
    except KeyError:
        return None
    except (zipfile.BadZipFile, OSError, zlib.error) as exc:
        raise ToolError(ErrorCode.CORRUPT_FILE, "MusicXML no válido") from exc
    try:
        root = DET.fromstring(raw, forbid_dtd=True, forbid_entities=True, forbid_external=True)
    except Exception as exc:  # noqa: BLE001 - DefusedXmlException, ParseError o ValueError
        raise ToolError(ErrorCode.INVALID_OPTIONS, "xml_entities") from exc
    node = next((el for el in root.iter() if el.tag.rsplit("}", 1)[-1] == "rootfile"), None)
    return node.get("full-path") if node is not None else None


def _checked(inp, dst: Path, breaks: bool = True) -> musicxml.Layout:
    """Comprueba la entrada y deja en `dst` lo que abrirá MuseScore."""
    ext = (inp.ext or Path(inp.name).suffix.lstrip(".")).lower()
    if inp.path.stat().st_size > MAX_BYTES:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, "file_mb:>20")
    if ext in ("musicxml", "xml", "mxl") and not zipfile.is_zipfile(inp.path):
        with open(inp.path, "rb") as stream:
            return musicxml.rewrite(stream, dst, inp.path.stat().st_size, breaks)
    if ext in ("musicxml", "xml", "mxl"):
        # La partitura es la que dice container.xml (D-233), pero se comprueban todos los XML del ZIP.
        check_zip(inp.path, max_uncompressed=MAX_MXL_UNCOMPRESSED)
        try:
            with zipfile.ZipFile(inp.path) as zf:
                scores = [i.filename for i in zf.infolist() if not i.is_dir() and i.filename.lower().endswith((".xml", ".musicxml"))
                          and not i.filename.lower().startswith(("meta-inf/", "__macosx/")) and not Path(i.filename).name.startswith("._")]
                main = _rootfile(zf) or next(iter(scores), None)
                if main is None:
                    raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "musicxml_not_score")
                if main not in zf.namelist():
                    raise ToolError(ErrorCode.CORRUPT_FILE, "MXL sin la partitura que indica container.xml")
                for info in zf.infolist():
                    if info.filename != main and not info.is_dir() and info.filename.lower().endswith((".xml", ".musicxml")):
                        with zf.open(info) as stream:
                            _check_other(stream)
                with zf.open(main) as stream:
                    return musicxml.rewrite(stream, dst, zf.getinfo(main).file_size, breaks)
        except (zipfile.BadZipFile, RuntimeError, NotImplementedError, EOFError, zlib.error) as exc:
            # CRC erróneo, cifrado o compresión que zipfile no admite.
            raise ToolError(ErrorCode.CORRUPT_FILE, "MXL dañado o cifrado") from exc
    # midi-a-pdf: MuseScore tarda minutos con MIDI grandes; se acotan el tamaño y la duración.
    from tools.av import midi, midifile

    song = midi.load(inp.path.read_bytes())
    if inp.path.stat().st_size > MAX_MIDI_PDF_BYTES or song.seconds() > MAX_MIDI_PDF_SECONDS:
        raise ToolError(ErrorCode.LIMIT_EXCEEDED, "MIDI demasiado largo para pasarlo a partitura")
    dst.write_bytes(midifile.write(midifile.for_score(song)))
    return musicxml.Layout()


def _engrave(ctx: ToolContext, inp, folder: Path, breaks: bool = True) -> tuple[Path, int, musicxml.Layout]:
    """La partitura en PDF, sus páginas y lo que pedía el archivo."""
    import pypdfium2 as pdfium

    folder.mkdir(parents=True, exist_ok=True)
    src = folder / ("entrada.mid" if ctx.tool == "midi-a-pdf" else "entrada.musicxml")
    layout = _checked(inp, src, breaks)
    # El estilo va en sus preferencias y no con -S, que lo aplica cuando la partitura ya está maquetada.
    (folder / "estilo.mss").write_text(layout.style(), encoding="utf-8")
    (folder / "config" / "MuseScore").mkdir(parents=True, exist_ok=True)
    (folder / "config" / "MuseScore" / "MuseScore3.ini").write_text(f"[import]\nstyle\\styleFile={folder / 'estilo.mss'}\n", encoding="utf-8")
    env = {"QT_QPA_PLATFORM": "offscreen", "XDG_RUNTIME_DIR": str(folder), "XDG_CONFIG_HOME": str(folder / "config"),
           "XDG_DATA_HOME": str(folder / "data"), "XDG_CACHE_HOME": str(folder / "cache")}
    if ctx.settings.ENGINES_LIBRARY_PATH:
        env["LD_LIBRARY_PATH"] = ctx.settings.ENGINES_LIBRARY_PATH
    run_engine([ctx.settings.MSCORE_BIN, "-o", "salida.pdf", src.name], cwd=folder, timeout=600, mem_mb=MSCORE_MEM_MB, limit_data=True,
               extra_env=env, ok_codes=tuple(range(256)))
    produced = folder / "salida.pdf"
    if not produced.exists() or produced.stat().st_size == 0:
        raise ToolError(ErrorCode.CORRUPT_FILE, "MuseScore no ha podido leer la partitura")
    pdf = pdfium.PdfDocument(produced)
    pages = len(pdf)
    pdf.close()
    return produced, pages, layout


def run(ctx: ToolContext) -> list[dict]:
    if not Path(ctx.settings.MSCORE_BIN).is_file():
        raise ToolError(ErrorCode.ENGINE_FAILED, "MuseScore no está instalado")
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        produced, pages, layout = _engrave(ctx, inp, ctx.work / f"partitura-{n}")
        if pages > layout.pages * 1.1 and layout.pages:
            # Los compases no caben en las líneas que traía el archivo: salen líneas de un compás y páginas a medias. Mejor sin sus saltos.
            again, fewer, _ = _engrave(ctx, inp, ctx.work / f"partitura-{n}-b", breaks=False)
            produced = again if fewer < pages else produced
        name = derived_name(inp.name, "", "pdf")
        dst = ctx.output(name)
        shutil.move(produced, dst)
        outputs.append({"path": str(dst), "name": name, "note": None})
    return with_batch_zip(ctx, outputs, f"{ctx.tool}.zip")
