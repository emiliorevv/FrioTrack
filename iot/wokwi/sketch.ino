/*
 * FríoTrack — nodo IoT de cámara fría (ESP32 simulado en Wokwi, ADR-0011).
 *
 * Mide la cámara de pescados y manda cada lectura a la API de FríoTrack:
 *   - DS18B20 (GPIO 4): temperatura de la cámara, el sensor que se usa en cámaras reales.
 *   - DHT22 (GPIO 15): humedad relativa.
 *   - Switch de puerta (GPIO 18): en un equipo real es un sensor magnético (reed switch).
 *   - LED rojo (GPIO 21) y buzzer (GPIO 23): alarma local cuando la cámara sale de rango.
 *   - LED verde (GPIO 22): encendido mientras hay WiFi y la última lectura llegó.
 *
 * Flujo: lee cada INTERVALO_MS, arma el JSON del contrato (docs/contrato-api.md)
 * y hace POST /api/telemetria con el token propio del sensor. Si la red o la API
 * fallan, la lectura se guarda en un buffer circular y se reenvía al reconectar.
 *
 * En la demo: mueve la temperatura del DS18B20 (clic en el sensor) o cambia el
 * switch de puerta, y la alerta aparece en el dashboard en vivo.
 */

#include <WiFi.h>
#include <WiFiClientSecure.h>
#include <HTTPClient.h>
#include <OneWire.h>
#include <DallasTemperature.h>
#include <DHT.h>
#include <ArduinoJson.h>
#include <time.h>

// ---------- Configuración (se llena al dar de alta el sensor) ----------
// URL pública de la API en Render, sin "/" al final.
const char *API_URL = "https://friotrack-api-sw23.onrender.com";
// Sensor creado en Configuración del dashboard para la cámara de pescados.
// El token se muestra una sola vez al crearlo; se rota después de la defensa
// porque este proyecto de Wokwi es público.
const char *SENSOR_ID = "PEGAR_SENSOR_ID";
const char *SENSOR_TOKEN = "PEGAR_TOKEN";
const int CAMARA_ID = 1;  // 1 = pescados en el seed

// Rango NOM-251 de la cámara de pescados, solo para la alarma local.
// La regla de negocio real (tiempos de riesgo, lotes) la decide la API.
const float TEMP_MIN_C = 0.0;
const float TEMP_MAX_C = 2.0;

// Red de Wokwi: da salida a internet sin contraseña.
const char *WIFI_SSID = "Wokwi-GUEST";
const char *WIFI_PASS = "";

const unsigned long INTERVALO_MS = 10000;  // una lectura cada 10 s
const int TAM_BUFFER = 20;                 // lecturas guardadas si no hay red

// ---------- Pines ----------
const int PIN_TEMP = 4;
const int PIN_DHT = 15;
const int PIN_PUERTA = 18;
const int PIN_LED_ROJO = 21;
const int PIN_LED_VERDE = 22;
const int PIN_BUZZER = 23;

OneWire oneWire(PIN_TEMP);
DallasTemperature sensorTemp(&oneWire);
DHT sensorHum(PIN_DHT, DHT22);

struct Lectura {
  char ts[25];  // ISO 8601 en UTC, p. ej. 2026-12-02T19:05:00Z
  float temperatura;
  float humedad;
  bool puertaAbierta;
};

// Buffer circular: si se llena, se descarta la lectura más vieja.
Lectura buffer[TAM_BUFFER];
int inicio = 0;
int cantidad = 0;

unsigned long ultimaLectura = 0;

void conectarWifi() {
  if (WiFi.status() == WL_CONNECTED) return;
  Serial.print("Conectando a WiFi");
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  for (int i = 0; i < 40 && WiFi.status() != WL_CONNECTED; i++) {
    delay(250);
    Serial.print(".");
  }
  Serial.println(WiFi.status() == WL_CONNECTED ? " conectado" : " sin red");
}

// La API exige `ts` con zona horaria, así que la hora se sincroniza por NTP.
void sincronizarHora() {
  configTime(0, 0, "pool.ntp.org", "time.google.com");
  struct tm t;
  for (int i = 0; i < 20 && !getLocalTime(&t, 500); i++) {
    Serial.println("Esperando hora NTP...");
  }
}

bool horaActual(char *destino, size_t tam) {
  struct tm t;
  if (!getLocalTime(&t, 100)) return false;
  strftime(destino, tam, "%Y-%m-%dT%H:%M:%SZ", &t);
  return true;
}

