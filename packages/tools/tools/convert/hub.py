"""convertir-desde-pdf (A.9): una página cuyo formulario cambia con el formato; delega en la herramienta de ese formato
con las mismas opciones y en el mismo worker (el enrutado ya lo eligió según el formato)."""
from __future__ import annotations

import dataclasses

from pydantic import ValidationError

from core.errors import ErrorCode, ToolError
from core.registry import load_impl, load_registry
from tools.base import ToolContext
from tools.convert.specs import FORMATS


def run(ctx: ToolContext) -> list[dict]:
    values = ctx.options.model_dump()
    slug = FORMATS.get(values.get("formato", ""))
    if slug is None:
        raise ToolError(ErrorCode.INVALID_OPTIONS, "formato")
    spec = load_registry().require(slug)
    accepted = spec.options.model_fields
    chosen = {k: v for k, v in values.items() if k in accepted and v is not None}  # vacío: lo de serie de ese formato (D-439)
    try:
        options = spec.options.model_validate(chosen)
    except ValidationError as exc:
        # Un valor que este formato no tiene, como blanco y negro en JPG (D-284 y D-288): la opción dice a qué formatos
        # se aplica, así que en los demás se queda en su valor por defecto, como antes.
        unknown = {err["loc"][0] for err in exc.errors() if err["type"] == "literal_error" and err["loc"]}
        try:
            options = spec.options.model_validate({k: v for k, v in chosen.items() if k not in unknown})
        except ValidationError as again:
            raise ToolError(ErrorCode.INVALID_OPTIONS, str(again)[:200]) from again
    return load_impl(spec)(dataclasses.replace(ctx, tool=slug, options=options))
