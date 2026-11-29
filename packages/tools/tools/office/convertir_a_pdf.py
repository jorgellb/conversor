"""convertir-a-pdf (7.3): elige el motor según el tipo real de cada archivo."""
from __future__ import annotations

from pathlib import Path

from tools.base import ToolContext, derived_name
from tools.office import gotenberg
from tools.office.office_a_pdf import check_native_spec, convert_office, native_range, page_count, select_pages
from tools.pdf.common import with_batch_zip
from tools.pdf.imagen import a4_layout, image_blob, images_pdf

IMAGES = {"jpg", "png", "gif", "bmp", "tiff", "webp"}


def _image(ctx: ToolContext, path: Path, name: str, ext: str) -> Path:
    dst = ctx.output(derived_name(name, "", "pdf"))
    dst.write_bytes(images_pdf(image_blob(path, ctx.settings.IMAGE_MAX_PIXELS), a4_layout()))
    select_pages(dst, ctx.options.paginas, ctx.plan.pdf_pages)
    return dst


def _html(ctx: ToolContext, path: Path, name: str) -> Path:
    o = ctx.options
    fields = {"printBackground": "true", "paperWidth": "8.27", "paperHeight": "11.7", "skipNetworkIdleEvent": "true"}
    if o.formato == "pdfa":
        fields["pdfa"] = "PDF/A-2b"
    elif o.formato == "pdfua":
        fields["pdfua"] = "true"
        fields["generateTaggedPdf"] = "true"
    if o.formato != "pdf":
        check_native_spec(o.paginas)
    data = gotenberg.chromium_html(ctx.settings.GOTENBERG_URL, path, fields)
    dst = ctx.output(derived_name(name, "", "pdf"))
    dst.write_bytes(data)
    if o.formato == "pdf":
        select_pages(dst, o.paginas, ctx.plan.pdf_pages)
        return dst
    # PDF/A y PDF/UA: el rango lo aplica Chromium para no perder las etiquetas ni los metadatos (D-182).
    ranges = native_range(o.paginas, page_count(dst, ctx.plan.pdf_pages))
    if ranges:
        dst.write_bytes(gotenberg.chromium_html(ctx.settings.GOTENBERG_URL, path, {**fields, "nativePageRanges": ranges}))
    return dst


def run(ctx: ToolContext) -> list[dict]:
    outputs = []
    for n, inp in enumerate(ctx.inputs):
        ctx.report(n / len(ctx.inputs), None)
        ext = inp.ext or Path(inp.name).suffix.lstrip(".").lower()
        if ext in IMAGES:
            dst = _image(ctx, inp.path, inp.name, ext)
        elif ext == "html":
            dst = _html(ctx, inp.path, inp.name)
        else:
            dst = convert_office(ctx, inp.path, inp.name, Path(inp.name).suffix.lstrip(".").lower() or ext)
        outputs.append({"path": str(dst), "name": derived_name(inp.name, "", "pdf")})
    return with_batch_zip(ctx, outputs, "convertidos-pdf.zip")
