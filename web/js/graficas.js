/*
 * Gráficas mínimas en <canvas>, dibujadas a mano (Chart.js es demasiado pesado para la Vox).
 * Se redibujan como mucho una vez por segundo y solo cuando están visibles.
 */
var Graficas = (function () {
  'use strict';

  var COLOR_REJILLA = 'rgba(255, 59, 47, 0.10)';

  /* Ajusta la resolución del canvas a su tamaño en pantalla (1 px de diseño = 1 px real). */
  function preparar(canvas) {
    var ancho = canvas.clientWidth;
    var alto = canvas.clientHeight;
    if (canvas.width !== ancho || canvas.height !== alto) {
      canvas.width = ancho;
      canvas.height = alto;
    }
    var ctx = canvas.getContext('2d');
    ctx.clearRect(0, 0, ancho, alto);
    return ctx;
  }

  function rango(series, opciones) {
    if (typeof opciones.max === 'number') {
      return { min: opciones.min || 0, max: opciones.max };
    }
    var min = Infinity, max = -Infinity;
    series.forEach(function (serie) {
      serie.valores.forEach(function (v) {
        if (v === null || v === undefined) { return; }
        if (v < min) { min = v; }
        if (v > max) { max = v; }
      });
    });
    if (min === Infinity) { return { min: 0, max: 1 }; }
    if (opciones.desdeCero !== false) { min = Math.min(0, min); }
    if (typeof opciones.maxMinimo === 'number') { max = Math.max(max, opciones.maxMinimo); }
    if (max === min) { max = min + 1; }
    var margen = (max - min) * 0.08;
    return { min: opciones.desdeCero === false ? min - margen : min, max: max + margen };
  }

  /*
   * series: [{ valores: [...], color: '#f00', relleno: true }]
   * opciones: { max, min, maxMinimo, desdeCero (true), puntos (casillas del eje X) }
   * Los datos nuevos quedan a la derecha. Los null cortan la línea.
   * Regresa el rango usado ({min, max}) para poder rotularlo.
   */
  function dibujar(canvas, series, opciones) {
    opciones = opciones || {};
    var ctx = preparar(canvas);
    var ancho = canvas.width, alto = canvas.height;
    var r = rango(series, opciones);

    ctx.strokeStyle = COLOR_REJILLA;
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (var i = 1; i < 4; i++) {
      var yRejilla = Math.round(alto * i / 4) + 0.5;
      ctx.moveTo(0, yRejilla);
      ctx.lineTo(ancho, yRejilla);
    }
    ctx.stroke();

    var casillas = opciones.puntos || 0;
    series.forEach(function (s) { casillas = Math.max(casillas, s.valores.length); });
    if (casillas < 2) { return r; }
    var paso = ancho / (casillas - 1);
    var escalaY = (alto - 4) / (r.max - r.min);

    series.forEach(function (serie) {
      var valores = serie.valores;
      var desfase = casillas - valores.length;
      var x = function (indice) { return (indice + desfase) * paso; };
      var y = function (v) { return alto - 2 - (v - r.min) * escalaY; };

      if (serie.relleno) {
        ctx.fillStyle = serie.colorRelleno || 'rgba(255, 59, 47, 0.18)';
        var abierto = false, primero = 0, ultimo = 0;
        ctx.beginPath();
        for (var a = 0; a < valores.length; a++) {
          var v = valores[a];
          if (v === null || v === undefined) {
            if (abierto) { ctx.lineTo(x(ultimo), alto); ctx.lineTo(x(primero), alto); ctx.closePath(); abierto = false; }
            continue;
          }
          if (!abierto) { ctx.moveTo(x(a), alto); ctx.lineTo(x(a), y(v)); primero = a; abierto = true; }
          else { ctx.lineTo(x(a), y(v)); }
          ultimo = a;
        }
        if (abierto) { ctx.lineTo(x(ultimo), alto); ctx.lineTo(x(primero), alto); ctx.closePath(); }
        ctx.fill();
      }

      ctx.strokeStyle = serie.color || '#ff3b2f';
      ctx.lineWidth = 2;
      ctx.beginPath();
      var trazando = false;
      for (var b = 0; b < valores.length; b++) {
        var w = valores[b];
        if (w === null || w === undefined) { trazando = false; continue; }
        if (trazando) { ctx.lineTo(x(b), y(w)); } else { ctx.moveTo(x(b), y(w)); trazando = true; }
      }
      ctx.stroke();
    });
    return r;
  }

  /* Barras verticales (ej. uso por núcleo), valores 0–100. */
  function barras(canvas, valores, color) {
    var ctx = preparar(canvas);
    var ancho = canvas.width, alto = canvas.height;
    if (!valores.length) { return; }
    var separacion = 2;
    var anchoBarra = (ancho - separacion * (valores.length - 1)) / valores.length;
    for (var i = 0; i < valores.length; i++) {
      var x = i * (anchoBarra + separacion);
      ctx.fillStyle = 'rgba(255, 59, 47, 0.12)';
      ctx.fillRect(x, 0, anchoBarra, alto);
      var h = Math.max(1, Math.round(alto * Math.min(100, valores[i]) / 100));
      ctx.fillStyle = color || '#ff3b2f';
      ctx.fillRect(x, alto - h, anchoBarra, h);
    }
  }

  function bytesPorSegundo(valor) {
    if (valor === null || valor === undefined) { return '-'; }
    var unidades = ['B/s', 'KB/s', 'MB/s', 'GB/s'];
    var i = 0;
    while (valor >= 1024 && i < unidades.length - 1) { valor /= 1024; i++; }
    return (i === 0 || valor >= 100 ? Math.round(valor) : valor.toFixed(1)) + ' ' + unidades[i];
  }

  return { dibujar: dibujar, barras: barras, bytesPorSegundo: bytesPorSegundo };
})();
