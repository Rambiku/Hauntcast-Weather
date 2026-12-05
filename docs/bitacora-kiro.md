# Bitácora de uso de Kiro — Hauntcast Weather

> Este archivo registra cómo se usó Kiro durante el desarrollo.
> Se actualiza con cada uso notable: spec creado, hook añadido, servidor MCP usado,
> test de propiedad que encontró un bug, prompt que hizo una diferencia.
> El escrito final de la hackatón sale de aquí.

---

## 24 de noviembre de 2026

### Spec M0 · Cimientos — workflow requirements-first

**Qué se hizo con Kiro:**

- Se establecieron cinco steering files en `.kiro/steering/`: `product.md`, `tech.md`,
  `structure.md`, `hazards.md` y `workflow.md`. Estos archivos alimentan cada request de
  Kiro con el contexto completo del proyecto sin necesidad de repetirlo en cada prompt.
  El resultado: Kiro conoce los slugs de peligros, el stack tecnológico y las reglas de
  trabajo sin que haya que explicarlos.

- Se creó `requirements.md` para M0 con 11 requisitos usando el workflow requirements-first
  de Kiro. Las preguntas de clarificación del equipo llevaron a agregar el Requisito 11
  (lazy initialization del cliente Supabase), que no estaba en el backlog inicial. Sin Kiro,
  ese bug potencial no se habría descubierto hasta que `manage.py check` fallara en el CI.

- Se creó `design.md` para M0: Kiro investigó versiones compatibles de paquetes para
  Django 6.1, diseñó el patrón de lazy singleton para el cliente Supabase, y definió el
  código completo de `base.py` con el protocolo `WeatherProvider` y los dataclasses
  `HazardAlert` y `ProviderResult`.

- `integrations/weather_providers/base.py` fue scaffoldeado por Kiro a partir del diseño.
  El protocolo define el contrato de no-raise de `fetch_alerts` y el modelo `ProviderResult`
  que distingue "sin alertas activas" de "fuente caída", cumpliendo el principio
  "Never fake calm" del steering product.

- Se ejecutó `tasks.md` completo: 17 tareas en waves de ejecución paralela. Kiro generó y
  aplicó todos los cambios de código (settings, urls, supabase_client, base.py, decorador
  503, api-contract.md) y los tests de propiedad con Hypothesis.

**Impacto medible:** `python manage.py check` pasa con cero errores sin credenciales de
Supabase en el entorno. El servidor arranca. El contrato de la API está congelado y listo
para que Luciana avance con los mocks del frontend.

---

## 25 de noviembre de 2026

### Spec M1 · Catálogo de fenómenos y recomendaciones — ciclo completo con Kiro

**Qué se hizo con Kiro:**

#### 1. Spec inicial de M1

Se creó la spec completa de M1 (`requirements.md`, `design.md`, `tasks.md`) a partir del
README y del contrato en `docs/api-contract.md`. El proceso detectó de inmediato una
divergencia que no era evidente en el README: la spec asumió columnas (`slug`, `name_es`,
`name_en`, `group`, `mvp`) que no existían en el schema real de Supabase. Esa discrepancia
habría bloqueado la ejecución de los seeds si se hubiera descubierto tarde.

#### 2. Seeds v1 — primer intento

Kiro generó `seed_hazards.sql` y `seed_recommendations.sql` usando las columnas de la spec
inicial. Al incorporar el `schema.sql` real exportado de Supabase, se detectó que las tablas
tienen una estructura distinta:

- `weather_categories` usa `code` (no `slug`) como identificador único, y no tiene columnas
  `name_es`, `name_en`, `group`, `mvp` ni `icon`.
- `prevention_recommendations` usa `category_id` (UUID FK), `severity`, `title` y
  `description` — no arrays `before[]`/`during[]`/`after[]` ni `country_code`.

Kiro rediseñó la estrategia de almacenamiento en lugar de proponer una migración de schema:
los metadatos de grupo y MVP se codifican en el campo `description` existente como
`"group:water | mvp:true | ..."`, y cada acción de recomendación se guarda como una fila
individual en `prevention_recommendations`, con la fase, el país y la fuente codificados en
`title` siguiendo el formato `"Before · PE · INDECI"`.

#### 3. Repositorios y vistas (R4, R5, R6)

Kiro implementó cuatro clases nuevas:

