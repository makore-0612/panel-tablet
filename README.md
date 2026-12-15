# panel-tablet

Enlace de una Nyx Vox como panel de control a una computadora de escritorio.

La PC corre un servidor en Python (FastAPI) que hace todo el trabajo. La tablet solo abre una página web en Firefox, en pantalla completa, y manda toques. El plan completo está en [PLAN.md](PLAN.md).

**Estado:** fase 6: las seis fases del plan están completas. Funcionan la conexión y estas pestañas:
- **Música:** ahora suena, controles, micrófono, salida de audio y mezclador por app.
- **Trackpad:** mouse, scroll y teclado.
- **Sistema:** métricas con gráficas de 60 s y vigilante de procesos y logs.
- **Trabajo:** lanzadores, comandos guardados, git, snippets, historial del portapapeles y notas.
- **Terminal:** PowerShell de la PC con teclas extra.
- **Más:** ventanas, energía, micrófono, pomodoro, entregas y clima.
- **Pantalla de descanso:** reloj y el cielo estrellado de esta noche.

## Requisitos

- **PC:** Windows 10/11 y Python 3.11 o más nuevo.
- **Tablet:** Android 4.2 con Firefox 68 para Android (APK `fennec-68.x.multi.android-arm.apk` de archive.mozilla.org).

## Instalación (PC)

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
copy config.example.yaml config.yaml
```

Después genera un token y pégalo en `servidor.token` dentro de `config.yaml`:

```powershell
python -c "import secrets; print(secrets.token_hex(12))"
```

Son 24 caracteres hexadecimales: suficiente para una red local y fáciles de teclear en la tablet. `config.yaml` no se sube a git.

## Arranque

```powershell
.\.venv\Scripts\python.exe -m servidor
```

Al arrancar imprime las URL donde escucha, por ejemplo:

```
Panel v1.0.0. Abre en la tablet:
    http://192.168.42.42:8765   (Ethernet 2)
    http://127.0.0.1:8765   (Loopback Pseudo-Interface 1)
```

Opciones:
- `--config ruta.yaml` usa otro archivo de configuración.
- `-v` activa el log detallado.
- `--log archivo` escribe también el log en ese archivo. Rota a 1 MB y guarda 3.
- `--esperar-red`: si todavía no existe ninguna interfaz de `servidor.interfaces`, espera en vez de salir.

Si después de arrancar aparece, desaparece o cambia de IP una interfaz configurada, el servidor vuelve a abrir sus sockets solo. Lo revisa cada 5 s. Por ejemplo, al conectar la tablet por USB después de arrancar. La tablet se reconecta sola.

### Arranque automático al iniciar sesión

```powershell
powershell -ExecutionPolicy Bypass -File scripts\instalar_arranque.ps1
```

Registra la tarea **Panel tablet** en el Programador de tareas, solo para tu usuario y sin permisos de administrador.
- Corre `.venv\Scripts\pythonw.exe -m servidor --esperar-red --log datos\servidor.log`, sin ventana.
- Si se cae, Windows lo reinicia hasta 3 veces.

Comandos útiles:
- Arrancarlo ya, sin cerrar sesión: `Start-ScheduledTask -TaskName 'Panel tablet'`.
- Ver qué pasa: `Get-Content datos\servidor.log -Tail 30 -Wait`.
- Quitarlo: `powershell -ExecutionPolicy Bypass -File scripts\quitar_arranque.ps1`.

Mientras la tarea esté corriendo, no arranques otro servidor a mano: el puerto estaría ocupado.

## Conexión por anclaje USB

La tablet no tiene `adb reverse` (es Android 4.2), así que se conecta a la PC por red. El cable USB funciona como red y además carga la tablet.

1. Conecta la tablet a un puerto trasero de la PC con un cable de datos.
2. **No toques "Activar el almacenamiento USB"** si aparece. Si lo activas, el anclaje no funciona.
3. En la tablet ve a **Ajustes → Más… → Anclaje a red y zona portátil → Anclaje a red USB**.
4. Windows instala solo el driver RNDIS ("Remote NDIS based Internet Sharing Device") y crea un adaptador nuevo, normalmente **Ethernet 2**:
   - La tablet queda en `192.168.42.129`.
   - La PC recibe una IP `192.168.42.x` que **puede cambiar** cada vez que reconectas. Por eso `servidor.interfaces` usa la red `192.168.42.0/24` y no una IP fija.

**Si la PC no ve la tablet** (no aparece nada en `ipconfig`): reinicia la tablet con el cable desconectado, conéctala y vuelve a activar el anclaje. Si sigue sin aparecer, cambia de cable o de puerto. Para diagnosticar:

```powershell
Get-PnpDevice -InstanceId 'USB\VID_0BB4*' | Select-Object Status, Present, FriendlyName
```

### Que el internet de la PC no se vaya por la tablet

Windows puede intentar mandar tu tráfico por el adaptador de la tablet. Para evitarlo, en **PowerShell como administrador**:

```powershell
Set-NetIPInterface -InterfaceAlias 'Ethernet 2' -InterfaceMetric 9999
```

Para comprobarlo, `Find-NetRoute -RemoteIPAddress 1.1.1.1` debe mostrar tu adaptador normal y no `Ethernet 2`.

### Firewall

Si el firewall bloquea la tablet, crea una regla que solo admita la red del anclaje (PowerShell como administrador):

```powershell
New-NetFirewallRule -DisplayName "Panel tablet (anclaje USB)" -Direction Inbound -Action Allow `
  -Protocol TCP -LocalPort 8765 -RemoteAddress 192.168.42.0/24 -Profile Any
```

