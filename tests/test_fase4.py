"""Pruebas de la fase 4: lanzadores, comandos guardados, git, portapapeles y notas."""

from __future__ import annotations

import subprocess
import sys
import time
from pathlib import Path

import pytest

from servidor.config import ErrorConfig, validar_config
from servidor.despachador import DatoInvalido
from servidor.servicios.lanzadores import Ejecucion, Salida, resolver_programa
from servidor.servicios.notas import Notas
from servidor.servicios.portapapeles import TEXTO_MAXIMO, Historial
from servidor.servicios.repos import Repo, hace, leer_estado
from servidor.config import ComandoGuardado
from tests.conftest import datos_config

# ---------------------------------------------------------------------------
# Config
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "lanzador",
    [
        {"id": "a", "nombre": "A", "comando": ["code"]},
        {"id": "b", "nombre": "B", "url": "https://github.com"},
        {"id": "c", "nombre": "C", "abrir": "C:/"},
        {"id": "d", "nombre": "D", "comando": ["jupyter", "lab"], "carpeta": "C:/"},
    ],
)
def test_lanzadores_validos(lanzador: dict) -> None:
    """
    inputs:
    ----------
    lanzador (dict): un lanzador bien formado.

    outputs
    ----------
    None
    """
    datos = datos_config()
    datos["lanzadores"] = [lanzador]
    assert validar_config(datos).lanzadores[0].id == lanzador["id"]


@pytest.mark.parametrize(
    "lanzador, mensaje",
    [
        ({"id": "a", "nombre": "A"}, "exactamente uno"),
        ({"id": "a", "nombre": "A", "comando": ["x"], "url": "https://x.com"}, "exactamente uno"),
        ({"id": "a", "nombre": "A", "url": "file:///C:/Windows"}, "http"),
        ({"id": "a", "nombre": "A", "url": "https://x.com", "carpeta": "C:/"}, "carpeta"),
        ({"id": "A b", "nombre": "A", "url": "https://x.com"}, "lanzadores.0.id"),
    ],
)
def test_lanzadores_invalidos(lanzador: dict, mensaje: str) -> None:
    """
    inputs:
    ----------
    lanzador (dict): lanzador mal formado.
    mensaje (str): texto que debe aparecer en el error.

    outputs
    ----------
    None
    """
    datos = datos_config()
    datos["lanzadores"] = [lanzador]
    with pytest.raises(ErrorConfig, match=mensaje):
        validar_config(datos)


def test_repos_repetidos() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None
    """
    datos = datos_config()
    datos["repos_git"] = ["C:/proyectos/a", "c:/Proyectos/A/"]
    with pytest.raises(ErrorConfig, match="repetido"):
        validar_config(datos)


# ---------------------------------------------------------------------------
# Comandos guardados
# ---------------------------------------------------------------------------


def test_salida_lineas_parciales_y_retorno_de_carro() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None
    """
    salida = Salida()
    salida.agregar("hola\nmun")
    salida.agregar("do\r\n10%\r50%")
    nuevas, en_curso = salida.tomar_nuevas()
    assert nuevas == ["hola", "mundo"]
    assert en_curso == "50%"
    salida.agregar("\r100%\nfin")
    salida.cerrar()
    nuevas, _ = salida.tomar_nuevas()
    assert nuevas == ["100%", "fin"]
    assert salida.todo() == ["hola", "mundo", "100%", "fin"]
    assert salida.tomar_nuevas() == ([], None)


def esperar(condicion, limite: float = 10.0) -> None:
    """
    inputs:
    ----------
    condicion (callable): función sin argumentos que regresa bool.
    limite (float): segundos máximos.

    outputs
    ----------
    None. Falla la prueba si la condición no se cumple a tiempo.
    """
    fin = time.time() + limite
    while time.time() < fin:
        if condicion():
            return
        time.sleep(0.05)
    pytest.fail("la condición no se cumplió a tiempo")


