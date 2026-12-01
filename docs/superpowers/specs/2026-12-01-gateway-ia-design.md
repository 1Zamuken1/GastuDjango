# Gateway de IA de Gastu — Diseño

Fecha: 2026-12-01
Estado: listo para aprobación (incluye la revisión del constructor)

## 1. Intención y por qué

Gastu usa IA en tres lugares y todos llaman directo a Groq:

| Lugar | Archivo | Uso |
|---|---|---|
| Chat del agente GASTU | `agente_financiero/groq_client.py` (`preguntar_a_groq`) | Conversación con tool calling en varias vueltas |
| Alertas diarias | `agente_financiero/alertas_service.py` (`generar_alertas`) | Redactar alertas; ya tiene fallback sin IA |
| Captura bancaria | `captura_bancaria/parsers/ia.py` (`_llamar_groq`) | Extraer un movimiento de un correo, salida JSON |

Groq es gratis pero retira y cambia modelos seguido, y cada retiro deja el agente sin responder hasta que alguien edita el `.env` y redespliega.

Lo que quiere el dueño del producto:

1. **El usuario nunca se queda sin IA.** Si pide una consulta, registrar un movimiento o un informe, siempre recibe respuesta.
2. **Las respuestas largas salen completas.** Un informe no puede cortarse por límite de tokens.
3. **Elección simple para el estudiante.** Un selector "Rápido / Razonamiento", no nombres técnicos de modelos. Se muestra el nombre del modelo y una palabra clave como dato secundario.
4. **Control para el administrador** desde el panel web: proveedores, modelos, orden y estado, sin tocar el `.env` ni redesplegar.
5. **Límites de uso por usuario**, preparados para cuando haya muchos estudiantes (hoy el único usuario activo es el administrador).

## 2. Objetivos, no objetivos y anti-objetivos

**Objetivos**
- Un único punto (`ia_gateway`) por donde pasa toda llamada a un LLM.
- Varios proveedores gratuitos con respaldo automático entre ellos.
- Modos "Rápido" y "Razonamiento" con cadenas de modelos configurables.
- Presupuesto de tokens por tipo de tarea y continuación cuando una respuesta se corta.
- Cupos por usuario configurables, con prioridad de las acciones sobre la conversación.
- Panel de administración de proveedores y modelos dentro de `panel_admin`.
- Registro de uso para cupos, métricas y diagnóstico.

**No objetivos**
- Pagar proveedores. Todo apunta a planes gratuitos; un proveedor pago debe poder agregarse como un adaptador más, pero no se configura ahora.
- Streaming de respuestas al navegador.
- Que el estudiante elija proveedor o modelo concreto.
- Cambiar los prompts, las tools o los bloques visuales del agente.

**Anti-objetivos (sería un fracaso aunque funcione)**
- Que un fallo de proveedor a mitad de una acción registre el movimiento dos veces.
- Que el usuario vea mensajes técnicos del proveedor (códigos HTTP, nombres de error).
- Que un estudiante agote en minutos la cuota gratuita compartida de todos.
- Que agregar o quitar un modelo requiera redesplegar.
- Guardar API keys en la base de datos o mostrarlas en el panel.

## 3. Restricciones

- Django 5.2, FBV, lógica en `services.py`, sin emojis, commits en español (ver `Agent.md`).
- Producción: una VM gratuita de Oracle Cloud con Docker Compose (web con Daphne, PostgreSQL, Redis, Nginx). No agregar servicios nuevos.
- Redis ya existe en producción (`REDIS_URL`). Hoy **no hay `CACHES` configurado**: Django usa `LocMemCache`, así que el cupo diario actual (`consumir_cupo_diario` en `api_views.py`) vive en la memoria de cada proceso. El gateway necesita estado compartido.
- Los planes gratuitos limitan por cuenta del proveedor, no por usuario de Gastu. Los números cambian; no se pueden codificar como constantes.
- Las API keys viven solo en variables de entorno.
- `AccionPendiente` ya exige confirmación humana antes de aplicar cambios; se mantiene como protección contra duplicados.

