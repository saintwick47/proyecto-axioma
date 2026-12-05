#!/usr/bin/env python3
# ═══════════════════════════════════════════════════════════════
# AXIOMA — classifier_keyword_rules.py  (REFACTORIZACIÓN POR PARTES)
# Ruta: src/router/classifier_keyword_rules.py
#
# ✅ 2026-10-13 (pieza 4, R14 exceptuado el 2026-10-12 / decisión C4 reabierta):
#   Clasificación POR PALABRAS CLAVE extraída de `src/router/classifier_core.py`, sin cambios de
#   comportamiento. Mismo patrón que `classifier_embedding.py`.
#
#   Qué se movió desde classifier_core.py:
#     - `_keyword_match`, `_set_keyword_count`, `_set_keyword_any`  → helpers (eran @staticmethod)
#     - `_is_greeting_or_basic_chat`  → saludo / chat básico
#     - `_classify_by_keywords`       → el motor de reglas (122 líneas: el bloque más grande)
#
#   `IntentClassifierCore` hereda ahora `ClassifierKeywordRulesMixin`, así la API pública
#   (self._classify_by_keywords, …) NO cambia.
#
#   Dos detalles de la extracción, para que no sorprendan:
#     · `_WORD_BOUNDARY_KEYWORDS` se importa del módulo de DATOS `classifier_keywords.py`, que es
#       exactamente de dónde sale el atributo de clase: es el mismo objeto, sin ciclo de import.
#     · `_log_router` vive en classifier_core y se importa DIFERIDO dentro del método que lo usa
#       (igual que documenta `classifier_embedding.py`).
#   El estado y los helpers que usa (`self._preprocess_text`, `self.KEYWORD_MAP`, `self._stats`, …)
#   los aporta `IntentClassifierCore`: este mixin sólo los usa.
# ═══════════════════════════════════════════════════════════════
from __future__ import annotations

import logging
import re
import time
import unicodedata
from collections import Counter
from typing import Optional, Set, Tuple

from src.domain.types import TaskType
from src.utils.degradation import log_degraded
from src.router.classifier_keywords import (
    _WORD_BOUNDARY_KEYWORDS, CODE_CONTEXT_KEYWORDS, CODE_EXPLANATION_KEYWORDS, CODE_VERBS,
    GREETING_PATTERNS, LOCATION_PATTERNS, QUALITY_VALIDATION_KEYWORDS, VISION_SCREEN_KEYWORDS,
)

logger = logging.getLogger(__name__)

# "prueba/test" es code_testing solo si el objeto es técnico.
_NONCODE_TEST = re.compile(
    r"\b(pruebas?|tests?)\s+(de\s+)?(manejo|embarazo|vocabulario|estafa|estafaron|"
    r"sangre|orina|drogas|alcohol|conducir|nivel|ingreso|admisi[oó]n|diagn[oó]stico)\b"
    r"|\b(pruebas?|tests?)\s+de\s+que\b", re.I)


# ✅ 2026-11-28 (plan ruteo, revisión Fase 1b): detector ÚNICO de "pedido de CREAR código".
# Antes: lista negra (_CODE_INFO/_CODE_NOCODE) → "necesito una clase de inglés" o "tests de
# vocabulario" seguían yendo a CODE_GENERATION. Ahora exige EVIDENCIA POSITIVA: verbo de
# creación + artefacto + (lenguaje/.py | "que/para + acción" | tests unitarios). Lo comparten
# este mixin y APIDetector (classifier_api.py) — una sola fuente de verdad.
_CODE_INFO = re.compile(
    r"\b(saber|entender|explic\w*|que hace|para que sirve|como funciona|significa)\b")
# ✅ 2026-12-04: la exclusión va ADYACENTE al sustantivo ("código de descuento"). Antes bastaba un
# "de descuento" en cualquier lugar y bloqueaba "escribime un script que calcule el 15% de descuento".
_CODE_NOCODE = re.compile(
    r"\b((clase|programa|codigo|script|funcion|modulo) de "
    r"(matematica|yoga|radio|entrenamiento|descuento|ejercicios?|cocina|baile)|"
    r"postal|pelicula|gimnasio)\b")
