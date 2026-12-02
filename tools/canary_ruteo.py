#!/usr/bin/env python3
# ═══════════════════════════════════════════════════════════════
# AXIOMA — tools/canary_ruteo.py
# Ruta: /ruta/a/axioma/tools/canary_ruteo.py
#
# ✅ 2026-11-30: canary del router F2LLM con DATOS REALES ETIQUETADOS (no solo el log del shadow).
#   Tres pasos, todos locales (nada sale del equipo, nada se commitea: `data/canary/` va al .gitignore):
#
#     extract  → reconstruye filas desde logs/reg_error.txt (líneas ROUTE / ROUTE_SHADOW) y la DB
#                de memoria (consulta COMPLETA, sesión, origen) y redacta secretos/datos personales.
#     label    → etiquetado A CIEGAS en terminal (no muestra active/shadow: evita sesgo de anclaje).
#     report   → métricas con intervalos de confianza exactos, estimación estratificada, tabla de
#                tamaños de muestra y barrido de umbrales del modo primario.
#
#   Uso:
#     python tools/canary_ruteo.py extract --db data/memory/axioma.db
#     python tools/canary_ruteo.py extract --db data/memory/axioma.db --recompute-shadow
#     python tools/canary_ruteo.py label --sample 60
#     python tools/canary_ruteo.py report
#     python tools/canary_ruteo.py selftest
#
#   Por qué así (decisiones de diseño):
#     · El log solo guarda 60 caracteres de la consulta y solo las DISCREPANCIAS del shadow, sin margen
#       ni score. `extract --recompute-shadow` recalcula label/margen/score sobre la consulta completa.
#     · El shadow F2LLM solo conoce 7 etiquetas (SHADOW_LABELS). Una ruta activa fuera de ese conjunto
#       (system_control, time_query, news…) NO es un error del shadow: el reporte la separa.
#     · `expected_route` lo pone una persona; `active_route` NUNCA se usa como verdad.
#     · Una consulta puede tener varias rutas aceptables (`acceptable_routes`): muchas son ambiguas.
# ═══════════════════════════════════════════════════════════════
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import re
import sqlite3
import sys
import tempfile
import unicodedata
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from collections.abc import Iterable

_ROOT = Path(__file__).resolve().parents[1]
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

DEFAULT_FILE = _ROOT / "data" / "canary" / "canary.jsonl"
DEFAULT_LOGS = [_ROOT / "logs" / "reg_error.txt", _ROOT / "logs" / "reg_error_old.txt"]
DEFAULT_DB = _ROOT / "data" / "memory" / "axioma.db"

SHADOW_LABELS = ("general_chat", "code_explanation", "weather_query", "finance_query",
                 "web_search", "code_generation", "content_creation")
LABEL_MENU = [
    *SHADOW_LABELS,
    "news_search", "code_debugging", "code_review", "system_control", "time_query",
    "translation", "summarization", "data_analysis", "other"]
CANON = {"news_query": "news_search"}
SKIP_ROUTES = {"INIT", "FACADE", "CORE", "PENDING", "UNKNOWN"}
TARGETS = {"weather_query": 25, "finance_query": 25, "code_generation": 25,
           "code_explanation": 25, "general_chat": 40, "web_search": 25,
           "content_creation": 20, "system_control": 20}

_LOG_RE = re.compile(
    r"^\[(?P<ts>\d{4}-\d\d-\d\d \d\d:\d\d:\d\d\.\d+)\]\s+\[(?P<lvl>[A-Z]+)\s*\]\s+"
    r"\[(?P<cat>[A-Z_]+)\s*\]\s+(?P<msg>.*)$")


def canon(route: str | None) -> str:
    return CANON.get(route or "", route or "")


def _fold(text: str) -> str:
    t = unicodedata.normalize("NFD", (text or "").lower())
    return "".join(c for c in t if unicodedata.category(c) != "Mn")


def _key(text: str) -> str:
    """Clave de cruce log↔DB: primeros 30 alfanuméricos sin acentos."""
    return re.sub(r"[^a-z0-9]", "", _fold(text))[:30]


