# Gateway de IA — Plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Que toda llamada a un LLM en Gastu pase por una app `ia_gateway` con respaldo entre proveedores gratuitos, modos Rápido/Razonamiento, presupuestos de tokens por tarea, cupos por usuario y panel de administración.

**Architecture:** App Django nueva con modelos de configuración (proveedores, modelos, uso, cupos), un adaptador compatible con OpenAI detrás de una interfaz común, un enrutador que recorre cadenas por modo con enfriamiento en caché (Redis en producción) y una API pública (`completar`, `conversar_con_tools`). El chat, las alertas y la captura bancaria dejan de llamar a Groq directamente.

**Tech Stack:** Django 5.2, `requests`, caché de Django (`RedisCache` con `REDIS_URL`, `LocMemCache` en desarrollo y pruebas), pytest + pytest-django, `unittest.mock`.

**Spec:** `docs/superpowers/specs/2026-12-01-gateway-ia-design.md` (leer completo antes de empezar).

## Global Constraints

- Vistas FBV; lógica de negocio en módulos de servicio, no en vistas ni modelos.
- Sin emojis en código, templates, comentarios, docstrings ni strings visibles.
- Docstrings en español; campos en snake_case; FKs a otras apps con string `'app.Modelo'`.
- Commits en español, prefijo convencional (`feat:`, `fix:`, `refactor:`, `docs:`, `test:`), longitud media-corta, **sin trailer Co-Authored-By**.
- HTML, CSS y JS en archivos separados; datos para JS vía atributos `data-`; nunca `{% %}` ni `{{ }}` dentro de `style=""` ni de `<style>`.
- Las API keys solo viven en variables de entorno; la base de datos guarda el **nombre** de la variable. Nunca mostrar un valor de key en el panel ni en logs.
- El usuario nunca ve detalles técnicos del proveedor (códigos HTTP, nombres de excepción).
- Modos: `RAPIDO`, `RAZONAMIENTO`. Etiquetas visibles: "Rápido", "Razonamiento".
- Cupos por defecto: chat 100, razonamiento 30, informes 10, reserva de acciones 20 por usuario y día. Staff sin cupo.
- Límites por minuto actuales del chat se mantienen: 15/min por usuario, 30/min por IP.
- Tiempo total máximo por solicitud del chat: 90 s.
- Las 440 pruebas actuales deben seguir pasando al final (ajustando las que mockean Groq).

## Review Focus

- **Proveedor sin key configurada** (variable vacía o ausente): el proveedor se salta sin error y el panel lo muestra "sin key"; si ninguno tiene key, el chat responde con el respaldo sin IA. Test en Task 3 (`test_cadena_omite_proveedor_sin_key`) y Task 7 (`test_chat_sin_proveedores_usa_respaldo`).
- **Redis caído o lento**: el enrutador sigue sin enfriamiento y los cupos dejan pasar el mensaje (fallo abierto) en vez de bloquear el chat. Test en Task 3 (`test_cadena_funciona_si_cache_falla`) y Task 6 (`test_cupo_permite_si_cache_falla`).
- **Respuesta del modelo con `tool_calls` cuyos argumentos no son JSON válido o con texto vacío**: no rompe la conversación; el argumento inválido devuelve el error JSON actual a la tool y un texto vacío final produce el mensaje de tarjeta o el respaldo. Test en Task 5 (`test_argumentos_invalidos_no_rompen`).
- **Modelo retirado a mitad del día**: el primer 404/"decommission" lo marca `retirado_en` y las solicitudes siguientes ya no lo intentan. Test en Task 3 (`test_modelo_retirado_no_se_vuelve_a_intentar`).
- **Día nuevo en zona horaria de Colombia**: los contadores de cupo usan `timezone.localdate()`, no la fecha UTC. Test en Task 6 (`test_cupo_se_renueva_con_fecha_local`).

---

## Estructura de archivos

```
ia_gateway/
├── __init__.py
├── apps.py
├── models.py                 Proveedor, ModeloIA, UsoIA, ConfiguracionIA
├── admin.py
├── adaptadores/
│   ├── __init__.py           obtener_adaptador(tipo)
│   ├── base.py               RespuestaLLM, errores comunes
│   └── openai_compatible.py  AdaptadorOpenAICompatible
├── enrutador.py              Candidato, cadena(), registrar_fallo(), hay_candidatos()
├── tareas.py                 Tarea, TAREAS
├── servicios.py              completar(), conversar_con_tools(), probar_proveedor(), SinRespuestaIA
├── cupos.py                  DecisionCupo, cobrar_mensaje(), cobrar_informe(), restante()
├── management/commands/
│   ├── probar_proveedores_ia.py
│   └── purgar_uso_ia.py
├── migrations/
│   ├── 0001_initial.py
│   └── 0002_datos_iniciales.py
└── tests/
    ├── __init__.py
    ├── conftest.py           AdaptadorFalso, fixtures de proveedor/modelos
    ├── test_modelos.py
    ├── test_adaptador.py
    ├── test_enrutador.py
    ├── test_completar.py
    ├── test_conversar.py
    ├── test_cupos.py
    └── test_comandos.py

agente_financiero/chat_ia.py   detectar_tarea(), tools_para_reserva(), MSG_* del chat
panel_admin/views_ia.py        vistas de la sección IA
panel_admin/templates/panel_admin/ia.html
panel_admin/static/panel_admin/js/ia.js
```

Modificados: `gastu_django/settings.py`, `agente_financiero/{api_views.py, api_urls.py, alertas_service.py, herramientas.py, models.py, tests.py}`, `agente_financiero/templates/agente_financiero/agente_financiero.html`, `agente_financiero/static/js/agente_financiero.js`, el CSS del agente, `captura_bancaria/parsers/ia.py`, `captura_bancaria/tests/test_ia.py`, `usuarios/models.py`, `panel_admin/{urls.py, templates/panel_admin/base_admin.html}`, `.env.example`, `Agent.md`. Se borra `agente_financiero/groq_client.py`.

---

### Task 1: App `ia_gateway`, modelos, datos iniciales y caché