- `HazardCategoryRepository` con `list_all()` y `get_by_slug()`.
- `RecommendationRepository` con `get_by_slug_and_country()` (que resuelve el UUID de
  categoría, filtra por token de país en `title` y agrupa las filas por fase) y
  `list_by_hazard()`.
- `EmergencyNumberRepository` con `list_by_country()`.
- `HazardListView` y `RecommendationDetailView` con validación completa de parámetros.

Un punto que Kiro detectó al ejecutar las pruebas: el decorator `handle_supabase_unavailable`
en `core/exceptions.py` solo capturaba `SupabaseNotConfiguredError`. Con credenciales
presentes pero schema incorrecto, `postgrest.exceptions.APIError` escapaba y producía un 500.
Kiro amplió el decorator para capturar también `APIError` y `httpx.HTTPError`, convirtiendo
ambos en HTTP 503. Esto alineó el comportamiento con el principio "Never fake calm" para todos
los escenarios de falla de Supabase, no solo el de credenciales ausentes.

#### 4. Revisión de alineación con el schema

Al revisar los repositorios y vistas contra el schema real, se encontraron referencias
residuales a columnas inexistentes (`icon` en los `SELECT`, `_split_bilingual_name` en la
vista para nombres bilingües). Kiro los eliminó en una pasada limpia:

- `_split_bilingual_name()` eliminada: `name` ya es solo inglés.
- `_build_hazard_payload()` simplificada: lee `code` → `slug`, `name` → `name_en`, y parsea
  `description` con dos regex para `group` y `mvp`.
- `SELECT` de repositorios actualizados para no pedir `icon`.

#### 5. Decisión de idioma único

A mitad del módulo el equipo decidió almacenar todo el contenido en inglés y delegar el
cambio de idioma al frontend. Kiro actualizó en cadena:

- `seed_hazards.sql`: nombres de peligros de bilingüe (`"Lluvias intensas / Heavy rain"`) a
  solo inglés (`"Heavy rain"`).
- `seed_recommendations.sql`: 84 bloques de acciones reescritos de español (PE/MX) a inglés.
- `docs/api-contract.md`: shape de `/api/v1/hazards` actualizado — `name_es` eliminado,
  `name_en` es el único campo de nombre.
- Spec de M1 (`requirements.md`, `design.md`, `tasks.md`): todos los criterios y ejemplos
  actualizados al schema real y al idioma único.
- `README.md`: descripción de `weather_categories` y `prevention_recommendations` en la
  tabla de base de datos corregida a las columnas reales del schema.

#### 6. Verificación automática

Kiro escribió scripts de verificación para cada ciclo de cambios. El resultado final fue
37 checks en verde cubriendo: parseo de `description`, shape del payload (sin `name_es`,
sin `icon`), todos los códigos HTTP de ambos endpoints (200, 400×5, 404, 503), caché en
memoria del catálogo, y `python manage.py check` con cero errores.

**Impacto medible:** los endpoints `GET /api/v1/hazards` y `GET /api/v1/recommendations`
están implementados y verificados. Los seeds son idempotentes y ejecutables sobre el schema
real. El contrato de la API y la spec de M1 reflejan fielmente el código que existe en el
repositorio.

---

## 29 de noviembre de 2026

### Spec `m4-risk-scale` — primera pieza de M4 separada para desbloquear M3a

**Qué se hizo con Kiro:**

- Se creó la spec completa (`requirements.md`, `design.md`, `tasks.md`) de `services/risk_scale.py`
  como una pieza pequeña e independiente de M4. Así los proveedores de M3a pueden llamar a la
  conversión de niveles antes de que exista el motor de alertas. La implementación se ejecutó
  siguiendo `tasks.md`.

- **Decisión durante la revisión:** `cap_estimated` acepta floats enteros (`3.0` se trata como 3).
  Devolver 2 para `3.0` habría bajado el riesgo, lo que contradice la regla "lo desconocido
  nunca baja el riesgo".

- **Error detectado en revisión:** el `design.md` generado afirmaba que `services/__init__.py` ya
  existía. Al comprobarlo en el repositorio se vio que no. Se corrigieron el diseño y las tareas
  antes de implementar.

- **Tests de propiedad (Hypothesis):** verifican totalidad y rango (siempre un `int` de 0 a 4, sin
  lanzar excepciones), que la entrada desconocida da 2, la tolerancia de formato, y que
  `cap_estimated` está acotada por 3, es idempotente y es monótona. No encontraron ningún bug en
  el código.

