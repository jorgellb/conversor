"""Códigos de error estables con mensaje traducido (docs/ERRORS.md)."""
from __future__ import annotations

from enum import StrEnum


class ErrorCode(StrEnum):
    FILE_TOO_LARGE = "FILE_TOO_LARGE"
    TOO_MANY_FILES = "TOO_MANY_FILES"
    UNSUPPORTED_FORMAT = "UNSUPPORTED_FORMAT"
    PASSWORD_REQUIRED = "PASSWORD_REQUIRED"
    WRONG_PASSWORD = "WRONG_PASSWORD"
    INVALID_OPTIONS = "INVALID_OPTIONS"
    QUOTA_EXCEEDED = "QUOTA_EXCEEDED"
    QUEUE_FULL = "QUEUE_FULL"
    DISK_FULL = "DISK_FULL"
    TIMEOUT = "TIMEOUT"
    WORKER_LOST = "WORKER_LOST"
    NOT_FOUND = "NOT_FOUND"
    UNAUTHORIZED = "UNAUTHORIZED"
    FORBIDDEN = "FORBIDDEN"
    REAUTH_REQUIRED = "REAUTH_REQUIRED"
    TOOL_DISABLED = "TOOL_DISABLED"
    TURNSTILE_FAILED = "TURNSTILE_FAILED"
    RATE_LIMITED = "RATE_LIMITED"
    CORRUPT_FILE = "CORRUPT_FILE"
    LIMIT_EXCEEDED = "LIMIT_EXCEEDED"
    ENGINE_FAILED = "ENGINE_FAILED"
    PDFA_NEEDS_GHOSTSCRIPT = "PDFA_NEEDS_GHOSTSCRIPT"
    NOT_SMALLER = "NOT_SMALLER"
    AI_CONSENT_REQUIRED = "AI_CONSENT_REQUIRED"
    AI_BUDGET_EXHAUSTED = "AI_BUDGET_EXHAUSTED"
    AI_UNAVAILABLE = "AI_UNAVAILABLE"
    REDACTION_FAILED = "REDACTION_FAILED"
    URL_UNREACHABLE = "URL_UNREACHABLE"
    MAIL_FAILED = "MAIL_FAILED"
    NO_IMAGES = "NO_IMAGES"
    NO_TABLES = "NO_TABLES"
    NO_SPEECH = "NO_SPEECH"
    PRINT_RESTRICTED = "PRINT_RESTRICTED"
    PASS_REQUIRED = "PASS_REQUIRED"
    PAYMENT_FAILED = "PAYMENT_FAILED"
    INTERNAL = "INTERNAL"


MESSAGES: dict[str, dict[str, str]] = {
    "PASS_REQUIRED": {"es": "Esta herramienta usa mucho servidor: necesita el pase de 24 horas (1 €). Las herramientas ligeras siguen siendo gratis.",
                      "en": "This tool uses a lot of server power: it needs the 24-hour pass (€1). Light tools stay free."},
    "PAYMENT_FAILED": {"es": "No se ha podido completar el pago con PayPal. No se te ha cobrado nada: vuelve a intentarlo.",
                       "en": "The PayPal payment could not be completed. You have not been charged: please try again."},
    "PRINT_RESTRICTED": {"es": "Este PDF no permite imprimir. Si tienes la contraseña de propietario, quita la restricción con «Desbloquear PDF».",
                         "en": "This PDF does not allow printing. If you have the owner password, remove the restriction with “Unlock PDF”."},
    "NO_SPEECH": {"es": "No se ha encontrado voz en el audio: comprueba que el archivo tiene sonido y que no es solo música o silencio.",
                  "en": "No speech was found in the audio: check that the file has sound and is not just music or silence."},
    "NO_IMAGES": {"es": "El PDF no contiene imágenes que extraer con esas opciones: baja «Ignorar imágenes de menos de (px)» o convierte las páginas enteras con «PDF a JPG».",
                  "en": "The PDF contains no images to extract with those options: lower “Ignore images smaller than (px)” or convert whole pages with “PDF to JPG”."},
    "NO_TABLES": {"es": "No se han encontrado tablas en el PDF. Prueba con «PDF a Excel», que también saca el texto, o pasa antes «OCR de PDF» si es un escaneo.",
                  "en": "No tables were found in the PDF. Try “PDF to Excel”, which also extracts the text, or run “OCR PDF” first if it is a scan."},
    "MAIL_FAILED": {"es": "No se ha podido enviar el correo. Inténtalo de nuevo más tarde.",
                    "en": "The email could not be sent. Please try again later."},
    "URL_UNREACHABLE": {"es": "No se ha podido abrir esa dirección: comprueba que existe y que es pública.",
                        "en": "That address could not be opened: check that it exists and is public."},
    "REDACTION_FAILED": {"es": "No se ha podido comprobar que lo tapado ya no está en el archivo y, por seguridad, no se entrega el resultado. Vuelve a intentarlo rasterizando las páginas afectadas.",
                         "en": "The redaction check failed, so for safety the result is not delivered. Try again rasterising the affected pages."},
    "FILE_TOO_LARGE": {"es": "El archivo supera el tamaño máximo de tu plan.", "en": "The file exceeds your plan's size limit."},
    "TOO_MANY_FILES": {"es": "Has añadido más archivos de los que admite tu plan en una tarea.", "en": "You added more files than your plan allows per task."},
    "UNSUPPORTED_FORMAT": {"es": "El formato real del archivo no es compatible con esta herramienta: elige otro archivo o conviértelo antes.",
                           "en": "The file's real format is not supported by this tool: choose another file or convert it first."},
    "PASSWORD_REQUIRED": {"es": "El PDF está protegido: escribe su contraseña.", "en": "The PDF is protected: enter its password."},
    "WRONG_PASSWORD": {"es": "La contraseña no es correcta.", "en": "The password is not correct."},
    "INVALID_OPTIONS": {"es": "Alguna opción no es válida.", "en": "Some option is not valid."},
    "QUOTA_EXCEEDED": {"es": "Has llegado al límite diario. Vuelve mañana o usa el pase de 24 horas, que lo amplía.", "en": "You reached the daily limit. Come back tomorrow or use the 24-hour pass, which raises it."},
    "QUEUE_FULL": {"es": "Ahora mismo hay mucha cola. Inténtalo en unos minutos o usa la versión del navegador si existe.", "en": "The queue is very long right now. Try again in a few minutes or use the browser version if available."},
    "DISK_FULL": {"es": "El servicio está saturado: inténtalo en unos minutos.", "en": "The service is busy: please try again in a few minutes."},
    "TIMEOUT": {"es": "El proceso ha tardado demasiado y se ha detenido: prueba con un archivo más pequeño o con menos páginas.",
                "en": "Processing took too long and was stopped: try a smaller file or fewer pages."},
    "WORKER_LOST": {"es": "El proceso se ha interrumpido varias veces y se ha cancelado: vuelve a intentarlo dentro de un rato.",
                    "en": "Processing was interrupted several times and was cancelled: try again in a while."},
    "NOT_FOUND": {"es": "No se ha encontrado.", "en": "Not found."},
    "UNAUTHORIZED": {"es": "Tienes que iniciar sesión.", "en": "You need to sign in."},
    "FORBIDDEN": {"es": "No tienes permiso para esta acción.", "en": "You are not allowed to do this."},
    "REAUTH_REQUIRED": {"es": "Por seguridad, para borrar la cuenta tienes que haber entrado hace menos de 24 horas.",
                        "en": "For security, you must have signed in within the last 24 hours to delete your account."},
    "TOOL_DISABLED": {"es": "Esta herramienta no está disponible ahora mismo: vuelve a intentarlo más tarde.", "en": "This tool is not available right now: please try again later."},
    "TURNSTILE_FAILED": {"es": "No hemos podido comprobar que no eres un robot: vuelve a cargar la página e inténtalo otra vez.",
                         "en": "We could not verify that you are human: reload the page and try again."},
    "RATE_LIMITED": {"es": "Demasiadas peticiones. Espera un momento.", "en": "Too many requests. Please wait a moment."},
    "CORRUPT_FILE": {"es": "El archivo está dañado o no se puede leer: vuelve a descargarlo o a exportarlo.", "en": "The file is damaged or cannot be read: download or export it again."},
    "LIMIT_EXCEEDED": {"es": "El archivo es demasiado grande para esta herramienta: prueba con uno más pequeño o divídelo.",
                       "en": "The file is too large for this tool: try a smaller one or split it."},
    "ENGINE_FAILED": {"es": "No se ha podido procesar el archivo. Comprueba que se abre bien en tu dispositivo; si es así, avísanos con «Informar de un problema».",
                      "en": "The file could not be processed. Check that it opens correctly on your device; if it does, tell us with “Report a problem”."},
    "PDFA_NEEDS_GHOSTSCRIPT": {"es": "Este PDF no se puede convertir a PDF/A sin rasterizarlo: vuelve a probar con «Si no se puede hacer PDF/A, rasterizar las páginas», en «Opciones adicionales».",
                               "en": "This PDF cannot be converted to PDF/A without rasterising it: try again with “If PDF/A is not possible, rasterise pages”, under “More options”."},
    "NOT_SMALLER": {"es": "No se ha podido reducir más: te devolvemos el original.", "en": "It could not be made smaller: you get the original back."},
    "AI_CONSENT_REQUIRED": {"es": "Para usar la IA, acepta antes el aviso de la herramienta.", "en": "To use AI, first accept the tool's notice."},
    "AI_BUDGET_EXHAUSTED": {"es": "La IA ha llegado hoy a su límite de uso.", "en": "AI has reached today's usage limit."},
    "AI_UNAVAILABLE": {"es": "La IA no está disponible ahora mismo: vuelve a intentarlo en unos minutos.", "en": "AI is not available right now: try again in a few minutes."},
    "INTERNAL": {"es": "Ha ocurrido un error inesperado. Inténtalo de nuevo.", "en": "An unexpected error occurred. Please try again."},
}


