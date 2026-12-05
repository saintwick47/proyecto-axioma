#!/usr/bin/env python3
# ═══════════════════════════════════════════════════════════════
# AXIOMA — ProactiveEngine: Acciones autónomas sin input usuario
# Ruta: src/core/proactive_engine.py
# Autor: SaintWick
# Versión: 1.3.1 (FIX: await get_global_stats coroutine)
# ═══════════════════════════════════════════════════════════════
from __future__ import annotations

import asyncio
import hashlib
import json

try:
    import fcntl
except ImportError:  # Windows: sin lock POSIX
    fcntl = None
import logging
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from src.domain.entities import Message, MessageRole
from src.utils.degradation import log_degraded

try:
    from config.paths import Paths
except ImportError:  # aislamiento mínimo en tests/imports
    Paths = None

# ✅ CAAC Fase 1: TaskQueue — import seguro (solo para triggers proactivos)
try:
    from src.core.task_queue import TaskPriority, TaskQueue
    _TASKQUEUE_AVAILABLE = True
except ImportError:
    TaskQueue = None  # type: ignore[assignment,misc]
    TaskPriority = None  # type: ignore[assignment]
    _TASKQUEUE_AVAILABLE = False

logger = logging.getLogger(__name__)

DEFAULT_AUTOMATION_FILE = (Paths.DATA if Paths is not None else Path("data")) / "automations.json"

try:
    from src.core.feedback_loop import get_feedback_loop
    _FEEDBACK_AVAILABLE = True
except ImportError:
    _FEEDBACK_AVAILABLE = False


# ── ProactiveTrigger ──────────────────────────────────────────────────────────

@dataclass
class ProactiveTrigger:
    """Definición de un trigger proactivo periódico."""
    name: str
    query: str
    interval_minutes: int
    enabled: bool = True
    run_at_hours: list[int] = field(default_factory=list)  # [] = cualquier hora
    last_run: datetime | None = None
    min_ewma_threshold: float = 0.0   # 0.0 = siempre ejecutar
    run_at: datetime | None = None  # una sola vez; fecha/hora local
    one_shot: bool = False
    last_status: str | None = None
    last_result: str | None = None
    history: list[dict[str, Any]] = field(default_factory=list)
    persisted: bool = False
    allowed_tools: list[str] = field(default_factory=list)
    allowed_paths: list[str] = field(default_factory=list)
    requires_approval: bool = False
    approved: bool = False
    max_runs: int | None = None
    run_count: int = 0
    idempotency_key: str | None = None
    task_type: str | None = None
    max_late_minutes: float = 5.0
    updated_at: datetime | None = None
    approval_fingerprint: str | None = None

    def should_fire(self, now: datetime) -> bool:
        if not self.enabled:
            return False
        # ✅ FIX v1.3.0: Verificar run_at_hours ANTES de last_run is None
        # Antes: last_run is None → return True (saltaba run_at_hours)
        # Esto causaba que morning_brief (horas [8,9]) disparara a las 15:44
        if self.run_at is not None:
            if (self.last_run is None and self.max_late_minutes is not None
                    and now > self.run_at + timedelta(minutes=self.max_late_minutes)):
                return False
            return self.last_run is None and now >= self.run_at

        if self.run_at_hours and now.hour not in self.run_at_hours:
            return False
        if self.last_run is None:
            return True
        elapsed_min = (now - self.last_run).total_seconds() / 60
        return elapsed_min >= self.interval_minutes


# ── Triggers predefinidos ─────────────────────────────────────────────────────

DEFAULT_TRIGGERS: list[ProactiveTrigger] = [
    ProactiveTrigger(
        name="morning_brief",
        query=(
            "Dame un resumen rápido: clima actual, "
            "noticias importantes de hoy y una frase motivadora."
        ),
        interval_minutes=60 * 24,   # 1 vez por día
        run_at_hours=[8, 9],
        enabled=True,
    ),
    ProactiveTrigger(
        name="system_health_check",
        query="__SYSTEM_CHECK__",   # trigger interno — no va al LLM
        interval_minutes=30,
        enabled=True,
    ),
]


