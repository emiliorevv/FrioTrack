# ADR-0011: Nodo IoT de cámara simulado con ESP32 en Wokwi

- Estado: Aceptado
- Fecha: 2026-11-29
- Módulo: iot, backend

## Contexto
El ordinario pide simular la captura de variables físicas con una plataforma de simulación de hardware (Wokwi, Node-RED o scripts de telemetría) y entregar un link al entorno activo. El simulador Python del parcial genera datos, pero no representa un dispositivo físico: no hay microcontrolador, sensores ni firmware.

## Decisión
Una de las cinco cámaras (pescados, `S-PES-01`) la mide un **ESP32 simulado en Wokwi** con un sensor de temperatura **DS18B20**, un **DHT22** para humedad y un **switch de puerta**. El firmware lee cada 10 s y manda la lectura a `POST /api/telemetria` por HTTPS con su token de sensor, igual que un dispositivo real (ADR-0003). Las otras cuatro cámaras siguen con el simulador y el cron.

## Alternativas consideradas
| Opción | A favor | En contra |
|---|---|---|
| **ESP32 en Wokwi** | Recomendado por el curso, firmware real (Arduino), link público para compartir, red con salida a internet | La red simulada es más lenta; hay que manejar reconexión |
| Node-RED | Flujos visuales, bueno como gateway | No simula hardware, solo mensajes |
| Solo el simulador Python | Ya funciona | No representa un dispositivo físico; la rúbrica pide simulación de hardware |

## Consecuencias
- El sensor `S-PES-01` usa un token propio que se pega como constante en el firmware de Wokwi (es un token de demo, se rota al terminar).
- Si el ESP32 no está corriendo, esa cámara no recibe lecturas del cron para que no se mezclen dos fuentes; el simulador la cubre solo si se pide.
- El firmware guarda hasta 20 lecturas en un buffer si falla la red y las reenvía al reconectar.
