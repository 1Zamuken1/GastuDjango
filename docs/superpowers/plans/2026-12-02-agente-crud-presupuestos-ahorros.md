# Acciones de GASTU sobre presupuestos, ahorros y programaciones — Plan de implementación

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Que GASTU prepare, con confirmación, planes de presupuestos en bloque, aportes y metas de ahorro, y la pausa o reanudación de programaciones, usando las mismas reglas que la web.

**Architecture:** Primero las reglas salen de vistas y serializers a servicios por app (`presupuesto`, `ahorros`, `programaciones`) y la web pasa a usarlos. Después el agente gana cuatro herramientas de escritura y una de consulta que crean `AccionPendiente` (deduplicadas por contenido) con una tarjeta que puede llevar un `detalle` en tabla; al confirmar, `acciones.py` aplica cada tipo con esos servicios.

**Tech Stack:** Django 5.2, DRF (serializers existentes), pytest + pytest-django, JS vanilla del chat.

**Spec:** `docs/superpowers/specs/2026-12-02-agente-crud-presupuestos-ahorros-design.md` (leer completo, en especial la sección 8).

## Global Constraints

- Rama `feat/agente-crud`. Vistas FBV; lógica en servicios; sin emojis; docstrings en español; snake_case.
- Commits en español, prefijo convencional, longitud media-corta, **sin trailer Co-Authored-By**.
- Nada se guarda sin confirmación del usuario: las tools solo crean `AccionPendiente`.
- Un plan de presupuestos se aplica completo o nada (una transacción).
- La web y el agente usan las mismas funciones de reglas; los mensajes de error de la web no cambian.
- Máximo 3 tarjetas por respuesta (`MAX_PENDIENTES_POR_RESPUESTA = 3`); el plan cuenta como una.
- Plan de presupuestos: 1 a 20 filas; `texto` máx 80 caracteres; `descripcion` de presupuesto máx 120; descripción de meta máx 150.
- Textos visibles al usuario en español, sin detalles técnicos; datos insertados en el DOM con `textContent`.
- Las 573 pruebas actuales siguen pasando.

## Review Focus

- **Montos con formato colombiano** ("$461.000", "461000", 461000.0) en `filas[].monto`: el esquema exige número; si llega texto, la tool responde error claro y no crea tarjeta. Test en Task 5 (`test_plan_rechaza_monto_no_numerico`).
- **Mismo mes pedido dos veces en la misma conversación** (el usuario corrige una fila): la tarjeta nueva reemplaza la anterior y no quedan dos planes confirmables. Test en Task 5 (`test_plan_corregido_reemplaza_al_anterior`).
- **Confirmar un plan después de que el usuario creó a mano un presupuesto de una de esas categorías**: no se aplica nada y la acción queda FALLIDA con el mensaje de la regla. Test en Task 5 (`test_confirmar_plan_falla_si_cambio_el_estado`).
- **Aporte normal cuando la meta no tiene cuota habilitada hoy**: la tool lo explica y sugiere extraordinario, sin tarjeta. Test en Task 6 (`test_aporte_normal_sin_cuota_habilitada`).
- **Categoría con tildes o mayúsculas distintas** ("alimentacion", "TECNOLOGIA"): se resuelve igual que "Alimentación". Test en Task 4 (`test_resolver_por_nombre_ignora_tildes`).

---

## Estructura de archivos

```
categorias/busqueda.py                       resolver_por_nombre(queryset, nombre)
presupuesto/services.py                      ReglaPresupuestoError, validar_presupuesto, renovar_presupuesto_a_periodo,
                                             construir_plan_presupuestos, aplicar_plan_presupuestos
presupuesto/migrations/XXXX_presupuesto_descripcion.py
ahorros/services.py                          AporteError, proxima_cuota_habilitada, validar_aporte, registrar_aporte,
                                             MetaError, crear_meta
programaciones/services.py                   EstadoProgramacionError, puede_reanudar, cambiar_estado
agente_financiero/herramientas.py            tools nuevas + dedup por contenido + detalle en tarjetas
agente_financiero/tools_schema.py            esquemas de las tools nuevas
agente_financiero/acciones.py                ejecutores de los tipos nuevos
agente_financiero/models.py                  AccionPendiente.Tipo nuevos (sin cambio de max_length: 30 alcanza)
agente_financiero/chat_ia.py                 TOOLS_RESERVA ampliado
agente_financiero/prompt_builder.py          reglas de uso de las tools nuevas
agente_financiero/static/js/agente_financiero.js + css   tabla de detalle en la tarjeta
presupuesto/static/presupuesto/js/presupuestos.js + template   descripción en card y formulario
```