### Respaldo: WiFi

Funciona igual por WiFi; solo cambia la IP. En `config.yaml`:
- Agrega la red de tu casa a `servidor.interfaces` (por ejemplo `192.168.100.0/24`).
- Agrega la IP de la tablet en esa red a `servidor.ips_permitidas`.

## Primera vez en la tablet

1. Abre Firefox y entra a la URL que imprimió el servidor, por ejemplo `http://192.168.42.42:8765`.
2. Escribe el token de `config.yaml`. Se guarda en la tablet y no se vuelve a pedir.
3. Guarda la página en favoritos. Si la IP de la PC cambia, tendrás que corregir la URL.
4. Toca la pantalla una vez y entra en pantalla completa.

Para cambiar el token después, usa **Más → Cambiar token**.

Arriba se ven:
- la hora, que sale de la PC aunque el reloj de la tablet esté mal;
- el indicador del micrófono, que funciona a partir de la fase 2;
- el estado de la conexión y la latencia de ida y vuelta.

Si se pierde la conexión, el panel se reconecta solo.

## Música y audio

- **Ahora suena:** sale de las Global System Media Transport Controls de Windows (SMTC). Funciona con Spotify, navegadores y cualquier app que aparezca en el control de medios de Windows.
  - Los botones ⏮ ⏯ ⏭ usan SMTC. Si la app no responde, se usan las teclas multimedia.
- **Salida de audio:** se cambia con `pycaw`, a través de la interfaz `IPolicyConfig` de Windows, sin herramientas externas. Se descartaron `svcl.exe` y `AudioDeviceCmdlets`.
  - Solo se listan las salidas conectadas.
  - Si pones parte del nombre de tu bocina en `audio.bocina` (por ejemplo `"Hisense"`) y no está conectada, aparece atenuada al final de la lista. Una bocina Bluetooth apagada no se puede elegir: hay que encenderla y conectarla desde Windows.
- **Mezclador:** muestra el volumen maestro y un deslizador por app. Si una app tiene varias sesiones, como Chrome, se juntan en una sola fila. El botón **M** silencia.
- **Micrófono:** el botón grande lo silencia o lo activa. El icono de arriba se pone **rojo cuando el micrófono está encendido**.

Nota técnica: `comtypes` (que usa `pycaw`) dejaba el hilo principal en modo STA de COM, y en STA las llamadas async de WinRT (SMTC) nunca terminaban. Por eso `servidor/__init__.py` fija `sys.coinit_flags = 0` (MTA) antes de importar cualquier cosa.

