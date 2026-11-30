# Nodo IoT en Wokwi

ESP32 simulado que mide la cámara de pescados y manda lecturas reales a la API (ADR-0011).

| Pieza | Pin | Qué representa |
|---|---|---|
| DS18B20 | GPIO 4 | Temperatura de la cámara (con resistencia pull-up de 4.7 kΩ) |
| DHT22 | GPIO 15 | Humedad relativa |
| Switch deslizable | GPIO 18 | Sensor magnético de puerta: de un lado cerrada, del otro abierta |
| LED rojo + buzzer | GPIO 21 y 23 | Alarma local cuando la temperatura sale de 0–2 °C |
| LED verde | GPIO 22 | WiFi conectado y última lectura aceptada |

## Cómo dejarlo corriendo

1. En el dashboard, entra a **Configuración** y da de alta un sensor nuevo en la cámara de pescados. Copia el `sensor_id` y el token (se muestra una sola vez).
2. En [wokwi.com](https://wokwi.com) crea un proyecto **ESP32** y reemplaza `sketch.ino` y `diagram.json` con los de esta carpeta. Agrega `libraries.txt` desde el botón de librerías (o pega el archivo).
3. En `sketch.ino` pega el `SENSOR_ID` y el `SENSOR_TOKEN`. Revisa que `API_URL` sea la URL de Render.
4. Antes de correrlo, despierta la API abriendo `/docs` en el navegador (Render gratis tarda en arrancar).
5. Dale a ▶. En el monitor serial debe salir `POST ... -> 202` cada 10 s.
6. Guarda el proyecto y copia el link para el README y la memoria.

## La primera vez: la IP de Wokwi

La regla Sigma de token desde IP desconocida va a marcar al ESP32, porque Wokwi sale a internet por su propio gateway, y el detector le revoca el token. Es Zero Trust funcionando: un dispositivo no se acepta hasta que se conoce su origen.

1. Corre el detector en modo prueba: `PYTHONPATH=. backend/.venv/bin/python -m security.detector --once --dry-run` desde la raíz del repo. La alerta trae la IP de origen.
2. Agrega esa IP a `IPS_RESTAURANTE` (separada por coma) donde corre el detector.
3. Si el detector ya desactivó el sensor, reactívalo en Configuración.

## En la demo

- **Falla de compresor:** haz clic en el DS18B20 y sube la temperatura a 6 °C. Se prende el LED rojo y en el dashboard la cámara pasa a riesgo.
- **Puerta abierta:** mueve el switch. La lectura llega con `puerta_abierta: true`.
- **Corte de internet:** detén la red o la API; el monitor serial muestra cómo crecen las pendientes en el buffer y cómo se vacían al volver.

Después de la defensa, rota el token del sensor (`POST /api/sensores/{id}/rotar-token`), porque el proyecto de Wokwi es público.