# Detalles con su propio texto (el código del error no cambia). El detalle llega como «clave:valores».
DETAILS: dict[str, dict[str, str]] = {
    # «ai_pages:150>30»: páginas del documento y máximo de páginas por tarea de IA del plan (9.3).
    "ai_pages": {"es": "Tu plan permite {max} páginas por tarea de IA y el documento tiene {need}: elige un rango de páginas.",
                 "en": "Your plan allows {max} pages per AI task and the document has {need}: choose a page range."},
    # «ai_task:25>20»: peticiones que necesita el documento y máximo por tarea (6.3).
    "ai_task": {"es": "Este documento necesitaría {need} peticiones de IA y tu plan permite {max} por tarea: elige un rango de páginas más corto.",
                "en": "This document would need {need} AI requests and your plan allows {max} per task: choose a shorter page range."},
    # «ai_doc:25>20»: peticiones que necesita un Word, Excel o PowerPoint para traducirse y máximo por tarea (6.3).
    "ai_doc": {"es": "Este documento necesitaría {need} peticiones de IA y tu plan permite {max} por tarea: divídelo en partes más pequeñas y tradúcelas por separado.",
               "en": "This document would need {need} AI requests and your plan allows {max} per task: split it into smaller parts and translate them separately."},
    # «ai_files:25>20»: peticiones (una por archivo, ticket-a-excel) y máximo por tarea (6.3).
    "ai_files": {"es": "Estos archivos necesitarían {need} peticiones de IA (una por archivo) y tu plan permite {max} por tarea: sube menos a la vez.",
                 "en": "These files would need {need} AI requests (one per file) and your plan allows {max} per task: upload fewer at once."},
    # «ai_span:25>20»: peticiones que necesita una grabación o unos subtítulos y máximo por tarea (6.3, F3-E).
    "ai_span": {"es": "Esto necesitaría {need} peticiones de IA y tu plan permite {max} por tarea: elige un tramo más corto con «Desde» y «Hasta».",
                "en": "This would need {need} AI requests and your plan allows {max} per task: choose a shorter section with “From” and “To”."},
    # «audio_minutes:45>30»: minutos del tramo elegido y máximo de audio por tarea del plan (9.3).
    "audio_minutes": {"es": "Tu plan permite {max} minutos de audio por tarea y el tramo elegido dura {need}: elige un tramo más corto con «Desde» y «Hasta».",
                      "en": "Your plan allows {max} minutes of audio per task and the chosen section lasts {need}: choose a shorter one with “From” and “To”."},
    "subs_empty": {"es": "No hay texto que traducir en los subtítulos (o en el tramo elegido).",
                   "en": "There is no text to translate in the subtitles (or in the chosen section)."},
    "subs_range": {"es": "El tramo elegido no es válido: «Desde» tiene que ir antes de «Hasta» y dentro de la duración.",
                   "en": "The chosen section is not valid: “From” must come before “To” and within the duration."},
    "ai_day": {"es": "Has usado todas tus peticiones de IA de hoy.", "en": "You have used all your AI requests for today."},
    "chat_expired": {"es": "El documento de este chat ya no está: vuelve a prepararlo.",
                     "en": "This chat's document is no longer available: prepare it again."},
    "chat_not_ready": {"es": "El documento aún no está preparado.", "en": "The document is not ready yet."},
    "ai_same_language": {"es": "El idioma de origen y el de destino son el mismo.", "en": "The source and target languages are the same."},
    "ai_empty": {"es": "No se ha encontrado texto en las páginas elegidas.", "en": "No text was found in the selected pages."},
    "ai_account": {"es": "Las herramientas de IA necesitan una cuenta: inicia sesión o regístrate gratis.",
                   "en": "AI tools need an account: sign in or sign up for free."},
    # web-a-pdf y captura-web: la web contesta 401, 403 o 429 a quien no es una persona con su navegador (D-414).
    "web_blocked": {"es": "Esa web no deja entrar a programas o pide iniciar sesión. Guárdala desde tu navegador y conviértela con «HTML a PDF».",
                    "en": "That site does not let programs in or asks you to sign in. Save it from your browser and convert it with “HTML to PDF”."},
    "image_no_tables": {"es": "No se ha encontrado ninguna tabla en la imagen.", "en": "No table was found in the image."},
    "not_receipt": {"es": "La imagen no parece un ticket de compra ni una factura simplificada.",
                    "en": "The image does not look like a receipt or a simplified invoice."},
    # pdf-a-audio (9.3 y 6.4): «tts_chars:25000>20000» son los caracteres que se leerían y el máximo por tarea del plan.
    "tts_chars": {"es": "Tu plan permite leer {max} caracteres por tarea y las páginas elegidas tienen {need}: elige un rango de páginas más corto.",
                  "en": "Your plan allows {max} characters per task and the selected pages have {need}: choose a shorter page range."},
    "tts_account": {"es": "«PDF a audio» necesita una cuenta: inicia sesión o regístrate gratis.",
                    "en": "“PDF to audio” needs an account: sign in or sign up for free."},
    "tts_voice_es": {"es": "La lectura en español aún no está disponible. Si el documento está en inglés, elige ese idioma.",
                     "en": "Reading in Spanish is not available yet. If the document is in English, choose that language."},
    "tts_voice_en": {"es": "La lectura en inglés no está disponible ahora mismo.", "en": "Reading in English is not available right now."},
    "tts_language": {"es": "El texto no parece estar en español ni en inglés, los dos idiomas que se pueden leer.",
                     "en": "The text does not seem to be in Spanish or English, the two languages that can be read."},
    "tts_count": {"es": "Este PDF tiene demasiado texto o es demasiado complejo para preparar su lectura a tiempo: divídelo antes con «Dividir PDF».",
                  "en": "This PDF has too much text or is too complex to prepare for reading in time: split it first with “Split PDF”."},
    "tts_empty": {"es": "No hay texto que leer en las páginas elegidas.", "en": "There is no text to read in the selected pages."},
    # Facturas electrónicas (F4-D2): «invoice_syntax:ubl>facturae» es la sintaxis del archivo y la de la página.
    "invoice_syntax": {"es": "Esta página convierte otra sintaxis de factura (el archivo es de otra): usa «Factura electrónica a PDF», que admite UBL, CII, Facturae y FatturaPA.",
                       "en": "This page converts another invoice syntax: use “E-invoice to PDF”, which accepts UBL, CII, Facturae and FatturaPA."},
    "invoice_xsd_invalid": {"es": "La factura no cumple el esquema oficial de UBL 2.1 o CII D16B: compruébala antes con «Validar factura electrónica».",
                            "en": "The invoice does not meet the official UBL 2.1 or CII D16B schema: check it first with “Validate e-invoice”."},
    "facturae_xsd_invalid": {"es": "La factura Facturae no cumple su esquema oficial: compruébala antes con «Validar factura electrónica».",
                             "en": "The Facturae invoice does not meet its official schema: check it first with “Validate e-invoice”."},
    "not_invoice": {"es": "El archivo no es una factura UBL, CII ni Facturae.", "en": "The file is not a UBL, CII or Facturae invoice."},
    # Sello de la plataforma (firmar-pdf, 10 y D-188).
    "share_account": {"es": "Para compartir con un enlace hace falta una cuenta: inicia sesión o regístrate gratis.",
                      "en": "Sharing with a link needs an account: sign in or sign up for free."},
    "share_hours": {"es": "Con tu plan el enlace puede durar como mucho {max} horas.", "en": "With your plan the link can last at most {max} hours."},
    "seal_account": {"es": "El sello de la plataforma necesita una cuenta: inicia sesión o regístrate gratis.",
                     "en": "The platform seal needs an account: sign in or sign up for free."},
    "seal_disabled": {"es": "El sello de la plataforma está apagado ahora mismo.", "en": "The platform seal is switched off right now."},
    "seal_config": {"es": "El sello de la plataforma no está disponible ahora mismo.", "en": "The platform seal is not available right now."},
    "seal_tsa": {"es": "No se ha podido obtener el sello de tiempo: vuelve a probar en unos minutos.",
                 "en": "The time stamp could not be obtained: try again in a few minutes."},
    "seal_account_limit": {"es": "Has usado hoy todos los sellos de la plataforma de tu cuenta: vuelve a probar mañana.",
                           "en": "You have used all of your account's platform seals for today: try again tomorrow."},
    "seal_revinfo": {"es": "No se ha podido comprobar la revocación del sello para el nivel B-LT: vuelve a probar en unos minutos.",
                     "en": "The seal's revocation could not be checked for level B-LT: try again in a few minutes."},
    "own_chain_invalid": {"es": "No se ha podido leer el certificado del archivo .p12 o .pfx.", "en": "The certificate in the .p12 or .pfx file could not be read."},
    "own_key_unsupported": {"es": "El certificado usa un tipo de clave que no se admite (solo RSA y EC).", "en": "The certificate uses an unsupported key type (only RSA and EC)."},
    "own_cert_expired": {"es": "El certificado está caducado o todavía no es válido.", "en": "The certificate has expired or is not valid yet."},
    "own_state_invalid": {"es": "La firma preparada no coincide con el PDF: vuelve a empezar la firma.", "en": "The prepared signature does not match the PDF: start signing again."},
    "own_signature_invalid": {"es": "La firma no corresponde a la clave del certificado: revisa el archivo .p12 y la contraseña.",
                              "en": "The signature does not match the certificate key: check the .p12 file and its password."},
    "own_output_invalid": {"es": "La firma resultante no se ha podido comprobar.", "en": "The resulting signature could not be checked."},
    "own_key_usage": {"es": "El certificado no sirve para firmar (su uso de clave no incluye la firma digital).",
                      "en": "The certificate cannot be used to sign (its key usage does not include digital signature)."},
    "own_revinfo": {"es": "No se ha podido consultar la revocación de tu certificado: vuelve a intentarlo o elige B-T.",
                    "en": "The revocation of your certificate could not be checked: try again or choose B-T."},
    "own_chain_path": {"es": "No se ha podido completar la cadena de tu certificado hasta su raíz: expórtalo con la cadena completa.",
                       "en": "Your certificate chain could not be completed up to its root: export it with the full chain."},
    "own_one_file": {"es": "Con certificado propio se firma un PDF cada vez.", "en": "With your own certificate, one PDF is signed at a time."},
    "seal_field_missing": {"es": "El PDF no tiene un campo de firma con ese nombre.", "en": "The PDF has no signature field with that name."},
    "seal_field_signed": {"es": "Ese campo de firma ya está firmado: elige otro o crea uno nuevo.",
                          "en": "That signature field is already signed: choose another one or create a new one."},
    "seal_locked": {"es": "El documento está certificado sin permitir cambios: no se le puede añadir otra firma sin invalidarlo.",
                    "en": "The document is certified with no changes allowed: another signature cannot be added without invalidating it."},
    "seal_certify_signed": {"es": "Solo se puede certificar un documento sin firmas: quita la certificación o usa el original sin firmar.",
                            "en": "Only an unsigned document can be certified: turn off certification or use the unsigned original."},
    "seal_lta_existing": {"es": "El documento ya tiene sellos de tiempo de documento: elige el nivel B-LT.",
                          "en": "The document already has document time stamps: choose level B-LT."},
    "seal_image": {"es": "La imagen de la firma no es válida: vuelve a dibujarla o a escribirla.", "en": "The signature image is not valid: draw or type it again."},
    "seal_invalid": {"es": "El sello no se ha podido completar correctamente.", "en": "The seal could not be completed correctly."},
    "seal_size": {"es": "Para el sello, el PDF puede tener hasta {max} MB y este tiene {need} MB.",
                  "en": "For the seal, the PDF can be up to {max} MB and this one is {need} MB."},
    "seal_limit": {"es": "Se ha alcanzado el número de sellos de la plataforma de hoy: vuelve a probar mañana.",
                   "en": "Today's number of platform seals has been reached: try again tomorrow."},
    # solicitar-firmas (F4-C2, D-202): «request_*» del propietario y «sign_*» del firmante.
    "request_stage": {"es": "Esa fase la crea la propia solicitud de firmas, no la página.", "en": "That step is created by the signature request itself, not by the page."},
    "request_account": {"es": "Pedir firmas necesita una cuenta: inicia sesión o regístrate gratis.", "en": "Requesting signatures needs an account: sign in or sign up for free."},
    "request_email": {"es": "Hace falta un correo verificado para pedir firmas.", "en": "You need a verified email address to request signatures."},
    "request_no_signers": {"es": "Añade al menos un firmante.", "en": "Add at least one signer."},
    "request_signers": {"es": "Con tu plan puedes pedir la firma a {max} personas como mucho.", "en": "With your plan you can ask up to {max} people to sign."},
    "request_duplicate_email": {"es": "Cada firmante necesita un correo distinto.", "en": "Each signer needs a different email address."},
    "request_encrypted": {"es": "El PDF está protegido con contraseña: quítasela antes con «Desbloquear PDF».",
                          "en": "The PDF is password-protected: remove the password first with “Unlock PDF”."},
    "request_field_repeated": {"es": "Cada firmante necesita su propio campo de firma.", "en": "Each signer needs their own signature field."},
    "request_field_taken": {"es": "El PDF ya tiene un campo llamado «{need}»: elígelo para un firmante o cámbiale el nombre.",
                            "en": "The PDF already has a field called “{need}”: choose it for a signer or rename it."},
    "request_signed_needs_fields": {"es": "El PDF ya está firmado: solo se pueden usar sus campos de firma vacíos, porque una página nueva invalidaría las firmas.",
                                    "en": "The PDF is already signed: only its empty signature fields can be used, because a new page would invalidate the signatures."},
    "request_job": {"es": "El documento preparado ya no está disponible: vuelve a prepararlo.", "en": "The prepared document is no longer available: prepare it again."},
    "request_mismatch": {"es": "Los firmantes no coinciden con los del documento preparado: vuelve a prepararlo.",
                         "en": "The signers do not match the prepared document: prepare it again."},
    "request_limit": {"es": "Has llegado al número de solicitudes de firma de hoy ({max}): vuelve mañana.",
                      "en": "You have reached today's number of signature requests ({max}): come back tomorrow."},
    "request_open": {"es": "Tienes {max} solicitudes de firma abiertas, el máximo de tu plan: espera a que terminen o cancela alguna.",
                     "en": "You have {max} open signature requests, your plan's maximum: wait for them to finish or cancel one."},
    "request_recipient": {"es": "Uno de los destinatarios ya ha recibido hoy demasiadas solicitudes de firma: prueba mañana.",
                          "en": "One of the recipients has already received too many signature requests today: try tomorrow."},
    "request_finalizing": {"es": "Ya han firmado todos y se está sellando el documento: podrás borrarla cuando termine.",
                           "en": "Everyone has signed and the document is being sealed: you can delete it when it finishes."},
    "request_closed": {"es": "Esta solicitud ya está cerrada.", "en": "This request is already closed."},
    "request_image": {"es": "La imagen de la firma no es válida: dibújala o escríbela otra vez.", "en": "The signature image is not valid: draw or type it again."},
    "request_inputs": {"es": "Faltan el documento o la imagen de la firma.", "en": "The document or the signature image is missing."},
    "sign_link": {"es": "El enlace no es válido o se ha sustituido por uno más reciente: usa el del último correo que te hayamos enviado.",
                  "en": "The link is not valid or has been replaced by a newer one: use the one in the latest email we sent you."},
    "sign_closed": {"es": "Esta solicitud de firma ya está cerrada.", "en": "This signature request is already closed."},
    "sign_not_now": {"es": "Ahora no puedes firmar: ya lo has hecho o todavía no es tu turno.", "en": "You cannot sign right now: you already did or it is not your turn yet."},
    "sign_code_expired": {"es": "El código ha caducado o no se ha pedido: pide uno nuevo.", "en": "The code has expired or was not requested: ask for a new one."},
    "sign_code_invalid": {"es": "El código no es correcto.", "en": "The code is not correct."},
    "sign_code_locked": {"es": "Demasiados intentos con este código: pide uno nuevo.", "en": "Too many attempts with this code: ask for a new one."},
    "sign_code_rate": {"es": "Has pedido demasiados códigos: espera un rato y vuelve a probar.", "en": "You have asked for too many codes: wait a while and try again."},
    # crear-factura-electronica (F4-E2, D-205): lo que pide cada formato y el veredicto del validador.
    "einvoice_invalid": {"es": "El validador rechaza la factura generada ({need}); no se entrega. Revisa los datos y vuelve a probar.",
                         "en": "The validator rejects the generated invoice ({need}); it is not delivered. Check the details and try again."},
    "einvoice_lines": {"es": "Añade al menos un concepto, cada uno con su descripción.", "en": "Add at least one item, each with its description."},
    "einvoice_pdfa_fonts": {"es": "El PDF tiene fuentes sin incrustar y no se puede pasar a PDF/A sin Ghostscript, que no usamos: expórtalo de nuevo desde tu programa con las fuentes incrustadas.",
                            "en": "The PDF has fonts that are not embedded and cannot be made PDF/A without Ghostscript, which we do not use: export it again from your program with embedded fonts."},
    "einvoice_signed_pdf": {"es": "El PDF está firmado digitalmente y convertirlo a PDF/A invalidaría la firma: usa la versión sin firmar.",
                            "en": "The PDF is digitally signed and converting it to PDF/A would invalidate the signature: use the unsigned version."},
    "einvoice_pdf_password": {"es": "El PDF está protegido con contraseña: quítasela antes con «Desbloquear PDF».",
                              "en": "The PDF is password-protected: remove the password first with “Unlock PDF”."},
    # No cabe en la memoria del worker (D-425): es cosa del archivo, no del plan ni de que haya mucha gente.
    "memory": {"es": "Este archivo necesita más memoria de la que hay para una tarea: prueba con uno más pequeño o divídelo en partes.",
               "en": "This file needs more memory than a task can use: try a smaller one or split it into parts."},
    "pandoc_memory": {"es": "El documento es demasiado grande o complejo para convertirlo: divídelo en partes más pequeñas.",
                      "en": "The document is too large or complex to convert: split it into smaller parts."},
    "zip_no_document": {"es": "El ZIP no contiene ningún documento de ese tipo.", "en": "The ZIP does not contain any document of that type."},
    "data_too_deep": {"es": "Los datos están anidados a demasiada profundidad (más de 200 niveles).", "en": "The data is nested too deeply (more than 200 levels)."},
    "data_too_big": {"es": "Los datos tienen demasiados valores (más de 5 millones, contando los alias de YAML expandidos).",
                     "en": "The data has too many values (more than 5 million, counting expanded YAML aliases)."},
    "data_output_too_big": {"es": "El resultado pasaría de 200 MB: divide los datos en archivos más pequeños.",
                            "en": "The result would exceed 200 MB: split the data into smaller files."},
    "data_cycle": {"es": "Los datos se contienen a sí mismos (un alias de YAML que apunta a su propio nodo) y no se pueden pasar a JSON.",
                   "en": "The data contains itself (a YAML alias pointing to its own node) and cannot be turned into JSON."},
    "xml_entities": {"es": "El XML declara entidades o carga un DTD externo, que no se admiten por seguridad.",
                     "en": "The XML declares entities or loads an external DTD, which are not allowed for security reasons."},
    "csv_wrong_encoding": {"es": "El archivo no está en la codificación elegida: prueba con «Detectar».",
                           "en": "The file is not in the chosen encoding: try “Detect”."},
    "djvu_indirect": {"es": "Este DjVu está repartido en varios archivos y aquí solo hay uno. Ábrelo desde su carpeta con un visor de DjVu, "
                            "como DjView, guárdalo como un solo documento y sube ese archivo.",
                      "en": "This DjVu is split into several files and only one of them is here. Open it from its folder with a DjVu viewer, "
                            "such as DjView, save it as a single document and upload that file."},
    "font_variable": {"es": "Es una fuente variable: se puede pasar a WOFF2 y desde él, pero no entre TTF y OTF.",
                      "en": "It is a variable font: it can be converted to and from WOFF2, but not between TTF and OTF."},
    "iwork_locked": {"es": "El documento tiene contraseña y solo se puede abrir en Pages, Keynote o Numbers. Quítasela allí, o expórtalo a PDF, y vuelve a intentarlo.",
                     "en": "The document has a password and can only be opened in Pages, Keynote or Numbers. Remove it there, or export it to PDF, and try again."},
    "iwork_unreadable": {"es": "LibreOffice no sabe leer este documento de Apple. Ábrelo en Pages, Keynote o Numbers (también en icloud.com, gratis) y expórtalo a PDF desde ahí.",
                         "en": "LibreOffice cannot read this Apple document. Open it in Pages, Keynote or Numbers (also on icloud.com, for free) and export it to PDF from there."},
    "nothing_drawn": {"es": "LibreOffice ha abierto el archivo, pero no ha encontrado nada que dibujar: puede estar vacío o guardado en una versión que no sabe leer. Si tienes el programa original, expórtalo a PDF desde él.",
                      "en": "LibreOffice opened the file but found nothing to draw: it may be empty or saved in a version it cannot read. If you have the original program, export it to PDF from there."},
    "cms_not_signed": {"es": "El archivo no es una firma CAdES ni PKCS#7 (no contiene datos firmados).",
                       "en": "The file is not a CAdES or PKCS#7 signature (it holds no signed data)."},
    "cms_encrypted": {"es": "El archivo está cifrado, no solo firmado: únicamente puede abrirlo la persona a la que iba dirigido, con su certificado.",
                      "en": "The file is encrypted, not just signed: only the person it was addressed to can open it, with their certificate."},
    "cms_only_certificates": {"es": "El archivo solo lleva certificados: no hay ningún documento firmado dentro.",
                              "en": "The file only holds certificates: there is no signed document inside."},
    "cms_detached": {"es": "Es una firma separada: el documento no va dentro. Para comprobarla, sube la firma y el documento a «Verificar firma».",
                     "en": "It is a detached signature: the document is not inside. To check it, upload the signature and the document to “Verify signature”."},
    "cms_detached_needs_original": {"es": "Es una firma separada: sube también el documento que se firmó.",
                                    "en": "It is a detached signature: upload the signed document too."},
    "cms_nesting": {"es": "La firma está anidada más de 5 veces.", "en": "The signature is nested more than 5 times."},
    "xades_no_signature": {"es": "El XML no tiene ninguna firma XAdES ni XMLDSig.", "en": "The XML has no XAdES or XMLDSig signature."},
    "xades_detached": {"es": "La firma apunta a un documento que no va dentro: súbelo junto a la firma en «Verificar firma».",
                       "en": "The signature points to a document that is not inside: upload it with the signature to “Verify signature”."},
    "verify_two_files": {"es": "Con dos archivos, uno debe ser la firma (.csig, .p7m, .p7s o .xsig) y el otro, el documento firmado.",
                         "en": "With two files, one must be the signature (.csig, .p7m, .p7s or .xsig) and the other the signed document."},
    "geo_too_many_points": {"es": "El mapa tiene más de 1 millón de puntos.", "en": "The map has more than 1 million points."},
    "sport_too_many_points": {"es": "La actividad tiene más de 2 millones de puntos.", "en": "The activity has more than 2 million points."},
    "geo_file_too_big": {"es": "El archivo pasa de {max} MB, el máximo para esta herramienta.", "en": "The file is over {max} MB, the maximum for this tool."},
    "geo_empty": {"es": "El archivo no tiene ningún punto, línea ni polígono válido.", "en": "The file has no valid point, line or polygon."},
    "geo_no_columns": {"es": "No se encuentran las columnas de latitud y longitud: indícalas en las opciones avanzadas.",
                       "en": "The latitude and longitude columns were not found: set them in the advanced options."},
    "geo_metres": {"es": "Las coordenadas están en metros (UTM u otra proyección) y no en grados de latitud y longitud: pásalas antes a WGS84 o, si es una capa, súbela como Shapefile con su .prj.",
                   "en": "The coordinates are in metres (UTM or another projection), not degrees of latitude and longitude: convert them to WGS84 first or, if it is a layer, upload it as a Shapefile with its .prj."},
    "kml_network_link": {"es": "El archivo solo trae un enlace al mapa, no sus puntos ni sus líneas: en Google My Maps, exporta el mapa otra vez sin la opción de mantener los datos actualizados (el enlace de red).",
                         "en": "The file only holds a link to the map, not its points or lines: in Google My Maps, export the map again without the option that keeps the data up to date (the network link)."},
    "shp_not_shapefile": {"es": "El ZIP trae un archivo con extensión de Shapefile que no lo es.", "en": "The ZIP holds a file with a Shapefile extension that is not one."},
    "kmz_no_kml": {"es": "El KMZ no contiene ningún archivo KML.", "en": "The KMZ does not contain any KML file."},
    "shp_incomplete": {"es": "El ZIP no tiene un Shapefile completo: hacen falta al menos el .shp, el .shx y el .dbf.",
                       "en": "The ZIP has no complete Shapefile: at least the .shp, .shx and .dbf are needed."},
    "xades_duplicate_ids": {"es": "El XML repite un identificador (Id): no se puede saber qué parte es la firmada, así que no se extrae.",
                            "en": "The XML repeats an identifier (Id): it is impossible to tell which part is the signed one, so nothing is extracted."},
    "xades_ambiguous": {"es": "Las firmas válidas del XML apuntan a documentos distintos: no se puede saber cuál extraer.",
                        "en": "The valid signatures in the XML point to different documents: it is impossible to tell which one to extract."},
    "xades_detached_needs_original": {"es": "La firma apunta a un documento que va aparte: súbelo junto a la firma.",
                                      "en": "The signature points to a separate document: upload it together with the signature."},
    "verify_attached_mismatch": {"es": "La firma ya lleva el documento dentro y el segundo archivo no es ese documento (o no se usa): sube solo la firma.",
                                 "en": "The signature already contains the document and the second file is not that document (or is not used): upload only the signature."},
    "verify_no_signature": {"es": "Sube una firma (.csig, .p7m, .p7s, .xsig o un XML o PDF firmado) y, si va separada, el documento.",
                            "en": "Upload a signature (.csig, .p7m, .p7s, .xsig or a signed XML or PDF) and, if it is detached, the document."},
    "escribir_entradas": {"es": "Hace falta un documento (HTML del editor) y, como mucho, un PDF de membrete.", "en": "One document (the editor's HTML) and at most one letterhead PDF are needed."},
    "libro_drm": {"es": "El libro tiene DRM (protección contra copia) y no se puede convertir.", "en": "The book has DRM (copy protection) and cannot be converted."},
    "audio_too_short": {"es": "El audio dura menos de medio segundo: es demasiado corto para medir su volumen.",
                        "en": "The audio is shorter than half a second: too short to measure its loudness."},
    "audio_silence": {"es": "El audio es silencio: no hay volumen que normalizar.", "en": "The audio is silent: there is no volume to normalise."},
    "pdf_signed": {"es": "El PDF está firmado digitalmente y cambiarlo anularía la firma: usa una copia sin firmar (por ejemplo, imprimiéndolo a PDF).",
                   "en": "The PDF is digitally signed and changing it would break the signature: use an unsigned copy (for example, by printing it to PDF)."},
    "video_plan": {"es": "Los vídeos necesitan el pase de 24 horas.", "en": "Videos need the 24-hour pass."},
    "video_hevc": {"es": "Este vídeo es HEVC (por ejemplo, de un iPhone) y aquí solo se puede copiar sin recodificar: prueba a convertirlo a MP4.", "en": "This video is HEVC (from an iPhone, for example) and can only be copied without re-encoding here: try converting it to MP4."},
    "video_sin_imagen": {"es": "El archivo no tiene pista de vídeo.", "en": "The file has no video track."},
    "video_cut_range": {"es": "El inicio tiene que quedar dentro del vídeo y antes del final.", "en": "The start must be inside the video and before the end."},
    "video_rotate_nothing": {"es": "Elige un giro o un volteo.", "en": "Choose a rotation or a flip."},
    "gltf_external": {"es": "Este glTF usa archivos aparte (.bin o imágenes) que no se han subido: súbelo como GLB o con los datos incrustados.", "en": "This glTF uses separate files (.bin or images) that were not uploaded: upload it as GLB or with embedded data."},
    "gltf_compressed": {"es": "Este modelo está comprimido con Draco o meshopt y aquí no se puede abrir así: pásalo antes por Comprimir GLB con la compresión en «Ninguna» y vuelve a subirlo.", "en": "This model is compressed with Draco or meshopt and cannot be opened like that here: run it through Compress GLB with compression set to “None” first and upload it again."},
    "scad_variable": {"es": "Cada variable va en su línea como nombre = valor, con un número, true o false, un texto entre comillas o un vector de números.", "en": "Each variable goes on its own line as name = value, with a number, true or false, quoted text or a vector of numbers."},
    "scad_main": {"es": "El ZIP necesita un único .scad en la raíz o uno que se llame como el ZIP.", "en": "The ZIP needs a single .scad at its root or one named like the ZIP."},
    "scad_empty": {"es": "El modelo de OpenSCAD no genera ninguna pieza 3D.", "en": "The OpenSCAD model does not generate any 3D part."},
    "scad_missing": {"es": "Al modelo de OpenSCAD le falta una biblioteca o un archivo que incluye o importa: súbelos juntos en un ZIP, con las mismas carpetas.", "en": "The OpenSCAD model is missing a library or a file it includes or imports: upload them together in a ZIP, with the same folders."},
    "scad_error": {"es": "OpenSCAD no ha podido generar el modelo: revisa que se abre en OpenSCAD sin errores.", "en": "OpenSCAD could not generate the model: check that it opens in OpenSCAD without errors."},
    "plan_empty": {"es": "El plano no tiene nada que se pueda dibujar: está vacío, o solo lleva sólidos 3D o archivos enlazados.",
                   "en": "The drawing has nothing that can be drawn: it is empty, or it only holds 3D solids or linked files."},
    "plan_no_layouts": {"es": "El plano no tiene ninguna presentación con contenido: elige que se dibuje el modelo.",
                        "en": "The drawing has no layout with content: choose to draw the model."},
    "plan_scale": {"es": "A esa escala ({need}) el dibujo no cabe en un {max}: elige un papel más grande u otra escala.",
                   "en": "At that scale ({need}) the drawing does not fit on {max} paper: choose a larger paper or another scale."},
    "dwg_version": {"es": "Este DWG no es de una versión que LibreDWG lea (R13 a 2018).", "en": "This DWG is not a version LibreDWG reads (R13 to 2018)."},
    "dwg_unreadable": {"es": "LibreDWG no ha podido leer este DWG.", "en": "LibreDWG could not read this DWG."},
    "bgcode_magic": {"es": "El archivo no es un G-code binario de Prusa (bgcode).", "en": "The file is not a Prusa binary G-code (bgcode)."},
    "bgcode_version": {"es": "Esta versión de bgcode no se puede leer.", "en": "This bgcode version cannot be read."},
    "bgcode_crc": {"es": "El bgcode está dañado: un bloque no pasa su comprobación CRC32.", "en": "The bgcode is damaged: a block fails its CRC32 check."},
    "bgcode_truncated": {"es": "El bgcode está cortado.", "en": "The bgcode is truncated."},
    "gcode_empty": {"es": "El archivo no tiene órdenes de G-code.", "en": "The file has no G-code commands."},
    "gcode_no_moves": {"es": "El G-code no tiene movimientos de extrusión que dibujar.", "en": "The G-code has no extrusion moves to draw."},
    "gcode_layer": {"es": "El G-code no tiene tantas capas.", "en": "The G-code does not have that many layers."},
    "gcode_no_thumbnails": {"es": "El archivo no tiene miniaturas incrustadas: actívalas en el laminador.", "en": "The file has no embedded thumbnails: enable them in the slicer."},
    "gcode3mf_no_gcode": {"es": "El 3MF no tiene G-code laminado: guárdalo desde Bambu Studio u OrcaSlicer como .gcode.3mf.", "en": "The 3MF has no sliced G-code: save it from Bambu Studio or OrcaSlicer as .gcode.3mf."},
    "gcode3mf_plate": {"es": "El archivo no tiene esa placa.", "en": "The file does not have that plate."},
    "bgcode_thumbnails": {"es": "El bgcode lleva demasiadas miniaturas o una enorme: no parece un archivo de un laminador.", "en": "The bgcode has too many thumbnails or a huge one: it does not look like a slicer file."},
    "bgcode_metadata": {"es": "El bgcode lleva demasiados metadatos: no parece un archivo de un laminador.", "en": "The bgcode carries too much metadata: it does not look like a slicer file."},
    "gcode3mf_member": {"es": "Un G-code del .gcode.3mf pasa de 1 GB: es demasiado grande.", "en": "A G-code inside the .gcode.3mf is over 1 GB: it is too large."},
    "gcode_too_big_bgcode": {"es": "Para pasarlo a bgcode, el G-code puede tener como mucho 400 MB.", "en": "To convert it to bgcode, the G-code can be at most 400 MB."},
    "litho_thickness": {"es": "El grosor mínimo tiene que ser menor que el máximo.", "en": "The minimum thickness must be smaller than the maximum."},
    "subs_cue_tags": {"es": "Un subtítulo tiene demasiado texto o demasiadas etiquetas de estilo: no parece un archivo de subtítulos normal.", "en": "A subtitle has too much text or too many style tags: it does not look like a normal subtitle file."},
    "usd_external": {"es": "El USD usa capas o referencias de otros archivos que no se han subido: sube un USDZ, que lo lleva todo dentro.", "en": "The USD uses layers or references from other files that were not uploaded: upload a USDZ, which carries everything inside."},
    "engine_output": {"es": "El motor no ha devuelto un archivo válido: vuelve a intentarlo y, si se repite, avísanos con «Informar de un problema».",
                      "en": "The engine did not return a valid file: try again and, if it happens again, tell us with “Report a problem”."},
    "gen_no_shapes": {"es": "No hay ninguna forma rellena que extruir (los trazos sin relleno y los contornos abiertos no cuentan).", "en": "There is no filled shape to extrude (unfilled strokes and open outlines do not count)."},
    "gen_too_complex": {"es": "El dibujo tiene demasiados contornos o puntos para extruirlo.", "en": "The drawing has too many outlines or points to extrude."},
    "gen_no_text": {"es": "Escribe el texto que quieres en 3D.", "en": "Type the text you want in 3D."},
    "gen_font": {"es": "La letra elegida no está instalada en el servidor: elige otra.", "en": "The chosen font is not installed on the server: choose another one."},
    "mesh_cut_empty": {"es": "El plano no corta el modelo por ahí: la parte pedida quedaría vacía.", "en": "The plane does not cut the model there: the requested part would be empty."},
    "mesh_not_closed": {"es": "Para fusionar en un sólido, todos los modelos tienen que ser cerrados: repáralos antes.", "en": "To fuse into one solid, every model must be closed: repair them first."},
    "mesh_flat": {"es": "El modelo no tiene medida en ese eje.", "en": "The model has no size along that axis."},
    "mesh_join_one": {"es": "Sube al menos dos modelos para unirlos.", "en": "Upload at least two models to join them."},
    "mesh_pieces": {"es": "El modelo tiene más de 500 piezas sueltas.", "en": "The model has more than 500 loose parts."},
    "cad_triangles": {"es": "Con esta calidad el modelo pasa de los triángulos de tu plan: prueba con una calidad más baja.", "en": "With this quality the model exceeds your plan's triangles: try a lower quality."},
    "step_triangles": {"es": "Para pasar una malla a STEP, como mucho 50 000 triángulos: redúcela antes con «Reducir polígonos».", "en": "To turn a mesh into STEP, at most 50,000 triangles: reduce it first with “Reduce polygons”."},
    "mesh_memory": {"es": "El modelo necesita más memoria de la que hay para una conversión: redúcelo o divídelo en piezas.", "en": "The model needs more memory than a conversion has: reduce it or split it into parts."},
    "mesh_triangles": {"es": "El modelo tiene más triángulos de los que admite tu plan.", "en": "The model has more triangles than your plan allows."},
    "midi_unsupported": {"es": "Este MIDI guarda varias piezas sueltas en un solo archivo (formato 2) o usa eventos que no entendemos. Guárdalo como MIDI de formato 1 desde tu programa.", "en": "This MIDI holds several separate pieces in a single file (format 2) or uses events we cannot read. Save it as a format 1 MIDI from your program."},
    "midi_no_notes": {"es": "Este MIDI no tiene ninguna nota que suene: solo lleva ajustes o datos de un teclado. Comprueba que has exportado las pistas con música.", "en": "This MIDI has no notes that sound: it only holds settings or keyboard data. Check that you exported the tracks with music."},
    "udf_no_content": {"es": "El archivo no es un documento UDF de UYAP (falta content.xml).", "en": "The file is not a UYAP UDF document (content.xml is missing)."},
    "musicxml_not_score": {"es": "El archivo no es una partitura MusicXML.", "en": "The file is not a MusicXML score."},
    "musicxml_empty": {"es": "La partitura no tiene ningún compás. Ábrela en tu programa y expórtala otra vez.", "en": "The score has no bars. Open it in your program and export it again."},
    "latex_no_main": {"es": "El ZIP no tiene ningún .tex con \\documentclass.", "en": "The ZIP has no .tex file with \\documentclass."},
    "drawio_empty": {"es": "El archivo no tiene ningún diagrama de draw.io.", "en": "The file has no draw.io diagram."},
    "mail_empty": {"es": "El buzón no tiene ningún mensaje.", "en": "The mailbox has no messages."},
    "mail_too_many": {"es": "El buzón tiene más de 20 000 mensajes: divídelo antes.", "en": "The mailbox has more than 20,000 messages: split it first."},
    "image_page_size": {"es": "Con esa resolución la página del PDF saldría demasiado pequeña o demasiado grande: cambia los ppp.",
                        "en": "At that resolution the PDF page would be too small or too large: change the dpi."},
    "agenda_empty": {"es": "El archivo no tiene ningún contacto o evento.", "en": "The file has no contacts or events."},
    "agenda_too_many": {"es": "El archivo tiene más de 100 000 contactos o eventos.", "en": "The file has more than 100,000 contacts or events."},
    "ics_no_columns": {"es": "El CSV necesita al menos una columna de título (Asunto, Título o Subject) y otra de fecha de inicio.",
                       "en": "The CSV needs at least a title column (Subject, Title or Summary) and a start date column."},
    "archive_format": {"es": "No es un comprimido del tipo que admite esta herramienta (o es un .gz suelto, no un .tar.gz).",
                       "en": "It is not an archive of the kind this tool accepts (or it is a plain .gz, not a .tar.gz)."},
    "archive_empty": {"es": "El archivo comprimido está vacío o dañado.", "en": "The archive is empty or damaged."},
    "archive_password": {"es": "El archivo comprimido está protegido: escribe su contraseña.", "en": "The archive is protected: enter its password."},
    "archive_password_or_cipher": {"es": "La contraseña no es correcta o el cifrado de este ZIP no se admite.",
                                   "en": "The password is wrong or this ZIP's encryption is not supported."},
    "archive_encrypted_unsupported": {"es": "Los RAR y 7z cifrados no se pueden abrir aquí: descomprímelo en tu equipo con su contraseña.",
                                      "en": "Encrypted RAR and 7z archives cannot be opened here: extract it on your computer with its password."},
    "pdf_not_invoice": {"es": "El PDF no parece una factura.", "en": "The PDF does not look like an invoice."},
    "einvoice_quantity": {"es": "Ningún concepto puede tener cantidad 0.", "en": "No item can have quantity 0."},
    "einvoice_names": {"es": "Faltan el nombre del emisor o el del cliente.", "en": "The seller's or the buyer's name is missing."},
    "einvoice_country": {"es": "«{need}» no es un código de país admitido (ISO 3166-1, como ES o FR; Grecia es GR).",
                         "en": "“{need}” is not a supported country code (ISO 3166-1, such as ES or FR; Greece is GR)."},
    "einvoice_exchange_rate": {"es": "Con otra moneda hace falta el tipo de cambio a euros: la cuota de IVA va también en euros.",
                               "en": "With another currency the exchange rate to euros is required: the VAT amount is also given in euros."},
    "einvoice_iban": {"es": "Con pago por transferencia hace falta el IBAN donde se cobra.", "en": "Payment by credit transfer needs the IBAN to be paid into."},
    "einvoice_payment": {"es": "XRechnung pide la forma de pago.", "en": "XRechnung needs the payment means."},
    "einvoice_payment_unsupported": {"es": "Esa forma de pago (adeudo o, en XRechnung, tarjeta) pide datos que este formulario no tiene: elige transferencia o efectivo.",
                                     "en": "That payment means (direct debit or, in XRechnung, card) needs data this form does not have: choose credit transfer or cash."},
    "einvoice_buyer_vat": {"es": "Con inversión del sujeto pasivo o entrega intracomunitaria hace falta el NIF-IVA del cliente.",
                           "en": "Reverse charge or an intra-Community supply needs the buyer's VAT ID."},
    "einvoice_delivery_date": {"es": "Una entrega intracomunitaria necesita la fecha de la operación.", "en": "An intra-Community supply needs the date of supply."},
    "einvoice_mixed_o": {"es": "Una factura de operaciones no sujetas no puede llevar conceptos con IVA.", "en": "An invoice for supplies not subject to VAT cannot have items with VAT."},
    "einvoice_facturae_field": {"es": "Facturae no admite el valor de «{need}» (falta o es demasiado largo para su esquema): corrígelo; no lo recortamos.",
                                "en": "Facturae does not accept the value of “{need}” (missing or too long for its schema): fix it; we do not cut it."},
    "einvoice_dir3": {"es": "Para FACe hacen falta los tres códigos DIR3: oficina contable, órgano gestor y unidad tramitadora.",
                      "en": "FACe needs all three DIR3 codes: accounting office, managing body and processing unit."},
    "einvoice_number": {"es": "Falta el número de factura.", "en": "The invoice number is missing."},
    "einvoice_surcharge": {"es": "El recargo de equivalencia solo existe en Facturae: elige Facturae o quítalo.",
                           "en": "The equivalence surcharge only exists in Facturae: choose Facturae or remove it."},
    "einvoice_irpf": {"es": "La retención de IRPF solo existe en Facturae: elige Facturae o quítala.",
                      "en": "Income tax withholding only exists in Facturae: choose Facturae or remove it."},
    "einvoice_buyer_reference": {"es": "Este formato pide la referencia del comprador (en XRechnung, el Leitweg-ID) o, en Peppol, la del pedido.",
                                 "en": "This format needs the buyer reference (in XRechnung, the Leitweg-ID) or, in Peppol, the order reference."},
    "einvoice_seller_contact": {"es": "XRechnung pide la persona de contacto, el teléfono y el correo del emisor.",
                                "en": "XRechnung needs the seller's contact person, phone and email."},
    "einvoice_address": {"es": "XRechnung pide el código postal y la población del emisor y del cliente.",
                         "en": "XRechnung needs the seller's and buyer's postcode and city."},
    "einvoice_endpoint": {"es": "Este formato pide la dirección electrónica (Peppol) del emisor y del cliente.",
                          "en": "This format needs the seller's and buyer's electronic (Peppol) address."},
    "einvoice_endpoint_scheme": {"es": "Peppol no admite el correo («EM») como dirección electrónica: usa un esquema EAS, como 9920 para un NIF español.",
                                 "en": "Peppol does not accept email (“EM”) as an electronic address: use an EAS scheme, such as 9920 for a Spanish NIF."},
    "einvoice_exemption": {"es": "Con IVA del 0 % hace falta la causa de la exención.", "en": "With 0% VAT the exemption reason is required."},
    "einvoice_facturae_nif": {"es": "Facturae pide el NIF del emisor y del cliente.", "en": "Facturae needs the seller's and buyer's tax ID."},
    "einvoice_facturae_currency": {"es": "Esta versión genera Facturae solo en euros.", "en": "This version only generates Facturae in euros."},
    "einvoice_seller_vat": {"es": "Falta el NIF del emisor.", "en": "The seller's tax ID is missing."},
    # verificar-firmas-pdf (D-186): «sig_count:60>50» son las firmas y sellos del documento y el máximo.
    "sig_count": {"es": "El documento tiene {need} firmas y sellos de tiempo; se pueden verificar {max} como máximo.",
                  "en": "The document has {need} signatures and time stamps; at most {max} can be verified."},
    # PDF/A y PDF/UA desde Office o HTML (D-182): el rango lo aplica el motor, en el orden del documento.
    "range_order": {"es": "Con PDF/A o PDF/UA las páginas salen en el orden del documento: escribe el rango de menor a mayor "
                          "y, si necesitas otro orden, usa después «Ordenar páginas de un PDF».",
                    "en": "With PDF/A or PDF/UA the pages come out in document order: write the range from lowest to highest "
                          "and, if you need another order, use “Organize PDF pages” afterwards."},
    "range_slides": {"es": "Con PDF/A o PDF/UA, el rango de páginas no se puede combinar con las páginas de notas ni con las "
                           "diapositivas ocultas: convierte todas las páginas o quita esas opciones.",
                     "en": "With PDF/A or PDF/UA, a page range cannot be combined with notes pages or hidden slides: convert "
                           "all pages or turn those options off."},
    "ai_scanned": {"es": "Las páginas {pages} son imágenes sin texto: activa «Leer las páginas escaneadas» o pasa antes «OCR de PDF».",
                   "en": "Pages {pages} are images without text: turn on “Read scanned pages” or run “OCR PDF” first."},
    # Rangos y límites que antes caían en el texto genérico (D-336): el detalle dice qué pasa y qué hacer.
    "range_invalid": {"es": "«{pages}» no es un rango de páginas válido: escríbelo como 1-3, 5, 8-.",
                      "en": "“{pages}” is not a valid page range: write it like 1-3, 5, 8-."},
    "range_empty": {"es": "El rango no incluye ninguna página del documento, que tiene {pages}.",
                    "en": "The range does not include any page of the document, which has {pages}."},
    "paginas": {"es": "El rango de páginas no es válido: escríbelo como 1-3, 5, 8-.",
                "en": "The page range is not valid: write it like 1-3, 5, 8-."},
    "pagina": {"es": "La página «{pages}» no está en el documento: escribe «primera», «última» o un número de página que exista.",
               "en": "Page “{pages}” is not in the document: write “first”, “last” or a page number that exists."},
    "pdf_pages": {"es": "El documento tiene {need} páginas y aquí se admiten {max} como mucho.",
                  "en": "The document has {need} pages and at most {max} are allowed here."},
    # El tope es de la herramienta, no del plan.
    "tool_pages": {"es": "El documento tiene {need} páginas y esta herramienta admite {max} como mucho.",
                   "en": "The document has {need} pages and this tool takes {max} at most."},
    "dpi_plan": {"es": "Más de 300 ppp solo con el pase de 24 horas.", "en": "More than 300 dpi only with the 24-hour pass."},
    "slides": {"es": "Has elegido {need} diapositivas y se admiten {max} como mucho: elige menos.",
               "en": "You chose {need} slides and at most {max} are allowed: choose fewer."},
    "slides_none": {"es": "El rango no incluye ninguna diapositiva.", "en": "The range does not include any slide."},
    "slides_video": {"es": "El vídeo duraría {need} segundos y en esta tarea quedan {max} segundos de los que permite tu plan: elige menos diapositivas o menos segundos por diapositiva.",
                     "en": "The video would last {need} seconds and this task has {max} seconds left of what your plan allows: choose fewer slides or fewer seconds per slide."},
    "audio_length": {"es": "El audio dura {need} minutos y tu plan permite {max} por tarea.",
                     "en": "The audio lasts {need} minutes and your plan allows {max} per task."},
    "video_minutes": {"es": "Los vídeos de esta tarea duran {need} minutos y tu plan permite {max}: sube menos vídeos o más cortos.",
                      "en": "The videos in this task last {need} minutes and your plan allows {max}: upload fewer or shorter videos."},
    "video_too_long": {"es": "Este vídeo tardaría demasiado en procesarse con estas opciones: prueba con una resolución menor o con menos vídeos a la vez.",
                       "en": "This video would take too long to process with these options: try a lower resolution or fewer videos at once."},
    "file_mb": {"es": "El archivo pasa de {max} MB, el máximo para esta herramienta.", "en": "The file is over {max} MB, the maximum for this tool."},
    "upload_mb": {"es": "El archivo pesa {need} MB y tu plan admite {max} MB por archivo.",
                  "en": "The file is {need} MB and your plan allows {max} MB per file."},
    "task_mb": {"es": "Los archivos suman {need} MB y tu plan permite {max} MB por tarea: sube menos a la vez.",
                "en": "The files add up to {need} MB and your plan allows {max} MB per task: upload fewer at once."},
    "mesh_triangles_count": {"es": "El modelo tiene {need} triángulos y se admiten {max} como mucho.",
                             "en": "The model has {need} triangles and at most {max} are allowed."},
    "excel_rows": {"es": "El resultado tendría {need} filas y una hoja de Excel admite {max}.",
                   "en": "The result would have {need} rows and an Excel sheet allows {max}."},
    "excel_cols": {"es": "El resultado tendría {need} columnas y una hoja de Excel admite {max}.",
                   "en": "The result would have {need} columns and an Excel sheet allows {max}."},
    "subs_events": {"es": "El archivo tiene {need} subtítulos y se admiten {max} como mucho.",
                    "en": "The file has {need} subtitles and at most {max} are allowed."},
    "subs_cue": {"es": "Un subtítulo tiene {need} caracteres y se admiten {max} como mucho: no parece un archivo de subtítulos normal.",
                 "en": "A subtitle has {need} characters and at most {max} are allowed: it does not look like a normal subtitle file."},
    "zip_entries": {"es": "El ZIP tiene {need} archivos dentro y se admiten {max} como mucho.",
                    "en": "The ZIP holds {need} files and at most {max} are allowed."},
    # También DOCX, XLSX, PPTX, ODT y EPUB, que son ZIP por dentro (una bomba de compresión, D-351).
    "zip_too_big": {"es": "El archivo ocupa demasiado al descomprimirlo (los DOCX, XLSX, ODT y EPUB son ZIP por dentro).",
                    "en": "The file is too large once extracted (DOCX, XLSX, ODT and EPUB files are ZIP archives inside)."},
    "zip_total": {"es": "Lo que hay dentro del ZIP ocupa {need} MB y se admiten {max} MB: divídelo en varios.",
                  "en": "The ZIP contents take up {need} MB and {max} MB are allowed: split it into several."},
    "zip_member": {"es": "Una factura dentro del ZIP es demasiado grande.", "en": "An invoice inside the ZIP is too large."},
    "xml_size": {"es": "La factura pasa de 20 MB, el máximo para un XML.", "en": "The invoice is over 20 MB, the maximum for an XML."},
    "invoices": {"es": "Hay {need} facturas y se admiten {max} por tarea: divídelas en varias tareas.",
                 "en": "There are {need} invoices and {max} are allowed per task: split them into several tasks."},
    "xml_dtd": {"es": "El XML declara un DOCTYPE o entidades, que no se admiten por seguridad.",
                "en": "The XML declares a DOCTYPE or entities, which are not allowed for security reasons."},
    "xml_syntax": {"es": "El XML no está bien formado.", "en": "The XML is not well formed."},
    "cad_assembly": {"es": "El ensamblaje tiene demasiadas piezas o niveles (más de 10 000 piezas o 32 niveles).",
                     "en": "The assembly has too many parts or levels (more than 10,000 parts or 32 levels)."},
    "gcode_binary": {"es": "El archivo es binario y no un G-code de texto: si es un bgcode de Prusa, usa «bgcode a G-code».",
                     "en": "The file is binary, not a text G-code: if it is a Prusa bgcode, use “bgcode to G-code”."},
    "gcode_too_many_moves": {"es": "El G-code tiene demasiados movimientos para dibujarlo.", "en": "The G-code has too many moves to draw."},
    "vrml_proto": {"es": "El VRML usa PROTO, EXTERNPROTO o ROUTE, que no se admiten: expórtalo sin ellos.",
                   "en": "The VRML uses PROTO, EXTERNPROTO or ROUTE, which are not supported: export it without them."},
    "vrml_version": {"es": "Solo se admite VRML 2.0 (VRML97); este archivo es de otra versión.",
                     "en": "Only VRML 2.0 (VRML97) is supported; this file is another version."},
    "ocr_languages": {"es": "Elige como mucho {max} idiomas para el OCR.", "en": "Choose at most {max} languages for OCR."},
    "ocr_language_missing": {"es": "Estos idiomas no están disponibles para el OCR: {pages}.", "en": "These languages are not available for OCR: {pages}."},
    "rotate_90": {"es": "El giro tiene que ser de 90, 180 o 270 grados.", "en": "The rotation must be 90, 180 or 270 degrees."},
    "audio_cut_range": {"es": "El inicio tiene que quedar dentro del audio y antes del final.", "en": "The start must be inside the audio and before the end."},
    "split_empty": {"es": "El archivo no tiene ninguna fila que repartir.", "en": "The file has no rows to split."},
    "split_column_missing": {"es": "Escribe el título de la columna por la que quieres repartir las filas.",
                             "en": "Write the heading of the column you want to split the rows by."},
    "split_column": {"es": "No hay ninguna columna «{need}». Las de este archivo son: {max}.", "en": "There is no “{need}” column. The ones in this file are: {max}."},
    "split_parts": {"es": "Saldrían {need} archivos y se admiten {max}: pon más en cada uno o divídelo de otra forma.",
                    "en": "That would make {need} files and {max} are allowed: put more in each one or split it another way."},
    "split_one_sheet": {"es": "El libro solo tiene una hoja con datos: elige cómo repartir sus filas.",
                        "en": "The workbook has only one sheet with data: choose how to split its rows."},
    "split_big": {"es": "El archivo tiene demasiado texto, tablas o dibujos para dividirlo.", "en": "The file has too much text, tables or drawings to split it."},
    "split_heavy": {"es": "Los archivos ocuparían demasiado entre todos, porque el diseño va en cada uno: pon más diapositivas en cada archivo.",
                    "en": "The files would take up too much space, because the design goes in each one: put more slides in each file."},
    "split_one_slide": {"es": "La presentación solo tiene una diapositiva: no hay nada que dividir.", "en": "The presentation has only one slide: there is nothing to split."},
    "split_no_slides": {"es": "La presentación no tiene ninguna diapositiva.", "en": "The presentation has no slides."},
    "split_no_sections": {"es": "La presentación no está organizada en secciones: elige otra forma de dividirla.",
                          "en": "The presentation is not organised into sections: choose another way to split it."},
    "split_no_text": {"es": "El documento no tiene texto que dividir.", "en": "The document has no text to split."},
    "split_no_headings": {"es": "El documento no tiene títulos con estilo (Título 1, Título 2…): divídelo por páginas o por saltos de página.",
                          "en": "The document has no headings with a style (Heading 1, Heading 2…): split it by pages or by page breaks."},
    "split_few_headings": {"es": "Con esos títulos saldría un solo archivo: baja un nivel o divídelo por páginas.",
                           "en": "Those headings would make a single file: go down one level or split it by pages."},
    "split_no_breaks": {"es": "El documento no tiene saltos de página con texto a los dos lados: divídelo por páginas o por títulos.",
                        "en": "The document has no page breaks with text on both sides: split it by pages or by headings."},
    "split_one_section": {"es": "El documento solo tiene una sección: divídelo por páginas o por títulos.",
                          "en": "The document has only one section: split it by pages or by headings."},
    "split_one_page": {"es": "El documento solo tiene una página: no hay nada que dividir.", "en": "The document has only one page: there is nothing to split."},
    "split_ranges": {"es": "Escribe qué va en cada archivo, separado por comas: 1-5, 6-12, 13-.", "en": "Write what goes in each file, separated by commas: 1-5, 6-12, 13-."},
    "merge_one": {"es": "Sube al menos dos documentos para unirlos.", "en": "Upload at least two documents to merge them."},
    "merge_text": {"es": "Entre todos tienen demasiado texto para unirlos de una vez: une menos documentos.",
                   "en": "Together they hold too much text to merge at once: merge fewer documents."},
    "audio_join_two": {"es": "Sube al menos dos audios para unirlos.", "en": "Upload at least two audio files to join them."},
    "image_margin": {"es": "El margen es tan grande que no deja sitio para la imagen: redúcelo.",
                     "en": "The margin is so large that it leaves no room for the image: reduce it."},
    "overlay_inputs": {"es": "Sube primero el archivo que se superpone y después al menos un PDF.",
                       "en": "Upload the overlay file first and then at least one PDF."},
    "overlay_pdf": {"es": "«{pages}» no es un PDF: los documentos sobre los que se superpone tienen que ser PDF.",
                    "en": "“{pages}” is not a PDF: the documents to overlay onto must be PDFs."},
    "cv_missing": {"es": "Sube tu CV.", "en": "Upload your CV."},
    "date_invalid": {"es": "La fecha «{pages}» no es válida.", "en": "The date “{pages}” is not valid."},
    "protect_nothing": {"es": "Escribe una contraseña o quita algún permiso: si no, el PDF quedaría igual.",
                        "en": "Enter a password or remove a permission: otherwise the PDF would stay the same."},
    "unlock_owner": {"es": "Este PDF se abre sin contraseña, pero tiene restricciones: para quitarlas, escribe la contraseña de propietario.",
                     "en": "This PDF opens without a password, but it has restrictions: to remove them, enter the owner password."},
    "protect_same_password": {"es": "La contraseña de propietario tiene que ser distinta de la de abrir: con la misma, quien abra el PDF podría saltarse los permisos.",
                              "en": "The owner password must differ from the one to open: with the same one, anyone opening the PDF could bypass the permissions."},
    "protect_aes128_password": {"es": "Con AES-128 la contraseña solo admite letras y signos latinos, sin «€» ni emojis: cámbiala o elige AES-256.",
                                "en": "With AES-128 the password only takes Latin letters and signs, no “€” or emoji: change it or choose AES-256."},
    "protect_long_password": {"es": "La contraseña es demasiado larga: usa menos letras.", "en": "The password is too long: use fewer characters."},
    "sigfield_none": {"es": "Añade al menos un campo de firma.", "en": "Add at least one signature field."},
    "sigfield_page": {"es": "Un campo va en la página {need} y el documento tiene {max}.", "en": "A field is on page {need} and the document has {max}."},
    "sigfield_taken": {"es": "El PDF ya tiene un campo llamado «{pages}»: ponle otro nombre al nuevo.",
                       "en": "The PDF already has a field called “{pages}”: give the new one another name."},
    "sigfield_invalid": {"es": "No se ha podido añadir el campo «{pages}»: revisa su página, su posición y su tamaño.",
                         "en": "The field “{pages}” could not be added: check its page, position and size."},
    "formato": {"es": "Elige un formato de salida de la lista.", "en": "Choose an output format from the list."},
    # API (subidas, compartir, cuenta y pago).
    "browser_tool": {"es": "Esta herramienta funciona en el navegador: no hace falta subir nada.",
                     "en": "This tool works in the browser: there is no need to upload anything."},
    "no_files": {"es": "Añade al menos un archivo.", "en": "Add at least one file."},
    "no_inputs": {"es": "Esta herramienta no recibe archivos.", "en": "This tool does not take files."},
    "upload_repeated": {"es": "El mismo archivo va dos veces en la tarea: quita uno y vuelve a empezar.",
                        "en": "The same file is in the task twice: remove one and start again."},
    "upload_missing": {"es": "Un archivo subido ya no está disponible: vuelve a añadirlo.", "en": "An uploaded file is no longer available: add it again."},
    "upload_unfinished": {"es": "Un archivo no ha terminado de subirse: espera un momento o vuelve a añadirlo.",
                          "en": "A file has not finished uploading: wait a moment or add it again."},
    "share_gone": {"es": "El resultado ya no está (se borra al caducar): vuelve a convertir el archivo.",
                   "en": "The result is no longer available (it is deleted when it expires): convert the file again."},
    "mail_verified": {"es": "Para enviarlo por correo hace falta confirmar tu dirección: busca el enlace que te enviamos.",
                      "en": "To send it by email you need to confirm your address: look for the link we sent you."},
    "mail_self_only": {"es": "Con el plan gratuito solo puedes enviártelo a tu propia dirección.",
                       "en": "With the free plan you can only send it to your own address."},
    # «body_size:2048>1024»: KB de la petición y máximo que admite la API para esa ruta (D-341). Las subidas van aparte.
    "body_size": {"es": "Los datos enviados ocupan {need} KB y el máximo es {max} KB.",
                  "en": "The data sent takes up {need} KB and the maximum is {max} KB."},
    "account_required": {"es": "Hace falta una cuenta: inicia sesión o regístrate gratis.", "en": "You need an account: sign in or sign up for free."},
    "waiver_required": {"es": "Marca la casilla del derecho de desistimiento para continuar.", "en": "Tick the right-of-withdrawal box to continue."},
    "email_unverified": {"es": "Confirma tu correo para poder pagar: te hemos enviado un enlace.",
                         "en": "Confirm your email to be able to pay: we have sent you a link."},
    "tax_id": {"es": "El NIF no es válido: revísalo.", "en": "The tax ID is not valid: check it."},
    # Archivos raros (D-349 en el navegador; en el servidor, `file_detail`): el nombre del archivo va en {pages} y, en
    # «wrong_type:PNG>nombre», el tipo real en {need} y el nombre en {max}. Los mismos textos que la web.
    "file_empty": {"es": "«{pages}» está vacío (0 bytes): vuelve a descargarlo o a guardarlo.",
                   "en": "“{pages}” is empty (0 bytes): download or save it again."},
    "wrong_type": {"es": "«{max}» es en realidad un archivo {need}: elige el archivo correcto o conviértelo antes.",
                   "en": "“{max}” is actually a {need} file: choose the right file or convert it first."},
    "file_damaged": {"es": "«{pages}» está dañado o no se puede leer: vuelve a descargarlo o a exportarlo.",
                     "en": "“{pages}” is damaged or cannot be read: download or export it again."},
    "pdf_damaged": {"es": "«{pages}» está dañado o no es un PDF válido: prueba con «Reparar PDF».",
                    "en": "“{pages}” is damaged or is not a valid PDF: try “Repair PDF”."},
    # Gotenberg dice que el documento de Office tiene contraseña de apertura (D-351).
    "office_password": {"es": "El documento está protegido con contraseña: escríbela en «Contraseña» o guárdalo sin ella en Word, Excel o LibreOffice.",
                        "en": "The document is password-protected: enter it in “Password” or save it without one in Word, Excel or LibreOffice."},
    # Lo que no se abre con una contraseña, o no con esa (D-482).
    "office_wrong_password": {"es": "La contraseña no abre «{pages}». Si cada documento tiene la suya, súbelos por separado.",
                              "en": "The password does not open “{pages}”. If each document has its own, upload them separately."},
    "office_rights": {"es": "«{pages}» está cifrado con un certificado o con los permisos de una empresa, no con una contraseña: solo puede abrirlo quien los tenga, con Office. Pide una copia sin cifrar.",
                      "en": "“{pages}” is encrypted with a certificate or a company's permissions, not with a password: only someone who has them can open it, in Office. Ask for an unencrypted copy."},
    "office_old_cipher": {"es": "«{pages}» usa un cifrado que no se puede abrir aquí: ábrelo en Office, guárdalo sin contraseña y vuelve a intentarlo.",
                          "en": "“{pages}” uses a cipher that cannot be opened here: open it in Office, save it without a password and try again."},
    # Las herramientas que no piden contraseña (D-474).
    "office_password_save": {"es": "El documento está protegido con contraseña: ábrelo con ella en Word, Excel, PowerPoint o LibreOffice y guárdalo sin contraseña.",
                             "en": "The document is password-protected: open it with the password in Word, Excel, PowerPoint or LibreOffice and save it without one."},
    # Donde no hay campo para la contraseña (D-480): hay que decir cuál es, que pueden ser veinte.
    "file_locked": {"es": "«{pages}» está protegido con contraseña: ábrelo con ella en Word, Excel, PowerPoint o LibreOffice y guárdalo sin contraseña.",
                    "en": "“{pages}” is password-protected: open it with the password in Word, Excel, PowerPoint or LibreOffice and save it without one."},
    # «Una sola imagen» con todas las páginas (pdf-a-tiff y pdf-a-imagenes): los mismos textos que en el navegador.
    "stack_pixels": {"es": "Las páginas juntas suman {need} megapíxeles y se admiten {max}: elige menos páginas, menos ppp o una imagen por página.",
                     "en": "The pages together add up to {need} megapixels and {max} are allowed: choose fewer pages, a lower DPI or one image per page."},
    "stack_side": {"es": "Las páginas juntas miden {need} píxeles de alto y se admiten {max}: elige menos páginas, menos ppp, PNG o una imagen por página.",
                   "en": "The pages together are {need} pixels tall and {max} are allowed: choose fewer pages, a lower DPI, PNG or one image per page."},
    "image_pixels": {"es": "La imagen tiene {need} megapíxeles y aquí se admiten {max}: redúcela antes con «Redimensionar imagen».",
                     "en": "The image has {need} megapixels and {max} are allowed here: shrink it first with “Resize image”."},
    "image_samples": {"es": "Esta imagen guarda el color de una forma que no sabemos leer: ábrela en tu programa y guárdala en RGB de 8 bits.",
                      "en": "This image stores colour in a way we cannot read: open it in your program and save it as 8-bit RGB."},
    "pdf_no_pages": {"es": "«{pages}» no tiene ninguna página legible: si está cortado o dañado, prueba con «Reparar PDF».",
                     "en": "“{pages}” has no readable pages: if it is cut off or damaged, try “Repair PDF”."},
    "repair_failed": {"es": "No queda ninguna página que recuperar: al archivo le falta casi todo. Vuelve a descargarlo o pide otra copia.",
                      "en": "There is no page left to recover: almost all of the file is missing. Download it again or ask for another copy."},
    "xfa_dynamic": {"es": "«{pages}» es un formulario antiguo de Adobe (XFA): sus páginas solo existen dentro de Adobe Reader y aquí se vería «Please wait…». Ábrelo ahí e imprímelo a PDF para tener una copia normal.",
                    "en": "“{pages}” is an old Adobe form (XFA): its pages only exist inside Adobe Reader and here you would see “Please wait…”. Open it there and print it to PDF to get a normal copy."},
    "pdf_certificate": {"es": "«{pages}» está cifrado con un certificado o una licencia, no con una contraseña: solo puede abrirlo quien tenga ese permiso, con su programa. Pide una copia sin cifrar.",
                        "en": "“{pages}” is encrypted with a certificate or a licence, not with a password: only someone with that permission can open it, in their own program. Ask for an unencrypted copy."},
    "pdf_wrong_password": {"es": "La contraseña no abre «{pages}». Si cada PDF tiene la suya, súbelos por separado.",
                           "en": "The password does not open “{pages}”. If each PDF has its own, upload them separately."},
}