## 4. Enfoques considerados

| Enfoque | Qué es | Trade-off | Decisión |
|---|---|---|---|
| **A. Gateway propio en Django con adaptadores** | App `ia_gateway` con reglas de producto propias y una interfaz de adaptador hacia los proveedores | Más código propio, pero el enrutamiento es pequeño porque los proveedores hablan el formato de OpenAI | **Elegido** |
| B. Django + LiteLLM como librería | `litellm.Router` hace reintentos y respaldo | Dependencia pesada que cambia seguido; oculta diferencias de tool calling; las reglas de producto se escriben igual | Descartado |
| C. LiteLLM Proxy como servicio | Contenedor aparte con su panel y keys virtuales | Más memoria y otra base de datos en una VM gratuita; cupos por key y no por estudiante; panel separado | Descartado hoy. Puede volver como un adaptador más |

**Por qué A:** las reglas importantes (nunca sin respuesta, modos, informes completos, cupos por estudiante, prioridad de acciones) son del producto y habría que escribirlas en Django con cualquier enfoque. Lo que debe ser intercambiable es el transporte hacia el proveedor, y eso lo resuelve la capa de adaptadores. Migrar luego a C no exige rehacer nada: el proxy sería un adaptador.

## 5. Arquitectura

```
agente_financiero (chat, alertas)      captura_bancaria
            \                              /
             v                            v
   ia_gateway.servicios.completar(tarea, modo, usuario, mensajes, tools, formato)
             |
             |  reglas de producto
             |   - cupo del usuario y prioridad de la tarea
             |   - cadena de modelos del modo
             |   - modelos en enfriamiento (Redis)
             |   - presupuesto de tokens de la tarea
             |   - continuación si la respuesta se corta
             |   - registro de uso
             v
   ia_gateway.adaptadores.<tipo>.completar(modelo, mensajes, tools, opciones)
             |
             v
   Groq | Gemini | Cerebras | OpenRouter   (todos con /chat/completions compatible con OpenAI)
```

### 5.1 App nueva: `ia_gateway`

```
ia_gateway/
├── models.py        Proveedor, ModeloIA, UsoIA
├── adaptadores/
│   ├── base.py      Interfaz y tipos de error comunes
│   └── openai_compatible.py
├── enrutador.py     Recorre la cadena, enfriamiento, clasificación de errores
├── cupos.py         Cupos por usuario en Redis
├── servicios.py     completar() y conversar_con_tools(): la API pública
├── tareas.py        Catálogo de tareas y sus presupuestos
├── admin.py
├── tests/
└── migrations/      Incluye una migración de datos con proveedores y modelos iniciales
```

### 5.2 Modelos

**Proveedor**
- `nombre` (Groq, Gemini, Cerebras, OpenRouter), `slug` único.
- `tipo_adaptador` (hoy solo `openai_compatible`).
- `url_base` (por ejemplo `https://api.groq.com/openai/v1`).
- `variable_api_key`: **nombre** de la variable de entorno (`GROQ_API_KEY`, `GEMINI_API_KEY`...). Nunca el valor.
- `activo`, `fecha_creacion`.
- Un proveedor sin su variable de entorno definida se trata como inactivo y el panel lo muestra así.

**ModeloIA**
- `proveedor` (FK), `identificador` (el nombre que espera la API, por ejemplo `openai/gpt-oss-120b`).
- `nombre_visible` ("gpt-oss 120B") y `palabra_clave` ("analítico", "ágil").
- `modo`: `RAPIDO` o `RAZONAMIENTO`.
- `orden` dentro de su modo.
- `soporta_tools`, `soporta_json`.
- `max_tokens_salida`: tope que acepta el modelo.
- `opciones_extra` (JSON): parámetros propios del modelo, por ejemplo `{"reasoning_effort": "low"}` para gpt-oss. Reemplaza el `if modelo.startswith("openai/gpt-oss")` actual.
- `activo`, `retirado_en` (se marca solo cuando el proveedor responde que el modelo no existe o fue retirado).

