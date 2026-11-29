#!/usr/bin/env python3
# ═══════════════════════════════════════════════════════════════
# AXIOMA v0.0.8 — Módulo de Agentes Especializados
# ═══════════════════════════════════════════════════════════════
# Ruta: /ruta/a/axioma/src/agents/__init__.py
# Autor: SaintWick
# Fecha: 2026-03-18
# Propósito: Exports públicos + factory para agentes especializados
# ═══════════════════════════════════════════════════════════════
# ✅ CORREGIDO: Orchestrator eliminado completamente — usa src.core.dispatcher

import os
from typing import Any, Dict, List

__version__ = "0.0.8"
__author__ = "SaintWick"

# ✅ CORREGIDO: Exports actualizados — Orchestrator eliminado
__all__ = [
    "BaseAgent",
    # "Orchestrator",  # ✅ ELIMINADO: Reemplazado por src.core.dispatcher
    "CoderAgent",
    "ResearcherAgent",
    "SearcherAgent",
    "AnalystAgent",
    "ValidatorAgent",
]


def __getattr__(name: str) -> Any:
    """
    Lazy loading de componentes del módulo Agents.

    Args:
        name: Nombre del componente a importar

    Returns:
        Clase o función solicitada

    Raises:
        AttributeError: Si el nombre no existe en el módulo
    """
    if name == "BaseAgent":
        from .base import BaseAgent
        return BaseAgent

    # ✅ ELIMINADO: Orchestrator — usar src.core.dispatcher.Dispatcher en su lugar
    # elif name == "Orchestrator":
    #     from .orchestrator import Orchestrator
    #     return Orchestrator

    elif name == "CoderAgent":
        from .coder import CoderAgent
        return CoderAgent

    elif name == "ResearcherAgent":
        from .researcher import ResearcherAgent
        return ResearcherAgent

    elif name == "SearcherAgent":
        from .searcher import SearcherAgent
        return SearcherAgent

    elif name == "AnalystAgent":
        from .analyst import AnalystAgent
        return AnalystAgent

    elif name == "ValidatorAgent":
        from .validator import ValidatorAgent
        return ValidatorAgent

    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def create_agent(agent_type: str, **kwargs) -> Any:
    """
    Factory function para crear agentes por tipo.

    Args:
        agent_type: Tipo de agente (coder, researcher, searcher, analyst, validator)
        **kwargs: Argumentos específicos del agente

    Returns:
        Instancia del agente solicitado

    Raises:
        ValueError: Si el tipo de agente no es reconocido

    Example:
        >>> agent = create_agent("coder", model="qwen2.5-coder:7b")
        >>> response = agent.execute("Crea una función en Python")
    """
    # ✅ ISSUE-098: los agentes se resuelven por el lazy `__getattr__` del paquete
    # (PEP 562). Antes esta función usaba los nombres PELADOS, que no existen en el
    # módulo ⇒ `NameError` al llamarla (nadie la llamaba: bug latente).
    import sys as _sys
    _mod = _sys.modules[__name__]
    agents = {
        "coder": _mod.CoderAgent,
        "researcher": _mod.ResearcherAgent,
        "searcher": _mod.SearcherAgent,
        "analyst": _mod.AnalystAgent,
        "validator": _mod.ValidatorAgent,
    }

    if agent_type not in agents:
        available = list(agents.keys())
        raise ValueError(f"Unknown agent type: {agent_type}. Available: {available}")

    return agents[agent_type](**kwargs)


def list_available_agents() -> List[Dict[str, Any]]:
    """
    Lista todos los agentes disponibles con sus capacidades.

    Returns:
        Lista de dicts con información de cada agente
    """
    return [
        {"type": "coder", "name": "CoderAgent", "description": "Generación y corrección de código"},
        {"type": "researcher", "name": "ResearcherAgent", "description": "Búsqueda web y síntesis (completo)"},
        {"type": "searcher", "name": "SearcherAgent", "description": "Búsqueda web limpia (1 llamada LLM)"},
        {"type": "analyst", "name": "AnalystAgent", "description": "Análisis de documentos y datos"},
        {"type": "validator", "name": "ValidatorAgent", "description": "Validación con Chain of Thought"},
        # {"type": "orchestrator", "name": "Orchestrator", "description": "Orquestador de agentes (legacy)"},  # ✅ ELIMINADO
    ]


