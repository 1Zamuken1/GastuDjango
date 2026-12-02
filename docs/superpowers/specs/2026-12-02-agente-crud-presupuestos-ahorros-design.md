# GASTU con acciones sobre presupuestos, ahorros y programaciones — Diseño

Fecha: 2026-12-02
Estado: listo para aprobación (incluye la revisión del constructor)

## 1. Intención y por qué

Hoy el agente GASTU solo puede **modificar movimientos** (crear, editar, eliminar) y **eliminar presupuestos**. Puede consultar presupuestos y ahorros, pero cuando el usuario le pide armar su presupuesto del mes o abonar a una meta, responde que no puede y lo manda a la pantalla correspondiente. El usuario lo comprobó pegando su presupuesto de diciembre en forma de tabla.

El dueño del producto quiere que GASTU pueda, desde el chat y siempre con confirmación:

1. **Presupuestos:** pegar la tabla del mes y que GASTU arme todos los presupuestos en **una sola tarjeta** que resuma los cambios de forma clara.
2. **Ahorros:** registrar aportes normales (la próxima cuota) o extraordinarios, y crear metas de ahorro.
3. **Programaciones:** pausar y reanudar.

Si una fila no coincide con una categoría (por ejemplo "Gafas"), GASTU usa la categoría más parecida (Salud) y conserva el texto del usuario como descripción: Categoría "Salud", Descripción "Gafas", el monto indicado.

## 2. Objetivos, no objetivos y anti-objetivos

**Objetivos**
- Cuatro herramientas nuevas del agente, cada una con esquema estricto, que preparan una `AccionPendiente` y su tarjeta.
- Un plan de presupuestos en bloque con una sola tarjeta que detalla cada fila y el total.
- Las reglas de negocio de presupuestos, aportes, metas y programaciones viven en servicios que usan **tanto la web como el agente** (sin copias).
- Descripción opcional en `Presupuesto`.

**No objetivos**
- Crear categorías desde el chat (solo el administrador las crea).
- Editar o eliminar metas de ahorro, editar programaciones o crearlas desde el chat.
- Rediseñar el modal de detalle de ahorros (queda para otra tarea).
- Cambiar el gateway de IA o los modos.

**Anti-objetivos**
- Que GASTU guarde algo sin confirmación del usuario.
- Que un plan quede aplicado a medias: o se aplica completo o no se aplica nada.
- Que GASTU invente categorías o elija una sin decirlo en la tarjeta.
- Que la web y el agente apliquen reglas distintas (por ejemplo, que la web rechace un límite que el agente acepta).
- Duplicar un aporte o un presupuesto si el modelo repite la llamada o el gateway reintenta con otro modelo.

## 3. Estado actual relevante

- Flujo de confirmación: `EjecutorHerramientas._preparar(tipo, datos, resumen)` crea `AccionPendiente` vía `acciones.preparar_accion` y agrega una tarjeta `{"tipo": "confirmacion", "token", "resumen"}`. `acciones.confirmar_accion` aplica la acción en una transacción con un diccionario `tipo -> ejecutor`. Las acciones vencen en 10 minutos (`VIGENCIA`). Máximo 3 tarjetas por respuesta (`MAX_PENDIENTES_POR_RESPUESTA`). Una respuesta nueva con acciones reemplaza las pendientes anteriores (`reemplazar_pendientes`). Las tools ejecutadas se memorizan dentro de la misma solicitud (no se duplican al cambiar de modelo).
- `AccionPendiente.Tipo`: `CREAR_MOVIMIENTO`, `EDITAR_MOVIMIENTO`, `ELIMINAR_MOVIMIENTO`, `ELIMINAR_PRESUPUESTO`.
- La tarjeta en el JS (`agente_financiero.js`, ~línea 348) muestra solo `resumen` como texto.
- `EjecutorHerramientas._resolver_categoria(nombre, tipo)` hace coincidencia exacta o parcial única y, si no, devuelve error con la lista de categorías.
- **Presupuestos:** modelo `Presupuesto(limite, fecha_inicio, fecha_fin, is_activo, categoria, usuario)`, sin descripción. Las reglas (límite > 0, solo categorías EGRESO, un activo por categoría, fecha fin no anterior a hoy, fin posterior a inicio) están en `presupuesto/serializer.py`. `presupuesto/services.py` tiene `renovar_presupuesto(presupuesto, hoy)` y `periodo_siguiente(...)`.
- **Ahorros:** `AhorroMeta(monto_meta, total_acumulado, frecuencia, fecha_meta, estado, cantidad_cuotas, descripcion, categoria AHORRO, usuario)`; `AporteAhorro(aporte, aporte_asignado, estado_ap, fecha_limite, fecha_aporte, es_extraordinario, ...)`. Una meta se identifica ante el usuario por su **categoría** (por ejemplo "Otros Ahorros") y su descripción. La lógica de **registrar un aporte** (cuota normal o extraordinario, recálculo de cuotas, estados) está dentro de la vista `ahorros/views.py: registrar_aporte` (~líneas 275-420) y la de **crear meta** dentro de `crear_ahorro` (~86-131), usando `ahorros/services.py` (`calcular_campo_faltante`, `generar_cuotas`, `recalcular_aportes`, `cuota_disponible_pago`...).
- **Programaciones:** `Programacion.activo`; al reactivar, `programaciones/serializers.py: update` llama `recalcular_tras_edicion(..., reactivada=True, ...)` para recalcular `proxima_ejecucion`.

