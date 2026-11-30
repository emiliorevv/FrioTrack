# ADR-0012: ERP simulado como servicio aparte con webhook firmado

- Estado: Aceptado
- Fecha: 2026-11-29
- Módulo: erp-sim, backend

## Contexto
La rúbrica pide que el flujo de datos se integre con un sistema empresarial (ERP/MES/CRM simulado). En el parcial la lógica de lotes y merma vive dentro de la API (`backend/app/erp/`), así que no se ve una integración entre sistemas.

## Decisión
Se agrega `erp-sim/`, un **mini ERP en FastAPI desplegado como otro servicio gratis en Render**. Cuando FríoTrack registra una merma, manda un **webhook firmado con HMAC-SHA256** al ERP. El ERP registra un ajuste de inventario con su costo y genera una orden de compra para reponer el producto. Tiene una página HTML que lista ambas cosas.

## Alternativas consideradas
| Opción | A favor | En contra |
|---|---|---|
| **Mini ERP propio** | Se controla el contrato, se despliega gratis, demo simple | No es un ERP comercial |
| Odoo Community | ERP real con inventario y compras | Pesado de desplegar y configurar para 3 días |
| Dejar el módulo dentro de la API | Cero trabajo | No hay integración entre sistemas que mostrar |

## Consecuencias
- El secreto HMAC vive en las variables de entorno de los dos servicios, nunca en el código.
- El ERP rechaza con `401` un webhook sin firma válida o con más de 5 minutos de antigüedad.
- Si el ERP está caído, FríoTrack guarda el envío como `pendiente` y lo reintenta; la merma no se pierde.
