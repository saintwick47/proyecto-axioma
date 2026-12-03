from __future__ import annotations

# ════════════════════════════════════════════════════════════════# CONTENIDO FUSIONADO (ver ISSUE-057): este archivo absorbió otros por tema# ════════════════════════════════════════════════════════════════


class TestDolarDolarapi:
    def test_deteccion_query_dolar(self):
        from src.integrations.external_apis import _query_es_dolar
        assert _query_es_dolar("¿a cuánto está el dólar hoy?") is True
        assert _query_es_dolar("cotización del blue") is True
        assert _query_es_dolar("clima en Buenos Aires") is False
        assert _query_es_dolar("") is False

    def test_formato_dolarapi(self):
        from src.integrations.external_apis import _format_dolarapi
        data = [
            {"casa": "oficial", "compra": 900.5, "venta": 940.25,
             "fechaActualizacion": "2026-09-09T12:00:00.000Z"},
            {"casa": "blue", "compra": 1520.0, "venta": 1540.0,
             "fechaActualizacion": "2026-09-09T13:00:00.000Z"},
        ]
        out = _format_dolarapi(data)
        assert "oficial" in out and "blue" in out
        assert "compra" in out and "venta" in out
        assert "2026-09-09" in out

    def test_formato_datos_invalidos(self):
        from src.integrations.external_apis import _format_dolarapi
        assert _format_dolarapi([]) == ""
        assert _format_dolarapi(None) == ""
        assert _format_dolarapi([{"casa": "x"}]) == ""


class TestNewsTopic:
    def test_limpia_muletillas_sin_depender_de_acentos(self):
        from src.handlers.data_fetchers import _news_topic
        assert _news_topic("dame las ultimas  noticias de argentina hoy") == "argentina"
        assert _news_topic("dame las últimas noticias de argentina") == "argentina"

    def test_conserva_el_tema_real(self):
        from src.handlers.data_fetchers import _news_topic
        assert _news_topic("noticias de tecnología") == "tecnología"
        assert _news_topic("noticias sobre economía") == "economía"

    def test_vacio_si_no_queda_tema(self):
        from src.handlers.data_fetchers import _news_topic
        assert _news_topic("dame las últimas noticias") == ""
        assert _news_topic("") == ""

    def test_fetch_news_no_lanza_si_no_hay_articulos(self, monkeypatch):
        """Sin artículos debe DEGRADAR (dict), no lanzar ValueError."""
        import asyncio

        import httpx

        from config.settings import settings
        from src.handlers.data_fetchers import DataFetchers

        monkeypatch.setattr(settings, "news_api_key", "fake", raising=False)

        class _Resp:
            status_code = 200
            def raise_for_status(self): pass
            def json(self): return {"status": "ok", "totalResults": 0, "articles": []}

        class _Client:
            async def __aenter__(self): return self
            async def __aexit__(self, *a): return False
            async def get(self, *a, **k): return _Resp()

        monkeypatch.setattr(httpx, "AsyncClient", lambda *a, **k: _Client())
        r = asyncio.run(DataFetchers().fetch_news("dame las ultimas noticias de argentina"))
        assert isinstance(r, dict), "debe devolver dict, no lanzar"
        assert r.get("success") is False
        assert "No encontré noticias" in r.get("content", "")


# ── Fusionado desde test_axioma_14_serpapi_engines.py ──


def _norm(engine, payload):
    from src.integrations.external_apis import _normalize_engine_items
    return _normalize_engine_items(engine, payload, max_results=5)