## 4. Enfoques considerados

| Enfoque | Qué es | Trade-off | Decisión |
|---|---|---|---|
| **A. Una herramienta por operación** | Tools con esquema estricto; el servidor decide y valida; ejecución con servicios compartidos | Más tools en el prompt y más código | **Elegido** |
| B. Una herramienta genérica `preparar_accion(modulo, operacion, datos)` | Un solo punto de entrada | El modelo debe acertar la forma de `datos` sin esquema; más tarjetas erróneas con modelos gratuitos | Descartado |
| C. Paso aparte que convierte tablas en plan (JSON) | Llamada extra de IA antes del chat | Dos caminos para lo mismo, otra cuota de IA; innecesario para tablas de este tamaño | Descartado |

**Por qué A:** el objetivo es que GASTU haga estas operaciones de forma confiable con modelos gratuitos (`gpt-oss-20b`, `openrouter/free`). Herramientas pequeñas con parámetros estrictos y reglas aplicadas por el servidor son lo que más reduce errores.

## 5. Diseño

### 5.1 Reglas compartidas (servicios)

Antes de las herramientas, las reglas salen de vistas y serializers a servicios:

- `presupuesto/services.py`:
  - `validar_presupuesto(usuario, categoria, limite, fecha_inicio, fecha_fin, excluir_id=None) -> None` que lanza `ReglaPresupuestoError(mensaje)` con los mensajes actuales del serializer. `PresupuestoSerializer.validate*` pasa a usarla (mismos mensajes, mismo comportamiento en la web).
  - `aplicar_plan_presupuestos(usuario, plan) -> list[Presupuesto]`: aplica todas las filas en una transacción (ver 5.3).
- `ahorros/services.py`:
  - `registrar_aporte(meta, monto, extraordinario: bool, hoy=None) -> AporteAhorro` con la lógica que hoy está en la vista `registrar_aporte`; lanza `AporteError(mensaje)`. La vista pasa a llamarla.
  - `crear_meta(usuario, categoria, monto_meta, frecuencia, fecha_meta=None, cantidad_cuotas=None, descripcion="") -> AhorroMeta` con la lógica de `crear_ahorro` (incluye `calcular_campo_faltante` y `generar_cuotas`); lanza `MetaError(mensaje)`. La vista pasa a llamarla.
- `programaciones/services.py`:
  - `cambiar_estado(programacion, activo: bool, hoy=None) -> Programacion`: al reactivar aplica `recalcular_tras_edicion(..., reactivada=True, ...)` como hace hoy el serializer. El serializer pasa a usarla.

Los tests existentes de la web deben seguir pasando sin cambios de comportamiento.

### 5.2 Descripción en presupuestos

- Campo nuevo `Presupuesto.descripcion = CharField(max_length=120, blank=True, default="")` con migración.
- Se muestra en la card de presupuestos de la web junto a la categoría ("Salud · Gafas") y se acepta en el formulario y la API existentes como campo opcional.

### 5.3 Herramienta `preparar_plan_presupuestos`

**Esquema:**
```
preparar_plan_presupuestos(
  periodo: {"mes": 1-12, "anio": int}   # opcional; por defecto el mes actual
  filas: [ { "texto": str (lo que escribió el usuario, máx 80),
             "categoria": str (categoría de egreso propuesta por el modelo),
             "monto": number > 0 } ]  # 1..20 filas
)
```