**Resultado:** 162 tests en `tests/test_m4_risk_scale.py` y 237 en la suite completa, todos en verde.
`python manage.py check` pasa sin incidencias.

**Limitación conocida:** la comparación recorta los bordes e ignora mayúsculas, pero no colapsa los
espacios internos. Un valor como `"Nivel  3"` (dos espacios) se mapea a 2.

---

---

## 1 de diciembre de 2026

### Spec M3a/M3b: proveedores meteorológicos y validación de respuestas

**Qué se trabajó con Kiro:**

- Se completaron y revisaron los adaptadores M3a (`Open-Meteo`, `NWS`, `USGS`) y M3b (`SENAMHI`, `SMN`, `GDACS`) contra sus requisitos y el contrato compartido de `WeatherProvider` y `ProviderResult`.
- Se reforzó la validación de respuestas de NWS y SENAMHI: un `features: []` válido significa que no hay alertas; una estructura ausente o mal formada se reporta como error de fuente.
- Se validó el conjunto nacional de SMN y las mediciones del municipio más cercano para evitar convertir datos incompletos en un resultado aparentemente tranquilo.
- Se alinearon los textos generados por SMN y los títulos de respaldo de SENAMHI al inglés. El texto copiado directamente de la fuente se conserva en su idioma original para mantener la redacción oficial, y esta excepción quedó descrita en `docs/api-contract.md`.
- Se aclaró que SENAMHI puede devolver `ok=False` junto con alertas de las capas que sí respondieron. Se actualizó la documentación de `ProviderResult` para reflejar los resultados parciales.
- Se añadieron pruebas para respuestas mal formadas, respuestas válidas sin alertas, datos SMN incompletos y mensajes generados. Los proveedores se probaron con fixtures y mocks, sin llamadas HTTP reales.

**Impacto medible:** `pytest tests/test_m3a_providers.py -v` pasa con 56 pruebas y `pytest tests/test_m3b_providers.py -v` con 66. `python manage.py check` y `git diff --check` terminan sin errores. Los conteos se registraron en `.kiro/specs/m3-providers/tasks.md`.

---

## 1 de diciembre de 2026

### Spec `m4-alert-engine`: motor de alertas y endpoint `GET /api/v1/risk`

**Qué hizo Kiro:**

- Creó la spec completa (`requirements.md`, `design.md`, `tasks.md`) y la ejecutó.
- Refactorizó M2 para reutilizar la resolución de ubicación sin tocar sus tests. `resolve_location` quedó dentro del mismo módulo, porque los tests parchean nombres de `apps.locations.views`.
- Implementó `services/alert_engine.py` y `apps/alerts/views.py`.

**Decisiones registradas (y por qué):**

- **Nivel general 2 si no hay alertas y falla alguna fuente.** Nunca se muestra 0 sin que todas las fuentes hayan respondido ("Never fake calm").
- **Open-Meteo y GDACS se consultan siempre.** Son la única fuente de `radiacion_uv` y de `ciclon_tropical`, ambos peligros MVP. Esto se aparta de la tabla del README.
- **Sin persistencia en Supabase.** `weather_alerts` no puede guardar una `HazardAlert` completa (`kind`, `official_recommendation`, `source_url`, `area_name`) y el esquema es de M1.
- **Caché de respuesta de 600 s, o 60 s si algo falló.** Así una caída no queda fija.
- **Plazo global de 15 s**, con hilos y `shutdown(wait=False)`.
- **El nivel de una alerta mal formada nunca cuenta como calma.**

**Dónde se encontraron los fallos:**

1. **La revisión del diseño, antes de implementar,** detectó fallos que habrían roto la regla "el motor nunca lanza":
   - `ends_at` sin zona horaria: comparar naive con aware lanza `TypeError`.
   - `hazard` no hashable (una lista) en `in VALID_HAZARD_SLUGS`.
   - `deadline_seconds=GLOBAL_DEADLINE_SECONDS` como argumento por defecto: se evalúa al definir la función y no se puede parchear en tests.
   - Desempate de duplicados y orden que dependían del orden de llegada.
   - Falsa calma con cero proveedores consultados, o con solo alertas de nivel 0 y una fuente caída.
   - `location.lat/lon` tomados de la caché de M2 en vez de la petición.

   Todo se corrigió en requisitos y diseño antes de escribir código.
