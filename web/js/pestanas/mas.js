/*
 * Pestaña Más, vista Control: atajos de ventanas, energía (mantener 1 s), micrófono grande,
 * pantalla de descanso y cambio de token. También arma las subpestañas de Más.
 */
(function () {
  'use strict';

  var conexion = window.panel.conexion;
  var C = Componentes;
  var $ = function (id) { return document.getElementById(id); };
  var seccion = $('pestana-mas');
  var MANTENER_MS = 1000;
  var NOMBRES_ENERGIA = { bloquear: 'Bloquear', suspender: 'Suspender', reiniciar: 'Reiniciar', apagar: 'Apagar' };

  window.panel.vistaMas = C.subpestanas(seccion, 'x-', 'vista-mas', function (nombre) {
    // Avisa a las otras vistas (pomodoro, clima...) para que se pinten al mostrarse.
    var evento = document.createEvent('Event');
    evento.initEvent('vista-mas', false, false);
    evento.vista = nombre;
    document.dispatchEvent(evento);
  });

  /* ---------- Ventanas ---------- */
  var atajos = seccion.querySelectorAll('[data-atajo]');
  for (var i = 0; i < atajos.length; i++) {
    atajos[i].addEventListener('click', function () {
      conexion.enviar('ventana.atajo', { atajo: this.getAttribute('data-atajo') });
    });
  }

  /* ---------- Energía ---------- */
  var botonesEnergia = seccion.querySelectorAll('[data-energia]');
  for (var j = 0; j < botonesEnergia.length; j++) {
    (function (boton) {
      var accion = boton.getAttribute('data-energia');
      C.mantener(boton, MANTENER_MS, function () {
        conexion.enviar('energia', { accion: accion, confirmado: true });
        window.panel.mostrarAviso(NOMBRES_ENERGIA[accion] + ': enviado a la PC');
      }, function () {
        window.panel.mostrarAviso('Mantén presionado 1 segundo para ' + NOMBRES_ENERGIA[accion].toLowerCase());
      });
    })(botonesEnergia[j]);
  }

  // Reiniciar/apagar esperan unos segundos: cuenta regresiva con botón para cancelar.
  var programada = null;   // {accion, hasta}
  var temporizadorProgramada = null;
  function pintarProgramada() {
    if (!programada) { $('x-programada').hidden = true; return; }
    var faltan = Math.ceil((programada.hasta - Date.now()) / 1000);
    if (faltan <= 0) { programada = null; $('x-programada').hidden = true; clearInterval(temporizadorProgramada); return; }
    $('x-programada-texto').textContent = (programada.accion === 'apagar' ? 'Apagando' : 'Reiniciando') + ' en ' + faltan + ' s';
    $('x-programada').hidden = false;
  }
  conexion.on('energia.programada', function (datos) {
    programada = { accion: datos.accion, hasta: Date.now() + datos.segundos * 1000 };
    clearInterval(temporizadorProgramada);
    temporizadorProgramada = setInterval(pintarProgramada, 250);
    pintarProgramada();
  });
  conexion.on('energia.cancelada', function () {
    programada = null;
    pintarProgramada();
    window.panel.mostrarAviso('Cancelado');
  });
  $('x-cancelar').addEventListener('click', function () { conexion.enviar('energia', { accion: 'cancelar' }); });

  /* ---------- Micrófono ---------- */
  var botonMic = $('x-mic');
  conexion.on('audio.estado', function (estado) {
    var mic = estado.microfono;
    botonMic.classList.toggle('vivo', !!mic && !mic.silenciado);
    botonMic.disabled = !mic;
    $('x-mic-estado').textContent = !mic ? 'no encontrado' : mic.silenciado ? 'silenciado' : 'activo';
  });
  botonMic.addEventListener('click', function () { conexion.enviar('audio.mic', {}); });

  $('x-descanso').addEventListener('click', function () {
    if (window.panel.descanso) { window.panel.descanso.activar(); }
  });
})();