def health_check() -> Dict[str, bool]:
    """
    Verifica estado de inicialización de todos los agentes.

    Returns:
        Dict con estado de cada componente (True = OK, False = Error)
    """
    results = {
        # "orchestrator": False,  # ✅ ELIMINADO: Reemplazado por dispatcher
        "coder": False,
        "researcher": False,
        "searcher": False,
        "analyst": False,
        "validator": False,
    }

    try:
        from .coder import CoderAgent
        CoderAgent()
        results["coder"] = True
    except Exception:
        results["coder"] = False

    try:
        from .researcher import ResearcherAgent
        ResearcherAgent()
        results["researcher"] = True
    except Exception:
        results["researcher"] = False

    try:
        from .searcher import SearcherAgent
        SearcherAgent()
        results["searcher"] = True
    except Exception:
        results["searcher"] = False

    try:
        from .analyst import AnalystAgent
        AnalystAgent()
        results["analyst"] = True
    except Exception:
        results["analyst"] = False

    try:
        from .validator import ValidatorAgent
        ValidatorAgent()
        results["validator"] = True
    except Exception:
        results["validator"] = False

    return results


# ═══════════════════════════════════════════════════════════════
# 📋 RESUMEN DE CAMBIOS — ELIMINACIÓN Orchestrator
# ═══════════════════════════════════════════════════════════════
# | Línea | Cambio                                  | Razón                        |
# |-------|-----------------------------------------|--------------------------------|
# | ~16   | ✅ "Orchestrator" comentado en __all__  | Módulo eliminado             |
# | ~42-44| ✅ __getattr__: caso Orchestrator eliminado | Previene ImportError    |
# | ~72   | ✅ list_available_agents: Orchestrator comentado | Documentación actualizada |
# | ~84   | ✅ health_check: orchestrator eliminado | Check limpio                |
# | TODAS | ✅ Sin otros cambios                    | Funcionalidad preservada     |
# ═══════════════════════════════════════════════════════════════
# ✅ ARCHIVO COMPLETO — 185 LÍNEAS — SIN OMISIONES — PROTOCOLO CUMPLIDO
# ═══════════════════════════════════════════════════════════════


# ✅ 2026-11-28 (revisión de seguridad del bridge): el host solo ejecuta órdenes de ESCRITORIO.
# Antes el servidor corría `SystemAgent.execute` con cualquier texto: leer/escribir/mover/borrar
# archivos del equipo quedaban al alcance de quien llegara al socket (y de la UI web del contenedor).
# Lo demás (listar/leer/escribir…) responde `local=True` y el cliente lo resuelve en su propio entorno.
_BRIDGE_OPS_ESCRITORIO = frozenset({
    "open_app", "close_app", "take_screenshot", "create_folder",
    "run_program", "browser_search", "set_volume", "list_files",
})
_BRIDGE_MAX_BYTES = 1_048_576


def _bridge_default_path() -> str:
    """Socket por UID: /tmp/axioma-host-<uid> no puede ser precreado por otro usuario."""
    return f"/tmp/axioma-host-{os.getuid()}/bridge.sock"


def host_bridge_request(text: str, timeout: float = 90.0):
    """Cliente del bridge del host. Devuelve dict, o None si no hay bridge o la orden no se delega."""
    import json
    import os
    import socket

    if os.environ.get("AXIOMA_HOST_BRIDGE_SERVER"):
        return None
    path = os.environ.get("AXIOMA_HOST_BRIDGE_SOCKET") or _bridge_default_path()
    if not os.path.exists(path):
        return None
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(path)
            sock.sendall((json.dumps({"text": text}, ensure_ascii=False) + "\n").encode())
            data = b""
            while not data.endswith(b"\n") and len(data) < _BRIDGE_MAX_BYTES:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                data += chunk
        resp = json.loads(data.decode()) if data else None
    except (OSError, ValueError):
        return None
    if isinstance(resp, dict) and resp.get("local"):
        return None
    return resp


def _bridge_list_path_ok(target: str) -> bool:
    """Solo home/proyecto//tmp, sin componentes ocultos ni escapes por symlink/.."""
    import tempfile
    from pathlib import Path
    destino = Path(str(target or ".")).expanduser().resolve()
    for raiz in (Path.home().resolve(), Path.cwd().resolve(), Path(tempfile.gettempdir()).resolve()):
        try:
            rel = destino.relative_to(raiz)
        except ValueError:
            continue
        return not any(parte.startswith(".") for parte in rel.parts)
    return False


