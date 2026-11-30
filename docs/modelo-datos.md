# Modelo de datos

Tablas de Postgres (Supabase) que usan el backend y el módulo de seguridad. El backend es dueño de todas; seguridad lee `logs_acceso` y `lecturas`, y escribe solo en `alertas_seguridad` e `ips_bloqueadas`.

> La fuente de verdad del esquema son los modelos de `backend/app/db/models.py` y las migraciones de `backend/alembic/versions/` (ver [migraciones.md](migraciones.md)). Este documento describe el modelo; los cambios de esquema van por una migración nueva, nunca editando el SQL Editor de Supabase.

Convenciones:
- Fechas en UTC (`timestamptz`). El dashboard las muestra en hora de Mérida.
- Dinero en pesos MXN con `numeric(10,2)`.
- Nombres de tablas y columnas en español, en minúsculas y con guion bajo, igual que el contrato de la API.

## Diagrama

```
restaurantes 1───* usuarios
      │ 1
      └───* camaras 1───* lotes
             │ 1
             ├───* sensores
             ├───* lecturas
             └───* alertas

logs_acceso ──> (lo lee el detector SIEM)
alertas_seguridad        ips_bloqueadas <── (lo escribe el detector, lo lee la API)
```

## Tenant

### `restaurantes`
| Columna | Tipo | Notas |
|---|---|---|
| `id` | `serial` PK | 1 = `FríoTrack Demo` |
| `nombre` | `text` | |
| `creado_en` | `timestamptz` | Default `utcnow` |

El restaurante 1 lo inserta la migración `0002`; el seed lo reutiliza y no lo
duplica. Con `AUTH_REQUERIDA=0` (local y pruebas) todas las consultas operan
sobre ese tenant. `usuarios` y `camaras` guardan `restaurante_id` (FK a
`restaurantes.id` + índice `ix_<tabla>_restaurante_id`): son la fuente de
verdad. `lotes`, `alertas`, `lecturas` y `sensores` no la llevan y derivan el
tenant de su cámara (join), para que no existan dos valores que puedan
divergir. `logs_acceso`, `alertas_seguridad` e `ips_bloqueadas` siguen globales
porque pertenecen al SIEM de la plataforma. Ver [multi-tenant.md](multi-tenant.md).

## Operación (ERP/MES)

### `camaras`
| Columna | Tipo | Notas |
|---|---|---|
| `id` | `serial` PK | Sin id fijo: lo asigna la secuencia (el seed usa 1 a 5 en una base nueva) |
| `restaurante_id` | `int` FK | Tenant dueño de la cámara |
| `es_demo` | `bool` | Solo las cámaras del seed reciben el tick simulado |
| `nombre` | `text` | "Pescados y mariscos" |
| `rango_min_c` | `numeric(4,1)` | |
| `rango_max_c` | `numeric(4,1)` | |
| `min_para_riesgo` | `int` | Minutos fuera de rango para pasar lotes a `en_riesgo` |
| `min_para_merma` | `int` | Minutos fuera de rango para pasar lotes a `merma` |
| `estado` | `text` | `en_rango`, `alerta`, `critica` |
| `fuera_de_rango_desde` | `timestamptz` null | Se llena al salir de rango y se borra al volver |
| `puerta_abierta_desde` | `timestamptz` null | Igual, para la puerta |
| `ultima_lectura_id` | `int` null | FK a `lecturas`, para responder rápido `GET /camaras` |

### `sensores`
| Columna | Tipo | Notas |
|---|---|---|
| `id` | `text` PK | `S-PES-01`, `S-CAR-01`, `S-LAC-01`, `S-VER-01`, `S-CON-01` en el seed; `S-` + 8 hex si lo crea la API |
| `camara_id` | `int` FK | Un sensor solo puede escribir en su cámara |
| `token_hash` | `text` | SHA-256 del token; el token en claro nunca se guarda |
| `activo` | `bool` | Revocar un token = poner `false` |
| `ultima_lectura_en` | `timestamptz` null | Caché de la última lectura real; la mantiene la ingesta y la usa `GET /sensores` |

El token en claro **nunca** se guarda: la API y la base guardan únicamente el
SHA-256 en `token_hash`, y la autenticación del sensor compara el hash. Los
sensores dados de alta por API (`POST /camaras/{id}/sensores`) viven en esta
tabla, con id generado por el servidor, y su token en claro se muestra una sola
vez; la rotación (`POST /sensores/{id}/rotar-token`) reemplaza el hash y
invalida el anterior al instante.

