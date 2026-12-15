/*
 * Pestaña Más, vista Entregas: alta rápida y lista con cuenta regresiva, ordenada por fecha.
 * En rojo las que vencen en menos de 48 h. Se guardan en datos/entregas.json de la PC.
 */
(function () {
  'use strict';

  var conexion = window.panel.conexion;
  var C = Componentes;
  var $ = function (id) { return document.getElementById(id); };
  var seccion = $('pestana-mas');
  var URGENTE_MS = 48 * 3600 * 1000;
  var DIAS = ['dom', 'lun', 'mar', 'mié', 'jue', 'vie', 'sáb'];
  var MESES = ['ene', 'feb', 'mar', 'abr', 'may', 'jun', 'jul', 'ago', 'sep', 'oct', 'nov', 'dic'];
  var entregas = [];
  var confirmandoId = null, temporizadorConfirmar = null;

  function dos(n) { return n < 10 ? '0' + n : String(n); }

  function visible() {
    return seccion.classList.contains('activa') && !$('x-entregas').hidden;
  }

  // Fecha en la zona de la PC ("lun 15 dic · 23:59").
  function formatear(ms) {
    var zona = conexion.zonaServidor === null ? -new Date().getTimezoneOffset() : conexion.zonaServidor;
    var f = new Date(ms + zona * 60000);
    return DIAS[f.getUTCDay()] + ' ' + f.getUTCDate() + ' ' + MESES[f.getUTCMonth()] + ' · ' +
      dos(f.getUTCHours()) + ':' + dos(f.getUTCMinutes());
  }

  function cuenta(ms) {
    var s = Math.abs(ms) / 1000;
    var d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
    var texto = d ? d + ' d ' + h + ' h' : h ? h + ' h ' + m + ' min' : m + ' min';
    return ms >= 0 ? 'faltan ' + texto : 'venció hace ' + texto;
  }

  function pintar() {
    if (!visible()) { return; }
    var caja = $('e-lista');
    var scroll = caja.scrollTop;
    C.vaciar(caja);
    if (!entregas.length) {
      caja.innerHTML = '<p class="nota">// sin entregas pendientes</p>';
      return;
    }
    var ahora = conexion.horaServidor();
    entregas.forEach(function (e) {
      var falta = e.vence - ahora;
      var fila = document.createElement('div');
      fila.className = 'fila-entrega' + (falta < 0 ? ' vencida' : falta < URGENTE_MS ? ' urgente' : '');
      var texto = document.createElement('div');
      texto.className = 'entrega-texto';
      texto.innerHTML = '<span class="entrega-titulo"></span><span class="entrega-detalle"></span>';
      texto.firstChild.textContent = (e.materia ? e.materia + ' · ' : '') + e.titulo;
      texto.lastChild.textContent = formatear(e.vence) + ' · ' + cuenta(falta);
      var quitar = document.createElement('button');
      quitar.type = 'button';
      quitar.className = 'boton-chico';
      quitar.textContent = confirmandoId === e.id ? '¿Lista?' : 'Hecha';
      quitar.addEventListener('click', function () {
        if (confirmandoId !== e.id) {
          confirmandoId = e.id;
          clearTimeout(temporizadorConfirmar);
          temporizadorConfirmar = setTimeout(function () { confirmandoId = null; pintar(); }, 3000);
          pintar();
          return;
        }
        confirmandoId = null;
        conexion.enviar('entregas.quitar', { id: e.id });
      });
      fila.appendChild(texto);
      fila.appendChild(quitar);
      caja.appendChild(fila);
    });
    caja.scrollTop = scroll;
  }

  conexion.on('entregas.estado', function (datos) {
    entregas = datos.entregas;
    pintar();
  });

  function hoyPC() {
    var f = C.horaPC(conexion);
    return f.getUTCFullYear() + '-' + dos(f.getUTCMonth() + 1) + '-' + dos(f.getUTCDate());
  }

  $('e-agregar').addEventListener('click', function () {
    var titulo = $('e-titulo').value.trim();
    var fecha = $('e-fecha').value;
    if (!titulo) { window.panel.mostrarAviso('Falta qué hay que entregar'); return; }
    if (!/^\d{4}-\d{2}-\d{2}$/.test(fecha)) { window.panel.mostrarAviso('Falta la fecha'); return; }
    var hora = /^\d{2}:\d{2}$/.test($('e-hora').value) ? $('e-hora').value : '23:59';
    conexion.enviar('entregas.agregar', { materia: $('e-materia').value.trim(), titulo: titulo, fecha: fecha + 'T' + hora });
    $('e-titulo').value = '';
    $('e-titulo').blur();
  });

  function alMostrar() {
    if (!$('e-fecha').value) { $('e-fecha').value = hoyPC(); }
    pintar();
  }
  document.addEventListener('vista-mas', alMostrar);
  document.querySelector('#barra [data-pestana=mas]').addEventListener('click', function () { setTimeout(alMostrar, 0); });
  setInterval(pintar, 30000);
})();