**Qué decide el servidor (no el modelo):**
1. Resuelve cada `categoria` entre las categorías **EGRESO** activas no-sistema con la misma lógica de `_resolver_categoria`. Si no hay coincidencia, la fila queda **omitida** con motivo "sin categoría" (no se inventa).
2. Si `texto` difiere de la categoría resuelta (comparación sin tildes ni mayúsculas), `texto` se guarda como **descripción**. Si son iguales, la descripción queda vacía.
3. Filas que caen en la **misma categoría** se suman en una sola: monto total y descripciones unidas con ", ".
4. **Período:** el mes pedido debe ser el actual o uno futuro (su último día no puede ser anterior a hoy). Si es pasado, la tool rechaza el plan completo y le pide al modelo confirmar el mes con el usuario.
5. Para cada categoría resultante determina la operación:
   - **Actualizar** si existe un presupuesto **activo** de esa categoría que todavía no venció (aunque su rango no coincida exactamente con el mes, por ejemplo uno personalizado del 15 nov al 15 dic): se **edita el existente** (`limite` y `descripcion`), conservando su rango, su historial y el gasto acumulado. La tarjeta muestra su rango real.
   - **Renovar** si la categoría tiene presupuestos vencidos o inactivos y ninguno activo vigente: se toma el más reciente, se deja inactivo, y se **crea uno nuevo exactamente para el mes pedido** con el límite y la descripción nuevos. No se usa `periodo_siguiente` (podría caer en otro mes); se agrega a `presupuesto/services.py` una función `renovar_presupuesto_a_periodo(presupuesto, inicio, fin, limite, descripcion)` que reutiliza la regla de "un activo por categoría". La tarjeta dice "Renovar (antes $X)".
   - **Crear** en otro caso: período = primer y último día del mes indicado.
   - Toda fila se valida con `validar_presupuesto`; si falla, queda omitida con el mensaje de la regla.
   - Si el nuevo límite queda **por debajo de lo ya gastado** en el período (solo posible al Actualizar), se permite y la fila lleva la nota "ya gastaste $Y" en la tarjeta.
6. **Filas de ahorro:** una fila es de ahorro si su `texto` o su `categoria` coincide (sin tildes ni mayúsculas, exacta o parcial única) con el nombre de una categoría **AHORRO** activa o con la descripción de una meta del usuario, o si contiene las palabras "ahorro" o "emergencia" y no coincide con ninguna categoría de egreso. Esas filas **no se procesan aquí**: aparecen en la tarjeta como "Va como aporte de ahorro", **no suman al total** del plan, y el resultado de la tool le indica al modelo usar `preparar_aporte`.
7. **Presupuestos que no aparecen en la tabla** se dejan intactos. El plan solo crea, renueva o actualiza las categorías que trae.

**Tarjeta:** una sola `AccionPendiente` de tipo nuevo `APLICAR_PLAN_PRESUPUESTOS` con `datos = {"periodo": ..., "filas": [{categoria_id, descripcion, monto, operacion, presupuesto_id?}], "omitidas": [{texto, motivo}]}` y un `detalle` estructurado para la UI:

```
┌ Presupuestos de diciembre (1 dic – 31 dic) ──────────────┐
│ Alimentación              $245.000   Renovar (antes $300.000)│
│ Transporte                 $80.000   Crear                   │
│ Salud · Gafas             $461.000   Crear (categoría aprox.)│
│ Tecnología                $200.000   Renovar (antes $462.090)│
│ Omitidas: Apoyo familiar (sin categoría)                     │
│ Total                   $1.509.928                           │
│                         [ Cancelar ]  [ Confirmar todo ]     │
└──────────────────────────────────────────────────────────────┘
```

El `resumen` de texto (para historial y accesibilidad) sigue existiendo: "Presupuestos de diciembre: 7 categorías por $1.509.928 (2 omitidas)".

**Al confirmar:** `aplicar_plan_presupuestos` vuelve a validar cada fila con el estado actual, dentro de **una transacción**. Si cualquier fila ya no es válida, no se aplica nada y la acción queda FALLIDA con el mensaje de la regla (comportamiento actual de `ErrorAccion`).

### 5.4 Herramienta `preparar_aporte`

