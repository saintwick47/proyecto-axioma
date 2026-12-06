#!/usr/bin/env python3
# ═══════════════════════════════════════════════════════════════
# AXIOMA v4.8.0 — Clasificador Core: Pipeline Explícito y Trazable
# ═══════════════════════════════════════════════════════════════
# Ruta: /ruta/a/axioma/src/router/classifier_core.py
# Autor: SaintWick
# Propósito: Clasificación de intenciones con pipeline explícito
# v4.2.0: Pipeline trazable por AST (preprocess → calibrate → assign)
# v4.2.1: Variantes sin acento en KEYWORD_MAP
# v4.3.0: add_example() — online learning incremental
# v4.4.0: LOCATION_QUERY
# v4.5.0: WEB_SEARCH keywords OSS/GitHub
# v4.6.0: KEYWORD_MAP WEB_SEARCH saneado — 13 FP eliminados
# v4.6.1: TRAINING_EXAMPLES WEB_SEARCH expandido con hechos actuales
# v4.7.0: KEYWORD_MAP — eliminados 22 falsos positivos:
#   CODE_GENERATION: codigo/código/programar/programa/genera/generá/
#                    crea/creá/escribí/escribe/función/funcion/clase
#   CODE_DEBUGGING:  error
#   CODE_EXPLANATION: explica/explicar/qué hace/que hace/
#                     cómo funciona/como funciona
#   WEB_SEARCH:  mejores/recientes/últimas/ultimas/últimos/ultimos/
#                alternativas/alternativa/populares
#   WEATHER:     tiempo
#   DATA_ANALYSIS: analizar/analiza
#   TECH_SUPPORT: ayuda
#   Guard de negación: _has_leading_negation() en code_verb+context
#   y en KEYWORD_MAP scan para _CODE_TASK_TYPES.
# v4.8.0: THRESHOLD ADAPTATIVO por tipo de tarea + ajuste por feature variance
#   - ADAPTIVE_THRESHOLDS: dict[str, float] por TaskType.value
#   - _adaptive_threshold(task_type): instance method, considera _last_feature_std
#   - _assign_task_type_adaptive(): nueva lógica con threshold por tipo
#   - _record_feature_std(): tracking de varianza para ajuste dinámico
#   - Backward compat: si threshold=0.7 (default), usa adaptive.
#                        Si threshold != 0.7, override global (compat legacy).
#   - MIN_FLOOR_THRESHOLD=0.3 preserva el comportamiento del floor original.
# ═══════════════════════════════════════════════════════════════
import logging
import re
import time
import json
import threading
from collections import OrderedDict
from contextvars import ContextVar
from typing import Optional, Dict, Any, List, Tuple

try:  # numpy opcional; el fallback Python mantiene el comportamiento
    import numpy as _np
except ImportError:  # pragma: no cover — entorno mínimo sin numpy
    _np = None
from pathlib import Path
from datetime import datetime
from config.paths import Paths
from config.settings import settings
from src.domain.types import TaskType
from src.router.classifier_embedding import ClassifierEmbeddingMixin
from src.router.classifier_learning import ClassifierLearningMixin
from src.router.classifier_keyword_rules import ClassifierKeywordRulesMixin
from src.router.classifier_scoring import ClassifierScoringMixin
from src.router.classifier_cache import ClassifierCacheMixin
from src.router.classifier_keywords import (
    _WORD_BOUNDARY_KEYWORDS as _TABLA_WORD_BOUNDARY,
    FINANCE_KEYWORDS as _TABLA_FINANCE,
    KEYWORD_MAP as _TABLA_KEYWORD_MAP,
    TRAINING_EXAMPLES as _TABLA_TRAINING,
)
logger = logging.getLogger(__name__)

# ── NEGACIÓN — constantes y helper de módulo ────────────────────────────────
# Usados en _classify_by_keywords() para evitar que "no generes código"
# sea clasificado como CODE_GENERATION.
_NEGATION_WINDOW: int = 40  # ventana de chars antes del match
_NEGATION_PREFIXES: frozenset = frozenset({
    "no ", "no\t", "nunca ", "sin ", "jamás ", "jamas ",
    "don't ", "dont ", "do not ", "ni ", "tampoco ",
})

def _has_leading_negation(text: str) -> bool:
    """True si hay negación en los primeros _NEGATION_WINDOW chars del texto preprocesado."""
    window = text[:_NEGATION_WINDOW]
    return any(window.startswith(neg) or f" {neg}" in window for neg in _NEGATION_PREFIXES)

