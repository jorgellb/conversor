"""epub-a-pdf, mobi-a-pdf, azw3-a-pdf y fb2-a-pdf (A.8) con `ebook-convert` de Calibre.

Calibre corre como subproceso con entorno vacío, sin red (el worker no tiene salida) y con su configuración dentro del
directorio del trabajo (12.1 y 12.3). Antes se revisa la entrada: ZIP sin bombas ni rutas que escapan, y ninguna
referencia a archivos locales (`file:`, rutas absolutas o `..` fuera del libro) en EPUB y FB2.
"""
from __future__ import annotations

import codecs
import html
import posixpath
import re
import struct
import zipfile
from pathlib import Path
from urllib.parse import unquote

import pikepdf

from core.errors import ErrorCode, ToolError
from core.zipguard import check_zip
from tools.base import ToolContext, derived_name, regular_output, run_engine
from tools.pdf.common import with_batch_zip

MM_TO_PT = 72 / 25.4
PAPER = {"A5": "a5", "A4": "a4", "Letter": "letter"}
TOC_TITLE = {"es": "Índice", "en": "Contents"}
MAX_TOC_PAGES = 60
TEXT_MEMBERS = (".xhtml", ".html", ".htm", ".xml", ".css", ".svg", ".opf", ".ncx", ".smil")
MAX_SCAN_BYTES = 64 * 1024 * 1024
# Atributos con comillas o sin ellas, `url(...)` y `@import "..."` de CSS (D-243).
REF = re.compile(r"""(?:\b(?:src|href|data|poster|xlink:href|l:href|srcset|full-path)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))"""
                 r"""|url\(\s*["']?([^"')]+)|@import\s+["']([^"']+))""", re.I)
SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:", re.I)
ENTITY = re.compile(r"<!ENTITY", re.I)


def _escapes(ref: str, member: str) -> bool:
    """La referencia apunta fuera del libro: `file:`, ruta absoluta o `..` por encima de la raíz."""
    ref = unquote(html.unescape(ref)).strip().replace("\\", "/")  # «%2e%2e/» también cuenta
    if not ref:
        return False
    if ref.lower().startswith("file:") or ref.startswith("/"):
        return True
    if SCHEME.match(ref):
        return False  # http, https, mailto, data…: el worker no tiene red y Calibre no los sigue
    path = ref.split("#", 1)[0].split("?", 1)[0]
    if not path:
        return False
    return posixpath.normpath(posixpath.join(posixpath.dirname(member), path)).startswith("..")


BINARY_MEMBERS = (".jpg", ".jpeg", ".png", ".gif", ".webp", ".bmp", ".ttf", ".otf", ".woff", ".woff2", ".mp3", ".mp4", ".m4a",
                  ".ogg", ".webm", ".opus")


def decode_text(data: bytes) -> str:
    """Texto con su codificación: BOM de UTF-8/16/32 o UTF-16 sin BOM (bytes nulos alternos); si no, UTF-8."""
    for bom, enc in ((codecs.BOM_UTF32_LE, "utf-32"), (codecs.BOM_UTF32_BE, "utf-32"), (codecs.BOM_UTF8, "utf-8-sig"),
                     (codecs.BOM_UTF16_LE, "utf-16"), (codecs.BOM_UTF16_BE, "utf-16")):
        if data.startswith(bom):
            return data.decode(enc, "replace")
    head = data[:200]
    if len(head) >= 4 and head[1::2].count(0) > len(head) // 4:
        return data.decode("utf-16-le", "replace")
    if len(head) >= 4 and head[0::2].count(0) > len(head) // 4:
        return data.decode("utf-16-be", "replace")
    return data.decode("utf-8", "replace")


def calibre_landlock(work: Path) -> list[tuple[Path, str]]:
    """Landlock para Calibre (12.3, D-243): escribe solo en su carpeta de trabajo (y en /dev, por la memoria compartida de
    QtWebEngine) y lee el sistema, pero no el almacén de archivos, el código del worker ni /run. Landlock también impide
    leer /proc/<pid>/environ de procesos de fuera del aislamiento (comprobación de ptrace)."""
    read = [Path(d) for d in ("/usr", "/lib", "/lib64", "/bin", "/etc", "/proc", "/sys", "/var/cache/fontconfig", "/opt/calibre")]
    return [(work, "rws"), (Path("/dev"), "rw"), *((d, "rx") for d in read if d.exists())]