```
preparar_aporte(meta: str, monto: number > 0 (opcional), extraordinario: bool)
```
- `meta` se resuelve contra las metas del usuario en estado `SIN_INICIAR`, `ACTIVO` o `ABANDONADO` (la web permite aportar a una abandonada y la reactiva) por nombre de categoría o descripción (exacta, luego parcial única). Las `COMPLETADO` no aplican. Si hay varias o ninguna, la tool devuelve error con la lista de metas (con su id) y acepta un `meta_id` opcional para que el modelo elija.
- Aporte normal sin `monto`: usa el `aporte_asignado` de la próxima cuota habilitada. Con un `monto` distinto se permite, igual que en la web, y las cuotas restantes se recalculan. Si no hay cuota habilitada (por ejemplo, aún no está disponible para pago), la tool lo explica y sugiere aporte extraordinario.
- **Reglas:** `ahorros.services.registrar_aporte` conserva **todas** las reglas que hoy aplica la vista: no superar lo que falta para la meta, saldo disponible del mes suficiente, categoría de la meta activa, reactivar metas abandonadas, ejecutar `pasar_cuotas_a_perdidas` antes de aportar y recalcular las cuotas restantes si el monto difiere del asignado. Se expone además `validar_aporte(meta, monto, extraordinario, hoy=None)` (las mismas reglas, sin escribir) para que la tool rechace al **preparar** con el mismo mensaje que daría la web; al **confirmar** se vuelven a validar con el estado de ese momento.
- Tarjeta: tipo nuevo `REGISTRAR_APORTE`; resumen "Aporte de $425.000 a Otros Ahorros (cuota 3 de 6)" o "Aporte extraordinario de $500.000 a Fondo de Emergencia".
- Al confirmar: `ahorros.services.registrar_aporte`. Si la meta cambió y el aporte ya no aplica, `AporteError` -> acción FALLIDA.

### 5.5 Herramienta `preparar_meta_ahorro`

```
preparar_meta_ahorro(categoria: str, monto_meta: number > 0, frecuencia: enum,
                     fecha_meta: "YYYY-MM-DD" (opcional), cantidad_cuotas: int (opcional),
                     descripcion: str (opcional, máx 150))
```
- `categoria` debe ser una categoría **AHORRO** activa; si no existe, error con la lista.
- Exactamente uno de `fecha_meta` o `cantidad_cuotas` debe venir; el otro se calcula con `calcular_campo_faltante`. Si vienen ambos o ninguno, la tool pide al modelo aclarar.
- `ahorros.services.crear_meta` copia **exactamente** el comportamiento actual de `crear_ahorro` (estado inicial, fecha de la primera cuota, validaciones de monto y fecha meta futura y sus mensajes); la vista pasa a usarla.
- Tarjeta: tipo nuevo `CREAR_META_AHORRO`; resumen con monto, frecuencia, número de cuotas, valor aproximado por cuota y fecha meta.
- Al confirmar: `ahorros.services.crear_meta`.

### 5.6 Herramienta `preparar_estado_programacion`

```
preparar_estado_programacion(programacion: str, activo: bool)
```
- `programacion` se resuelve por descripción o categoría entre las programaciones del usuario (exacta, luego parcial única); si hay varias, error con la lista (con su id) y la tool acepta un `programacion_id` opcional para que el modelo elija.
- Si ya está en el estado pedido, la tool lo dice y no crea tarjeta.
- **Reanudar** solo se permite si, al recalcular, existe una próxima ejecución (por ejemplo, no si su `fecha_fin` ya pasó); si no, la tool lo explica y no crea tarjeta. Al confirmar se vuelve a comprobar.
- Tarjeta: tipo nuevo `CAMBIAR_ESTADO_PROGRAMACION`; resumen "Pausar programación 'Arriendo' (mensual, $800.000)" o "Reanudar ... (próxima ejecución: 5 ene)".
- Al confirmar: `programaciones.services.cambiar_estado`.
- Se agrega una tool de consulta `listar_programaciones()` (solo lectura) para que el modelo pueda ver nombres y estados.

### 5.7 Tarjeta con detalle en la UI