**UsoIA** (un registro por llamada al gateway, no por intento)
- `usuario` (FK, nulo para la captura sin usuario resuelto), `tarea`, `modo_pedido`.
- `modelo` (FK nulo), `proveedor` (FK nulo): el que respondió.
- `intentos`: lista JSON de `{modelo, resultado, ms}` con cada intento fallido.
- `tokens_entrada`, `tokens_salida`, `continuaciones`.
- `resultado`: `OK`, `RESPALDO_SIN_IA`, `SIN_CUPO`, `ERROR`.
- `duracion_ms`, `creado_en`.
- Se conserva 90 días; un comando de gestión borra lo más viejo.

Todos heredan de `ModeloBase` cuando aplique, campos en snake_case.

### 5.3 Adaptadores

Interfaz:

```python
class Adaptador:
    def completar(self, *, modelo, mensajes, tools=None, formato_json=False,
                  max_tokens, opciones) -> RespuestaLLM: ...

@dataclass
class RespuestaLLM:
    texto: str
    tool_calls: list      # formato OpenAI normalizado
    corte_por_longitud: bool   # finish_reason == "length"
    tokens_entrada: int
    tokens_salida: int
    mensaje_crudo: dict   # para reinyectar en la conversación
```

Errores que el adaptador traduce (el resto del sistema no ve códigos HTTP):

| Error | Cuándo | Qué hace el enrutador |
|---|---|---|
| `LimiteTemporal(espera_s)` | 429 | Enfría el modelo `espera_s` (mínimo 30 s) y pasa al siguiente |
| `ModeloRetirado` | 404, 410, o 400 con "decommission" / "not found" del modelo | Marca `retirado_en`, lo saca de la cadena y pasa al siguiente |
| `ProveedorCaido` | 5xx, error de conexión, timeout | Enfría el **proveedor** 2 minutos y pasa al siguiente |
| `SolicitudInvalida` | Otros 4xx | No reintenta con el mismo modelo; prueba el siguiente una vez (puede ser incompatibilidad de tools) y registra el detalle en el log |
| `CredencialInvalida` | 401, 403 | Desactiva el proveedor en memoria compartida 1 hora y avisa en el log |

`openai_compatible` cubre los cuatro proveedores iniciales. Diferencias por proveedor (campos de razonamiento que no se deben reinyectar, nombres de parámetros) se resuelven con `opciones_extra` y una función de limpieza del mensaje, como hace hoy `_mensaje_para_historial`.

Timeouts: 30 s por intento para chat y captura, 60 s para tareas de informe. Tiempo total máximo por solicitud del usuario: 90 s; al superarlo se responde con el respaldo sin IA.

**Alertas:** se generan dentro de la carga del dashboard (`AlertasView`, cada 6 h aproximadamente), así que su tarea tiene reglas propias: como máximo 2 modelos, 10 s por intento y 15 s en total; después, `_alertas_fallback`.

### 5.4 Tareas y presupuestos (`tareas.py`)

| Tarea | Usada por | Modo | `max_tokens` inicial | Continuaciones | Requiere |
|---|---|---|---|---|---|
| `chat` | Chat | el del usuario | 1200 | 1 | tools |
| `accion` | Chat, cuando hay tools de escritura (`crear_movimiento`, `preparar_cambio`) | el del usuario | 1200 | 0 | tools |
| `informe` | Chat, cuando se usa `generar_reporte_descarga` o la pregunta pide un análisis largo | fuerza `RAZONAMIENTO` | 4000 | 2 | tools |
| `alerta` | Alertas diarias | `RAPIDO` | 800 | 0 | — |
| `captura` | Captura bancaria | `RAPIDO` | 800 | 0 | JSON |

