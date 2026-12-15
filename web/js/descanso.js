/*
 * Pantalla de descanso: tras X minutos sin tocar la tablet (descanso.config de la PC) se
 * pone un reloj grande sobre fondo negro y, si está activado, el cielo de esta noche con las
 * estrellas que calcula la PC. Un toque la quita (sin activar lo que esté debajo).
 *
 * Mientras está puesta, window.panel.descansando = true: las pestañas con gráficas dejan de
 * repintarse por debajo.
 */
(function () {
  'use strict';

  var conexion = window.panel.conexion;
  var C = Componentes;
  var $ = function (id) { return document.getElementById(id); };
  var capa = $('descanso');
  var lienzo = $('descanso-cielo');
  var DIAS = ['domingo', 'lunes', 'martes', 'miércoles', 'jueves', 'viernes', 'sábado'];
  var MESES = ['enero', 'febrero', 'marzo', 'abril', 'mayo', 'junio', 'julio', 'agosto', 'septiembre',
    'octubre', 'noviembre', 'diciembre'];

  var config = { minutos: 5, cielo: true };
  var cielo = null;
  var ultimaActividad = Date.now();
  var reloj = null;
  window.panel.descansando = false;

  function dos(n) { return n < 10 ? '0' + n : String(n); }

  /* ---------- Cielo ---------- */
  function radioEstrella(mag) { return Math.max(0.7, 3.4 - mag * 0.85); }

  function dibujarCielo() {
    var ancho = lienzo.clientWidth, alto = lienzo.clientHeight;
    if (lienzo.width !== ancho || lienzo.height !== alto) { lienzo.width = ancho; lienzo.height = alto; }
    var ctx = lienzo.getContext('2d');
    ctx.fillStyle = '#000';
    ctx.fillRect(0, 0, ancho, alto);
    if (!config.cielo || !cielo) { return; }

    var r = alto / 2 - 14;
    var cx = ancho - alto / 2 - 10, cy = alto / 2;
    function punto(e) { return [cx + e.x * r, cy + e.y * r]; }

    // Horizonte y puntos cardinales (mirando hacia arriba: este a la izquierda).
    ctx.strokeStyle = 'rgba(255, 59, 47, 0.25)';
    ctx.lineWidth = 1;
    ctx.beginPath();
    ctx.arc(cx, cy, r, 0, Math.PI * 2);
    ctx.stroke();
    ctx.fillStyle = 'rgba(255, 138, 120, 0.5)';
    ctx.font = '13px "Droid Sans Mono", monospace';
    ctx.textAlign = 'center';
    ctx.fillText('N', cx, cy - r + 16);
    ctx.fillText('S', cx, cy + r - 6);
    ctx.fillText('E', cx - r + 10, cy + 4);
    ctx.fillText('O', cx + r - 10, cy + 4);

    // Constelaciones.
    ctx.strokeStyle = 'rgba(255, 59, 47, 0.28)';
    ctx.beginPath();
    cielo.lineas.forEach(function (par) {
      var a = punto(cielo.estrellas[par[0]]), b = punto(cielo.estrellas[par[1]]);
      ctx.moveTo(a[0], a[1]);
      ctx.lineTo(b[0], b[1]);
    });
    ctx.stroke();

    // Estrellas; nombre a las más brillantes.
    cielo.estrellas.forEach(function (e) {
      var p = punto(e);
      ctx.fillStyle = e.mag < 1 ? '#fff4ec' : 'rgba(255, 228, 214, 0.85)';
      ctx.beginPath();
      ctx.arc(p[0], p[1], radioEstrella(e.mag), 0, Math.PI * 2);
      ctx.fill();
      if (e.mag < 0.9) {
        ctx.fillStyle = 'rgba(255, 138, 120, 0.55)';
        ctx.font = '11px "Droid Sans Mono", monospace';
        ctx.fillText(e.nombre, p[0], p[1] - 7);
      }
    });
  }

  /* ---------- Reloj ---------- */
  function pintarReloj() {
    var f = C.horaPC(conexion);
    var h = f.getUTCHours();
    $('descanso-hora').textContent = (h % 12 || 12) + ':' + dos(f.getUTCMinutes());
    $('descanso-fecha').textContent = (h < 12 ? 'a.m.' : 'p.m.') + ' · ' + DIAS[f.getUTCDay()] + ' ' +
      f.getUTCDate() + ' de ' + MESES[f.getUTCMonth()];
    var extras = [];
    var clima = window.panel.clima && window.panel.clima();
    var pomodoro = window.panel.pomodoro && window.panel.pomodoro();
    if (clima) { extras.push(clima); }
    if (pomodoro) { extras.push(pomodoro); }
    $('descanso-info').textContent = extras.join('\n');
    // Corre unos px cada minuto para no marcar la pantalla.
    var minuto = f.getUTCMinutes();
    var centro = capa.querySelector('.descanso-centro');
    centro.style.transform = 'translate(' + ((minuto % 5) * 6 - 12) + 'px, ' + ((minuto % 7) * 5 - 15) + 'px)';
  }

  /* ---------- Activar / quitar ---------- */
  function activar() {
    if (!capa.hidden) { return; }
    capa.hidden = false;
    capa.classList.toggle('con-cielo', !!(config.cielo && cielo));
    window.panel.descansando = true;
    dibujarCielo();
    pintarReloj();
    reloj = setInterval(pintarReloj, 1000);
  }

  function quitar() {
    capa.hidden = true;
    window.panel.descansando = false;
    clearInterval(reloj);
    ultimaActividad = Date.now();
  }

  // El toque que la quita lo recibe la capa misma: no llega a los botones de abajo.
  capa.addEventListener('click', quitar);

  function actividad() { ultimaActividad = Date.now(); }
  document.addEventListener('touchstart', actividad, true);
  document.addEventListener('mousedown', actividad, true);
  document.addEventListener('keydown', actividad, true);

  setInterval(function () {
    var token = $('pantalla-token');
    if (capa.hidden && token.hidden && Date.now() - ultimaActividad > config.minutos * 60000) { activar(); }
  }, 5000);

  conexion.on('descanso.config', function (datos) { config = datos; });
  conexion.on('cielo.estrellas', function (datos) {
    cielo = datos;
    if (!capa.hidden) { capa.classList.toggle('con-cielo', !!config.cielo); dibujarCielo(); }
  });
  window.addEventListener('resize', function () { if (!capa.hidden) { dibujarCielo(); } });

  window.panel.descanso = { activar: activar, quitar: quitar };
})();