# Detalles con forma de clave que solo sirven para el registro: la persona ve el texto del código, que ya basta (un pago
# que no sale, un archivo dañado, un motor que falla). Los demás detalles con forma de clave necesitan su texto en
# DETAILS; lo comprueba tests/test_textos_error.py a partir del código fuente.
LOG_DETAILS = frozenset({
    "amount_mismatch", "bgcode_block", "bgcode_deflate", "bgcode_heatshrink", "bgcode_size", "brotli", "cms", "cursor",
    "date", "engine_input", "enqueue", "facturae_xsd", "fuente", "issuer_not_configured", "kmz", "kosit", "libreoffice",
    "lo_not_protected", "mbox", "midi", "not_paid",
    "order_not_ready", "pass_required", "paypal_auth", "paypal_capture", "paypal_create", "paypal_not_configured",
    "paypal_refund", "pdf", "pdf_attachment_filter", "presupuesto", "qoi", "sandbox", "udf", "vtracer", "xlsx",
    "xml_changed", "zip",
})
RESET = {"es": "Vuelve a partir de las {reset} (hora de Madrid).", "en": "Try again after {reset} (Madrid time)."}


def message(code: str, locale: str = "es", detail: str | None = None, reset: str | None = None) -> str:
    lang = "en" if locale.startswith("en") else "es"
    text = MESSAGES.get(code, MESSAGES["INTERNAL"])[lang]
    if detail and ":" in detail:
        key, _, values = detail.partition(":")
        if key in DETAILS:
            need, _, top = values.partition(">")
            try:
                return DETAILS[key][lang].format(need=need, max=top, pages=values)
            except (KeyError, IndexError):
                pass
    elif detail in DETAILS:
        return DETAILS[detail][lang]
    if code == "AI_BUDGET_EXHAUSTED" and reset:
        text = f"{text} {RESET[lang].format(reset=reset)}"
    return text


