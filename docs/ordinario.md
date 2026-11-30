# Ordinario: prototipo end-to-end

El ordinario lleva FríoTrack del prototipo alfa a un prototipo de extremo a extremo. Se califica con 5 criterios de 2 puntos cada uno.

| Criterio | Qué se agrega | ADR |
|---|---|---|
| 1. Simulación de hardware (IIoT) | ESP32 en Wokwi con DS18B20, DHT22 y switch de puerta | [0011](adr/0011-dispositivo-wokwi.md) |
| 2. Software y sistemas empresariales | Mini ERP aparte que recibe la merma por webhook firmado | [0012](adr/0012-erp-simulado.md) |
| 3. Ciberseguridad SOC | Playbook SOAR con incidentes y línea de tiempo | [0013](adr/0013-playbook-soar.md) |
| 4. Cloud y roadmap | Arquitectura, servitización, retos y roadmap con KPIs | En la memoria técnica |
| 5. Defensa y demo | Guion de 7 min y demo en vivo | [modo-demo.md](modo-demo.md) |

## Plan de PRs

1. `docs`: este plan y los ADRs 0011 a 0013.
2. `feat(iot)`: nodo ESP32 en Wokwi (`iot/wokwi/`).
3. `feat(security)`: playbook SOAR, incidentes y pasos.
4. `feat(dashboard)`: incidentes en el panel SIEM.
5. `feat(erp-sim)`: mini ERP y webhook firmado.
6. `feat(dashboard)`: estado del envío al ERP en merma.
7. `docs`: README final con los links de Wokwi, la API, el dashboard y el ERP.

## Flujo de la demo

1. Wokwi corriendo y el dashboard abierto en el celular.
2. Subir la temperatura del DS18B20 o abrir la puerta: llega la alerta en vivo.
3. Marcar la merma del lote: aparece el ajuste y la orden de compra en el ERP.
4. Correr `security/ataque.py`: se abre un incidente y el playbook ejecuta sus pasos.
