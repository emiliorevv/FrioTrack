# ERP simulado

Sistema empresarial del restaurante para la integración del ordinario (ADR-0012). Es un servicio aparte de la API: FríoTrack le avisa de cada merma por un webhook firmado y el ERP registra el ajuste de inventario y la orden de compra para reponer el producto.

| Ruta | Qué hace |
|---|---|
| `POST /webhooks/merma` | Recibe la merma. Verifica la firma HMAC y que no tenga más de 5 minutos. Es idempotente por `evento_id` |
| `GET /` | Página con las órdenes de compra y los ajustes, se refresca cada 15 s |
| `GET /api/ordenes` | Las mismas órdenes en JSON |
| `GET /health` | Para el health check de Render |

## Cómo se conecta con FríoTrack

1. Un lote pasa a merma, por telemetría o a mano desde el inventario, y queda con `erp_estado = "pendiente"`.
2. La API manda el webhook: enseguida si la merma fue manual, y en el siguiente tick del cron (cada minuto) si fue por telemetría.
3. Si el ERP responde, el lote guarda el folio de la orden (`erp_referencia`, por ejemplo `OC-00001`) y queda `enviado`. Si el ERP está dormido o caído, queda `error` y el cron lo reintenta hasta 10 veces.

La firma es `X-FrioTrack-Firma: sha256=<HMAC-SHA256(secreto, "<timestamp>." + cuerpo)>` con `X-FrioTrack-Timestamp` en segundos Unix.

## Correrlo en local

```bash
cd erp-sim
python -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
ERP_WEBHOOK_SECRET=dev .venv/bin/uvicorn erp:create_app --factory --port 8100
```

Y en `backend/.env`: `ERP_URL=http://127.0.0.1:8100` y `ERP_WEBHOOK_SECRET=dev`. Sin `DATABASE_URL` el ERP usa SQLite (`erp.db`).

## Desplegarlo en Render

El servicio `friotrack-erp` ya está en `render.yaml`. Al sincronizar el blueprint:

1. En `friotrack-erp` pon `DATABASE_URL` (la misma de Supabase sirve, porque solo crea tablas `erp_*`) y un `ERP_WEBHOOK_SECRET` nuevo (`openssl rand -hex 32`).
2. En `friotrack-api` pon `ERP_URL` con la URL pública del ERP y el mismo `ERP_WEBHOOK_SECRET`.

## Pruebas

```bash
.venv/bin/ruff check . && .venv/bin/pytest -q
```