def mb_detail(key: str, size: int, limit: int) -> str:
    """«clave:tamaño>límite» en MB enteros: el tamaño hacia arriba y el límite hacia abajo, para que nunca parezcan iguales."""
    mb = 1024 * 1024
    return f"{key}:{-(-size // mb)}>{limit // mb}"


def file_detail(key: str, name: str, kind: str | None = None) -> str:
    """«clave:nombre» (o «clave:TIPO>nombre») con el nombre visible del archivo, sin controles y con 100 caracteres
    como mucho, para que quepa en el mensaje del trabajo."""
    clean = "".join(c for c in (name or "") if c.isprintable()).strip() or "archivo"
    if len(clean) > 100:
        clean = clean[:99] + "…"
    return f"{key}:{kind}>{clean}" if kind else f"{key}:{clean}"


class AppError(Exception):
    """Error con código estable que la API traduce y devuelve."""

    def __init__(self, code: ErrorCode | str, status: int = 400, detail: str | None = None, extra: dict | None = None):
        super().__init__(f"{code}: {detail or ''}")
        self.code = str(code)
        self.status = status
        self.detail = detail
        self.extra = extra or {}


class ToolError(AppError):
    """Error de una herramienta durante el proceso; `transient` indica si merece reintento y `path`, de qué entrada es."""

    path = None

    def __init__(self, code: ErrorCode | str, detail: str | None = None, transient: bool = False):
        super().__init__(code, status=422, detail=detail)
        self.transient = transient