**Files:**
- Create: `ia_gateway/__init__.py`, `ia_gateway/apps.py`, `ia_gateway/models.py`, `ia_gateway/admin.py`, `ia_gateway/migrations/0001_initial.py` (generada), `ia_gateway/migrations/0002_datos_iniciales.py`, `ia_gateway/tests/__init__.py`, `ia_gateway/tests/test_modelos.py`
- Modify: `gastu_django/settings.py` (INSTALLED_APPS, CACHES, defaults de cupo)

**Interfaces:**
- Produces:
  - `Proveedor(nombre, slug unique, tipo_adaptador='openai_compatible', url_base, variable_api_key, activo, fecha_creacion)`; property `api_key -> str` (valor de `os.environ`, `''` si falta); property `tiene_key -> bool`.
  - `ModeloIA(proveedor FK, identificador, nombre_visible, palabra_clave, modo choices RAPIDO/RAZONAMIENTO, orden int, soporta_tools bool, soporta_json bool, max_tokens_salida int, opciones_extra JSON default dict, activo bool, retirado_en datetime null)`; `Meta.ordering = ['modo', 'orden']`; unique `(proveedor, identificador)`.
  - `ModeloIA.Modo` (TextChoices `RAPIDO`, `RAZONAMIENTO`).
  - `UsoIA(usuario FK null, tarea, modo_pedido, modelo FK null SET_NULL, proveedor FK null SET_NULL, intentos JSON list, tokens_entrada, tokens_salida, continuaciones, resultado choices OK/RESPALDO_SIN_IA/SIN_CUPO/ERROR, duracion_ms, creado_en auto_now_add db_index)`; `UsoIA.Resultado` TextChoices.
  - `ConfiguracionIA` singleton (`pk=1`) con `cupo_chat`, `cupo_razonamiento`, `cupo_informes`, `reserva_acciones` (PositiveIntegerField null=True); classmethod `actual() -> ConfiguracionIA` (get_or_create pk=1).
  - Settings: `IA_CUPO_DIARIO_CHAT=100`, `IA_CUPO_DIARIO_RAZONAMIENTO=30`, `IA_CUPO_DIARIO_INFORMES=10`, `IA_RESERVA_ACCIONES=20`.

- [ ] **Step 1: Write the failing tests** in `ia_gateway/tests/test_modelos.py` (`pytestmark = pytest.mark.django_db`):

```python
def test_datos_iniciales_crean_cuatro_proveedores():
    assert set(Proveedor.objects.values_list("slug", flat=True)) == {"groq", "gemini", "cerebras", "openrouter"}

def test_proveedor_lee_key_del_entorno(monkeypatch):
    p = Proveedor.objects.get(slug="groq")
    monkeypatch.setenv("GROQ_API_KEY", "k-prueba")
    assert p.api_key == "k-prueba" and p.tiene_key
    monkeypatch.delenv("GROQ_API_KEY")
    assert p.api_key == "" and not p.tiene_key

def test_hay_modelos_activos_en_ambos_modos():
    activos = ModeloIA.objects.filter(activo=True, retirado_en__isnull=True)
    assert activos.filter(modo="RAPIDO").exists()
    assert activos.filter(modo="RAZONAMIENTO").exists()

def test_configuracion_es_singleton():
    assert ConfiguracionIA.actual().pk == ConfiguracionIA.actual().pk == 1
```

- [ ] **Step 2: Run** `pytest ia_gateway/tests/test_modelos.py -v` — Expected: FAIL (`ModuleNotFoundError: ia_gateway`).

- [ ] **Step 3: Implement the models**, register the app in `INSTALLED_APPS`, run `python manage.py makemigrations ia_gateway` for `0001_initial`.

- [ ] **Step 4: Write the data migration `0002_datos_iniciales.py`** (RunPython with reverse noop). Providers:

| slug | nombre | url_base | variable_api_key |
|---|---|---|---|
| groq | Groq | `https://api.groq.com/openai/v1` | `GROQ_API_KEY` |
| gemini | Gemini | `https://generativelanguage.googleapis.com/v1beta/openai` | `GEMINI_API_KEY` |
| cerebras | Cerebras | `https://api.cerebras.ai/v1` | `CEREBRAS_API_KEY` |
| openrouter | OpenRouter | `https://openrouter.ai/api/v1` | `OPENROUTER_API_KEY` |

Models (orden, modo, identificador, nombre_visible, palabra_clave, tools, json, max_tokens_salida, opciones_extra, activo):

| prov | modo | orden | identificador | visible | clave | max | opciones | activo |
|---|---|---|---|---|---|---|---|---|
| groq | RAPIDO | 10 | `openai/gpt-oss-20b` | gpt-oss 20B | ágil | 8000 | `{"reasoning_effort":"low"}` | sí |
| cerebras | RAPIDO | 20 | `gpt-oss-20b` | gpt-oss 20B | ágil | 8000 | `{"reasoning_effort":"low"}` | no |
| gemini | RAPIDO | 30 | (Flash-Lite vigente) | Gemini Flash-Lite | ágil | 8000 | `{}` | no |
| openrouter | RAPIDO | 90 | `openrouter/free` | Modelo libre | respaldo | 4000 | `{}` | sí |
| groq | RAZONAMIENTO | 10 | `openai/gpt-oss-120b` | gpt-oss 120B | analítico | 8000 | `{"reasoning_effort":"low"}` | sí |
| gemini | RAZONAMIENTO | 20 | (Flash vigente) | Gemini Flash | analítico | 8000 | `{}` | no |
| cerebras | RAZONAMIENTO | 30 | `gpt-oss-120b` | gpt-oss 120B | analítico | 8000 | `{"reasoning_effort":"low"}` | no |

All with `soporta_tools=True`, `soporta_json=True`. Gemini and Cerebras rows start inactive: their identifiers must be checked against each provider's `/models` listing and activated from the panel once a key exists. For the Gemini rows use the identifiers `gemini-flash-lite-latest` and `gemini-flash-latest` as placeholders.

- [ ] **Step 5: Add `CACHES` to settings**: if `REDIS_URL` → `django.core.cache.backends.redis.RedisCache` with `LOCATION=os.getenv('REDIS_URL')`; else `LocMemCache`. Add the four `IA_*` defaults.

- [ ] **Step 6: Register `Proveedor`, `ModeloIA`, `UsoIA` (read-only) in `admin.py`.**

