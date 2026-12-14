-- Pruebas del filtro, sin Fluent Bit: lua filtro_test.lua
local carpeta = arg[0]:match("^(.*/)") or "./"
dofile(carpeta .. "filtro.lua")

local fallos, total = 0, 0
local function comprobar(nombre, condicion)
  total = total + 1
  if not condicion then
    fallos = fallos + 1
    print("FALLA: " .. nombre)
  end
end

local function docker(proyecto, mensaje)
  local attrs = proyecto and { ["com.docker.compose.project"] = proyecto } or nil
  return filtrar("docker.x", 0, { log = mensaje or "hola\n", attrs = attrs, stream = "stdout" })
end

local function journal(campos)
  return filtrar("journal", 0, campos)
end

-- Exclusiones
comprobar("contenedor normal sale", docker("grafana") == 2)
comprobar("paperless no sale", docker("paperless") == -1)
comprobar("paperless-ngx no sale", docker("Paperless-ngx") == -1)
comprobar("finextract no sale", docker("finextract") == -1)
comprobar("finextract-demo no sale", docker("finextract-demo") == -1)
comprobar("salud no sale", docker("salud") == -1)
comprobar("sin proyecto no sale", docker(nil) == -1)
comprobar("proyecto vacío no sale", docker("") == -1)
comprobar("unidad de facturas-sync no sale",
  journal({ MESSAGE = "x", _SYSTEMD_UNIT = "facturas-sync.service" }) == -1)
comprobar("unidad de finextract no sale",
  journal({ MESSAGE = "x", _SYSTEMD_UNIT = "finextract-vigilar.service" }) == -1)
comprobar("unidad de paperless no sale",
  journal({ MESSAGE = "x", _SYSTEMD_UNIT = "paperless-export.service" }) == -1)
comprobar("identificador excluido no sale",
  journal({ MESSAGE = "x", SYSLOG_IDENTIFIER = "paperless-export" }) == -1)
comprobar("etiqueta desconocida no sale", filtrar("otra", 0, { MESSAGE = "x" }) == -1)

-- Solo los campos permitidos
local _, _, r = journal({ MESSAGE = "ok", _CMDLINE = "cmd --token=abc", _SYSTEMD_UNIT = "ssh.service" })
comprobar("journal sin _CMDLINE", r._CMDLINE == nil and r._msg == "ok" and r.unit == "ssh.service")
_, _, r = docker("grafana", "linea\n")
comprobar("docker sin attrs ni salto final", r.attrs == nil and r._msg == "linea" and r.project == "grafana")

-- Enmascarado: el secreto no puede quedar en la salida
for _, caso in ipairs({
  "GET /api?apikey=SECRETO123&x=1",
  "GET /api?ApiKey=SECRETO123",
  "api_key: SECRETO123",
  "API-KEY=SECRETO123",
  '{"token": "SECRETO123"}',
  "X-Emby-Token: SECRETO123",
  "passkey=SECRETO123",
  "password=SECRETO123",
  "client_secret=SECRETO123",
  "Authorization: Bearer SECRETO123",
  "Authorization: Basic SECRETO123",
  "http://usuario:SECRETO123@10.0.0.1/ruta",
  'password="abc SECRETO123"',
  "password='abc SECRETO123'",
  "PASSWORD=ab,SECRETO123",
  "PASSWORD=ab;SECRETO123",
  "password=ab&SECRETO123",
  '{\\"token\\":\\"SECRETO123\\"}',
  '{"password": "ab\\"SECRETO123"}',
  'password="SECRETO123',
}) do
  local _, _, s = docker("grafana", caso)
  comprobar("enmascara " .. caso, not s._msg:find("SECRETO123", 1, true))
end
local _, _, t = docker("grafana", "announce http://tracker/0123456789abcdef0123456789abcdef/announce")
comprobar("enmascara passkey en la ruta", not t._msg:find("0123456789abcdef", 1, true))

-- En una URL solo se tapa el parámetro, no el resto de la consulta
local _, _, u = docker("grafana", "GET /api?apikey=SECRETO123&page=2")
comprobar("conserva el resto de la URL", u._msg == "GET /api?apikey=***&page=2")

-- Lo que hace falta para las alertas no se toca
for _, caso in ipairs({
  "Failed password for root from 10.0.5.50 port 5022 ssh2",
  "Accepted publickey for root from 10.0.5.50 port 5022 ssh2: ED25519 SHA256:abcdEFGH",
  "GET /dashboards/abcdef 200",
}) do
  local _, _, s = journal({ MESSAGE = caso })
  comprobar("no cambia " .. caso, s._msg == caso)
end

print(string.format("%d pruebas, %d fallos", total, fallos))
os.exit(fallos == 0 and 0 or 1)