## Trackpad

| Gesto | Acción |
|---|---|
| 1 dedo moviendo | mueve el cursor (con aceleración) |
| toque | clic izquierdo |
| doble toque | doble clic |
| doble toque y arrastra | arrastrar (mantiene el botón izquierdo) |
| toque con 2 dedos | clic derecho |
| 2 dedos moviendo | scroll |

- Los botones **IZQ** y **DER** se pueden mantener presionados para arrastrar con otro dedo.
- **Teclado** abre el teclado de Android y una fila de teclas especiales: Esc, Tab, ←↑↓→, Borrar y Enter.
  - Ctrl, Alt, Shift y Win se quedan activos para la siguiente tecla. Por ejemplo, Ctrl y luego `c` manda Ctrl+C.
  - El texto se escribe con eventos Unicode, así que respeta acentos y ñ.

Se ajusta en `config.yaml`, sección `entrada`:
- `sensibilidad`: velocidad base del cursor.
- `aceleracion`: 1 = sin aceleración.
- `scroll_px_por_paso`: cuántos px de dedo equivalen a un paso de la rueda.
- `scroll_natural`: dirección del scroll.

Si la tablet se desconecta a media arrastrada, el servidor suelta el botón solo.

**Tamaño de pantalla:** Firefox en la Vox escala las páginas 1.6× por su densidad de pantalla. Por eso `index.html` fija `width=1024` en el viewport: el diseño mide exactamente 1024×600 y cada px del diseño es un px real de la pantalla. Al conectarse, el servidor registra en el log el tamaño que reporta la tablet.

## Sistema

La pestaña tiene dos vistas: **Monitor** y **Vigilante**.

### Monitor

Seis tarjetas con el valor actual y una gráfica de los últimos 60 s:
- **CPU**: total y una barra por hilo.
- **RAM**.
- **GPU**: uso, VRAM, ventilador y consumo. Solo NVIDIA, con `nvidia-ml-py`.
- **Red**: bajada y subida.
- **Disco**: lectura, escritura y % usado de cada unidad.
- **Temp**: GPU y, si está disponible, CPU.

El servidor muestrea cada segundo aunque no haya tablet conectada. Así, al abrir la pestaña ya hay historial.

**Temperatura del CPU (opcional).** Windows no la da sin un programa aparte. Para verla:
1. Instala [LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor) y ábrelo.
2. Activa *Options → Remote Web Server → Run* (puerto 8085).
3. Déjalo corriendo, de preferencia minimizado y al inicio de Windows.

El panel lee `http://127.0.0.1:8085/data.json`; la URL se cambia en `sistema.temperatura_url`. Sin él, la tarjeta muestra solo la GPU y dice "CPU: sin sensor".

### Vigilante

**Procesos.** *Vigilar proceso* abre la lista de procesos, con un filtro por nombre.
- **Este** vigila ese PID.
- **Todos** vigila todos los procesos con ese nombre y avisa cuando ya no quede ninguno.

Cuando un proceso vigilado termina, la tablet pita, parpadea en rojo y muestra un cartel. Funciona en cualquier pestaña. El cartel se cierra tocándolo.

El pitido solo suena después de haber tocado la pantalla una vez: Firefox no deja reproducir audio antes.

**Logs.** Se definen en `config.yaml`, sección `vigilante.logs`. La tablet solo puede seguir estos archivos: manda el `id`, nunca una ruta.

```yaml
vigilante:
  logs:
    - id: entrenamiento
      nombre: "Entrenamiento"
      ruta: "C:/ruta/a/runs/*.log"                            # con comodín: sigue el más reciente
      regex: "epoch (?P<epoch>\\d+).*loss (?P<loss>[\\d.]+)"  # cada grupo numérico es una serie
      aviso_regex: "Training finished"                        # alerta cuando aparezca esa línea
```

