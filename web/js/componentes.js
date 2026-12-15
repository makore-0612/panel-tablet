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

  return { Deslizador: Deslizador, alTocar: alTocar, formatearTiempo: formatearTiempo, vaciar: vaciar };
})();
