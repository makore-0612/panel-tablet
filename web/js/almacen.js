/*
 * Almacén: localStorage protegido con try/catch. Si el navegador lo bloquea,
 * guarda en memoria para que el panel siga funcionando (aunque se olvide al recargar).
 */
var Almacen = (function () {
  'use strict';
  var memoria = {};
  var PREFIJO = 'panel.';

  function leer(clave) {
    try {
      var valor = window.localStorage.getItem(PREFIJO + clave);
      if (valor !== null) { return valor; }
    } catch (e) { /* sin localStorage */ }
    return Object.prototype.hasOwnProperty.call(memoria, clave) ? memoria[clave] : null;
  }

  function guardar(clave, valor) {
    memoria[clave] = valor;
    try { window.localStorage.setItem(PREFIJO + clave, valor); } catch (e) { /* sin localStorage */ }
  }

  function borrar(clave) {
    delete memoria[clave];
    try { window.localStorage.removeItem(PREFIJO + clave); } catch (e) { /* sin localStorage */ }
  }

  return { leer: leer, guardar: guardar, borrar: borrar };
})();
