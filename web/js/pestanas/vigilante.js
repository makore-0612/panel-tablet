/*
 * Pestaña Sistema, vista Vigilante: procesos vigilados (avisa cuando terminan) y logs de
 * config.yaml con sus últimas líneas y una gráfica de la métrica que extrae la regex.
 */
(function () {
  'use strict';

  var conexion = window.panel.conexion;
  var C = Componentes;
  var G = Graficas;
  var $ = function (id) { return document.getElementById(id); };
  var LINEAS_MAXIMAS = 200;
  var PUNTOS_MAXIMOS = 1000;

  var seccion = $('pestana-sistema');
  var vista = $('s-vigilante');

  function visible() {
    return !window.panel.descansando && seccion.classList.contains('activa') && !vista.hidden;
  }

  function hace(ms) {
    var segundos = Math.max(0, Math.floor((conexion.horaServidor() - ms) / 1000));
    if (segundos < 60) { return segundos + ' s'; }
    var minutos = Math.floor(segundos / 60);
    if (minutos < 60) { return minutos + ' min'; }
    return Math.floor(minutos / 60) + ' h ' + (minutos % 60) + ' min';
  }

  /* ---------- Procesos vigilados ---------- */
  var vigilados = [];

  function pintarVigilados() {
    var lista = $('v-vigilados');
    C.vaciar(lista);
    if (!vigilados.length) {
      lista.innerHTML = '<p class="nota">// nada vigilado. Elige un proceso y te aviso cuando termine.</p>';
      return;
    }
    vigilados.forEach(function (v) {
      var fila = document.createElement('div');
      fila.className = 'fila-vigilado';
      var texto = document.createElement('div');
      texto.className = 'vigilado-texto';
      texto.innerHTML = '<span class="vigilado-nombre"></span><span class="vigilado-detalle"></span>';
      texto.firstChild.textContent = v.nombre;
      texto.lastChild.textContent = (v.pid ? 'PID ' + v.pid : 'todos con ese nombre') + ' · hace ' + hace(v.desde);
      var quitar = document.createElement('button');
      quitar.type = 'button';
      quitar.className = 'boton-quitar';
      quitar.textContent = 'X';
      quitar.addEventListener('click', function () { conexion.enviar('vigilante.quitar', { id: v.id }); });
      fila.appendChild(texto);
      fila.appendChild(quitar);
      lista.appendChild(fila);
    });
  }

  setInterval(function () { if (visible() && vigilados.length) { pintarVigilados(); } }, 15000);

  /* ---------- Selector de procesos ---------- */
  var selector = $('v-selector');
  var filtro = $('v-filtro');
  var temporizadorFiltro = null;

  function pedirProcesos() {
    $('v-lista').innerHTML = '<p class="nota">// cargando...</p>';
    conexion.enviar('vigilante.procesos', { filtro: filtro.value.trim() });
  }

  $('v-agregar').addEventListener('click', function () {
    selector.hidden = false;
    pedirProcesos();
  });
  $('v-cerrar').addEventListener('click', function () { selector.hidden = true; filtro.blur(); });
  $('v-actualizar').addEventListener('click', pedirProcesos);
  filtro.addEventListener('input', function () {
    clearTimeout(temporizadorFiltro);
    temporizadorFiltro = setTimeout(pedirProcesos, 400);
  });

  function vigilar(datos) {
    conexion.enviar('vigilante.vigilar', datos);
    selector.hidden = true;
    filtro.blur();
  }

  conexion.on('vigilante.lista_procesos', function (datos) {
    var lista = $('v-lista');
    C.vaciar(lista);
    if (!datos.procesos.length) {
      lista.innerHTML = '<p class="nota">// ningún proceso coincide</p>';
      return;
    }
    datos.procesos.forEach(function (p) {
      var fila = document.createElement('div');
      fila.className = 'fila-proceso';
      var info = document.createElement('span');
      info.className = 'proceso-info';
      info.textContent = p.nombre;
      var numeros = document.createElement('span');
      numeros.className = 'proceso-numeros';
      numeros.textContent = 'PID ' + p.pid + ' · ' + p.cpu + '% · ' + p.mem + ' MB';
      var porPid = document.createElement('button');
      porPid.type = 'button';
      porPid.textContent = 'Este';
      porPid.addEventListener('click', function () { vigilar({ pid: p.pid }); });
      var porNombre = document.createElement('button');
      porNombre.type = 'button';
      porNombre.textContent = 'Todos';
      porNombre.addEventListener('click', function () { vigilar({ nombre: p.nombre }); });
      fila.appendChild(info);
      fila.appendChild(numeros);
      fila.appendChild(porPid);
      fila.appendChild(porNombre);
      lista.appendChild(fila);
    });
  });

  /* ---------- Logs ---------- */
  var logs = {};            // id → { nombre, ruta, series, lineas, puntos }
  var ordenLogs = [];
  var logActual = Almacen.leer('log-actual');
  var serieActual = {};     // id del log → índice de la serie que se grafica

  function pintarBotonesLogs() {
    var caja = $('v-logs-botones');
    C.vaciar(caja);
    if (!ordenLogs.length) {
      caja.innerHTML = '<p class="nota">// sin logs. Agrégalos en config.yaml → vigilante.logs</p>';
      return;
    }
    if (ordenLogs.indexOf(logActual) < 0) { logActual = ordenLogs[0]; }
    ordenLogs.forEach(function (id) {
      var boton = document.createElement('button');
      boton.type = 'button';
      boton.className = 'boton-chico' + (id === logActual ? ' activo' : '');
      boton.textContent = (logs[id] && logs[id].nombre) || id;
      boton.addEventListener('click', function () {
        logActual = id;
        Almacen.guardar('log-actual', id);
        pintarBotonesLogs();
        pintarLog(true);
      });
      caja.appendChild(boton);
    });
  }

  function pintarLog(desdeCero) {
    if (!visible()) { return; }
    var datos = logs[logActual];
    var lineas = $('v-log-lineas');
    var canvas = $('v-log-grafica');
    var botonesSerie = $('v-series-botones');
    if (!datos) {
      lineas.textContent = '';
      $('v-log-ruta').textContent = '';
      C.vaciar(botonesSerie);
      canvas.getContext('2d').clearRect(0, 0, canvas.width, canvas.height);
      return;
    }
    $('v-log-ruta').textContent = datos.ruta ? '// ' + datos.ruta : '// el archivo todavía no existe';

    // Series de la regex: botones para elegir cuál graficar (escalas distintas no caben juntas).
    if (desdeCero || botonesSerie.childNodes.length !== datos.series.length) {
      C.vaciar(botonesSerie);
      datos.series.forEach(function (nombre, indice) {
        var boton = document.createElement('button');
        boton.type = 'button';
        boton.className = 'boton-chico';
        boton.textContent = nombre;
        boton.addEventListener('click', function () { serieActual[logActual] = indice; pintarLog(true); });
        botonesSerie.appendChild(boton);
      });
    }
    var indice = serieActual[logActual];
    if (indice === undefined || indice >= datos.series.length) { indice = datos.series.length - 1; }
    for (var b = 0; b < botonesSerie.childNodes.length; b++) {
      botonesSerie.childNodes[b].classList.toggle('activo', b === indice);
    }

    if (datos.series.length && datos.puntos.length) {
      var valores = datos.puntos.map(function (p) { return p[indice]; });
      G.dibujar(canvas, [{ valores: valores, color: '#ff3b2f', relleno: true }], { desdeCero: false });
      var numeros = valores.filter(function (v) { return v !== null; });
      var ultimoValor = numeros[numeros.length - 1];
      $('v-log-valor').textContent = datos.series[indice] + ': ' + ultimoValor +
        '  (mín ' + Math.min.apply(null, numeros) + ' · máx ' + Math.max.apply(null, numeros) + ' · ' + numeros.length + ' puntos)';
    } else {
      canvas.getContext('2d').clearRect(0, 0, canvas.width, canvas.height);
      $('v-log-valor').textContent = datos.series.length ? '// sin datos todavía' : '// sin regex: solo líneas';
    }

    var abajo = lineas.scrollTop + lineas.clientHeight >= lineas.scrollHeight - 30;
    lineas.textContent = datos.lineas.slice(-100).join('\n');
    if (abajo || desdeCero) { lineas.scrollTop = lineas.scrollHeight; }
  }

  conexion.on('vigilante.estado', function (estado) {
    vigilados = estado.procesos;
    ordenLogs = estado.logs.map(function (l) { return l.id; });
    estado.logs.forEach(function (l) {
      if (!logs[l.id]) { logs[l.id] = { nombre: l.nombre, ruta: null, series: [], lineas: [], puntos: [] }; }
    });
    pintarVigilados();
    pintarBotonesLogs();
  });

  conexion.on('vigilante.log', function (datos) {
    logs[datos.id] = datos;
    if (datos.id === logActual) { pintarLog(true); }
  });

  conexion.on('vigilante.log_nuevo', function (datos) {
    var actual = logs[datos.id];
    if (!actual) { return; }
    actual.lineas = actual.lineas.concat(datos.lineas).slice(-LINEAS_MAXIMAS);
    actual.puntos = actual.puntos.concat(datos.puntos).slice(-PUNTOS_MAXIMOS);
    if (datos.id === logActual) { pintarLog(false); }
  });

  // Al entrar a la vista se dibuja lo que haya.
  var botonVista = seccion.querySelector('[data-vista=vigilante]');
  botonVista.addEventListener('click', function () { pintarVigilados(); pintarLog(true); });
  document.querySelector('#barra [data-pestana=sistema]').addEventListener('click', function () {
    setTimeout(function () { pintarLog(true); }, 0);
  });
})();