_CODE_VERBO = re.compile(
    r"\b(crea|genera|escribi|escribe|arma|implementa|desarrolla|escribime|haceme|hace|"
    r"necesito|quiero|creame|generame|armame|programame)\b")
_CODE_ARTEFACTO = re.compile(
    r"\b(script|programa|funcion\w*|clase|modulo|codigo|bot|app|aplicacion|herramienta|pdfs?|"
    r"tests? unitarios?|pruebas unitarias|pytest|unittest)\b|\.py\b")
# "tests" a secas es ambiguo ("tests de vocabulario"): solo cuenta con una acción técnica concreta.
_CODE_TEST_SOLO = re.compile(r"\btests?\b")
_CODE_TEST_FUERTE = re.compile(
    r"\b(para|de|que) (\w+ )?(sumar|restar|multiplicar|dividir|validar|calcular|ordenar|parsear|"
    r"convertir|verificar|comprobar|testear|filtrar|leer|escribir|contar|listar|renombrar|procesar|"
    r"funcion|clase|modulo|script|codigo)\b")
_CODE_APP = re.compile(r"\b(app|aplicacion)\b")
_CODE_LANG = re.compile(
    r"(?<!\w)(python|bash|java|javascript|js|typescript|c\+\+|rust|go|sql|php|ruby|"
    r"powershell|html|css)(?!\w)|\.py\b")
_CODE_TESTS = re.compile(r"\b(tests? unitarios?|pruebas unitarias|pytest|unittest)\b")
_CODE_ACCION = re.compile(
    r"\b(que|para) (\w+ )?(haga|valide|sume|calcule|escanee|cuente|lea|genere|ordene|"
    r"descargue|envie|procese|convierta|busque|muestre|imprima|verifique|liste|copie|"
    r"renombre|mida|monitoree|parsee|extraiga|automatice|responda|junte|juntar|avise|avisar|\w+(ar|er|ir))\b")


