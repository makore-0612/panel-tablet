# PLAN.md — Panel de control táctil (tablet Nyx Vox → PC)

> Plan para construir con Claude Code. Léelo completo antes de escribir código y ve por fases. Al terminar cada fase, detente para que Ángel pruebe en la tablet real.

## 1. Objetivo

Convertir una tablet vieja en un **panel de control táctil** para la PC de escritorio. La tablet va conectada por cable, frente al teclado y debajo de los monitores. La PC corre un servidor en Python que hace todo el trabajo, y la tablet solo muestra una página web en pantalla completa y manda toques.

No es un monitor extendido: la tablet no recibe video. Es un "Stream Deck" casero con trackpad, música, monitoreo, terminal y herramientas de trabajo.

## 2. Hardware y restricciones (leer antes de decidir nada)

### Tablet
- **Modelo:** Nyx Vox (Telcel), 7", 1024×600, CPU dual core 1.3 GHz.
- **Sistema:** Android 4.2.2 (API 17), kernel 3.4.5, build `VOX_AMXNYX_V001R`.
- **Navegador:** el de fábrica es demasiado viejo. Usar **Firefox para Android 68** (Fennec), la última rama que soportaba Android 4.1+ (verificar el APK antes de instalar).
- **Consecuencias para el frontend:**
  - Usar JavaScript simple (ES2017 como máximo), **sin bundlers, sin frameworks pesados, sin módulos ES nativos** (`<script type="module">`). Archivos `.js` planos.
  - CSS con flexbox o grid está bien. Nada de `backdrop-filter`, sombras pesadas ni animaciones continuas.
  - Las gráficas van en `<canvas>` dibujadas a mano o con una librería mínima (uPlot sirve si funciona en FF68). Nada de Chart.js ni Plotly.
  - Botones grandes, con un objetivo táctil de al menos 64 px. La pantalla mide 7".
  - Actualizar la UI a 1–2 Hz como máximo, salvo el trackpad.
- **`adb reverse` NO existe en Android 4.2**, porque requiere Android 5. La tablet tiene que alcanzar a la PC por red (ver §4).

### PC
- **Sistema:** tipo Windows (una build no original llamada "WinterOS"). Tratarlo como Windows 10/11 y verificar al inicio qué versión reporta `platform.version()` y si están PowerShell y las APIs WinRT.
- **Hardware:** Ryzen 7 1700X, **NVIDIA GTX 1070**, 32 GB de RAM.
- **Varios monitores.** El brillo de los monitores **no** se controla (Ángel lo descartó).
- Puede que Ángel cambie de PC pronto (i5-8600K + GTX 1080 Ti). Todo lo que dependa de la máquina va en `config.yaml`, nada fijo en el código.
- **Audio:** la bocina se conecta por **Bluetooth** porque su cable está dañado. El cambio de salida de audio es una función importante.

## 3. Arquitectura

```
┌──────────── PC (Windows) ─────────────┐        ┌──── Tablet (FF68) ────┐
│ FastAPI + Uvicorn                      │  HTTP  │ index.html (SPA plana) │
│  ├─ /            → estáticos           │◀──────▶│  pestañas + canvas     │
│  ├─ /ws          → WebSocket eventos   │   WS   │  trackpad (touch)      │
│  ├─ /ws/term     → terminal (pywinpty) │        └────────────────────────┘
│  └─ servicios/   → media, sistema,     │
│      ventanas, git, portapapeles…      │
└────────────────────────────────────────┘
```

- **Un solo WebSocket principal** (`/ws`) con mensajes JSON del tipo `{"tipo": "...", "datos": {...}}`.
  - Del servidor a la tablet: estado periódico (sistema, música, pomodoro) y avisos.
  - De la tablet al servidor: acciones (`media.play`, `trackpad.move`, `lanzar.app`…).
- **WebSocket aparte** para la terminal (`/ws/term`), con flujo de bytes.
- Los servicios son módulos independientes que registran sus acciones en un despachador. Agregar una función nueva no debe tocar el núcleo.

### Estructura del repo
```
panel-tablet/
├── PLAN.md
├── README.md
├── config.example.yaml      # copiar a config.yaml (este va en .gitignore)
├── requirements.txt
├── servidor/
│   ├── main.py              # app FastAPI, montaje de rutas
│   ├── config.py            # carga y valida config.yaml
│   ├── seguridad.py         # token, lista de IPs permitidas
│   ├── despachador.py       # registro acción → función
│   └── servicios/
│       ├── media.py         # ahora suena, play/pausa, volumen por app
│       ├── audio.py         # dispositivos de salida, micrófono
│       ├── sistema.py       # CPU, RAM, disco, red, GPU
│       ├── vigilante.py     # avisa cuando termina un proceso o log
│       ├── entrada.py       # trackpad, teclado, atajos (pynput)
│       ├── ventanas.py      # mover ventanas, escritorios, energía
│       ├── trabajo.py       # lanzadores, comandos guardados, git
│       ├── portapapeles.py  # historial
│       ├── notas.py         # notas rápidas, snippets
│       ├── tiempo.py        # pomodoro, entregas, clima
│       └── terminal.py      # pywinpty ↔ websocket
├── web/
│   ├── index.html
│   ├── css/panel.css
│   └── js/ (app.js, ws.js, trackpad.js, graficas.js, pestanas/*.js)
├── datos/                   # notas.json, entregas.json, historial (en .gitignore)
└── tests/
```

