# Códigos de error (5.3)

Códigos estables que devuelven la API (`error.code`) y las herramientas de navegador. Generado por `scripts/gen_docs.py` desde `packages/core/core/errors.py`.

| Código | Mensaje (es) | Mensaje (en) |
| --- | --- | --- |
| `FILE_TOO_LARGE` | El archivo supera el tamaño máximo de tu plan. | The file exceeds your plan's size limit. |
| `TOO_MANY_FILES` | Has añadido más archivos de los que admite tu plan en una tarea. | You added more files than your plan allows per task. |
| `UNSUPPORTED_FORMAT` | El formato real del archivo no es compatible con esta herramienta: elige otro archivo o conviértelo antes. | The file's real format is not supported by this tool: choose another file or convert it first. |
| `PASSWORD_REQUIRED` | El PDF está protegido: escribe su contraseña. | The PDF is protected: enter its password. |
| `WRONG_PASSWORD` | La contraseña no es correcta. | The password is not correct. |
| `INVALID_OPTIONS` | Alguna opción no es válida. | Some option is not valid. |
| `QUOTA_EXCEEDED` | Has llegado al límite diario. Vuelve mañana o usa el pase de 24 horas, que lo amplía. | You reached the daily limit. Come back tomorrow or use the 24-hour pass, which raises it. |
| `QUEUE_FULL` | Ahora mismo hay mucha cola. Inténtalo en unos minutos o usa la versión del navegador si existe. | The queue is very long right now. Try again in a few minutes or use the browser version if available. |
| `DISK_FULL` | El servicio está saturado: inténtalo en unos minutos. | The service is busy: please try again in a few minutes. |
| `TIMEOUT` | El proceso ha tardado demasiado y se ha detenido: prueba con un archivo más pequeño o con menos páginas. | Processing took too long and was stopped: try a smaller file or fewer pages. |
| `WORKER_LOST` | El proceso se ha interrumpido varias veces y se ha cancelado: vuelve a intentarlo dentro de un rato. | Processing was interrupted several times and was cancelled: try again in a while. |
| `NOT_FOUND` | No se ha encontrado. | Not found. |
| `UNAUTHORIZED` | Tienes que iniciar sesión. | You need to sign in. |
| `FORBIDDEN` | No tienes permiso para esta acción. | You are not allowed to do this. |
| `REAUTH_REQUIRED` | Por seguridad, para borrar la cuenta tienes que haber entrado hace menos de 24 horas. | For security, you must have signed in within the last 24 hours to delete your account. |
| `TOOL_DISABLED` | Esta herramienta no está disponible ahora mismo: vuelve a intentarlo más tarde. | This tool is not available right now: please try again later. |
| `TURNSTILE_FAILED` | No hemos podido comprobar que no eres un robot: vuelve a cargar la página e inténtalo otra vez. | We could not verify that you are human: reload the page and try again. |
| `RATE_LIMITED` | Demasiadas peticiones. Espera un momento. | Too many requests. Please wait a moment. |
| `CORRUPT_FILE` | El archivo está dañado o no se puede leer: vuelve a descargarlo o a exportarlo. | The file is damaged or cannot be read: download or export it again. |
| `LIMIT_EXCEEDED` | El archivo es demasiado grande para esta herramienta: prueba con uno más pequeño o divídelo. | The file is too large for this tool: try a smaller one or split it. |
| `ENGINE_FAILED` | No se ha podido procesar el archivo. Comprueba que se abre bien en tu dispositivo; si es así, avísanos con «Informar de un problema». | The file could not be processed. Check that it opens correctly on your device; if it does, tell us with “Report a problem”. |
| `PDFA_NEEDS_GHOSTSCRIPT` | Este PDF no se puede convertir a PDF/A sin rasterizarlo: vuelve a probar con «Si no se puede hacer PDF/A, rasterizar las páginas», en «Opciones adicionales». | This PDF cannot be converted to PDF/A without rasterising it: try again with “If PDF/A is not possible, rasterise pages”, under “More options”. |
| `NOT_SMALLER` | No se ha podido reducir más: te devolvemos el original. | It could not be made smaller: you get the original back. |
| `AI_CONSENT_REQUIRED` | Para usar la IA, acepta antes el aviso de la herramienta. | To use AI, first accept the tool's notice. |
| `AI_BUDGET_EXHAUSTED` | La IA ha llegado hoy a su límite de uso. | AI has reached today's usage limit. |
| `AI_UNAVAILABLE` | La IA no está disponible ahora mismo: vuelve a intentarlo en unos minutos. | AI is not available right now: try again in a few minutes. |
| `REDACTION_FAILED` | No se ha podido comprobar que lo tapado ya no está en el archivo y, por seguridad, no se entrega el resultado. Vuelve a intentarlo rasterizando las páginas afectadas. | The redaction check failed, so for safety the result is not delivered. Try again rasterising the affected pages. |
| `URL_UNREACHABLE` | No se ha podido abrir esa dirección: comprueba que existe y que es pública. | That address could not be opened: check that it exists and is public. |
| `MAIL_FAILED` | No se ha podido enviar el correo. Inténtalo de nuevo más tarde. | The email could not be sent. Please try again later. |
| `NO_IMAGES` | El PDF no contiene imágenes que extraer con esas opciones: baja «Ignorar imágenes de menos de (px)» o convierte las páginas enteras con «PDF a JPG». | The PDF contains no images to extract with those options: lower “Ignore images smaller than (px)” or convert whole pages with “PDF to JPG”. |
| `NO_TABLES` | No se han encontrado tablas en el PDF. Prueba con «PDF a Excel», que también saca el texto, o pasa antes «OCR de PDF» si es un escaneo. | No tables were found in the PDF. Try “PDF to Excel”, which also extracts the text, or run “OCR PDF” first if it is a scan. |
| `NO_SPEECH` | No se ha encontrado voz en el audio: comprueba que el archivo tiene sonido y que no es solo música o silencio. | No speech was found in the audio: check that the file has sound and is not just music or silence. |
| `PRINT_RESTRICTED` | Este PDF no permite imprimir. Si tienes la contraseña de propietario, quita la restricción con «Desbloquear PDF». | This PDF does not allow printing. If you have the owner password, remove the restriction with “Unlock PDF”. |
| `PASS_REQUIRED` | Esta herramienta usa mucho servidor: necesita el pase de 24 horas (1 €). Las herramientas ligeras siguen siendo gratis. | This tool uses a lot of server power: it needs the 24-hour pass (€1). Light tools stay free. |
| `PAYMENT_FAILED` | No se ha podido completar el pago con PayPal. No se te ha cobrado nada: vuelve a intentarlo. | The PayPal payment could not be completed. You have not been charged: please try again. |
| `INTERNAL` | Ha ocurrido un error inesperado. Inténtalo de nuevo. | An unexpected error occurred. Please try again. |