void guardar(const Lectura &l) {
  int pos = (inicio + cantidad) % TAM_BUFFER;
  if (cantidad == TAM_BUFFER) {
    inicio = (inicio + 1) % TAM_BUFFER;  // se pierde la más vieja
  } else {
    cantidad++;
  }
  buffer[pos] = l;
}

// Regresa el código HTTP, o un número negativo si no hubo conexión.
int enviar(const Lectura &l) {
  JsonDocument doc;
  doc["sensor_id"] = SENSOR_ID;
  doc["camara_id"] = CAMARA_ID;
  doc["ts"] = l.ts;
  doc["temperatura_c"] = l.temperatura;
  doc["humedad_pct"] = l.humedad;
  doc["puerta_abierta"] = l.puertaAbierta;
  String cuerpo;
  serializeJson(doc, cuerpo);

  // En el simulador no se valida el certificado de Render. En un equipo real
  // se fija el certificado raíz con client.setCACert() (ver ADR-0011).
  WiFiClientSecure client;
  client.setInsecure();
  HTTPClient http;
  http.setTimeout(8000);
  http.begin(client, String(API_URL) + "/api/telemetria");
  http.addHeader("Content-Type", "application/json");
  http.addHeader("Authorization", String("Bearer ") + SENSOR_TOKEN);
  int codigo = http.POST(cuerpo);
  http.end();
  Serial.printf("POST %s -> %d\n", cuerpo.c_str(), codigo);
  return codigo;
}

// Manda las lecturas pendientes en orden, de la más vieja a la más nueva.
void vaciarBuffer() {
  while (cantidad > 0 && WiFi.status() == WL_CONNECTED) {
    int codigo = enviar(buffer[inicio]);
    if (codigo == 202 || codigo == 200) {
      inicio = (inicio + 1) % TAM_BUFFER;
      cantidad--;
      digitalWrite(PIN_LED_VERDE, HIGH);
    } else if (codigo == 401 || codigo == 403 || codigo == 422) {
      // Rechazo definitivo: token revocado, IP bloqueada o lectura inválida.
      // Reintentar no lo arregla, así que se descarta y se avisa por serial.
      Serial.println("La API rechazó la lectura; revisa el token o la IP en IPS_RESTAURANTE");
      inicio = (inicio + 1) % TAM_BUFFER;
      cantidad--;
      digitalWrite(PIN_LED_VERDE, LOW);
    } else {
      // Red caída o Render despertando: se queda en el buffer para el siguiente ciclo.
      digitalWrite(PIN_LED_VERDE, LOW);
      break;
    }
  }
}

void alarmaLocal(float temperatura) {
  bool fueraDeRango = temperatura < TEMP_MIN_C || temperatura > TEMP_MAX_C;
  digitalWrite(PIN_LED_ROJO, fueraDeRango ? HIGH : LOW);
  if (fueraDeRango) {
    tone(PIN_BUZZER, 2000, 200);
  } else {
    noTone(PIN_BUZZER);
  }
}

void setup() {
  Serial.begin(115200);
  pinMode(PIN_PUERTA, INPUT_PULLUP);  // LOW = imán junto, puerta cerrada
  pinMode(PIN_LED_ROJO, OUTPUT);
  pinMode(PIN_LED_VERDE, OUTPUT);
  pinMode(PIN_BUZZER, OUTPUT);
  sensorTemp.begin();
  sensorHum.begin();
  conectarWifi();
  sincronizarHora();
}

void loop() {
  if (millis() - ultimaLectura < INTERVALO_MS && ultimaLectura != 0) return;
  ultimaLectura = millis();

  sensorTemp.requestTemperatures();
  float temperatura = sensorTemp.getTempCByIndex(0);
  float humedad = sensorHum.readHumidity();
  bool puertaAbierta = digitalRead(PIN_PUERTA) == HIGH;

  if (temperatura == DEVICE_DISCONNECTED_C || isnan(humedad)) {
    Serial.println("Falla de sensor: no se manda la lectura");
    return;
  }

  alarmaLocal(temperatura);

  Lectura l;
  if (!horaActual(l.ts, sizeof(l.ts))) {
    Serial.println("Sin hora NTP todavía: no se puede fechar la lectura");
    sincronizarHora();
    return;
  }
  l.temperatura = temperatura;
  l.humedad = humedad;
  l.puertaAbierta = puertaAbierta;
  guardar(l);

  conectarWifi();
  vaciarBuffer();
  Serial.printf("Pendientes en buffer: %d\n", cantidad);
}