2. **Las propiedades de Hypothesis** (7 propiedades, 100 ejemplos cada una, con proveedores adversariales) **no encontraron ningún bug en el motor.** Su valor fue confirmar que las correcciones del diseño funcionan.
3. **La verificación con datos reales sí encontró dos bugs** que los tests con fixtures no podían ver:
   - `smn.py` fallaba en producción porque el SMN responde con gzip crudo (`content-type: application/octet-stream`, sin `Content-Encoding`, bytes `1f 8b`) y se leía como texto. Se corrigió con una función que descomprime y decodifica UTF-8 con respaldo Latin-1.
   - `supabase-py 2.34.1` devuelve `None` (no un objeto con `.data`) en `maybe_single().execute()` cuando no hay fila. Eso hacía lanzar `AttributeError` a seis métodos de repositorio (dos de M2, tres de M1 y `SupabaseRepository.get`). Se corrigieron con tests de regresión.

   Ambos se corrigieron dentro de esta spec y quedan anotados para que el equipo los revise en el PR, porque tocan archivos de M1 y M3.
4. **Aprendizaje de aislamiento de tests:** `tests/test_m0_foundations.py` borra `core.supabase_client` de `sys.modules` y lo reimporta. Eso crea una clase `SupabaseNotConfiguredError` distinta: los módulos importados antes conservan la antigua y `core.exceptions` deja de capturarla. Por eso los tests nuevos importan los repositorios dentro de cada test.

**Resultado de la verificación real** (sin servidor, con `APIClient`):

- Miami: 2,3 s, con NWS, Open-Meteo, USGS y GDACS en OK y nivel 0.
- Ciudad de México y Guadalajara: SMN en OK tras el arreglo. La primera llamada tarda de 5 a 7 s por la descarga del SMN; la segunda, 0,00 s desde caché.
- Madrid: 4,4 s, nivel 3 por niebla estimada.
- **SENAMHI da timeout desde esta máquina en sus cuatro capas** (más de 10 s cada una). El motor lo reporta como `senamhi=FALLO(timeout)` en `sources_status` y no finge calma. La primera llamada de Arequipa tarda unos 22 s (plazo global de 15 s más la resolución de ubicación). Es el riesgo que ya advertía el README y queda pendiente de probar desde la nube (punto abierto de M0: despliegue de prueba).

**Números:** 470 tests en toda la suite (359 antes de M4). `python manage.py check` pasa sin problemas. Las propiedades pesan: la suite pasó de unos 17 s a unos 50 s.

**Pendientes:**

- Probar SENAMHI desde el despliegue.
- Decidir si baja el plazo global.
- Los números de emergencia y las recomendaciones solo existen para PE, US y MX; para otros países, como España, las listas vienen vacías.
- El historial de alertas en Supabase requiere ampliar el esquema.

## M5b · Pantalla de inicio centrada en el clima y datos honestos

**Qué se hizo:** spec `.kiro/specs/m5b-weather-home/` (requirements, design, tasks). Dos sub-agentes trabajaron en paralelo con propiedad de archivos separada: uno en Open-Meteo, motor y API; otro en SENAMHI, SMN, NWS, USGS y GDACS. El diseño sirvió de contrato entre ambos.
**Qué cambió para el usuario:** clima actual primero, alerta prioritaria con recomendaciones paso a paso, botón "Actualizar ubicación" que pide una posición nueva al navegador, identidad Rambiku y fondo de Arequipa con desplazamiento pausable.
**Hallazgos de datos reales:**
- La capa 4 de SENAMHI (ríos) nunca devolvía alertas: la consulta puntual no encuentra estaciones. Ahora se consulta con `distance=25000` y se informa `distance_km`.
- SENAMHI no entrega vigencia (solo fecha de emisión); antes se inventaban 24 h. Ahora `starts_at/ends_at` son `null`.
- Valores desconocidos de SENAMHI se convertían en una alerta real de nivel 2. Ahora no generan alerta y marcan la fuente con calidad parcial.
- SMN comparaba distancias en grados; ahora usa km y rechaza municipios a más de 30 km.
- La caché de 0,05° (varios km en Arequipa) servía la respuesta de un punto como si fuera de otro. Ahora la respuesta usa 4 decimales y el nombre del lugar una celda aparte de 0,1°.
- El nombre del peligro "Extreme UV radiation" contradecía un nivel 2; el texto visible ahora es "UV radiation".
**Números:** backend 12 archivos de test en verde (incluye 49 de `test_geo.py` y 147 de Open-Meteo); frontend 153 tests; Lighthouse accesibilidad 100 en móvil y escritorio.