## 4. Conexión tablet ↔ PC

**Primera opción: anclaje USB (USB tethering)**
1. Conectar el cable y en la tablet ir a Ajustes → Más → Anclaje a red → Anclaje USB.
2. Windows crea un adaptador RNDIS. Normalmente la tablet queda en `192.168.42.129` y la PC recibe una IP `192.168.42.x`.
3. La tablet abre `http://<ip-de-la-PC-en-ese-adaptador>:8765`.
4. **Ojo:** Windows podría intentar mandar el tráfico de internet por la tablet. Subir la métrica de ese adaptador (`Set-NetIPInterface -InterfaceMetric 9999`) o confirmar que la tablet no tiene datos. Documentar esto en el README.
5. Ventaja extra: la tablet se carga con el mismo cable.

**Respaldo: WiFi local.** Es el mismo servidor; solo cambia la IP.

El servidor imprime al arrancar las URLs disponibles por interfaz y, si se puede, genera un QR en terminal (aunque la cámara de la tablet es mala; teclear la URL una vez y guardarla en favoritos está bien).

## 5. Seguridad (no negociable)

El servidor controla teclado, mouse y **una terminal**. Mal configurado, cualquiera en la red puede manejar la PC.
- Escuchar solo en las interfaces listadas en `config.yaml`, nunca en `0.0.0.0` por defecto.
- **Token** largo en `config.yaml`. La tablet lo guarda la primera vez (`localStorage` dentro de `try/catch`) y lo manda en cada conexión WS. Sin token, la conexión se cierra.
- Lista de IPs permitidas, opcional y activada por defecto con la IP de la tablet.
- Los lanzadores y comandos guardados salen **solo** de `config.yaml`. La tablet manda un id, nunca un comando libre (la terminal es la única excepción, y se puede desactivar con `terminal.habilitada: false`).
- Las acciones de energía (apagar, suspender, bloquear) piden confirmación en la UI: mantener presionado 1 segundo.
- Agregar una regla de firewall de Windows limitada a la subred del anclaje USB. Documentar el comando.

## 6. Funcionalidades por pestaña

La UI tiene una barra de pestañas fija abajo con iconos grandes: **Música · Trackpad · Sistema · Trabajo · Terminal · Más**. Arriba hay una franja delgada fija con la hora, un indicador de micrófono (rojo si está activo) y el estado de conexión.

### 6.1 Música
- **Ahora suena:** título, artista, carátula y progreso. Se obtienen con las Global System Media Transport Controls de Windows (paquete `winsdk` o `winrt-Windows.Media.Control`). Funciona con Spotify, navegador, etc. Si la API no existe en WinterOS, caer a solo teclas multimedia.
- Botones de anterior, play/pausa y siguiente (vía SMTC; respaldo con teclas multimedia de `pynput`).
- **Mezclador por app** con `pycaw`: un deslizador por sesión de audio activa, más el volumen maestro y el silencio.
- **Salida de audio:** lista de dispositivos (bocina Bluetooth, audífonos, etc.) y un toque para cambiar la predeterminada. `pycaw` no cambia el dispositivo predeterminado de forma fiable, así que usar la CLI `svcl.exe` de NirSoft o el módulo `AudioDeviceCmdlets` de PowerShell (decidir en la fase 2 cuál funciona en WinterOS; ruta configurable).
- Si la bocina Bluetooth no aparece, mostrar un aviso claro en vez de fallar en silencio.

### 6.2 Trackpad
- Área grande que ocupa toda la pestaña.
- Un dedo mueve el cursor con **aceleración** (curva configurable).
- Toque = clic izquierdo, toque con dos dedos = clic derecho, dos dedos arrastrando = scroll, doble toque y mantener = arrastrar.
- Los eventos se agrupan en el cliente cada 16 ms (`requestAnimationFrame`) y se mandan los deltas sumados para no saturar el WebSocket.
- Botón de **teclado**: abre un `<input>` que provoca el teclado de Android y manda el texto escrito, más una fila de teclas especiales (Esc, Tab, Ctrl, Alt, Win, flechas, Enter).
- Esta es la parte más sensible a la latencia: medir el ida y vuelta en la fase 2 y ajustar.

