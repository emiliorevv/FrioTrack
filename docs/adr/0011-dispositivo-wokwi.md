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
- El ESP32 usa un **sensor propio** que se da de alta en Configuración del dashboard (`POST /api/sensores` en la cámara de pescados). Su token se muestra una sola vez y se pega en el firmware. Como el proyecto de Wokwi es público, ese token se rota (`POST /api/sensores/{id}/rotar-token`) después de la defensa.
- El cron ya no pisa una cámara que recibió una lectura real en los últimos 2 minutos, así que mientras el ESP32 corre, la cámara de pescados solo muestra sus datos. Si se apaga, el cron la vuelve a cubrir.
- La regla Sigma de token desde IP desconocida (ADR-0007) va a marcar al ESP32, porque Wokwi sale a internet por su propio gateway. Antes de la demo se agrega esa IP a `IPS_RESTAURANTE`. En la memoria se cuenta como evidencia de Zero Trust: un dispositivo nuevo no se acepta hasta que se registra su origen.
- La lectura exige `ts` con zona horaria, así que el firmware sincroniza la hora por NTP al arrancar.
- El firmware guarda hasta 20 lecturas en un buffer si falla la red y las reenvía al reconectar.