def test_comando_guardado_salida_y_codigo(tmp_path: Path) -> None:
    """
    inputs:
    ----------
    tmp_path (Path): carpeta temporal de pytest (carpeta de trabajo del comando).

    outputs
    ----------
    None
    """
    codigo = "import os,sys; print('ñandú'); print(os.getcwd()); sys.stderr.write('error\\n'); sys.exit(3)"
    ejecucion = Ejecucion(ComandoGuardado(id="p", nombre="P", comando=[sys.executable, "-c", codigo], carpeta=str(tmp_path)))
    esperar(lambda: not ejecucion.corriendo)
    lineas = ejecucion.salida.todo()
    assert lineas[0].startswith("$ ")
    assert "ñandú" in lineas
    assert str(tmp_path) in lineas
    assert "error" in lineas
    assert ejecucion.estado()["codigo"] == 3


def test_comando_guardado_detener_con_hijos() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None: detener mata también al proceso hijo.
    """
    import psutil

    codigo = (
        "import subprocess,sys,time; "
        "h=subprocess.Popen([sys.executable,'-c','import time; time.sleep(60)']); "
        "print(h.pid, flush=True); time.sleep(60)"
    )
    ejecucion = Ejecucion(ComandoGuardado(id="s", nombre="S", comando=[sys.executable, "-c", codigo]))
    esperar(lambda: len(ejecucion.salida.todo()) >= 2)
    hijo = int(ejecucion.salida.todo()[1])
    ejecucion.detener()
    esperar(lambda: not ejecucion.corriendo)
    assert ejecucion.estado()["detenido"] is True
    esperar(lambda: not psutil.pid_exists(hijo) or psutil.Process(hijo).status() == psutil.STATUS_ZOMBIE)


def test_programa_inexistente() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None
    """
    with pytest.raises(DatoInvalido, match="No se encontró"):
        resolver_programa(["programa-que-no-existe-123"])


# ---------------------------------------------------------------------------
# Git
# ---------------------------------------------------------------------------


def test_leer_estado_porcelain() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None
    """
    texto = "\n".join([
        "# branch.oid abc",
        "# branch.head main",
        "# branch.upstream origin/main",
        "# branch.ab +2 -5",
        "1 .M N... 100644 100644 100644 aaa aaa carpeta/con espacio.py",
        "2 R. N... 100644 100644 100644 aaa bbb R100 nuevo.txt\tviejo.txt",
        "u UU N... 100644 100644 100644 100644 a b c conflicto.py",
        "? sin_seguimiento/ñ.txt",
    ])
    estado = leer_estado(texto)
    assert estado["rama"] == "main"
    assert estado["upstream"] == "origin/main"
    assert (estado["adelante"], estado["atras"]) == (2, 5)
    assert estado["total"] == 4
    assert estado["archivos"] == [
        {"estado": " M", "ruta": "carpeta/con espacio.py"},
        {"estado": "R ", "ruta": "nuevo.txt"},
        {"estado": "UU", "ruta": "conflicto.py"},
        {"estado": "??", "ruta": "sin_seguimiento/ñ.txt"},
    ]
    assert leer_estado("# branch.head (detached)\n")["rama"] is None


def test_hace() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None
    """
    assert hace(5) == "hace 5 s"
    assert hace(125) == "hace 2 min"
    assert hace(7200) == "hace 2 h"
    assert hace(3 * 86400) == "hace 3 d"


def git(carpeta: Path, *argumentos: str) -> None:
    """
    inputs:
    ----------
    carpeta (Path): repo.
    *argumentos (str): argumentos de git.

    outputs
    ----------
    None
    """
    subprocess.run(
        ["git", "-c", "user.name=Prueba", "-c", "user.email=prueba@ejemplo.com", "-c", "init.defaultBranch=main",
         "-C", str(carpeta), *argumentos],
        check=True, capture_output=True,
    )