---

### Task 1: Reglas de presupuestos en servicios y campo `descripcion`

**Files:**
- Modify: `presupuesto/models.py`, `presupuesto/serializer.py`, `presupuesto/services.py`, `presupuesto/static/presupuesto/js/presupuestos.js`, `presupuesto/templates/presupuesto/listar_presupuestos.html`
- Create: migración `presupuesto/migrations/XXXX_presupuesto_descripcion.py` (con `makemigrations`)
- Test: `presupuesto/test_servicios_reglas.py`

**Interfaces:**
- Produces:
  - `Presupuesto.descripcion = models.CharField(max_length=120, blank=True, default="")`
  - `class ReglaPresupuestoError(Exception)` — `str(exc)` es el mensaje para el usuario.
  - `validar_presupuesto(usuario, categoria, limite, fecha_inicio, fecha_fin, *, is_activo=True, excluir_id=None, fecha_fin_original=None, hoy=None) -> None` con exactamente los mensajes actuales del serializer: "El límite debe ser mayor a 0.", "Los presupuestos solo aplican a categorías de egreso.", "La fecha final no puede ser anterior a hoy." (se omite si `fecha_fin == fecha_fin_original`), "Ya existe un presupuesto activo para esta categoría.", "Este presupuesto ya terminó. Usa Renovar para crear el del siguiente período.", "La fecha de fin debe ser posterior a la fecha de inicio."
  - `renovar_presupuesto_a_periodo(presupuesto, inicio, fin, limite, descripcion="") -> Presupuesto`: deja inactivo el original y crea uno activo con categoría/usuario del original y los valores dados; valida con `validar_presupuesto`.

- [ ] **Step 1: Write failing tests** (`pytestmark = pytest.mark.django_db`):

```python
def test_validar_rechaza_limite_cero(usuario, cat_egreso): ...        # "El límite debe ser mayor a 0."
def test_validar_rechaza_categoria_no_egreso(usuario, cat_ingreso): ...
def test_validar_rechaza_segundo_activo(usuario, cat_egreso, presupuesto_activo): ...
def test_validar_permite_excluir_el_mismo(usuario, presupuesto_activo): ...   # excluir_id
def test_validar_fin_antes_de_inicio(usuario, cat_egreso): ...
def test_renovar_a_periodo_crea_mes_exacto(usuario, presupuesto_vencido_octubre): ...
    # inicio=2026-12-01 fin=2026-12-31 limite=200000 descripcion="Gafas" -> nuevo activo con esos valores; original inactivo
def test_renovar_a_periodo_falla_si_hay_otro_activo(...): ...
def test_api_acepta_y_devuelve_descripcion(client_usuario, cat_egreso): ...  # POST /api/presupuestos/ con descripcion
```

- [ ] **Step 2: Run** `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider presupuesto/test_servicios_reglas.py` — Expected: FAIL.
- [ ] **Step 3: Implement** the field + migration, the service functions, and make `PresupuestoSerializer.validate*` delegate to `validar_presupuesto` (catch `ReglaPresupuestoError` and re-raise `serializers.ValidationError` with the same text; per-field messages stay on their field). In the web: show `descripcion` next to the category in the card ("Salud · Gafas") and add an optional "Descripción" input to the create/edit form.
- [ ] **Step 4: Run** `pytest presupuesto -q` — Expected: new and existing presupuesto tests pass.
- [ ] **Step 5: Commit** `feat: descripcion en presupuestos y reglas en servicios`

---

### Task 2: Aportes y metas de ahorro en servicios

**Files:**
- Modify: `ahorros/services.py`, `ahorros/views.py` (`crear_ahorro` ~86-131 y `registrar_aporte` ~275-420)
- Test: `ahorros/test_servicios_aportes.py`