# ═══════════════════════════════════════════════════════════════
# ✅ v4.8.0: CONSTANTES DE THRESHOLD ADAPTATIVO
# ═══════════════════════════════════════════════════════════════
# Threshold mínimo (floor) — preserva comportamiento original v4.7.0.
# Si calibrated_score < MIN_FLOOR_THRESHOLD → fallback directo a GENERAL_CHAT.
MIN_FLOOR_THRESHOLD: float = 0.3
# Threshold por defecto cuando el TaskType no está en ADAPTIVE_THRESHOLDS.
ADAPTIVE_DEFAULT_THRESHOLD: float = 0.65
# Incremento de threshold cuando feature variance es alta (muchas scores
# similares en embeddings). Indica clasificador "indeciso" → ser más estricto.
ADAPTIVE_VARIANCE_BOOST: float = 0.10
ADAPTIVE_VARIANCE_THRESHOLD: float = 0.4
ADAPTIVE_VARIANCE_MAX: float = 0.95  # cap superior
# Threshold por tipo de tarea — más sensible para code/search,
# más estricto para system/jarvis. Razón: un threshold único (0.7)
# penaliza tareas conversacionales (muchos falsos positivos) y es
# permisivo en tareas críticas (falsos negativos).
ADAPTIVE_THRESHOLDS: Dict[str, float] = {
    # ── Code generation & related — más sensible (recall++) ──
    "code_generation":   0.55,
    "code_correction":   0.55,
    "code_explanation":  0.55,
    "code_review":       0.55,
    "code_optimization": 0.55,
    "code_testing":      0.55,
    "code_documentation":0.55,
    "code_migration":    0.55,
    "code_deployment":   0.55,
    "code_debugging":    0.55,
    "code_search":       0.55,
    "file_search":       0.60,   # ✅ plan_rafael (2026-08-31)
    "code_autonomous":   0.55,
    # ── Search & research — moderadamente sensible ──
    "web_search":        0.60,
    "news_search":       0.60,
    "academic_search":   0.60,
    "research":          0.60,
    # ── Analysis — estándar-ish ──
    "data_analysis":     0.65,
    "document_analysis": 0.65,
    "sentiment_analysis":0.65,
    "trend_analysis":    0.65,
    "risk_analysis":     0.70,
    # ── Validation — estricto ──
    "quality_validation":0.70,
    "fact_checking":     0.70,
    "security_audit":    0.75,
    # ── Data queries — estándar ──
    "weather_query":     0.65,
    "finance_query":     0.65,
    "time_query":        0.55,
    "news_query":        0.65,
    "location_query":    0.65,
    # ── Conversational — catch-all sensible ──
    "general_chat":      0.50,
    "technical_support": 0.60,
    "tutoring":          0.60,
    "brainstorming":     0.60,
    "roleplay":          0.60,
    "content_creation":  0.60,
    "poetry_generation": 0.60,
    "script_writing":    0.60,
    "translation":       0.60,
    "summarization":     0.60,
    # ── Visual — estricto (costoso si clasifica mal) ──
    "screenshot_analysis":0.75,
    "screen_describe":    0.75,
    # ── System — muy estricto ──
    "system_control":    0.75,
    "app_launch":        0.75,
    "volume_control":    0.75,
    "screenshot":        0.75,
    "camera_describe":   0.75,
    # ── Jarvis / autónomo — muy estricto ──
    "jarvis_query":      0.80,
    "autonomous_task":   0.80,
}

try:
    from tools.detailed_logger import get_logger
    _LOGGER_AVAILABLE = True
except ImportError:
    _LOGGER_AVAILABLE = False

_SHADOW_MODEL: dict[str, Any] | None = None
_SHADOW_LOADED = False


def _shadow_model_path() -> Path:
    return Paths.ROOT / "data" / "router_shadow.json"


def _load_shadow_model() -> dict[str, Any] | None:
    """Carga el artefacto F2LLM+LinearSVC; None si no existe o no coincide."""
    global _SHADOW_MODEL, _SHADOW_LOADED
    if _SHADOW_LOADED:
        return _SHADOW_MODEL
    _SHADOW_LOADED = True
    try:
        path = _shadow_model_path()
        if not path.exists():
            return None
        data = json.loads(path.read_text(encoding="utf-8"))
        if data.get("dimension") != 896 or not data.get("labels") or not data.get("coef"):
            return None
        _SHADOW_MODEL = data
        return _SHADOW_MODEL
    except Exception as exc:
        logging.getLogger(__name__).debug("[ROUTE_SHADOW] modelo no disponible: %s", exc)
        return None


