/*
 * Avisos importantes del servidor (mensaje "aviso"): destello de pantalla, pitido corto y un
 * cartel que se queda hasta que lo tocas. Los usa el vigilante y, más adelante, el pomodoro.
 */
(function () {
  'use strict';

  var conexion = window.panel.conexion;
  var destello = document.getElementById('destello');
  var cartel = document.getElementById('alerta');
  var audio = null;

  /* Android no deja sonar audio sin un toque previo: el contexto se crea con el primer toque. */
  function desbloquearAudio() {
    if (audio) { return; }
    var Contexto = window.AudioContext || window.webkitAudioContext;
    if (!Contexto) { return; }
    try {
      audio = new Contexto();
      if (audio.resume) { audio.resume(); }
    } catch (e) { audio = null; }
  }
  document.addEventListener('touchstart', desbloquearAudio, true);
  document.addEventListener('mousedown', desbloquearAudio, true);

  function pitar() {
    if (!audio) { return; }
    var t = audio.currentTime + 0.05;
    for (var i = 0; i < 3; i++) {
      var oscilador = audio.createOscillator();
      var volumen = audio.createGain();
      oscilador.type = 'square';
      oscilador.frequency.value = i === 2 ? 1320 : 880;
      volumen.gain.value = 0.08;
      oscilador.connect(volumen);
      volumen.connect(audio.destination);
      oscilador.start(t + i * 0.22);
      oscilador.stop(t + i * 0.22 + 0.14);
    }
  }

  /* Destello: unos cuantos cambios con setTimeout (nada de animaciones continuas). */
  function destellar() {
    var cambios = 6;
    var paso = function () {
      destello.hidden = !destello.hidden;
      if (--cambios > 0) { setTimeout(paso, 180); } else { destello.hidden = true; }
    };
    paso();
  }

  function mostrar(datos) {
    document.getElementById('alerta-titulo').textContent = '! ' + (datos.titulo || 'Aviso');
    document.getElementById('alerta-texto').textContent = datos.texto || '';
    cartel.hidden = false;
    if (datos.alerta !== false) {
      destellar();
      pitar();
    }
  }

  cartel.addEventListener('click', function () { cartel.hidden = true; });
  conexion.on('aviso', mostrar);
  window.panel.avisar = mostrar;
})();