class TestSerpapiNormalizacion:
    def test_google_images(self):
        out = _norm("google_images", {"images_results": [
            {"title": "Gato siamés", "original": "http://img/x.jpg",
             "source": "pixabay"},
        ]})
        assert out[0]["title"] == "Gato siamés"
        assert out[0]["url"] == "http://img/x.jpg"
        assert "pixabay" in out[0]["content"]

    def test_google(self):
        # ✅ v0.6.9v: motor 'google' (web general) — organic_results con
        # link+snippet. REGRESIÓN: antes faltaba esta rama en
        # _normalize_engine_items, y los resultados llegaban con url/content
        # VACÍOS → _extract_sources devolvía [] y el LLM decía
        # "no tengo información suficiente". Guarda: url y content no vacíos.
        out = _norm("google", {"organic_results": [
            {"title": "Noticias Tech", "link": "https://ejemplo.com/",
             "snippet": "Últimas noticias de tecnología"},
        ]})
        assert out[0]["title"] == "Noticias Tech"
        assert out[0]["url"] == "https://ejemplo.com/"
        assert "tecnología" in out[0]["content"]

    def test_youtube(self):
        out = _norm("youtube", {"video_results": [
            {"title": "Tutorial", "link": "http://yt/1",
             "snippet": "Aprende", "channel": {"name": "CanalX"}},
        ]})
        assert out[0]["title"] == "Tutorial"
        assert "CanalX" in out[0]["content"]
        assert "Aprende" in out[0]["content"]

    def test_google_maps(self):
        out = _norm("google_maps", {"local_results": [
            {"title": "Café X", "address": "Av. Siempre 123",
             "rating": 4.5, "reviews": 120, "phone": "+54 11 5555"},
        ]})
        assert out[0]["title"] == "Café X"
        assert "⭐ 4.5" in out[0]["content"]
        assert "Av. Siempre" in out[0]["content"]

    def test_google_shopping(self):
        out = _norm("google_shopping", {"shopping_results": [
            {"title": "Teclado", "link": "http://shop/1",
             "price": "$45.000", "source": "Tienda X"},
        ]})
        assert "45.000" in out[0]["content"]
        assert "Tienda X" in out[0]["content"]

    def test_google_scholar(self):
        out = _norm("google_scholar", {"organic_results": [
            {"title": "Paper", "link": "http://s/1",
             "snippet": "resumen", "publication": {"summary": "2020"},
             "cited_by": {"total": 42}},
        ]})
        assert "Citas: 42" in out[0]["content"]

    def test_google_patents(self):
        out = _norm("google_patents", {"organic_results": [
            {"title": "Patente", "link": "http://p/1",
             "patent_number": "US123", "assignee": "ACME",
             "publication_date": "2025-01-01"},
        ]})
        assert "US123" in out[0]["content"]
        assert "ACME" in out[0]["content"]

    def test_payload_vacio(self):
        assert _norm("google_images", {}) == []
        assert _norm("youtube", {"organic_results": []}) == []
        assert _norm("google_maps", None) == []


class TestSearcherWebSearchRegression:
    def test_google_normalize_tiene_url_y_content(self):
        """Los resultados del motor google (web general) deben traer url+snippet."""
        out = _norm("google", {"organic_results": [
            {"title": "Noticias Tech", "link": "https://ejemplo.com/",
             "snippet": "Últimas noticias"},
        ]})
        assert out[0]["url"] == "https://ejemplo.com/"
        assert out[0]["content"] == "Últimas noticias"

    def test_extract_sources_no_vacio(self):
        """Con url presente, el searcher debe extraer fuentes (no [])."""
        from src.agents.searcher import SearcherAgent
        a = SearcherAgent()
        sources = a._extract_sources([
            {"title": "T1", "url": "https://a.com/"},
            {"title": "T2", "url": "https://b.com/"},
            {"title": "T3", "url": ""},  # sin url → se descarta
        ])
        assert len(sources) == 2
        assert "https://a.com/" in sources[0]

    def test_extract_sources_filtra_sin_url(self):
        """Si todos los resultados llegan sin url (bug viejo), las fuentes = []."""
        from src.agents.searcher import SearcherAgent
        a = SearcherAgent()
        sources = a._extract_sources([
            {"title": "T1", "url": ""},
            {"title": "T2", "url": ""},
        ])
        assert sources == []


class TestScrubSecrets:
    """Las API keys nunca deben quedar en logs (URLs con api_key=...)."""

    def test_reemplaza_key_en_url(self, monkeypatch):
        from config.settings import settings
        from src.integrations.external_apis import _scrub_secrets
        monkeypatch.setattr(settings, "serpapi_api_key", "SECRETA-123")
        out = _scrub_secrets(
            "GET https://serpapi.com/search.json?engine=youtube"
            "&api_key=SECRETA-123&q=x falló: 400")
        assert "SECRETA-123" not in out
        assert "***" in out

    def test_texto_sin_key_intacto(self, monkeypatch):
        from config.settings import settings
        from src.integrations.external_apis import _scrub_secrets
        monkeypatch.setattr(settings, "serpapi_api_key", "SECRETA-123")
        assert _scrub_secrets("error normal sin claves") == \
            "error normal sin claves"


# ════════════════════════════════════════════════════════════════
# Combinar dólar + riesgo país (2026-11-08, medido con logs del usuario)
# ════════════════════════════════════════════════════════════════

def _parchear(monkeypatch, f):
    async def dolar(_query=""):
        return {"content": "DOLAR", "confidence": 0.9, "sources": []}

    async def riesgo(_query=""):
        return {"content": "RIESGO", "confidence": 0.9, "sources": []}

    monkeypatch.setattr(f, "_fetch_dolar_arg", dolar)
    monkeypatch.setattr(f, "_fetch_riesgo_pais", riesgo)


def test_fetch_finance_combina_dolar_y_riesgo(monkeypatch):
    import asyncio

    from src.handlers.data_fetchers import DataFetchers

    f = DataFetchers()
    _parchear(monkeypatch, f)
    r = asyncio.run(f.fetch_finance("dame la cotización del dólar y el riesgo país"))
    assert "DOLAR" in r["content"] and "RIESGO" in r["content"]