def _scan_text(text: str, member: str) -> None:
    if ENTITY.search(text):
        raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "El libro declara entidades XML")
    for m in REF.finditer(text):
        values = [v for v in m.groups() if v]
        for value in values:
            for ref in (value.split(",") if "srcset" in m.group(0)[:8].lower() else [value]):
                if _escapes(ref.strip().split(" ")[0], member):
                    raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "El libro enlaza archivos que no están dentro de él")


def check_book(path: Path, ext: str) -> None:
    """Revisión previa (12.3): ningún libro llega a Calibre con referencias a archivos locales."""
    if ext == "epub":
        if not zipfile.is_zipfile(path):
            raise ToolError(ErrorCode.CORRUPT_FILE, "EPUB ilegible")
        check_zip(path)
        scanned = 0
        with zipfile.ZipFile(path) as zf:
            for info in zf.infolist():
                if info.is_dir() or info.filename.lower().endswith(BINARY_MEMBERS):
                    continue
                # Todo lo que no es una imagen, una fuente o un medio se revisa, tenga la extensión que tenga: Calibre
                # trata como texto lo que el OPF declara como tal (D-243).
                scanned += info.file_size
                if scanned > MAX_SCAN_BYTES:
                    raise ToolError(ErrorCode.LIMIT_EXCEEDED, "zip_too_big")
                _scan_text(decode_text(zf.read(info)), info.filename)
    elif ext == "fb2":
        from defusedxml import ElementTree as SafeET

        data = path.read_bytes()
        try:
            SafeET.fromstring(data)
        except Exception as exc:  # noqa: BLE001 - XML mal formado o con entidades (XXE)
            raise ToolError(ErrorCode.CORRUPT_FILE, "FB2 no válido") from exc
        _scan_text(decode_text(data), "libro.fb2")


def _title_on_top(textpage, title: str) -> bool:
    """El título está solo en la línea más alta de la página. Se mira la posición de los caracteres y no el orden del
    texto extraído, que con las fuentes de Calibre a veces mezcla líneas."""
    boxes = [textpage.get_charbox(i) for i in range(textpage.count_chars())]
    visible = [b for b in boxes if b[2] > b[0] and b[3] > b[1]]
    if not visible:
        return False
    highest = max(b[3] for b in visible)
    searcher = textpage.search(title, match_case=True)
    try:
        while (hit := searcher.get_next()) is not None:
            index, count = hit
            box = boxes[index]
            if box[3] < highest - 1.0:
                continue
            following = [b for b in boxes[index + count:] if b[2] > b[0] and b[3] > b[1]]
            if not following or following[0][3] < box[1] + 1.0:  # lo siguiente ya está en otra línea
                return True
    finally:
        searcher.close()
    return False


def _has_cover(pdf: pikepdf.Pdf) -> bool:
    """La primera página es la cubierta que pone Calibre: solo una imagen, con el nombre que le da él («Image0»). La añade
    después de numerar el libro, así que el índice no la cuenta."""
    resources = pdf.pages[0].obj.get("/Resources", pikepdf.Dictionary())
    return "/Font" not in resources and [str(k) for k in resources.get("/XObject", {}).keys()] == ["/Image0"]


def _write_numbers(pdf: pikepdf.Pdf, first: int, margin_pt: float) -> None:
    """El número de cada página del libro, centrado en el margen de abajo: sin él, los números del índice no servían en papel."""
    font = pdf.make_indirect(pikepdf.Dictionary(Type=pikepdf.Name.Font, Subtype=pikepdf.Name.Type1, BaseFont=pikepdf.Name.Helvetica))
    for number, page in enumerate(pdf.pages[first:], 1):
        left, bottom, right, _ = (float(v) for v in page.mediabox)
        name = page.add_resource(font, pikepdf.Name.Font, pikepdf.Name("/NumeroPagina"), replace_existing=True)
        x = (left + right) / 2 - 0.278 * 9 * len(str(number))  # las cifras de Helvetica miden 0,556 em
        page.contents_add(b"q\n", prepend=True)
        page.contents_add(f"\nQ q 0.35 g BT {name} 9 Tf {x:.2f} {bottom + margin_pt / 2 - 3:.2f} Td ({number}) Tj ET Q\n".encode())