`SENSOR_TOKENS` solo **siembra** los cinco sensores de la demo la primera vez
(cuando el restaurante demo todavía no tiene cámaras). `cargar_seed()` no toca
los sensores si el demo ya tiene cámaras, así que en producción los sensores se
administran con el CRUD, no con la variable de entorno.

### `lecturas`
| Columna | Tipo | Notas |
|---|---|---|
| `id` | `bigserial` PK | |
| `camara_id` | `int` FK | |
| `sensor_id` | `text` FK | `SIM-CRON` cuando la genera `/simulador/tick` |
| `ts` | `timestamptz` | La hora que manda el sensor |
| `recibida_en` | `timestamptz` | La hora del servidor; **las reglas de tiempo usan esta** para no depender del reloj del sensor |
| `temperatura_c` | `numeric(4,1)` | |
| `humedad_pct` | `numeric(4,1)` | |
| `puerta_abierta` | `bool` | |
| `sospechosa` | `bool` | La marca el detector (regla de lecturas imposibles) |

Índices: `(camara_id, recibida_en desc)` para las gráficas y `(sensor_id)` para
la baja de sensores y los filtros por sensor.

### `lotes`
| Columna | Tipo | Notas |
|---|---|---|
| `id` | `serial` PK | |
| `producto` | `text` | "Robalo fresco" |
| `camara_id` | `int` FK | |
| `cantidad` | `numeric(8,2)` | |
| `unidad` | `text` | `kg`, `l`, `pz` |
| `costo_total_mxn` | `numeric(10,2)` | |
| `caducidad` | `date` | |
| `estado` | `text` | `ok`, `en_riesgo`, `merma` |
| `merma_en` | `timestamptz` null | Cuándo pasó a merma; con esto salen los KPIs de merma del día y del mes |

El estado normal lo maneja el ERP con las reglas de temperatura; al crear o
mover un lote, la API lo inicializa con la ventana actual de su cámara (`ok`,
`en_riesgo` o `merma`). Para una pérdida manual se usa `POST /lotes/{id}/merma`,
que marca `merma` y `merma_en` sin borrar la fila. Un lote en `merma` **no se
elimina ni se modifica** (`409`): es historial y alimenta los KPIs de merma. Los
lotes `ok`/`en_riesgo` sí se pueden editar y borrar.

Columnas del envío al ERP simulado (ADR-0012, migración 0006): `erp_estado` (`text` null: `pendiente`, `enviado` o `error`), `erp_referencia` (`text` null, folio de la orden de compra), `erp_intentos` (`int`, default 0, máximo 10) y `erp_sincronizado_en` (`timestamptz` null). Funcionan como outbox: el tick del cron manda los pendientes. Las tablas del ERP (`erp_ajustes_inventario`, `erp_ordenes_compra`) las crea `erp-sim/` y las migraciones del backend las ignoran.

### `alertas`
| Columna | Tipo | Notas |
|---|---|---|
| `id` | `serial` PK | |
| `camara_id` | `int` FK | La alerta hereda el tenant de esta cámara |
| `tipo` | `text` | `temperatura` o `puerta` |
| `abierta_en` | `timestamptz` | |
| `cerrada_en` | `timestamptz` null | Nulo = activa |
| `temperatura_max_c` | `numeric(4,1)` null | La peor lectura mientras estuvo abierta |
| `atendida_por` | `int` null | FK a `usuarios` |
| `atendida_en` | `timestamptz` null | Para el KPI de tiempo de respuesta |
| `nota` | `text` null | |
| `sms_enviados` | `int` | 1 al abrir, 2 si pasó a merma |

Solo puede haber una alerta abierta por cámara y tipo.

### `usuarios`
| Columna | Tipo | Notas |
|---|---|---|
| `id` | `serial` PK | |
| `restaurante_id` | `int` FK | Tenant del usuario; viaja en el JWT |
| `usuario` | `text` unique | Único a nivel global; identificador de login, se guarda en minúsculas y puede ser el correo |
| `password_hash` | `text` | PBKDF2 o bcrypt, nunca en claro |
| `rol` | `text` | `dueno` (todo el restaurante y atiende alertas), `jefe_cocina` (ve todo y atiende) o `gerente` (solo consulta) |
| `telefono` | `text` null | A dónde llegan los SMS (formato `+52...`) |

## Seguridad (SOC)