- El tope efectivo es `min(max_tokens de la tarea, max_tokens_salida del modelo)`.
- **Continuación:** si el modelo corta por longitud y la tarea admite continuaciones, el gateway agrega la respuesta parcial y pide "continúa exactamente donde quedaste", y une los textos. Si no quedan continuaciones o el modelo no puede seguir, reintenta la tarea completa con el siguiente modelo de mayor `max_tokens_salida` del modo `RAZONAMIENTO`.
- Cómo se detecta `informe` en el chat: el agente lo decide antes de llamar al gateway con una regla simple (palabras como "informe", "reporte", "análisis", "resumen del año"). La regla vive en `agente_financiero`, no en el gateway.
- **Si la conversación pasa a informe a mitad de camino** (el modelo pide `generar_reporte_descarga` estando en `chat`): se sigue con el **mismo modelo** y solo se sube el tope de tokens de las vueltas restantes al de `informe` (acotado por `max_tokens_salida`). No se reinicia la conversación ni se cambia de cadena, para no repetir tools ni duplicar tarjetas de descarga. Se cobra una unidad de la clase informes en ese momento (ver 5.6).

### 5.5 Enrutador y cadenas

- Cadena de `RAPIDO`: modelos activos con `modo=RAPIDO` ordenados por `orden`.
- Cadena de `RAZONAMIENTO`: los suyos y, si todos fallan, la de `RAPIDO` como respaldo.
- Se saltan los modelos que no soportan lo que pide la tarea (tools o JSON), los retirados, los enfriados y los de proveedores inactivos o sin key.
- Estado compartido en Redis con prefijo `ia:`: `ia:enfriado:modelo:<id>`, `ia:enfriado:proveedor:<id>`, con TTL. Si Redis no responde, el enrutador sigue sin enfriamiento (no bloquea la respuesta).
- **Conversaciones con tools:** si un modelo falla a mitad de una conversación con tools, el siguiente modelo recibe la conversación desde el inicio, no los resultados parciales de tools ya ejecutadas. Para no duplicar efectos, la protección se limita a **la misma solicitud HTTP**: el `EjecutorHerramientas` guarda en memoria el resultado de cada tool ya ejecutada (clave: nombre de la tool + argumentos normalizados). Si el siguiente modelo pide la misma tool con los mismos argumentos, se devuelve el resultado guardado sin ejecutarla de nuevo, así que no se crea una segunda `AccionPendiente`. Las tarjetas de un intento fallido se descartan y solo se muestran las del intento que respondió. No hay ventana de tiempo entre solicitudes distintas: dos movimientos idénticos pedidos a propósito en mensajes distintos se registran los dos. Se mantiene `acciones.reemplazar_pendientes` como está.

### 5.6 Cupos por usuario (`cupos.py`)

- Configuración en `settings` (y editable en el panel como valores en la base de datos, con `settings` como valor por defecto):
  - `IA_CUPO_DIARIO_CHAT` (por defecto 100), `IA_CUPO_DIARIO_RAZONAMIENTO` (por defecto 30), `IA_CUPO_DIARIO_INFORMES` (por defecto 10), `IA_RESERVA_ACCIONES` (por defecto 20).
- Contadores en Redis por usuario y día (`ia:cupo:<usuario>:<fecha>:<clase>`), reemplazando `consumir_cupo_diario` y su `LocMemCache`.
- **Unidad de cupo:** un mensaje del usuario al chat. Se cobra **antes** de llamar al modelo y no se devuelve si la respuesta falla (protege la cuota compartida frente a reintentos).
- **Qué se cobra en cada mensaje:**
  - Siempre 1 de `chat`.
  - Además 1 de `razonamiento` si el modo pedido es Razonamiento. Si no queda cupo de razonamiento, el mensaje se atiende con la cadena `RAPIDO` y se indica en la palabra clave ("rápido · razonamiento agotado hoy").
  - Además 1 de `informes` cuando el mensaje se trata como informe (desde el inicio o a mitad de camino). Si no queda cupo de informes, se atiende igual con el tope de tokens de `chat` y una nota de que el informe completo se renueva mañana.