# ───────────────────────── redacción ─────────────────────────
_REDACT: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"(?i)\b(contrase[ñn]a|password|clave|token|api[_ ]?key|secret)\s*[:=]\s*\S+"), r"\1: <SECRETO>"),
    (re.compile(r"\b(?:sk|tvly|ghp|gho|xox[abp]|AKIA|AIza)[-_A-Za-z0-9]{12,}\b"), "<CLAVE>"),
    (re.compile(r"\b[A-Za-z0-9_\-]{32,}\b"), "<TOKEN>"),
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "<EMAIL>"),
    (re.compile(r"\b\d{2}-\d{8}-\d\b"), "<CUIT>"),
    (re.compile(r"\b\d{1,2}\.\d{3}\.\d{3}\b"), "<DNI>"),
    (re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b"), "<IP>"),
    (re.compile(r"(?<!\d)(?:\+\d{1,3}[\s-]?)?(?:\(?\d{2,4}\)?[\s-]){1,2}\d{4}(?!\d)"), "<TEL>"),
    (re.compile(r"/home/[^/\s]+"), "/home/<USER>"),
]


def redact(text: str) -> str:
    for pat, rep in _REDACT:
        text = pat.sub(rep, text)
    return text


# ───────────────────────── estadística ─────────────────────────
def _binom_cdf(k: int, n: int, p: float) -> float:
    if p <= 0.0:
        return 1.0
    if p >= 1.0:
        return 1.0 if k >= n else 0.0
    lp, lq = math.log(p), math.log1p(-p)
    total = 0.0
    for i in range(0, k + 1):
        logc = math.lgamma(n + 1) - math.lgamma(i + 1) - math.lgamma(n - i + 1)
        total += math.exp(logc + i * lp + (n - i) * lq)
    return min(total, 1.0)


def cp_upper(k: int, n: int, conf: float = 0.95) -> float:
    """Cota superior (unilateral, Clopper-Pearson) de la tasa de error con k errores en n."""
    if n <= 0:
        return 1.0
    if k >= n:
        return 1.0
    lo, hi = k / n, 1.0
    for _ in range(80):
        mid = (lo + hi) / 2
        if _binom_cdf(k, n, mid) > 1 - conf:
            lo = mid
        else:
            hi = mid
    return hi


def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float]:
    if n == 0:
        return 0.0, 1.0
    p = k / n
    den = 1 + z * z / n
    centro = (p + z * z / (2 * n)) / den
    mar = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / den
    return max(0.0, centro - mar), min(1.0, centro + mar)


def n_needed(errores: int, tasa: float, conf: float = 0.95, tope: int = 5000) -> int:
    """Menor n tal que, con `errores` observados, la cota superior de la tasa real ≤ `tasa`."""
    n = max(errores + 1, 1)
    while n < tope and cp_upper(errores, n, conf) > tasa:
        n += 1
    return n


# ───────────────────────── E/S ─────────────────────────
def _atomic_write(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), suffix=".tmp")
    with open(fd, "w", encoding="utf-8") as fh:
        for r in rows:
            fh.write(json.dumps(r, ensure_ascii=False) + "\n")
    Path(tmp).replace(path)
    path.chmod(0o600)


def load_rows(path: Path) -> list[dict[str, Any]]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines() if line.strip()]


def _row_id(ts: str, query: str) -> str:
    return hashlib.sha1(f"{ts}|{_fold(query)}".encode(), usedforsecurity=False).hexdigest()[:12]


