-- Filtro de pandoc para markdown-a-docx y html-a-docx: lo que un README, Notion u Obsidian escriben y Word no recibía.
-- El HTML dentro de un Markdown (imágenes con tamaño, tablas, <br>, H<sub>2</sub>O, <details>, los avisos de Notion en
-- <aside>) desaparecía entero, porque pandoc no pasa HTML crudo a Word. Aquí se lee y se pone como contenido.
-- `pandoc.read(…, {})` lee aislado: sin acceso a ningún archivo ni a la red, como con --sandbox.
local stringify = pandoc.utils.stringify

local AVISOS = {
  es = { note = 'Nota', tip = 'Consejo', important = 'Importante', warning = 'Advertencia', caution = 'Precaución' },
  en = { note = 'Note', tip = 'Tip', important = 'Important', warning = 'Warning', caution = 'Caution' },
}
local avisos = AVISOS.en

local CONOCIDAS = {}
for tag in ([[a abbr acronym address area article aside audio b base bdi bdo big blockquote body br button canvas caption
  center cite code col colgroup data datalist dd del details dfn dialog dir div dl dt em embed fieldset figcaption figure
  font footer form frame frameset h1 h2 h3 h4 h5 h6 head header hr html i iframe img input ins kbd label legend li link main
  map mark marquee menu meta meter nav nobr noframes noscript object ol optgroup option output p param picture pre progress q
  rp rt ruby s samp script section select slot small source span strike strong style sub summary sup svg table tbody td
  template textarea tfoot th thead time title tr track tt u ul var video wbr]]):gmatch('%S+') do CONOCIDAS[tag] = true end

local function leer(text, formato)
  local ok, doc = pcall(pandoc.read, text, formato or 'html', nil, {})
  return ok and doc.blocks or nil
end

local function es_html(el) return el.format:match('^html') ~= nil end

-- «<aside>» es como exporta Notion sus avisos: el texto de dentro sigue siendo Markdown.
local function crudo(text)
  local dentro = text:match('^%s*<aside[^>]*>%s*(.-)%s*$')
  if dentro then
    dentro = dentro:gsub('</aside>%s*$', '')
    if not dentro:match('^%s*<') then return leer(dentro, 'gfm') end
  end
  -- El título de un desplegable, en negrita: en Word va siempre desplegado.
  text = text:gsub('<summary[^>]*>(.-)</summary%s*>', '<p><strong>%1</strong></p>')
  return leer(text)
end

local function cuenta(text, tag)
  local _, abre = text:lower():gsub('<' .. tag .. '[%s>]', '')
  local _, cierra = text:lower():gsub('</' .. tag .. '%s*>', '')
  return abre - cierra
end

-- Una tabla con líneas en blanco dentro llega partida en trozos de HTML y párrafos: se vuelve a juntar antes de leerla.
local function bloques(blocks)
  local out, n, cambiado = pandoc.Blocks {}, 1, false
  while n <= #blocks do
    local b = blocks[n]
    if b.t == 'RawBlock' and es_html(b) then
      cambiado = true
      local text, abiertas = b.text, cuenta(b.text, 'table')
      while abiertas > 0 and n < #blocks do
        n = n + 1
        local otro = blocks[n]
        if otro.t == 'RawBlock' and es_html(otro) then
          text = text .. '\n' .. otro.text
          abiertas = abiertas + cuenta(otro.text, 'table')
        else
          text = text .. '\n' .. pandoc.write(pandoc.Pandoc { otro }, 'html', { html_math_method = 'mathml' })
        end
      end
      out:extend(crudo(text) or {})
    else
      out:insert(b)
    end
    n = n + 1
  end
  return cambiado and out or nil
end

local PARES = {
  sub = pandoc.Subscript, sup = pandoc.Superscript, u = pandoc.Underline, ins = pandoc.Underline, s = pandoc.Strikeout,
  del = pandoc.Strikeout, strike = pandoc.Strikeout, b = pandoc.Strong, strong = pandoc.Strong, i = pandoc.Emph, em = pandoc.Emph,
  mark = function(c) return pandoc.Span(c, { class = 'mark' }) end,
  kbd = function(c) return pandoc.Code(stringify(c)) end,
  code = function(c) return pandoc.Code(stringify(c)) end,
}
PARES.tt, PARES.samp, PARES.cite, PARES.var = PARES.code, PARES.code, pandoc.Emph, pandoc.Emph

local function atributo(text, name)
  return text:match('[%s"\']' .. name .. '%s*=%s*"([^"]*)"') or text:match("[%s\"']" .. name .. "%s*=%s*'([^']*)'")
    or text:match('[%s"\']' .. name .. '%s*=%s*([^%s"\'>]+)')
end

