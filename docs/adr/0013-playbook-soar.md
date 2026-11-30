# ADR-0013: Playbook SOAR con incidentes y línea de tiempo

- Estado: Aceptado
- Fecha: 2026-11-29
- Módulo: security, backend, dashboard

## Contexto
El detector del parcial (ADR-0007) ya responde solo: bloquea la IP en fuerza bruta y desactiva el sensor cuando su token se usa desde una IP desconocida. Pero esa respuesta no deja rastro: no hay incidente, ni pasos con hora, ni cierre. La rúbrica pide demostrar la respuesta automatizada con un playbook SOAR.

## Decisión
Cada alerta de seguridad abre un **incidente** y ejecuta un **playbook** definido en `security/playbooks/`. Cada paso se registra con su hora y resultado en `incidente_pasos`:
1. Contener: bloquear la IP, revocar el token del sensor o marcar la lectura, según la regla.
2. Registrar evidencia: guardar las peticiones que dispararon la regla.
3. Notificar: SMS o notificación al dueño y al jefe de cocina.
4. Esperar atención humana: el incidente queda `abierto` hasta que alguien lo atiende en el panel SIEM.
5. Cerrar: al atenderlo se marca `cerrado` con quién y cuándo.

## Alternativas consideradas
| Opción | A favor | En contra |
|---|---|---|
| **Playbook en Python dentro del detector** | Reusa el detector y sus tests, sin otro servicio | No es una herramienta SOAR comercial |
| Shuffle o TheHive | SOAR real | Otro servicio que desplegar y asegurar |
| Flujo en Node-RED | Visual | Duplica lógica que ya está en el detector |

## Consecuencias
- Dos tablas nuevas, `incidentes` e `incidente_pasos`, con su migración.
- El panel SIEM muestra la línea de tiempo de cada incidente.
- La contención y la apertura del incidente van en la misma transacción: si la contención falla, no queda alerta ni incidente y el siguiente ciclo del detector reintenta. Así un incidente nunca dice "contenido" sin estarlo.
- Los pasos se definen una sola vez en `backend/app/soar.py`; el detector (psycopg) y la API (SQLAlchemy) los usan igual.
