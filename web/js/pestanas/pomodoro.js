/*
 * Pestaña Más, vista Pomodoro. El estado vive en la PC; aquí solo se cuenta hacia la hora
 * de fin (en el reloj de la PC) y se dibuja. Al terminar, la PC manda el aviso con pitido.
 */
(function () {
  'use strict';

  var conexion = window.panel.conexion;
  var $ = function (id) { return document.getElementById(id); };
  var seccion = $('pestana-mas');
  var estado = null;

  function restante() {
    if (!estado) { return 0; }
    if (estado.estado === 'corriendo' && estado.fin) {
      return Math.max(0, (estado.fin - conexion.horaServidor()) / 1000);
    }
    return estado.restante;
  }

  function mmss(segundos) {
    var s = Math.ceil(segundos);
    var m = Math.floor(s / 60);
    s = s % 60;
    return (m < 10 ? '0' : '') + m + ':' + (s < 10 ? '0' : '') + s;
  }

  function visible() {
    return seccion.classList.contains('activa') && !$('x-pomodoro').hidden;
  }

  function pintar() {
    if (!estado || !visible()) { return; }
    var r = restante();
    $('p-fase').textContent = estado.nombre + (estado.estado === 'pausado' ? ' · en pausa' : estado.estado === 'detenido' ? ' · listo' : '');
    $('p-tiempo').textContent = mmss(r);
    $('p-relleno').style.width = (100 * (1 - r / estado.duracion)).toFixed(2) + '%';
    var puntos = '';
    var enCiclo = estado.completados % estado.ciclos_para_largo;
    for (var i = 0; i < estado.ciclos_para_largo; i++) { puntos += i < enCiclo ? '[#]' : '[ ]'; }
    $('p-info').textContent = puntos + '  ' + estado.completados + ' completados · sigue: ' + estado.siguiente.toLowerCase();
    var iniciar = $('p-iniciar');
    iniciar.textContent = estado.estado === 'corriendo' ? 'Pausar' : estado.estado === 'pausado' ? 'Reanudar' : 'Iniciar';
    seccion.querySelector('.pomodoro').classList.toggle('descanso', estado.fase !== 'trabajo');
  }

  conexion.on('pomodoro.estado', function (datos) { estado = datos; pintar(); });
  $('p-iniciar').addEventListener('click', function () {
    conexion.enviar(estado && estado.estado === 'corriendo' ? 'pomodoro.pausar' : 'pomodoro.iniciar', {});
  });
  $('p-saltar').addEventListener('click', function () { conexion.enviar('pomodoro.saltar', {}); });

  // Reiniciar pide un segundo toque (borra la cuenta de pomodoros).
  var confirmando = null;
  $('p-reiniciar').addEventListener('click', function () {
    var boton = this;
    if (!confirmando) {
      boton.textContent = '¿Seguro?';
      confirmando = setTimeout(function () { confirmando = null; boton.textContent = 'Reiniciar'; }, 3000);
      return;
    }
    clearTimeout(confirmando);
    confirmando = null;
    boton.textContent = 'Reiniciar';
    conexion.enviar('pomodoro.reiniciar', {});
  });

  setInterval(pintar, 500);
  document.addEventListener('vista-mas', pintar);
  document.querySelector('#barra [data-pestana=mas]').addEventListener('click', function () { setTimeout(pintar, 0); });

  // Para la pantalla de descanso.
  window.panel.pomodoro = function () {
    if (!estado || estado.estado !== 'corriendo') { return null; }
    return estado.nombre + ' · ' + mmss(restante());
  };
})();
