/*
 * ConexionPanel: WebSocket principal con autenticación por token, reconexión automática,
 * ping cada 2 s para medir latencia y desfase del reloj respecto a la PC.
 *
 * Eventos (conexion.on(nombre, fn)):
 *   'estado'          → 'desconectado' | 'conectando' | 'conectado'
 *   'latencia'        → { ultima: ms, mediana: ms }
 *   'token-requerido' → no hay token guardado
 *   'token-invalido'  → el servidor rechazó el token
 *   cualquier otro tipo de mensaje del servidor ('hola', 'aviso', ...) → datos
 */
var ConexionPanel = (function () {
  'use strict';

  var INTERVALO_PING = 2000;     // ms entre pings
  var LIMITE_SIN_PONG = 6500;    // ms sin respuesta antes de dar la conexión por muerta
  var MUESTRAS_LATENCIA = 10;
  var ESPERA_MINIMA = 500;       // ms antes del primer reintento
  var ESPERA_MAXIMA = 8000;      // tope del retroceso exponencial
  var CIERRE_TOKEN_INVALIDO = 4401;

  function ConexionPanel(obtenerToken) {
    this.obtenerToken = obtenerToken;
    this.oyentes = {};
    this.ws = null;
    this.estado = 'desconectado';
    this.detenido = false;
    this.intentos = 0;
    this.temporizadorReconexion = null;
    this.temporizadorPing = null;
    this.siguienteIdPing = 1;
    this.pingsPendientes = {};
    this.ultimaRespuesta = 0;
    this.muestras = [];
    this.desfaseReloj = 0;       // ms que hay que sumar a Date.now() para tener la hora de la PC
    this.zonaServidor = null;    // minutos respecto a UTC de la PC
  }

  ConexionPanel.prototype.on = function (tipo, funcion) {
    (this.oyentes[tipo] = this.oyentes[tipo] || []).push(funcion);
  };

  ConexionPanel.prototype._emitir = function (tipo, datos) {
    var lista = this.oyentes[tipo] || [];
    for (var i = 0; i < lista.length; i++) {
      try { lista[i](datos); } catch (e) { console.error('Error en oyente de', tipo, e); }
    }
  };

  ConexionPanel.prototype._cambiarEstado = function (estado) {
    if (this.estado === estado) { return; }
    this.estado = estado;
    this._emitir('estado', estado);
  };

  ConexionPanel.prototype.conectar = function () {
    this.detenido = false;
    clearTimeout(this.temporizadorReconexion);
    this._descartarSocket();

    var token = this.obtenerToken();
    if (!token) {
      this._cambiarEstado('desconectado');
      this._emitir('token-requerido');
      return;
    }

    var protocolo = location.protocol === 'https:' ? 'wss://' : 'ws://';
    var ws;
    try {
      ws = new WebSocket(protocolo + location.host + '/ws');
    } catch (e) {
      this._programarReconexion();
      return;
    }
    this.ws = ws;
    this._cambiarEstado('conectando');
    var self = this;

    ws.onopen = function () {
      if (self.ws !== ws) { return; }
      ws.send(JSON.stringify({ tipo: 'auth', datos: {
        token: token,
        pantalla: { ancho: window.innerWidth, alto: window.innerHeight, escala: window.devicePixelRatio || 1 }
      } }));
    };

    ws.onmessage = function (evento) {
      if (self.ws !== ws) { return; }
      var mensaje;
      try { mensaje = JSON.parse(evento.data); } catch (e) { return; }
      if (!mensaje || typeof mensaje.tipo !== 'string') { return; }
      var datos = mensaje.datos || {};
      self.ultimaRespuesta = Date.now();

      if (mensaje.tipo === 'hola') {
        self.intentos = 0;
        self.desfaseReloj = datos.hora - Date.now();
        if (typeof datos.zona === 'number') { self.zonaServidor = datos.zona; }
        self._cambiarEstado('conectado');
        self._iniciarPing();
      } else if (mensaje.tipo === 'pong') {
        self._alRecibirPong(datos);
        return;
      }
      self._emitir(mensaje.tipo, datos);
    };

    ws.onclose = function (evento) {
      if (self.ws !== ws) { return; }
      self.ws = null;
      self._detenerPing();
      if (evento.code === CIERRE_TOKEN_INVALIDO) {
        self.detenido = true;
        self._cambiarEstado('desconectado');
        self._emitir('token-invalido');
        return;
      }
      self._programarReconexion();
    };

    ws.onerror = function () { /* siempre le sigue onclose */ };
  };

  ConexionPanel.prototype.detener = function () {
    this.detenido = true;
    clearTimeout(this.temporizadorReconexion);
    this._descartarSocket();
    this._cambiarEstado('desconectado');
  };

  ConexionPanel.prototype.enviar = function (tipo, datos) {
    if (this.estado !== 'conectado' || !this.ws || this.ws.readyState !== 1) { return false; }
    this.ws.send(JSON.stringify({ tipo: tipo, datos: datos || {} }));
    return true;
  };

  /* Hora de la PC en ms desde 1970 (UTC), corregida con el desfase medido. */
  ConexionPanel.prototype.horaServidor = function () {
    return Date.now() + this.desfaseReloj;
  };

  ConexionPanel.prototype._descartarSocket = function () {
    this._detenerPing();
    if (!this.ws) { return; }
    var ws = this.ws;
    this.ws = null;   // los manejadores viejos se ignoran porque self.ws !== ws
    try { ws.close(); } catch (e) { /* ya cerrado */ }
  };

  ConexionPanel.prototype._programarReconexion = function () {
    this._cambiarEstado('desconectado');
    if (this.detenido) { return; }
    var espera = Math.min(ESPERA_MINIMA * Math.pow(2, this.intentos), ESPERA_MAXIMA);
    this.intentos++;
    var self = this;
    clearTimeout(this.temporizadorReconexion);
    this.temporizadorReconexion = setTimeout(function () { self.conectar(); }, espera);
  };

  ConexionPanel.prototype._iniciarPing = function () {
    this._detenerPing();
    this.pingsPendientes = {};
    var self = this;
    var tick = function () {
      // Si se desconecta el cable, el navegador puede tardar mucho en disparar onclose: lo forzamos.
      if (Date.now() - self.ultimaRespuesta > LIMITE_SIN_PONG) {
        self._descartarSocket();
        self._programarReconexion();
        return;
      }
      var id = self.siguienteIdPing++;
      self.pingsPendientes[id] = window.performance.now();
      self.enviar('ping', { id: id });
    };
    tick();
    this.temporizadorPing = setInterval(tick, INTERVALO_PING);
  };

  ConexionPanel.prototype._detenerPing = function () {
    clearInterval(this.temporizadorPing);
    this.temporizadorPing = null;
  };

  ConexionPanel.prototype._alRecibirPong = function (datos) {
    var inicio = this.pingsPendientes[datos.id];
    if (inicio === undefined) { return; }
    // Los pings más viejos que este ya no van a llegar en orden útil.
    for (var clave in this.pingsPendientes) {
      if (Number(clave) <= datos.id) { delete this.pingsPendientes[clave]; }
    }
    var ida = window.performance.now() - inicio;
    this.muestras.push(ida);
    if (this.muestras.length > MUESTRAS_LATENCIA) { this.muestras.shift(); }
    if (typeof datos.hora === 'number') {
      this.desfaseReloj = datos.hora + ida / 2 - Date.now();
    }
    this._emitir('latencia', { ultima: ida, mediana: mediana(this.muestras) });
  };

  function mediana(valores) {
    var ordenados = valores.slice().sort(function (a, b) { return a - b; });
    var mitad = Math.floor(ordenados.length / 2);
    return ordenados.length % 2 ? ordenados[mitad] : (ordenados[mitad - 1] + ordenados[mitad]) / 2;
  }

  return ConexionPanel;
})();
