"""Copia de páginas de un PDF a otro sin perder lo que el documento guarda para ellas (D-377).

Con `pages.append` o `pages.extend` las capas ocultas pasan a verse (y el OCR las lee), los enlaces por nombre dejan de llevar
a su sitio y se quedan fuera los marcadores. `add_pages_from` de pikepdf se los lleva; aquí se añade lo que es del conjunto."""
from __future__ import annotations

import contextlib
from collections.abc import Iterable
from pathlib import Path

import pikepdf

from core.errors import ErrorCode, ToolError


def picked(src: pikepdf.Pdf, keep: Iterable[int]) -> pikepdf.Pdf:
    """PDF nuevo con esas páginas de `src` (desde 0, en ese orden) y su título, sus datos y su idioma."""
    new = pikepdf.new()
    new.add_pages_from(src, list(keep))
    for key, value in src.docinfo.items():
        if isinstance(value, pikepdf.String) and not str(key).startswith("/GTS_PDF"):
            new.docinfo[key] = str(value)
    if "/Lang" in src.Root:
        new.Root.Lang = pikepdf.String(str(src.Root.Lang))
    return new


def join(parts: list[tuple[str, Path]], dst: Path, max_pages: int, bookmarks: bool = True) -> int:
    """Une PDF en orden; devuelve el número de páginas. Con `bookmarks`, un marcador por parte con los suyos dentro."""
    # Las fuentes siguen abiertas hasta guardar: qpdf puede leer sus flujos al escribir el resultado.
    with contextlib.ExitStack() as stack:
        out = stack.enter_context(pikepdf.new())
        starts: list[tuple[str, int, int]] = []
        for title, path in parts:
            first = len(out.pages)
            try:
                src = stack.enter_context(pikepdf.open(path))
            except pikepdf.PasswordError as exc:
                raise ToolError(ErrorCode.PASSWORD_REQUIRED, title) from exc
            except pikepdf.PdfError as exc:
                raise ToolError(ErrorCode.CORRUPT_FILE, title) from exc
            if first + len(src.pages) > max_pages:
                raise ToolError(ErrorCode.LIMIT_EXCEEDED, f"pdf_pages:{first + len(src.pages)}>{max_pages}")
            out.add_pages_from(src)
            starts.append((title, first, _roots(out)))
        if bookmarks:
            with out.open_outline() as outline:
                own, outline.root[:] = list(outline.root), []
                done = 0
                for title, page, upto in starts:
                    item = pikepdf.OutlineItem(title, page)
                    item.children.extend(own[done:upto])
                    outline.root.append(item)
                    done = upto
        out.save(dst)
        return len(out.pages)


def _roots(pdf: pikepdf.Pdf) -> int:
    """Marcadores de primer nivel que tiene ahora."""
    if "/Outlines" not in pdf.Root:
        return 0
    count, node = 0, pdf.Root.Outlines.get("/First")
    while node is not None:
        count, node = count + 1, node.get("/Next")
    return count