- Se muestran las últimas líneas y una gráfica de la serie que elijas. Con varios grupos, hay un botón por serie.
- Las barras de progreso tipo tqdm, que reescriben la línea con `\r`, se ven como una sola línea.
- Si el archivo se trunca o aparece uno más nuevo que coincide con el comodín, el panel cambia solo.
- `aviso_regex` solo se revisa en líneas nuevas, no en las que ya estaban al arrancar.

## Trabajo

Cuatro vistas. Todo lo que ejecuta algo sale de `config.yaml`; ver los ejemplos en `config.example.yaml`.

### Lanzar

**Lanzadores** (`lanzadores`): botones que abren algo en la PC y se olvidan. Cada uno lleva exactamente uno de estos campos:
- `comando`: programa y argumentos. Se abre en su propia ventana; `carpeta` indica dónde correrlo.
- `url`: se abre en el navegador de la PC. Solo `http` o `https`.
- `abrir`: carpeta o archivo, que se abre con la app que Windows tenga asociada.

Los programas se buscan en el PATH igual que en la terminal, así que `code` encuentra `code.cmd`.

**Comandos guardados** (`comandos_guardados`): corren en segundo plano, sin ventana.
- Su salida se ve en el panel de la derecha. Las barras de progreso que reescriben la línea se ven como una sola línea.
- **Detener** termina el proceso y todos sus hijos.
- Al apagar el servidor también se detienen.
- No pasan por una consola. Para `&&`, tuberías o activar un entorno, usa `["powershell", "-NoProfile", "-Command", "..."]`.

### Git

Para cada ruta de `repos_git` se ve:
- la rama;
- los commits adelantados (↑) y atrasados (↓) respecto a su remoto;
- cuántos archivos cambiaron (toca el nombre para ver la lista);
- el último commit.

Se revisan cada 15 s mientras haya una tablet conectada, o al tocar **Revisar**.

- **Fetch** corre `git fetch --prune`.
- **Pull** corre `git pull --ff-only`. Si hay cambios locales o las historias divergieron, se niega y muestra el error; no toca nada.
- No hay commit ni push desde la tablet, a propósito.

Git corre sin poder pedir contraseña. Si un repo necesita credenciales que no estén guardadas, fetch falla con el error en vez de quedarse esperando.

### Textos

**Snippets** (`snippets`): al tocarlos se pegan en la ventana activa de la PC. El panel pone el texto en el portapapeles y manda Ctrl+V, así respeta acentos y ñ. Después regresa el texto que tenías copiado.

**Historial del portapapeles**:
- El servidor guarda los últimos textos que copies en la PC (30 por defecto, `portapapeles.maximo`).
- **Pegar** lo vuelve a copiar y manda Ctrl+V; **Copiar** solo lo copia.
- Vive solo en memoria: nunca se escribe a disco y se borra al reiniciar el servidor.
- **Pausar** deja de guardar; úsalo al copiar contraseñas.
- Lo que los gestores de contraseñas marcan como privado (KeePass, Bitwarden, 1Password) nunca se guarda, aunque no esté en pausa.
- Se desactiva del todo con `portapapeles.historial: false`.

### Notas

Un texto libre que se guarda solo, un segundo después de dejar de escribir, en `datos/notas.json`. Si se cae la conexión, la tablet lo guarda y lo manda al reconectar.

## Terminal

Un PowerShell de la PC, dentro de una pseudoconsola de Windows (ConPTY, vía `pywinpty`), que se ve en la tablet con xterm.js.
- El shell se abre la primera vez que entras a la pestaña, no al arrancar el servidor.
- Se cambia en `terminal.shell`; la carpeta inicial, en `terminal.carpeta`.

**Escribir:**
- **Teclado** abre el teclado de Android. Lo que escribes va directo al shell. Con el autocorrector, la palabra llega al terminarla (al dar espacio).
- La fila de botones trae lo que Android no tiene: Esc, Tab, Ctrl+C y las flechas (↑ recupera comandos anteriores).
- **Ctrl** se queda activo para la siguiente letra. Por ejemplo, Ctrl y luego `d`.
- **A-** y **A+** cambian el tamaño de letra; se recuerda.
- Si el teclado tapa la terminal, ésta se encoge arriba del teclado para que el prompt quede a la vista.

