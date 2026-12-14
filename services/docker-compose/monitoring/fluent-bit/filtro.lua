-- Filtro de Fluent Bit: decide qué sale del host y con qué campos. Falla cerrado:
-- un log de contenedor sin proyecto de Compose no se envía.
-- Pruebas: lua services/docker-compose/monitoring/fluent-bit/filtro_test.lua

-- Aplicaciones cuyos logs llevan datos personales: no salen del host. Se comparan con el
-- proyecto de Compose y, en journald, con la unidad y el identificador de syslog.
local EXCLUIDOS = { "^paperless", "^finextract", "^salud", "^facturas" }

local DESCARTAR = -1
local CAMBIAR = 2 -- cambia el registro y conserva la marca de tiempo

local function excluido(nombre)
  if type(nombre) ~= "string" then
    return false
  end
  local n = nombre:lower()
  for _, patron in ipairs(EXCLUIDOS) do
    if n:find(patron) then
      return true
    end
  end
  return false
end

-- Los patrones de Lua distinguen mayúsculas: cada letra pasa a [xX]
local function sin_mayusculas(patron)
  return (patron:gsub("%a", function(c)
    return "[" .. c:lower() .. c:upper() .. "]"
  end))
end

local CLAVES = {}
for _, clave in ipairs({ "api[_%-]?key", "token", "passkey", "password", "secret" }) do
  CLAVES[#CLAVES + 1] = sin_mayusculas(clave)
end

-- El valor sin comillas llega hasta un espacio o una comilla: mejor tapar de más
local function tapar_suelto(prefijo, valor)
  if valor:sub(1, 3) ~= "***" then
    return prefijo .. "***"
  end
end

local function tapar_clave(texto, clave)
  local nombre = clave .. "[\"']?%s*[=:]%s*"
  -- JSON escapado dentro del mensaje: \"token\":\"valor\"
  texto = texto:gsub("(" .. clave .. '\\"%s*[=:]%s*\\")(.-)(\\")', "%1***%3")
  -- Entre comillas: hasta la de cierre que no vaya precedida de \
  texto = texto:gsub("(" .. nombre .. '")(.-[^\\])"', '%1***"')
  texto = texto:gsub("(" .. nombre .. "')(.-[^\\])'", "%1***'")
  -- Parámetro de una URL: termina en &, para conservar el resto de la consulta
  texto = texto:gsub("([?&][%w_%-]-" .. clave .. "=)([^&%s\"']+)", "%1***")
  -- El resto, incluida una comilla sin cerrar
  return (texto:gsub("(" .. nombre .. "[\"']?)([^%s\"']+)", function(prefijo, valor)
    if valor:sub(1, 4) == "***&" then
      return nil
    end
    return tapar_suelto(prefijo, valor)
  end))
end

local function enmascarar(texto)
  for _, clave in ipairs(CLAVES) do
    texto = tapar_clave(texto, clave)
  end
  -- Cabeceras de autorización
  texto = texto:gsub("(" .. sin_mayusculas("bearer") .. "%s+)[%w%._%-%+/=]+", "%1***")
  texto = texto:gsub("(" .. sin_mayusculas("authorization") .. "[\"']?%s*[=:]%s*[\"']?"
    .. sin_mayusculas("basic") .. "%s+)[%w%+/=]+", "%1***")
  -- Credenciales dentro de una URL
  texto = texto:gsub("(://[^/%s:@]+:)[^/%s@]+(@)", "%1***%2")
  -- Segmentos hexadecimales largos en rutas (passkeys de trackers)
  texto = texto:gsub("/(%x+)", function(h)
    if #h >= 24 then
      return "/***"
    end
  end)
  return texto
end

local function equipo()
  return os.getenv("HOST_NAME") or "desconocido"
end

local function contenedor(record)
  local attrs = record["attrs"]
  local proyecto = type(attrs) == "table" and attrs["com.docker.compose.project"] or nil
  if type(proyecto) ~= "string" or proyecto == "" or excluido(proyecto) then
    return nil
  end
  local mensaje = record["log"]
  if type(mensaje) ~= "string" then
    return nil
  end
  return {
    _msg = enmascarar((mensaje:gsub("\n$", ""))),
    host = equipo(),
    source = "docker",
    project = proyecto,
    service = attrs["com.docker.compose.service"],
    stream = record["stream"],
  }
end

local function journal(record)
  local unidad = record["_SYSTEMD_UNIT"]
  local identificador = record["SYSLOG_IDENTIFIER"]
  if excluido(unidad) or excluido(identificador) then
    return nil
  end
  local mensaje = record["MESSAGE"]
  if type(mensaje) ~= "string" then
    return nil
  end
  -- Lista de campos permitidos: _CMDLINE y compañía pueden llevar secretos
  return {
    _msg = enmascarar(mensaje),
    host = equipo(),
    source = "journal",
    unit = unidad,
    identifier = identificador,
    priority = record["PRIORITY"],
  }
end

function filtrar(tag, timestamp, record)
  local limpio
  if tag:sub(1, 7) == "docker." then
    limpio = contenedor(record)
  elseif tag == "journal" then
    limpio = journal(record)
  end
  if limpio == nil then
    return DESCARTAR, 0, 0
  end
  return CAMBIAR, timestamp, limpio
end
