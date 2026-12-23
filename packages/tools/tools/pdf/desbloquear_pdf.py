"""desbloquear-pdf (A.6): quita cifrado y restricciones solo con la contraseña correcta; nunca fuerza."""
from __future__ import annotations

import shutil

from core.errors import ErrorCode, ToolError
from tools.base import ToolContext, derived_name
from tools.pdf.common import open_pdf, with_batch_zip

NOTES = {
    "es": "No tenía contraseña ni restricciones: es una copia igual.",
    "en": "It had no password or restrictions: this is an identical copy.",
}


def run(ctx: ToolContext) -> list[dict]:
    password = ctx.secrets.get("contrasena")
    outputs = []
    for inp in ctx.inputs:
        name = derived_name(inp.name, "-desbloqueado", "pdf")
        dst = ctx.output(name)
        with open_pdf(inp.path, password, ctx.plan.pdf_pages) as pdf:
            locked = pdf.is_encrypted
            if locked and not password and not pdf.owner_password_matched and not all(pdf.allow):
                # Se abre sin contraseña, pero alguien le quitó permisos: solo los devuelve quien sabe la suya (A.6 y D-44).
                raise ToolError(ErrorCode.PASSWORD_REQUIRED, "unlock_owner")
            if locked:
                pdf.save(dst, encryption=False)
        if not locked:
            shutil.copyfile(inp.path, dst)
        outputs.append({"path": str(dst), "name": name, "note": None if locked else NOTES.get(ctx.locale, NOTES["es"])})
    return with_batch_zip(ctx, outputs, "desbloqueados.zip")
