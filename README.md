# 🚀 PICO2W_RP2350_AWS_IOT_CORECHIP

Interface gráfica touch screen em **MicroPython** para a **Raspberry Pi Pico 2 W (RP2350)** acoplada ao módulo display capacitivo **EP-0172 (ST7796S + GT911)**, com gerenciamento completo de redes Wi-Fi e painel de diagnóstico e telemetria integrado à infraestrutura **AWS IoT Cloud** (Broker MQTT Mosquitto no Amazon EC2, testes HTTP e upload de arquivos para o Amazon S3).

---

## 📋 Visão Geral do Projeto

Este projeto transforma a **Raspberry Pi Pico 2 W** em um terminal embarcado interativo de diagnóstico IoT e validação de conectividade em nuvem. A interface roda em modo paisagem com renderização otimizada via `@micropython.viper` e suporte total ao toque capacitivo.

### Principais Funcionalidades

* **Tela Inicial (`SPLASH`):** Apresentação de 5 segundos com barra de progresso animada e avanço imediato por toque.
* **Menu Principal (`HOME`):** Navegação rápida por botões táteis com feedback sonoro (PWM Buzzer) e indicador de status Wi-Fi em tempo real.
* **1. SISTEMA (`SISTEMA`):** Monitoramento de hardware do microcontrolador **RP2350** (frequência de clock em 200 MHz, memória RAM livre em KB, SSID conectado e endereço IP local).
* **2. SETTINGS (`WIFI_SCAN` / `WIFI_PWD` / `WIFI_STATUS`):**
  * Varredura ativa de redes Wi-Fi (`802.11n` via chip **CYW43439**) ordenadas por intensidade de sinal (`RSSI`).
  * Lista paginada com barra de rolagem lateral tátil (`^`, `v` e salto de página).
  * Teclado virtual completo na tela com alternância entre letras minúsculas (`abc`), maiúsculas (`ABC`), símbolos/números (`#?1`) e modo de ocultação/exibição de senha (`OCL`/`VER`).
  * Persistência automática de credenciais Wi-Fi no firmware do rádio CYW43439.
* **3. SENSORES (`SENSORES`):**
  * Leitura do sensor de temperatura interno do núcleo **RP2350** (`ADC(4)`) com conversão em °C e tensão de referência.
  * Leitura em tempo real dos canais analógicos externos (`GP26`, `GP27` e `GP28`).
  * Monitoramento de intensidade de sinal `RSSI` (dBm) e guia técnico de expansão I2C (`GP8`/`GP9`).
* **4. AWS (`AWS`):**
  * **`PUB MQTT`:** Publicação de payload JSON (`dispositivo`, `temperatura`, `umidade`, `rssi`) diretamente no broker **Eclipse Mosquitto** hospedado em instância **Amazon EC2** (`porta 1883`) utilizando pacote MQTT v3.1.1 puro sobre `usocket`.
  * **`HTTP EC2`:** Teste de disponibilidade e latência TCP/HTTP (`ms`) na porta `80` da instância EC2.
  * **`TXT S3`:** Envio de arquivo de telemetria (`pico2w_teste.txt`) via requisição HTTP `PUT` autenticada por **Presigned URL** diretamente para um bucket **Amazon S3** (`s3://<bucket>/RP2350/`).

---

## 🛠️ Hardware e Pinagem (Board EP-0172)

O sistema foi desenvolvido para a placa de desenvolvimento **EP-0172** equipada com **Raspberry Pi Pico 2 W (RP2350)** e display TFT de 3.5" / 4.0" (480×320 físicos mapeados em framebuffer 240×160 com escala 2× e rotação de 180°).

| Periférico | Interface | GPIO (Pico 2 W) | Observação |
| :--- | :--- | :--- | :--- |
| **Display ST7796S (SCK)** | `SPI0` | `GP2` | Clock SPI a 60 MHz |
| **Display ST7796S (MOSI)** | `SPI0` | `GP3` | Dados mestre -> display |
| **Display ST7796S (MISO)** | `SPI0` | `GP4` | Dados display -> mestre |
| **Display ST7796S (CS)** | Digital Out | `GP5` | Chip Select do LCD |
| **Display ST7796S (DC)** | Digital Out | `GP6` | Data / Command |
| **Display ST7796S (RST)** | Digital Out | `GP7` | Reset por hardware do LCD |
| **Touch GT911 (SDA)** | `I2C0` | `GP8` | Barramento I2C a 400 kHz |
| **Touch GT911 (SCL)** | `I2C0` | `GP9` | Endereços `0x5D` ou `0x14` |
| **Touch GT911 (RST)** | Digital Out | `GP10` | Sequência de boot do controlador touch |
| **Touch GT911 (INT)** | Digital In/Out | `GP11` | Interrupção / seleção de endereço I2C |
| **LED1 RGB** | Digital Out | `GP12` | Mantido em nível baixo (`0`) |
| **Buzzer Piezo** | `PWM` | `GP13` | Feedback sonoro de toque e alertas |
| **LED D1 (Heartbeat)** | Digital Out | `GP16` | Alterna a cada ciclo do loop principal |
| **LED D2 (Status Wi-Fi)** | Digital Out | `GP17` | Pisca durante conexão; fixo quando online |
| **Joystick X / ADC0** | `ADC0` | `GP26` | Entrada analógica 0 – 3.3 V |
| **Joystick Y / ADC1** | `ADC1` | `GP27` | Entrada analógica 0 – 3.3 V |
| **ADC Livre / ADC2** | `ADC2` | `GP28` | Entrada analógica auxiliar 0 – 3.3 V |
| **Sensor Temp. Interno** | `ADC4` | Interno | Leitura térmica nativa do silício RP2350 |