---

## 2026-12-03

### Revisión de M5 y hooks de Kiro

**Revisión del frontend de Luciana (sin spec, directo):** Kiro instaló dependencias, corrió las pruebas y abrió la app en Chrome sin interfaz para ver la pantalla real. Resultados: 809 tests del backend y 153 del frontend en verde, build y lint sin errores, sin scroll horizontal a 375 px, y en nivel 3 el bloque "What to do now" aparece antes de la lista de alertas.

**Pruebas que quedaban pendientes en M5 (cerradas):**
- Con `prefers-reduced-motion: reduce` emulado hay 0 animaciones y 0 transiciones activas, tanto en la pantalla de carga como en la principal. Sin esa preferencia corren el spinner y las dos capas del fondo, así que la prueba distingue ambos casos.
- La ruta `USE_MOCK = true` devuelve el mock (Arequipa, nivel 3) sin llamar a `fetch`. Se activó solo durante la prueba y se restauró.
- Sigue pendiente lo que necesita una persona: probar en un celular real y con lector de pantalla.

**Hooks creados en `.kiro/hooks/`** (según la sección 15 del README):
- `backend-tests-on-save`: al guardar un `.py` de `services/` o `integrations/`, corre los tests sin las propiedades de Hypothesis (773 tests, unos 26 s; la suite completa tarda unos 90 s).
- `frontend-lint-on-save`: al guardar un `.ts` o `.tsx` de `frontend/src/`, corre `oxlint`.
- `api-contract-sync` (agente): al guardar `docs/api-contract.md`, compara el contrato con los tipos y mocks del frontend y los alinea. No edita el contrato.
- `recommendation-source-check` (agente): al guardar `supabase/seed_recommendations.sql`, revisa que cada recomendación cite una fuente oficial y que los peligros MVP tengan antes, durante y después para PE, US y MX.

