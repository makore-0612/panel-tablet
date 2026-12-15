/*
 * Pestaña Más, vista Clima (Open-Meteo, consultado por la PC cada 30 min): ahora, próximas
 * 24 h (línea de temperatura sobre barras de probabilidad de lluvia) y 3 días.
 */
(function () {
  'use strict';

  var conexion = window.panel.conexion;
  var C = Componentes;
  var $ = function (id) { return document.getElementById(id); };
  var seccion = $('pestana-mas');
  var DIAS = ['Dom', 'Lun', 'Mar', 'Mié', 'Jue', 'Vie', 'Sáb'];
  var clima = null;

  function visible() {
    return seccion.classList.contains('activa') && !$('x-clima').hidden;
  }

  function grados(v) { return v === null || v === undefined ? '--' : Math.round(v) + '°'; }

  function enPC(ms) {
    var zona = conexion.zonaServidor === null ? -new Date().getTimezoneOffset() : conexion.zonaServidor;
    return new Date(ms + zona * 60000);
  }

  function hora(ms) {
    var f = enPC(ms);
    var h = f.getUTCHours();
    return (h % 12 || 12) + (h < 12 ? 'am' : 'pm');
  }

  function dibujarGrafica() {
    var canvas = $('c-grafica');
    var ancho = canvas.clientWidth, alto = canvas.clientHeight;
    if (canvas.width !== ancho || canvas.height !== alto) { canvas.width = ancho; canvas.height = alto; }
    var ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, ancho, alto);
    var horas = clima.horas;
    if (!horas.length) { return; }
    var abajo = 18;                 // espacio para las horas
    var util = alto - abajo - 14;   // y arriba para las etiquetas de temperatura
    var paso = ancho / horas.length;

    // Barras de probabilidad de lluvia (0-100 % sobre todo el alto útil).
    ctx.fillStyle = 'rgba(217, 130, 43, 0.35)';
    horas.forEach(function (h, i) {
      var p = h.lluvia || 0;
      if (p > 0) { ctx.fillRect(i * paso + 1, 14 + util * (1 - p / 100), paso - 2, util * p / 100); }
    });

    // Línea de temperatura.
    var temps = horas.map(function (h) { return h.temp; });
    var min = Math.min.apply(null, temps), max = Math.max.apply(null, temps);
    if (max - min < 4) { var medio = (max + min) / 2; min = medio - 2; max = medio + 2; }
    function y(t) { return 14 + util * (1 - (t - min) / (max - min)); }
    ctx.strokeStyle = '#ff3b2f';
    ctx.lineWidth = 2;
    ctx.beginPath();
    temps.forEach(function (t, i) {
      var x = i * paso + paso / 2;
      if (i === 0) { ctx.moveTo(x, y(t)); } else { ctx.lineTo(x, y(t)); }
    });
    ctx.stroke();

    // Etiquetas cada 3 h: temperatura arriba del punto y hora abajo.
    ctx.font = '12px "Droid Sans Mono", monospace';
    ctx.textAlign = 'center';
    horas.forEach(function (h, i) {
      if (i % 3 !== 0) { return; }
      var x = i * paso + paso / 2;
      ctx.fillStyle = '#ffd6cc';
      ctx.fillText(Math.round(h.temp) + '°', x, Math.max(11, y(h.temp) - 6));
      ctx.fillStyle = '#b5483d';
      ctx.fillText(hora(h.hora), x, alto - 4);
    });
  }

  function pintar() {
    if (!clima || !visible()) { return; }
    if (!clima.disponible) {
      $('c-temp').textContent = '--°';
      $('c-desc').textContent = clima.error || 'Sin datos';
      $('c-detalle').textContent = '';
      $('c-actualizado').textContent = '';
      return;
    }
    var a = clima.actual;
    $('c-temp').textContent = grados(a.temp);
    $('c-desc').textContent = a.descripcion;
    $('c-detalle').textContent = 'Sensación ' + grados(a.sensacion) + '\nHumedad ' + a.humedad + '%\nViento ' +
      Math.round(a.viento) + ' km/h';
    $('c-actualizado').textContent = '// actualizado hace ' + C.hace(clima.actualizado, conexion.horaServidor()) +
      (clima.error ? ' · ' + clima.error : '');
    dibujarGrafica();

    var dias = $('c-dias');
    C.vaciar(dias);
    clima.dias.forEach(function (d, i) {
      var caja = document.createElement('div');
      caja.className = 'clima-dia';
      var f = enPC(d.fecha + 12 * 3600000);   // mediodía: evita brincar de día por la zona
      caja.innerHTML = '<span class="dia-nombre"></span><span class="dia-temps"></span><span class="dia-desc"></span>';
      caja.childNodes[0].textContent = i === 0 ? 'Hoy' : DIAS[f.getUTCDay()];
      caja.childNodes[1].textContent = grados(d.max) + ' / ' + grados(d.min);
      caja.childNodes[2].textContent = d.descripcion + (d.lluvia ? ' · lluvia ' + d.lluvia + '%' : '');
      dias.appendChild(caja);
    });
  }

  conexion.on('clima.estado', function (datos) { clima = datos; pintar(); });
  document.addEventListener('vista-mas', pintar);
  document.querySelector('#barra [data-pestana=mas]').addEventListener('click', function () { setTimeout(pintar, 0); });
  setInterval(pintar, 60000);

  // Para la pantalla de descanso.
  window.panel.clima = function () {
    if (!clima || !clima.disponible) { return null; }
    return grados(clima.actual.temp) + ' · ' + clima.actual.descripcion;
  };
})();