---

## ☁️ Arquitetura de Integração AWS

```text
+-----------------------------------+
|   Raspberry Pi Pico 2 W (RP2350)  |
|   MicroPython + ST7796S + GT911   |
+-----------------+-----------------+
                  |
        Wi-Fi (CYW43439)
                  |
     +------------+------------+
     |                         |
     v (TCP 1883 / HTTP 80)    v (HTTPS PUT + Presigned URL)
+----+--------------------+   +----+---------------------------+
|       Amazon EC2        |   |           Amazon S3            |
|  - Mosquitto Broker     |   |  Bucket: <seu-bucket>          |
|  - Servidor Web / API   |   |  Prefixo: RP2350/              |
|  - Banco MariaDB        |   |  Objeto: pico2w_teste.txt      |
+-------------------------+   +--------------------------------+
```

### Estrutura do Payload MQTT

* **Tópico:** `sensores/pico2w_01/telemetria`
* **Formato JSON:**

```json
{
  "dispositivo": "pico2w_rp2350",
  "temperatura": 28.4,
  "umidade": 54.2,
  "rssi": -58
}
```

### Estrutura do Arquivo Enviado ao Amazon S3

* **Destino:** `s3://<seu-bucket>/RP2350/pico2w_teste.txt`
* **Conteúdo gerado:**

```text
bucket=<seu-bucket>
prefix=RP2350/
dev=pico2w_rp2350
temp=28.4C
umid=54.2%
rssi=-58dBm
```

---

## ⚙️ Instalação e Configuração

### 1. Pré-requisitos
* **Raspberry Pi Pico 2 W (RP2350)** com firmware **MicroPython** atualizado (com suporte a `network`, `urequests` e `micropython.viper`).
* Driver `st7796.py` gravado na raiz do sistema de arquivos da placa.
* IDE **Thonny** (ou `mpremote`) para transferência dos arquivos.

### 2. Gerando a Presigned URL (`PUT`) para o Amazon S3

Para permitir que o Pico 2 W envie o arquivo `.txt` diretamente ao S3 sem armazenar credenciais permanentes na placa, gere uma URL pré-assinada com permissão `put_object` utilizando Python e `boto3` em uma máquina com AWS CLI/IAM configurado (`s3:PutObject` permitido no bucket de destino):

```bash
python3 -c "
import boto3
s3 = boto3.client('s3', region_name='us-east-1')
url = s3.generate_presigned_url(
    ClientMethod='put_object',
    Params={'Bucket': 'SEU_BUCKET_S3', 'Key': 'RP2350/pico2w_teste.txt'},
    ExpiresIn=86400
)
print(url)
"
```

### 3. Configurando o `main.py`

Antes de enviar o `main.py` para a Raspberry Pi Pico 2 W, preencha as constantes de conexão no bloco de configuração AWS:

```python
MQTT_HOST = "SEU_IP_EC2"
MQTT_PORT = 1883
MQTT_USER = "SEU_USUARIO_MQTT"
MQTT_PASS = "SUA_SENHA_MQTT"
MQTT_TOPIC = "sensores/pico2w_01/telemetria"
DEVICE_DESC = "pico2w_rp2350"

S3_BUCKET = "SEU_BUCKET_S3"
S3_PREFIX = "RP2350/"
S3_PRESIGNED_PUT_URL = "COLE_AQUI_A_PRESIGNED_URL_GERADA"
```

> ⚠️ **Boas Práticas de Segurança:** Nunca publique senhas de broker MQTT, chaves IAM (`AWS_ACCESS_KEY_ID` / `AWS_SECRET_ACCESS_KEY`) ou URLs pré-assinadas ativas em repositórios públicos no GitHub. Utilize placeholders no código versionado ou separe as credenciais em um arquivo `secrets.py` listado no `.gitignore`.

---

## 🧪 Diagnóstico Rápido de Erros Comuns

| Mensagem no LCD | Causa Provável | Solução |
| :--- | :--- | :--- |
| `Sem WiFi conectado!` | Placa desconectada da rede local | Acesse **2. SETTINGS**, selecione a rede e conecte-se. |
| `Falha MQTT EC2` / `CONNACK rc=5` | Credenciais MQTT inválidas ou porta `1883` bloqueada | Verifique usuário/senha no Mosquitto e a regra de entrada TCP `1883` no *Security Group* da EC2. |
| `Falha HTTP EC2` | Servidor web parado ou porta `80` fechada | Confirme se o Nginx/Apache está ativo e se a porta `80` está liberada no *Security Group*. |
| `S3 PUT HTTP 403` | URL expirada, falta de permissão `s3:PutObject` ou cabeçalho divergente | Verifique a política IAM da chave usada para assinar a URL e gere uma nova Presigned URL sem cabeçalhos extras. |

---

## 👨‍💻 Autor

Desenvolvido por **Robison Junior** — **CoreChip / Júnior Eletrônica**.