- La tarjeta del chat acepta un campo opcional `detalle` (lista de filas `{etiqueta, monto, nota}` y un `total`) además de `resumen`. Si `detalle` existe, el JS lo pinta como tabla compacta dentro de la misma tarjeta (textContent, sin innerHTML con datos). Sin `detalle`, se ve igual que hoy.
- `detalle` se guarda en `AccionPendiente.datos` y viaja en los bloques del mensaje del bot para que el historial lo muestre igual.
- Se mantiene el límite de 3 tarjetas por respuesta: el plan completo cuenta como una.
- **Deduplicación:** `_preparar` deja de comparar por `resumen` y compara por una **clave derivada de `tipo` + `datos`** normalizados (JSON con claves ordenadas). Así dos planes distintos con el mismo resumen no se confunden, y la misma llamada repetida (o el reintento con otro modelo) no crea dos acciones. Dos aportes iguales pedidos a propósito en la **misma** respuesta se tratan como uno (mismo criterio que hoy con movimientos).

### 5.8 Prompt y reglas del agente

- `prompt_builder` describe cuándo usar cada tool nueva: tabla o lista de montos por categoría -> `preparar_plan_presupuestos`; abonar o aportar a una meta -> `preparar_aporte`; crear meta -> `preparar_meta_ahorro`; pausar o reanudar -> `preparar_estado_programacion`.
- Regla explícita: al proponer una categoría aproximada, mantener el texto original del usuario en `texto`; nunca descartar filas en silencio.
- La reserva de acciones del gateway (cuando se agota el cupo de chat) incluye las tools nuevas de escritura: `preparar_plan_presupuestos`, `preparar_aporte`, `preparar_meta_ahorro`, `preparar_estado_programacion` (más `listar_categorias`, `calcular_capacidad_disponible`, `crear_movimiento`, `preparar_cambio`, que ya están).

## 6. Pruebas

- **Servicios extraídos:** los tests actuales de presupuesto, ahorros y programaciones siguen pasando; tests nuevos para `validar_presupuesto`, `registrar_aporte`, `crear_meta`, `cambiar_estado` llamados directamente.
- **Plan de presupuestos:** filas que crean, renuevan y actualizan; fila sin categoría omitida; dos filas a la misma categoría sumadas con descripciones unidas; fila de ahorro omitida con indicación de usar `preparar_aporte`; texto distinto a la categoría queda como descripción; confirmación aplica todo en transacción y, si una fila deja de ser válida entre preparar y confirmar, no se aplica nada.
- **Aporte:** normal con monto por defecto de la cuota; normal con monto explícito; extraordinario; meta ambigua devuelve lista; sin cuota habilitada sugiere extraordinario.
- **Meta:** con fecha calcula cuotas; con cuotas calcula fecha; ambos o ninguno pide aclarar; categoría no AHORRO rechazada.
- **Programación:** pausar; reanudar recalcula próxima ejecución; mismo estado no crea tarjeta.
- **Duplicados:** repetir la misma tool en la misma solicitud o reintentar con otro modelo no crea dos acciones.
- **Chat de punta a punta** con el adaptador falso del gateway: el mensaje de la tabla de ejemplo produce una tarjeta de plan y una de aporte.

## 7. Decisiones que quedan para el constructor

- Texto exacto de los resúmenes y de los mensajes de error de las tools (en español, sin emojis, sin detalles técnicos).
- Estilos de la tabla dentro de la tarjeta, siguiendo `agente_financiero.css`.
- Cómo se muestra la descripción en la card de presupuestos de la web, siguiendo su diseño actual.
- Orden interno de las fases, siempre que la web nunca quede rota entre una extracción de servicio y la siguiente.

## 8. Decisiones tomadas tras la revisión (decisión técnica, revisables)

1. Período pasado: se rechaza el plan completo; actual o futuro se acepta.
2. "Actualizar" edita el presupuesto activo existente (conserva rango, historial y gasto); "Renovar" crea uno nuevo exactamente para el mes pedido con `renovar_presupuesto_a_periodo`.
3. Límite por debajo de lo gastado: se permite con nota en la tarjeta.
4. Filas de ahorro: se detectan por categorías AHORRO, metas del usuario y palabras clave; van como aporte y no suman al total.
5. Presupuestos que no están en la tabla se dejan intactos.
6. Aportes: el servicio conserva todas las reglas de la web; se validan al preparar y al confirmar; metas abandonadas admitidas; monto distinto a la cuota permitido con recálculo.
7. Crear meta copia exactamente el comportamiento actual de la web.
8. Deduplicación por `tipo` + `datos`, no por resumen.
9. Ambigüedad de metas o programaciones: la tool devuelve la lista con ids y acepta un id opcional.
10. Reanudar una programación sin próxima ejecución posible: se explica y no se crea tarjeta.