- [ ] **Step 7: Run** `pytest ia_gateway/tests/test_modelos.py -v` — Expected: 4 passed.

- [ ] **Step 8: Commit** `feat: crear app ia_gateway con modelos y proveedores iniciales`

---

### Task 2: Adaptador compatible con OpenAI

**Files:**
- Create: `ia_gateway/adaptadores/__init__.py`, `ia_gateway/adaptadores/base.py`, `ia_gateway/adaptadores/openai_compatible.py`, `ia_gateway/tests/test_adaptador.py`

**Interfaces:**
- Produces (`base.py`):
  - `@dataclass RespuestaLLM(texto: str, tool_calls: list[dict], corte_por_longitud: bool, tokens_entrada: int, tokens_salida: int, mensaje_crudo: dict)`
  - `class ErrorProveedor(Exception)` y subclases `LimiteTemporal(espera_s: float)`, `ModeloRetirado`, `ProveedorCaido`, `SolicitudInvalida`, `CredencialInvalida`. Todas guardan el detalle en `str(exc)` solo para el log.
- Produces (`openai_compatible.py`):
  - `class AdaptadorOpenAICompatible` con `completar(self, *, url_base: str, api_key: str, modelo: str, mensajes: list[dict], tools: list[dict] | None, formato_json: bool, max_tokens: int, temperatura: float, opciones: dict, timeout: float) -> RespuestaLLM`
  - `limpiar_mensaje_asistente(mensaje: dict) -> dict`: deja solo `role`, `content`, `tool_calls` (mueve la lógica de `_mensaje_para_historial` de `groq_client.py`).
- Produces (`__init__.py`): `obtener_adaptador(tipo: str) -> AdaptadorOpenAICompatible`; `ValueError` para tipos desconocidos.

- [ ] **Step 1: Write the failing tests** (mock `ia_gateway.adaptadores.openai_compatible.requests.post`):

```python
def test_respuesta_normal_devuelve_texto_y_tokens(post): ...   # 200 con choices[0].message.content="hola", usage 10/5
    assert r.texto == "hola" and r.tokens_entrada == 10 and r.tokens_salida == 5 and not r.corte_por_longitud

def test_finish_reason_length_marca_corte(post): ...           # finish_reason="length"
    assert r.corte_por_longitud

def test_tool_calls_se_devuelven(post): ...                    # message.tool_calls con un item
    assert r.tool_calls[0]["function"]["name"] == "listar_categorias"

def test_envia_tools_json_y_opciones(post): ...
    payload = post.call_args.kwargs["json"]
    assert payload["tool_choice"] == "auto" and payload["response_format"] == {"type": "json_object"}
    assert payload["reasoning_effort"] == "low" and post.call_args.kwargs["timeout"] == 12

@pytest.mark.parametrize("status,cuerpo,error", [
    (429, {"error": {"message": "Please try again in 7.5s"}}, LimiteTemporal),
    (404, {"error": {"message": "model not found"}}, ModeloRetirado),
    (400, {"error": {"message": "The model x has been decommissioned"}}, ModeloRetirado),
    (503, {}, ProveedorCaido),
    (401, {}, CredencialInvalida),
    (403, {}, CredencialInvalida),
    (400, {"error": {"message": "tool schema invalid"}}, SolicitudInvalida),
])
def test_errores_http_se_traducen(post, status, cuerpo, error): ...

def test_espera_de_429_se_lee_del_mensaje(post): ...           # "try again in 7.5s"
    assert exc.value.espera_s == 7.5

def test_timeout_y_conexion_son_proveedor_caido(post): ...     # side_effect requests.Timeout / ConnectionError

def test_200_sin_choices_es_proveedor_caido(post): ...
```

- [ ] **Step 2: Run** `pytest ia_gateway/tests/test_adaptador.py -v` — Expected: FAIL (import error).

- [ ] **Step 3: Implement.** POST to `f"{url_base}/chat/completions"` with `Authorization: Bearer <api_key>`; payload `model, messages, temperature, max_tokens, stream=False, **opciones`; add `tools`+`tool_choice="auto"` only when `tools`; add `response_format` only when `formato_json`. 429 without a parseable wait → `espera_s=30`. No retries inside the adapter (the router decides).

- [ ] **Step 4: Run** the tests — Expected: all pass.

- [ ] **Step 5: Commit** `feat: adaptador compatible con OpenAI para el gateway de IA`

---

### Task 3: Enrutador con cadenas y enfriamiento

**Files:**
- Create: `ia_gateway/enrutador.py`, `ia_gateway/tests/conftest.py`, `ia_gateway/tests/test_enrutador.py`

**Interfaces:**
- Consumes: modelos de Task 1; errores de Task 2.
- Produces:
  - `@dataclass Candidato(modelo: ModeloIA, proveedor: Proveedor, api_key: str)`
  - `cadena(modo: str, *, requiere_tools: bool = False, requiere_json: bool = False) -> list[Candidato]`: modelos `activo=True`, `retirado_en IS NULL`, proveedor activo y con key, que cumplan lo requerido, no enfriados (ni el modelo ni su proveedor), ordenados por `orden`. Para `RAZONAMIENTO` se agrega al final la cadena `RAPIDO` (sin duplicar).
  - `hay_candidatos(modo: str, **requisitos) -> bool`
  - `registrar_fallo(candidato: Candidato, error: ErrorProveedor) -> None`
  - Claves de caché: `ia:enfriado:modelo:<id>`, `ia:enfriado:proveedor:<id>`.
  - Tiempos: `LimiteTemporal` → modelo `max(espera_s, 30)` s; `ProveedorCaido` → proveedor 120 s; `CredencialInvalida` → proveedor 3600 s; `ModeloRetirado` → `retirado_en = timezone.now()` (guardado en BD); `SolicitudInvalida` → modelo 300 s.
  - Toda operación de caché va en `try/except Exception` y, si falla, se ignora (no se enfría ni se consulta).
- Produces (`tests/conftest.py`): fixture `proveedores_prueba` que deja solo dos proveedores activos con key (`monkeypatch.setenv`) y modelos conocidos: `r1`, `r2` (RAPIDO) y `z1` (RAZONAMIENTO); fixture `cache_limpia` (`cache.clear()`); clase `AdaptadorFalso(respuestas: list[RespuestaLLM | Exception])` que registra `llamadas` con `modelo` y `max_tokens`, y fixture `adaptador_falso` que hace `monkeypatch` de `ia_gateway.servicios.obtener_adaptador`.

