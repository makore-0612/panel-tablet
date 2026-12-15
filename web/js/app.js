/*
 * App: pestañas, reloj (con la hora de la PC), indicador de conexión/latencia y pantalla del token.
 */
(function () {
  'use strict';

  var conexion = new ConexionPanel(function () { return Almacen.leer('token'); });
  window.panel = { conexion: conexion };   // para que las pestañas de fases siguientes lo usen

  /* ---------- Pestañas ---------- */
  var botonesPestana = document.querySelectorAll('#barra button');

  function mostrarPestana(nombre) {
    var seccion = document.getElementById('pestana-' + nombre);
    if (!seccion) { nombre = 'musica'; seccion = document.getElementById('pestana-musica'); }
    var secciones = document.querySelectorAll('.pestana');
    for (var i = 0; i < secciones.length; i++) { secciones[i].classList.remove('activa'); }
    for (var j = 0; j < botonesPestana.length; j++) {
      botonesPestana[j].classList.toggle('activa', botonesPestana[j].getAttribute('data-pestana') === nombre);
    }
    seccion.classList.add('activa');
    Almacen.guardar('pestana', nombre);
  }

  for (var i = 0; i < botonesPestana.length; i++) {
    botonesPestana[i].addEventListener('click', function () {
      mostrarPestana(this.getAttribute('data-pestana'));
    });
  }

  /* ---------- Reloj ---------- */
  var reloj = document.getElementById('reloj');

  function dosDigitos(n) { return n < 10 ? '0' + n : String(n); }

  function actualizarReloj() {
    var fecha;
    if (conexion.zonaServidor === null) {
      fecha = new Date();   // aún sin datos de la PC: hora local de la tablet
      var h0 = fecha.getHours();
      reloj.textContent = (h0 % 12 || 12) + ':' + dosDigitos(fecha.getMinutes()) + (h0 < 12 ? ' a.m.' : ' p.m.');
      return;
    }
    // Hora y zona de la PC: no depende de que la tablet tenga bien su reloj.
    fecha = new Date(conexion.horaServidor() + conexion.zonaServidor * 60000);
    var h = fecha.getUTCHours();
    reloj.textContent = (h % 12 || 12) + ':' + dosDigitos(fecha.getUTCMinutes()) + (h < 12 ? ' a.m.' : ' p.m.');
  }
  actualizarReloj();
  setInterval(actualizarReloj, 1000);

  /* ---------- Estado de conexión ---------- */
  var estado = document.getElementById('estado');
  var estadoTexto = document.getElementById('estado-texto');
  var latencia = document.getElementById('latencia');
  var TEXTOS_ESTADO = { desconectado: 'Sin conexión', conectando: 'Conectando...', conectado: 'En línea' };

  conexion.on('estado', function (nuevo) {
    estado.className = 'estado-' + nuevo;
    estadoTexto.textContent = TEXTOS_ESTADO[nuevo] || nuevo;
    if (nuevo !== 'conectado') { latencia.textContent = ''; }
  });

  conexion.on('latencia', function (datos) {
    latencia.textContent = Math.round(datos.mediana) + ' ms';
  });

  /* ---------- Indicador del micrófono (rojo = encendido, te están oyendo) ---------- */
  var indicadorMic = document.getElementById('mic');
  conexion.on('audio.estado', function (estado) {
    var mic = estado.microfono;
    indicadorMic.className = 'mic ' + (!mic ? 'mic-desconocido' : mic.silenciado ? 'mic-silenciado' : 'mic-activo');
  });
  conexion.on('estado', function (nuevo) {
    if (nuevo !== 'conectado') { indicadorMic.className = 'mic mic-desconocido'; }
  });

  /* ---------- Errores que manda el servidor ---------- */
  var aviso = document.getElementById('aviso');
  var temporizadorAviso = null;
  function mostrarAviso(texto) {
    aviso.textContent = '! ' + texto;
    aviso.hidden = false;
    clearTimeout(temporizadorAviso);
    temporizadorAviso = setTimeout(function () { aviso.hidden = true; }, 3500);
  }
  window.panel.mostrarAviso = mostrarAviso;
  aviso.addEventListener('click', function () { aviso.hidden = true; });
  conexion.on('error', function (datos) { mostrarAviso(datos.mensaje || 'Error en el servidor'); });

  /* ---------- Token ---------- */
  var pantallaToken = document.getElementById('pantalla-token');
  var formularioToken = document.getElementById('formulario-token');
  var campoToken = document.getElementById('campo-token');
  var mensajeToken = document.getElementById('token-mensaje');
  var MENSAJE_TOKEN = mensajeToken.innerHTML;

  function pedirToken(error) {
    if (error) {
      mensajeToken.textContent = error;
      mensajeToken.className = 'error';
    } else {
      mensajeToken.innerHTML = MENSAJE_TOKEN;
      mensajeToken.className = '';
    }
    campoToken.value = '';
    pantallaToken.hidden = false;
    campoToken.focus();
  }

  formularioToken.addEventListener('submit', function (evento) {
    evento.preventDefault();
    var valor = campoToken.value.trim();
    if (!valor) { return; }
    Almacen.guardar('token', valor);
    campoToken.blur();
    pantallaToken.hidden = true;
    conexion.conectar();
  });

  conexion.on('token-requerido', function () { pedirToken(); });
  conexion.on('token-invalido', function () {
    Almacen.borrar('token');
    pedirToken('ERROR: token rechazado. Revisa config.yaml.');
  });

  document.getElementById('boton-olvidar-token').addEventListener('click', function () {
    conexion.detener();
    Almacen.borrar('token');
    pedirToken();
  });

  /* ---------- Pantalla completa y reconexión al volver ---------- */
  document.addEventListener('touchend', function () {
    if (!pantallaToken.hidden || document.fullscreenElement || document.mozFullScreenElement) { return; }
    var raiz = document.documentElement;
    var pedir = raiz.requestFullscreen || raiz.mozRequestFullScreen;
    if (pedir) {
      try {
        var promesa = pedir.call(raiz);
        if (promesa && promesa.catch) { promesa.catch(function () { /* el usuario puede negarse */ }); }
      } catch (e) { /* sin pantalla completa */ }
    }
  });

  document.addEventListener('visibilitychange', function () {
    if (!document.hidden && conexion.estado === 'desconectado' && pantallaToken.hidden) {
      conexion.conectar();
    }
  });

  /* ---------- Arranque ---------- */
  mostrarPestana(Almacen.leer('pestana') || 'musica');
  conexion.conectar();
})();