- **Reserva para acciones:** cuando se agota el cupo de `chat`, el usuario tiene `IA_RESERVA_ACCIONES` mensajes más ese día. En esos mensajes el gateway recibe **solo las tools de escritura y las de consulta que necesitan** (`listar_categorias`, `calcular_capacidad_disponible`, `crear_movimiento`, `preparar_cambio`), y el prompt indica que solo puede registrar o preparar movimientos y que la conversación general se renueva mañana. La tarea es `accion`.
- **Sin reserva:** respaldo sin IA (5.7) y un mensaje claro de cuándo se renueva. El usuario puede registrar movimientos desde los formularios normales.
- Los staff no tienen cupo.
- Se mantienen los límites por minuto actuales de `django-ratelimit` (15/min por usuario, 30/min por IP).
- Las alertas y la captura no consumen cupo del usuario.

### 5.7 Respaldo sin IA

Si toda la cadena falla, se agota el tiempo total o el usuario no tiene cupo:
- **Chat / informe:** `detectar_y_ensamblar_bloques(usuario, pregunta, respuesta_llm=None)`, que ya existe, más un texto fijo. Si había tarjetas de acción preparadas, se muestran.
- **Alertas:** `_alertas_fallback`, que ya existe.
- **Captura:** se mantiene el comportamiento actual: `parsear_con_ia` devuelve `None` y `procesar_correo` marca el correo como `IGNORADO`. No se crea un estado nuevo. La captura sigue usando su cupo por buzón (`consumir_cupo_ia`), no el del usuario.

El usuario nunca ve "no disponible" sin algo útil al lado.

### 5.8 Selector en el chat

- Control "Rápido / Razonamiento" en el composer, junto a enviar. Cada opción muestra el `nombre_visible` y la `palabra_clave` del primer modelo disponible de su cadena.
- La preferencia se guarda por usuario (campo nuevo en el modelo de usuario o en las preferencias existentes; ver decisiones del constructor).
- Empieza en "Rápido".
- Debajo de cada respuesta: "Respondió <nombre_visible> · <palabra_clave>" del modelo que **realmente** respondió. Se guarda en un campo nuevo de `MensajeChat` (`modelo_respuesta`), no en `procedencia`, que ya se usa para el bloque de procedencia de las cifras.
- Endpoint nuevo `GET /api/agente/modos/` con los dos modos, su modelo actual y el cupo restante del usuario (chat, razonamiento, informes, reserva).
- Si no queda cupo de razonamiento, la opción sigue visible con la nota "agotado hoy" y, si se elige, responde la cadena Rápida.
- El `POST` del chat acepta `modo`.

```
┌──────────────────────────────────────────────┐
│ Pregúntale a GASTU...                        │
│ [ Rápido ▾ ]                          ( ➤ )  │
└──────────────────────────────────────────────┘
   ● Rápido         gpt-oss 20B · ágil
   ○ Razonamiento   gpt-oss 120B · analítico

  ...respuesta...
  Respondió Gemini Flash · ágil
```

### 5.9 Panel de administración

Sección nueva "IA" en `panel_admin`, con el mismo layout y `GastuAlerts`:
- **Proveedores:** nombre, URL, variable de key, estado (activo, sin key, enfriado, credencial inválida), botón "Probar" que hace una llamada mínima.
- **Modelos:** por modo, en orden; activar, desactivar, reordenar, editar `nombre_visible`, `palabra_clave`, `max_tokens_salida`, `opciones_extra`; marca visible de "retirado" con la fecha.
- **Uso:** llamadas de hoy y de los últimos 7 días por modelo y resultado, porcentaje de respaldos y fallos, top de usuarios por consumo.
- **Cupos:** los valores de la sección 5.6.
- Solo staff.

## 6. Migración desde el código actual

