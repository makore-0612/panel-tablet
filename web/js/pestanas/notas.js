/*
 * Pestaña Trabajo, vista Notas: un texto que se guarda solo en datos/notas.json de la PC.
 * Mientras no llegue la confirmación del servidor, el texto se respalda en la tablet
 * (Almacen) y se vuelve a mandar al reconectar: no se pierde aunque se caiga la conexión.
 */
(function () {
  'use strict';

  var conexion = window.panel.conexion;
  var C = Componentes;
  var $ = function (id) { return document.getElementById(id); };
  var ESPERA_GUARDAR = 1000;
  var campo = $('w-notas-texto');
  var etiqueta = $('w-notas-estado');
  var pendiente = Almacen.leer('notas-pendiente');   // texto aún no confirmado por la PC
  var actualizado = 0;
  var temporizador = null;

  if (typeof pendiente === 'string') { campo.value = pendiente; } else { pendiente = null; }

  function mostrarEstado() {
    if (pendiente !== null) {
      etiqueta.textContent = conexion.estado === 'conectado' ? 'guardando...' : 'sin conexión: se guarda al volver';
      etiqueta.className = 'nota-estado pendiente';
    } else {
      etiqueta.textContent = actualizado ? 'guardado · hace ' + C.hace(actualizado, conexion.horaServidor()) : '';
      etiqueta.className = 'nota-estado';
    }
  }

  function guardar() {
    clearTimeout(temporizador);
    temporizador = null;
    if (pendiente !== null) { conexion.enviar('notas.guardar', { texto: pendiente }); }
    mostrarEstado();
  }

  campo.addEventListener('input', function () {
    pendiente = campo.value;
    Almacen.guardar('notas-pendiente', pendiente);
    mostrarEstado();
    clearTimeout(temporizador);
    temporizador = setTimeout(guardar, ESPERA_GUARDAR);
  });
  campo.addEventListener('blur', guardar);

  conexion.on('notas.estado', function (datos) {
    actualizado = datos.actualizado;
    if (pendiente !== null) {
      if (datos.texto === pendiente) {
        pendiente = null;
        Almacen.borrar('notas-pendiente');
      } else if (!temporizador) {
        guardar();   // hay cambios locales sin confirmar: ganan y se reenvían
        return;
      }
    } else if (campo.value !== datos.texto) {
      // Cambió en otra tablet: se reemplaza conservando más o menos la posición del cursor.
      var posicion = campo.selectionStart;
      campo.value = datos.texto;
      if (document.activeElement === campo) { campo.selectionStart = campo.selectionEnd = Math.min(posicion, campo.value.length); }
    }
    mostrarEstado();
  });

  conexion.on('estado', function (nuevo) {
    if (nuevo === 'conectado' && pendiente !== null) { guardar(); }
    mostrarEstado();
  });

  setInterval(function () { if (!$('w-notas').hidden) { mostrarEstado(); } }, 15000);
})();
