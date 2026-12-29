// Lê a aceleração do MPU-6050 a 1 kHz e envia pela USB uma linha por amostra.
//
// Protocolo (texto, 921600 baud):
//   "ax,ay,az\n"  amostra bruta em contagens do sensor (8192 contagens = 1 g)
//   "#..."        mensagem de estado (#OK, #AVISO ou #ERRO), nunca uma amostra
//
// As amostras vêm da FIFO interna do sensor: é o relógio do próprio MPU-6050 que
// dita o ritmo, então atrasos na USB ou no I2C não distorcem a taxa de amostragem.

#include <Wire.h>

const uint32_t SERIAL_BAUD_RATE = 921600;
const size_t SERIAL_TX_BUFFER_BYTES = 4096;

const int I2C_SDA_PIN = 21;
const int I2C_SCL_PIN = 22;
const uint32_t I2C_CLOCK_HZ = 400000;

const uint8_t MPU_ADDRESS = 0x68;  // AD0 em nível baixo (padrão do módulo GY-521)

// Registradores do MPU-6050
const uint8_t REG_SMPLRT_DIV = 0x19;
const uint8_t REG_CONFIG = 0x1A;
const uint8_t REG_ACCEL_CONFIG = 0x1C;
const uint8_t REG_FIFO_EN = 0x23;
const uint8_t REG_USER_CTRL = 0x6A;
const uint8_t REG_PWR_MGMT_1 = 0x6B;
const uint8_t REG_FIFO_COUNT_H = 0x72;
const uint8_t REG_FIFO_R_W = 0x74;
const uint8_t REG_WHO_AM_I = 0x75;

// Valores de configuração
const uint8_t PWR_DEVICE_RESET = 0x80;
const uint8_t PWR_CLOCK_PLL_GYRO_X = 0x01;
const uint8_t DLPF_184_HZ = 0x01;          // filtro passa-baixa; base de tempo de 1 kHz
const uint8_t SAMPLE_RATE_DIVIDER = 0;     // 1 kHz / (1 + 0) = 1 kHz
const uint8_t ACCEL_RANGE_4G = 0x08;
const uint8_t FIFO_ENABLE_ACCEL = 0x08;
const uint8_t USER_CTRL_FIFO_ENABLE = 0x40;
const uint8_t USER_CTRL_FIFO_RESET = 0x04;

const size_t BYTES_PER_SAMPLE = 6;
const size_t AXES = 3;
// O MPU-6050 original guarda 1024 bytes, mas há clones que guardam só 512. Ao transbordar,
// a fila desalinha os eixos das amostras, então ela é reiniciada ao chegar nesse limite.
const uint16_t FIFO_LIMIT_BYTES = 512;
const uint16_t FIFO_MAX_POSSIBLE_BYTES = 1024;
const size_t BYTES_PER_READ = 120;        // 20 amostras (20 ms): múltiplo de 6 que cabe no buffer do Wire
const size_t SAMPLES_PER_READ = BYTES_PER_READ / BYTES_PER_SAMPLE;
const uint32_t FIFO_POLL_INTERVAL_MS = 5;

// Limites para reconhecer uma leitura corrompida, em contagens do sensor (8192 = 1 g).
// A média de 20 ms fica perto da gravidade, e a vibração real não cobre quase toda a faixa de ±4 g.
const int32_t GRAVITY_JUMP_LIMIT_COUNTS = 2048;
const int32_t READ_RANGE_LIMIT_COUNTS = 24576;
const int32_t GRAVITY_SMOOTHING = 16;
// Passado esse número de recusas seguidas, o sensor mudou mesmo de posição ou levou uma pancada.
const uint8_t IMPLAUSIBLE_READS_TO_ACCEPT = 5;

const uint32_t SENSOR_RETRY_INTERVAL_MS = 1000;
const uint32_t SENSOR_SILENCE_LIMIT_MS = 500;
const uint32_t FAILURE_REPORT_INTERVAL_MS = 5000;

uint32_t lastSampleAtMs = 0;
uint32_t communicationFailures = 0;
uint32_t lastFailureReportAtMs = 0;
int32_t gravityCounts[AXES] = {0, 0, 0};
bool gravityKnown = false;
uint8_t implausibleReads = 0;

bool writeRegister(uint8_t reg, uint8_t value) {
  Wire.beginTransmission(MPU_ADDRESS);
  Wire.write(reg);
  Wire.write(value);
  return Wire.endTransmission() == 0;
}