def _code_fold(text: str) -> str:
    """Minúsculas y sin acentos (creá→crea, función→funcion)."""
    t = unicodedata.normalize("NFD", text.lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def is_code_creation_request(text: str) -> bool:
    """True si el texto pide CREAR un artefacto de código (evidencia positiva, no lista negra)."""
    t = _code_fold(text)
    if _CODE_INFO.search(t) or _CODE_NOCODE.search(t):
        return False
    if not _CODE_VERBO.search(t):
        return False
    lang = _CODE_LANG.search(t)
    if not _CODE_ARTEFACTO.search(t):
        return bool(_CODE_TEST_SOLO.search(t) and (lang or _CODE_TEST_FUERTE.search(t)))
    if _CODE_APP.search(t) and not lang:
        return False
    return bool(lang or _CODE_TESTS.search(t) or _CODE_ACCION.search(t)
                or (_CODE_TEST_SOLO.search(t) and _CODE_TEST_FUERTE.search(t)))


_HORA_NO = re.compile(r"\b(hasta|desde|a) que hora\b|\bhorarios?\b|\b(atiende|abre|cierra|empieza|termina|sale|llega)\b")
_HORA_REAL = re.compile(r"\b(que hora es|hora actual|hora en|zona horaria|decime la hora|dame la hora)\b")
_PRONOSTICO_ECON = re.compile(
    r"\b(dolar(es)?|euro(s)?|bitcoin|inflacion|economia|bolsa|mercado|acciones|ventas|precio(s)?|"
    r"cotizacion|riesgo pais)\b")


_PROYECCION = re.compile(r"\b(pronostico|prediccion|proyeccion|estimacion|historico|evolucion)\b")


class ClassifierKeywordRulesMixin:
    """Clasificación por reglas de palabras clave.

    Extraído de IntentClassifierCore (pieza 4). El motor de reglas mira el texto ya preprocesado y
    devuelve (intención, confianza) o None si ninguna regla aplica.
    """

    @staticmethod
    def _keyword_match(keyword: str, text: str) -> bool:
        if ' ' in keyword:
            return keyword in text
        if keyword in _WORD_BOUNDARY_KEYWORDS:
            return bool(re.search(r'\b' + re.escape(keyword) + r'\b', text))
        return keyword in text

    @staticmethod
    def _set_keyword_count(keyword_set: Set[str], text: str) -> int:
        return sum(1 for kw in keyword_set if ClassifierKeywordRulesMixin._keyword_match(kw, text))

    @staticmethod
    def _set_keyword_any(keyword_set: Set[str], text: str) -> bool:
        return any(ClassifierKeywordRulesMixin._keyword_match(kw, text) for kw in keyword_set)

    def _is_greeting_or_basic_chat(self, processed_text: str) -> bool:
        # ✅ FIX: el facade (classifier.py PASO "greeting_fast_path") llama
        # a este método con el texto crudo, no con _preprocess_text() aplicado.
        # Normalizamos acá para no depender de que el caller lo haga bien.
        text_lower = self._preprocess_text(processed_text)
        if len(text_lower) < 20:
            # ✅ Plan ruteo Fase 1: "hi" como substring matcheaba "chiste".
            if re.search(r"\b(hola|hello|hi|buenos|buenas)\b", text_lower):
                return True
        for pattern in GREETING_PATTERNS:
            if re.match(pattern, text_lower, re.I):
                return True
        if re.search(r'qué puedes hacer|que puedes hacer|en qué me ayudas|en que me ayudas|para qué sirves|puedes ayudarme', text_lower):
            return not self._set_keyword_any(CODE_CONTEXT_KEYWORDS, text_lower)
        if (re.search(r'(puedes|puedo|me puedes|ayuda|ayudame|ayudarme|necesito|quiero).*código', text_lower)
                and not is_code_creation_request(text_lower)):
            has_specific_verb = any(v in text_lower for v in [
                "genera", "crea", "escribe", "implementa", "def ", "class ",
                "función", "clase", "script", "programa"
            ])
            if not has_specific_verb:
                return True
        return False

    def _classify_by_keywords(self, processed_text: str) -> Tuple[Optional[str], float]:
        from src.router.classifier_core import _has_leading_negation, _log_router  # noqa: F401
        start = time.perf_counter()
        # ✅ FIX: el facade (classifier.py PASO 3 "keywords_fallback") llama
        # a este método con el texto crudo — nunca pasa por _preprocess_text().
        # LOCATION_PATTERNS no tiene re.IGNORECASE, así que "¿Dónde estamos?"
        # (con mayúscula) no matcheaba nunca y cursaba silenciosamente a
        # keywords_miss. Confirmado con re.search directo: falla en crudo,
        # matchea en minúsculas. Normalizamos acá, en el límite de la función,
        # para no depender de que cada caller futuro lo haga bien.
        processed_text = self._preprocess_text(processed_text)
        if self._is_greeting_or_basic_chat(processed_text):
            duration = time.perf_counter() - start
            _log_router(processed_text[:50], TaskType.GENERAL_CHAT.value, "keywords_greeting", 0.9, duration=duration)
            return TaskType.GENERAL_CHAT.value, 0.9
        # ✅ v0.6.9f: el compound code_verb+context va PRIMERO (antes de
        # explanation y quality) — una orden de GENERAR código ("Generá una
        # función que calcule el precio…", "Generá tests… que deba validar…")
        # no debe perder contra un FP de explanation/quality. "Explicá qué
        # hace…" no tiene verbo de CODE_VERBS → sigue por explanation.
        # ✅ 2026-11-24: pedido de CREAR un artefacto de código → CODE_GENERATION.
        # Una sola regla estructural, antes de probar/busca/test.
        if is_code_creation_request(processed_text):
            duration = time.perf_counter() - start
            _log_router(processed_text[:50], TaskType.CODE_GENERATION.value,
                        "code_creation", 0.9, duration=duration)
            return TaskType.CODE_GENERATION.value, 0.9
        code_verb_matches = self._set_keyword_count(CODE_VERBS, processed_text)
        code_context_matches = self._set_keyword_count(CODE_CONTEXT_KEYWORDS, processed_text)
        if code_verb_matches > 0 and code_context_matches >= 1:
            # ✅ v4.7.0: guard de negación — "no generes código" no es CODE_GENERATION.
            if not _has_leading_negation(processed_text):
                duration = time.perf_counter() - start
                _log_router(processed_text[:50], TaskType.CODE_GENERATION.value, "keywords", 0.85, duration=duration)
                return TaskType.CODE_GENERATION.value, 0.85
        code_explanation_matches = self._set_keyword_count(CODE_EXPLANATION_KEYWORDS, processed_text)
        has_code_context = self._set_keyword_any(CODE_CONTEXT_KEYWORDS, processed_text)
        if code_explanation_matches > 0 and has_code_context:
            duration = time.perf_counter() - start
            _log_router(processed_text[:50], TaskType.CODE_EXPLANATION.value, "keywords", 0.80, duration=duration)
            return TaskType.CODE_EXPLANATION.value, 0.80
        quality_validation_matches = self._set_keyword_count(QUALITY_VALIDATION_KEYWORDS, processed_text)
        if quality_validation_matches > 0:
            duration = time.perf_counter() - start
            _log_router(processed_text[:50], TaskType.QUALITY_VALIDATION.value, "keywords", 0.80, duration=duration)
            return TaskType.QUALITY_VALIDATION.value, 0.80
        has_analiza = any(kw in processed_text for kw in ["analiza", "analizá", "analizar", "análisis"])
        has_datos = "datos" in processed_text or "data" in processed_text
        if has_analiza and has_datos:
            duration = time.perf_counter() - start
            _log_router(processed_text[:50], TaskType.DATA_ANALYSIS.value, "keywords", 0.70, duration=duration)
            return TaskType.DATA_ANALYSIS.value, 0.70
        if self._set_keyword_any(VISION_SCREEN_KEYWORDS, processed_text):
            duration = time.perf_counter() - start
            _log_router(processed_text[:50], TaskType.SCREENSHOT_ANALYSIS.value, "keywords_vision", 0.90, duration=duration)
            return TaskType.SCREENSHOT_ANALYSIS.value, 0.90
        for pattern in LOCATION_PATTERNS:
            if re.search(pattern, processed_text):
                duration = time.perf_counter() - start
                _log_router(processed_text[:50], TaskType.LOCATION_QUERY.value, "keywords_location", 0.90, duration=duration)
                return TaskType.LOCATION_QUERY.value, 0.90
        # ✅ v0.7.5 (ISSUE-073): consulta de DATO verificable → WEB_SEARCH.
        # Caso real (log 12-09): "¿Dónde se ubica la falla geológica en el valle
        # de Calamuchita…?" → keywords_miss → general_chat → 0 tools, 0 fuentes,
        # 208 s. Se reusa `expects_factual_grounding()` (una sola fuente de verdad
        # con el chat) en vez de duplicar la lista de marcadores, y se exige que
        # NO sea una consulta de código/proyecto (esas no necesitan web).
        # ⚠️ `has_code_context` NO alcanza como guarda: usa substring matching y
        # "int" matchea dentro de "**int**endente" (medido: la consulta real
        # "…candidatos para intendente en villa general belgrano" quedaba marcada
        # como contexto de código). Se exige señal REAL de código: verbo de código
        # + contexto, o sintaxis explícita.
        _sintaxis_codigo = bool(re.search(
            r"(```|\bdef\s+\w|\bclass\s+\w|\bimport\s+\w|\breturn\b)",
            processed_text))
        _es_pedido_de_codigo = (
            (code_verb_matches > 0 and code_context_matches >= 1) or _sintaxis_codigo)
        if not _es_pedido_de_codigo:
            try:
                from src.core.dispatcher_handlers import expects_factual_grounding
                if expects_factual_grounding(processed_text):
                    duration = time.perf_counter() - start
                    _log_router(processed_text[:50], TaskType.WEB_SEARCH.value,
                                "keywords_factual", 0.6, duration=duration)
                    return TaskType.WEB_SEARCH.value, 0.6
            except Exception as e:
                # AUD-SIL: si el hook no se puede importar, se sigue el ruteo
                # normal (no se inventa una ruta) pero queda registrado.
                log_degraded(logger, e, "src/router/classifier_core.py:factual_grounding")
        # ✅ v0.6.8pp (logs/reg_error.txt 15:03): "escribí en una línea:
        # \"prueba de historial netron-123\"" → code_testing porque "prueba"
        # aparecía en el TEXTO CITADO (contenido a escribir, no una orden de
        # testear). Los spans entre comillas suelen ser contenido del usuario
        # (strings, nombres de archivo, citas) — no los usamos para decidir
        # intención por keyword. Las órdenes fuera de comillas siguen matcheando.
        _text_no_quotes = re.sub(
            r"[\"'“”‘’]([^\"'“”‘’]{0,120})[\"'“”‘’]", " ", processed_text
        )
        # Falsos positivos medidos en el heldout semántico (2026-11-29).
        _text_sin_comillas = _text_no_quotes
        # Horarios de comercio/farmacia: dato web antes de la guarda de hora.
        if re.search(r"\b(farmacia|comercio|local|negocio)\b", _text_sin_comillas) and re.search(
                r"\b(abre|abren|cierra|cierran|horario|hasta que hora)\b", _text_sin_comillas):
            return TaskType.WEB_SEARCH.value, 0.8
        # ✅ 2026-12-04 (revisión): se quitaron dos retornos tempranos a general_chat ("%" y
        # "abre/cierra/horario"). Corrían ANTES de KEYWORD_MAP y pisaban rutas legítimas:
        # "traducí: aumentó 30%", "resumime: el 40% votó" o "traducí: la tienda abre a las 9" caían a
        # chat. Los falsos positivos reales son de keywords concretas y se filtran abajo.
        if re.search(r"\bcarta de renuncia\b", _text_sin_comillas):
            return TaskType.GENERAL_CHAT.value, 0.8
        if re.search(r"\bparo\b", _text_sin_comillas) and re.search(
                r"\b(transporte|colectivos|trenes|servicio)\b", _text_sin_comillas):
            return TaskType.NEWS_SEARCH.value, 0.8
        _t_fold = _code_fold(_text_no_quotes)
        matches = [
            self.KEYWORD_MAP[kw]
            for kw in self.KEYWORD_MAP
            if ClassifierKeywordRulesMixin._keyword_match(kw, _text_no_quotes)
            # "hasta qué hora atiende / horario / abre": no es la hora actual (solo filtra "hora").
            and not (kw == "hora" and _HORA_NO.search(_t_fold) and not _HORA_REAL.search(_t_fold))
            # "pronóstico del dólar" no es clima.
            and not (_code_fold(kw).startswith("pronostic") and _PRONOSTICO_ECON.search(_t_fold))
        ]
        if _NONCODE_TEST.search(_text_no_quotes):
            matches = [m for m in matches if m != TaskType.CODE_TESTING.value]
        if matches:
            most_common = Counter(matches).most_common(1)[0][0]
            duration = time.perf_counter() - start
            # ✅ v4.7.0: guard de negación — bloquea tareas de código si hay negación.
            _CODE_TASK_TYPES = {
                TaskType.CODE_GENERATION.value, TaskType.CODE_DEBUGGING.value,
                TaskType.CODE_EXPLANATION.value, TaskType.CODE_OPTIMIZATION.value,
                TaskType.CODE_CORRECTION.value, TaskType.CODE_REVIEW.value,
            }
            if most_common in _CODE_TASK_TYPES and _has_leading_negation(processed_text):
                pass  # cae a embeddings → PASO 4 LLM
            else:
                _log_router(processed_text[:50], most_common, "keywords", 0.6, duration=duration)
                return most_common, 0.6
        if "noticias" in processed_text or "news" in processed_text:
            duration = time.perf_counter() - start
            _log_router(processed_text[:50], TaskType.NEWS_SEARCH.value, "keywords", 0.6, duration=duration)
            return TaskType.NEWS_SEARCH.value, 0.6
        # Una proyección ("pronóstico del dólar") no es una cotización: que decida web/chat.
        if (not self._set_keyword_any(CODE_CONTEXT_KEYWORDS, processed_text)
                and not _PROYECCION.search(_code_fold(processed_text))):
            for kw in self.FINANCE_KEYWORDS:
                if ClassifierKeywordRulesMixin._keyword_match(kw, processed_text):
                    duration = time.perf_counter() - start
                    _log_router(processed_text[:50], TaskType.FINANCE_QUERY.value, "keywords", 0.6, duration=duration)
                    return TaskType.FINANCE_QUERY.value, 0.6
        duration = time.perf_counter() - start
        _log_router(processed_text[:50], "none", "keywords_miss", 0.0, duration=duration)
        return None, 0.0