**Interfaces:**
- Produces (`ahorros/services.py`):
  - `class AporteError(Exception)`; `class MetaError(Exception)`.
  - `proxima_cuota_habilitada(meta, hoy=None) -> AporteAhorro | None` (la que hoy usa `find_cuota_disponible`).
  - `validar_aporte(meta, monto: Decimal, extraordinario: bool, aporte_id=None, hoy=None) -> AporteAhorro | None` — aplica, sin escribir, todas las reglas de la vista con sus mismos mensajes (monto > 0, meta no completada, categoría activa, no superar lo que falta, saldo disponible del mes vía `dashboard.services.obtener_disponible`, cuota existente/no perdida/no aportada/habilitada). Devuelve la cuota objetivo (o `None` si es extraordinario).
  - `registrar_aporte(meta, monto: Decimal, extraordinario: bool, aporte_id=None, hoy=None) -> tuple[AporteAhorro, bool]` — ejecuta `pasar_cuotas_a_perdidas`/`abandono_ahorro` como la vista, llama `validar_aporte`, escribe exactamente lo que hoy escribe la vista (incluye reactivar ABANDONADO/SIN_INICIAR, completar meta y borrar cuotas pendientes, `recalcular_aportes_restantes` si el monto difiere o es extraordinario). Devuelve `(cuota, completada)`. Debe llamarse dentro de una transacción (la vista ya la tiene; el ejecutor del agente también).
  - `crear_meta(usuario, datos: dict) -> AhorroMeta` — valida con `AhorroMetaForm(datos)`; si no es válido lanza `MetaError` con el primer mensaje de error; si es válido hace exactamente lo de `crear_ahorro` (`calcular_campo_faltante`, `total_acumulado = 0`, estado `SIN_INICIAR`, `generar_cuotas`).
- Las vistas pasan a: `registrar_aporte` (POST) convierte el monto, llama el servicio y traduce `AporteError` a `_error_aporte(str(exc))`; `crear_ahorro` usa `crear_meta` (los errores del form siguen saliendo por campo en AJAX: si hace falta, `crear_meta` expone `MetaError.errores` con el dict del form).

- [ ] **Step 1: Write failing tests:**

```python
def test_registrar_aporte_normal_usa_cuota_habilitada(meta_con_cuotas): ...
def test_registrar_aporte_monto_distinto_recalcula(meta_con_cuotas): ...
def test_registrar_aporte_extraordinario(meta_con_cuotas): ...
def test_aporte_supera_lo_que_falta(meta_con_cuotas): ...      # mensaje "El aporte supera lo que falta para la meta..."
def test_aporte_sin_saldo(meta_con_cuotas, monkeypatch): ...  # obtener_disponible -> 0
def test_aporte_reactiva_meta_abandonada(meta_abandonada): ...
def test_aporte_completa_meta_y_borra_pendientes(meta_casi_completa): ...
def test_validar_aporte_no_escribe(meta_con_cuotas): ...
def test_crear_meta_con_fecha_calcula_cuotas(usuario, cat_ahorro): ...
def test_crear_meta_con_cuotas_calcula_fecha(usuario, cat_ahorro): ...
def test_crear_meta_invalida_lanza_meta_error(usuario, cat_ahorro): ...
```

- [ ] **Step 2: Run** `pytest ahorros/test_servicios_aportes.py -q` — Expected: FAIL.
- [ ] **Step 3: Implement** the services by moving the code out of the views (no behavior change), and rewire both views.
- [ ] **Step 4: Run** `pytest ahorros -q` — Expected: new and existing ahorros tests pass.
- [ ] **Step 5: Commit** `refactor: aportes y creacion de metas en servicios de ahorros`

---

### Task 3: Pausar y reanudar programaciones en servicios

**Files:**
- Modify: `programaciones/services.py`, `programaciones/serializers.py:37-58`
- Test: `programaciones/test_estado.py`

**Interfaces:**
- Produces:
  - `class EstadoProgramacionError(Exception)`.
  - `puede_reanudar(programacion, hoy=None) -> bool` — `True` si al reactivar existiría una próxima ejecución (usa `proxima_inicial` / `fecha_fin`).
  - `cambiar_estado(programacion, activo: bool, hoy=None) -> Programacion` — si ya está en ese estado lanza `EstadoProgramacionError("La programación ya está pausada.")` / `("La programación ya está activa.")`; al reanudar sin próxima ejecución lanza `EstadoProgramacionError("Esta programación ya terminó y no se puede reanudar.")`; si no, cambia `activo` y aplica `recalcular_tras_edicion(..., reactivada=activo, ...)` como hoy el serializer.
- `ProgramacionSerializer.update` usa `cambiar_estado` cuando solo cambia `activo` (sin cambiar el comportamiento actual).