def test_fetch_finance_solo_riesgo_no_trae_dolar(monkeypatch):
    import asyncio

    from src.handlers.data_fetchers import DataFetchers

    f = DataFetchers()
    _parchear(monkeypatch, f)
    r = asyncio.run(f.fetch_finance("te pedí riesgo país y no me lo diste"))
    assert "RIESGO" in r["content"] and "DOLAR" not in r["content"]


# ════════════════════════════════════════════════════════════════
# Scraping opt-in para datos sin API (2026-11-08)
# ════════════════════════════════════════════════════════════════

def test_scraping_extrae_el_numero_y_cachea(tmp_path, monkeypatch):
    import src.handlers.scraping_fuentes as sf

    config = tmp_path / "fuentes.yaml"
    config.write_text(
        "fuentes:\n"
        "  - nombre: 'Ejemplo'\n"
        "    pais: brasil\n"
        "    url: 'http://ejemplo.test/brasil'\n"
        "    patron: '(?P<valor>[0-9]{2,5})\\s*puntos'\n",
        encoding="utf-8",
    )

    class _Respuesta:
        text = "<div>Riesgo país: 250 puntos</div>"

        def raise_for_status(self):
            return None

    llamadas = []

    def _get(*args, **kwargs):
        llamadas.append(1)
        return _Respuesta()

    monkeypatch.setattr(sf.httpx, "get", _get)
    sf.limpiar_cache()
    dato = sf.buscar("brasil", ruta=config)
    assert dato and dato["valor"] == "250"
    assert sf.buscar("brasil", ruta=config)["valor"] == "250"
    assert len(llamadas) == 1, "la segunda consulta debe salir de la caché"


def test_scraping_sin_match_devuelve_none(tmp_path, monkeypatch):
    import src.handlers.scraping_fuentes as sf

    config = tmp_path / "fuentes.yaml"
    config.write_text(
        "fuentes:\n"
        "  - nombre: 'Ejemplo'\n"
        "    pais: chile\n"
        "    url: 'http://ejemplo.test/chile'\n"
        "    patron: '(?P<valor>[0-9]{3})\\s*EMBI'\n",
        encoding="utf-8",
    )

    class _Respuesta:
        text = "<div>sin el dato</div>"

        def raise_for_status(self):
            return None

    monkeypatch.setattr(sf.httpx, "get", lambda *a, **k: _Respuesta())
    sf.limpiar_cache()
    assert sf.buscar("chile", ruta=config) is None


def test_la_fuente_configurada_matchea_un_html_real():
    """El patrón del YAML aplicado al texto real de Ámbito (sin red: HTML de muestra)."""
    import re

    from src.handlers.scraping_fuentes import cargar_fuentes

    fuentes = [f for f in cargar_fuentes()
               if f.pais == "argentina" and "Ámbito" in f.nombre]
    assert fuentes, "debe estar la fuente de Ámbito (texto de la nota)"
    html = ("<p>Mercados: los ADRs extendieron pérdidas, mientras el riesgo país "
            "volvió a saltar y rozó los 940 puntos</p>")
    m = re.search(fuentes[0].patron, html, re.S)
    assert m and m.group("valor") == "940"


def test_scraping_en_vivo_si_se_pide():
    """Sólo con red: `AXIOMA_SCRAPING_LIVE=1 pytest ...` (por defecto se saltea)."""
    import os

    import pytest

    from src.handlers.scraping_fuentes import buscar, limpiar_cache

    if not os.getenv("AXIOMA_SCRAPING_LIVE"):
        pytest.skip("prueba de red: usar AXIOMA_SCRAPING_LIVE=1")
    limpiar_cache()
    dato = buscar("argentina", timeout=10)
    assert dato and dato["valor"].isdigit()


def test_fuente_intradiaria_de_riesgo_pais_extrae_current_value():
    """2026-11-24: la API diaria puede venir atrasada; Infobae trae el valor del día."""
    from src.handlers.scraping_fuentes import _extraer, cargar_fuentes
    fuente = next(f for f in cargar_fuentes() if "Infobae" in f.nombre)
    assert fuente.pais == "argentina"
    html = '...,"currentValue":1108,"diff":7.4,...'
    assert _extraer(html, fuente.patron) == "1108"


def test_fetch_finance_reconoce_dolarblue_pegado(monkeypatch):
    import asyncio

    from src.handlers.data_fetchers import DataFetchers

    f = DataFetchers()

    async def dolar(_query=""):
        return {"content": "DOLAR", "confidence": 0.9, "sources": []}

    async def riesgo(_query=""):
        return {"content": "RIESGO", "confidence": 0.9, "sources": []}

    monkeypatch.setattr(f, "_fetch_dolar_arg", dolar)
    monkeypatch.setattr(f, "_fetch_riesgo_pais", riesgo)
    r = asyncio.run(f.fetch_finance("dame el dolarblue de hoy y el riesgo pais actualizado"))
    assert "DOLAR" in r["content"] and "RIESGO" in r["content"]