### 6.3 Sistema
- CPU (total y por núcleo, como barras), RAM, disco, red de subida y bajada. Todo con `psutil`.
- **GPU** con `pynvml`: uso, VRAM y temperatura de la GTX 1070.
- Temperatura de CPU: Windows no la expone fácil, así que va como **opcional**, leída de LibreHardwareMonitor (su servidor web o WMI) si está instalado. Si no, se oculta la tarjeta.
- Mini gráficas de los últimos 60 s en `<canvas>`. El historial lo guarda el servidor; la tablet solo dibuja.
- **Vigilante de procesos:**
  - Elegir un proceso de la lista (o un PID o un nombre) y avisar en la tablet cuando termine, con un destello de pantalla y un sonido corto.
  - Vigilar un archivo de log: mostrar sus últimas N líneas y, de forma opcional, una regex para extraer una métrica (por ejemplo `epoch (\d+).*loss ([\d.]+)`) y graficarla. Sirve para entrenamientos de modelos.

### 6.4 Trabajo
- **Lanzadores** definidos en config: VS Code en un proyecto concreto, Jupyter en una carpeta, el repo en GitHub (abre el navegador de la PC), carpetas, apps.
- **Comandos guardados:** activar un entorno o levantar un servidor. Se ejecutan en segundo plano y la salida se ve en un panel.
- **Git:** para los repos listados en config, mostrar rama, archivos modificados y commits adelantados o atrasados, con botones de `pull` y `fetch`. No hay `push` ni `commit` desde la tablet (eso se hace desde la PC).
- **Snippets:** botones que escriben texto frecuente (nombre completo, correo, plantillas de código). Se pega vía portapapeles más Ctrl+V para que respete acentos.
- **Historial del portapapeles:** el servidor revisa el portapapeles de la PC (`pyperclip`, cada ~1 s), guarda los últimos 30 textos y con un toque se vuelven a copiar y pegar. Opción para pausar el historial y no guardar contraseñas.
- **Notas rápidas:** área de texto que se guarda en `datos/notas.json`.

### 6.5 Terminal
- `xterm.js` en el cliente (verificar qué versión corre en FF68; probablemente la 4.x) y `pywinpty` en el servidor (PowerShell por defecto; el shell es configurable).
- Ajustar el tamaño a la pantalla; fuente monoespaciada de 14–16 px.
- Fila de teclas extra (Ctrl+C, Tab, flechas, Esc) porque el teclado de Android no las tiene.
- Se puede desactivar desde config (ver §5).

### 6.6 Más (ventanas, tiempo y extras)
- **Ventanas:**
  - Mandar la ventana activa al monitor izquierdo o derecho (Win+Shift+←/→), minimizar todo (Win+D) y cambiar de escritorio virtual (Win+Ctrl+←/→). Todo con `pynput`.
  - Bloquear, suspender, reiniciar y apagar, con confirmación.
- **Micrófono:** botón grande para silenciar o activar el micrófono predeterminado (`pycaw`), sincronizado con el indicador de la barra superior.
- **Pomodoro:** 25/5 configurable, barra grande y aviso al terminar. Su estado vive en el servidor para que no se pierda si la tablet se recarga.
- **Entregas:** `datos/entregas.json` (materia, título, fecha) con cuenta regresiva, ordenadas por fecha y en rojo las de menos de 48 h.
- **Clima:** Open-Meteo (no necesita API key). El servidor consulta cada 30 min; la ubicación va en config.
- **Pantalla de descanso:** tras X minutos sin tocar, poner un reloj grande con fondo oscuro. Opcional: el cielo estrellado de esa noche, con las posiciones de estrellas brillantes calculadas en la PC (`skyfield` o un catálogo con cálculo simple) y mandadas como lista de puntos para que la tablet solo dibuje en canvas. Un toque la despierta.

## 7. Configuración (`config.example.yaml`)

```yaml
servidor:
  puerto: 8765
  interfaces: ["192.168.42.10"]   # IP de la PC en el anclaje USB (y/o la LAN)
  token: "CAMBIAR-por-algo-largo"
  ips_permitidas: ["192.168.42.129"]

terminal:
  habilitada: true
  shell: "powershell.exe"

audio:
  herramienta_salida: "svcl"       # svcl | powershell
  ruta_svcl: "C:/herramientas/svcl.exe"

lanzadores:
  - id: vscode_tesela
    nombre: "VS Code · Tesela"
    comando: ["code", "C:/Users/angel/proyectos/tesela"]
  - id: jupyter
    nombre: "Jupyter"
    comando: ["jupyter", "lab", "--notebook-dir=C:/Users/angel/escuela"]

comandos_guardados: []
repos_git: []
snippets:
  - nombre: "Nombre completo"
    texto: "Zamora Antiga Ángel Javier"

clima:
  latitud: 19.35
  longitud: -99.16

pantalla_descanso:
  minutos: 5
  cielo_estrellado: true
```