- [ ] **Step 1: Write failing tests:** `test_pausar`, `test_reanudar_recalcula_proxima`, `test_reanudar_vencida_falla`, `test_mismo_estado_falla`.
- [ ] **Step 2: Run** `pytest programaciones/test_estado.py -q` — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `pytest programaciones -q` — Expected: pass.
- [ ] **Step 5: Commit** `refactor: pausar y reanudar programaciones desde servicios`

---

### Task 4: Base del agente: búsqueda por nombre, deduplicación por contenido y tarjeta con detalle

**Files:**
- Create: `categorias/busqueda.py`
- Modify: `agente_financiero/herramientas.py` (`_resolver_categoria` ~431, `_preparar` ~405, `_agregar_confirmacion`), `agente_financiero/api_views.py` (si hace falta para propagar `detalle`), `agente_financiero/static/js/agente_financiero.js` (~348 tarjeta de confirmación), `agente_financiero/static/css/agente_financiero.css`
- Test: `categorias/test_busqueda.py`, `agente_financiero/tests.py`

**Interfaces:**
- Produces:
  - `categorias.busqueda.normalizar(texto: str) -> str` (minúsculas, sin tildes, espacios colapsados).
  - `categorias.busqueda.resolver_por_nombre(queryset, nombre: str, campos=("nombre",)) -> object | None` — coincidencia exacta normalizada en cualquiera de `campos`; si no, parcial única (el texto normalizado contenido en el campo o viceversa); si no o si es ambigua, `None`. Sirve para categorías, metas y programaciones.
  - `EjecutorHerramientas._resolver_categoria` usa `resolver_por_nombre` (mismo contrato de retorno actual).
  - `EjecutorHerramientas._preparar(tipo, datos, resumen, detalle=None) -> dict`: la deduplicación compara una clave `tipo + json.dumps(datos, sort_keys=True, default=str)`, no el resumen. La tarjeta pasa a `{"tipo": "confirmacion", "token", "resumen", "detalle"?}`; `detalle` también se guarda en `AccionPendiente.datos["detalle"]`.
  - Formato de `detalle`: `{"titulo": str, "filas": [{"etiqueta": str, "monto": str, "nota": str}], "omitidas": [{"texto": str, "motivo": str}], "total": str | None}` (montos ya formateados con `acciones.formatear_cop`).
  - JS: si el bloque de confirmación trae `detalle`, se pinta debajo del resumen como tabla compacta (título, filas etiqueta | monto | nota, sección "Omitidas", total). Todo con `textContent`. Sin `detalle`, igual que hoy. El historial (GET del chat) muestra lo mismo.

- [ ] **Step 1: Write failing tests:**

```python
def test_resolver_por_nombre_exacto(): ...
def test_resolver_por_nombre_ignora_tildes(): ...           # "alimentacion", "TECNOLOGIA"
def test_resolver_por_nombre_parcial_unica(): ...
def test_resolver_por_nombre_ambigua_devuelve_none(): ...
def test_preparar_deduplica_por_datos_no_por_resumen(): ...  # mismo resumen, datos distintos -> 2 acciones; mismos datos -> 1
def test_tarjeta_con_detalle_viaja_en_bloques(): ...         # el POST del chat devuelve el bloque con "detalle"
```

- [ ] **Step 2: Run** the tests — Expected: FAIL.
- [ ] **Step 3: Implement** the helper, the executor changes and the JS/CSS table (follow the existing `.agente-confirmacion` styles; mobile 360 px without horizontal overflow).
- [ ] **Step 4: Run** `pytest categorias agente_financiero ia_gateway -q` and `node --check agente_financiero/static/js/agente_financiero.js` — Expected: pass.
- [ ] **Step 5: Commit** `feat: tarjetas con detalle y deduplicacion por contenido en el agente`

---

### Task 5: Tool `preparar_plan_presupuestos`

**Files:**
- Modify: `presupuesto/services.py`, `agente_financiero/tools_schema.py`, `agente_financiero/herramientas.py`, `agente_financiero/models.py` (Tipo), `agente_financiero/acciones.py`
- Create: migración de `agente_financiero` para los `choices` nuevos (si Django la pide)
- Test: `presupuesto/test_plan.py`, `agente_financiero/tests.py`