**La sesión sobrevive** a que la tablet se desconecte, recargue o cambie de pestaña: al volver, la pantalla y el historial se repintan tal cual.
- Para eso el servidor lleva su propio emulador de terminal (`pyte`), que lee la misma salida.
- Repetir la salida cruda no sirve: ConPTY usa posiciones absolutas que dependen del tamaño.

**Reiniciar** (pide un segundo toque) cierra el shell y todo lo que haya lanzado, y abre uno nuevo. Si escribes `exit`, el panel ofrece abrir otro.

Si otra tablet abre la terminal, la anterior se desconecta de ella y puede recuperarla con un botón. Solo hay una sesión a la vez.

**Seguridad:** es la única parte del panel que ejecuta comandos libres.
- Usa el mismo token y la misma lista de IPs que el resto.
- Con `terminal.habilitada: false` no se abre ningún shell: el WebSocket solo responde "desactivada".

## Más

Cuatro vistas.

### Control

**Ventanas:** atajos de Windows mandados al PC.
- Mover la ventana activa al otro monitor: Win+Shift+←/→.
- Maximizar: Win+↑.
- Ver el escritorio: Win+D.
- Cambiar de escritorio virtual: Win+Ctrl+←/→.

**Energía:** bloquear, suspender, reiniciar y apagar.
- Hay que **mantener presionado 1 segundo**; una barra se llena mientras tanto. El servidor además exige una confirmación explícita en el mensaje.
- Reiniciar y apagar esperan 10 s, con un botón **Cancelar** en la tablet (`shutdown /a`).

**Micrófono:** botón grande para silenciarlo o activarlo, sincronizado con el indicador de la barra superior.

También están aquí **Pantalla de descanso** (ponerla ya) y **Cambiar token**.

### Pomodoro

El estado vive en la PC: recargar o dormir la tablet no lo pierde.
- Ciclo trabajo → descanso, con un descanso largo cada N pomodoros. Se configura en la sección `pomodoro` (minutos).
- Al terminar una fase, la tablet pita, parpadea y muestra un cartel. La siguiente fase espera a que toques **Iniciar**.
- **Saltar** pasa a la siguiente fase; un trabajo saltado no cuenta como completado.
- **Reiniciar** pide un segundo toque.

### Entregas

Materia, título, fecha y hora (por defecto, 23:59). Se guardan en `datos/entregas.json`.
- Se muestran ordenadas por fecha con cuenta regresiva.
- En rojo las que vencen en menos de 48 h; atenuadas las vencidas.
- **Hecha** (con un segundo toque) la quita.

### Clima