- [ ] **Step 1: Write the failing tests:**

```python
def test_cadena_rapido_en_orden(proveedores_prueba): assert ids(cadena("RAPIDO")) == ["r1", "r2"]
def test_razonamiento_agrega_rapido_al_final(proveedores_prueba): assert ids(cadena("RAZONAMIENTO")) == ["z1", "r1", "r2"]
def test_cadena_omite_proveedor_sin_key(proveedores_prueba, monkeypatch): ...  # delenv de la key del proveedor de r1
def test_cadena_omite_modelos_sin_tools_si_se_requieren(proveedores_prueba): ...
def test_limite_temporal_enfria_modelo_minimo_30s(proveedores_prueba, cache_limpia): ...  # espera_s=2 -> ttl >= 30 (mock de cache.set)
def test_proveedor_caido_enfria_todos_sus_modelos(proveedores_prueba, cache_limpia): ...
def test_modelo_retirado_no_se_vuelve_a_intentar(proveedores_prueba): ...  # retirado_en no es None y no aparece en cadena
def test_cadena_funciona_si_cache_falla(proveedores_prueba, monkeypatch): ...  # cache.get/set lanzan; cadena devuelve r1, r2
```

- [ ] **Step 2: Run** `pytest ia_gateway/tests/test_enrutador.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** `enrutador.py` and `tests/conftest.py`.
- [ ] **Step 4: Run** — Expected: all pass.
- [ ] **Step 5: Commit** `feat: enrutador de modelos con respaldo y enfriamiento`

---

### Task 4: Tareas y `completar()` con continuación y registro de uso

**Files:**
- Create: `ia_gateway/tareas.py`, `ia_gateway/servicios.py`, `ia_gateway/tests/test_completar.py`

**Interfaces:**
- Produces (`tareas.py`):
  - `@dataclass(frozen=True) Tarea(nombre: str, max_tokens: int, continuaciones: int, requiere_tools: bool, requiere_json: bool, modo_forzado: str | None, timeout_intento: float, timeout_total: float, max_modelos: int | None, temperatura: float)`
  - `TAREAS: dict[str, Tarea]` exactamente:

| nombre | max_tokens | cont. | tools | json | modo_forzado | t. intento | t. total | max_modelos | temp |
|---|---|---|---|---|---|---|---|---|---|
| chat | 1200 | 1 | sí | no | None | 30 | 90 | None | 0.3 |
| accion | 1200 | 0 | sí | no | None | 30 | 90 | None | 0.3 |
| informe | 4000 | 2 | sí | no | RAZONAMIENTO | 60 | 90 | None | 0.3 |
| alerta | 800 | 0 | no | no | RAPIDO | 10 | 15 | 2 | 0.5 |
| captura | 800 | 0 | no | sí | RAPIDO | 30 | 90 | None | 0.0 |

- Produces (`servicios.py`):
  - `class SinRespuestaIA(Exception)`: ningún modelo respondió o se agotó el tiempo total. El llamador usa su respaldo sin IA.
  - `@dataclass ResultadoIA(texto: str, modelo: ModeloIA, continuaciones: int, uso: UsoIA)`
  - `completar(*, tarea: str, mensajes: list[dict], usuario=None, modo: str = "RAPIDO") -> ResultadoIA`
  - Constante `PEDIDO_CONTINUAR = "Continúa exactamente donde quedaste, sin repetir lo ya escrito."`
- Comportamiento de `completar`:
  - Modo efectivo = `tarea.modo_forzado or modo`. Recorre `cadena(...)` limitada a `max_modelos`. Tope por intento = `min(tarea.max_tokens, modelo.max_tokens_salida)`; `timeout = min(tarea.timeout_intento, tiempo restante)`.
  - En `ErrorProveedor`: `registrar_fallo`, agrega `{modelo, resultado: <nombre de la clase>, ms}` a `intentos` y sigue.
  - Si `corte_por_longitud` y quedan continuaciones: agrega el mensaje del asistente y `{"role": "user", "content": PEDIDO_CONTINUAR}` y vuelve a llamar al **mismo** modelo; concatena los textos. Si se acaban las continuaciones y sigue cortado, prueba el siguiente candidato con `max_tokens_salida` mayor; si no hay ninguno, devuelve lo acumulado.
  - Siempre crea un `UsoIA` (resultado `OK` o `ERROR`) antes de devolver o lanzar.

- [ ] **Step 1: Write the failing tests** (usan `adaptador_falso`, `proveedores_prueba`, `cache_limpia`):

```python
def test_devuelve_texto_del_primer_modelo(): assert r.texto == "hola" and r.modelo.identificador == "r1"
def test_pasa_al_siguiente_si_falla(): ...           # [LimiteTemporal(1), ok] -> modelo r2, uso.intentos[0]["resultado"] == "LimiteTemporal"
def test_sin_candidatos_lanza_sin_respuesta(): ...   # y crea UsoIA con resultado ERROR
def test_continuacion_concatena_textos(): ...        # [corte("parte 1 "), ok("parte 2")] -> texto "parte 1 parte 2", continuaciones == 1
def test_alerta_usa_maximo_dos_modelos(): ...        # tres fallos configurados, solo 2 llamadas
def test_tope_de_tokens_respeta_el_modelo(): ...     # tarea informe (4000) con modelo max 2000 -> llamada con 2000
def test_tiempo_total_agotado_lanza_sin_respuesta(monkeypatch): ...  # monotonic simulado que supera timeout_total
def test_captura_pide_formato_json(): ...            # llamada con formato_json=True
```

- [ ] **Step 2: Run** `pytest ia_gateway/tests/test_completar.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** `tareas.py` and `completar` in `servicios.py`, with `time.monotonic()` for the total budget. `servicios.py` must import the adapter factory as `from .adaptadores import obtener_adaptador` (the `adaptador_falso` fixture patches `ia_gateway.servicios.obtener_adaptador`).
- [ ] **Step 4: Run** — Expected: all pass.
- [ ] **Step 5: Commit** `feat: completar con presupuesto por tarea y continuacion`