**Interfaces:**
- Consumes: `validar_presupuesto`, `renovar_presupuesto_a_periodo` (Task 1); `resolver_por_nombre`, `_preparar(..., detalle=...)` (Task 4).
- Produces:
  - `AccionPendiente.Tipo.APLICAR_PLAN_PRESUPUESTOS = "APLICAR_PLAN_PRESUPUESTOS"` (label "Aplicar plan de presupuestos").
  - `presupuesto.services.construir_plan_presupuestos(usuario, filas: list[dict], mes: int, anio: int, hoy=None) -> dict` con `{"periodo": {"inicio", "fin"} (ISO), "filas": [{"categoria_id", "categoria_nombre", "descripcion", "monto" (str Decimal), "operacion": "CREAR"|"RENOVAR"|"ACTUALIZAR", "presupuesto_id" (None al crear), "limite_anterior" (str|None), "gastado" (str|None), "inicio", "fin"}], "omitidas": [{"texto", "motivo"}], "ahorro": [{"texto", "monto"}], "total": str}`. Lanza `ReglaPresupuestoError("Ese mes ya pasó. ...")` si el último día del mes es anterior a hoy. Reglas exactas: spec 5.3 pasos 1-7 (resolución EGRESO activas no-sistema con `resolver_por_nombre`; descripción = `texto` si su normalización difiere de la categoría; suma de filas de la misma categoría con descripciones unidas por ", "; ACTUALIZAR/RENOVAR/CREAR; nota de gasto mayor al nuevo límite; filas de ahorro por categorías AHORRO, metas del usuario o palabras "ahorro"/"emergencia" sin coincidencia de egreso; filas sin categoría → `omitidas` con motivo "Sin categoría de gasto que coincida"; filas que fallan `validar_presupuesto` → `omitidas` con su mensaje).
  - `presupuesto.services.aplicar_plan_presupuestos(usuario, datos: dict, hoy=None) -> list[Presupuesto]`: en `transaction.atomic`, revalida cada fila con el estado actual y aplica ACTUALIZAR (edita `limite`/`descripcion`), RENOVAR (`renovar_presupuesto_a_periodo`) o CREAR. Cualquier `ReglaPresupuestoError` aborta todo.
  - Tool `preparar_plan_presupuestos(filas: [{texto: string ≤80, categoria: string ≤60, monto: number >0 ≤9999999999}] 1..20, mes?: 1..12, anio?: int)`. Si todas las filas quedan omitidas o de ahorro, no crea tarjeta y devuelve qué pasó. Si `ahorro` no está vacío, el resultado incluye `"siguiente_paso": "Usa preparar_aporte para: ..."`. Resumen: `"Presupuestos de <mes> <año>: <n> categorías por <total>"` + `" (<k> omitidas)"` si aplica. `detalle.titulo = "Presupuestos de <mes> (<d mmm> – <d mmm>)"`; cada fila: etiqueta `"<Categoría>"` o `"<Categoría> · <descripción>"`, nota `"Crear"`, `"Renovar (antes <$>)"`, `"Actualizar (antes <$>)"`, más `"; ya gastaste <$>"` cuando aplique; filas de ahorro en `omitidas` con motivo `"Va como aporte de ahorro"`.
  - Ejecutor en `acciones.py`: `_aplicar_plan_presupuestos(usuario, datos) -> str` que llama el servicio y traduce `ReglaPresupuestoError` a `ErrorAccion`; mensaje de éxito `"Listo: <n> presupuestos aplicados para <mes>."`.

- [ ] **Step 1: Write failing tests** (`presupuesto/test_plan.py` para el servicio, `agente_financiero/tests.py` para la tool):

```python
def test_plan_crea_renueva_y_actualiza(): ...           # una categoría sin presupuesto, una vencida, una activa
def test_plan_descripcion_conserva_texto_original(): ... # texto "Gafas", categoria "Salud" -> descripcion "Gafas"
def test_plan_suma_filas_misma_categoria(): ...         # "Gafas" y "Medicamentos" a Salud -> una fila, descripciones "Gafas, Medicamentos"
def test_plan_omite_sin_categoria(): ...
def test_plan_separa_filas_de_ahorro(): ...             # "Ahorro / emergencia" -> ahorro, no suma al total
def test_plan_rechaza_mes_pasado(): ...
def test_plan_nota_gasto_mayor_al_limite(): ...
def test_aplicar_plan_es_atomico(): ...                  # una fila invalida al aplicar -> ninguna aplicada
def test_tool_plan_crea_una_tarjeta_con_detalle(): ...
def test_plan_rechaza_monto_no_numerico(): ...
def test_plan_corregido_reemplaza_al_anterior(): ...
def test_confirmar_plan_falla_si_cambio_el_estado(): ... # entre preparar y confirmar se crea a mano un activo -> FALLIDA, nada aplicado
```