def toc_to_front(path: Path, title: str, margin_pt: float = 0) -> int:
    """Calibre añade el índice al final y sin marcador. Se busca desde el final la página que empieza con su título,
    se pasan esas páginas al principio, detrás de la cubierta, y se numeran las páginas del PDF (i, ii… la cubierta y el
    índice; 1, 2… el libro) para que los números del índice sigan coincidiendo. Con sitio en el margen, también se
    escriben. Devuelve cuántas páginas tiene el índice (0 si no se encontró)."""
    import pypdfium2 as pdfium

    doc = pdfium.PdfDocument(str(path))
    try:
        total = len(doc)
        start = None
        for i in range(total - 1, max(-1, total - 1 - MAX_TOC_PAGES), -1):
            page = doc[i]
            textpage = page.get_textpage()
            try:
                if _title_on_top(textpage, title):
                    start = i
                    break
            finally:
                textpage.close()
                page.close()
    finally:
        doc.close()
    if not start:
        return 0
    count = total - start
    with pikepdf.open(path, allow_overwriting_input=True) as pdf:
        toc = [pdf.pages[i] for i in range(start, total)]
        for _ in range(count):
            del pdf.pages[start]
        cover = int(_has_cover(pdf))
        for k, page in enumerate(toc, cover):
            pdf.pages.insert(k, page)
        pdf.Root.PageLabels = pikepdf.Dictionary(
            Nums=pikepdf.Array([0, pikepdf.Dictionary(S=pikepdf.Name.r), cover + count, pikepdf.Dictionary(S=pikepdf.Name.D, St=1)]))
        if margin_pt >= 8 * MM_TO_PT:
            _write_numbers(pdf, cover + count, margin_pt)
        pdf.save(path)
    return count


FB = "http://www.gribuser.ru/xml/fictionbook/2.0"
FB2_WORDS = {"es": ("Sinopsis", "Notas"), "en": ("Synopsis", "Notes")}
# Calibre pone los títulos de un FB2 en cajas grises con borde.
FB2_CSS = "h1,h2,h3,h4,h5,h6{border:0!important;background-color:transparent!important;text-align:center!important}"


def tidy_fb2(path: Path, locale: str) -> None:
    """Prepara un FB2 para la plantilla de Calibre, que trata cada nota al pie como un capítulo (una página y una línea del
    índice por nota), titula la sinopsis en inglés y escribe el nombre interno de las notas («notes»)."""
    from xml.etree import ElementTree as ET

    from defusedxml import ElementTree as SafeET

    def q(tag: str) -> str:
        return f"{{{FB}}}{tag}"

    synopsis, notes = FB2_WORDS.get(locale, FB2_WORDS["es"])
    tree = SafeET.fromstring(path.read_bytes())  # ya revisado en check_book
    bodies = tree.findall(q("body"))
    if not bodies:
        return
    bodies[0].attrib.pop("name", None)
    for body in bodies[1:]:  # el primero es el libro; los que llevan nombre, las notas y los comentarios
        if body.attrib.pop("name", None) is None:
            continue
        for section in body.iter(q("section")):
            title = section.find(q("title"))
            if title is None or not section.get("id"):
                continue
            label = " ".join("".join(title.itertext()).split())
            section.remove(title)
            p = section.find(q("p"))
            if p is None:
                p = ET.Element(q("p"))
                section.insert(0, p)
            strong = ET.Element(q("strong"))
            strong.text, strong.tail, p.text = label, f" {p.text or ''}", None
            p.insert(0, strong)
        if body.find(q("title")) is None:
            title = ET.Element(q("title"))
            ET.SubElement(title, q("p")).text = notes
            body.insert(0, title)
    info = tree.find(f"{q('description')}/{q('title-info')}")
    annotation = info.find(q("annotation")) if info is not None else None
    if annotation is not None:
        info.remove(annotation)
        if "".join(annotation.itertext()).strip():
            body = ET.Element(q("body"))
            section = ET.SubElement(body, q("section"))
            ET.SubElement(ET.SubElement(section, q("title")), q("p")).text = synopsis
            section.extend(annotation)
            tree.insert(list(tree).index(bodies[0]), body)
    ET.register_namespace("", FB)
    ET.register_namespace("l", "http://www.w3.org/1999/xlink")
    path.write_bytes(ET.tostring(tree, encoding="utf-8", xml_declaration=True))


FONT_OBFUSCATION = ("http://www.idpf.org/2008/embedding", "http://ns.adobe.com/pdf/enc#RC")


