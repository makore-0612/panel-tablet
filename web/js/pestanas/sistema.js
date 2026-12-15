/*
 * Pestaña Sistema, vista Monitor: CPU, RAM, GPU, red, disco y temperaturas con 60 s de historial.
 * El servidor guarda el historial y lo manda al conectar; luego llega una muestra por segundo.
 */
(function () {
  'use strict';

  var conexion = window.panel.conexion;
  var G = Graficas;
  var $ = function (id) { return document.getElementById(id); };
  var MUESTRAS = 60;
  var ROJO = '#ff3b2f', AMBAR = '#d9822b';

  var seccion = $('pestana-sistema');

  /* ---------- Subpestañas Monitor / Vigilante ---------- */
  var botonesVista = seccion.querySelectorAll('[data-vista]');
  function mostrarVista(nombre) {
    for (var i = 0; i < botonesVista.length; i++) {
      var boton = botonesVista[i];
      var activa = boton.getAttribute('data-vista') === nombre;
      boton.classList.toggle('activa', activa);
      $('s-' + boton.getAttribute('data-vista')).hidden = !activa;
    }
    Almacen.guardar('vista-sistema', nombre);
    window.panel.vistaSistema = nombre;
    pintar();
  }
  for (var i = 0; i < botonesVista.length; i++) {
    botonesVista[i].addEventListener('click', function () { mostrarVista(this.getAttribute('data-vista')); });
  }

  /* ---------- Historial ---------- */
  var series = {};
  var ultimo = null;

  function agregar(nombre, valor) {
    var lista = series[nombre] || (series[nombre] = []);
    lista.push(valor === undefined ? null : valor);
    if (lista.length > MUESTRAS) { lista.shift(); }
  }

  conexion.on('sistema.historial', function (datos) {
    series = datos.series || {};
  });

  conexion.on('sistema.estado', function (estado) {
    ultimo = estado;
    agregar('cpu', estado.cpu.total);
    agregar('ram', estado.ram.uso);
    agregar('gpu', estado.gpu ? estado.gpu.uso : null);
    agregar('subida', estado.red.subida);
    agregar('bajada', estado.red.bajada);
    agregar('lectura', estado.disco.lectura);
    agregar('escritura', estado.disco.escritura);
    agregar('temp_cpu', estado.temp_cpu);
    agregar('temp_gpu', estado.gpu ? estado.gpu.temp : null);
    pintar();
  });

  function visible() {
    return !window.panel.descansando && seccion.classList.contains('activa') && !$('s-monitor').hidden;
  }

  function texto(id, valor) { $(id).textContent = valor; }
  function serie(nombre) { return series[nombre] || []; }

  /* ---------- Dibujo (solo si se ve) ---------- */
  function pintar() {
    if (!ultimo || !visible()) { return; }
    var e = ultimo;

    texto('s-cpu-valor', Math.round(e.cpu.total) + '%');
    texto('s-cpu-sub', e.cpu.nucleos.length + ' hilos');
    G.dibujar($('s-cpu-grafica'), [{ valores: serie('cpu'), color: ROJO, relleno: true }], { max: 100, puntos: MUESTRAS });
    G.barras($('s-cpu-nucleos'), e.cpu.nucleos, ROJO);

    texto('s-ram-valor', Math.round(e.ram.uso) + '%');
    texto('s-ram-sub', e.ram.usada + ' / ' + e.ram.total + ' GB');
    G.dibujar($('s-ram-grafica'), [{ valores: serie('ram'), color: ROJO, relleno: true }], { max: 100, puntos: MUESTRAS });

    if (e.gpu) {
      texto('s-gpu-valor', e.gpu.uso + '%');
      var detalles = ['VRAM ' + (e.gpu.vram_usada / 1024).toFixed(1) + '/' + Math.round(e.gpu.vram_total / 1024) + ' GB'];
      if (e.gpu.ventilador !== null) { detalles.push('fan ' + e.gpu.ventilador + '%'); }
      if (e.gpu.potencia !== null) { detalles.push(e.gpu.potencia + ' W'); }
      texto('s-gpu-sub', detalles.join(' · '));
      G.dibujar($('s-gpu-grafica'), [{ valores: serie('gpu'), color: ROJO, relleno: true }], { max: 100, puntos: MUESTRAS });
    } else {
      texto('s-gpu-valor', '--');
      texto('s-gpu-sub', '// no disponible');
    }

    texto('s-red-valor', '↓ ' + G.bytesPorSegundo(e.red.bajada));
    texto('s-red-sub', '↑ ' + G.bytesPorSegundo(e.red.subida));
    var rRed = G.dibujar($('s-red-grafica'), [
      { valores: serie('bajada'), color: ROJO, relleno: true },
      { valores: serie('subida'), color: AMBAR }
    ], { maxMinimo: 10240, puntos: MUESTRAS });
    texto('s-red-escala', 'máx ' + G.bytesPorSegundo(rRed.max));

    texto('s-disco-valor', 'L ' + G.bytesPorSegundo(e.disco.lectura));
    texto('s-disco-sub', 'E ' + G.bytesPorSegundo(e.disco.escritura) + '  ·  ' +
      e.disco.unidades.map(function (u) { return u.unidad + ' ' + u.uso + '%'; }).join('  '));
    var rDisco = G.dibujar($('s-disco-grafica'), [
      { valores: serie('lectura'), color: ROJO, relleno: true },
      { valores: serie('escritura'), color: AMBAR }
    ], { maxMinimo: 102400, puntos: MUESTRAS });
    texto('s-disco-escala', 'máx ' + G.bytesPorSegundo(rDisco.max));

    var partes = [];
    if (e.temp_cpu !== null) { partes.push('CPU ' + Math.round(e.temp_cpu) + '°'); }
    if (e.gpu) { partes.push('GPU ' + e.gpu.temp + '°'); }
    texto('s-temp-valor', partes.length ? partes[0] : '--');
    texto('s-temp-sub', e.temp_cpu === null
      ? (e.gpu ? 'GPU ' + e.gpu.temp + '° · CPU: sin sensor' : '// sin sensores')
      : partes.join(' · '));
    G.dibujar($('s-temp-grafica'), [
      { valores: serie('temp_cpu'), color: ROJO },
      { valores: serie('temp_gpu'), color: AMBAR }
    ], { min: 20, max: 100, puntos: MUESTRAS });
  }

  // Al volver a la pestaña se dibuja enseguida, sin esperar la siguiente muestra.
  var botonPestana = document.querySelector('#barra [data-pestana=sistema]');
  botonPestana.addEventListener('click', function () { setTimeout(pintar, 0); });

  mostrarVista(Almacen.leer('vista-sistema') === 'vigilante' ? 'vigilante' : 'monitor');
})();