---

### Task 5: `conversar_con_tools()` y memoria de tools en el ejecutor

**Files:**
- Modify: `ia_gateway/servicios.py`, `agente_financiero/herramientas.py:123-170`
- Create: `ia_gateway/tests/test_conversar.py`
- Test: `agente_financiero/tests.py` (nuevo test del ejecutor)

**Interfaces:**
- Consumes: `completar`'s internals (cadena, registro de uso, adaptador) de Task 4.
- Produces (`servicios.py`):
  - `conversar_con_tools(*, tarea: str, mensajes: list[dict], tools: list[dict], ejecutar_herramienta_fn: Callable[[str, dict], str], usuario, modo: str, al_iniciar_intento: Callable[[], None] | None = None, tools_de_informe: frozenset[str] = frozenset(), al_pasar_a_informe: Callable[[], bool] | None = None, max_vueltas: int = 4) -> ResultadoIA`
  - Reglas: igual que el bucle actual de `groq_client._conversar` (máx. 5 tool calls por vuelta, argumentos > 4000 bytes o no-objeto devuelven `{"error": ...}`, última vuelta sin tools). Cada candidato empieza desde `mensajes` originales; antes de cada candidato se llama `al_iniciar_intento()`. Si el modelo pide una tool de `tools_de_informe` y `al_pasar_a_informe()` devuelve `True`, el tope de tokens de las vueltas restantes pasa a `TAREAS["informe"].max_tokens` (acotado por el modelo); el modelo no cambia.
- Produces (`herramientas.py`): `EjecutorHerramientas` guarda `self._memo: dict[str, str]` con clave `nombre + json.dumps(argumentos, sort_keys=True)`; `ejecutar()` devuelve el resultado memorizado si existe. Nuevo método `reiniciar_tarjetas() -> None` que vacía `self.tarjetas` sin tocar `_memo`.

- [ ] **Step 1: Write the failing tests** in `ia_gateway/tests/test_conversar.py`:

```python
def test_ejecuta_tool_y_devuelve_texto_final(): ...            # [tool_call listar_categorias, ok("listo")]
def test_ultima_vuelta_va_sin_tools(): ...                     # max_vueltas=2, segunda llamada con tools=None
def test_al_fallar_reinicia_desde_mensajes_originales(): ...   # [tool_call, LimiteTemporal, ok] -> 2do modelo recibe mensajes originales; al_iniciar_intento llamado 2 veces
def test_argumentos_invalidos_no_rompen(): ...                 # arguments="{no json" -> la tool recibe error JSON y la conversación termina con texto
def test_pasa_a_informe_sube_tokens_sin_cambiar_modelo(): ...  # tool generar_reporte_descarga, al_pasar_a_informe -> True; siguiente llamada max_tokens == min(4000, modelo)
def test_sin_cupo_de_informe_mantiene_tokens(): ...            # al_pasar_a_informe -> False; tokens siguen en 1200
```

And in `agente_financiero/tests.py`:

```python
def test_ejecutor_memoriza_resultado_entre_intentos(): ...  # misma tool+args dos veces -> crea una sola AccionPendiente
def test_reiniciar_tarjetas_conserva_memo(): ...
```

- [ ] **Step 2: Run** both test files — Expected: FAIL.
- [ ] **Step 3: Implement** `conversar_con_tools` and the executor changes.
- [ ] **Step 4: Run** `pytest ia_gateway agente_financiero -q` — Expected: new tests pass; existing agent tests still pass.
- [ ] **Step 5: Commit** `feat: conversacion con tools en el gateway sin duplicar acciones`

---

### Task 6: Cupos por usuario

**Files:**
- Create: `ia_gateway/cupos.py`, `ia_gateway/tests/test_cupos.py`

**Interfaces:**
- Consumes: `ConfiguracionIA.actual()` y settings `IA_*` de Task 1.
- Produces:
  - `limites() -> dict[str, int]` con claves `chat`, `razonamiento`, `informes`, `reserva` (valor de `ConfiguracionIA` si no es nulo; si no, el de settings).
  - `@dataclass DecisionCupo(permitido: bool, modo_efectivo: str, solo_acciones: bool, razonamiento_agotado: bool)`
  - `cobrar_mensaje(usuario, modo: str) -> DecisionCupo`: cobra 1 de `chat`; si no hay, cobra 1 de `reserva` y devuelve `solo_acciones=True`; si no hay reserva, `permitido=False`. Si `modo == RAZONAMIENTO` y hay mensaje permitido, cobra 1 de `razonamiento`; si no hay, `modo_efectivo=RAPIDO`, `razonamiento_agotado=True`.
  - `cobrar_informe(usuario) -> bool`
  - `restante(usuario) -> dict[str, int]`
  - Clave: `ia:cupo:<usuario_id>:<timezone.localdate().isoformat()>:<clase>`, TTL 26 h, `cache.add` + `cache.incr`. Staff (`is_staff` o `rol == 'ADMIN'`): siempre permitido, nada se cobra, `restante` devuelve los límites completos. Si la caché falla: permitido, sin cobro.

- [ ] **Step 1: Write the failing tests:**

```python
def test_cobra_chat_hasta_el_limite(settings): ...            # IA_CUPO_DIARIO_CHAT=2 -> 2 permitidos sin solo_acciones
def test_sin_chat_usa_reserva_solo_acciones(settings): ...    # chat=1, reserva=1 -> 2do: solo_acciones=True; 3ro: permitido=False
def test_razonamiento_agotado_pasa_a_rapido(settings): ...    # razonamiento=0 -> modo_efectivo RAPIDO, razonamiento_agotado True
def test_cobrar_informe_respeta_limite(settings): ...
def test_staff_no_consume(): ...
def test_configuracion_en_bd_tiene_prioridad(settings): ...   # ConfiguracionIA.cupo_chat=1 sobre settings 100
def test_cupo_se_renueva_con_fecha_local(monkeypatch): ...    # cambiar timezone.localdate -> contadores en cero
def test_cupo_permite_si_cache_falla(monkeypatch): ...
```

