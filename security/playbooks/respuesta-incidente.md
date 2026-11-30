# Playbook: respuesta a incidente (`respuesta-incidente-v1`)

Playbook SOAR que se ejecuta solo cada vez que una regla Sigma de `security/siem/` se dispara (ADR-0013). La definición de los pasos vive en `backend/app/soar.py`; el detector y la API la usan igual.

| Campo | Valor |
|---|---|
| Disparador | Cualquier alerta del detector: fuerza bruta, token desde IP desconocida o lecturas imposibles |
| Responsable | Dueño o jefe de cocina del restaurante |
| Dónde se ve | Panel SIEM del dashboard (`GET /api/seguridad/incidentes`) |
| Criterio de cierre | Un usuario con rol `dueno` o `jefe_cocina` lo atiende |

## Pasos

| # | Paso | Automático | Qué hace |
|---|---|---|---|
| 1 | Contener | Sí | Según la regla: bloquea la IP 60 min, revoca el token del sensor o marca la lectura como sospechosa |
| 2 | Evidencia | Sí | Guarda en la línea de tiempo lo que disparó la regla (intentos, ventana, rutas, sensor o salto de temperatura) |
| 3 | Notificar | Sí | Aviso en el panel SIEM; en producción, SMS al responsable (ADR-0008) |
| 4 | Atención | No | Queda pendiente hasta que alguien lo revisa en el panel |
| 5 | Cierre | Sí, al atender | Cierra el incidente con quién y cuándo |

Si la contención falla, la alerta y el incidente se revierten juntos y el siguiente ciclo del detector lo reintenta. Así nunca queda un incidente que dice "contenido" sin estarlo.

## Cómo demostrarlo

1. Correr el ataque: `PYTHONPATH=. backend/.venv/bin/python security/ataque.py --intentos 15` (ver `security/README.md`).
2. Correr el detector: `PYTHONPATH=. backend/.venv/bin/python -m security.detector --once`.
3. En el panel SIEM aparece el incidente con los pasos 1 a 3 en verde y 4 y 5 pendientes.
4. Atenderlo desde el panel: los 5 pasos quedan en verde y el incidente se cierra.

Sin correr scripts, el botón de ataque del panel de demo (`POST /api/demo/ataque`) abre un incidente igual, con la contención marcada como simulada.
