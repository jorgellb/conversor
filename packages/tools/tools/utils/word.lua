-- Filtro de pandoc para docx-a-markdown y docx-a-html: lo que sale de un Word de verdad, limpio. «salida» (metadato que
-- pone documentos.py) dice para qué: gfm, commonmark, markdown o html.
local stringify = pandoc.utils.stringify
local salida = 'html'
local enlazados = {}

-- Word y Google Docs subrayan los enlaces a mano: «[<u>texto</u>](…)».
local function sin_subrayado(el)
  el.content = el.content:walk { Underline = function(u) return u.content end }
  return el
end

local function trozo(el)
  if el.classes:includes('mark') and (salida == 'gfm' or salida == 'commonmark') then
    local out = pandoc.Inlines { pandoc.RawInline('html', '<mark>') }
    out:extend(el.content)
    out:insert(pandoc.RawInline('html', '</mark>'))
    return out
  end
  -- Los marcadores que Word y Google Docs dejan por todas partes («_GoBack», «_heading=h.gjdgxs») solo hacen falta si algo
  -- enlaza a ellos.
  if #el.content == 0 and not enlazados[el.identifier] then return {} end
end

-- Cada punto de una lista de Word es un párrafo y salía con una línea en blanco entre punto y punto.
local function lista(el)
  for _, item in ipairs(el.content) do
    for n, b in ipairs(item) do
      if not (b.t == 'BulletList' or b.t == 'OrderedList' or (n == 1 and (b.t == 'Para' or b.t == 'Plain'))) then return nil end
    end
  end
  for n, item in ipairs(el.content) do
    if item[1] and item[1].t == 'Para' then item[1] = pandoc.Plain(item[1].content) end
    el.content[n] = item
  end
  return el
end

local CASILLAS = { ['☐'] = '☐', ['☒'] = '☒', ['☑'] = '☒', ['🗹'] = '☒', ['🗷'] = '☒' }

-- Las casillas de Word son párrafos («☐ Firmar»): seguidas, una lista de tareas.
local function tareas(blocks)
  local out = pandoc.Blocks {}
  local abierta = nil
  for _, b in ipairs(blocks) do
    local first = (b.t == 'Para' or b.t == 'Plain') and b.content[1] or nil
    local casilla = first and first.t == 'Str' and CASILLAS[first.text]
    if casilla and b.content[2] and b.content[2].t == 'Space' then
      b.content[1] = pandoc.Str(casilla)
      if not abierta then
        abierta = pandoc.BulletList {}
        out:insert(abierta)
      end
      abierta.content:insert { pandoc.Plain(b.content) }
      out[#out] = abierta
    else
      abierta = nil
      out:insert(b)
    end
  end
  return out
end

-- Markdown no tiene pies de imagen: la imagen y, debajo, su pie en cursiva, en lugar de una etiqueta <figure>.
local function figura(el)
  local out = el.content:walk { Plain = function(p) return pandoc.Para(p.content) end }
  local pie = pandoc.utils.blocks_to_inlines(el.caption.long)
  if #pie > 0 then out:insert(pandoc.Para { pandoc.Emph(pie) }) end
  return out
end

-- Los anchos de columna de Word solo servían para que las tablas en HTML llevaran un <colgroup> que nadie lee.
local function tabla(el)
  for n, spec in ipairs(el.colspecs) do el.colspecs[n] = { spec[1], nil } end
  return el
end

-- El alto fijo deforma las imágenes en el móvil, donde el ancho se recorta a la pantalla.
local function imagen(el)
  el.attributes.height = nil
  return el
end

-- El título, el subtítulo, el autor y la fecha del principio van a los metadatos, y un .md suelto no los lleva: el
-- documento perdía su título sin avisar.
local function portada(meta)
  local out = pandoc.Blocks {}
  if meta.title and stringify(meta.title) ~= '' then out:insert(pandoc.Header(1, meta.title)) end
  if meta.subtitle then out:insert(pandoc.Para { pandoc.Emph(pandoc.utils.type(meta.subtitle) == 'Inlines' and meta.subtitle or pandoc.Inlines(stringify(meta.subtitle))) }) end
  for _, key in ipairs { 'author', 'date' } do
    local value = meta[key]
    if value then
      for _, one in ipairs(pandoc.utils.type(value) == 'List' and value or { value }) do
        out:insert(pandoc.Para(pandoc.utils.type(one) == 'Inlines' and one or pandoc.Inlines(stringify(one))))
      end
    end
  end
  if meta.abstract then
    if pandoc.utils.type(meta.abstract) == 'Blocks' then out:extend(meta.abstract) else out:insert(pandoc.Para(meta.abstract)) end
  end
  return out
end

function Pandoc(doc)
  if doc.meta.salida then salida = stringify(doc.meta.salida) end
  doc.meta.salida = nil
  doc:walk { Link = function(el) if el.target:sub(1, 1) == '#' then enlazados[el.target:sub(2)] = true end end }
  local filtro = { Link = sin_subrayado, Span = trozo, BulletList = lista, OrderedList = lista }
  if salida == 'html' then
    filtro.Image = imagen
  else
    filtro.Figure, filtro.Table, filtro.Blocks = figura, tabla, tareas
    if salida ~= 'markdown' then filtro.SmallCaps = function(el) return el.content end end
  end
  doc = doc:walk(filtro)
  if salida ~= 'html' then
    local antes = portada(doc.meta)
    antes:extend(doc.blocks)
    doc.blocks = antes
    for _, key in ipairs { 'title', 'subtitle', 'author', 'date', 'abstract' } do doc.meta[key] = nil end
  end
  return doc
end
