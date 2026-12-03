# 🧠 AXIOMA — Sistema Multi-Agente de IA Local-First

> **Autor:** `saintwick` · **Repositorio:** [github.com/saintwick47/axioma](https://github.com/saintwick47/axioma)
> **Documentación actualizada:** 2026-11-25 (código fuente + suite completa + compuerta de calidad)
>
> **Para quien instala** (sin saber programar): [`MANUAL_USUARIO.md`](MANUAL_USUARIO.md) · **decisiones y

**AXIOMA** es un ecosistema de agentes de IA modulares y resilientes, orquestado localmente sobre **Ollama** (filosofía *Local-First*): enrutamiento inteligente de intenciones, memoria persistente multicapa, pipeline de voz/visión, ejecución segura de código (Sandbox + MCP) y gestión estricta de VRAM.

## 🆕 Novedades 0.7.10 (2026-12-03)

- **Automatizaciones nativas**: tareas de una vez o intervalo, persistidas, con aprobación,
  `max_runs`, historial, `task_type` forzado y allowlist real de tools/rutas.
- **CLI `/automations`**: crear, listar, pausar, aprobar y borrar sin editar JSON.
- **Estabilidad**: lock+merge para no perder historial; tareas vencidas se marcan `missed`.
- **Links oficiales**: la búsqueda usa el modelo de chat, prioriza fuentes oficiales y ancla la URL
  `.gob.ar` de la fuente; si no hay fuente oficial, no inventa el dominio.
- **Riesgo país**: valor **intradiario** cuando la API diaria viene atrasada (1.108 al 24/11), con
  fuente y cierre anterior.
- **Código**: el detector de complejidad ya no confunde “devuelve” con el framework “vue”; un contrato
  con `CÓDIGO:`/`TESTS:` no se desvía a modo autónomo.
- **Tests de código**: si el pedido trae `CÓDIGO:`/`TESTS:` se evita el modo chunked y, cuando
  hacen falta, los tests se generan en una **segunda etapa** para que `CodeValidator` los ejecute.
- **UI**: engranaje del header con icono Material blanco, visible sobre el fondo azul.
- **Caché versionada**: `CACHE_SCHEMA_VERSION` invalida L1/L2 y la respuesta cuando cambia el ruteo.
  Corrige que una consulta repetida devolviera la respuesta vieja (p. ej. “VGB Córdoba” como Córdoba).
- **Ruteo por entidad**: “VGB Córdoba” prioriza Villa General Belgrano; riesgo país no-Argentina y
  noticias con tema van a `web_search`; noticias genéricas siguen por la API de noticias.
- **Código E2E**: corrida real **192,5 s**, tests reparados y capas structural/static/dynamic OK.
- **Cobertura**: gold **150 casos** + holdout **20**; suite **28 archivos / 1294 tests**.

---

> ✅ **Sobre la versión:** hay **una sola fuente**: `src/__init__.py` declara `__version__ = "0.7.10"` (último tag `v0.7.10`). La leen `/v1/health`, `/v1/status`, `FastAPI(version=...)` y el banner de `main.py`; no se repite en otro archivo.

| Estado | Git | Licencia | Arquitectura | LLM Core | Commits |
| :---: | :---: | :---: | :---: | :---: | :---: |
| 🟢 En desarrollo activo | `main` · último tag `v0.7.10` | MIT | Linux · **Windows** (Docker Desktop) · macOS · Python 3.14 (contenedor y desarrollo) | Ollama (local) | — |

> **Docker:** probado con **Engine 29.10.1** y **Compose 5.8.0** (2026-11-26). Actualizado el 26/11/2026
> con los parches de seguridad de Engine 29.10.1; Compose 5.8.0 es la última.

> **Ollama:** probado con **0.40.16** (y 0.30.0); se instala aparte, no se versiona con el
> código. Mediciones y decisiones de rendimiento: [`RENDIMIENTO_MEDICIONES.md`](RENDIMIENTO_MEDICIONES.md).

---

## 📚 Documentación (fuentes fiables)

La documentación de detalle se **genera localmente** y no se publica en el repositorio (`docs/` está
fuera de la copia pública). Los comandos para generarla son:

  verificadas).
  completo; FlowMapper activo por defecto e **IA opt-in** con `--ollama`; `--validate` mide la
  cobertura real contra el AST y falla con exit 1 si baja del umbral).
- `docs/AGENT_GUIDE.md` es una guía de trabajo interna que **no se distribuye**; las reglas que cita
  este README (por ejemplo R13: ≤1000 líneas por archivo de tests) están explicadas acá mismo.

