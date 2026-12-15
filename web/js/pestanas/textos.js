/*
 * Pestaña Trabajo, vista Textos: snippets de config.yaml e historial del portapapeles de la PC.
 * Pegar = el servidor pone el texto en el portapapeles y manda Ctrl+V a la ventana activa.
 */
(function () {
  'use strict';

  var conexion = window.panel.conexion;
  var C = Componentes;
  var $ = function (id) { return document.getElementById(id); };
  var seccion = $('pestana-trabajo');
  var estado = { habilitado: true, pausado: false, elementos: [] };

  function visible() {
    return seccion.classList.contains('activa') && !$('w-textos').hidden;
  }

  function botonChico(texto, alTocar) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'boton-chico';
    b.textContent = texto;
    b.addEventListener('click', alTocar);
    return b;
  }

  /* ---------- Snippets ---------- */
  conexion.on('snippets.lista', function (datos) {
    var caja = $('w-snippets');
    C.vaciar(caja);
    if (!datos.snippets.length) {
      caja.innerHTML = '<p class="nota">// sin snippets. Agrégalos en config.yaml → snippets</p>';
      return;
    }
    datos.snippets.forEach(function (s) {
      var b = document.createElement('button');
      b.type = 'button';
      b.className = 'snippet';
      b.innerHTML = '<span class="snippet-nombre"></span><span class="snippet-vista"></span>';
      b.firstChild.textContent = s.nombre;
      b.lastChild.textContent = s.vista;
      b.addEventListener('click', function () {
        conexion.enviar('snippet.pegar', { id: s.id });
        window.panel.mostrarAviso('Pegando: ' + s.nombre);
      });
      caja.appendChild(b);
    });
  });

  /* ---------- Historial ---------- */
  function pintar() {
    if (!visible()) { return; }
    var pausa = $('w-pausa');
    pausa.textContent = estado.pausado ? 'Reanudar' : 'Pausar';
    pausa.classList.toggle('activo', estado.pausado);
    pausa.disabled = !estado.habilitado;
    $('w-borrar-todo').disabled = !estado.elementos.length;

    var caja = $('w-historial');
    var scroll = caja.scrollTop;
    C.vaciar(caja);
    if (!estado.habilitado) {
      caja.innerHTML = '<p class="nota">// historial desactivado en config.yaml → portapapeles.historial</p>';
      return;
    }
    if (estado.pausado) {
      var aviso = document.createElement('p');
      aviso.className = 'aviso';
      aviso.textContent = 'En pausa: lo que copies no se guarda. Úsalo al copiar contraseñas.';
      caja.appendChild(aviso);
    }
    if (!estado.elementos.length) {
      caja.appendChild(document.createElement('p')).className = 'nota';
      caja.lastChild.textContent = '// copia algo en la PC y aparece aquí';
      return;
    }
    estado.elementos.forEach(function (e) {
      var fila = document.createElement('div');
      fila.className = 'fila-copiado';
      var texto = document.createElement('div');
      texto.className = 'copiado-texto';
      texto.innerHTML = '<span class="copiado-vista"></span><span class="copiado-meta"></span>';
      texto.firstChild.textContent = e.vista.replace(/\s+/g, ' ').trim();
      texto.lastChild.textContent = 'hace ' + C.hace(e.hora, conexion.horaServidor()) + ' · ' + e.largo + ' car.';
      fila.appendChild(texto);
      fila.appendChild(botonChico('Copiar', function () {
        conexion.enviar('portapapeles.copiar', { id: e.id });
        window.panel.mostrarAviso('Copiado en la PC');
      }));
      var pegar = botonChico('Pegar', function () { conexion.enviar('portapapeles.pegar', { id: e.id }); });
      pegar.classList.add('primario');
      fila.appendChild(pegar);
      fila.appendChild(botonChico('X', function () { conexion.enviar('portapapeles.borrar', { id: e.id }); }));
      caja.appendChild(fila);
    });
    caja.scrollTop = scroll;
  }

  conexion.on('portapapeles.estado', function (datos) {
    estado = datos;
    pintar();
  });

  $('w-pausa').addEventListener('click', function () { conexion.enviar('portapapeles.pausa', {}); });
  $('w-borrar-todo').addEventListener('click', function () { conexion.enviar('portapapeles.borrar', {}); });
  seccion.querySelector('[data-vista=textos]').addEventListener('click', pintar);
  document.querySelector('#barra [data-pestana=trabajo]').addEventListener('click', function () { setTimeout(pintar, 0); });
  setInterval(pintar, 30000);
})();
