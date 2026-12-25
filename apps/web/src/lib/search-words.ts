// Cómo pide la gente cada herramienta cuando no usa las palabras de su nombre (D-446): «poner contraseña», «sacar páginas»,
// «bajar peso». Las que valen para muchas a la vez (excel → xlsx) van en los sinónimos de `search.ts`.
import type { Locale } from "@/i18n/routing";

/** Frases separadas por «|», en español y en inglés. */
const SAID: Record<string, [es: string, en: string]> = {
  // PDF: organizar
  "unir-pdf": [
    "juntar pdf|combinar|pegar|fusionar varios archivos en uno|mezclar|agrupar",
    "join|combine files into one|put together",
  ],
  "dividir-pdf": ["separar|partir|trocear|cortar pdf en partes|desunir", "separate|cut pdf into parts|break up"],
  "girar-pdf": ["voltear|enderezar pagina|poner derecho|dar la vuelta", "turn pages|straighten|flip"],
  "eliminar-paginas-pdf": ["quitar hojas|borrar pagina|suprimir hoja", "remove sheets|erase page"],
  "extraer-paginas-pdf": [
    "sacar paginas|guardar una pagina|separar hojas|coger una hoja",
    "take out pages|save one page|pull pages",
  ],
  "organizar-pdf": ["ordenar hojas|reordenar|mover paginas|intercalar", "reorder|sort|move pages|rearrange"],
  "montar-pdf": ["insertar pagina|añadir hojas|mezclar paginas de varios", "insert page|add pages|mix pages"],
  "numerar-paginas-pdf": ["poner numero de pagina|paginar|foliar", "page numbering|paginate"],
  "marca-de-agua-pdf": ["poner sello|texto de fondo|logo encima|copia|borrador", "stamp|logo on top|draft"],
  "recortar-pdf": ["quitar margenes|bordes|margen", "trim margins|remove borders"],
  "cambiar-tamano-pagina-pdf": [
    "a4|a3|carta|formato de hoja|escalar|imprimir en a3",
    "a4|letter size|paper size|scale|print on a3",
  ],
  "poster-en-varias-hojas": [
    "imprimir poster|cartel|imprimir en grande|foto en varias hojas|dividir imagen en varias hojas|ampliar en varios folios|mural|imprimir plano en a4|patron de costura|mosaico de hojas",
    "print poster|large print|photo across several sheets|tile printing|split across pages|banner|sewing pattern|print plan on a4",
  ],
  "varias-paginas-por-hoja": [
    "dos paginas por hoja|2 paginas|4 diapositivas por hoja|ahorrar papel",
    "two pages per sheet|2 up|handouts|save paper",
  ],
  "folleto-pdf": ["librito|cuadernillo|revista|triptico|imprimir folleto", "brochure|zine|leaflet|print as a book"],
  "cortar-paginas-por-la-mitad": [
    "pagina doble|libro escaneado|dividir hoja en dos",
    "double page|scanned book|two pages in one",
  ],
  "marcadores-pdf": ["indice|tabla de contenido|esquema|capitulos", "outline|table of contents|index|chapters"],
  "superponer-pdf": [
    "membrete|papel con membrete|plantilla de fondo|poner encima",
    "letterhead|background template|put on top",
  ],
  "imprimir-pdf": ["impresora|doble cara", "printer|double sided"],
  // PDF: editar y rellenar
  "editar-pdf": ["modificar|escribir encima|añadir texto|poner imagen", "modify|write on|add text|add image|type on"],
  "anotar-pdf": ["subrayar|resaltar|comentar|notas|dibujar|marcar", "highlight|underline|comment|notes|draw|mark up"],
  "rellenar-pdf": ["completar formulario|cumplimentar|escribir en un formulario|impreso", "complete form|type in form"],
  "crear-formulario-pdf": ["hacer formulario|campos|casillas", "make form|fields|checkboxes"],
  "hacer-pdf-rellenable": ["formulario editable|campos rellenables", "fillable form|editable form"],
  "aplanar-pdf": ["bloquear campos|fijar anotaciones", "lock fields"],
  "redactar-pdf": [
    "tapar datos|ocultar datos personales|tachar|anonimizar|dni|borrar texto|proteccion de datos|rgpd",
    "black out|hide personal data|anonymise|gdpr",
  ],
  "escribir-pdf": [
    "crear pdf|pdf en blanco|documento nuevo|redactar|carta|procesador de textos|editor de texto|presupuesto|curriculum|acta|informe",
    "create pdf|blank pdf|new document|letter|word processor|text editor|quote|resume|report",
  ],
  "lector-pdf": ["abrir pdf|ver pdf|visor|leer pdf", "open pdf|view pdf|viewer"],
  "comparar-pdf": [
    "diferencias entre documentos|comparar documentos|que ha cambiado|versiones|contratos",
    "differences between documents|compare documents|what changed|versions|diff",
  ],
  "buscar-en-pdf": ["encontrar palabra|buscar texto", "find word|find text"],
  "copiar-de-pdf": [
    "copiar texto|copiar tabla|seleccionar texto|extraer texto",
    "copy text|copy table|select text|extract text",
  ],
  // PDF: peso, seguridad y estado
  "comprimir-office": [
    "comprimir word|comprimir docx|comprimir powerpoint|comprimir pptx|comprimir excel|comprimir xlsx|comprimir presentacion|comprimir diapositivas|comprimir documento|reducir tamaño powerpoint|reducir tamaño word|bajar peso powerpoint|bajar peso word|presentacion pesa mucho|reducir imagenes de word|comprimir odt|comprimir odp",
    "compress word|compress docx|compress powerpoint|compress pptx|compress excel|compress presentation|compress slides|compress document|reduce powerpoint size|reduce word size|reduce word file size|reduce file size powerpoint|presentation too big",
  ],
  "desbloquear-office": [
    "quitar contraseña word|quitar contraseña excel|quitar contraseña powerpoint|quitar clave excel|quitar clave word|desbloquear word|desbloquear excel|desbloquear powerpoint|desbloquear hoja|desproteger excel|desproteger hoja|desproteger hoja de excel|desproteger libro|desproteger word|quitar proteccion excel|quitar proteccion hoja|quitar proteccion word|excel protegido|word protegido",
    "remove password word|remove password excel|remove password powerpoint|remove excel password|remove word password|unlock word|unlock excel|unlock powerpoint|unlock sheet|unprotect excel|unprotect sheet|unprotect workbook|unprotect word|remove sheet protection|protected excel|protected word",
  ],
  "proteger-office": [
    "poner contraseña word|poner contraseña excel|poner contraseña powerpoint|poner clave excel|poner clave word|proteger word|proteger excel|proteger powerpoint|cifrar word|cifrar excel|encriptar excel|encriptar word|bloquear excel|bloquear word",
    "add password word|add password excel|add password powerpoint|password protect word|password protect excel|protect word|protect excel|protect powerpoint|encrypt word|encrypt excel|lock excel|lock word",
  ],
  "comprimir-pdf": [
    "bajar peso|reducir tamaño|mas pequeño|pesa mucho|menos megas|aligerar|optimizar|achicar",
    "smaller|reduce size|too big|fewer megabytes|lighter|shrink",
  ],
  "proteger-pdf": [
    "poner contraseña|poner clave|cifrar|encriptar|bloquear|candado|que no se pueda editar",
    "add password|set password|encrypt|lock|secure|prevent editing",
  ],
  "desbloquear-pdf": [
    "quitar contraseña|quitar clave|desproteger|abrir pdf protegido|desencriptar|descifrar|sin permisos",
    "remove password|decrypt|open protected|unprotect",
  ],
  "reparar-pdf": [
    "arreglar|dañado|corrupto|no se abre|recuperar|roto",
    "fix|damaged|corrupt|will not open|recover|broken",
  ],
  "optimizar-pdf-web": ["linealizar|carga rapida|vista rapida", "linearize|fast web view"],
  "pdf-escala-de-grises": [
    "blanco y negro|sin color|quitar color|gris|ahorrar tinta",
    "black and white|no colour|no color|remove colour|gray|save ink",
  ],
  "pdf-modo-oscuro": [
    "fondo negro|invertir colores|leer de noche",
    "black background|invert colours|invert colors|night reading",
  ],
  "extraer-imagenes-pdf": ["sacar imagenes|sacar fotos|guardar fotos", "get images|save pictures|get photos"],
  "metadatos-pdf": ["autor|titulo|propiedades", "author|title|properties"],
  "eliminar-metadatos-pdf": [
    "borrar autor|quitar datos ocultos|limpiar propiedades|privacidad",
    "clear author|hidden data|clean properties|privacy",
  ],
  "rasterizar-pdf": ["convertir paginas en imagen|que no se pueda copiar", "turn pages into images|not copyable"],
  "pdf-a-pdfa": [
    "archivo definitivo|registro|sede electronica|juzgado|lexnet|largo plazo",
    "archive|long term|archival",
  ],
  "ocr-pdf": [
    "pdf escaneado|escaneado a texto|reconocer texto|hacer buscable|pdf editable",
    "scanned pdf|recognise text|recognize text|searchable",
  ],
  "escaner-pdf": [
    "escanear con la camara|escanear documento|foto de un documento|movil|enderezar foto|corregir perspectiva|foto torcida de un papel",
    "scan with camera|scan document|phone scanner|scan to pdf|straighten photo|fix perspective",
  ],
  "compartir-pdf": ["enviar enlace|mandar pdf|link", "send link|send pdf"],
  // PDF desde y hacia otros
  "pdf-a-word": [
    "editable|pdf escaneado a word|cambiar texto|modificar texto",
    "editable|scanned pdf to word|change text|edit text",
  ],
  "pdf-a-excel": [
    "extraer tablas|sacar tabla|extracto del banco|hoja de calculo",
    "extract tables|get table|bank statement|spreadsheet",
  ],
  "pdf-a-txt": ["extraer texto|sacar texto|solo texto", "extract text|plain text"],
  "pdf-a-jpg": ["pdf a foto|pdf a imagen|guardar como imagen", "pdf to picture|pdf to image|save as image"],
  "jpg-a-pdf": ["foto a pdf|fotos en un pdf|dni en pdf|imagen a pdf", "photo to pdf|pictures into pdf|image to pdf"],
  "imagenes-a-pdf": ["fotos en un pdf|album", "photos in one pdf|album"],
  "pdf-a-ppt": ["diapositivas|presentacion", "slides|presentation"],
  "pdf-a-epub": ["libro electronico|leer en kindle|ebook", "ebook|read on kindle"],
  "web-a-pdf": [
    "pagina web|sitio web|url|enlace|guardar pagina|articulo",
    "website|web page|url|link|save page|article",
  ],
  "html-a-pdf": ["pagina guardada|codigo", "saved page|code"],
  "captura-web": ["captura de pantalla|pantallazo|screenshot|pagina entera", "screen capture|full page"],
  "word-a-pdf": ["documento a pdf|guardar word como pdf", "document to pdf|save word as pdf"],
  "excel-a-pdf": ["hoja de calculo a pdf|tabla a pdf", "spreadsheet to pdf"],
  "ppt-a-pdf": ["presentacion a pdf|diapositivas a pdf", "slides to pdf|presentation to pdf"],
  "publisher-a-pdf": ["abrir archivo pub", "open pub file"],
  "pages-a-pdf": ["abrir pages|mac|apple|pages a word", "open pages|mac|apple"],
  "numbers-a-pdf": ["abrir numbers|mac|apple", "open numbers|mac|apple"],
  "keynote-a-pdf": ["abrir keynote|mac|apple", "open keynote|mac|apple"],
  "visio-a-pdf": ["abrir vsdx|diagrama", "open vsdx|diagram"],
  "udf-a-pdf": ["abogados turquia|uyap", "uyap"],
  "solicitud-de-empleo-pdf": ["curriculum|cv|carta de presentacion|trabajo", "cv|resume|cover letter|apply for a job"],
  "epub-a-pdf": ["libro electronico|ebook|kindle", "ebook|kindle"],
  "mobi-a-pdf": ["libro electronico|ebook|kindle", "ebook|kindle"],
  "azw3-a-pdf": ["libro electronico|ebook|kindle", "ebook|kindle"],
  "djvu-a-pdf": ["libro escaneado", "scanned book"],
  "cbz-a-pdf": ["comic|manga", "comic|manga"],
  "cbr-a-pdf": ["comic|manga", "comic|manga"],
  "eml-a-pdf": ["correo|email|mensaje|imprimir correo|mail", "email|mail|message|print email"],
  "msg-a-pdf": ["correo de outlook|email|abrir msg|mail", "outlook email|open msg|mail"],
  "mbox-a-pdf": ["correos|copia de gmail|takeout", "emails|gmail backup|takeout"],
  "pst-a-pdf": ["correos de outlook|copia de outlook", "outlook backup|outlook emails"],
  "musicxml-a-pdf": ["partitura", "sheet music|score"],
  "midi-a-pdf": ["partitura", "sheet music|score"],
  "latex-a-pdf": ["compilar tex|overleaf", "compile tex|overleaf"],
  "drawio-a-pdf": ["diagrama", "diagram"],
  // Firma y facturas
  "firmar-pdf": [
    "firmar documento|poner firma|firma electronica|certificado digital|autofirma|fnmt|dni electronico",
    "sign document|add signature|e sign|electronic signature|esign|certificate",
  ],
  "solicitar-firmas": ["enviar a firmar|que me firmen|contrato", "send to sign|get signatures|contract"],
  "verificar-firmas-pdf": [
    "comprobar firma|es valida la firma|validar firma",
    "check signature|is the signature valid|validate signature",
  ],
  "verificar-firma": ["comprobar firma|validar firma", "check signature|validate signature"],
  "p7m-a-pdf": ["abrir p7m|ver archivo firmado", "open p7m|view signed file"],
  "crear-factura": ["hacer factura|autonomo", "make invoice|freelancer"],
  "crear-factura-electronica": ["hacer factura electronica", "make e-invoice"],
  "validar-factura-electronica": ["comprobar factura", "check invoice"],
  "factura-electronica-a-pdf": ["ver factura xml|abrir xml|leer factura", "view xml invoice|open xml|read invoice"],
  "facturae-a-pdf": ["ver factura xml|abrir xsig|face", "view xml invoice|open xsig"],
  // Imagen
  "comprimir-imagen": [
    "bajar peso foto|reducir foto|foto mas pequeña|pesa mucho|aligerar",
    "smaller photo|reduce photo size|lighter",
  ],
  "redimensionar-imagen": [
    "cambiar tamaño|agrandar|ampliar|pixeles|medidas",
    "change size|enlarge|pixels|dimensions|scale",
  ],
  "recortar-imagen": [
    "recortar foto|foto carnet|foto de pasaporte|foto dni|cortar imagen|cuadrada|quitar bordes|encuadrar|historia de instagram",
    "crop photo|passport photo|id photo|cut picture|square|trim edges|instagram story",
  ],
  "dividir-imagen": [
    "dividir foto|partir imagen|cortar imagen en partes|cortar foto en trozos|cuadricula de instagram|carrusel|puzle|mosaico de instagram|separar sprites|hoja de sprites|trocear|rejilla",
    "split photo|cut image into pieces|instagram grid|grid maker|carousel|puzzle|slice image|sprite sheet|tiles",
  ],
  "girar-imagen": [
    "girar foto|rotar foto|rotar imagen|voltear foto|espejo|invertir foto|foto al reves|foto torcida|foto tumbada|dar la vuelta|poner vertical|poner horizontal",
    "turn photo|flip image|mirror image|flip photo|sideways photo|upside down|turn picture",
  ],
  "ajustar-imagen": [
    "foto en blanco y negro|escala de grises|brillo|contraste|saturacion|aclarar foto|oscurecer foto|mejorar foto|foto oscura|retocar foto|filtro|sepia|negativo|invertir colores|editar foto|cambiar color",
    "black and white photo|grayscale|brightness|contrast|saturation|lighten photo|darken photo|improve photo|enhance photo|dark photo|filter|sepia|invert colors|edit photo|change color",
  ],
  "marca-de-agua-imagen": [
    "marca de agua foto|poner logo en foto|logo en imagen|texto en foto|poner texto a una foto|escribir en una foto|añadir texto a imagen|firmar fotos|nombre en la foto|proteger fotos|copyright",
    "watermark photo|logo on photo|text on photo|add text to image|write on photo|sign photos|protect photos|copyright",
  ],
  "censurar-imagen": [
    "tapar cara|difuminar cara|pixelar foto|pixelar cara|tapar dni|ocultar matricula|tapar datos de una foto|censurar foto|borrar datos de una captura|emborronar",
    "blur face|pixelate photo|blur photo|hide face|censor photo|cover id|blur number plate|license plate|hide text in screenshot|black out photo",
  ],
  "quitar-fondo": [
    "fondo transparente|fondo blanco|borrar fondo|recortar persona|silueta",
    "transparent background|white background|erase background|cut out",
  ],
  "convertir-imagen": ["cambiar formato|pasar foto", "change format"],
  "quitar-metadatos-foto": [
    "exif|gps|ubicacion|localizacion|privacidad|datos de la foto|donde se hizo la foto",
    "exif|gps|location|privacy|photo data|where a photo was taken",
  ],
  "crear-collage": [
    "juntar fotos|unir fotos|mosaico|varias fotos en una|montaje",
    "join photos|combine pictures|mosaic|several photos in one",
  ],
  "imagen-a-texto": [
    "leer texto de una foto|copiar texto de imagen|foto a texto|reconocer|captura",
    "read text from photo|copy text from image|photo to text",
  ],
  "manuscrito-a-texto": ["letra a mano|apuntes|escrito a mano", "handwritten|notes"],
  "imagen-a-excel": ["foto de una tabla|tabla en imagen", "photo of a table|table picture"],
  "ticket-a-excel": ["recibo|gastos|compra", "expenses|shopping"],
  "png-a-svg": ["vectorizar|logo a vector|trazar", "vectorize|logo to vector|trace"],
  "jpg-a-svg": ["vectorizar|logo a vector|trazar", "vectorize|logo to vector|trace"],
  "crear-favicon": ["icono de la web|ico|imagen a icono|hacer iconos", "website icon|ico|image to icon|make icons"],
  "png-a-ico": ["icono de windows", "windows icon"],
  "raw-a-jpg": ["camara|canon|nikon|sony|revelar", "camera|canon|nikon|sony|develop"],
  "psd-a-png": ["photoshop|abrir psd", "photoshop|open psd"],
  "generar-codigo-qr": ["crear qr|hacer qr|wifi", "create qr|make qr|wifi"],
  "leer-codigo-qr": ["escanear qr|descifrar qr|que pone", "scan qr|decode qr"],
  "crear-tarjeta": ["invitacion|felicitacion|cumpleaños|boda|tarjeton", "invitation|greeting|birthday|wedding"],
  "generar-contrasena": ["clave segura|crear contraseña|aleatoria", "secure password|create password|random"],
  // Audio y vídeo
  "mp4-a-mp3": [
    "sacar audio de video|extraer audio|video a audio|sacar musica|video a mp3",
    "extract audio|video to audio|get music|video to mp3",
  ],
  "comprimir-video": [
    "bajar peso video|video mas pequeño|whatsapp|reducir video",
    "smaller video|whatsapp|reduce video size",
  ],
  "recortar-video": ["cortar video|quitar trozo|partir video", "cut video|clip"],
  "rotar-video": ["girar video|video tumbado|voltear|enderezar", "turn video|sideways|flip"],
  "quitar-audio-video": ["silenciar|sin sonido|mudo", "mute|no sound|silent"],
  "gif-a-mp4": ["gif a video|convertir gif en video", "gif to video|turn gif into video"],
  "crear-gif": [
    "crear gif|hacer gif|hacer un gif|gif animado|fotos a gif|imagenes a gif|jpg a gif|png a gif|gif con fotos|gif con imagenes|animar fotos|animacion|presentacion de fotos|unir fotos en gif",
    "create gif|make gif|make a gif|gif maker|animated gif|photos to gif|images to gif|pictures to gif|jpg to gif|png to gif|gif from images|animate photos|animation|photo slideshow",
  ],
  "video-a-gif": ["hacer gif|animacion|gif de un video|mp4 a gif", "make gif|animation|gif from video|mp4 to gif"],
  "mov-a-mp4": ["video del iphone|convertir video", "iphone video|convert video"],
  "avi-a-mp4": ["convertir video", "convert video"],
  "mkv-a-mp4": ["convertir video", "convert video"],
  "webm-a-mp4": ["convertir video", "convert video"],
  "cortar-audio": ["recortar cancion|tono de llamada|trozo|partir audio", "trim song|ringtone|clip"],
  "unir-audios": [
    "juntar canciones|unir musica|pegar audios|mezclar|notas de voz",
    "join songs|combine music|voice notes",
  ],
  "convertir-audio": [
    "convertir musica|convertir cancion|cambiar formato audio|mp3 a m4a|mp3 a aac|mp3 a ogg|mp3 a opus|mp3 a flac|wav a flac|wav a ogg|wav a m4a|wav a aac|wav a opus|m4a a wav|m4a a flac|m4a a ogg|flac a wav|flac a m4a|flac a aac|flac a ogg|aac a wav|wma a wav|opus a wav|aiff a wav|wav a aiff|mp4 a wav|mp4 a m4a|mp4 a aac|video a wav|mov a wav",
    "convert music|convert song|change audio format|mp3 to m4a|mp3 to aac|mp3 to ogg|mp3 to opus|mp3 to flac|wav to flac|wav to ogg|wav to m4a|wav to aac|wav to opus|m4a to wav|m4a to flac|m4a to ogg|flac to wav|flac to m4a|flac to aac|flac to ogg|aac to wav|wma to wav|opus to wav|aiff to wav|wav to aiff|mp4 to wav|mp4 to m4a|mp4 to aac|video to wav|mov to wav",
  ],
  "comprimir-audio": [
    "comprimir mp3|comprimir wav|comprimir cancion|comprimir musica|comprimir grabacion|comprimir nota de voz|reducir tamaño audio|reducir mp3|bajar peso audio|bajar peso mp3|audio pesa mucho|audio mas pequeño|enviar audio por correo",
    "compress mp3|compress wav|compress song|compress music|compress recording|reduce audio size|reduce mp3 size|smaller audio|shrink audio|audio too big|send audio by email",
  ],
  "normalizar-volumen": ["subir volumen|se oye bajo|mas alto|igualar", "increase volume|too quiet|louder"],
  "cambiar-velocidad-audio": ["acelerar|ralentizar|mas rapido|mas lento", "speed up|slow down|faster|slower"],
  "opus-a-mp3": ["nota de voz|whatsapp", "voice note|whatsapp"],
  "ogg-a-mp3": ["nota de voz|whatsapp|telegram", "voice note|whatsapp|telegram"],
  "m4a-a-mp3": ["grabacion del iphone|notas de voz", "iphone recording|voice memo"],
  "transcribir-audio": [
    "audio a texto|voz a texto|mp3 a texto|pasar a texto|entrevista|dictado",
    "audio to text|speech to text|mp3 to text|interview|dictation",
  ],
  "video-a-subtitulos": [
    "poner subtitulos|crear subtitulos|transcribir video",
    "add subtitles|captions|transcribe video",
  ],
  "resumir-reunion": ["acta|notas de la reunion", "minutes|meeting notes"],
  "pdf-a-audio": [
    "texto a voz|leer en voz alta|escuchar pdf|audiolibro",
    "text to speech|read aloud|listen to pdf|audiobook",
  ],
  "pptx-a-video": ["presentacion a video|diapositivas a video", "presentation to video|slides to video"],
  // Inteligencia artificial
  "resumir-pdf": ["resumen|puntos clave|sintetizar", "summary|key points|tldr"],
  "chat-pdf": ["preguntar a un pdf|inteligencia artificial|ia", "ask a pdf|artificial intelligence|ai"],
  "generador-de-preguntas": ["examen|test|cuestionario|estudiar", "exam|quiz|test|study"],
  "pdf-a-fichas": ["tarjetas de estudio|flashcards|anki|estudiar", "anki|study cards"],
  "traducir-pdf": ["al ingles|al español|idioma", "into english|into spanish|language"],
  "traducir-word": ["al ingles|al español|docx", "into english|into spanish|docx"],
  // Oficina y datos
  "unir-excel": [
    "juntar excel|combinar excel|fusionar excel|unir xlsx|unir xls|unir hojas de calculo|unir libros|juntar hojas|combinar hojas|varios excel en uno|consolidar|juntar tablas|unir tablas|apilar",
    "join excel|combine excel|merge xlsx|merge xls|merge spreadsheets|merge workbooks|combine sheets|merge sheets|several excel files into one|consolidate|merge tables|append rows",
  ],
  "dividir-excel": [
    "separar excel|partir excel|dividir xlsx|separar hojas|dividir hojas|cada hoja en un archivo|guardar hojas por separado|separar pestañas|extraer hojas de excel|un excel por cliente|repartir filas|dividir libro",
    "separate excel|split xlsx|split workbook|split sheets|separate sheets|each sheet into a file|save sheets as separate files|separate tabs|extract sheets|one excel per customer|split rows",
  ],
  "dividir-powerpoint": [
    "separar powerpoint|partir powerpoint|dividir pptx|dividir ppt|dividir presentacion|separar presentacion|separar diapositivas|extraer diapositivas|sacar una diapositiva|guardar una sola diapositiva|cada diapositiva en un archivo|cortar presentacion",
    "separate powerpoint|split pptx|split ppt|split presentation|separate slides|split slides|extract slides|save one slide|save a single slide|each slide into a file|cut presentation",
  ],
  "unir-powerpoint": [
    "juntar powerpoint|combinar presentaciones|fusionar powerpoint|unir pptx|unir ppt|unir presentaciones|unir diapositivas|juntar diapositivas|varios powerpoint en uno|copiar diapositivas a otra presentacion",
    "join powerpoint|combine presentations|merge pptx|merge ppt|merge presentations|merge slides|combine slides|several powerpoint files into one|copy slides to another presentation",
  ],
  "dividir-word": [
    "separar word|partir word|dividir docx|dividir doc|dividir documento|separar documento|separar paginas de word|extraer paginas de word|sacar una pagina de word|separar capitulos|dividir por capitulos|separar cartas combinadas|cada pagina en un archivo|cortar word",
    "separate word|split docx|split doc|split document|separate word pages|extract word pages|extract pages from word|separate chapters|split by chapters|split mail merge|each page into a file|cut word",
  ],
  "unir-word": [
    "juntar word|combinar documentos de word|unir documentos|unir docx|unir doc|fusionar word|pegar un word detras de otro|varios word en uno|juntar capitulos",
    "join word|combine word documents|merge documents|merge docx|merge doc|several word files into one|join chapters",
  ],
  "doc-a-docx": [
    "word antiguo|doc antiguo|abrir doc|word 97|word 2003|actualizar documento de word|pasar doc a word nuevo|rtf a word|rtf a docx|modo de compatibilidad",
    "old word|old doc|open doc|word 97|word 2003|update word document|rtf to word|rtf to docx|compatibility mode",
  ],
  "xls-a-xlsx": [
    "excel antiguo|xls antiguo|abrir xls|excel 97|excel 2003|actualizar excel|pasar xls a excel nuevo|modo de compatibilidad",
    "old excel|old xls|open xls|excel 97|excel 2003|update workbook|compatibility mode",
  ],
  "ppt-a-pptx": [
    "powerpoint antiguo|ppt antiguo|abrir ppt|abrir pps|pps a pptx|pps a powerpoint|powerpoint 2003|editar pps",
    "old powerpoint|old ppt|open ppt|open pps|pps to pptx|powerpoint 2003|edit pps",
  ],
  "docx-a-odt": ["word a libreoffice|openoffice", "word to libreoffice|openoffice"],
  "odt-a-docx": ["libreoffice a word|openoffice|abrir odt", "libreoffice to word|openoffice|open odt"],
  "markdown-a-docx": ["md a word", "md to word"],
  "xlsx-a-csv": ["exportar excel", "export excel"],
  "csv-a-xlsx": ["abrir csv|todo en una columna", "open csv|everything in one column"],
  "unir-csv": [
    "juntar csv|combinar csv|fusionar csv|varios csv en uno|quitar filas repetidas|quitar duplicados|eliminar duplicados",
    "join csv|combine csv|concatenate csv|several csv files into one|remove duplicate rows|remove duplicates",
  ],
  "dividir-csv": [
    "separar csv|partir csv|trocear csv|cortar csv|csv demasiado grande|csv muy grande|excel no abre todas las filas|mas de un millon de filas|un csv por cliente|repartir filas",
    "separate csv|cut csv|chunk csv|csv too large|csv too big|more than a million rows|one csv per customer|split rows",
  ],
  "arreglar-codificacion-csv": [
    "acentos raros|simbolos raros|ñ|caracteres extraños",
    "strange characters|broken accents|encoding",
  ],
  "json-a-csv": ["json a excel|abrir json", "json to excel|open json"],
  "vcf-a-excel": ["contactos|agenda|telefonos", "contacts|address book|phone numbers"],
  "vcf-a-csv": ["contactos|agenda", "contacts|address book"],
  "csv-a-vcf": ["importar contactos|contactos al movil", "import contacts|contacts to phone"],
  "ics-a-excel": ["calendario|eventos", "calendar|events"],
  "ics-a-csv": ["calendario|eventos", "calendar|events"],
  "csv-a-ics": ["importar calendario|eventos", "import calendar|events"],
  "rar-a-zip": ["abrir rar|descomprimir rar", "open rar"],
  "7z-a-zip": ["abrir 7z|descomprimir 7z", "open 7z"],
  "crear-zip": [
    "comprimir archivos|comprimir carpeta|comprimir varios archivos|comprimir ficheros|comprimir en zip|comprimir a zip|comprimir zip|hacer un zip|hacer zip|generar zip|juntar archivos|empaquetar archivos|archivo comprimido|zip con contraseña|poner contraseña zip|proteger zip|cifrar archivos|encriptar archivos|proteger carpeta|winzip",
    "compress files|compress folder|zip files|zip folder|zip a folder|make a zip|make zip|zip up files|zip with password|password protect zip|encrypt files|encrypt zip|password protect folder|winzip",
  ],
  "extraer-archivo-online": ["descomprimir|abrir zip|abrir rar|unzip|winrar", "unzip|decompress|open zip|winrar"],
  "ttf-a-woff2": ["tipografia|letra para la web", "typeface|web font"],
  "gpx-a-kml": ["ruta|google earth|senderismo", "route|google earth|hiking"],
  "fit-a-gpx": ["garmin|strava|entrenamiento", "garmin|strava|workout"],
  // Planos y 3D
  "dwg-a-pdf": ["autocad|plano|abrir dwg", "autocad|drawing|blueprint|open dwg"],
  "dwg-a-dxf": ["autocad|plano|abrir dwg", "autocad|drawing|open dwg"],
  "dxf-a-pdf": ["autocad|plano", "autocad|drawing|blueprint"],
  "visor-3d": ["ver stl|abrir stl|ver modelo|abrir obj|abrir glb", "view stl|open stl|view model|open obj|open glb"],
  "visor-gcode": ["ver gcode|abrir gcode|impresora 3d", "view gcode|open gcode|3d printer"],
  "reparar-stl": ["arreglar malla|agujeros|impresion 3d", "fix mesh|holes|3d printing"],
  litofania: ["foto en 3d|foto en relieve|lampara", "photo in 3d|relief photo|lamp"],
  "texto-a-stl": ["letras en 3d|llavero|cartel", "3d letters|keychain|sign"],
};

export function saidOf(slugEs: string, locale: Locale): string {
  const said = SAID[slugEs];
  return said ? (locale === "es" ? said[0] : said[1]) : "";
}

export const SAID_SLUGS = Object.keys(SAID);