bool readRegisters(uint8_t reg, uint8_t *buffer, size_t length) {
  Wire.beginTransmission(MPU_ADDRESS);
  Wire.write(reg);
  if (Wire.endTransmission(false) != 0) {
    return false;
  }
  if (Wire.requestFrom(MPU_ADDRESS, static_cast<uint8_t>(length)) != length) {
    return false;
  }
  for (size_t i = 0; i < length; i++) {
    buffer[i] = Wire.read();
  }
  return true;
}

bool resetFifo() {
  return writeRegister(REG_USER_CTRL, USER_CTRL_FIFO_ENABLE | USER_CTRL_FIFO_RESET);
}

bool startSensor() {
  Serial.flush();
  if (!writeRegister(REG_PWR_MGMT_1, PWR_DEVICE_RESET)) {
    return false;
  }
  delay(100);

  // Clones do MPU-6050 respondem outros valores em WHO_AM_I e funcionam com esta
  // configuração, por isso o valor é apenas informado, sem ser usado para recusar o sensor.
  uint8_t whoAmI = 0;
  bool configured = writeRegister(REG_PWR_MGMT_1, PWR_CLOCK_PLL_GYRO_X)
                    && writeRegister(REG_CONFIG, DLPF_184_HZ)
                    && writeRegister(REG_SMPLRT_DIV, SAMPLE_RATE_DIVIDER)
                    && writeRegister(REG_ACCEL_CONFIG, ACCEL_RANGE_4G)
                    && writeRegister(REG_FIFO_EN, FIFO_ENABLE_ACCEL)
                    && resetFifo()
                    && readRegisters(REG_WHO_AM_I, &whoAmI, 1);
  if (!configured) {
    return false;
  }

  Serial.printf("#OK sensor iniciado, WHO_AM_I=0x%02X\n", whoAmI);
  lastSampleAtMs = millis();
  gravityKnown = false;
  implausibleReads = 0;
  return true;
}

void startSensorUntilReady() {
  while (!startSensor()) {
    Serial.println("#ERRO MPU-6050 nao responde: confira VCC, GND, SDA (GPIO21) e SCL (GPIO22)");
    delay(SENSOR_RETRY_INTERVAL_MS);
  }
}

bool readFifoCount(uint16_t &count) {
  uint8_t bytes[2];
  if (!readRegisters(REG_FIFO_COUNT_H, bytes, sizeof(bytes))) {
    return false;
  }
  count = (static_cast<uint16_t>(bytes[0]) << 8) | bytes[1];
  return true;
}

int16_t decodeInt16(const uint8_t *bytes) {
  return static_cast<int16_t>((static_cast<uint16_t>(bytes[0]) << 8) | bytes[1]);
}

void sendSample(const uint8_t *bytes) {
  char line[24];
  int length = snprintf(line, sizeof(line), "%d,%d,%d\n",
                        decodeInt16(bytes), decodeInt16(bytes + 2), decodeInt16(bytes + 4));
  Serial.write(reinterpret_cast<const uint8_t *>(line), length);
}

// A fila só recebe amostras inteiras. Uma contagem fora do múltiplo de 6 mostra que um pulso falso
// tirou bytes a mais da fila e que todas as próximas amostras viriam embaralhadas.
// Ler o que sobra realinha a fila sem escrever no sensor.
void realignFifo() {
  // A contagem pode ter sido lida bem na hora em que uma amostra entrava: é preciso confirmar.
  uint16_t pendingBytes = 0;
  if (!readFifoCount(pendingBytes)) {
    communicationFailures++;
    return;
  }
  size_t extraBytes = pendingBytes % BYTES_PER_SAMPLE;
  if (extraBytes == 0) {
    return;
  }
  uint8_t discarded[BYTES_PER_SAMPLE];
  readRegisters(REG_FIFO_R_W, discarded, extraBytes);
  communicationFailures++;
}

// Com um mau contato no SDA, a leitura continua sem erro, mas chega só com bits 1 ou só com bits 0.
bool sampleIsBlank(const uint8_t *bytes) {
  bool allOnes = true;
  bool allZeros = true;
  for (size_t i = 0; i < BYTES_PER_SAMPLE; i++) {
    allOnes = allOnes && bytes[i] == 0xFF;
    allZeros = allZeros && bytes[i] == 0x00;
  }
  return allOnes || allZeros;
}

