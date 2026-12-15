/*
 * Pestaña Música: ahora suena, controles, micrófono, salida de audio y mezclador por app.
 */
(function () {
  'use strict';

  var conexion = window.panel.conexion;
  var C = Componentes;
  var $ = function (id) { return document.getElementById(id); };

  var seccion = $('pestana-musica');
  var media = null;   // último media.estado

  /* ---------- Ahora suena ---------- */
  var caratula = $('m-caratula');
  var caratulaUrl = null;

  function pintarMedia(estado) {
    media = estado;
    var hay = !!estado.app;
    if (!estado.smtc) {
      $('m-app').textContent = '// SMTC no disponible: solo teclas multimedia';
    } else {
      $('m-app').textContent = hay ? '// ' + estado.app.toLowerCase() : '// sin reproducción';
    }
    $('m-titulo').textContent = hay ? (estado.titulo || 'Sin título') : '—';
    $('m-artista').textContent = hay ? estado.artista : '';
    $('m-album').textContent = hay ? estado.album : '';
    $('m-play').classList.toggle('reproduciendo', !!estado.reproduciendo);

    var url = hay ? estado.caratula : null;
    if (url !== caratulaUrl) {
      caratulaUrl = url;
      C.vaciar(caratula);
      if (url) {
        var img = document.createElement('img');
        img.alt = '';
        img.src = url;
        caratula.appendChild(img);
      } else {
        caratula.innerHTML = '<span>sin<br>carátula</span>';
      }
    }
    pintarProgreso();
  }

  function pintarProgreso() {
    var dur = media && media.duracion;
    if (!dur) {
      $('m-pos').textContent = '-:--';
      $('m-dur').textContent = '-:--';
      $('m-progreso-relleno').style.width = '0';
      return;
    }
    var pos = media.posicion;
    if (media.reproduciendo && media.actualizado) {
      pos += (conexion.horaServidor() - media.actualizado) / 1000;
    }
    pos = Math.max(0, Math.min(dur, pos));
    $('m-pos').textContent = C.formatearTiempo(pos);
    $('m-dur').textContent = C.formatearTiempo(dur);
    $('m-progreso-relleno').style.width = (pos / dur * 100).toFixed(1) + '%';
  }

  setInterval(function () {
    if (seccion.classList.contains('activa') && media && media.reproduciendo) { pintarProgreso(); }
  }, 1000);

  conexion.on('media.estado', pintarMedia);

  $('m-anterior').addEventListener('click', function () { conexion.enviar('media.anterior'); });
  $('m-play').addEventListener('click', function () { conexion.enviar('media.play_pausa'); });
  $('m-siguiente').addEventListener('click', function () { conexion.enviar('media.siguiente'); });

  /* ---------- Micrófono ---------- */
  var botonMic = $('m-mic');
  botonMic.addEventListener('click', function () { conexion.enviar('audio.mic'); });

  function pintarMic(mic) {
    if (!mic) {
      botonMic.textContent = 'MIC: no hay';
      botonMic.className = 'boton-mic';
      return;
    }
    botonMic.textContent = mic.silenciado ? 'MIC: silenciado' : 'MIC: ACTIVO';
    botonMic.className = 'boton-mic' + (mic.silenciado ? '' : ' mic-vivo');
  }

  /* ---------- Salidas ---------- */
  var listaSalidas = $('m-salidas');
  var firmaSalidas = '';

  function pintarSalidas(salidas, bocina) {
    var firma = JSON.stringify([salidas, bocina]);
    if (firma === firmaSalidas) { return; }   // no rehacer botones si nada cambió (no perder toques)
    firmaSalidas = firma;
    C.vaciar(listaSalidas);
    if (!salidas.length) {
      listaSalidas.innerHTML = '<p class="nota">// no hay salidas de audio activas</p>';
    }
    salidas.forEach(function (salida) {
      var boton = document.createElement('button');
      boton.type = 'button';
      boton.className = 'salida' + (salida.predeterminada ? ' activa' : '');
      boton.textContent = (salida.predeterminada ? '[*] ' : '[ ] ') + salida.nombre;
      boton.addEventListener('click', function () {
        if (!salida.predeterminada) { conexion.enviar('audio.salida', { id: salida.id }); }
      });
      listaSalidas.appendChild(boton);
    });

    // La bocina apagada no es una salida de Windows: se muestra atenuada para saber que existe.
    if (bocina && !bocina.conectada) {
      var apagada = document.createElement('button');
      apagada.type = 'button';
      apagada.className = 'salida desconectada';
      apagada.textContent = '[-] ' + bocina.nombre + ' (desconectada)';
      apagada.addEventListener('click', function () {
        window.panel.mostrarAviso('Enciende la bocina ' + bocina.nombre + ' y conéctala por Bluetooth desde Windows.');
      });
      listaSalidas.appendChild(apagada);
    }
  }

  /* ---------- Mezclador ---------- */
  var mezclador = $('m-mezclador');
  var filas = {};          // id → { deslizador, botonSilencio }
  var firmaApps = '';

  function crearFila(id, nombre, alVolumen, alSilencio) {
    var fila = document.createElement('div');
    fila.className = 'fila-mezclador' + (id === '__maestro' ? ' maestro' : '');
    var etiqueta = document.createElement('span');
    etiqueta.className = 'fila-nombre';
    etiqueta.textContent = nombre;
    var deslizador = new C.Deslizador(alVolumen);
    var silencio = document.createElement('button');
    silencio.type = 'button';
    silencio.className = 'boton-silencio';
    silencio.textContent = 'M';
    silencio.addEventListener('click', alSilencio);
    fila.appendChild(etiqueta);
    fila.appendChild(deslizador.el);
    fila.appendChild(silencio);
    mezclador.appendChild(fila);
    filas[id] = { deslizador: deslizador, botonSilencio: silencio };
  }

  function ponerFila(id, volumen, silenciado) {
    var fila = filas[id];
    fila.deslizador.poner(volumen, silenciado);
    fila.botonSilencio.classList.toggle('activo', silenciado);
  }

  function pintarMezclador(maestro, apps) {
    var firma = (maestro ? 'm' : '') + apps.map(function (a) { return a.id; }).join(',');
    if (firma !== firmaApps) {
      firmaApps = firma;
      C.vaciar(mezclador);
      filas = {};
      if (maestro) {
        crearFila('__maestro', 'MAESTRO',
          function (v) { conexion.enviar('audio.volumen', { volumen: v }); },
          function () { conexion.enviar('audio.silencio'); });
      }
      apps.forEach(function (app) {
        crearFila(app.id, app.nombre,
          function (v) { conexion.enviar('audio.app_volumen', { id: app.id, volumen: v }); },
          function () { conexion.enviar('audio.app_silencio', { id: app.id }); });
      });
    }
    if (maestro) { ponerFila('__maestro', maestro.volumen, maestro.silencio); }
    apps.forEach(function (app) { ponerFila(app.id, app.volumen, app.silencio); });
  }

  conexion.on('audio.estado', function (estado) {
    pintarMic(estado.microfono);
    pintarSalidas(estado.salidas || [], estado.bocina);
    pintarMezclador(estado.maestro, estado.apps || []);
  });
})();