## 8. Convenciones de código

- Python 3.11+, con tipado en todas las firmas.
- **Docstrings en español** con este formato (lo pide Ángel):

```python
def mover_cursor(dx: float, dy: float, aceleracion: float = 1.5) -> None:
    """
    Mueve el cursor de la PC aplicando una curva de aceleración.

    inputs:
    ----------
    dx (float): desplazamiento horizontal crudo recibido de la tablet.
    dy (float): desplazamiento vertical crudo recibido de la tablet.
    aceleracion (float): exponente de la curva de aceleración.

    outputs
    ----------
    None: no regresa nada; mueve el cursor como efecto secundario.
    """
```

- Cada servicio debe **degradar con gracia**: si falta una librería o una API de Windows, registra un aviso, la tarjeta correspondiente aparece como "no disponible" y el resto sigue funcionando.
- Usar `logging`, no `print`.
- El frontend va en archivos JS planos con nombres en español, sin pasos de compilación.

## 9. Fases

Al final de cada fase: correr `pytest`, probar en Firefox de escritorio a 1024×600 y **parar para que Ángel lo pruebe en la tablet real**.

**Fase 0 · Preparar la tablet (manual, la hace Ángel con guía del README)**
- [ ] Revisar que la batería no esté inflada. Si lo está, no dejarla cargando permanentemente.
- [ ] Restablecer de fábrica y desactivar apps de Telcel.
- [ ] Instalar Firefox 68 por APK (habilitar "Orígenes desconocidos").
- [ ] Activar Opciones de desarrollador → "Pantalla activa" (no se apaga mientras carga).
- [ ] Probar el anclaje USB y anotar las IPs.

**Fase 1 · Esqueleto y conexión**
- [ ] Repo, `requirements.txt`, carga y validación de config.
- [ ] FastAPI que sirve `web/` y un `/ws` con token.
- [ ] UI con barra de pestañas vacías, franja superior y reconexión automática del WS (con indicador).
- [ ] Endpoint `/ping` y medición de latencia mostrada en la UI.
- [ ] README con el arranque y la configuración del anclaje USB y el firewall.
- ✅ **Criterio:** la tablet abre el panel, se conecta y muestra una latencia estable.

**Fase 2 · Música, audio y trackpad**
- [ ] Ahora suena + controles (SMTC, con respaldo de teclas multimedia).
- [ ] Mezclador por app y volumen maestro.
- [ ] Cambio de salida de audio (probar svcl vs PowerShell en WinterOS).
- [ ] Silenciar micrófono + indicador.
- [ ] Trackpad completo + teclado virtual.
- ✅ **Criterio:** el trackpad se siente usable (latencia baja) y se puede pasar el audio a la bocina Bluetooth desde la tablet.

**Fase 3 · Sistema y vigilante**
- [ ] Métricas con psutil + pynvml, historial de 60 s y gráficas en canvas.
- [ ] Temperatura de CPU opcional.
- [ ] Vigilante de procesos y de logs con regex.

**Fase 4 · Trabajo**
- [ ] Lanzadores y comandos guardados.
- [ ] Estado de git.
- [ ] Snippets, historial del portapapeles y notas.

**Fase 5 · Terminal**
- [ ] xterm.js + pywinpty, teclas extra y opción para desactivarla.

**Fase 6 · Más y pulido**
- [ ] Ventanas y energía.
- [ ] Pomodoro, entregas y clima.
- [ ] Pantalla de descanso (reloj y, opcionalmente, cielo estrellado).
- [ ] Arranque automático del servidor al iniciar sesión (Programador de tareas), documentado.
- [ ] Revisión de rendimiento en la tablet: si algo va lento, simplificarlo.

## 10. Fuera de alcance

- Brillo de los monitores.
- Usar la tablet como monitor extendido (no tiene entrada de video).
- Acceso desde fuera de la casa o por internet.
- Apps nativas de Android: todo va por el navegador.

## 11. Riesgos y dudas a resolver temprano

1. **¿FF68 instala y corre bien en la Vox?** Si no, probar Firefox 56–60 o un WebView mínimo. Esto bloquea todo lo demás, así que se verifica en la fase 0.
2. **¿WinterOS tiene SMTC, WinRT y PowerShell completos?** Al ser una build modificada, puede faltar algo. Lo detecta la fase 2, y para eso está la degradación con gracia.
3. **Latencia del trackpad** a través del anclaje USB en una CPU tan lenta.
4. **La batería** tras años sin uso: vigilar que no se caliente ni se infle.