def has_drm(path: Path, ext: str) -> bool:
    """DRM de un EPUB (encryption.xml con algo más que fuentes ofuscadas), un MOBI o un AZW3 (cifrado PalmDOC)."""
    if ext == "epub":
        try:
            with zipfile.ZipFile(path) as zf:
                # Los nombres sin distinguir mayúsculas y el XML con su codificación (D-243).
                names = {n.lower(): n for n in zf.namelist()}
                if "meta-inf/rights.xml" in names:
                    return True
                if "meta-inf/encryption.xml" not in names:
                    return False
                enc = decode_text(zf.read(names["meta-inf/encryption.xml"]))
        except zipfile.BadZipFile:
            return False
        algorithms = [a or b for a, b in re.findall(r"""Algorithm\s*=\s*(?:"([^"]+)"|'([^']+)')""", enc)]
        return any(a not in FONT_OBFUSCATION for a in algorithms)
    with open(path, "rb") as f:
        header = f.read(78 + 8)
        if len(header) < 86 or header[60:68] not in (b"BOOKMOBI", b"TEXtREAd"):
            raise ToolError(ErrorCode.CORRUPT_FILE, "MOBI o AZW3 no válido")
        (offset,) = struct.unpack(">I", header[78:82])  # el primer registro, tras los 78 bytes de la cabecera PDB
        f.seek(offset)
        record0 = f.read(16)
    if len(record0) < 14:
        raise ToolError(ErrorCode.CORRUPT_FILE, "MOBI o AZW3 no válido")
    (encryption,) = struct.unpack(">H", record0[12:14])
    return encryption != 0


def run(ctx: ToolContext) -> list[dict]:
    o = ctx.options
    outputs = []
    margin = f"{o.margenes_mm * MM_TO_PT:.1f}"
    title = TOC_TITLE.get(ctx.locale, TOC_TITLE["es"])
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        ext = (inp.ext or Path(inp.name).suffix.lstrip(".")).lower()
        check_book(inp.path, ext)
        # Como en libros_formato: un libro con DRM se dice antes de llamar a Calibre, que fallaba con un error genérico.
        if ext in ("epub", "mobi", "azw3") and has_drm(inp.path, ext):
            raise ToolError(ErrorCode.UNSUPPORTED_FORMAT, "libro_drm")
        work = ctx.work / f"libro-{n}"
        work.mkdir(parents=True, exist_ok=True)
        src = work / f"libro.{ext}"
        src.write_bytes(inp.path.read_bytes())
        if ext == "fb2":
            tidy_fb2(src, ctx.locale)
        tmp = work / "libro.pdf"
        args = ["ebook-convert", str(src), str(tmp), "--paper-size", PAPER.get(o.papel, "a5"),
                "--pdf-page-margin-left", margin, "--pdf-page-margin-right", margin,
                "--pdf-page-margin-top", margin, "--pdf-page-margin-bottom", margin,
                "--base-font-size", str(o.tamano_letra), "--pdf-default-font-size", str(o.tamano_letra),
                "--disable-remove-fake-margins", "--preserve-cover-aspect-ratio"]
        if ext == "fb2":
            args += ["--no-inline-fb2-toc", "--extra-css", FB2_CSS]  # el índice propio va aparte
        if o.indice:
            args += ["--pdf-add-toc", "--toc-title", title]
        env = {"QT_QPA_PLATFORM": "offscreen", "CALIBRE_CONFIG_DIRECTORY": str(work / "config"), "CALIBRE_TEMP_DIR": str(work),
               "CALIBRE_CACHE_DIRECTORY": str(work / "cache"), "QTWEBENGINE_CHROMIUM_FLAGS": "--no-sandbox --disable-gpu"}
        # Memoria de datos y no virtual: QtWebEngine reserva mucho espacio de direcciones y con RLIMIT_AS no arranca (D-52).
        # 1200 MB: por debajo de los 1536 MB del contenedor (D-191), para que salte este tope y no el OOM del cgroup.
        run_engine(args, cwd=work, timeout=900, mem_mb=1200, extra_env=env, limit_data=True, landlock=calibre_landlock(work))
        if tmp.is_symlink() or (tmp.exists() and not tmp.is_file()):
            regular_output(tmp, work)  # D-256: nunca un enlace que saque un archivo de fuera
        if not tmp.exists():
            raise ToolError(ErrorCode.ENGINE_FAILED, "Calibre no generó el PDF")
        with pikepdf.open(tmp) as pdf:
            if len(pdf.pages) > ctx.plan.pdf_pages:
                raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"pdf_pages:{len(pdf.pages)}>{ctx.plan.pdf_pages}")
        if o.indice:
            toc_to_front(tmp, title, o.margenes_mm * MM_TO_PT)
        name = derived_name(inp.name, "", "pdf")
        dst = ctx.output(name)
        dst.write_bytes(tmp.read_bytes())
        outputs.append({"path": str(dst), "name": name})
    return with_batch_zip(ctx, outputs, "libros-pdf.zip")