- [ ] **Step 2: Run** them — Expected: FAIL.
- [ ] **Step 3: Implement** service, schema, tool, Tipo and executor.
- [ ] **Step 4: Run** `pytest presupuesto agente_financiero -q` — Expected: pass.
- [ ] **Step 5: Commit** `feat: plan de presupuestos en bloque desde el chat`

---

### Task 6: Tools `preparar_aporte` y `preparar_meta_ahorro`

**Files:**
- Modify: `agente_financiero/tools_schema.py`, `agente_financiero/herramientas.py`, `agente_financiero/models.py`, `agente_financiero/acciones.py`
- Test: `agente_financiero/tests.py`

**Interfaces:**
- Consumes: `proxima_cuota_habilitada`, `validar_aporte`, `registrar_aporte`, `crear_meta`, `AporteError`, `MetaError` (Task 2); `resolver_por_nombre`, `_preparar` (Task 4).
- Produces:
  - Tipos `REGISTRAR_APORTE`, `CREAR_META_AHORRO`.
  - Tool `preparar_aporte(meta: string ≤80, monto?: number >0, extraordinario: boolean, meta_id?: integer)`. Resolución: metas del usuario en `SIN_INICIAR`, `ACTIVO`, `ABANDONADO` por `campos=("categoria__nombre", "descripcion")` (o por `meta_id`); ambigua o inexistente → error con `metas_disponibles: [{id, nombre}]`. Aporte normal sin monto → `aporte_asignado` de `proxima_cuota_habilitada`; sin cuota habilitada → error "No hay una cuota habilitada hoy para esta meta. Puedes hacer un aporte extraordinario." y sin tarjeta. Valida con `validar_aporte` antes de crear la tarjeta (mismo mensaje que la web). `datos = {"meta_id", "monto" (str), "extraordinario", "aporte_id"}`. Resumen: `"Aporte de <$> a <meta> (cuota <n> de <total>)"` o `"Aporte extraordinario de <$> a <meta>"`.
  - Tool `preparar_meta_ahorro(categoria: string ≤60, monto_meta: number >0, frecuencia: enum DIARIA|SEMANAL|QUINCENAL|MENSUAL|TRIMESTRAL|SEMESTRAL|ANUAL, fecha_meta?: "YYYY-MM-DD", cantidad_cuotas?: integer 1..1000, descripcion?: string ≤150)`. Categoría AHORRO activa por `resolver_por_nombre`; si no, error con `categorias_disponibles`. Exactamente uno de `fecha_meta`/`cantidad_cuotas`. Calcula el faltante con `calcular_campo_faltante` para el resumen: `"Meta <categoría>: <$> en <n> cuotas <frecuencia> de ~<$>, hasta <fecha>"`.
  - Ejecutores `_registrar_aporte(usuario, datos)` (en `transaction.atomic`, revalida; `AporteError` → `ErrorAccion`; éxito "Aporte registrado." o "Meta completada. Lo lograste.") y `_crear_meta_ahorro(usuario, datos)` (`MetaError` → `ErrorAccion`; éxito "Meta creada.").

- [ ] **Step 1: Write failing tests:** `test_aporte_normal_monto_por_defecto_cuota`, `test_aporte_monto_explicito`, `test_aporte_extraordinario`, `test_aporte_meta_ambigua_devuelve_lista`, `test_aporte_normal_sin_cuota_habilitada`, `test_aporte_invalido_no_crea_tarjeta` (supera lo que falta), `test_confirmar_aporte_registra`, `test_meta_con_fecha`, `test_meta_con_cuotas`, `test_meta_ambos_o_ninguno_pide_aclarar`, `test_meta_categoria_no_ahorro`, `test_confirmar_meta_crea_y_genera_cuotas`.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `pytest ahorros agente_financiero -q` — Expected: pass.
- [ ] **Step 5: Commit** `feat: aportes y metas de ahorro desde el chat`

---

### Task 7: Tools `listar_programaciones` y `preparar_estado_programacion`

**Files:**
- Modify: `agente_financiero/tools_schema.py`, `agente_financiero/herramientas.py`, `agente_financiero/models.py`, `agente_financiero/acciones.py`
- Test: `agente_financiero/tests.py`