---

## 🏗️ Resumen de arquitectura (verificado)

```
Usuario (GUI NiceGUI / CLI / API / voz)
        ▼
Dispatcher ──────────────────────────── src/core/dispatcher.py (+ 4 mixins)
  ├─ IntentClassifier + caché L1/L2/L3  src/router/
  ├─ SmartRouter (facade)               src/router/smart_router.py
  ├─ Handlers por tarea                 src/core/dispatcher_handlers.py
  │    └─ CoderAgent · Searcher · Researcher · Analyst · Validator ·
  │       System · Vision · JarvisEngine · InterpreterLoop · DataHandler
  ├─ MemoryGateway (4 capas)            src/memory/gateway.py
  ├─ OllamaClient (circuit breaker)     src/llm/client.py
  └─ ModelSwap (VRAM arbitrator)        src/core/model_swap.py
```

### Componentes clave

- **Dispatcher** (`src/core/`): orquestador central, compuesto por 4 mixins (`dispatcher_handlers`, `dispatcher_operations`, `dispatcher_process`, `dispatcher_distributed`). Clasifica intención, consulta caché multicapa, enruta al agente adecuado, valida y retroalimenta.
- **Agentes** (`src/agents/`): `CoderAgent` genera código con contrato verificable (`CodeContract` + `CodeValidator` en 3 capas) y ciclo de reparación ante fallos; `SearcherAgent` (Tavily→Serper→DDG) y `ResearcherAgent` (clima/hora/noticias/finanzas); `AnalystAgent` (documentos/datos); `ValidatorAgent` (CoT forzado + auditoría CWE Top-25); `VisionAgent` (VLM); `SystemAgent` (control del SO); subpaquete `loop/` con el ciclo observe-think-act-reflect.
- **Enrutamiento** (`src/router/`): `IntentClassifier` + `SmartRouter` + caché L1 (RAM LRU) / L2 (SQLite) / L3 (semántica LanceDB).
- **Memoria** (`src/memory/`): `MemoryGateway` unifica ShortTerm (RAM), LongTerm (SQLite `data/axioma.db`), Semantic (LanceDB, embeddings `codefuse-ai/F2LLM-v2-330M`, 896 dims`) y KnowledgeGraph (SQLite).
- **Multimodal** (`src/multimodal/`): voz full-duplex (wake word → VAD → STT `faster-whisper` → TTS `edge-tts`/`piper`) y visión (captura de pantalla multi-backend + cámara). **PortAudio es opcional**: sin la librería del sistema los módulos **se importan igual** (quedan sin dispositivo de audio) y los tests de voz se saltean; antes reventaban con `OSError: PortAudio library not found`.
- **Ejecución segura** (`src/tools_mcp/`): `Sandbox` (límites Unix, blacklist, redacción de secretos), `PermissionGateway`, `PromotionGate` (veredictos para operaciones destructivas) y protocolo **MCP** (JSON-RPC 2.0).
- **Seguridad por modos**: `RuntimeMode` (standard/minimal/safe_mode/code_mode) filtra el toolset por sesión en `ToolExecutor` y `ToolRegistry.list_for_mode()`; sandbox **fail-closed** (`SandboxUnavailableError` si STRICT no puede confinar); `PermissionMode.DENY` con reglas "NUNCA tocar" para `.git/**`, `.env*`, `config/**` y `data/**`; `src/**` siempre pide confirmación.
- **Trazabilidad**: `SessionEventLog` (bitácora de sesión con replay/`derive_messages`/`fork`) y `FileAuditTrail` (operaciones de archivo con checksum SHA256), integrados en `MemoryGateway.add_message()` y `PromotionGate`.
- **Eventos**: `EventBus` + `SecurityListener` publican y observan denegaciones de tools, circuit-open, operaciones de archivo y fail-closed del sandbox — sin acoplar productores a consumidores.
- **Coordinación multi-modelo sin OOM**: `AgentCoordinator` + `TaskBoard` + `MemoryGuard` orquestan agentes multi-modelo: el guard rechaza cargas que sobrecargarían la RAM (`refused_oom`), el coordinador **drena** al modelo cargado antes de swappear y usa **checkpoint/resume** para dependencias cruzadas (sin perder el hilo). `allow_parallel_models` habilita el futuro paralelo solo si `can_coexist()` confirma memoria.

---

## 🤖 Modelos (fuente única: `config/model_catalog.yaml`)

Esta es la lista **real**: los mismos modelos que usa `config/settings.py`, los que el preflight
comprueba y los que ocupan disco. Los tamaños son **medidos** (`ollama list` + el archivo del modelo de
voz), no estimados; la prueba de coherencia del catálogo falla si un rol apunta a un modelo que no está
declarado.

| Rol | Modelo | Disco | RAM en uso | ¿Obligatorio? | Para qué |
|---|---|---|---|---|---|
| Chat + razonamiento + **visión** | `qwen3.5:9b` | 6,60 GB | 7,50 GB | **sí** | conversar, razonar y **leer imágenes**: multimodal nativo, un solo modelo para los tres roles |
| Código | `qwen2.5-coder:7b` | 4,68 GB | 5,80 GB | **sí** | generar, revisar y corregir código |
| Respaldo de código | `huihui_ai/qwen2.5-coder-abliterate:7b` | 4,68 GB | 5,80 GB | no | cuando el de código se **niega** en prosa ante pedidos legítimos de laboratorio (en código común rinde menos: por eso es respaldo) |
| Voz (TTS) | `piper:es_AR-daniela-high` | 0,11 GB | 0,10 GB | no | hablar sin internet (`data/piper/es_AR-daniela-high.onnx`); si falta, cae a `edge-tts` |
| Embeddings | `codefuse-ai/F2LLM-v2-330M` (sentence-transformers) | 0,64 GB | ~1,0 GB | sí | memoria semántica (LanceDB), **896 dims**; no es de Ollama, se baja sola la primera vez |

**Vos elegís los modelos.** Sólo el de **embeddings** se instala solo (es obligatorio para la
memoria). El de **chat**, el de **código** y el de **visión** se eligen en **🧠 Modelos**, donde ves
para qué sirve cada uno, cuánto ocupa y cuánta RAM pide; ahí mismo podés cambiar el modelo de un rol
o **eliminar** el que no te convenció y bajar otro. El catálogo tiene alternativas (por ejemplo
`llama3.1:8b`, `mistral:7b`, `llama3.2:1b` para equipos justos, `qwen2.5-coder:3b` para código). Si
el modelo configurado para un rol falta, la pantalla de configuración lo dice **con nombre y
consecuencia** ("falta X porque…") y te lleva a elegir otro.

**Total medido en disco**: ~16,7 GB con todo (los dos obligatorios son ~11,3 GB); el contenedor suma 5,58 GB.
Desde v0.7.6 **no hay un modelo aparte de visión**: `qwen3.5:9b` es multimodal nativo, así que chat y visión
comparten el mismo modelo (antes eran `qwen3:8b` + `qwen3-vl:4b`, 1,9 GB más en disco).
Con eso se entiende el «~15 GB libres» del manual: alcanza para la aplicación + los obligatorios.

**¿Entra en tu PC?** No hace falta calcularlo a mano: `python -m src.core.preflight` dice qué falta y por
qué, y la pantalla **🧩 Configurar AXIOMA** tiene la comprobación **«¿Este modelo va a andar en mi PC?»**,
que también evalúa un modelo **que no esté en el catálogo**.

**Elegir e instalar desde la web**: dentro de **🧩 Configurar AXIOMA** (donde están las claves) hay un
botón **🧠 Modelos** con el catálogo completo: para qué sirve cada uno, cuánto ocupa, cuánta RAM necesita,
si ya está ✅ o falta ⬇️, y un botón **Instalar** con **barra de progreso**. Además de los obligatorios,
el catálogo ofrece variantes para equipos con poca memoria (`qwen2.5-coder:3b`, `llama3.2:3b`,
`gemma3:4b`) y razonamiento (`deepseek-r1:7b`).

`llm_judge_model` y `llm_fallback_2` están desactivados; el juez externo fue eliminado — la validación de respuestas la hace el `ValidatorAgent` local (single-pass).

**Comandos del chat:**
- `/plan <consulta compleja>` — pipeline multi-paso opt-in: rol principal (coder/researcher) + validador final, cap `settings.plan_max_steps=2`. Auto-opcional con `plan_pipeline_enabled=true` (default OFF). Detalle en la sección «Comandos» de este README.
- 🖼️ **Adjuntar imágenes al chat**: PNG/JPG/WebP/GIF/BMP → `qwen3.5:9b` (el mismo modelo del chat, multimodal nativo); OCR híbrido con **Tesseract local** al pedir leer/transcribir texto y **preprocesado adaptativo** (autocontraste/upscale). Ver *🖼️ Imágenes en el chat* más abajo.
- 📎 **Fuentes/citas**: respuestas grounded (fs_search/folder-analysis) muestran el bloque *📎 Fuentes* en la Web y la lista en el CLI.
- 🧮 **Calculadora**: tool MCP determinística y segura (AST, sin `eval()`) en el agent loop.
- Consultas de archivos grounded (sin LLM, <1 s): *"usá fs_search para buscar qué archivos de X hablan de Y"* / *"qué archivos mencionan Z"* / *"usá fs_list para listar la carpeta X"* → grep local con `sources`; validador con extracción tolerante a markdown y streaming de tokens opt-in vía `stream_chat_tokens`.

---

## 🕷️ Datos sin API (scraping opt-in)

Para datos que las APIs gratuitas no dan (p. ej. **riesgo país de países distintos de Argentina**),
AXIOMA puede leer una página pública y extraer el número: `config/fuentes_scraping.yaml` +
`src/handlers/scraping_fuentes.py`. Usa `httpx`/`lxml`/`PyYAML`, **sin dependencias nuevas**, con
timeout 5 s y caché 15 min. Se verifica con `tools/verificar_scraping.py` y el detalle está en
[`FUENTES_SCRAPING.md`](FUENTES_SCRAPING.md). Si la fuente falla, el chat **avisa** en vez
de inventar.

## 🖼️ Imágenes en el chat (v0.6.9p — canal de visión)

Adjuntás una imagen con 📎, escribís tu pregunta (o nada → la describe) y responde el VLM local. Canal en `src/interfaces/web/`:

1. **Detección**: extensiones de imagen se guardan en base64 (nunca se mezclan como texto).
2. **OCR híbrido** (`vision_ocr.py`): si la instrucción pide leer/transcribir (`copiá/transcribí/texto/dice…`) y Tesseract local (dependencia de sistema `tesseract-ocr-spa`) da confianza ≥ `vision_ocr_min_conf` → texto **exacto en ~0 s**; si no, cae al VLM.
3. **Preprocesado** (`vision_preprocess.py`): análisis CV (desviación estándar de grises) → contraste bajo = autocontraste; imagen <400 px = upscale 2×; la original queda como fallback del reintento.
4. **VLM** (`vision_agent.describe_generic_image`): prompt **neutro** (sin el sesgo de screenshot del VisionAgent de Jarvis), tope `vision_num_predict` (evita generaciones colgadas) y **unload de RAM** tras usar (best-effort).

**Medido en vivo (`qwen3.5:9b`, CPU):** transcribe texto, distingue formas geométricas y **colores**, cuenta objetos y no alucina con ruido aleatorio; OCR de texto grande/limpio exacto. **Ventaja del modelo unificado:** la imagen usa el **mismo** modelo que el chat, así que **no desaloja** otro de RAM (con `qwen3-vl:4b` había que descargar el de chat y recargarlo). **Límites:** texto muy chico o embebido → inestable en el VLM (mitigado por Tesseract); fotos reales complejas/rostros → acotados por el hardware.

```bash
python tools/vision_battery.py                      # batería diagnóstica 13 casos → logs/vision_battery_*.md
python tools/vision_battery.py --quick              # subconjunto rápido
AXIOMA_VISION_E2E=1 venv_axioma/bin/python -m pytest tests/test_axioma_11_vision_imagenes.py -q   # 47 tests (integración real)
```

Settings: `vision_num_predict` (512) · `vision_preprocess_enabled` · `vision_ocr_enabled` · `vision_ocr_min_conf` (60) · `llm_vision_model`.

---

## 🖥️ Bridge del host (apps del escritorio desde Docker)

Si usás el chat web dentro del contenedor y querés abrir Lutris, Steam, VSCode, el explorador,
juegos o el navegador del equipo, el contenedor necesita un puente al host. El aislamiento de
Docker no permite lanzar programas del escritorio desde adentro.

En el **host** (con tu usuario y `DISPLAY`), una vez por sesión:

```bash
python main.py --host-bridge
# deja el proceso corriendo; el host crea /tmp/axioma-host-<tu uid>/bridge.sock
```

Después, en el proyecto:

```bash
docker compose up -d --build
```

El contenedor lo ve como `/tmp/axioma-host/bridge.sock`; el chat delega las órdenes de sistema al host.
El bridge acepta operaciones de escritorio y `list_files` de solo lectura, confinado a home/proyecto/
`/tmp` y sin ocultos; escritura/borrado/movimiento quedan locales, y no hay shell arbitrario.

### Órdenes de sistema y Rafael

El mismo `SystemAgent` atiende al chat web, a la CLI y a Rafael:

| Orden | Resultado |
|---|---|
| `Abrí Lutris.` / `Abrí VSCode.` / `Abrí Steam.` | Lanza el ejecutable instalado (si ya está abierto, lo informa) |
| `Abrí 7 Days to Die.` | Resuelve el `.desktop`, inicia Steam/Lutris/Wine si hace falta y lanza el juego |
| `Abrí la carpeta Descargas.` | Abre el gestor de archivos en la ruta |
| `Tomá una captura de pantalla.` | Guarda una captura (no la describe) |
| `Creá una carpeta en ~/Escritorio/Pruebas.` | Crea la ruta completa, con espacios |
| `Abrí una pestaña del navegador y buscá clima en Córdoba.` | Abre el navegador con la búsqueda |
| `Ejecutá ollama.` | Inicia `ollama serve` (allowlist `ollama`/`dsh`/`harness`) |

Rafael clasifica estas órdenes como `system_control` (no como `autonomous_task`) tanto en voz como
en el chat del widget; el servicio `voz` monta el mismo socket del bridge.

## Router semántico F2LLM (opt-in)

- **F2LLM-v2-330M** como encoder + cabeza **LinearSVC** liviana; no se agrega un cuarto modelo.
- `ROUTER_SHADOW_MODE=false` por defecto: registra la ruta alternativa sin cambiar la decisión.
- `ROUTER_SEMANTIC_PRIMARY_ENABLED=false` por defecto: sólo rescata `general_chat`/
  `content_creation` con margen ≥0.15; no pisa rutas duras.
- Artefacto local `data/router_shadow.json` (no versionado). Entrenamiento actual: **333 casos,
  7 etiquetas**.
- Holdout v4: shadow **40/40**, primario **39/40**, ruteo activo **32/40**.
- En 120 consultas reales hubo **40 discrepancias**: el primario aún no reemplaza al ruteo actual.
- Las keywords siguen como red de seguridad; no se retiran hasta completar canary.

```bash
python tools/regression_eval.py --train-shadow \
  --dataset tests/gold_ruteo.yaml \
  --dataset tests/gold_ruteo_train_v2.yaml \
  --dataset tests/gold_ruteo_train_v3.yaml
```

## 🚀 Comandos

```bash
# Entry point
python main.py --check                # verificación de dependencias/hardware
python main.py --chat "consulta"      # chat por CLI (--chat sin args = interactivo)
python main.py --web                  # servidor web NiceGUI + API en http://127.0.0.1:8000 (sólo loopback)
python main.py --backup               # backup ESTRUCTURAL: sólo el JSON en data/backups/
python main.py --backup --full        # + .tar.gz con data/memory (LanceDB) y data/knowledge
# --full: retención MÁXIMO 3 backups (rota el par {json, tar} junto), aviso si AXIOMA
# parece estar corriendo (el tar podría ser inconsistente) y escritura atómica del tar
# (temporal + rename: si falla no queda un .tar.gz a medias). También vale `python -m src.interfaces.cli.main --backup --full`.
python main.py --rotar-token          # código de acceso nuevo para la API web (data/.web_token)

# Tests
pytest tests/ -v
python tools/log_health_report.py           # health report desde logs (E2; v2 detector: clasificación de errores, anomalías/verdicto, reintentos, reparaciones, delta vs previo)

# Seguridad / auditoría
python axioma_auditor.py                        # auditoría completa (38 detectores → logs/)
python axioma_auditor.py --full --run-tests     # + pytest + SCORE AXIOMA /100
python axioma_auditor.py --format json -o logs/audit_summary.json   # resumen máquina (lo lee el gate)
venv_axioma/bin/python tools/run_all_tests.py --timeout 150   # suite por archivo + reporte con run_id
venv_axioma/bin/python tools/quality_gate.py           # 15 condiciones de calidad (CI/local, incluye ratchet de deuda)
python axioma_auditor.py --detectors security_harness   # solo protecciones FASE 1-3
python axioma_auditor.py --detectors plan_v2_protections # solo protecciones PLAN v2.0
python axioma_auditor.py --write-baseline        # congela la deuda en audit_baseline.json
python axioma_auditor.py --ratchet               # exit 2 si empeora vs el baseline
python axioma_auditor.py --fail-on HIGH          # exit 2 con HIGH/CRITICAL (CI/shell)
python axioma_auditor.py --include-tools-tests   # audita también tools/ y tests/ (opt-in)
# axioma_inspector.py fue FUSIONADO en el auditor (v8.3): singletons, asyncio
# module-level, imports circulares, duplicados, integración, tests y SCORE.
# v0.7.5: axioma_auditor.py es SHIM — la lógica vive en tools/auditor/
# (6 módulos aud_*; `aud_detectors_infra.py` es el mayor, ~1136 líneas; tipos
# AudVerdict/AudSeverity/AudFinding sin colisión).
# ⚠️ SCORE 100 ≠ calidad: sólo resta CRITICAL/HIGH. MEDIUM/LOW se reportan en
# summary.debt (índice por detector) y el gate bloquea si empeoran vs el baseline.

# Evals (requiere Ollama con qwen2.5-coder:7b)
python tools/run_evals.py                       # ejecuta tests/dataset_evals.yaml con LLMJudge
```

**Primer arranque del CLI**: la primera vez que se ejecuta `python main.py …` aparece una sola vez un
aviso en lenguaje llano con las tres formas de usar AXIOMA (sólo esta computadora —recomendada—, otros
equipos de la casa/oficina, o desde internet). La elección por defecto es la 1 y, si no hay terminal
(CI, doble clic sin consola), se muestra el aviso y se sigue con la 1 sin bloquearse. El marcador queda en
`data/.primer_arranque`; para volver a verlo, borralo. Los **instaladores** (`instalar_axioma.sh`,
`instalar_axioma.ps1` y el `.exe`) hacen la misma pregunta y guardan `AXIOMA_WEB_HOST` en el `.env`.

## 🛡️ Seguridad y modos de ejecución (implementado)

> ✅ **Finalizado y verificado** — protecciones de seguridad (plan_harness FASE 1-4) e
> integridad de contenido + anti-injection (PLAN v2.0, Fases 2-6): implementadas, con
> **0 hallazgos** en los detectores `security_harness` y `plan_v2_protections` del
> auditor, y cubiertas por `tests/test_axioma_07_seguridad_modos.py` (23 tests) y
> `tests/test_axioma_10_plan_v2.py` (18 tests por Fase). Los documentos de plan
> originales no están en el repo; la verificación automática del auditor es la canónica.

### RuntimeMode — acota el toolset por sesión

| Modo | Descripción | Escribe archivos | Nivel de permiso máximo |
|---|---|---|---|
| `standard` (default) | Toolset completo | ✅ | PRIVILEGED |
| `minimal` | Solo sandbox_exec + fs_read | ❌ | EXECUTE |
| `safe_mode` | Solo lectura | ❌ | READ_ONLY |
| `code_mode` | Generación de código orquesta tools | ✅ | PRIVILEGED |

- CLI: `/mode [standard|minimal|safe_mode|code_mode]` persiste en `settings.runtime_mode` y se propaga a TODAS las tools de los agentes (verificado end-to-end: `safe_mode` bloquea `fs_write` desde un agente).
- **Sandbox fail-closed**: si STRICT no puede aplicar límites de recursos → `SandboxUnavailableError` — nunca degrada a ejecución sin límites.

### Reglas DENY en `config/permissions.json`

| Regla | Efecto |
|---|---|
| `.git/**` deny | NUNCA tocar el repositorio (ni lectura) |
| `.env*` deny | NUNCA tocar secretos |
| `config/**` deny + `fs_read,fs_list` | Config: solo lectura desde chat |
| `data/**` deny + `fs_read,fs_list` | Datos: solo lectura desde chat |
| `src/**` default | Código fuente: SIEMPRE pide confirmación |

### Token de escritura, bind y workspaces

- **Bind por defecto**: `start_server()` escucha en **`127.0.0.1`** (antes `0.0.0.0`). Para exponerlo a la red hay que pedirlo explícitamente con `host='0.0.0.0'` (o `AXIOMA_WEB_HOST=0.0.0.0` en el contenedor).
- **Código de acceso automático**: protege las rutas que escriben el `.env` (`POST /api/v1/preflight/claves` y `POST /api/v1/preflight/modelos`). **No hay que generarlo a mano**: el orden de resolución es `AXIOMA_WEB_TOKEN` (entorno o `.env`, opción avanzada para fijarlo) → `data/.web_token` → si no existe, se genera con `secrets.token_urlsafe(32)` y se guarda con permisos **0600** (`config/acceso_web.py`). Se envía en el header **`X-AXIOMA-Token`** y se compara con `hmac.compare_digest`; el valor nunca se registra en los logs.
  - **Sólo esta computadora**: no hace falta código; las rutas de escritura se permiten en loopback (la UI llama en proceso y sigue funcionando igual).
  - **Expuesto a la red**: al arrancar, AXIOMA genera el código solo y lo muestra en la consola y en un **banner permanente de la UI** (con el botón «volver a sólo esta computadora»). Ausente o inválido → **401**. Si el archivo no se pudo guardar, el arranque lo avisa y esas rutas responden **403**.
  - **Rotación**: `python main.py --rotar-token` genera uno nuevo (los procesos abiertos lo toman sin reiniciar). También `python main.py --check` avisa si está expuesto y todavía no hay código.
- **`session_id` validado**: en los workspaces sólo se acepta `[A-Za-z0-9_-]{1,64}`. Se rechaza con `ValueError` (400 en HTTP) cualquier ruta absoluta, `..` o separador, y el `cleanup` no puede salir del directorio base.

```bash
# El código se genera solo en data/.web_token; también podés fijarlo con AXIOMA_WEB_TOKEN
export AXIOMA_WEB_TOKEN="$(cat data/.web_token)"   # o el que muestra el banner de la UI
curl -X POST http://127.0.0.1:8080/api/v1/preflight/claves \
  -H "X-AXIOMA-Token: $AXIOMA_WEB_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"TAVILY_API_KEY": "tvly-tu-clave"}'
```

### Trazabilidad, eventos y coordinación multi-modelo

- **Auditoría**: `SessionEventLog` (bitácora de sesión con fork/replay) + `FileAuditTrail` (checksum SHA256), integrados en `MemoryGateway.add_message()` y `PromotionGate`.
- **Eventos**: `EventBus` + `SecurityListener` registran denegaciones de tools, circuit-open, operaciones de archivo y fail-closed (los listeners nunca rompen al publicador).
- **Sin OOM**: `MemoryGuard` (rechaza si la RAM post-swap supera `memory_ram_hard_ratio` 0.95) + `AgentCoordinator` (drenado + checkpoint/resume entre modelos) + `TaskBoard` (estado `refused_oom`). `settings.allow_parallel_models` (default `False`).
- CLI: `/session events [id] | fork <id> | invariant [id]`, `/audit [session_id]`, `/mode [modo]`, `/guard [memory|coordinator]`.

```bash
# Git / commit con seguridad

# Verificación / diagnóstico
```

---

## 🖥️ Interfaz web (qué ve el usuario)

| Botón / zona | Qué hace |
|---|---|
| **🔍 ¿Por qué esta respuesta?** (bajo cada respuesta) | Panel de transparencia: modelo, tarea, agente que atendió, **confianza calibrada**, estado de validación (`aprobada`/`fallida`/`omitida`/`no aplica`), fuentes y tiempo. Dentro, la **calificación 1-5 + comentario + etiquetas**, que sí llega al ciclo de aprendizaje (`FeedbackLoop.record_explicit`) |
| **🟢/🟡/🔴 badge de salud** (header) | Estado del sistema en vivo: degradaciones de contrato en rutas críticas, tasa de error de la API, feedback negativo. Refresco manual (sin polling) |
| **🗂️ Sesiones** | Listar, buscar, **exportar** (MD/HTML/JSON) y borrar sesiones. No permite borrar la sesión en uso |
| **📄 Exportar** | Investigación (respuestas con citas) **y** conversación completa (incluye el código generado) en MD/HTML/JSON |
| **🖥️ Mi Hard** | Hardware detectado + qué modelos entran (`hardware_fit`) y ranking de instalados |
| **🏥 Estado** | Servicios y APIs (con el motivo real: `Sin key (.env)` vs `No responde`) |
| **🔐 Banner de acceso** (sólo si está expuesto) | Aviso permanente de que AXIOMA está abierto a la red, con el **código de acceso** y el botón **«volver a sólo esta computadora»** (pasos exactos para el `.env`). En modo local no aparece |
| **📁 Archivos / 📎 Imagen** | Explorar, leer y adjuntar archivos; imágenes por canal de visión |

### Endpoints nuevos (además de los históricos)
```
GET /api/v1/metrics/degradation   → degradaciones de contrato vs esperadas (con alertas)
GET /api/v1/feedback/stats        → feedback agregado + señal ROUTED
GET /api/v1/stats                 → requests/latencia/uptime reales + storage + degradación
GET /api/v1/hwfit/{hardware,rank,check,compatible}
```
> ⚠️ La API se monta bajo `/api` y el router ya trae `/api/v1`: la URL real es
> **`/api/v1/...`**.

---

## 🛠️ Stack tecnológico (fuente: `requirements.txt`; la imagen instala `requirements-ci.txt`)

> `requirements.txt` es el del **venv de desarrollo** (compartido con otro proyecto) y todavía declara
> paquetes que la imagen **no** instala: `opentelemetry-*`, `grpcio`, `googleapis-common-protos`,
> `playwright`, `customtkinter`, etc. La imagen usa `requirements-ci.txt`, que documenta cada exclusión.

- **Web/UI:** FastAPI, Uvicorn, NiceGUI, Starlette
- **IA/LLM:** Ollama (HTTP), transformers, sentence-transformers, vLLM (cliente alternativo)
- **Voz:** faster-whisper, silero-vad, webrtcvad, edge-tts, piper-tts, sounddevice
- **Memoria vectorial:** lancedb, pyarrow, numpy, pandas
- **ML:** scikit-learn, scipy, networkx, sympy
- **Observabilidad:** logging propio (`tools/detailed_logger.py` → `logs/`, `tools/log_health_report.py`), rich
- **Configuración:** pydantic, pydantic-settings
- **Automatización web:** playwright (desarrollo; no va en la imagen)
- **Otros:** httpx, pytest, coverage, PyYAML, tenacity

---

## 📊 Métricas reales (medición propia, 2026-08-24)

Excluye `venv/`, `.git/`, `cache/`, `data/` (backups/salidas) y `logs/`, más las carpetas de
otros proyectos que puedan estar adentro del árbol de trabajo y no tengan nada que ver con AXIOMA:

| Métrica | Valor |
|---|---|
| Archivos de código documentados | **270** |
| LOC Python | **≈ 117.400** |
| Clases (incl. anidadas) | **≈ 678** |
| Funciones (incl. métodos) | **≈ 4.471** |
| Archivos de test | **28** `test_axioma_*.py` + tests de contrato en `tests/` (suite de **1294 tests**) |

> **2026-11-25:** suite en verde con **28 archivos / 1294 tests**,
SCORE AXIOMA **100/100**, MEDIUM 0) y **gate de calidad** en CI. Los archivos de
test se **fusionan por tema** (no se multiplican) y ninguno supera las 1000 líneas
(regla R13 del proyecto: ≤1000 líneas por archivo de tests). Se sumaron el canal de imágenes (visión +
OCR híbrido, `tests/test_axioma_11_vision_imagenes.py`), calculadora y
fuentes/citas (hoy dentro de `test_axioma_10_plan_v2.py`), el health report v2 y
las pruebas de seguridad web y audio opcional — regenerar estructura con

---

## 📁 Estructura de directorios

```
axioma/
├── main.py                  # Entry point CLI + servidor web
├── Rafael.py                # Daemon autónomo (systemd)
├── src/                     # Paquete principal (223 archivos .py)
│   ├── core/                # Dispatcher, colas, VRAM, feedback, jarvis
│   ├── agents/              # Agentes especializados (+ loop/)
│   ├── router/              # Clasificador + SmartRouter + caché L1/L2/L3
│   ├── llm/                 # OllamaClient, ModelRouter, vLLM
│   ├── memory/              # Gateway de 4 capas + embeddings + KG
│   ├── multimodal/          # Voz (STT/TTS/VAD/wake) + visión
│   ├── interfaces/          # Web (FastAPI+NiceGUI), componentes, CLI
│   ├── tools_mcp/           # Sandbox, permisos, herramientas, MCP
│   ├── prompts/             # Gestión de prompts + plantillas YAML
│   ├── domain/              # Tipos, entidades, excepciones, contratos
│   ├── handlers/            # Datos deterministas sin LLM
│   ├── integrations/        # APIs externas
│   ├── monitoring/          # Alertas
│   ├── learning/            # Trazas de ejecución
│   └── utils/               # Utilidades
├── config/                  # settings.py, models.yaml, paths.py, ...
├── data/                    # BD SQLite, memoria vectorial, backups, salidas
├── tests/                   # Suite pytest (24 test_axioma_*.py: axioma integral + diagnósticos)
├── logs/                    # Logs del sistema
└── docs/                    # Documentación generada localmente (no se publica)
```

en `docs/STRUCTURE_REPORT.md` (ese archivo no se publica).

- Canary del router: `python tools/canary_ruteo.py replay --db data/memory/axioma.db`; las filas
  quedan en `data/canary/` (local, 0600) y requieren etiquetado humano.
