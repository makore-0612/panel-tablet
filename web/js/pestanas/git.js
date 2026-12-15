/*
 * Pestaña Trabajo, vista Git: estado de los repos de config.yaml con fetch y pull (--ff-only).
 * No hay commit ni push desde aquí, a propósito.
 */
(function () {
  'use strict';

  var conexion = window.panel.conexion;
  var C = Componentes;
  var $ = function (id) { return document.getElementById(id); };
  var seccion = $('pestana-trabajo');
  var repos = [];
  var abiertos = {};            // id → true si se ve la lista de archivos

  function visible() {
    return seccion.classList.contains('activa') && !$('w-git').hidden;
  }

  function span(clase, texto) {
    var s = document.createElement('span');
    s.className = clase;
    s.textContent = texto;
    return s;
  }

  function boton(texto, accion, repo) {
    var b = document.createElement('button');
    b.type = 'button';
    b.className = 'boton-chico';
    b.textContent = repo.ocupado === accion ? texto + '...' : texto;
    b.disabled = !!repo.ocupado || !!repo.error;
    b.addEventListener('click', function () { conexion.enviar('repos.accion', { id: repo.id, accion: accion }); });
    return b;
  }

  function pintar() {
    if (!visible()) { return; }
    var caja = $('w-repos');
    var scroll = caja.scrollTop;
    C.vaciar(caja);
    if (!repos.length) {
      caja.innerHTML = '<p class="nota">// sin repos. Agrega sus rutas en config.yaml → repos_git</p>';
      return;
    }
    repos.forEach(function (r) {
      var tarjeta = document.createElement('div');
      tarjeta.className = 'repo' + (r.error ? ' con-error' : '') + (r.ocupado ? ' ocupado' : '');

      var cabecera = document.createElement('div');
      cabecera.className = 'repo-cabecera';
      var info = document.createElement('div');
      info.className = 'repo-info';
      info.appendChild(span('repo-nombre', r.nombre));
      if (r.error) {
        info.appendChild(span('repo-error', r.error));
      } else {
        info.appendChild(span('repo-rama', r.rama || '(sin rama)'));
        var marcas = [];
        if (r.adelante) { marcas.push('↑' + r.adelante); }
        if (r.atras) { marcas.push('↓' + r.atras); }
        if (!r.upstream) { marcas.push('sin remoto'); }
        marcas.push(r.total ? r.total + (r.total === 1 ? ' cambio' : ' cambios') : 'limpio');
        info.appendChild(span('repo-marcas' + (r.atras ? ' atrasado' : ''), marcas.join(' · ')));
      }
      info.addEventListener('click', function () { abiertos[r.id] = !abiertos[r.id]; pintar(); });
      cabecera.appendChild(info);
      cabecera.appendChild(boton('Fetch', 'fetch', r));
      cabecera.appendChild(boton('Pull', 'pull', r));
      tarjeta.appendChild(cabecera);

      if (r.commit) {
        tarjeta.appendChild(span('repo-commit', r.commit.hash + ' ' + r.commit.asunto + ' · ' + r.commit.hace));
      }
      if (r.ultimo) {
        tarjeta.appendChild(span('repo-ultimo' + (r.ultimo.ok ? '' : ' fallo'),
          r.ultimo.accion + (r.ultimo.ok ? ' ok' : ' falló') + ' (hace ' + C.hace(r.ultimo.hora, conexion.horaServidor()) + '): ' + r.ultimo.texto));
      }
      if (abiertos[r.id] && r.archivos && r.archivos.length) {
        var lista = document.createElement('pre');
        lista.className = 'repo-archivos';
        lista.textContent = r.archivos.map(function (a) { return a.estado + ' ' + a.ruta; }).join('\n') +
          (r.total > r.archivos.length ? '\n... y ' + (r.total - r.archivos.length) + ' más' : '');
        tarjeta.appendChild(lista);
      }
      caja.appendChild(tarjeta);
    });
    caja.scrollTop = scroll;
  }

  conexion.on('repos.estado', function (datos) {
    repos = datos.repos;
    pintar();
  });

  $('w-git-revisar').addEventListener('click', function () { conexion.enviar('repos.revisar', {}); });
  seccion.querySelector('[data-vista=git]').addEventListener('click', pintar);
  document.querySelector('#barra [data-pestana=trabajo]').addEventListener('click', function () { setTimeout(pintar, 0); });
})();