Viene de [Open-Meteo](https://open-meteo.com/), sin API key. La PC consulta cada 30 min y solo manda la latitud y longitud de la sección `clima`.
- La vista muestra el clima actual, las próximas 24 h (línea de temperatura y barras de probabilidad de lluvia) y 3 días.
- Si no hay internet, se quedan los últimos datos con el aviso.
- Se apaga con `clima.habilitado: false`.

### Pantalla de descanso

Tras `pantalla_descanso.minutos` sin tocar la tablet aparece un reloj grande sobre negro, con el clima y el pomodoro si está corriendo. Un toque la quita y no activa lo que haya debajo.
- Con `cielo_estrellado: true` se dibuja el cielo de esa noche desde la ubicación de `clima`:
  - Lo calcula la PC cada 10 min, con un catálogo de unas 80 estrellas brillantes y líneas de Orión, la Osa Mayor, Casiopea, la Cruz del Sur y el Escorpión.
  - Es como un mapa sostenido sobre la cabeza: norte arriba y este a la izquierda.
  - La precisión es de alrededor de 1°, sin descargar efemérides.
- El reloj se mueve unos px cada minuto para no marcar la pantalla.
- Mientras está puesta, las gráficas de Sistema dejan de repintarse.

## Seguridad

- El servidor solo escucha en las IP o redes de `servidor.interfaces`, nunca en `0.0.0.0` salvo que lo pongas a propósito.
- Solo acepta conexiones de las IP en `servidor.ips_permitidas`. Las demás reciben un 403.
- El WebSocket exige el token en el primer mensaje. Con un token incorrecto la conexión se cierra (código 4401), y si no llega en 5 segundos también.
- Lanzadores, comandos guardados, repos, snippets y logs salen solo de `config.yaml`: la tablet manda un id, nunca un comando ni una ruta.
- La terminal es la única excepción; se apaga con `terminal.habilitada: false`.
- Las acciones de energía piden mantener presionado 1 s en la tablet y `confirmado: true` en el mensaje.

## Pruebas

```powershell
.\.venv\Scripts\python.exe -m pytest
```

## Estructura

```
servidor/
  main.py          app FastAPI, /ping, /ws y arranque
  config.py        carga y validación de config.yaml
  seguridad.py     token y filtro de IPs
  red.py           IPs locales y en cuáles escuchar
  despachador.py   acción → función, conexiones activas, validación de datos
  servicios/       un módulo por servicio; cada uno define registrar(nucleo)
    audio.py       volumen, mezclador, salida y micrófono (pycaw)
    media.py       ahora suena y controles (SMTC)
    entrada.py     trackpad, scroll y teclado (pynput)
    sistema.py     métricas e historial de 60 s (psutil, pynvml, LibreHardwareMonitor)
    vigilante.py   procesos vigilados y logs seguidos
    lanzadores.py  lanzadores y comandos guardados (con su salida)
    repos.py       estado de git, fetch y pull
    portapapeles.py historial del portapapeles y snippets (API de Windows con ctypes)
    notas.py       notas rápidas en datos/notas.json
    terminal.py    shell en ConPTY por /ws/term, con foto de pantalla para reconectar (pyte)
    ventanas.py    atajos de ventanas y energía
    pomodoro.py    pomodoro con el estado en la PC
    entregas.py    entregas en datos/entregas.json
    clima.py       Open-Meteo cada 30 min
    cielo.py       config de la pantalla de descanso y posiciones de estrellas
scripts/           instalar_arranque.ps1 y quitar_arranque.ps1 (Programador de tareas)
web/               index.html, css/, js/ (JS plano compatible con Firefox 68)
  js/graficas.js   gráficas en canvas
  js/avisos.js     pitido, destello y cartel de alerta
  js/descanso.js   pantalla de descanso
  js/pestanas/     una pestaña o vista por archivo (musica, trackpad, sistema, vigilante, trabajo, git, textos, notas, terminal,
                   mas, pomodoro, entregas, clima)
  vendor/xterm/    xterm.js 4.19 y su addon fit (MIT; la última línea que corre en Firefox 68)
tests/
```

**Protocolo:** cada mensaje del WebSocket es `{"tipo": "...", "datos": {...}}`.
- Primero la tablet manda `auth` con el token y el servidor responde `hola`.
- Luego la tablet manda `ping` cada 2 s y el servidor responde `pong` con la hora de la PC.

Para agregar una función nueva, crea un módulo en `servidor/servicios/` con su `registrar(nucleo)`. No hace falta tocar el núcleo. Desde ahí, el servicio puede:
- registrar acciones (`nucleo.despachador`);
- agregar tareas periódicas (`nucleo.tareas`);
- reaccionar cuando una tablet se conecta o se desconecta (`nucleo.al_conectar`, `nucleo.al_desconectar`);
- agregar rutas HTTP (`nucleo.rutas`).

Para un estado que se consulta cada segundo y se manda solo cuando cambia, usa `Sondeo`, de `servicios/_sondeo.py`.

Acciones de la fase 2:

| Acción | Datos |
|---|---|
| `media.play_pausa`, `media.siguiente`, `media.anterior` | — |
| `audio.volumen` | `volumen` (0–100) |
| `audio.silencio` | — |
| `audio.app_volumen` | `id`, `volumen` |
| `audio.app_silencio` | `id` |
| `audio.salida` | `id` |
| `audio.mic` | — |
| `trackpad.mover`, `trackpad.scroll` | `dx`, `dy` |
| `trackpad.clic` | `boton`, `veces` |
| `trackpad.presionar`, `trackpad.soltar` | `boton` |
| `teclado.texto` | `texto` |
| `teclado.tecla` | `tecla`, `modificadores` |

El servidor manda `audio.estado` y `media.estado` al conectar y cada vez que cambian (revisa una vez por segundo).

Acciones de la fase 3:

| Acción | Datos | Respuesta |
|---|---|---|
| `vigilante.procesos` | `filtro` (opcional) | `vigilante.lista_procesos`, solo a quien pregunta |
| `vigilante.vigilar` | `pid` o `nombre` | — |
| `vigilante.quitar` | `id` | — |

Mensajes del servidor en la fase 3:
- `sistema.historial`: al conectar, con las series de 60 s.
- `sistema.estado`: cada segundo.
- `vigilante.estado`: procesos vigilados y logs configurados.
- `vigilante.log`: el log completo, al conectar.
- `vigilante.log_nuevo`: solo las líneas y puntos nuevos.
- `aviso`: `{titulo, texto, alerta}`. Con `alerta: true`, la tablet pita y parpadea.

Acciones de la fase 4:

| Acción | Datos |
|---|---|
| `lanzador.abrir` | `id` |
| `comando.correr`, `comando.detener` | `id` |
| `comando.salida` | `id` (responde `comando.salida` con todo, solo a quien pregunta) |
| `repos.revisar` | — |
| `repos.accion` | `id`, `accion` (`fetch` o `pull`) |
| `snippet.pegar` | `id` (posición en la lista) |
| `portapapeles.pegar`, `portapapeles.copiar` | `id` |
| `portapapeles.borrar` | `id`, o nada para borrar todo |
| `portapapeles.pausa` | — (alterna) |
| `notas.guardar` | `texto` |

Mensajes del servidor en la fase 4:
- `lanzadores.lista`, `snippets.lista`: al conectar.
- `comando.estado`, `comando.salida`, `comando.lineas`: `{id, lineas, en_curso}`, cada 0.4 s mientras haya salida nueva.
- `repos.estado`.
- `portapapeles.estado`.
- `notas.estado`.

Acciones de la fase 6:

| Acción | Datos |
|---|---|
| `ventana.atajo` | `atajo`: `monitor_izquierda`, `monitor_derecha`, `maximizar`, `escritorio`, `escritorio_izquierda`, `escritorio_derecha`, `alt_tab` |
| `energia` | `accion` (`bloquear`, `suspender`, `reiniciar`, `apagar`, `cancelar`), `confirmado: true` |
| `pomodoro.iniciar`, `pomodoro.pausar`, `pomodoro.saltar`, `pomodoro.reiniciar` | — |
| `entregas.agregar` | `materia`, `titulo`, `fecha` (`AAAA-MM-DD` o `AAAA-MM-DDTHH:MM`, hora de la PC) |
| `entregas.quitar` | `id` |

Mensajes del servidor en la fase 6:
- `pomodoro.estado`.
- `entregas.estado`.
- `clima.estado`.
- `descanso.config`.
- `cielo.estrellas`.
- `energia.programada`: `{accion, segundos}`.
- `energia.cancelada`.

**Terminal (`/ws/term`, fase 5).** Es otro WebSocket, con mensajes `{"tipo", "datos"}`.

Mensajes de la tablet:
- `auth`: `{token, cols, filas}`. Va primero.
- `entrada`: `{texto}`.
- `tam`: `{cols, filas}`.
- `reiniciar`.

Mensajes del servidor:
- `inicio`: `{shell}`, cuando se abre un shell nuevo.
- `repeticion`: `{texto}`, la foto de la pantalla al reconectar.
- `salida`: `{texto}`.
- `fin`: `{codigo}`, cuando el shell termina.
- `desactivada`.

Códigos de cierre:
- 4401: token incorrecto.
- 4403: terminal desactivada.
- 4408: no llegó el token a tiempo.
- 4409: otra tablet tomó la terminal.