**Interfaces:**
- Consumes: `puede_reanudar`, `cambiar_estado`, `EstadoProgramacionError` (Task 3); `resolver_por_nombre`, `_preparar` (Task 4).
- Produces:
  - Tipo `CAMBIAR_ESTADO_PROGRAMACION`.
  - Tool `listar_programaciones()` → `{"programaciones": [{id, descripcion, categoria, tipo, monto, frecuencia, activo, proxima_ejecucion}]}` del usuario (máx 50).
  - Tool `preparar_estado_programacion(programacion: string ≤80, activo: boolean, programacion_id?: integer)`. Resolución por `campos=("descripcion", "categoria__nombre")` o id; ambigua → error con lista. Mismo estado → mensaje, sin tarjeta. Reanudar sin `puede_reanudar` → "Esta programación ya terminó y no se puede reanudar.", sin tarjeta. `datos = {"programacion_id", "activo"}`. Resumen: `"Pausar programación '<desc>' (<frecuencia>, <$>)"` / `"Reanudar programación '<desc>' (próxima: <fecha>)"`.
  - Ejecutor `_cambiar_estado_programacion(usuario, datos)` → `cambiar_estado`; `EstadoProgramacionError` → `ErrorAccion`; éxito "Programación pausada." / "Programación reanudada.".

- [ ] **Step 1: Write failing tests:** `test_listar_programaciones`, `test_preparar_pausa`, `test_preparar_reanudar`, `test_mismo_estado_sin_tarjeta`, `test_reanudar_vencida_sin_tarjeta`, `test_programacion_ambigua_devuelve_lista`, `test_confirmar_pausa_aplica`.
- [ ] **Step 2: Run** — Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** `pytest programaciones agente_financiero -q` — Expected: pass.
- [ ] **Step 5: Commit** `feat: pausar y reanudar programaciones desde el chat`

---

### Task 8: Prompt, reserva de acciones y prueba de punta a punta

**Files:**
- Modify: `agente_financiero/prompt_builder.py` (~130-147), `agente_financiero/chat_ia.py` (`TOOLS_RESERVA`, `MSG_SISTEMA_RESERVA`), `Agent.md` (sección 15)
- Test: `ia_gateway/tests/test_integracion_chat.py` (o `agente_financiero/tests.py`)

**Interfaces:**
- Consumes: todas las tools nuevas.
- Produces:
  - Reglas en el prompt (texto en español, sin emojis): tabla o lista de montos por categoría → `preparar_plan_presupuestos` con todas las filas en una sola llamada, `texto` con lo que escribió el usuario y `categoria` con la categoría de gasto más parecida; nunca descartar filas en silencio; abonar/aportar → `preparar_aporte`; crear meta → `preparar_meta_ahorro`; pausar/reanudar → `preparar_estado_programacion` (usar `listar_programaciones` si no sabe el nombre); estas tools tampoco guardan nada (decir que quedó lista para confirmar). La línea 131 ("Prepara acciones ... solo si el usuario las pidió") incluye las tools nuevas.
  - `TOOLS_RESERVA` = las 4 actuales + `preparar_plan_presupuestos`, `preparar_aporte`, `preparar_meta_ahorro`, `preparar_estado_programacion`, `listar_programaciones`. `MSG_SISTEMA_RESERVA` menciona que también puede preparar presupuestos, aportes, metas y pausar programaciones.
  - `Agent.md` sección 15: lista de tools actualizada.

- [ ] **Step 1: Write the failing end-to-end test** con el `adaptador_falso` y `proveedores_prueba` del gateway, el `EjecutorHerramientas` y `conversar_con_tools` reales: el modelo falso pide `preparar_plan_presupuestos` con las filas del ejemplo de la spec (Gafas, Alimentación, Transporte, Ahorro / emergencia, ...) y luego `preparar_aporte` para el ahorro; la respuesta HTTP del chat contiene exactamente 2 tarjetas de confirmación, la del plan con `detalle`; confirmar ambas aplica los presupuestos y el aporte.
- [ ] **Step 2: Run** — Expected: FAIL (prompt/reserva aún sin las tools si el test las verifica; o la reserva no las incluye).
- [ ] **Step 3: Implement** prompt, reserva y Agent.md.
- [ ] **Step 4: Run** the full suite `.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider` — Expected: all pass (573 + nuevas).
- [ ] **Step 5: Commit** `feat: reglas del agente para presupuestos, ahorros y programaciones`