# ── ProactiveEngine ───────────────────────────────────────────────────────────

class ProactiveEngine:
    """
    Scheduler que dispara acciones sin input del usuario.

    - Lee EWMAThresholdOptimizer del FeedbackLoop para triggers adaptativos.
    - Triggers con min_ewma_threshold se saltan si calidad del sistema < threshold.
    - Triggers dinámicos generados desde patrones frecuentes del UserProfile.
    - Loop cada 60s evaluando todos los triggers registrados.
    - ✅ v1.3.0: startup_grace_seconds evita triggers en los primeros N segundos.
    """

    def __init__(
        self,
        dispatcher=None,
        tts=None,
        user_profile=None,
        context_sensor=None,
        voice_active_event=None,   # ✅ CAAC Fase 1: threading.Event compartido con VoicePipeline
        task_queue=None,           # ✅ CAAC Fase 1: TaskQueue opt-in para triggers proactivos
        startup_grace_seconds: float = 120.0,  # ✅ FIX v1.3.0: No disparar en los primeros 2 min
        automation_path: Path | None = None,
    ):
        self._dispatcher = dispatcher
        self._tts = tts
        self._profile = user_profile
        self._sensor = context_sensor
        self._triggers: list[ProactiveTrigger] = list(DEFAULT_TRIGGERS)
        self._running = False
        self._last_fire_time: datetime | None = None  # [B2]: para check_voice_idle
        # ✅ CAAC Fase 1: voice_active_event — threading.Event read-only
        # set() / clear() lo hace VoicePipeline; ProactiveEngine solo lo lee
        self._voice_active_event = voice_active_event
        # ✅ CAAC Fase 1: TaskQueue opt-in — si None, _fire() despacha directo
        self._task_queue = task_queue
        # ✅ FIX v1.3.0: Startup grace period
        self._startup_grace_seconds = startup_grace_seconds
        self._start_time: datetime | None = None
        self._automation_path = (Path(automation_path) if automation_path is not None
                               else DEFAULT_AUTOMATION_FILE)
        self._deleted_names: set[str] = set()
        self._load_persisted_automations()
        self._automation_mtime = (self._automation_path.stat().st_mtime
                                 if self._automation_path.exists() else 0.0)
        logger.info(f"[ProactiveEngine] Inicializado (grace={startup_grace_seconds}s)")

    # ── Registro de triggers ──────────────────────────────────────────────────

    def register_trigger(self, trigger: ProactiveTrigger) -> None:
        self._triggers.append(trigger)
        logger.info(f"[ProactiveEngine] Trigger registrado: {trigger.name}")

    @staticmethod
    def _trigger_to_dict(trigger: ProactiveTrigger) -> dict[str, Any]:
        return {
            "name": trigger.name, "query": trigger.query,
            "interval_minutes": trigger.interval_minutes,
            "enabled": trigger.enabled, "run_at_hours": list(trigger.run_at_hours),
            "run_at": trigger.run_at.isoformat() if trigger.run_at else None,
            "one_shot": trigger.one_shot,
            "min_ewma_threshold": trigger.min_ewma_threshold,
            "last_run": trigger.last_run.isoformat() if trigger.last_run else None,
            "last_status": trigger.last_status, "last_result": trigger.last_result,
            "allowed_tools": list(trigger.allowed_tools),
            "allowed_paths": list(trigger.allowed_paths),
            "requires_approval": trigger.requires_approval,
            "approved": trigger.approved,
            "max_runs": trigger.max_runs, "run_count": trigger.run_count,
            "idempotency_key": trigger.idempotency_key,
            "task_type": trigger.task_type,
            "max_late_minutes": trigger.max_late_minutes,
            "updated_at": trigger.updated_at.isoformat() if trigger.updated_at else None,
            "approval_fingerprint": trigger.approval_fingerprint,
            "history": trigger.history[-20:],
        }

    def _load_persisted_automations(self) -> None:
        if not self._automation_path.exists():
            return
        try:
            data = json.loads(self._automation_path.read_text(encoding="utf-8"))
            for item in data if isinstance(data, list) else []:
                run_at = datetime.fromisoformat(item["run_at"]) if item.get("run_at") else None
                trigger = ProactiveTrigger(
                    name=str(item["name"]), query=str(item["query"]),
                    interval_minutes=int(item.get("interval_minutes", 0) or 0),
                    enabled=bool(item.get("enabled", True)),
                    run_at_hours=[int(h) for h in item.get("run_at_hours", [])],
                    run_at=run_at, one_shot=bool(item.get("one_shot", run_at is not None)),
                    min_ewma_threshold=float(item.get("min_ewma_threshold", 0.0)),
                    last_run=(datetime.fromisoformat(item["last_run"])
                              if item.get("last_run") else None),
                    last_status=item.get("last_status"), last_result=item.get("last_result"),
                    allowed_tools=list(item.get("allowed_tools") or []),
                    allowed_paths=list(item.get("allowed_paths") or []),
                    requires_approval=bool(item.get("requires_approval", False)),
                    approved=bool(item.get("approved", False)),
                    max_runs=item.get("max_runs"), run_count=int(item.get("run_count", 0) or 0),
                    idempotency_key=item.get("idempotency_key"),
                    task_type=item.get("task_type"),
                    max_late_minutes=float(item.get("max_late_minutes", 5.0)),
                    updated_at=(datetime.fromisoformat(item["updated_at"])
                                 if item.get("updated_at") else None),
                    approval_fingerprint=item.get("approval_fingerprint"),
                    history=list(item.get("history") or [])[-20:], persisted=True,
                )
                if not any(t.name == trigger.name for t in self._triggers):
                    self._triggers.append(trigger)
        except Exception as exc:
            log_degraded(logger, exc, "src/core/proactive_engine.py:_load_persisted_automations")

    def _save_automations(self) -> None:
        persisted = [self._trigger_to_dict(t) for t in self._triggers if t.persisted]
        _control = {"query", "interval_minutes", "run_at", "one_shot", "run_at_hours",
                    "enabled", "requires_approval", "approved", "max_runs",
                    "allowed_tools", "allowed_paths", "idempotency_key", "task_type",
                    "max_late_minutes", "updated_at"}
        _execution = {"last_run", "last_status", "last_result", "history", "run_count"}
        try:
            self._automation_path.parent.mkdir(parents=True, exist_ok=True)
            lock_path = self._automation_path.with_suffix(".lock")
            lock_handle = open(lock_path, "a", encoding="utf-8")  # noqa: SIM115
            try:
                if fcntl is not None:
                    fcntl.flock(lock_handle.fileno(), fcntl.LOCK_EX)
                previous = []
                if self._automation_path.exists():
                    try:
                        previous = json.loads(self._automation_path.read_text(encoding="utf-8"))
                    except Exception:
                        previous = []
                old_by_name = {x.get("name"): x for x in previous if isinstance(x, dict)}
                for _name in self._deleted_names:
                    old_by_name.pop(_name, None)
                merged = []
                for item in persisted:
                    old = old_by_name.pop(item["name"], None)
                    if not old:
                        merged.append(item)
                        continue
                    out = dict(old)
                    old_ctrl = str(old.get("updated_at") or "")
                    new_ctrl = str(item.get("updated_at") or "")
                    if new_ctrl >= old_ctrl:
                        out.update({k: item.get(k) for k in _control if k in item})
                    old_exec = str(old.get("last_run") or "")
                    new_exec = str(item.get("last_run") or "")
                    if new_exec >= old_exec:
                        out.update({k: item.get(k) for k in _execution if k in item})
                    merged.append(out)
                # Un nombre ausente en la copia local no se borra aquí: puede ser
                # un engine que aún no recargó. El borrado explícito se hace con
                # delete_automation y el archivo queda consistente al recargar.
                merged.extend(old_by_name.values())
                tmp = self._automation_path.with_suffix(".tmp")
                tmp.write_text(json.dumps(merged, ensure_ascii=False, indent=2), encoding="utf-8")
                tmp.chmod(0o600)
                tmp.replace(self._automation_path)
                self._automation_path.chmod(0o600)
            finally:
                if fcntl is not None:
                    fcntl.flock(lock_handle.fileno(), fcntl.LOCK_UN)
                lock_handle.close()
            self._automation_mtime = self._automation_path.stat().st_mtime
        except Exception as exc:
            log_degraded(logger, exc, "src/core/proactive_engine.py:_save_automations")

    def add_automation(self, name: str, query: str, *, interval_minutes: int = 0,
                       run_at: datetime | None = None,
                       run_at_hours: list[int] | None = None,
                       min_ewma_threshold: float = 0.0,
                       allowed_tools: list[str] | None = None,
                       allowed_paths: list[str] | None = None,
                       requires_approval: bool = False,
                       max_runs: int | None = None,
                       idempotency_key: str | None = None,
                       task_type: str | None = None,
                       max_late_minutes: float = 5.0,
                       ) -> ProactiveTrigger:
        """Crea una automatización persistida (una vez o intervalo)."""
        name, query = (name or "").strip(), (query or "").strip()
        if not name or not query:
            raise ValueError("nombre y consulta son obligatorios")
        if any(t.name == name for t in self._triggers):
            raise ValueError(f"ya existe una automatización con nombre {name!r}")
        one_shot = run_at is not None
        if not one_shot and interval_minutes <= 0:
            raise ValueError("indicá interval_minutes > 0 o run_at")
        if run_at_hours and any(h < 0 or h > 23 for h in run_at_hours):
            raise ValueError("run_at_hours debe estar entre 0 y 23")
        trigger = ProactiveTrigger(
            name=name, query=query, interval_minutes=max(0, interval_minutes),
            run_at=run_at, one_shot=one_shot, run_at_hours=list(run_at_hours or []),
            min_ewma_threshold=min_ewma_threshold,
            allowed_tools=list(allowed_tools or []),
            allowed_paths=list(allowed_paths or []),
            requires_approval=requires_approval,
            max_runs=max_runs,
            idempotency_key=idempotency_key,
            task_type=task_type, max_late_minutes=max_late_minutes,
            updated_at=datetime.now(),
            persisted=True,
        )
        self._triggers.append(trigger)
        self._deleted_names.discard(name)
        self._save_automations()
        logger.info(f"[ProactiveEngine] Automatización creada: {name}")
        return trigger

    def list_automations(self) -> list[dict[str, Any]]:
        return [self._trigger_to_dict(t) for t in self._triggers if t.persisted]

    def set_automation_enabled(self, name: str, enabled: bool) -> bool:
        for trigger in self._triggers:
            if trigger.name == name and trigger.persisted:
                trigger.enabled = bool(enabled)
                trigger.updated_at = datetime.now()
                self._save_automations()
                return True
        return False

    def delete_automation(self, name: str) -> bool:
        for idx, trigger in enumerate(self._triggers):
            if trigger.name == name and trigger.persisted:
                del self._triggers[idx]
                self._deleted_names.add(name)
                self._save_automations()
                return True
        return False

    def _record_automation_run(self, trigger: ProactiveTrigger, status: str,
                               result: str = "") -> None:
        if not trigger.persisted:
            return
        trigger.last_status = status
        trigger.last_result = (result or "")[:500]
        trigger.last_run = datetime.now()
        trigger.history.append({"at": trigger.last_run.isoformat(timespec="seconds"),
                                "status": status, "result": trigger.last_result})
        trigger.history = trigger.history[-20:]
        if trigger.one_shot:
            trigger.enabled = False
        trigger.run_count += 1
        if trigger.max_runs is not None and trigger.run_count >= trigger.max_runs:
            trigger.enabled = False
        self._save_automations()

    def reload_automations(self) -> None:
        """Recarga automatizaciones persistidas si el archivo cambió."""
        if not self._automation_path.exists():
            return
        self._triggers = [t for t in self._triggers if not t.persisted]
        self._load_persisted_automations()
        self._automation_mtime = self._automation_path.stat().st_mtime

    def _maybe_reload_automations(self) -> None:
        if (self._automation_path.exists()
                and self._automation_path.stat().st_mtime != self._automation_mtime):
            self.reload_automations()

    @staticmethod
    def _policy_fingerprint(trigger: ProactiveTrigger) -> str:
        payload = {
            "query": trigger.query, "interval_minutes": trigger.interval_minutes,
            "run_at": trigger.run_at.isoformat() if trigger.run_at else None,
            "run_at_hours": list(trigger.run_at_hours),
            "allowed_tools": sorted(trigger.allowed_tools),
            "allowed_paths": sorted(trigger.allowed_paths),
            "requires_approval": trigger.requires_approval,
            "max_runs": trigger.max_runs, "task_type": trigger.task_type,
            "max_late_minutes": trigger.max_late_minutes,
        }
        return hashlib.sha256(json.dumps(payload, sort_keys=True, default=str).encode()).hexdigest()[:16]

    @staticmethod
    def _automation_block_reason(trigger: ProactiveTrigger) -> str | None:
        if trigger.requires_approval:
            if not trigger.approved:
                return "pending_approval"
            if trigger.approval_fingerprint != ProactiveEngine._policy_fingerprint(trigger):
                return "pending_approval"
        if trigger.max_runs is not None and trigger.run_count >= trigger.max_runs:
            return "max_runs"
        return None

    def approve_automation(self, name: str) -> bool:
        for trigger in self._triggers:
            if trigger.name == name and trigger.persisted:
                trigger.approved = True
                trigger.approval_fingerprint = ProactiveEngine._policy_fingerprint(trigger)
                trigger.enabled = True
                trigger.updated_at = datetime.now()
                self._save_automations()
                return True
        return False

    def reject_automation(self, name: str) -> bool:
        for trigger in self._triggers:
            if trigger.name == name and trigger.persisted:
                trigger.approved = False
                trigger.approval_fingerprint = None
                trigger.enabled = False
                trigger.updated_at = datetime.now()
                self._save_automations()
                return True
        return False


    def register_dynamic_triggers(self) -> None:
        """
        Genera triggers desde patrones frecuentes del UserProfile.
        Solo activa si ewma > threshold del FeedbackLoop.
        """
        if not self._profile:
            return
        try:
            patterns = self._profile.get_frequent_patterns()
            for p in patterns:
                # ✅ ISSUE-066/067: la condición usa `hits` (conteo crudo) y no
                # `weight`: desde la delta rule el peso es una **frecuencia
                # relativa** (0-1) y el umbral ≥5 de antes nunca se cumpliría,
                # desactivando en silencio los triggers dinámicos. Para aristas
                # viejas sin `hits` se cae al peso anterior (≥5) como respaldo.
                hits = p.get("hits")
                if not (isinstance(hits, (int, float)) and hits >= 5
                        or (hits is None and p.get("weight", 0) >= 5)):
                    continue
                category = p.get("category", "")
                label = p.get("label", "")
                if category == "topic" and label in {"weather_query", "news_query"}:
                    trigger = ProactiveTrigger(
                        name=f"auto_{label}",
                        query=f"Dame información actualizada sobre: {label.replace('_', ' ')}",
                        interval_minutes=120,
                        run_at_hours=[7, 8, 9, 18, 19],
                        min_ewma_threshold=0.75,
                    )
                    if not any(t.name == trigger.name for t in self._triggers):
                        self.register_trigger(trigger)
        except Exception as e:
            logger.warning(f"[ProactiveEngine] Dynamic triggers error: {e}")

    # ── EWMA ─────────────────────────────────────────────────────────────────

    async def _get_ewma(self) -> float:
        """
        Lee EWMA del FeedbackLoop. Retorna 1.0 si no disponible.
        ✅ v1.3.1: get_global_stats() es coroutine, requiere await.
        """
        if not _FEEDBACK_AVAILABLE:
            return 1.0
        try:
            fl = await get_feedback_loop()
            # ✅ FIX v1.3.1: Añadido await — get_global_stats es async
            stats = await fl.get_global_stats() if hasattr(fl, "get_global_stats") else {}
            # ✅ ISSUE-067: sin señales DECIDIDAS no hay evidencia de mala calidad
            # → 1.0 (no bloquear). Antes la tasa dividía por el total e incluía
            # las señales neutras, así que quedaba artificialmente baja (0.12) y
            # bloqueaba cualquier umbral de calidad.
            if int(stats.get("decided_count") or 0) <= 0:
                return 1.0
            return float(stats.get("global_success_rate", 1.0))
        except Exception as e:
            log_degraded(logger, e, "src/core/proactive_engine.py:_get_ewma")
            return 1.0

    # ── Loop principal ────────────────────────────────────────────────────────

    async def run_forever(self) -> None:
        """Loop cada 60s evaluando triggers."""
        self._running = True
        self._start_time = datetime.now()  # ✅ FIX v1.3.0: Track startup time
        self.register_dynamic_triggers()
        logger.info(f"[ProactiveEngine] Loop iniciado (grace={self._startup_grace_seconds}s)")

        while self._running:
            now = datetime.now()

            # ✅ FIX v1.3.0: Startup grace period — no disparar nada en los primeros N segundos
            if self._start_time is not None:
                elapsed_since_start = (now - self._start_time).total_seconds()
                if elapsed_since_start < self._startup_grace_seconds:
                    remaining = self._startup_grace_seconds - elapsed_since_start
                    logger.debug(
                        f"[ProactiveEngine] Grace period activo — {remaining:.0f}s restantes"
                    )
                    await asyncio.sleep(60)
                    continue

            self._maybe_reload_automations()
            ewma = await self._get_ewma()

            for trigger in self._triggers:
                if (trigger.run_at is not None and trigger.last_run is None
                        and now > trigger.run_at + timedelta(minutes=trigger.max_late_minutes)):
                    trigger.last_status = "missed"
                    trigger.last_run = now
                    trigger.enabled = False
                    if trigger.persisted:
                        self._save_automations()
                    continue
                if not trigger.should_fire(now):
                    continue
                if ewma < trigger.min_ewma_threshold:
                    logger.debug(
                        f"[ProactiveEngine] {trigger.name} skip — "
                        f"ewma={ewma:.2f} < {trigger.min_ewma_threshold}"
                    )
                    continue
                # ✅ CAAC Fase 1: verificar voice_active_event antes de disparar
                if self._voice_active_event is not None and self._voice_active_event.is_set():
                    logger.debug(
                        f"[ProactiveEngine] {trigger.name} postponed — voz activa"
                    )
                    continue
                _block = self._automation_block_reason(trigger)
                if _block:
                    trigger.last_status = _block
                    trigger.last_run = now
                    if trigger.persisted:
                        self._save_automations()
                    continue
                trigger.last_run = now
                if trigger.persisted:
                    self._save_automations()
                asyncio.create_task(self._fire(trigger))

            await asyncio.sleep(60)

            # [B2]: Predicción proactiva si voice idle >= 60s
            if self.check_voice_idle(idle_seconds=60):
                # ✅ FIX: antes el resultado de _predict_next_intent() se
                # descartaba por completo (create_task sin usar el retorno) —
                # calculaba una query candidata y no hacía nada con ella.
                # _fire_predicted_intent() reusa el mismo pipeline
                # dispatch+TTS que los triggers programados (_fire()), con
                # un prefijo distinto para dejar claro que es una sugerencia
                # basada en patrones, no una alerta programada.
                asyncio.create_task(self._fire_predicted_intent())

    async def _fire(self, trigger: ProactiveTrigger) -> None:
        """
        Ejecuta trigger: procesa query y habla resultado.
        ✅ CAAC Fase 1:
          - Re-verifica voice_active_event al inicio (puede haber cambiado
            desde que se encoló el create_task).
          - Si TaskQueue disponible: encola con priority LOW para no bloquear
            el path de voz/usuario.
          - Si no hay TaskQueue: despacha directo (comportamiento legacy).
        """
        # Guard final: si voz activa, posponer 15s y reintentar una vez
        if self._voice_active_event is not None and self._voice_active_event.is_set():
            logger.debug(f"[ProactiveEngine] {trigger.name} — voz activa, retry en 15s")
            await asyncio.sleep(15)
            if self._voice_active_event.is_set():
                logger.debug(f"[ProactiveEngine] {trigger.name} — sigue activa, cancelado")
                return

        logger.info(f"[ProactiveEngine] Firing: {trigger.name}")
        self._last_fire_time = datetime.now()  # [B2]: track for voice idle
        from src.tools_mcp.tool_executor import (
            reset_automation_policy,
            set_automation_policy,
        )
        _policy_token = set_automation_policy(trigger.allowed_tools, trigger.allowed_paths)
        try:
            if trigger.query == "__SYSTEM_CHECK__":
                await self._handle_system_check()
                return

            _md = {"forced_task_type": trigger.task_type} if trigger.task_type else {}
            msg = Message(content=trigger.query, role=MessageRole.SYSTEM, metadata=_md)

            # ✅ CAAC Fase 1: TaskQueue opt-in — solo triggers proactivos van a la cola
            if _TASKQUEUE_AVAILABLE and self._task_queue is not None and TaskPriority is not None:
                try:
                    task = await self._task_queue.enqueue(
                        name=f"proactive_{trigger.name}",
                        payload={"query": trigger.query, "trigger": trigger.name},
                        priority=TaskPriority.LOW,
                        timeout_seconds=30.0,
                        metadata={"source": "proactive_engine"},
                    )
                    # Ejecutar la tarea directamente en este contexto
                    # (TaskQueue gestiona prioridad; el worker somos nosotros aquí)
                    response = await self._dispatcher.process(
                        msg, session_id="proactive"
                    )
                    task.status = __import__(
                        'src.core.task_queue', fromlist=['TaskStatus']
                    ).TaskStatus.COMPLETED
                except Exception as tq_err:
                    logger.warning(
                        f"[ProactiveEngine] TaskQueue error, fallback directo: {tq_err}"
                    )
                    response = await self._dispatcher.process(
                        msg, session_id="proactive"
                    )
            else:
                response = await self._dispatcher.process(msg, session_id="proactive")

            if response.error:
                logger.warning(f"[ProactiveEngine] {trigger.name} error: {response.error}")
                self._record_automation_run(trigger, "error", str(response.error))
                return

            self._record_automation_run(trigger, "ok", response.content or "")
            if self._tts:
                prefix = f"Aviso de {trigger.name.replace('_', ' ')}: "
                text = prefix + (response.content or "")[:300]
                await self._tts.speak(text)
            else:
                logger.info(
                    f"[ProactiveEngine] {trigger.name}: "
                    f"{(response.content or '')[:100]}"
                )

        except Exception as e:
            logger.error(f"[ProactiveEngine] Fire error {trigger.name}: {e}")
            self._record_automation_run(trigger, "error", str(e))
        finally:
            reset_automation_policy(_policy_token)

    async def _handle_system_check(self) -> None:
        """Chequeo de salud sin LLM — usa ContextSensor."""
        if not self._sensor:
            return
        try:
            hint = self._sensor.get_context_hint()
            if hint and self._tts:
                await self._tts.speak(f"Alerta del sistema: {hint}")
        except Exception as e:
            logger.warning(f"[ProactiveEngine] system check error: {e}")

    # ── [B2]: Voice idle + Intent prediction ────────────────────────────────

    def check_voice_idle(self, idle_seconds: float) -> bool:
        """
        [B2] Retorna True si han pasado idle_seconds desde el último _fire().
        Threshold: idle_seconds > 30 (configurable vía parámetro).
        Retorna False si _running=False o si nunca se disparó un trigger.
        """
        if not self._running:
            return False
        if self._last_fire_time is None:
            return False
        elapsed = (datetime.now() - self._last_fire_time).total_seconds()
        return elapsed > idle_seconds

    async def _predict_next_intent(self) -> str | None:
        """
        [B2] Lee patrones frecuentes del UserProfile y predice el próximo intent.
        Aplica peso temporal: hour_weight = 1.0 + 0.5 si now.hour en run_at_hours del trigger.
        Retorna query del top-1 patrón ponderado, o None si no hay patrones.
        No debe bloquear — siempre llamar via create_task().
        """
        try:
            if not self._profile:
                return None
            patterns = self._profile.get_frequent_patterns()
            if not patterns:
                return None
            now = datetime.now()
            # Buscar trigger con run_at_hours que coincida con hora actual
            matching_hours = {
                t.name for t in self._triggers
                if t.run_at_hours and now.hour in t.run_at_hours
            }
            best_query: str | None = None
            best_score = -1.0
            for p in patterns:
                base_weight = float(p.get("weight", 1.0))
                # hour_weight: +0.5 si el label del patrón coincide con trigger activo en esta hora
                label = p.get("label", "")
                hour_weight = 1.5 if any(label in name for name in matching_hours) else 1.0
                score = base_weight * hour_weight
                if score > best_score:
                    best_score = score
                    best_query = f"Dame información actualizada sobre: {label.replace('_', ' ')}"
            return best_query
        except Exception as e:
            logger.warning(f"[ProactiveEngine] _predict_next_intent error: {e}")
            return None

    async def _fire_predicted_intent(self) -> None:
        """
        ✅ NUEVO: consume el resultado de _predict_next_intent() — antes se
        calculaba y se descartaba. Reusa el mismo guard de voz activa y el
        mismo pipeline dispatch+TTS que _fire(), pero con prefijo distinto
        ("Basado en tus patrones...") para dejar claro que es una sugerencia
        inferida de patrones de uso, no una alerta programada explícitamente.
        No debe bloquear — se llama vía create_task() desde run_forever().
        """
        query = await self._predict_next_intent()
        if not query:
            return

        if self._voice_active_event is not None and self._voice_active_event.is_set():
            logger.debug("[ProactiveEngine] predicted intent — voz activa, descartado")
            return

        logger.info(f"[ProactiveEngine] Predicted intent firing: {query!r}")
        try:
            msg = Message(content=query, role=MessageRole.SYSTEM)
            response = await self._dispatcher.process(msg, session_id="proactive_predicted")

            if response.error:
                logger.warning(f"[ProactiveEngine] predicted intent error: {response.error}")
                return

            if self._tts:
                text = "Basado en tus patrones, tal vez te interese: " + (response.content or "")[:300]
                await self._tts.speak(text)
            else:
                logger.info(f"[ProactiveEngine] predicted intent: {(response.content or '')[:100]}")
        except Exception as e:
            logger.error(f"[ProactiveEngine] predicted intent fire error: {e}")

    def stop(self) -> None:
        self._running = False
        logger.info("[ProactiveEngine] Detenido")

    # ── Utilidades ────────────────────────────────────────────────────────────

    def get_stats(self) -> dict[str, Any]:
        return {
            "running": self._running,
            "startup_grace_seconds": self._startup_grace_seconds,
            "start_time": self._start_time.isoformat() if self._start_time else None,
            "triggers": [
                {
                    "name": t.name,
                    "enabled": t.enabled,
                    "interval_minutes": t.interval_minutes,
                    "last_run": t.last_run.isoformat() if t.last_run else None,
                    "min_ewma_threshold": t.min_ewma_threshold,
                }
                for t in self._triggers
            ],
        }
