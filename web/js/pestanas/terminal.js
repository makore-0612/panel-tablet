/*
 * Pestaña Terminal: xterm.js muestra la pseudoconsola de la PC (WebSocket propio, /ws/term).
 *
 * xterm solo muestra (disableStdin). Lo que se teclea entra por un campo propio con el mismo
 * truco del trackpad (un centinela que nunca se borra), porque el teclado de Android en FF68
 * se lleva mal con el textarea oculto de xterm. Las teclas que Android no tiene van en botones.
 *
 * La conexión se abre la primera vez que se muestra la pestaña (así no se arranca un shell
 * en la PC si nunca se usa) y la sesión sobrevive a recargas: al volver se repinta.
 */
(function () {
  'use strict';

  var $ = function (id) { return document.getElementById(id); };
  var seccion = $('pestana-terminal');
  var pantalla = $('term-pantalla');
  var campo = $('term-campo');
  var aviso = $('term-aviso');
  var CENTINELA = '·';
  var FUENTE_MIN = 11, FUENTE_MAX = 20;
  var SECUENCIAS = {
    esc: '\x1b', tab: '\t', enter: '\r', retroceso: '\x7f', 'ctrl-c': '\x03',
    arriba: '\x1b[A', abajo: '\x1b[B', derecha: '\x1b[C', izquierda: '\x1b[D'
  };
  var TEMA = {
    background: '#050101', foreground: '#ff8a78', cursor: '#ff3b2f', cursorAccent: '#050101',
    selection: 'rgba(255, 59, 47, 0.35)',
    black: '#1a0a09', red: '#ff3b2f', green: '#8fcf6a', yellow: '#e6a03c',
    blue: '#6f8fd8', magenta: '#d86fa8', cyan: '#5fc4c4', white: '#d9b8b0',
    brightBlack: '#7a2f29', brightRed: '#ff6a5c', brightGreen: '#b4e88f', brightYellow: '#ffc46b',
    brightBlue: '#9db4ff', brightMagenta: '#ff9bd0', brightCyan: '#8ef0f0', brightWhite: '#ffd6cc'
  };

  var term = null, ajuste = null;
  var ws = null;
  var conectada = false;
  var sinReintentar = false;       // desactivada, token malo o sustituida: espera a que el usuario actúe
  var espera = 500;
  var temporizadorReconexion = null;
  var terminado = false;

  function visible() { return seccion.classList.contains('activa'); }

  /* ---------- xterm ---------- */
  function crearTerminal() {
    var fuente = parseInt(Almacen.leer('term-fuente'), 10) || 15;
    term = new Terminal({
      fontFamily: '"Droid Sans Mono", "DejaVu Sans Mono", Consolas, "Liberation Mono", monospace',
      fontSize: fuente,
      theme: TEMA,
      cursorBlink: false,          // sin animaciones continuas: la tablet es lenta
      disableStdin: true,
      scrollback: 1000,
      convertEol: false
    });
    ajuste = new FitAddon.FitAddon();
    term.loadAddon(ajuste);
    term.open(pantalla);
    term.onResize(function (tam) { enviar('tam', { cols: tam.cols, filas: tam.rows }); });
    ajustar();
  }

  function ajustar() {
    if (!term || !visible()) { return; }
    try { ajuste.fit(); } catch (e) { /* contenedor sin tamaño todavía */ }
  }

  function cambiarFuente(delta) {
    if (!term) { return; }
    var tam = Math.max(FUENTE_MIN, Math.min(FUENTE_MAX, term.getOption('fontSize') + delta));
    term.setOption('fontSize', tam);
    Almacen.guardar('term-fuente', String(tam));
    ajustar();
  }

  /* ---------- Conexión ---------- */
  function enviar(tipo, datos) {
    if (!conectada || !ws || ws.readyState !== 1) { return false; }
    ws.send(JSON.stringify({ tipo: tipo, datos: datos || {} }));
    return true;
  }

  function mostrarAviso(texto, boton) {
    $('term-aviso-texto').textContent = texto;
    $('term-aviso-boton').textContent = boton || '';
    $('term-aviso-boton').hidden = !boton;
    aviso.hidden = false;
  }

  function conectar() {
    clearTimeout(temporizadorReconexion);
    if (ws || sinReintentar) { return; }
    var token = Almacen.leer('token');
    if (!token) { mostrarAviso('Sin token: conéctate primero al panel.'); return; }
    var protocolo = location.protocol === 'https:' ? 'wss://' : 'ws://';
    try {
      ws = new WebSocket(protocolo + location.host + '/ws/term');
    } catch (e) {
      ws = null;
      programarReconexion();
      return;
    }
    var este = ws;
    ws.onopen = function () {
      este.send(JSON.stringify({ tipo: 'auth', datos: { token: token, cols: term.cols, filas: term.rows } }));
      conectada = true;
      espera = 500;
    };
    ws.onmessage = function (evento) {
      var m;
      try { m = JSON.parse(evento.data); } catch (e) { return; }
      var d = m.datos || {};
      if (m.tipo === 'salida') {
        term.write(d.texto);
      } else if (m.tipo === 'repeticion') {
        term.reset();
        term.write(d.texto);
        terminado = false;
        aviso.hidden = true;
      } else if (m.tipo === 'inicio') {
        term.reset();
        terminado = false;
        aviso.hidden = true;
      } else if (m.tipo === 'fin') {
        terminado = true;
        term.write('\r\n\x1b[91m[el shell terminó' + (d.codigo !== null && d.codigo !== undefined ? ' con código ' + d.codigo : '') + ']\x1b[0m\r\n');
        mostrarAviso(d.error || 'El shell terminó.', 'Abrir otro');
      } else if (m.tipo === 'desactivada') {
        sinReintentar = true;
        mostrarAviso('La terminal está desactivada en config.yaml (terminal.habilitada).');
      }
    };
    ws.onclose = function (evento) {
      if (ws !== este) { return; }
      ws = null;
      conectada = false;
      if (evento.code === 4403) {
        sinReintentar = true;
      } else if (evento.code === 4401) {
        sinReintentar = true;
        mostrarAviso('Token incorrecto.');
      } else if (evento.code === 4409) {
        sinReintentar = true;
        mostrarAviso('Otra tablet abrió la terminal.', 'Recuperarla');
      } else {
        mostrarAviso('Sin conexión con la terminal. Reintentando...');
        programarReconexion();
      }
    };
  }

  function programarReconexion() {
    clearTimeout(temporizadorReconexion);
    temporizadorReconexion = setTimeout(function () {
      if (visible() && !document.hidden) { conectar(); }
    }, espera);
    espera = Math.min(espera * 2, 8000);
  }

  $('term-aviso-boton').addEventListener('click', function () {
    if (terminado && conectada) {
      enviar('reiniciar', { cols: term.cols, filas: term.rows });
      return;
    }
    sinReintentar = false;
    aviso.hidden = true;
    conectar();
  });

  /* ---------- Teclas ---------- */
  var ctrl = false;
  var botonCtrl = $('term-ctrl');

  function ponerCtrl(activo) {
    ctrl = activo;
    botonCtrl.classList.toggle('activo', activo);
  }

  // Ctrl + letra = carácter de control (Ctrl+A = \x01 ... Ctrl+Z = \x1a).
  function conCtrl(caracter) {
    var codigo = caracter.toLowerCase().charCodeAt(0);
    if (codigo >= 97 && codigo <= 122) { return String.fromCharCode(codigo - 96); }
    if (caracter === '[') { return '\x1b'; }
    return caracter;
  }

  function teclear(texto) {
    if (!texto) { return; }
    if (ctrl) {
      texto = conCtrl(texto.charAt(0)) + texto.slice(1);
      ponerCtrl(false);
    }
    enviar('entrada', { texto: texto });
  }

  var botones = seccion.querySelectorAll('[data-seq]');
  for (var i = 0; i < botones.length; i++) {
    (function (boton) {
      Componentes.alTocar(boton, function () {
        enviar('entrada', { texto: SECUENCIAS[boton.getAttribute('data-seq')] });
        ponerCtrl(false);
        if (!campo.hidden) { campo.focus(); }   // que el teclado de Android no se cierre
      });
    })(botones[i]);
  }
  Componentes.alTocar(botonCtrl, function () { ponerCtrl(!ctrl); if (!campo.hidden) { campo.focus(); } });
  $('term-menos').addEventListener('click', function () { cambiarFuente(-1); });
  $('term-mas').addEventListener('click', function () { cambiarFuente(1); });

  // Reiniciar pide un segundo toque en menos de 3 s (cierra el shell y lo que esté corriendo).
  var botonReiniciar = $('term-reiniciar');
  var confirmando = null;
  botonReiniciar.addEventListener('click', function () {
    if (!confirmando) {
      botonReiniciar.textContent = '¿Seguro?';
      botonReiniciar.classList.add('activo');
      confirmando = setTimeout(function () {
        confirmando = null;
        botonReiniciar.textContent = 'Reiniciar';
        botonReiniciar.classList.remove('activo');
      }, 3000);
      return;
    }
    clearTimeout(confirmando);
    confirmando = null;
    botonReiniciar.textContent = 'Reiniciar';
    botonReiniciar.classList.remove('activo');
    enviar('reiniciar', { cols: term.cols, filas: term.rows });
  });

  /* ---------- Campo de texto (teclado de Android) ---------- */
  var componiendo = false;

  function reiniciarCampo() {
    campo.value = CENTINELA;
    try { campo.setSelectionRange(CENTINELA.length, CENTINELA.length); } catch (e) { /* sin foco */ }
  }

  function procesarCampo() {
    var valor = campo.value;
    if (valor.indexOf(CENTINELA) !== 0) {
      enviar('entrada', { texto: SECUENCIAS.retroceso });   // se borró el centinela: retroceso
      valor = valor.replace(CENTINELA, '');
    } else {
      valor = valor.slice(CENTINELA.length);
    }
    teclear(valor);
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
      enviar('entrada', { texto: '\r' });
    }
  });

  // Si al abrir el teclado la ventana no se encoge (Firefox lo pone encima), la pantalla
  // se compacta para que el prompt quede visible arriba del teclado.
  var altoSinTeclado = window.innerHeight;
  function revisarCompacto() {
    var abierto = !campo.hidden && document.activeElement === campo;
    var encogida = window.innerHeight < altoSinTeclado * 0.8;
    seccion.classList.toggle('compacta', abierto && !encogida);
    setTimeout(function () { ajustar(); if (term) { term.scrollToBottom(); } }, 50);
  }

  $('term-teclado').addEventListener('click', function () {
    var abrir = campo.hidden;
    campo.hidden = !abrir;
    this.classList.toggle('activo', abrir);
    if (abrir) {
      altoSinTeclado = Math.max(altoSinTeclado, window.innerHeight);
      reiniciarCampo();
      campo.focus();
    } else {
      campo.blur();
      ponerCtrl(false);
    }
    setTimeout(revisarCompacto, 700);
    revisarCompacto();
  });
  campo.addEventListener('blur', function () { setTimeout(revisarCompacto, 300); });
  campo.addEventListener('focus', function () { setTimeout(revisarCompacto, 700); });
  window.addEventListener('resize', function () { setTimeout(revisarCompacto, 100); });

  /* ---------- Mostrar la pestaña ---------- */
  function alMostrar() {
    if (!visible()) { return; }
    if (!term) { crearTerminal(); }
    ajustar();
    if (!ws && !sinReintentar) { conectar(); }
  }

  document.querySelector('#barra [data-pestana=terminal]').addEventListener('click', function () {
    setTimeout(alMostrar, 0);
  });
  document.addEventListener('visibilitychange', function () {
    if (!document.hidden) { setTimeout(alMostrar, 300); }
  });
  setTimeout(alMostrar, 0);   // por si la pestaña guardada es esta

})();