# ✅ 2026-12-04 (revisión): el shadow se calculaba sobre `query` = preview de 50 caracteres (los
# call sites de _log_router pasan text[:50]) → margen/score de textos largos salían de una consulta
# truncada y no coincidían con `replay`/`--recompute-shadow`. `classify()` publica el texto completo
# en este ContextVar (se copia a to_thread) y el shadow lo usa si coincide con el preview.
_ROUTE_FULL_TEXT: ContextVar[str] = ContextVar("route_full_text", default="")


def set_route_text(text: str) -> None:
    _ROUTE_FULL_TEXT.set(text or "")


def _shadow_text(preview: str) -> str:
    full = _ROUTE_FULL_TEXT.get()
    clave = lambda t: re.sub(r"[^a-z0-9]", "", (t or "").lower())[:20]   # noqa: E731
    return full if full and clave(full) == clave(preview) else preview


# Caché LRU propia (reemplaza lru_cache): NO memoriza fallos del modelo. Con lru_cache, una consulta
# hecha mientras el embedding aún cargaba quedaba fijada en (None, 0, 0) hasta reiniciar.
_F2LLM_CACHE: OrderedDict[str, tuple[str | None, float, float]] = OrderedDict()
_F2LLM_CACHE_MAX = 512
_F2LLM_LOCK = threading.Lock()


def _f2llm_predict(query: str) -> tuple[str | None, float, float]:
    """Predicción F2LLM+LinearSVC: (label, margen top1-top2, score top1), con caché de aciertos."""
    with _F2LLM_LOCK:
        hit = _F2LLM_CACHE.get(query)
        if hit is not None:
            _F2LLM_CACHE.move_to_end(query)
            return hit
    res = _f2llm_compute(query)
    if res[0] is not None:
        with _F2LLM_LOCK:
            _F2LLM_CACHE[query] = res
            while len(_F2LLM_CACHE) > _F2LLM_CACHE_MAX:
                _F2LLM_CACHE.popitem(last=False)
    return res


_f2llm_predict.cache_clear = _F2LLM_CACHE.clear  # type: ignore[attr-defined]


def _f2llm_compute(query: str) -> tuple[str | None, float, float]:
    """Cálculo sin caché del F2LLM+LinearSVC."""
    try:
        model = _load_shadow_model()
        if not model:
            return None, 0.0, 0.0
        from src.memory.embedding_model_singleton import get_embedding_model
        emb = get_embedding_model().embed(query)
        if emb is None:
            return None, 0.0, 0.0
        coef = model["coef"]
        intercept = model["intercept"]
        if _np is not None:
            scores_arr = _np.asarray(coef, dtype=_np.float32) @ _np.asarray(emb, dtype=_np.float32)
            scores_arr = scores_arr + _np.asarray(intercept, dtype=_np.float32)
            order = _np.argsort(-scores_arr)
            top = int(order[0])
            margin = float(scores_arr[top] - scores_arr[order[1]]) if len(order) > 1 else 1.0
            return str(model["labels"][top]), margin, float(scores_arr[top])
        scores = [sum(a * b for a, b in zip(row, emb, strict=True)) + b
                  for row, b in zip(coef, intercept, strict=True)]
        order = sorted(range(len(scores)), key=lambda i: scores[i], reverse=True)
        top = order[0]
        margin = scores[top] - scores[order[1]] if len(order) > 1 else 1.0
        return str(model["labels"][top]), float(margin), float(scores[top])
    except Exception as exc:
        logging.getLogger(__name__).debug("[ROUTE_F2LLM] no disponible: %s", exc)
        return None, 0.0, 0.0


def _shadow_route(query: str) -> str:
    """Ruta shadow F2LLM+LinearSVC; solo compara, no decide.

    Si el flag está apagado o falta el artefacto, conserva el fallback regex.
    """
    if getattr(settings, "router_shadow_mode", False):
        label, _margin, _score = _f2llm_predict(query)
        if label:
            return label
    # Fallback conservador: sólo se usa si el router nuevo no está disponible.
    import unicodedata
    q = unicodedata.normalize("NFD", (query or "").lower())
    q = "".join(c for c in q if not unicodedata.combining(c))
    if re.search(
        r"\b(crea|creá|genera|generá|escribí|escribe|escribime|haceme|necesito)\b.*"
        r"\b(programa|script|funci[oó]n|clase|c[oó]digo)\b|\.py\b", q):
        return "code_generation"
    try:
        from .classifier_api import _is_finance_normalized, _is_weather_normalized
        if _is_weather_normalized(q):
            return "weather_query"
        if _is_finance_normalized(q):
            return "finance_query"
    except Exception as _se:
        logging.getLogger(__name__).debug("[ROUTE_SHADOW] %s", _se)
    if re.search(r"\b(busca|buscá|buscame|link|url)\b", q):
        return "web_search"
    return "general_chat"