def test_repo_real_estado_fetch_y_pull(tmp_path: Path) -> None:
    """
    inputs:
    ----------
    tmp_path (Path): carpeta temporal de pytest.

    outputs
    ----------
    None: un clon atrasado ve los commits nuevos tras fetch y los trae con pull.
    """
    origen, clon = tmp_path / "origen", tmp_path / "clon"
    origen.mkdir()
    git(origen, "init")
    (origen / "a.txt").write_text("uno", encoding="utf-8")
    git(origen, "add", ".")
    git(origen, "commit", "-m", "Primer commit")
    git(tmp_path, "clone", str(origen), str(clon))

    repo = Repo("0", str(clon))
    repo.revisar()
    assert repo.datos["rama"] == "main"
    assert repo.datos["commit"]["asunto"] == "Primer commit"
    assert (repo.datos["adelante"], repo.datos["atras"], repo.datos["total"]) == (0, 0, 0)

    (origen / "a.txt").write_text("dos", encoding="utf-8")
    git(origen, "commit", "-am", "Segundo")
    (clon / "nuevo.txt").write_text("x", encoding="utf-8")
    repo.accion("fetch")
    assert repo.ultimo["ok"] is True
    assert repo.datos["atras"] == 1
    assert repo.datos["archivos"] == [{"estado": "??", "ruta": "nuevo.txt"}]

    repo.accion("pull")
    assert repo.ultimo["ok"] is True
    assert repo.datos["atras"] == 0
    assert repo.datos["commit"]["asunto"] == "Segundo"

    # Con historias divergentes, --ff-only se niega y el error se reporta (sin tocar nada).
    (origen / "a.txt").write_text("tres", encoding="utf-8")
    git(origen, "commit", "-am", "Tercero")
    (clon / "b.txt").write_text("local", encoding="utf-8")
    git(clon, "add", "b.txt")
    git(clon, "commit", "-m", "Local")
    repo.accion("pull")
    assert repo.ultimo["ok"] is False
    assert repo.datos["commit"]["asunto"] == "Local"


def test_repo_inexistente(tmp_path: Path) -> None:
    """
    inputs:
    ----------
    tmp_path (Path): carpeta temporal de pytest.

    outputs
    ----------
    None
    """
    repo = Repo("0", str(tmp_path / "no-existe"))
    repo.revisar()
    assert repo.datos == {"error": "La carpeta no existe"}
    sin_git = Repo("1", str(tmp_path))
    sin_git.revisar()
    assert "error" in sin_git.datos


# ---------------------------------------------------------------------------
# Portapapeles y notas
# ---------------------------------------------------------------------------


def test_historial() -> None:
    """
    inputs:
    ----------
    (ninguno)

    outputs
    ----------
    None: sin repetidos, el más reciente primero, con tope de tamaño.
    """
    historial = Historial(3)
    assert historial.agregar("uno")
    assert historial.agregar("dos")
    assert not historial.agregar("dos")         # ya es el más reciente
    assert historial.agregar("uno")             # sube al principio
    assert [e["vista"] for e in historial.lista()] == ["uno", "dos"]
    assert not historial.agregar("   ")
    assert not historial.agregar("x" * (TEXTO_MAXIMO + 1))
    historial.agregar("tres")
    historial.agregar("cuatro")
    assert [e["vista"] for e in historial.lista()] == ["cuatro", "tres", "uno"]
    primero = historial.lista()[0]["id"]
    assert historial.texto(primero) == "cuatro"
    historial.quitar(primero)
    with pytest.raises(DatoInvalido):
        historial.texto(primero)
    historial.quitar(None)
    assert historial.lista() == []


def test_notas_guardar_y_recargar(tmp_path: Path) -> None:
    """
    inputs:
    ----------
    tmp_path (Path): carpeta temporal de pytest.

    outputs
    ----------
    None
    """
    archivo = tmp_path / "datos" / "notas.json"
    notas = Notas(archivo)
    assert notas.texto == ""
    notas.guardar("Comprar café\n- ñ")
    assert Notas(archivo).texto == "Comprar café\n- ñ"
    assert not archivo.with_suffix(".tmp").exists()
    archivo.write_text("{dañado", encoding="utf-8")
    assert Notas(archivo).texto == ""