Los patrones de ruta de los cuatro hooks se probaron contra rutas de ejemplo (con `/` y con `\`). Todavía no se comprobó que Kiro los cargue y los dispare dentro del IDE.

## M8 · Despliegue (Render + Vercel + Supabase), recomendaciones en español y demo honesta

**Qué se hizo:** spec `.kiro/specs/m8-deploy/`, guía `docs/deployment.md`, `render.yaml`, `frontend/vercel.json`, migración y seeder SQL con 300 traducciones, verificadores en `supabase/checks/`. Un sub-agente tradujo y escribió el seeder con un test que exige que sus 300 claves (peligro, país, fase, texto inglés) sean exactamente las del seed.
**Qué detectó la verificación real:**
- El endpoint `/api/v1/locations/test-connection/` devolvía filas de `countries` y el texto de las excepciones. Se eliminó, y los 503 y `sources_status` ya no muestran texto de excepciones (van al log).
- `weather_categories` en Supabase tiene 31 filas: las 23 canónicas y 8 heredadas en mayúsculas (`HEAVY_RAIN`, `FLOOD`...). `/api/v1/hazards` las devolvía y rompía el contrato de 23 slugs. Ahora se filtran; la limpieza SQL queda documentada, sin ejecutar.
- Las 300 recomendaciones de la base coinciden con el seed, sin duplicados ni faltantes. Los 5 cruces peligro x país que faltan (`huayco` US/MX, `tornado` PE/MX, `ciclon_tropical` PE) son omisiones intencionales.
- La redirección a HTTPS activada solo con `DEBUG=False` rompía `http://localhost:8000` a quien no tuviera `DEBUG` en su `.env`. Ahora solo se activa con `RENDER=true` o `SECURE_SSL_REDIRECT=True`.
- Con un PostgreSQL temporal aislado se probó la migración y el seeder en instalación nueva y en actualización, la repetición, y filas manipuladas (borrada, duplicada, texto editado): se reportan como UNMATCHED / AMBIGUOUS y no se escribe nada. La misma prueba demostró que un INSERT vacío distingue "bloqueado por RLS" (42501) de "permitido" (23502) sin escribir datos.
**Pendiente (requiere acceso):** aplicar migración y seeder en Supabase real, correr la auditoría de RLS con la clave pública, crear los proyectos de Render y Vercel y pasar las pruebas de humo.

## M7 · Lugares guardados y avisos de subida de riesgo (sin cuenta)

**Qué se hizo:** spec `.kiro/specs/m7-saved-places/`. Primero se corrigió el aislamiento de los tests; después, lugares guardados en el navegador, avisos dentro de la app y Web Push por dispositivo. Un sub-agente hizo el backend de push con propiedad de archivos separada; la regla de "subida confirmada" se fijó antes en un archivo de casos compartido (`tests/fixtures/place_level_cases.json`, 25 casos) que leen los tests de Python y los de TypeScript, así las dos implementaciones no pueden divergir.
**Hallazgos:**
- El test de M0 sacaba `core.supabase_client` de `sys.modules` y lo dejaba reimportado: quedaban dos clases `SupabaseNotConfiguredError` y el decorador ya no reconocía la excepción, así que el 503 público se volvía un error sin manejar en la suite completa (2 fallos en `test_m1_catalog`). Ahora un fixture restaura el módulo original. La suite da 1461 passed en orden normal, inverso y tres órdenes aleatorios.
- Con una fuente caída el motor sube el nivel a 2 ("lo desconocido nunca baja el riesgo"). Usar ese `overall_level` como referencia habría creado subidas falsas 0 → 2. La regla ignora `overall_level` en lecturas degradadas y solo mira alertas reales, y solo para subir.
- El primer render de la App consultaba dos veces el lugar actual (pantalla principal y vigilante a la vez). Ahora el vigilante espera a la respuesta principal.
- Chrome headless no puede suscribirse a FCM ("permission denied"). La entrega real se probó con Chrome con ventana fuera de pantalla: suscripción FCM real, app cerrada, una notificación mostrada por el service worker, sin duplicado al reintentar, sin aviso con fuente caída, baja que elimina la suscripción.
**Números:** backend 1461 tests; frontend 336 tests (25 archivos); navegador 30/31 en headless (el que falla es la suscripción push, que headless no admite) y 9/9 de la cadena push con FCM real.
**Pendiente (requiere acceso):** migración `20261205000000_add_push_alerts.sql` en Supabase y auditoría RLS; claves VAPID y `PUSH_DISPATCH_TOKEN` en Render; secreto y variable del workflow en GitHub; entrega desde el backend desplegado.

## M7 · Ajustes finales para el primer despliegue

**Qué se hizo:** la vigilancia de lugares guardados y los avisos pasaron de `MainScreen` a un proveedor montado sobre todas las rutas (`frontend/src/context/PlacesProvider.tsx`), así los avisos aparecen también en el detalle de alerta y en `/scenes`. Web Push queda apagado en el primer despliegue y se activa después siguiendo `docs/deployment.md` sección 7.
**Hallazgos:**
- Con el proveedor en la raíz, su efecto se ejecutaba antes de que el dashboard dijera qué lugar estaba cargando, y el vigilante consultaba ese lugar dos veces al abrir la app. La primera pasada se aplaza un tick y el planificador marca cada lugar antes de consultarlo: una sola pasada a la vez, como máximo una consulta por lugar cada 10 minutos.
- Si `MainScreen` ya estaba montado, abrir un lugar con `?place=` no hacía nada (el efecto solo corría al montar). Ahora reacciona a la URL y luego limpia el parámetro.
- El panel de push mostraba el botón de activar antes de saber si el servidor tenía claves. Ahora espera la respuesta de `/push/config`, y con `enabled: false` (o el backend caído) no hay botón ni se pide permiso.
- La migración M7 solo revocaba privilegios. En un proyecto con la exposición automática de tablas desactivada, Django (`service_role`) no podía leer ni escribir. Se probó en un PostgreSQL aislado con las dos configuraciones: con el `GRANT` explícito, `service_role` puede leer, insertar, actualizar y borrar, y `anon` y `authenticated` reciben `permission denied`. `has_table_privilege('A,B')` es verdadero si se tiene CUALQUIERA de los privilegios: el auditor comprueba los cuatro por separado y usa `to_regclass` para no fallar antes de la migración.
- Un `sync: false` en `render.yaml` hace que Render pida el valor al aplicar el Blueprint. Las variables de push salieron del Blueprint. El workflow programado no hace nada hasta que `PUSH_ENABLED=true` y el backend responde `enabled: true`.
**Números:** backend 1489 tests (orden normal y aleatorio); frontend 346 tests en 26 archivos; build con `VERCEL=1`; navegador 14/14 contra el backend real sin VAPID y el Supabase real sin tablas push.