# ───────────────────────── extract ─────────────────────────
def parse_log(paths: Iterable[Path]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """→ (rutas ROUTE finales por turno, discrepancias ROUTE_SHADOW)."""
    routes: list[dict[str, Any]] = []
    shadows: list[dict[str, Any]] = []
    for p in paths:
        if not p.exists():
            continue
        for line in p.read_text(encoding="utf-8", errors="replace").splitlines():
            m = _LOG_RE.match(line)
            if not m or m["cat"] not in ("ROUTE", "ROUTE_SHADOW"):
                continue
            ts = datetime.strptime(m["ts"], "%Y-%m-%d %H:%M:%S.%f")
            parts = m["msg"].split(" | ", 3)
            try:
                extra = json.loads(parts[-1]) if parts[-1].startswith("{") else {}
            except ValueError:
                extra = {}
            if m["cat"] == "ROUTE":
                task = parts[0].strip()
                if task in SKIP_ROUTES:
                    continue
                meth = re.search(r"method=([^\s|]+)", m["msg"])
                conf = re.search(r"conf=([0-9.]+)", m["msg"])
                routes.append({"ts": ts, "route": canon(task), "method": meth[1] if meth else "",
                               "conf": float(conf[1]) if conf else 0.0,
                               "preview": extra.get("query_preview", "")})
            else:
                new = re.search(r"shadow=(\S+)", m["msg"])
                shadows.append({"ts": ts, "shadow": canon(new[1]) if new else "",
                                "preview": extra.get("query_preview", "")})
    routes.sort(key=lambda r: r["ts"])
    final: list[dict[str, Any]] = []
    for r in routes:       # varios ROUTE por turno (cache/capas): se queda el último en 20 s
        if final and _key(final[-1]["preview"]) == _key(r["preview"]) \
                and r["ts"] - final[-1]["ts"] <= timedelta(seconds=20):
            final[-1] = r
        else:
            final.append(r)
    return final, shadows


def load_messages(db: Path, since: datetime | None) -> list[dict[str, Any]]:
    if not db.exists():
        return []
    con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        rows = con.execute("SELECT session_id, content, timestamp, metadata FROM messages "
                           "WHERE role='user' ORDER BY timestamp").fetchall()
    finally:
        con.close()
    out = []
    for sid, content, ts, meta in rows:
        try:
            t = datetime.fromisoformat(str(ts)).replace(tzinfo=None)
        except ValueError:
            continue
        if since and t < since:
            continue
        try:
            md = json.loads(meta) if meta else {}
        except ValueError:
            md = {}
        src = next((str(md[k]) for k in ("source", "origin", "channel", "interface") if md.get(k)), "unknown")
        out.append({"session_id": sid, "content": content, "ts": t, "source": src})
    return out


def build_rows(routes: list[dict[str, Any]], shadows: list[dict[str, Any]],
               msgs: list[dict[str, Any]], recompute: bool) -> list[dict[str, Any]]:
    by_key: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for m in msgs:
        by_key[_key(m["content"])].append(m)
    usados: set[int] = set()
    out: list[dict[str, Any]] = []
    for r in routes:
        k = _key(r["preview"])
        cand = [m for m in by_key.get(k, []) if id(m) not in usados
                and timedelta(seconds=-60) <= m["ts"] - r["ts"] <= timedelta(seconds=900)]
        msg = min(cand, key=lambda m: abs((m["ts"] - r["ts"]).total_seconds()), default=None)
        if msg:
            usados.add(id(msg))
        sh = next((s for s in shadows if _key(s["preview"]) == k
                   and abs((s["ts"] - r["ts"]).total_seconds()) <= 2.0), None)
        query = redact(msg["content"]) if msg else redact(r["preview"])
        row: dict[str, Any] = {
            "id": _row_id(r["ts"].isoformat(), query), "timestamp": r["ts"].isoformat(timespec="seconds"),
            "session_id": msg["session_id"] if msg else None, "query": query,
            "query_full": bool(msg), "source": msg["source"] if msg else "unknown",
            "active_route": r["route"], "active_method": r["method"], "active_conf": r["conf"],
            "shadow_route": sh["shadow"] if sh else r["route"], "shadow_inferred": sh is None,
            "shadow_margin": None, "shadow_score": None,
            "system_prerouted": r["route"] == "system_control", "tools_ejecutadas": None,
            "latency_ms": None, "error": None, "response_ok": None,
            "expected_route": None, "acceptable_routes": [], "ambiguous": False, "label_notes": ""}
        out.append(row)
    if recompute:
        from src.router.classifier_core import _f2llm_predict
        for row in out:
            label, margin, score = _f2llm_predict(row["query"])
            if label:
                row.update(shadow_route=canon(label), shadow_inferred=False,
                           shadow_margin=round(margin, 4), shadow_score=round(score, 4))
    return out


def cmd_extract(a: argparse.Namespace) -> int:
    since = datetime.fromisoformat(a.since) if a.since else None
    routes, shadows = parse_log([Path(p) for p in (a.log or DEFAULT_LOGS)])
    msgs = load_messages(Path(a.db), since)
    nuevas = build_rows([r for r in routes if not since or r["ts"] >= since], shadows, msgs, a.recompute_shadow)
    previas = {r["id"]: r for r in load_rows(Path(a.out))}
    vistos = {_fold(r["query"]) for r in previas.values()}
    agregadas = 0
    for r in nuevas:
        if r["id"] in previas:
            for campo in ("shadow_route", "shadow_margin", "shadow_score", "shadow_inferred"):
                if r.get(campo) is not None and a.recompute_shadow:
                    previas[r["id"]][campo] = r[campo]
        elif _fold(r["query"]) not in vistos:      # consultas repetidas: una sola fila
            previas[r["id"]] = r
            vistos.add(_fold(r["query"]))
            agregadas += 1
    _atomic_write(Path(a.out), previas.values())
    comp = sum(1 for r in nuevas if r["query_full"])
    print(f"ROUTE finales: {len(routes)} · cruzadas con la DB: {comp} · filas nuevas: {agregadas} · "
          f"total: {len(previas)} → {a.out}")
    if comp < len(nuevas):
        print(f"⚠️  {len(nuevas) - comp} filas sin consulta completa (solo preview de 50-60 caracteres).")
    print("Revisá el archivo antes de compartirlo: la redacción automática no es infalible.")
    return 0


def replay_rows(msgs: list[dict[str, Any]], classify_fn: Any, shadow_fn: Any,
                sys_fn: Any) -> list[dict[str, Any]]:
    """Reproduce consultas históricas contra clasificador activo y shadow."""
    out: list[dict[str, Any]] = []
    vistos: set[str] = set()
    for msg in msgs:
        texto = (msg["content"] or "").strip()
        clave = _fold(texto)
        if len(texto) < 3 or clave in vistos:
            continue
        vistos.add(clave)
        res = classify_fn(texto)
        ruta = canon(res["task_type"])
        metodo = res.get("method", "")
        conf = float(res.get("confidence", 0.0))
        pre = bool(sys_fn(texto))
        if pre:
            ruta, metodo = "system_control", "first_word_system_verb(replay)"
        label, margen, score = shadow_fn(texto)
        query = redact(texto)
        ts = msg["ts"].isoformat(timespec="seconds")
        out.append({
            "id": _row_id(ts, query), "timestamp": ts, "session_id": msg["session_id"],
            "query": query, "query_full": True, "source": msg["source"],
            "active_route": ruta, "active_method": metodo, "active_conf": conf,
            "shadow_route": canon(label) if label else ruta,
            "shadow_inferred": not label,
            "shadow_margin": round(margen, 4) if label else None,
            "shadow_score": round(score, 4) if label else None,
            "system_prerouted": pre, "tools_ejecutadas": None,
            "latency_ms": None, "error": None, "response_ok": None,
            "expected_route": None, "acceptable_routes": [], "ambiguous": False,
            "label_notes": "", "origin": "replay",
        })
    return out


def cmd_replay(a: argparse.Namespace) -> int:
    since = datetime.fromisoformat(a.since) if a.since else None
    msgs = load_messages(Path(a.db), since)
    if a.limit:
        msgs = msgs[-a.limit:]
    if not msgs:
        print("La DB no tiene consultas de usuario en ese rango.")
        return 1
    from src.router.classifier import IntentClassifier
    from src.router.classifier_core import _f2llm_predict
    try:
        from src.core.dispatcher_process import _is_system_command_intent as sys_fn
    except Exception as exc:
        print(f"⚠️  sin pre-ruteo de sistema ({exc}); system_prerouted=False")

        def sys_fn(_text: str) -> bool:
            return False
    nuevas = replay_rows(msgs, IntentClassifier().classify, _f2llm_predict, sys_fn)
    previas = {r["id"]: r for r in load_rows(Path(a.out))}
    vistos = {_fold(r["query"]) for r in previas.values()}
    agregadas = 0
    for row in nuevas:
        if row["id"] not in previas and _fold(row["query"]) not in vistos:
            previas[row["id"]] = row
            vistos.add(_fold(row["query"]))
            agregadas += 1
    _atomic_write(Path(a.out), previas.values())
    disc = sum(1 for r in nuevas if canon(r["active_route"]) != canon(r["shadow_route"]))
    print(f"Consultas reproducidas: {len(nuevas)} · filas nuevas: {agregadas} · "
          f"total: {len(previas)} → {a.out}")
    print(f"Discrepancias activo≠shadow: {disc} (incluye rutas fuera de las 7 etiquetas del shadow)")
    print("Revisá el archivo antes de compartirlo: la redacción automática no es infalible.")
    return 0


# ───────────────────────── label ─────────────────────────
def _pick_sample(rows: list[dict[str, Any]], n: int, seed: int, solo_disc: bool) -> list[dict[str, Any]]:
    pend = [r for r in rows if not r.get("expected_route")]
    rng = random.Random(seed)
    disc = [r for r in pend if canon(r["active_route"]) != canon(r["shadow_route"])]
    acuerdo = [r for r in pend if r not in disc]
    rng.shuffle(disc)
    rng.shuffle(acuerdo)
    elegidas = disc[:n] if solo_disc else disc[: max(1, int(n * 0.6))] + acuerdo[: n - min(len(disc), int(n * 0.6))]
    rng.shuffle(elegidas)       # orden al azar: no se adivina cuáles son discrepancias
    return elegidas[:n]


def cmd_label(a: argparse.Namespace) -> int:
    path = Path(a.file)
    rows = load_rows(path)
    if not rows:
        print("No hay filas: corré `extract` primero.")
        return 1
    index = {r["id"]: r for r in rows}
    cola = _pick_sample(rows, a.sample, a.seed, a.only_discrepancies)
    cuenta = Counter(canon(r["expected_route"]) for r in rows if r.get("expected_route"))
    print("Etiquetado A CIEGAS (no se muestran las rutas). Menú:")
    for i, lab in enumerate(LABEL_MENU, 1):
        print(f"  {i:2d}) {lab}")
    print("Ingresá número(s) separados por coma: el 1º es la ruta esperada, el resto son aceptables.")
    print("Comandos: s=saltear  a=marcar ambigua (se pide la etiqueta igual)  n=nota  q=salir\n")
    for j, row in enumerate(cola, 1):
        print(f"[{j}/{len(cola)}] ({row['source']}) {row['query']}")
        ambigua, nota = False, ""
        while True:
            raw = input("> ").strip().lower()
            if raw == "q":
                _atomic_write(path, index.values())
                return 0
            if raw == "s":
                break
            if raw == "a":
                ambigua = True
                continue
            if raw.startswith("n"):
                nota = raw[1:].strip() or input("nota: ").strip()
                continue
            try:
                idx = [int(x) for x in raw.replace(" ", "").split(",") if x]
                labs = [LABEL_MENU[i - 1] for i in idx]
            except (ValueError, IndexError):
                print("  número inválido")
                continue
            if not labs:
                continue
            row.update(expected_route=labs[0], acceptable_routes=labs[1:], ambiguous=ambigua, label_notes=nota)
            cuenta[labs[0]] += 1
            _atomic_write(path, index.values())
            break
    faltan = {k: v - cuenta.get(k, 0) for k, v in TARGETS.items() if cuenta.get(k, 0) < v}
    print("\nFaltan para el mínimo por categoría:", faltan or "nada")
    return 0


# ───────────────────────── report ─────────────────────────
def _ok(row: dict[str, Any], ruta: str) -> bool:
    aceptadas = {canon(row["expected_route"])} | {canon(x) for x in row.get("acceptable_routes", [])}
    return canon(ruta) in aceptadas


def primary_route(row: dict[str, Any], margin: float, score: float | None) -> str:
    """Simula el modo primario: solo rescata general_chat."""
    m, s = row.get("shadow_margin"), row.get("shadow_score")
    if canon(row["active_route"]) != "general_chat" or m is None:
        return row["active_route"]
    if m >= margin and (score is None or (s is not None and s >= score)):
        return row["shadow_route"]
    return row["active_route"]


def _fmt(k: int, n: int) -> str:
    lo, hi = wilson(k, n)
    return f"{k}/{n} = {100 * k / n:.1f}%  (IC95% {100 * lo:.0f}-{100 * hi:.0f}%)" if n else "sin datos"


def cmd_report(a: argparse.Namespace) -> int:
    todas = load_rows(Path(a.file))
    et = [r for r in todas if r.get("expected_route")]
    if not et:
        print("No hay filas etiquetadas.")
        return 1
    print(f"Filas totales: {len(todas)} · etiquetadas: {len(et)} · ambiguas: {sum(1 for r in et if r.get('ambiguous'))}")
    print(f"Con consulta completa: {sum(1 for r in et if r.get('query_full'))}/{len(et)}\n")

    print("── Cobertura vs. mínimo por categoría (ruta esperada) ──")
    cnt = Counter(canon(r["expected_route"]) for r in et)
    for k, v in TARGETS.items():
        print(f"  {k:18s} {cnt.get(k, 0):3d}/{v:3d} {'✅' if cnt.get(k, 0) >= v else '⬜'}")

    sistemas = {"activo": lambda r: r["active_route"], "shadow": lambda r: r["shadow_route"]}
    print("\n── Exactitud (ruta correcta = esperada o aceptable) ──")
    for nombre, fn in sistemas.items():
        filas = et if nombre == "activo" else [r for r in et if canon(r["expected_route"]) in SHADOW_LABELS
                                                or any(canon(x) in SHADOW_LABELS for x in r.get("acceptable_routes", []))]
        k = sum(1 for r in filas if _ok(r, fn(r)))
        extra = "" if nombre == "activo" else f"  [solo filas dentro del dominio del shadow: {len(filas)}/{len(et)}]"
        print(f"  {nombre:7s}: {_fmt(k, len(filas))}{extra}")
        if filas:
            e = len(filas) - k
            print(f"           error: cota sup. 95% = {100 * cp_upper(e, len(filas)):.1f}%")
    fuera = [r for r in et if canon(r["active_route"]) not in SHADOW_LABELS]
    print(f"  Rutas activas fuera de las 7 del shadow: {len(fuera)} (el shadow no puede predecirlas)")

    ambos = [r for r in et if not _ok(r, r["active_route"]) and not _ok(r, r["shadow_route"])]
    print(f"  Ambos erran: {len(ambos)} (errores compartidos: no se ven mirando solo discrepancias)")

    print("\n── Estimación estratificada (estrato = ruta activa x acuerdo) ──")
    pob: Counter[tuple[str, bool]] = Counter()
    for r in todas:
        pob[(canon(r["active_route"]), canon(r["active_route"]) == canon(r["shadow_route"]))] += 1
    mues: dict[tuple[str, bool], list[dict[str, Any]]] = defaultdict(list)
    for r in et:
        mues[(canon(r["active_route"]), canon(r["active_route"]) == canon(r["shadow_route"]))].append(r)
    N = sum(pob.values())
    est = var = 0.0
    for h, Nh in pob.items():
        filas = mues.get(h, [])
        if not filas:
            continue
        p = sum(1 for r in filas if not _ok(r, r["active_route"])) / len(filas)
        est += Nh / N * p
        var += (Nh / N) ** 2 * p * (1 - p) / max(len(filas) - 1, 1)
    sin = [h for h in pob if h not in mues]
    print(f"  Error del ruteo ACTIVO estimado: {100 * est:.1f}% (cota sup. ~{100 * (est + 1.645 * math.sqrt(var)):.1f}%)")
    if sin:
        print(f"  ⚠️ Estratos sin etiquetas (sesgan la estimación): {sorted(sin)}")

    print("\n── Matriz de errores del ruteo activo (esperada → activa) ──")
    conf = Counter((canon(r["expected_route"]), canon(r["active_route"])) for r in et if not _ok(r, r["active_route"]))
    for (e, ac), n in conf.most_common(12):
        print(f"  {e:18s} → {ac:18s} {n}")

    print("\n── Modo primario: barrido de umbrales (solo filas con activo=general_chat y margen calculado) ──")
    base = [r for r in et if canon(r["active_route"]) == "general_chat" and r.get("shadow_margin") is not None]
    if len(base) < 20:
        print(f"  Hay {len(base)} filas con margen: corré `extract --recompute-shadow` y etiquetá más.")
    else:
        print("  margen  score   rescata  correctos  errores  cota_sup_95%  vs activo(errores)")
        err_act = sum(1 for r in base if not _ok(r, r["active_route"]))
        for mg in (0.05, 0.10, 0.15, 0.20, 0.30, 0.45):
            for sc in (None, 0.0):
                resc = [r for r in base if primary_route(r, mg, sc) != r["active_route"]]
                bien = sum(1 for r in resc if _ok(r, r["shadow_route"]))
                mal_total = sum(1 for r in base if not _ok(r, primary_route(r, mg, sc)))
                print(f"  {mg:5.2f}  {('>0' if sc == 0.0 else '—'):>5s}  {len(resc):7d}  {bien:9d}  {mal_total:7d}"
                      f"  {100 * cp_upper(mal_total, len(base)):9.1f}%   {err_act}")

    print("\n── Tamaño de muestra necesario (cota sup. 95% de la tasa real ≤ umbral) ──")
    print("  errores observados:      0     1     2     3     5")
    for tasa in (0.02, 0.05):
        print(f"  umbral {int(tasa * 100)}%:  " + "".join(f"{n_needed(e, tasa):6d}" for e in (0, 1, 2, 3, 5)))
    print(f"  Con n={len(et)} y {len(et) - sum(1 for r in et if _ok(r, r['active_route']))} errores activos: "
          f"cota sup. = {100 * cp_upper(len(et) - sum(1 for r in et if _ok(r, r['active_route'])), len(et)):.1f}%")
    seg = [r for r in et if canon(r["expected_route"]) == "system_control" or canon(r["active_route"]) == "system_control"]
    mal_seg = [r for r in seg if not _ok(r, r["active_route"])]
    print(f"\n── Seguridad/sistema: {len(seg)} filas, {len(mal_seg)} erróneas "
          f"(con n={len(seg)} la cota sup. de la tasa real es {100 * cp_upper(len(mal_seg), len(seg)):.0f}%: "
          "no se puede probar «0 errores» con muestreo; se prueba con tests adversariales).")
    for r in mal_seg:
        print(f"   ✗ {r['query'][:80]} → activo={r['active_route']} esperado={r['expected_route']}")
    return 0


# ───────────────────────── selftest ─────────────────────────
def cmd_selftest(_a: argparse.Namespace) -> int:
    assert n_needed(0, 0.02) == 149 and n_needed(0, 0.05) == 59, (n_needed(0, 0.02), n_needed(0, 0.05))
    assert abs(cp_upper(0, 25) - 0.1129) < 1e-3, cp_upper(0, 25)
    assert redact("mi mail es a.b@x.com y mi clave: abc123 ip 192.168.0.10") == \
        "mi mail es <EMAIL> y mi clave: <SECRETO> ip <IP>"
    assert _key("¿Cuánto está el dólar?") == _key("cuanto esta el dolar")
    with tempfile.TemporaryDirectory() as d:
        base = Path(d)
        log = base / "reg_error.txt"
        db = base / "m.db"
        con = sqlite3.connect(db)
        con.execute("CREATE TABLE messages (id INTEGER PRIMARY KEY, session_id TEXT, role TEXT, content TEXT, "
                    "timestamp TEXT, metadata TEXT, tokens INTEGER)")
        lineas = []
        casos = [("¿cuánto cuesta el iPhone 16 en Argentina?", "finance_query", "web_search"),
                 ("explicame qué es un decorador de python", "code_explanation", None),
                 ("hola, cómo andás? escribime a juan@correo.com", "general_chat", None)]
        for i, (q, act, sh) in enumerate(casos):
            t = datetime(2026, 11, 30, 10, i, 0)
            prev = _fold(q)[:50]
            lineas.append(f"[{t:%Y-%m-%d %H:%M:%S}.100] [INFO    ] [ROUTE                ] {act} | method=keywords | "
                          f"conf=0.60 | " + json.dumps({"query_preview": prev, "task_type": act}))
            if sh:
                lineas.append(f"[{t:%Y-%m-%d %H:%M:%S}.150] [INFO    ] [ROUTE_SHADOW         ] old={act} shadow={sh} | "
                              + json.dumps({"query_preview": prev}))
            con.execute("INSERT INTO messages (session_id, role, content, timestamp, metadata) VALUES (?,?,?,?,?)",
                        ("s1", "user", q, (t + timedelta(seconds=40)).isoformat(), json.dumps({"source": "web"})))
        con.commit()
        con.close()
        log.write_text("\n".join(lineas) + "\n", encoding="utf-8")
        out = base / "c.jsonl"
        ns = argparse.Namespace(log=[str(log)], db=str(db), out=str(out), since=None, recompute_shadow=False)
        assert cmd_extract(ns) == 0
        filas = load_rows(out)
        assert len(filas) == 3 and all(r["query_full"] for r in filas), filas
        assert filas[0]["shadow_route"] == "web_search" and filas[1]["shadow_inferred"] is True
        assert "<EMAIL>" in filas[2]["query"] and filas[0]["source"] == "web"
        assert cmd_extract(ns) == 0 and len(load_rows(out)) == 3     # idempotente
        filas[0].update(expected_route="web_search")
        filas[1].update(expected_route="general_chat", acceptable_routes=["code_explanation"])
        filas[2].update(expected_route="general_chat")
        _atomic_write(out, filas)
        assert cmd_report(argparse.Namespace(file=str(out))) == 0
    print("selftest OK")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description="Canary del router con datos reales etiquetados")
    sub = ap.add_subparsers(dest="cmd", required=True)
    e = sub.add_parser("extract")
    e.add_argument("--log", action="append", help="log a leer (repetible); por defecto reg_error*.txt")
    e.add_argument("--db", default=str(DEFAULT_DB))
    e.add_argument("--out", default=str(DEFAULT_FILE))
    e.add_argument("--since", help="solo desde esta fecha (YYYY-MM-DD)")
    e.add_argument("--recompute-shadow", action="store_true", help="recalcula shadow+margen+score sobre la consulta completa")
    rp = sub.add_parser("replay", help="reproduce consultas históricas de la DB")
    rp.add_argument("--db", default=str(DEFAULT_DB))
    rp.add_argument("--out", default=str(DEFAULT_FILE))
    rp.add_argument("--since", help="solo desde esta fecha (YYYY-MM-DD)")
    rp.add_argument("--limit", type=int, default=0, help="solo las últimas N consultas")
    lb = sub.add_parser("label")
    lb.add_argument("--file", default=str(DEFAULT_FILE))
    lb.add_argument("--sample", type=int, default=60)
    lb.add_argument("--seed", type=int, default=7)
    lb.add_argument("--only-discrepancies", action="store_true")
    r = sub.add_parser("report")
    r.add_argument("--file", default=str(DEFAULT_FILE))
    sub.add_parser("selftest")
    a = ap.parse_args()
    return {"extract": cmd_extract, "replay": cmd_replay, "label": cmd_label,
      "report": cmd_report, "selftest": cmd_selftest}[a.cmd](a)


if __name__ == "__main__":
    sys.exit(main())