bool readingIsPlausible(const uint8_t *bytes) {
  int32_t sums[AXES] = {0, 0, 0};
  int32_t minimums[AXES] = {INT16_MAX, INT16_MAX, INT16_MAX};
  int32_t maximums[AXES] = {INT16_MIN, INT16_MIN, INT16_MIN};
  for (size_t offset = 0; offset < BYTES_PER_READ; offset += BYTES_PER_SAMPLE) {
    if (sampleIsBlank(bytes + offset)) {
      return false;
    }
    for (size_t axis = 0; axis < AXES; axis++) {
      int32_t value = decodeInt16(bytes + offset + 2 * axis);
      sums[axis] += value;
      minimums[axis] = min(minimums[axis], value);
      maximums[axis] = max(maximums[axis], value);
    }
  }

  bool plausible = true;
  for (size_t axis = 0; axis < AXES; axis++) {
    int32_t mean = sums[axis] / static_cast<int32_t>(SAMPLES_PER_READ);
    bool jumped = gravityKnown && abs(mean - gravityCounts[axis]) > GRAVITY_JUMP_LIMIT_COUNTS;
    if (jumped || maximums[axis] - minimums[axis] > READ_RANGE_LIMIT_COUNTS) {
      plausible = false;
    }
  }
  if (!plausible && implausibleReads < IMPLAUSIBLE_READS_TO_ACCEPT) {
    implausibleReads++;
    return false;
  }

  for (size_t axis = 0; axis < AXES; axis++) {
    int32_t mean = sums[axis] / static_cast<int32_t>(SAMPLES_PER_READ);
    gravityCounts[axis] = plausible && gravityKnown
                              ? gravityCounts[axis] + (mean - gravityCounts[axis]) / GRAVITY_SMOOTHING
                              : mean;
  }
  gravityKnown = true;
  implausibleReads = 0;
  return true;
}

void sendPendingSamples() {
  uint16_t pendingBytes = 0;
  if (!readFifoCount(pendingBytes)) {
    communicationFailures++;
    return;
  }

  // Com um mau contato, a contagem chega como 0xFFFF: nenhum modelo de sensor guarda tanto.
  if (pendingBytes > FIFO_MAX_POSSIBLE_BYTES) {
    communicationFailures++;
    return;
  }

  if (pendingBytes >= FIFO_LIMIT_BYTES) {
    // Uma contagem alta pode ser só ruído na linha. Uma escrita corrompida pode travar o sensor
    // até faltar energia, então a fila só é reiniciada se a segunda leitura confirmar.
    if (readFifoCount(pendingBytes) && pendingBytes >= FIFO_LIMIT_BYTES) {
      resetFifo();
      Serial.println("#AVISO FIFO cheia: amostras perdidas");
    } else {
      communicationFailures++;
    }
    return;
  }

  if (pendingBytes % BYTES_PER_SAMPLE != 0) {
    realignFifo();
    return;
  }

  if (pendingBytes < BYTES_PER_READ) {
    delay(FIFO_POLL_INTERVAL_MS);
    return;
  }

  // Se a leitura falhar pela metade, a próxima contagem mostra o desalinhamento.
  uint8_t bytes[BYTES_PER_READ];
  if (!readRegisters(REG_FIFO_R_W, bytes, BYTES_PER_READ) || !readingIsPlausible(bytes)) {
    communicationFailures++;
    return;
  }
  for (size_t offset = 0; offset < BYTES_PER_READ; offset += BYTES_PER_SAMPLE) {
    sendSample(bytes + offset);
  }
  lastSampleAtMs = millis();
}

void reportCommunicationFailures() {
  if (communicationFailures == 0 || millis() - lastFailureReportAtMs < FAILURE_REPORT_INTERVAL_MS) {
    return;
  }
  Serial.printf("#AVISO %lu falhas de comunicacao com o sensor\n", static_cast<unsigned long>(communicationFailures));
  communicationFailures = 0;
  lastFailureReportAtMs = millis();
}

void setup() {
  Serial.setTxBufferSize(SERIAL_TX_BUFFER_BYTES);
  Serial.begin(SERIAL_BAUD_RATE);
  Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN, I2C_CLOCK_HZ);
  startSensorUntilReady();
}

void loop() {
  // Na placa, o pino TX0 fica ao lado do D22 (SCL). Com os dois ativos ao mesmo tempo, as bordas
  // da USB criam pulsos falsos no I2C. Por isso, o sensor só é lido com a transmissão terminada.
  Serial.flush();
  sendPendingSamples();
  reportCommunicationFailures();

  // Uma falha isolada no I2C não justifica reiniciar o sensor. Já um mau contato pode reiniciá-lo
  // por conta própria: ele volta em modo de repouso e fica mudo sem gerar erro de I2C. Por isso,
  // só o silêncio prolongado leva a um novo início.
  if (millis() - lastSampleAtMs > SENSOR_SILENCE_LIMIT_MS) {
    Serial.println("#ERRO comunicacao com o MPU-6050 interrompida, reiniciando o sensor");
    startSensorUntilReady();
  }
}
