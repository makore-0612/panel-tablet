/*
 * Pestaña Trackpad.
 *   1 dedo moviendo        → mueve el cursor (deltas sumados y enviados una vez por cuadro)
 *   toque                  → clic izquierdo (espera un instante por si es doble toque)
 *   doble toque            → doble clic
 *   doble toque y arrastra → mantener el botón izquierdo y arrastrar
 *   toque con 2 dedos      → clic derecho
 *   2 dedos moviendo       → scroll
 * Más los botones IZQ/DER (se pueden mantener presionados) y un teclado con teclas especiales.
 */
(function () {
  'use strict';

  var conexion = window.panel.conexion;
  var C = Componentes;
  var $ = function (id) { return document.getElementById(id); };

  var TOQUE_MAX_MS = 220;      // un toque dura menos que esto...
  var TOQUE_MAX_PX = 16;       // ...y se mueve menos que esto
  var DOBLE_TOQUE_MS = 250;    // ventana para que el segundo toque cuente como doble

  var area = $('t-area');

  /* ---------- Envío agrupado por cuadro ---------- */
  var movX = 0, movY = 0, scrollX = 0, scrollY = 0, cuadroPedido = false;

  function vaciar() {
    cuadroPedido = false;
    if (movX || movY) {
      conexion.enviar('trackpad.mover', { dx: movX, dy: movY });
      movX = 0; movY = 0;
    }
    if (scrollX || scrollY) {
      conexion.enviar('trackpad.scroll', { dx: scrollX, dy: scrollY });
      scrollX = 0; scrollY = 0;
    }
  }

  function pedirCuadro() {
    if (!cuadroPedido) {
      cuadroPedido = true;
      window.requestAnimationFrame(vaciar);
    }
  }

  /* ---------- Gestos ---------- */
  var gesto = null;            // datos del gesto en curso
  var clicPendiente = null;    // temporizador del clic simple (espera por doble toque)
  var finUltimoToque = 0;

  function centro(toques) {
    var x = 0, y = 0;
    for (var i = 0; i < toques.length; i++) { x += toques[i].clientX; y += toques[i].clientY; }
    return { x: x / toques.length, y: y / toques.length };
  }

  area.addEventListener('touchstart', function (e) {
    e.preventDefault();
    var toques = e.targetTouches;
    var c = centro(toques);
    if (!gesto) {
      var segundo = clicPendiente !== null && Date.now() - finUltimoToque < DOBLE_TOQUE_MS;
      if (segundo) { clearTimeout(clicPendiente); clicPendiente = null; }
      gesto = { inicio: Date.now(), dedos: toques.length, recorrido: 0, ultimo: c, segundoToque: segundo, arrastrando: false };
    } else {
      gesto.dedos = Math.max(gesto.dedos, toques.length);
      gesto.ultimo = c;   // al entrar otro dedo cambia el centro: no es movimiento real
    }
  });

  area.addEventListener('touchmove', function (e) {
    e.preventDefault();
    if (!gesto) { return; }
    var toques = e.targetTouches;
    var c = centro(toques);
    var dx = c.x - gesto.ultimo.x;
    var dy = c.y - gesto.ultimo.y;
    gesto.ultimo = c;
    gesto.recorrido += Math.abs(dx) + Math.abs(dy);

    if (toques.length >= 2) {
      scrollX += dx; scrollY += dy;
      pedirCuadro();
      return;
    }
    if (gesto.dedos > 1) { return; }   // quedó un dedo tras un gesto de dos: se ignora

    if (gesto.segundoToque && !gesto.arrastrando && gesto.recorrido > TOQUE_MAX_PX) {
      gesto.arrastrando = true;
      conexion.enviar('trackpad.presionar', { boton: 'izq' });
    }
    movX += dx; movY += dy;
    pedirCuadro();
  });

  function terminar(e) {
    e.preventDefault();
    if (!gesto || e.targetTouches.length > 0) {
      if (gesto && e.targetTouches.length > 0) { gesto.ultimo = centro(e.targetTouches); }
      return;
    }
    var g = gesto;
    gesto = null;
    vaciar();
    var fueToque = Date.now() - g.inicio < TOQUE_MAX_MS && g.recorrido < TOQUE_MAX_PX;

    if (g.dedos >= 2) {
      if (fueToque) { conexion.enviar('trackpad.clic', { boton: 'der' }); }
    } else if (g.arrastrando) {
      conexion.enviar('trackpad.soltar', { boton: 'izq' });
    } else if (g.segundoToque) {
      // Segundo toque sin arrastrar: doble clic si fue rápido; si se quedó quieto mucho rato, clic simple.
      conexion.enviar('trackpad.clic', { boton: 'izq', veces: fueToque ? 2 : 1 });
    } else if (fueToque) {
      finUltimoToque = Date.now();
      clicPendiente = setTimeout(function () {
        clicPendiente = null;
        conexion.enviar('trackpad.clic', { boton: 'izq' });
      }, DOBLE_TOQUE_MS);
    }
  }
  area.addEventListener('touchend', terminar);
  area.addEventListener('touchcancel', terminar);

  /* ---------- Botones físicos IZQ / DER (se pueden mantener) ---------- */
  ['izq', 'der'].forEach(function (boton) {
    C.alTocar($('t-' + boton),
      function () { conexion.enviar('trackpad.presionar', { boton: boton }); },
      function () { conexion.enviar('trackpad.soltar', { boton: boton }); });
  });

  /* ---------- Teclado ---------- */
  var panelTeclado = $('t-teclado');
  var campo = $('t-campo');
  var CENTINELA = '·';         // el campo nunca queda vacío: así se detecta el retroceso en Android
  var componiendo = false;
  var modificadores = {};      // nombre → true

  function modificadoresActivos() {
    var lista = [];
    for (var nombre in modificadores) { if (modificadores[nombre]) { lista.push(nombre); } }
    return lista;
  }

  function limpiarModificadores() {
    modificadores = {};
    var botones = panelTeclado.querySelectorAll('[data-mod]');
    for (var i = 0; i < botones.length; i++) { botones[i].classList.remove('activo'); }
  }

  function enviarTecla(tecla) {
    conexion.enviar('teclado.tecla', { tecla: tecla, modificadores: modificadoresActivos() });
    limpiarModificadores();
  }

  function reiniciarCampo() {
    campo.value = CENTINELA;
    try { campo.setSelectionRange(CENTINELA.length, CENTINELA.length); } catch (e) { /* sin foco */ }
  }

  function procesarCampo() {
    var valor = campo.value;
    if (valor.indexOf(CENTINELA) !== 0) {
      // Se borró el centinela: fue un retroceso (lo que quede escrito después también se manda).
      enviarTecla('retroceso');
      valor = valor.replace(CENTINELA, '');
    } else {
      valor = valor.slice(CENTINELA.length);
    }
    if (valor) {
      var mods = modificadoresActivos();
      if (mods.length && valor.length === 1) {
        enviarTecla(valor);                 // ej. Ctrl + c
      } else {
        conexion.enviar('teclado.texto', { texto: valor });
      }
    }
    reiniciarCampo();
  }

  campo.addEventListener('compositionstart', function () { componiendo = true; });
  campo.addEventListener('compositionend', function () { componiendo = false; procesarCampo(); });
  campo.addEventListener('input', function () { if (!componiendo) { procesarCampo(); } });
  campo.addEventListener('keydown', function (e) {
    if (e.keyCode === 13) {
      e.preventDefault();
      componiendo = false;
      procesarCampo();
      enviarTecla('enter');
    }
  });

  var teclas = panelTeclado.querySelectorAll('[data-tecla]');
  for (var i = 0; i < teclas.length; i++) {
    (function (boton) {
      C.alTocar(boton, function () { enviarTecla(boton.getAttribute('data-tecla')); });
    })(teclas[i]);
  }
  var mods = panelTeclado.querySelectorAll('[data-mod]');
  for (var j = 0; j < mods.length; j++) {
    (function (boton) {
      C.alTocar(boton, function () {
        var nombre = boton.getAttribute('data-mod');
        modificadores[nombre] = !modificadores[nombre];
        boton.classList.toggle('activo', modificadores[nombre]);
      });
    })(mods[j]);
  }

  $('t-abrir-teclado').addEventListener('click', function () {
    var abrir = panelTeclado.hidden;
    panelTeclado.hidden = !abrir;
    this.classList.toggle('activo', abrir);
    if (abrir) {
      reiniciarCampo();
      campo.focus();
    } else {
      campo.blur();
      limpiarModificadores();
    }
  });

  reiniciarCampo();
})();