### `logs_acceso`
Una fila por petición, con exactamente los campos del formato de logs del [contrato de la API](contrato-api.md#logs-de-acceso-para-el-módulo-de-seguridad).

| Columna | Tipo | Notas |
|---|---|---|
| `id` | `bigserial` PK | |
| `ts` | `timestamptz` | |
| `ip_origen` | `text` | La IP real del cliente: el **último** valor de `X-Forwarded-For` que agrega Render, no el primero, porque el primero lo puede falsificar el cliente |
| `metodo` | `text` | |
| `ruta` | `text` | Sin query string (el token del stream nunca se guarda) |
| `status` | `int` | |
| `credencial` | `text` | `sensor`, `cron`, `usuario`, `registro`, `ninguna` |
| `sujeto` | `text` null | `sensor_id` o usuario |
| `user_agent` | `text` | |
| `latencia_ms` | `int` | |

Índice: `(ruta, status, ts desc)` y `(ip_origen, ts desc)`.

### `alertas_seguridad`
| Columna | Tipo | Notas |
|---|---|---|
| `id` | `serial` PK | |
| `regla_id` | `text` | El `id` de la regla Sigma que la disparó |
| `regla` | `text` | Título corto |
| `severidad` | `text` | `low`, `medium`, `high`, `critical` (como Sigma) |
| `ts` | `timestamptz` | |
| `ip_origen` | `text` null | |
| `detalle` | `jsonb` | Conteos, sensor, lecturas involucradas |
| `accion` | `text` | `bloquear_ip`, `revocar_token`, `marcar_lecturas` |

### `ips_bloqueadas`
| Columna | Tipo | Notas |
|---|---|---|
| `ip` | `text` PK | |
| `hasta` | `timestamptz` | |
| `motivo` | `text` | `regla_id` que la bloqueó |

La API revisa esta tabla al inicio de cada petición: si la IP está bloqueada y `hasta` no ha pasado, responde `403` sin procesar nada (y lo registra en `logs_acceso`).

### `incidentes`
Uno por alerta de seguridad, abierto por el playbook SOAR (ADR-0013). Lo escribe el detector, o `POST /demo/ataque` en la demo.

| Columna | Tipo | Notas |
|---|---|---|
| `id` | `serial` PK | |
| `alerta_id` | `int` FK → `alertas_seguridad.id`, único | Se borra con la alerta |
| `playbook` | `text` | `respuesta-incidente-v1` |
| `estado` | `text` | `abierto` o `cerrado` |
| `abierto_en` | `timestamptz` | |
| `cerrado_en` | `timestamptz` null | |
| `cerrado_por` | `text` null | Login de quien lo atendió |

### `incidente_pasos`
| Columna | Tipo | Notas |
|---|---|---|
| `id` | `serial` PK | |
| `incidente_id` | `int` FK → `incidentes.id`, índice | |
| `orden` | `int` | 1 a 5 |
| `paso` | `text` | `contener`, `evidencia`, `notificar`, `atencion`, `cierre` |
| `estado` | `text` | `ok`, `pendiente` o `fallido` |
| `detalle` | `text` | Qué se hizo, en una línea |
| `ts` | `timestamptz` null | Null mientras está pendiente |

## Datos iniciales (seed)

El backend crea las tablas y carga esto si la base está vacía:

- El restaurante demo (`id 1`, `FríoTrack Demo`), si la migración no lo creó ya.
- Las 5 cámaras del restaurante demo con los rangos y tiempos del README, marcadas
  `es_demo=true`. No llevan id fijo: la secuencia los asigna y el seed remapea
  sensores y lotes a las cámaras recién creadas, así que no choca con cámaras de
  otros tenants que ya ocupen un id.
- Un sensor por cámara (el tenant se deriva de la cámara).
- 2 o 3 lotes por cámara con costos realistas (por ejemplo: robalo 12 kg $3,240; camarón 5 kg $1,610; arrachera 10 kg $3,100; pechuga 15 kg $1,650; crema 6 l $420; queso Oaxaca 4 kg $640; lechuga 20 pz $300; cilantro y hierbas $180; papas congeladas 10 kg $520; helado 8 l $760).
- Tres usuarios del restaurante demo: `jefe` (`jefe_cocina`), `gerente` (`gerente`) y `dueno` (`dueno`, el que usa la demo), con contraseña desde una variable de entorno. El sign-up crea un usuario `dueno` por cada restaurante nuevo. `init_db` garantiza estos tres usuarios aunque la base ya tenga cámaras, sin resetear contraseñas existentes.