local function en_linea(inlines)
  local hay = false
  for _, el in ipairs(inlines) do
    if el.t == 'RawInline' and es_html(el) or el.t == 'Str' and el.text:find('==', 1, true) then hay = true end
  end
  if not hay then return nil end
  local pila = { { content = pandoc.Inlines {} } }
  local function cerrar(hasta)
    while #pila > hasta do
      local top = table.remove(pila)
      pila[#pila].content:extend(top.crear and { top.crear(top.content) } or top.content)
    end
  end
  for _, el in ipairs(inlines) do
    if el.t == 'RawInline' and es_html(el) then
      local barra, tag = el.text:match('^<(/?)%s*([%a][%w:-]*)')
      tag = tag and tag:lower()
      if not tag then -- un comentario
      elseif barra == '/' then
        for k = #pila, 2, -1 do
          if pila[k].tag == tag then cerrar(k - 1) break end
        end
      elseif PARES[tag] then
        table.insert(pila, { tag = tag, crear = PARES[tag], content = pandoc.Inlines {} })
      elseif tag == 'a' and atributo(el.text, 'href') then
        local destino = atributo(el.text, 'href'):gsub('&amp;', '&')
        table.insert(pila, { tag = tag, crear = function(c) return pandoc.Link(c, destino) end, content = pandoc.Inlines {} })
      elseif not CONOCIDAS[tag] then
        pila[#pila].content:insert(pandoc.Str(el.text)) -- «<nombre>» o «<tu-usuario>»: texto, no una etiqueta
      elseif tag == 'li' then -- una lista dentro de una celda: un punto por línea
        local actual = pila[#pila].content
        if #actual > 0 and actual[#actual].t ~= 'LineBreak' then actual:insert(pandoc.LineBreak()) end
        actual:extend { pandoc.Str('•'), pandoc.Space() }
      else
        local leido = leer(el.text) -- <br>, <img …>; lo demás no deja nada
        if leido then pila[#pila].content:extend(pandoc.utils.blocks_to_inlines(leido)) end
      end
    else
      -- «==marcado==», de Obsidian y otros editores.
      local abre = el.t == 'Str' and el.text:match('^==([^=].*)$')
      local solo, cola = (abre or ''):match('^(.-[^=])==([%p]*)$')
      if solo then
        pila[#pila].content:insert(PARES.mark { pandoc.Str(solo) })
        if cola ~= '' then pila[#pila].content:insert(pandoc.Str(cola)) end
      elseif abre then
        table.insert(pila, { tag = '==', crear = PARES.mark, content = pandoc.Inlines { pandoc.Str(abre) }, marca = true })
      else
        local fin, resto = nil, nil
        if el.t == 'Str' and pila[#pila].marca then fin, resto = el.text:match('^(.-[^=])==([%p]*)$') end
        if fin then
          pila[#pila].content:insert(pandoc.Str(fin))
          pila[#pila].cerrada = true
          cerrar(#pila - 1)
          if resto ~= '' then pila[#pila].content:insert(pandoc.Str(resto)) end
        else
          pila[#pila].content:insert(el)
        end
      end
    end
  end
  -- Un «==» que no se cierra era texto.
  for k = 2, #pila do
    if pila[k].marca then
      pila[k].crear = nil
      pila[k].content[1] = pandoc.Str('==' .. pila[k].content[1].text)
    end
  end
  cerrar(1)
  return pila[1].content
end

-- Avisos de GitHub («> [!NOTE]») y de Obsidian («> [!info] Título»): una cita con el título en negrita.
local function aviso(el)
  local clase = el.classes[1]
  if #el.classes == 1 and avisos[clase] and el.content[1] and el.content[1].t == 'Div' and el.content[1].classes:includes('title') then
    el.content[1] = pandoc.Para { pandoc.Strong { pandoc.Str(avisos[clase]) } }
    return pandoc.BlockQuote(el.content)
  end
end

local function cita(el)
  local p = el.content[1]
  local first = p and p.t == 'Para' and p.content[1]
  local tipo = first and first.t == 'Str' and first.text:match('^%[!([%w-]+)%][+-]?$')
  if not tipo then return nil end
  local titulo, resto = pandoc.Inlines {}, pandoc.Inlines {}
  local salto = false
  for n = 2, #p.content do
    local i = p.content[n]
    if not salto and (i.t == 'SoftBreak' or i.t == 'LineBreak') then
      salto = true
    elseif not (i.t == 'Space' and #(salto and resto or titulo) == 0) then
      (salto and resto or titulo):insert(i)
    end
  end
  if #titulo == 0 then titulo:insert(pandoc.Str(avisos[tipo:lower()] or (tipo:sub(1, 1):upper() .. tipo:sub(2)))) end
  local out = pandoc.Blocks { pandoc.Para { pandoc.Strong(titulo) } }
  if #resto > 0 then out:insert(pandoc.Para(resto)) end
  for n = 2, #el.content do out:insert(el.content[n]) end
  return pandoc.BlockQuote(out)
end

-- «[[Nota]]» y «[[Nota|texto]]» de Obsidian apuntan a otra nota que aquí no existe: queda su texto. «![[foto.png]]» es una imagen.
local function wikilinks(inlines)
  local out, cambiado = pandoc.Inlines {}, false
  for _, el in ipairs(inlines) do
    if el.t == 'Link' and el.classes:includes('wikilink') then
      cambiado = true
      local antes = out[#out]
      local imagen = el.target:lower():match('%.(%a+)$')
      imagen = imagen and ({ png = 1, jpg = 1, jpeg = 1, gif = 1, webp = 1, bmp = 1, svg = 1, tif = 1, tiff = 1 })[imagen]
      if imagen and antes and antes.t == 'Str' and antes.text:sub(-1) == '!' then
        antes.text = antes.text:sub(1, -2)
        if antes.text == '' then out:remove() end
        local ancho = stringify(el.content):match('^(%d+)')
        out:insert(pandoc.Image({}, el.target, '', ancho and { width = ancho .. 'px' } or {}))
      else
        out:extend(el.content)
      end
    else
      out:insert(el)
    end
  end
  return cambiado and out or nil
end

local function predeterminado(meta, key, propia)
  if meta[propia] then
    if not meta[key] then meta[key] = meta[propia] end
    meta[propia] = nil
  end
end

function Pandoc(doc)
  predeterminado(doc.meta, 'lang', 'idioma-por-defecto')
  predeterminado(doc.meta, 'toc-title', 'indice-por-defecto')
  if doc.meta.lang and stringify(doc.meta.lang):lower():match('^es') then avisos = AVISOS.es end
  doc = doc:walk { Blocks = bloques }
  return doc:walk { Inlines = wikilinks }:walk { Inlines = en_linea, Div = aviso, BlockQuote = cita }
end
