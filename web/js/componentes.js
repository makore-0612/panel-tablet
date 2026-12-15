/*
 * Componentes compartidos: deslizador táctil grande, toque sin perder el foco, formato de tiempo.
 */
var Componentes = (function () {
  'use strict';

  var INTERVALO_ENVIO = 100;      // ms entre envíos mientras se arrastra un deslizador
  var GRACIA_TRAS_SOLTAR = 1500;  // ms en que se ignoran estados del servidor tras soltar

  /*
   * Deslizador 0–100 hecho a mano: el <input type=range> de Firefox 68 en Android tiene el
   * control muy pequeño. alCambiar(valor) se llama como mucho cada 100 ms y al soltar.
   */
  function Deslizador(alCambiar) {
    this.alCambiar = alCambiar;
    this.valor = 0;
    this.tocando = false;
    this.soltadoEn = 0;
    this.ultimoEnvio = 0;
    this.envioPendiente = null;

    this.el = document.createElement('div');
    this.el.className = 'deslizador';
    this.relleno = document.createElement('div');
    this.relleno.className = 'deslizador-relleno';
    this.texto = document.createElement('span');
    this.texto.className = 'deslizador-texto';
    this.el.appendChild(this.relleno);
    this.el.appendChild(this.texto);

    var self = this;
    var rect = null;
    function desde(x) {
      var v = Math.round((x - rect.left) / rect.width * 100);
      self._mostrar(Math.max(0, Math.min(100, v)));
      self._enviar(false);
    }
    this.el.addEventListener('touchstart', function (e) {
      e.preventDefault();
      self.tocando = true;
      rect = self.el.getBoundingClientRect();
      desde(e.touches[0].clientX);
    });
    this.el.addEventListener('touchmove', function (e) {
      e.preventDefault();
      if (rect) { desde(e.touches[0].clientX); }
    });
    var terminar = function () {
      if (!self.tocando) { return; }
      self.tocando = false;
      self.soltadoEn = Date.now();
      self._enviar(true);
    };
    this.el.addEventListener('touchend', terminar);
    this.el.addEventListener('touchcancel', terminar);

    // Mouse, para probar desde la PC.
    this.el.addEventListener('mousedown', function (e) {
      self.tocando = true;
      rect = self.el.getBoundingClientRect();
      desde(e.clientX);
      var mover = function (ev) { desde(ev.clientX); };
      var soltar = function () {
        window.removeEventListener('mousemove', mover);
        window.removeEventListener('mouseup', soltar);
        terminar();
      };
      window.addEventListener('mousemove', mover);
      window.addEventListener('mouseup', soltar);
    });
  }

  Deslizador.prototype._mostrar = function (valor) {
    this.valor = valor;
    this.relleno.style.width = valor + '%';
    this.texto.textContent = valor + '%';
  };

  Deslizador.prototype._enviar = function (final) {
    var self = this;
    clearTimeout(this.envioPendiente);
    var espera = INTERVALO_ENVIO - (Date.now() - this.ultimoEnvio);
    if (final || espera <= 0) {
      this.ultimoEnvio = Date.now();
      this.alCambiar(this.valor);
    } else {
      this.envioPendiente = setTimeout(function () { self._enviar(true); }, espera);
    }
  };

  /* Valor que llega del servidor: se ignora mientras el dedo está encima o recién soltado. */
  Deslizador.prototype.poner = function (valor, apagado) {
    this.el.classList.toggle('apagado', !!apagado);
    if (this.tocando || Date.now() - this.soltadoEn < GRACIA_TRAS_SOLTAR) { return; }
    this._mostrar(valor);
  };

  /*
   * Toque que no le quita el foco al campo de texto (para que no se cierre el teclado de Android).
   * alBajar se llama al tocar; alSubir (opcional) al levantar el dedo.
   */
  function alTocar(el, alBajar, alSubir) {
    var tocando = false;
    el.addEventListener('touchstart', function (e) {
      e.preventDefault();
      tocando = true;
      el.classList.add('presionado');
      alBajar(e);
    });
    var subir = function () {
      if (!tocando) { return; }
      tocando = false;
      el.classList.remove('presionado');
      if (alSubir) { alSubir(); }
    };
    el.addEventListener('touchend', subir);
    el.addEventListener('touchcancel', subir);
    el.addEventListener('mousedown', function (e) {
      e.preventDefault();
      tocando = true;
      alBajar(e);
      var soltar = function () { window.removeEventListener('mouseup', soltar); subir(); };
      window.addEventListener('mouseup', soltar);
    });
  }

  function formatearTiempo(segundos) {
    if (typeof segundos !== 'number' || !isFinite(segundos) || segundos < 0) { return '-:--'; }
    var total = Math.floor(segundos);
    var s = total % 60;
    return Math.floor(total / 60) + ':' + (s < 10 ? '0' : '') + s;
  }

  function vaciar(el) {
    while (el.firstChild) { el.removeChild(el.firstChild); }
  }

  /*
   * Subpestañas dentro de una pestaña: botones [data-vista=x] que muestran el elemento
   * con id prefijo + x. Recuerda la última vista en Almacen con la clave dada.
   * alCambiar(nombre) se llama después de cada cambio. Regresa una función para leer la vista actual.
   */
  function subpestanas(seccion, prefijo, clave, alCambiar) {
    var botones = seccion.querySelectorAll('[data-vista]');
    var actual = null;
    function mostrar(nombre) {
      actual = nombre;
      for (var i = 0; i < botones.length; i++) {
        var vista = botones[i].getAttribute('data-vista');
        botones[i].classList.toggle('activa', vista === nombre);
        document.getElementById(prefijo + vista).hidden = vista !== nombre;
      }
      Almacen.guardar(clave, nombre);
      if (alCambiar) { alCambiar(nombre); }
    }
    for (var i = 0; i < botones.length; i++) {
      botones[i].addEventListener('click', function () { mostrar(this.getAttribute('data-vista')); });
    }
    var guardada = Almacen.leer(clave);
    var existe = guardada && seccion.querySelector('[data-vista="' + guardada + '"]');
    mostrar(existe ? guardada : botones[0].getAttribute('data-vista'));
    return function () { return actual; };
  }

  // "5 s", "3 min", "2 h", "4 d": tiempo desde una marca en ms (ahora = hora de la PC en ms).
  function hace(ms, ahora) {
    var s = Math.max(0, Math.floor((ahora - ms) / 1000));
    if (s < 60) { return s + ' s'; }
    if (s < 3600) { return Math.floor(s / 60) + ' min'; }
    if (s < 86400) { return Math.floor(s / 3600) + ' h'; }
    return Math.floor(s / 86400) + ' d';
  }

  /*
   * Fecha con la hora local de la PC: se leen sus campos con getUTC*(). Si aún no llega la
   * zona de la PC, usa el reloj de la tablet (y también se lee con getUTC*).
   */
  function horaPC(conexion) {
    if (conexion.zonaServidor === null) {
      var local = new Date();
      return new Date(local.getTime() - local.getTimezoneOffset() * 60000);
    }
    return new Date(conexion.horaServidor() + conexion.zonaServidor * 60000);
  }

  /*
   * Botón que hay que mantener presionado `ms` para que cuente (acciones de energía).
   * Mientras se presiona se llena una barra (clase "manteniendo"); si se suelta antes, se
   * llama alSoltarAntes (para explicar qué hacer).
   */
  function mantener(el, ms, alCumplir, alSoltarAntes) {
    var temporizador = null;
    function soltar() {
      if (temporizador === null) { return; }
      clearTimeout(temporizador);
      temporizador = null;
      el.classList.remove('manteniendo');
      if (alSoltarAntes) { alSoltarAntes(); }
    }
    el.addEventListener('touchstart', function (e) {
      e.preventDefault();
      el.classList.add('manteniendo');
      temporizador = setTimeout(function () {
        temporizador = null;
        el.classList.remove('manteniendo');
        alCumplir();
      }, ms);
    });
    el.addEventListener('touchend', soltar);
    el.addEventListener('touchcancel', soltar);
  }

  return {
    Deslizador: Deslizador, alTocar: alTocar, formatearTiempo: formatearTiempo, vaciar: vaciar,
    subpestanas: subpestanas, hace: hace, horaPC: horaPC, mantener: mantener
  };
})();