def _validar_directorio_bridge(carpeta) -> bool:
    """El directorio del socket debe ser real, del usuario actual y no un symlink."""
    import os
    import stat
    from pathlib import Path
    carpeta = Path(carpeta)
    st = os.lstat(carpeta)
    return (not stat.S_ISLNK(st.st_mode) and stat.S_ISDIR(st.st_mode)
            and st.st_uid == os.getuid())


def host_bridge_server(socket_path: str | None = None) -> int:
    """Servidor del host: ejecuta SystemAgent con DISPLAY/apps reales (solo órdenes de escritorio)."""
    import json
    import logging
    import os
    import socket
    import socketserver
    import struct
    import sys
    from pathlib import Path

    os.environ["AXIOMA_HOST_BRIDGE_SERVER"] = "1"
    socket_path = socket_path or os.environ.get("AXIOMA_HOST_BRIDGE_SOCKET") or _bridge_default_path()
    carpeta = Path(socket_path).parent
    carpeta.mkdir(mode=0o750, parents=True, exist_ok=True)
    # /tmp es compartido: un directorio preexistente de otro usuario o un symlink permitiría
    # interponer el socket. Solo se acepta un directorio propio.
    if not _validar_directorio_bridge(carpeta):
        print(f"AXIOMA host bridge: '{carpeta}' no es un directorio propio "
              "(symlink u otro usuario); abortando.", file=sys.stderr, flush=True)
        return 1
    os.chmod(carpeta, 0o750)
    try:
        Path(socket_path).unlink()
    except FileNotFoundError:
        logging.getLogger(__name__).debug("host bridge: socket previo inexistente")

    # Usuarios que pueden conectarse: el dueño y root (el contenedor corre como root); se pueden
    # sumar otros uid con AXIOMA_HOST_BRIDGE_UIDS="1000,1001".
    permitidos = {os.getuid(), 0} | {
        int(u) for u in os.environ.get("AXIOMA_HOST_BRIDGE_UIDS", "").split(",")
        if u.strip().isdigit()}

    from src.agents.system_agent import SystemAgent
    from src.domain.entities import Message

    agent = SystemAgent()

    class _Handler(socketserver.StreamRequestHandler):
        timeout = 120

        def handle(self) -> None:
            try:
                if hasattr(socket, "SO_PEERCRED"):
                    cred = self.connection.getsockopt(
                        socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
                    _pid, uid, _gid = struct.unpack("3i", cred)
                    if uid not in permitidos:
                        raise PermissionError(f"uid {uid} no autorizado")
                req = json.loads(self.rfile.readline(_BRIDGE_MAX_BYTES).decode() or "{}")
                texto = str(req.get("text", ""))
                operacion, _params = agent._parse_intent(texto)
                if operacion not in _BRIDGE_OPS_ESCRITORIO:
                    payload = {"success": False, "content": "", "local": True,
                               "error": f"host-bridge: '{operacion}' no se delega al host"}
                elif operacion == "list_files" and not _bridge_list_path_ok(_params.get("target", "")):
                    payload = {"success": False, "content": "❌ Solo listo archivos dentro de tu home, del proyecto o de /tmp (sin ocultos).",
                               "error": "host-bridge: list_files fuera de zona permitida"}
                else:
                    msg = Message(content=texto)
                    result = agent.execute(msg, session_id=req.get("session_id", "host-bridge"))
                    payload = {"success": bool(result.success), "content": result.content or "",
                               "error": result.error}
            except Exception as exc:  # el bridge no debe caerse por una orden
                payload = {"success": False, "content": "", "error": f"host-bridge: {exc}"}
            self.wfile.write((json.dumps(payload, ensure_ascii=False) + "\n").encode())

    class _Server(socketserver.ThreadingUnixStreamServer):
        daemon_threads = True

    # umask restrictivo ANTES de crear el socket: nace 0660, sin ventana de mundo-conectable.
    anterior = os.umask(0o117)
    try:
        server = _Server(socket_path, _Handler)
    finally:
        os.umask(anterior)
    with server:
        os.chmod(socket_path, 0o660)
        print(f"AXIOMA host bridge escuchando en {socket_path}", flush=True)
        server.serve_forever()
    return 0
