/*
 * Pestaña Trabajo: subpestañas, y la vista Lanzar (lanzadores y comandos guardados).
 * Todo sale de config.yaml: aquí solo se manda el id de lo que se toca.
 */
(function () {
  'use strict';

  var conexion = window.panel.conexion;
  var C = Componentes;
  var $ = function (id) { return document.getElementById(id); };
  var LINEAS_MAXIMAS = 300;
  var ETIQUETAS = { comando: 'app', url: 'web', abrir: 'abrir' };

  var seccion = $('pestana-trabajo');
  var vistaActual = C.subpestanas(seccion, 'w-', 'vista-trabajo', function (nombre) {
    window.panel.vistaTrabajo = nombre;
    if (nombre === 'lanzar') { pintarComandos(); pintarSalida(true); }
  });

  function visible() {
    // vistaActual aún no existe durante la primera llamada de subpestanas.
    return !!vistaActual && seccion.classList.contains('activa') && vistaActual() === 'lanzar';
  }
  function ahora() { return conexion.horaServidor(); }

  /* ---------- Lanzadores ---------- */
  var comandos = [];                       // [{id, nombre}]
  var ejecuciones = {};                    // id → {corriendo, codigo, detenido, inicio, fin}
  var salidas = {};                        // id → {lineas: [], enCurso: ''}
  var seleccionado = Almacen.leer('comando-actual');

  conexion.on('lanzadores.lista', function (datos) {
    var caja = $('w-lanzadores');
    C.vaciar(caja);
    if (!datos.lanzadores.length) {
      caja.innerHTML = '<p class="nota">// sin lanzadores. Agrégalos en config.yaml → lanzadores</p>';
    }
    datos.lanzadores.forEach(function (l) {
      var boton = document.createElement('button');
      boton.type = 'button';
      boton.className = 'lanzador';
      boton.innerHTML = '<span class="lanzador-tipo"></span><span class="lanzador-nombre"></span>';
      boton.firstChild.textContent = ETIQUETAS[l.tipo] || l.tipo;
      boton.lastChild.textContent = l.nombre;
      boton.addEventListener('click', function () {
        conexion.enviar('lanzador.abrir', { id: l.id });
        window.panel.mostrarAviso('Abriendo ' + l.nombre);
      });
      caja.appendChild(boton);
    });

    comandos = datos.comandos;
    if (comandos.length && !comandos.some(function (c) { return c.id === seleccionado; })) {
      seleccionado = comandos[0].id;
    }
    pintarComandos();
    pintarSalida(true);
  });

  /* ---------- Comandos guardados ---------- */
  function textoEstado(id) {
    var e = ejecuciones[id];
    if (!e) { return '// sin correr'; }
    if (e.corriendo) { return 'corriendo · ' + C.hace(e.inicio, ahora()); }
    if (e.detenido) { return 'detenido · hace ' + C.hace(e.fin, ahora()); }
    return (e.codigo === 0 ? 'terminó bien' : 'falló (' + e.codigo + ')') + ' · hace ' + C.hace(e.fin, ahora());
  }

  function pintarComandos() {
    if (!visible()) { return; }
    var caja = $('w-comandos');
    C.vaciar(caja);
    if (!comandos.length) {
      caja.innerHTML = '<p class="nota">// sin comandos. Agrégalos en config.yaml → comandos_guardados</p>';
      return;
    }
    comandos.forEach(function (c) {
      var e = ejecuciones[c.id];
      var fila = document.createElement('div');
      fila.className = 'fila-comando' + (c.id === seleccionado ? ' elegido' : '') +
        (e && e.corriendo ? ' corriendo' : '') + (e && !e.corriendo && e.codigo !== 0 && !e.detenido ? ' fallo' : '');
      var texto = document.createElement('div');
      texto.className = 'comando-texto';
      texto.innerHTML = '<span class="comando-nombre"></span><span class="comando-estado"></span>';
      texto.firstChild.textContent = c.nombre;
      texto.lastChild.textContent = textoEstado(c.id);
      texto.addEventListener('click', function () { elegir(c.id); });
      var boton = document.createElement('button');
      boton.type = 'button';
      var corriendo = e && e.corriendo;
      boton.textContent = corriendo ? 'Detener' : 'Correr';
      boton.addEventListener('click', function () {
        elegir(c.id);
        conexion.enviar(corriendo ? 'comando.detener' : 'comando.correr', { id: c.id });
      });
      fila.appendChild(texto);
      fila.appendChild(boton);
      caja.appendChild(fila);
    });
  }

  function elegir(id) {
    seleccionado = id;
    Almacen.guardar('comando-actual', id);
    if (!salidas[id] && ejecuciones[id]) { conexion.enviar('comando.salida', { id: id }); }
    pintarComandos();
    pintarSalida(true);
  }

  function pintarSalida(alFinal) {
    if (!visible()) { return; }
    var pre = $('w-salida');
    var comando = comandos.filter(function (c) { return c.id === seleccionado; })[0];
    $('w-salida-nombre').textContent = comando ? '> ' + comando.nombre : '// elige un comando';
    $('w-salida-estado').textContent = comando ? textoEstado(comando.id) : '';
    var s = salidas[seleccionado];
    var abajo = pre.scrollTop + pre.clientHeight >= pre.scrollHeight - 30;
    pre.textContent = s ? s.lineas.concat(s.enCurso ? [s.enCurso] : []).join('\n') :
      (comando && !ejecuciones[comando.id] ? '// toca Correr para ver la salida aquí' : '');
    if (abajo || alFinal) { pre.scrollTop = pre.scrollHeight; }
  }

  conexion.on('comando.estado', function (datos) {
    ejecuciones = datos.ejecuciones;
    Object.keys(ejecuciones).forEach(function (id) {
      if (!salidas[id] && id === seleccionado) { conexion.enviar('comando.salida', { id: id }); }
    });
    pintarComandos();
    pintarSalida(false);
  });

  conexion.on('comando.salida', function (datos) {
    salidas[datos.id] = { lineas: datos.lineas.slice(-LINEAS_MAXIMAS), enCurso: '' };
    if (datos.id === seleccionado) { pintarSalida(true); }
  });

  conexion.on('comando.lineas', function (datos) {
    var s = salidas[datos.id] || (salidas[datos.id] = { lineas: [], enCurso: '' });
    if (datos.lineas.length) {
      s.lineas = s.lineas.concat(datos.lineas);
      if (s.lineas.length > LINEAS_MAXIMAS) { s.lineas = s.lineas.slice(-LINEAS_MAXIMAS); }
    }
    if (datos.en_curso !== null && datos.en_curso !== undefined) { s.enCurso = datos.en_curso; }
    if (datos.id === seleccionado) { pintarSalida(false); }
  });

  // Los "hace X min" se refrescan solos de vez en cuando.
  setInterval(function () {
    if (visible()) { pintarComandos(); $('w-salida-estado').textContent = seleccionado ? textoEstado(seleccionado) : ''; }
  }, 10000);

  document.querySelector('#barra [data-pestana=trabajo]').addEventListener('click', function () {
    setTimeout(function () { pintarComandos(); pintarSalida(true); }, 0);
  });
})();
