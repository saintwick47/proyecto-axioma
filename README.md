# AXIOMA

**Asistente de inteligencia artificial local para tu PC.** Corre en tu propio equipo, con memoria entre
conversaciones, agentes especializados (código, investigación, análisis) y voz. Tus conversaciones y tus
claves **no salen de tu máquina**: los modelos se ejecutan en tu equipo con [Ollama](https://ollama.com).

> **Instalación guiada**: no hace falta saber programar. El instalador se abre con doble clic, y AXIOMA
> mismo te dice qué le falta la primera vez y lo instala con un clic.

---

## Novedades recientes

- **Clima y datos:** “VGB Córdoba” ahora se interpreta como **Villa General Belgrano**, no Córdoba.
- **Riesgo país:** si pedís otro país, AXIOMA **no devuelve el de Argentina**; busca fuentes o avisa que no tiene el dato.
- **Noticias:** las noticias con un tema concreto se buscan en la web; las genéricas siguen por la API.
- **Caché:** se invalida cuando cambia el esquema de ruteo, para no repetir respuestas viejas.
- **Código:** los tests se generan y validan; la corrida E2E de referencia pasó en **192,5 s**.
- **Sistema:** abrir apps instaladas, juegos (Steam/Lutris), explorador, carpetas, capturas y
  pestañas de búsqueda del navegador.
- **Rafael:** la voz y el chat del widget usan las mismas órdenes de sistema.

---

## ¿Qué necesitás?

| | Mínimo | Recomendado |
|---|---|---|
| **Memoria (RAM)** | 9 GB (funciona con restricciones) | **16 GB** (bien) · **24-32 GB** (ideal) |
| **Disco libre** | ~15 GB (la aplicación ~5,6 GB + los dos modelos que hacen falta ~9,6 GB) | 25 GB (con los opcionales) |
| **Sistema** | Linux, macOS o Windows con Docker | — |
| **Docker** | [Docker Desktop](https://www.docker.com/products/docker-desktop) · Engine **29.10.1** · Compose **5.8.0** | — |

En **Windows** hace falta Docker Desktop con **WSL 2**; los instaladores y el demonio de voz se prueban en cada cambio sobre un Windows real (runner de GitHub Actions). Ahí AXIOMA usa el puerto **8080** y la **voz del contenedor no está disponible**; sí existe un **demonio nativo** que usa la voz de Windows
(`instalar/rafael_windows.ps1`, ver [`MANUAL_RAFAEL.md`](MANUAL_RAFAEL.md)). El chat y los modelos funcionan igual. En **macOS** el instalador todavía se ejecuta desde una consola.

> **Versión probada:** AXIOMA se validó con **Docker Engine 29.10.1** y **Docker Compose 5.8.0**.
> Engine 29.10.1 incluye los parches de seguridad del 24/11/2026; Compose 5.8.0 es la última.

Con menos de 16 GB **igual funciona**: AXIOMA te avisa de la restricción concreta. Con una placa de video
con memoria suficiente, el modelo más pesado se aloja en la placa y AXIOMA trabaja **en paralelo** en vez de
un modelo por vez. **No necesitás** placa dedicada, ni cuentas de pago, ni internet después de bajar los
modelos.

---

## Instalación (una sola vez)

1. **Instalá Docker** desde [docker.com/products/docker-desktop](https://www.docker.com/products/docker-desktop)
   y abrilo una vez para que arranque.
2. **Bajá el instalador desde la página de _Releases_ de este repositorio** (versión **v0.7.10**):
   - **Windows**: `AXIOMA-Setup.exe` — **doble clic** (necesita Docker Desktop con WSL 2).
   - **Linux y macOS**: `axioma-instalar.sh` — desde una consola, `bash axioma-instalar.sh`.
3. **Ejecutalo y esperá**: comprueba Docker, **baja la imagen ya compilada desde GHCR** (GitHub Container
   Registry; si no puede, la arma en tu equipo), deja un **acceso directo en tu menú** (en Windows, también
   en el Escritorio) y lo enciende.
4. **Usalo**: cada vez, doble clic en el acceso directo: se enciende y **se abre solo en tu navegador**.

> **Alternativa sin Release (código fuente)**: botón verde **Code → Download ZIP** y descomprimilo. Después
> ejecutá `instalar/instalar_axioma.sh` (Linux/macOS) o, en Windows, clic derecho en
> `instalar/instalar_axioma.ps1` → **Ejecutar con PowerShell** (si Windows bloquea el guion:
> `powershell -NoProfile -ExecutionPolicy Bypass -File .\instalar\instalar_axioma.ps1`). Es el mismo
> instalador, sin la descarga de la imagen publicada.

## ¿Qué se descarga?

Sólo lo necesario, y **vos elegís**: AXIOMA te dice cuánto ocupa cada cosa **antes** de bajarla, con el
avance a la vista y un botón **DETENER**.

| Rol | Cuánto ocupa | ¿Hace falta? |
|---|---|---|
| Conversar y razonar | ~5 GB | **sí** (sin esto no puede responder) |
| Programar (generar y revisar código) | ~4,7 GB | **sí** (las tareas de código fallan sin él; el chat sigue andando) |
| Leer imágenes | ~3,3 GB | no (opcional) |
| Respaldo de código | ~4,7 GB | no (opcional) |
| Voz (hablar) | ~0,1 GB | no (opcional) |

Los modelos son **abiertos y gratuitos**, quedan guardados en tu equipo y no se vuelven a bajar en cada
arranque. **Cuál conviene** según tu memoria RAM lo decide AXIOMA solo; si querés saber si **otro** modelo
que tengas en mente va a andar en tu PC, la pantalla **🧩 Configurar AXIOMA** tiene esa comprobación.

## El primer arranque

1. **Creá tu usuario** (no hay ninguno predefinido: el tuyo lo creás vos; cada uno tiene su memoria aparte).
2. Se abre sola la pantalla **🧩 Configurar AXIOMA**, que te dice punto por punto qué está bien, qué falta y
   **por qué**.
3. **Descargá los modelos** con un clic (con avance real y botón **DETENER**).
4. **Cargá tus claves** (opcional): la búsqueda web y las noticias necesitan una clave **tuya y gratuita**
   (por ejemplo de [tavily.com](https://tavily.com)); sin claves todo lo demás funciona igual. Se guardan
   **sólo en tu equipo** y nunca se muestran.

---

## Cómo se usa

| Quiero… | Qué hago |
|---|---|
| Conversar o pedir código | Escribo en el chat y envío |
| Ver si falta algo | Botón **🧩** del encabezado |
| Apagar AXIOMA | Doble clic en el lanzador otra vez |
| Ver qué pasa | `docker compose logs -f axioma` |
| Abrir un programa | `Abrí Lutris.` · `Abrí VSCode.` · `Abrí Steam.` |
| Abrir un juego | `Abrí 7 Days to Die.` (inicia Steam si hace falta) |
| Explorador o carpeta | `Abrí la carpeta Descargas.` |
| Captura de pantalla | `Tomá una captura de pantalla.` |
| Crear una carpeta | `Creá una carpeta en ~/Escritorio/Pruebas.` |
| Buscar en el navegador | `Abrí una pestaña del navegador y buscá clima en Córdoba.` |
| Ejecutar un servicio | `Ejecutá ollama.` |
| Cambiar de usuario | *Avanzado* → 👤 |

**Voz (opcional)**: un servicio aparte escucha la frase *"hey rafael"*:
`docker compose --profile voz up -d voz` (encender) · `docker compose --profile voz stop voz` (apagar).
En **Windows** ese servicio del contenedor no está disponible, pero hay un **demonio nativo** que usa la voz
del sistema: `powershell -NoProfile -ExecutionPolicy Bypass -File .\instalar\rafael_windows.ps1`
(detalle en [`MANUAL_RAFAEL.md`](MANUAL_RAFAEL.md)).

---

### Órdenes de sistema (abrir, ejecutar, buscar)

Además de conversar, AXIOMA puede actuar sobre el equipo: abrir programas instalados (Lutris,
VSCode, Steam), juegos del menú, el explorador en una ruta, una pestaña del navegador con una
búsqueda, una captura de pantalla, o crear una carpeta. Rafael usa exactamente las mismas
operaciones por voz o por el chat del widget.

Si AXIOMA corre en Docker, el contenedor no puede lanzar programas del escritorio por sí solo.
Para eso está el **bridge del host**:

```bash
# en el equipo, con el código del proyecto y una sesión gráfica
python main.py --host-bridge
# luego, en el proyecto:
docker compose up -d --build
```

El bridge escucha en `/tmp/axioma-host-<uid>/bridge.sock` en el host, monta ese socket en el contenedor y sólo
acepta operaciones de escritorio de AXIOMA (abrir/cerrar apps, capturas, carpetas, navegador,
ejecutar Ollama/Harness) y **listado de archivos de solo lectura**, limitado a tu home, al proyecto y
`/tmp`, sin rutas ocultas; no expone escritura, borrado ni movimiento. Si no está corriendo, el chat
sigue funcionando con las funciones que no dependen del escritorio.

## Tus datos y tu privacidad

- **Los modelos corren en tu equipo**: nada de lo que conversás se envía a servicios externos.
- **Tus claves** quedan en un archivo de tu equipo con permisos **sólo para tu usuario**.
- **Tu memoria** vive en la carpeta `data/`: si la borrás, empezás de cero.
- Las únicas salidas a internet son bajar los modelos y las funciones que vos pidas.

## Problemas frecuentes

| Síntoma | Qué hacer |
|---|---|
| "Docker no responde" | Abrí Docker Desktop (Linux: `sudo systemctl start docker`) |
| "permiso denegado" con Docker | `sudo usermod -aG docker $USER` y volvé a entrar |
| Puerto 8080 ocupado | `AXIOMA_PUERTO=8090 ./instalar/iniciar_axioma.sh` |
| Un modelo no baja | Reintentá desde la pantalla 🧩 (lo bajado no se pierde) |
| Lutris/Steam no abre desde el chat | Iniciá el bridge del host: `python main.py --host-bridge` (ver arriba) |
| “Dos acciones en un mensaje” | Mandá una orden por mensaje; el ruteo actual ejecuta una intención |

## Documentación

| Documento | Para qué |
|---|---|
| **`MANUAL_USUARIO.md`** | **Empezá por acá si es tu primera vez**: paso a paso con lo que vas a ver |
| `MANUAL_AXIOMA.md`, `MANUAL_RAFAEL.md`, `README_TECNICO.md` | Manuales técnicos |
| `CHANGELOG.md` | Qué cambió en cada versión |
| `RENDIMIENTO_MEDICIONES.md` | Mediciones de rendimiento y decisiones |

## Licencia

MIT — podés usarlo, modificarlo y compartirlo citando la autoría. Ver [`LICENSE`](LICENSE).