1. Crear `ia_gateway` con modelos, adaptador, enrutador, cupos y la migración de datos inicial.
2. Configurar `CACHES` con Redis cuando exista `REDIS_URL` (en desarrollo, `LocMemCache`).
3. Cambiar `agente_financiero/api_views.py` para usar `ia_gateway.servicios.conversar_con_tools` y mover el cupo diario a `ia_gateway.cupos`.
4. Cambiar `alertas_service.py` y `captura_bancaria/parsers/ia.py` para usar `ia_gateway.servicios.completar`.
5. Borrar `groq_client.py` y las variables `GROQ_MODEL*` de `settings` cuando nada las use; documentar las variables nuevas (`GEMINI_API_KEY`, `CEREBRAS_API_KEY`, `OPENROUTER_API_KEY`) en `.env.example` y `Agent.md`.
6. Selector en el chat y campo `modelo_respuesta`.
7. Panel de administración.

Datos iniciales (ajustables desde el panel; verificar nombres vigentes al implementar):
- `RAPIDO`: Groq `openai/gpt-oss-20b`, Gemini Flash-Lite vigente, Cerebras `gpt-oss-20b` si está disponible, OpenRouter `openrouter/free`.
- `RAZONAMIENTO`: Groq `openai/gpt-oss-120b`, Gemini Flash vigente, Cerebras `gpt-oss-120b`.

## 7. Pruebas

- **Unitarias del enrutador** con un adaptador falso: respaldo en cada tipo de error, enfriamiento, salto de modelos sin tools, paso de `RAZONAMIENTO` a `RAPIDO`, tiempo total.
- **Continuación:** respuesta cortada por longitud que se completa; caso sin continuaciones disponibles.
- **Cupos:** cobro por mensaje y por clase, paso a Rápido sin cupo de razonamiento, informe sin cupo, reserva de acciones con tools restringidas, staff sin cupo, renovación diaria.
- **Duplicados:** si un modelo falla después de `crear_movimiento` y el siguiente pide la misma tool, no se crea una segunda `AccionPendiente` y solo se muestran las tarjetas del intento que respondió.
- **Alertas:** con proveedores lentos, la carga no supera 15 s y cae a `_alertas_fallback`.
- **Contrato por proveedor** (marcadas, no corren en CI por defecto): con la key real, una llamada con una tool simple debe devolver `tool_calls` estructurados. Se corren a mano o con un comando de gestión `probar_proveedores_ia`.
- Las 440 pruebas actuales deben seguir pasando; las que usan `preguntar_a_groq` se adaptan al gateway.

## 8. Decisiones que quedan para el constructor

- Dónde guardar la preferencia de modo del usuario (campo en `Usuario` o en las preferencias de notificaciones existentes), siempre que persista entre sesiones.
- Diseño visual exacto del selector y del panel, siguiendo `base_app.html`, `base_admin.html` y los componentes existentes.
- Lista exacta de palabras para detectar `informe` en el chat.
- Si los valores de cupo editables viven en un modelo de configuración propio o en una tabla clave-valor.
- Orden interno de las fases, siempre que el chat nunca quede sin respaldo durante la migración.

## 9. Decisiones tomadas tras la revisión

- **Reserva para acciones** (decisión del dueño del producto): sin cupo de chat, 20 mensajes más al día solo para registrar o preparar movimientos.
- Informe a mitad de conversación: mismo modelo, sube el tope de tokens, sin reinicio. *(decisión técnica)*
- Captura bancaria sin IA: se mantiene `IGNORADO` y el cupo por buzón. *(decisión técnica; corrige el borrador)*
- Duplicados: protección dentro de la misma solicitud, reutilizando resultados de tools, sin ventana de tiempo. *(decisión técnica)*
- Alertas: 2 modelos, 10 s por intento, 15 s en total, sin cupo de usuario. *(decisión técnica)*
- Selector sin cupo de razonamiento: visible con "agotado hoy"; el endpoint de modos devuelve el cupo restante. *(decisión técnica)*