def _log_router(query: str, task_type: str, model_selected: str,
                confidence: float, cache_hit: bool = False,
                duration: float = None, api_required: bool = False):
    if not _LOGGER_AVAILABLE:
        return
    try:
        log = get_logger()
        if getattr(log, "is_initialized", False):
            log.log_router_decision(query, task_type, model_selected,
                                    confidence, cache_hit, duration, api_required)
            # ✅ Fase 7: una línea única por turno para shadow/observabilidad.
            log.log_event("ROUTE",
                          f"{task_type} | method={model_selected} | conf={confidence:.2f}",
                          level="INFO",
                          extra={"query_preview": query[:60], "task_type": task_type,
                                 "method": model_selected, "confidence": confidence})
            try:
                from config.settings import settings as _rs
                if (getattr(_rs, "router_shadow_mode", False)
                        and task_type not in ("INIT", "FACADE", "CORE", "PENDING", "UNKNOWN")):
                    _label, _margin, _score = _f2llm_predict(_shadow_text(query))
                    _shadow = _label or _shadow_route(query)
                    log.log_event("ROUTE_SHADOW",
                                  f"old={task_type} shadow={_shadow} margin={_margin:.3f}",
                                  level="INFO",
                                  extra={"task_type": task_type,
                                         "shadow": _shadow,
                                         "shadow_margin": round(_margin, 4),
                                         "shadow_score": round(_score, 4),
                                         "agreement": _shadow == task_type,
                                         "query_preview": query[:60]})
            except Exception as _se:
                logging.getLogger(__name__).debug("[ROUTE_SHADOW] %s", _se)
    except Exception as _d2e:
        logging.getLogger(__name__).debug(f"[D2 classifier_core.py:161] excepción degradada (intencional): {_d2e}")

def _log_error(error: Exception, context: str, extra: dict = None):
    if not _LOGGER_AVAILABLE:
        return
    try:
        log = get_logger()
        if getattr(log, "is_initialized", False):
            log.log_error(error, context=context, extra_info=extra)
    except Exception as _d2e:
        logging.getLogger(__name__).debug(f"[D2 classifier_core.py:171] excepción degradada (intencional): {_d2e}")

# ✅ 2026-10-13 (refactorización, pieza 4): las tablas de palabras viven ahora en
# `classifier_keywords.py`, junto a las otras cuatro. Se importan acá con los MISMOS nombres,
# así el resto del archivo —y quien las importe de este módulo— sigue funcionando igual.