- [ ] **Step 2: Run** `pytest ia_gateway/tests/test_cupos.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** `cupos.py`.
- [ ] **Step 4: Run** — Expected: all pass.
- [ ] **Step 5: Commit** `feat: cupos diarios por usuario con reserva para acciones`

---

### Task 7: Integrar el chat del agente

**Files:**
- Create: `agente_financiero/chat_ia.py`, migración en `agente_financiero/migrations/`, migración en `usuarios/migrations/`
- Modify: `agente_financiero/api_views.py`, `agente_financiero/api_urls.py`, `agente_financiero/models.py` (`MensajeChat`), `usuarios/models.py` (`Preferencias`), `agente_financiero/tests.py`

**Interfaces:**
- Consumes: `conversar_con_tools`, `SinRespuestaIA`, `ResultadoIA` (Task 5); `cobrar_mensaje`, `cobrar_informe`, `restante`, `DecisionCupo` (Task 6); `cadena` (Task 3).
- Produces:
  - `MensajeChat.modelo_respuesta = CharField(max_length=120, blank=True, default='')`, formato `"<nombre_visible> · <palabra_clave>"`.
  - `Preferencias.modo_ia = CharField(max_length=15, choices=[('RAPIDO','Rápido'),('RAZONAMIENTO','Razonamiento')], default='RAPIDO')`.
  - `chat_ia.detectar_tarea(pregunta: str) -> str` (`"informe"` si la pregunta contiene, sin distinguir tildes ni mayúsculas, alguna de: `informe`, `reporte`, `analisis`, `resumen del ano`, `resumen anual`, `exporta`; si no, `"chat"`).
  - `chat_ia.TOOLS_RESERVA = frozenset({"listar_categorias", "calcular_capacidad_disponible", "crear_movimiento", "preparar_cambio"})` y `chat_ia.tools_para(solo_acciones: bool) -> list[dict]`.
  - `chat_ia.TOOLS_DE_INFORME = frozenset({"generar_reporte_descarga"})`.
  - `chat_ia.MSG_SISTEMA_RESERVA = "Hoy el usuario agotó su cupo de conversación. Solo puedes registrar o preparar movimientos con las herramientas disponibles. Si pide otra cosa, explícale en una frase que la conversación general se renueva mañana."`
  - `chat_ia.MSG_SIN_CUPO = "Llegaste al límite de consultas de hoy. Mañana se renueva; mientras tanto puedes registrar movimientos desde Ingresos y Egresos."`
  - `chat_ia.etiqueta_modelo(resultado, decision) -> str`: `"<visible> · <clave>"`, y si `decision.razonamiento_agotado`: `"<visible> · razonamiento agotado hoy"`.
  - `POST /api/agente/chat/`: body acepta `modo` (`RAPIDO`/`RAZONAMIENTO`; si es válido se guarda en `Preferencias.modo_ia`; si falta, se usa la preferencia). Respuesta agrega `"modelo": "<etiqueta>"`. `GET` del historial agrega `modelo_respuesta`.
  - `GET /api/agente/modos/` (name `agente_modos`): `{"ok": true, "modo_actual": "RAPIDO", "modos": [{"id": "RAPIDO", "etiqueta": "Rápido", "modelo": "gpt-oss 20B", "palabra_clave": "ágil", "agotado": false}, {"id": "RAZONAMIENTO", ...}], "cupo": restante(usuario)}`; `modelo`/`palabra_clave` del primer candidato de `cadena(modo, requiere_tools=True)`, o `null` si no hay.
  - Se eliminan `consumir_cupo_diario`, `_clave_cupo` y `MSG_CUPO_DIARIO` de `api_views.py`.
- Flujo del POST (en este orden): validar body → `cobrar_mensaje` → si `not permitido`: respaldo sin IA con `MSG_SIN_CUPO` (HTTP 200, `ok: true`) → tarea = `"accion"` si `solo_acciones`, si no `detectar_tarea(pregunta)`; si es `"informe"` y `cobrar_informe` devuelve `False`, la tarea pasa a `"chat"` → construir prompt (si `solo_acciones`, agregar `MSG_SISTEMA_RESERVA` como mensaje `system` al final) → `conversar_con_tools(..., tools=tools_para(decision.solo_acciones), al_iniciar_intento=ejecutor.reiniciar_tarjetas, tools_de_informe=TOOLS_DE_INFORME, al_pasar_a_informe=lambda: cobrar_informe(usuario), modo=decision.modo_efectivo)` → en `SinRespuestaIA`, el respaldo actual (`detectar_y_ensamblar_bloques(..., respuesta_llm=None)` y tarjetas si las hay) → guardar `MensajeChat` con `modelo_respuesta`.

- [ ] **Step 1: Write the failing tests** in `agente_financiero/tests.py` (patch `agente_financiero.api_views.conversar_con_tools`):

```python
def test_chat_guarda_modelo_respuesta(): ...           # ResultadoIA con modelo visible "gpt-oss 20B", clave "ágil" -> MensajeChat.modelo_respuesta == "gpt-oss 20B · ágil"
def test_chat_respeta_y_guarda_modo(): ...             # POST modo=RAZONAMIENTO -> conversar recibe modo RAZONAMIENTO y Preferencias.modo_ia queda RAZONAMIENTO
def test_chat_en_reserva_restringe_tools(settings): ...# IA_CUPO_DIARIO_CHAT=0 -> tarea "accion", tools solo TOOLS_RESERVA, mensaje system de reserva
def test_chat_sin_cupo_responde_sin_ia(settings): ...  # chat=0 y reserva=0 -> 200, respuesta contiene "límite de consultas", conversar no se llama
def test_chat_sin_proveedores_usa_respaldo(): ...       # conversar lanza SinRespuestaIA -> 200 con bloques de respaldo
def test_informe_detectado_cobra_informe(): ...         # "hazme un informe del mes" -> tarea "informe"
def test_endpoint_modos_devuelve_cupo_y_modelos(): ...
def test_detectar_tarea_sin_tildes(): assert detectar_tarea("Hazme un ANÁLISIS") == "informe"
```

Update the existing tests that patch `preguntar_a_groq` to patch `conversar_con_tools` returning a `ResultadoIA` (use a small factory in the test module) or raising `SinRespuestaIA` where they raised `GroqError`.

- [ ] **Step 2: Run** `pytest agente_financiero -q` — Expected: new tests FAIL.
- [ ] **Step 3: Implement** the migrations, `chat_ia.py`, the view changes and the `modos` endpoint.
- [ ] **Step 4: Run** `pytest agente_financiero ia_gateway -q` — Expected: all pass.
- [ ] **Step 5: Commit** `feat: chat del agente con gateway de IA, modos y cupos`

---

### Task 8: Alertas y captura bancaria por el gateway; retirar Groq directo

**Files:**
- Modify: `agente_financiero/alertas_service.py:1-30,178-226`, `captura_bancaria/parsers/ia.py:20-84,128-150`, `agente_financiero/tests.py` (tests de alertas y de `groq_client`), `captura_bancaria/tests/test_ia.py`, `gastu_django/settings.py`, `.env.example`, `Agent.md`
- Delete: `agente_financiero/groq_client.py`

**Interfaces:**
- Consumes: `completar`, `SinRespuestaIA` (Task 4); `hay_candidatos` (Task 3).
- Produces:
  - `generar_alertas(usuario)` llama `completar(tarea="alerta", mensajes=..., usuario=usuario)`; `SinRespuestaIA`, `json.JSONDecodeError` o una lista inválida → `_alertas_fallback(situaciones)`. Se eliminan `GROQ_MODEL`, `GROQ_API_URL` y el uso de `requests` del módulo.
  - `captura_bancaria/parsers/ia.py`: `_llamar_groq` se reemplaza por `_llamar_ia(asunto: str, texto: str) -> dict` (usa `completar(tarea="captura", ...)` y `json.loads` del texto). `ia_disponible()` = `CAPTURA_USAR_IA` y `hay_candidatos("RAPIDO", requiere_json=True)`. `parsear_con_ia` mantiene su contrato: cualquier excepción → `None` (y el correo queda `IGNORADO` como hoy). El `autorizador_ia` por buzón no cambia.
  - Settings: se eliminan `GROQ_MODEL`, `GROQ_MODEL_RESPALDO`, `GROQ_REASONING_EFFORT`, `GROQ_MODEL_CAPTURA` y `AGENTE_MAX_MENSAJES_DIA`. `GROQ_API_KEY` se conserva (la lee el proveedor por nombre).
  - `.env.example`: bloque "Gateway de IA" con `GROQ_API_KEY`, `GEMINI_API_KEY`, `CEREBRAS_API_KEY`, `OPENROUTER_API_KEY` vacías y los cuatro `IA_*` comentados con sus valores por defecto.
  - `Agent.md`: la sección 15 describe el gateway (app, tareas, modos, cupos, panel) en lugar de `groq_client.py`; el stack nombra los cuatro proveedores.

- [ ] **Step 1: Rewrite the alert tests** to patch `agente_financiero.alertas_service.completar`: (a) devuelve un `ResultadoIA` con JSON válido → alertas con IA; (b) lanza `SinRespuestaIA` → fallback; (c) devuelve texto no-JSON → fallback. Delete the tests that exercise `groq_client` directly (their behavior now lives in `ia_gateway/tests`).
- [ ] **Step 2: Rewrite `captura_bancaria/tests/test_ia.py`** to patch `captura_bancaria.parsers.ia._llamar_ia` / `completar` instead of `requests.post` / `_llamar_groq`, keeping every existing scenario.
- [ ] **Step 3: Run** `pytest agente_financiero captura_bancaria -q` — Expected: the rewritten tests FAIL.
- [ ] **Step 4: Implement** the changes, delete `groq_client.py`, clean settings, update `.env.example` and `Agent.md`.
- [ ] **Step 5: Run** `grep -rn "groq_client\|GROQ_MODEL\|api.groq.com" --include=*.py .` (excluding `.venv` and `ia_gateway/migrations`) — Expected: no matches.
- [ ] **Step 6: Run** `pytest -q` — Expected: full suite passes.
- [ ] **Step 7: Commit** `refactor: alertas y captura usan el gateway de IA y se retira groq_client`

---

### Task 9: Selector de modo y etiqueta del modelo en el chat

**Files:**
- Modify: `agente_financiero/templates/agente_financiero/agente_financiero.html` (composer), `agente_financiero/static/js/agente_financiero.js` (carga de modos, envío de `modo`, etiqueta), el CSS del agente que usa la plantilla (localizar con `grep -n "css" agente_financiero/templates/agente_financiero/agente_financiero.html`)

**Interfaces:**
- Consumes: `GET /api/agente/modos/`, campo `modo` en el POST, `modelo` en la respuesta y `modelo_respuesta` en el historial (Task 7).
- Produces: control `#selector-modo-ia` (botón con el modo actual y menú con las dos opciones: etiqueta en negrita y debajo `"<modelo> · <palabra_clave>"`; si `agotado`, la nota `agotado hoy`). Bajo cada respuesta del bot, línea `.gastu-modelo-respuesta` con `Respondió <modelo_respuesta>` cuando exista.