class IntentClassifierCore(
    ClassifierLearningMixin, ClassifierCacheMixin, ClassifierScoringMixin,
    ClassifierKeywordRulesMixin, ClassifierEmbeddingMixin
):
    """
    Núcleo de clasificación de intenciones con pipeline explícito y trazable.
    Pipeline: classify() → preprocess → keywords/embeddings → calibrate → assign
    ✅ v4.8.0: Threshold adaptativo por tipo de tarea + ajuste por feature variance.
    """
    __slots__ = [
        'model_path', 'threshold', 'use_embeddings', '_cache', '_cache_ttl',
        '_model', '_vectorizer', '_training_vectors', '_stats',
        # ✅ v4.8.0: tracking de feature variance + flag de adaptive
        '_last_feature_std', '_adaptive_enabled',
    ]


    # ✅ 2026-10-13: las tablas de palabras se movieron a `classifier_keywords.py`
    # (refactorización por partes, R14 exceptuado el 2026-10-12). Se re-exponen como
    # ATRIBUTOS DE CLASE para no cambiar nada: el código las usa como `self.KEYWORD_MAP`
    # y como `IntentClassifierCore._WORD_BOUNDARY_KEYWORDS`.
    KEYWORD_MAP = _TABLA_KEYWORD_MAP
    FINANCE_KEYWORDS = _TABLA_FINANCE
    _WORD_BOUNDARY_KEYWORDS = _TABLA_WORD_BOUNDARY
    TRAINING_EXAMPLES = _TABLA_TRAINING

    def __init__(self, model_path: Optional[Path] = None, threshold: float = 0.7, use_embeddings: bool = True):
        start = time.perf_counter()
        _log_router("INIT", "CORE", "initializing", 0.0)
        self.model_path = model_path or Paths.ROOT / "data" / "classifier_model.json"
        self.threshold = threshold
        self.use_embeddings = use_embeddings
        self._cache: Dict[str, Tuple[TaskType, float, datetime]] = {}
        self._cache_ttl = 300
        self._model = None
        self._vectorizer = None
        self._training_vectors: Dict[str, List[List[float]]] = {}
        self._stats = {
            "total_classifications": 0, "cache_hits": 0, "cache_misses": 0,
            "keyword_classifications": 0, "embedding_classifications": 0, "special_classifications": 0,
        }
        # ✅ v4.8.0: tracking de feature variance para ajuste dinámico del threshold
        self._last_feature_std: float = 0.0
        # ✅ v4.8.0: flag para habilitar/deshabilitar adaptive (default ON)
        self._adaptive_enabled: bool = True
        try:
            self._load_model()
            duration = time.perf_counter() - start
            _log_router("INIT", "CORE", "initialized", 1.0, duration=duration)
            logger.info(f"IntentClassifierCore initialized: threshold={threshold}, adaptive={self._adaptive_enabled}")
        except Exception as e:
            duration = time.perf_counter() - start
            _log_error(e, "IntentClassifierCore.__init__", extra={"threshold": threshold})
            _log_router("INIT", "CORE", "init_failed", 0.0, duration=duration)
            raise

    def classify(self, text: str) -> Tuple[TaskType, float]:
        start = time.perf_counter()
        processed_text = self._preprocess_text(text)
        cached = self._get_from_cache(text)
        if cached is not None:
            self._stats["total_classifications"] += 1
            self._stats["cache_hits"] += 1
            duration = time.perf_counter() - start
            _log_router(text[:50], cached[0].value, "cache", cached[1],
                        cache_hit=True, duration=duration)
            return cached
        self._stats["cache_misses"] += 1
        raw_intent: Optional[str] = None
        raw_score: float = 0.0
        classification_source: str = "none"
        raw_intent, raw_score = self._classify_by_keywords(processed_text)
        classification_source = "keywords"
        if raw_intent is None and self.use_embeddings:
            raw_intent, raw_score = self._classify_by_embeddings(text)
            classification_source = "embeddings"
        calibrated_score = self.calibrate_probability(raw_score)
        # ✅ v4.8.0: threshold adaptativo por tipo de tarea + ajuste por variance
        task_type = self._assign_task_type_adaptive(calibrated_score, raw_intent)
        self._save_to_cache(text, task_type, calibrated_score)
        self._stats["total_classifications"] += 1
        if classification_source == "keywords":
            self._stats["keyword_classifications"] += 1
        elif classification_source == "embeddings":
            self._stats["embedding_classifications"] += 1
        duration = time.perf_counter() - start
        _log_router(
            text[:50], task_type.value, classification_source,
            calibrated_score, duration=duration,
            api_required=TaskType.is_search_related(task_type.value),
        )
        return task_type, calibrated_score

    def _load_model(self) -> None:
        start = time.perf_counter()
        if not self.model_path.exists():
            self._training_vectors = {}
            logger.debug("No trained model found, using keyword fallback")
            return
        try:
            with open(self.model_path, encoding="utf-8") as f:
                data = json.load(f)
            self._training_vectors = data.get("vectors", {})
            duration = time.perf_counter() - start
            logger.debug(f"Loaded core model: {len(self._training_vectors)} examples in {duration:.4f}s")
        except Exception as e:
            duration = time.perf_counter() - start
            _log_error(e, "IntentClassifierCore._load_model", extra={"model_path": str(self.model_path)})
            logger.warning(f"Failed to load core model: {e}")
            self._training_vectors = {}

    def get_supported_types(self) -> List[str]:
        return [t.value for t in TaskType]

    def get_stats(self) -> Dict[str, Any]:
        return {
            "cache_size": len(self._cache),
            "training_examples": sum(len(examples) for examples in self._training_vectors.values()),
            "task_types_supported": len(self.get_supported_types()),
            "threshold": self.threshold,
            "use_embeddings": self.use_embeddings,
            "classification_stats": self._stats.copy(),
            # ✅ v4.8.0: exponer info de adaptive threshold
            "adaptive_enabled": self._adaptive_enabled,
            "last_feature_std": self._last_feature_std,
            "adaptive_thresholds_count": len(ADAPTIVE_THRESHOLDS),
            "adaptive_default_threshold": ADAPTIVE_DEFAULT_THRESHOLD,
            "min_floor_threshold": MIN_FLOOR_THRESHOLD,
        }