- [ ] **Step 1: Implement** the composer control (accesible con teclado: `aria-haspopup`, `aria-expanded`, opciones con `role="menuitemradio"`), the JS (`cargarModos()` al iniciar, guarda la selección en memoria y la envía en cada POST; pinta la etiqueta en mensajes nuevos y del historial) and the styles, following the existing composer and the responsive rules of the agent (360-768 px).
- [ ] **Step 2: Verify in the browser** (`python manage.py runserver` con un usuario de prueba y un proveedor con key): el selector muestra ambos modos con su modelo; cambiar a Razonamiento y enviar guarda el modo (recargar mantiene la selección); la respuesta muestra "Respondió ..."; sin cupo de razonamiento (`IA_CUPO_DIARIO_RAZONAMIENTO=0`) aparece "agotado hoy"; en 360 px el control no desborda.
- [ ] **Step 3: Run** `pytest agente_financiero -q` — Expected: pass.
- [ ] **Step 4: Commit** `feat: selector de modo rapido o razonamiento en el chat`

---

### Task 10: Sección IA en el panel de administración

**Files:**
- Create: `panel_admin/views_ia.py`, `panel_admin/templates/panel_admin/ia.html`, `panel_admin/static/panel_admin/js/ia.js`, `panel_admin/tests_ia.py`
- Modify: `panel_admin/urls.py`, `panel_admin/templates/panel_admin/base_admin.html` (enlace en la navegación), `ia_gateway/servicios.py` (`probar_proveedor`)

**Interfaces:**
- Consumes: modelos (Task 1), `cadena`/claves de enfriamiento (Task 3), `ConfiguracionIA` (Task 1), `completar` internals (Task 4).
- Produces:
  - `ia_gateway.servicios.probar_proveedor(proveedor: Proveedor) -> tuple[bool, str]`: llama al primer modelo activo del proveedor con `[{"role":"user","content":"Responde solo: ok"}]`, `max_tokens=20`, timeout 15 s; devuelve `(True, "Respondió <modelo>")` o `(False, <clase del error>)`, sin exponer la key.
  - Vistas (todas con `@admin_required` de `panel_admin.views`):
    - `GET admin-panel/ia/` (`panel_admin:ia`): proveedores con estado (`activo`, `sin key`, `enfriado`, `credencial inválida`), modelos agrupados por modo en orden (con marca "retirado" y fecha), uso de hoy y de 7 días por modelo y resultado, porcentaje de `RESPALDO_SIN_IA`/`ERROR`, top 5 usuarios por llamadas de hoy, y el formulario de cupos.
    - `POST admin-panel/ia/proveedores/<id>/toggle/` (`ia_toggle_proveedor`), `POST admin-panel/ia/proveedores/<id>/probar/` (`ia_probar_proveedor`) → JSON `{ok, detalle}`.
    - `POST admin-panel/ia/modelos/<id>/editar/` (`ia_editar_modelo`): `nombre_visible`, `palabra_clave`, `max_tokens_salida` (1..32000), `opciones_extra` (JSON objeto válido), `activo`; reactivar un retirado limpia `retirado_en`.
    - `POST admin-panel/ia/modelos/crear/` (`ia_crear_modelo`) y `POST admin-panel/ia/modelos/orden/` (`ia_ordenar_modelos`, body `{"modo": "...", "ids": [...]}` → reasigna `orden` de 10 en 10).
    - `POST admin-panel/ia/cupos/` (`ia_guardar_cupos`): enteros >= 0 o vacío (vacío = usar settings).
  - Todas las respuestas JSON siguen `{ok: true, ...}` / `{ok: false, errors: {...}}` con status 400.

- [ ] **Step 1: Write the failing tests** in `panel_admin/tests_ia.py`:

```python
def test_panel_ia_solo_staff(client, usuario_normal): ...       # redirige a dashboard
def test_panel_ia_lista_proveedores_y_modelos(client_admin): ...
def test_panel_no_muestra_valores_de_key(client_admin, monkeypatch): ...  # setenv GROQ_API_KEY="secreto-123" -> "secreto-123" not in response
def test_editar_modelo_valida_opciones_json(client_admin): ...  # opciones_extra="[1]" -> 400
def test_reactivar_modelo_retirado_limpia_fecha(client_admin): ...
def test_ordenar_modelos_reasigna_orden(client_admin): ...
def test_guardar_cupos_vacio_usa_settings(client_admin): ...
def test_probar_proveedor_devuelve_resultado(client_admin, monkeypatch): ...  # patch probar_proveedor
```

- [ ] **Step 2: Run** `pytest panel_admin/tests_ia.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** views, URLs, template (extends `panel_admin/base_admin.html`, same table, badge and modal patterns as `categorias.html`) and `ia.js` (uses `GastuAlerts` for confirmations and results).
- [ ] **Step 4: Run** `pytest panel_admin -q` — Expected: pass.
- [ ] **Step 5: Verify in the browser**: toggle a provider, edit a model, reorder, save quotas, "Probar" shows the result.
- [ ] **Step 6: Commit** `feat: seccion de IA en el panel de administracion`

---

### Task 11: Comandos de prueba de proveedores y limpieza de uso

**Files:**
- Create: `ia_gateway/management/__init__.py`, `ia_gateway/management/commands/__init__.py`, `ia_gateway/management/commands/probar_proveedores_ia.py`, `ia_gateway/management/commands/purgar_uso_ia.py`, `ia_gateway/tests/test_comandos.py`

**Interfaces:**
- Consumes: `probar_proveedor` (Task 10), `UsoIA` (Task 1), adaptador (Task 2).
- Produces:
  - `python manage.py probar_proveedores_ia [--tools]`: por cada proveedor activo con key, imprime `slug: OK <modelo>` o `slug: FALLA <clase>`. Con `--tools`, además pide a cada modelo activo usar una tool `sumar(a, b)` y verifica que devuelva `tool_calls` estructurados (prueba de contrato); imprime `modelo: tools OK` o `modelo: tools FALLA`. Sale con código 1 si algún proveedor falla.
  - `python manage.py purgar_uso_ia [--dias 90]`: borra `UsoIA` con `creado_en` anterior a hoy menos `dias`; imprime cuántos borró.

- [ ] **Step 1: Write the failing tests:**

```python
def test_purgar_borra_solo_lo_viejo(): ...          # 1 registro de hace 100 días, 1 de hoy -> queda 1, salida "Borrados: 1"
def test_probar_reporta_falla_con_codigo_1(monkeypatch): ...  # probar_proveedor -> (False, "ProveedorCaido") -> SystemExit 1
```

- [ ] **Step 2: Run** `pytest ia_gateway/tests/test_comandos.py -v` — Expected: FAIL.
- [ ] **Step 3: Implement** both commands.
- [ ] **Step 4: Run** `pytest -q` — Expected: full suite passes.
- [ ] **Step 5: Run manually** `python manage.py probar_proveedores_ia --tools` with the real keys in `.env` and activate in the panel only the models that pass.
- [ ] **Step 6: Commit** `feat: comandos para probar proveedores y purgar uso de IA`

---

## Despliegue (después de fusionar)

1. Agregar en el `.env` de la VM las keys de los proveedores nuevos que se vayan a usar.
2. `git pull && docker compose up -d --build web` (las migraciones corren al arrancar).
3. `docker exec gastu_web python manage.py probar_proveedores_ia --tools` y activar en el panel los modelos que pasen.
4. Programar `purgar_uso_ia` en el cron del sistema de la VM (una vez al día).
