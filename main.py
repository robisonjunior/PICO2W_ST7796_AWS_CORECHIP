from machine import Pin, SPI, I2C, ADC, PWM, freq
from st7796 import ST7796
import framebuf
import micropython
import uctypes
import network
import usocket
import ujson
import urandom
import gc
import time

# Clock estavel do RP2350 (Pico 2 W)
freq(200_000_000)

# Mantem LED1 RGB (GP12) apagado na EP-0172
Pin(12, Pin.OUT, value=0)
led_d1 = Pin(16, Pin.OUT, value=0)
led_d2 = Pin(17, Pin.OUT, value=0)

buzzer = PWM(Pin(13))
buzzer.duty_u16(0)

def bip(f=1900, ms=18):
    buzzer.freq(f)
    buzzer.duty_u16(14000)
    time.sleep_ms(ms)
    buzzer.duty_u16(0)

# Display ST7796S em SPI0
spi = SPI(0, baudrate=60_000_000, polarity=0, phase=0, sck=Pin(2), mosi=Pin(3), miso=Pin(4))
tft = ST7796(spi, cs=Pin(5), dc=Pin(6), rst=Pin(7))

# Touch Capacitivo GT911 (I2C0: GP8/GP9, TPRST=GP10, TPINT=GP11)
tp_rst = Pin(10, Pin.OUT, value=0)
tp_int = Pin(11, Pin.OUT, value=0)
time.sleep_ms(50)
tp_rst(1)
time.sleep_ms(10)
tp_int.init(Pin.IN)
time.sleep_ms(100)

i2c = I2C(0, sda=Pin(8), scl=Pin(9), freq=400_000)
devs = i2c.scan()
GT911_ADDR = 0x5D if 0x5D in devs else (0x14 if 0x14 in devs else None)

# Sensores / canais ADC do RP2350 (Pico 2 W)
adc_temp = ADC(4)
adc_gp26 = ADC(Pin(26))
adc_gp27 = ADC(Pin(27))
adc_gp28 = ADC(Pin(28))

def ler_temp_rp2350():
    raw = adc_temp.read_u16()
    volt = raw * 3.3 / 65535.0
    temp_c = 27.0 - (volt - 0.706) / 0.001721
    return temp_c, volt

def umidade_aleatoria():
    return round(35.0 + (urandom.getrandbits(10) / 1023.0) * 40.0, 1)

# --- CONFIGURACAO AWS (EC2 Mosquitto + S3 Presigned URL) ---
MQTT_HOST = "54.158.240.197"
MQTT_PORT = 1883
MQTT_USER = "admin_iot"
MQTT_PASS = "151805"
MQTT_TOPIC = "sensores/pico2w_01/telemetria"
DEVICE_DESC = "pico2w_rp2350"

S3_BUCKET = "junior-eletronica"
S3_PREFIX = "RP2350/"
S3_PRESIGNED_PUT_URL = (
    "https://junior-eletronica.s3.amazonaws.com/RP2350/pico2w_teste.txt"
    "?AWSAccessKeyId=AKIAUFITCUN2LSFFEL6K"
    "&Signature=DRRRUYJrzyfpE00VD4MloHphKV0%3D"
    "&Expires=1796837374"
)

# Framebuffer Paisagem (240x160 -> 480x320 fisicos)
W, H = 240, 160
buf = bytearray(W * H * 2)
fb = framebuf.FrameBuffer(buf, W, H, framebuf.RGB565)
linha_320 = bytearray(320 * 2)

def rgb565_swapped(r, g, b):
    if r > 255: r = 255
    elif r < 0: r = 0
    if g > 255: g = 255
    elif g < 0: g = 0
    if b > 255: b = 255
    elif b < 0: b = 0
    c = ((r & 0xF8) << 8) | ((g & 0xFC) << 3) | (b >> 3)
    return ((c & 0xFF) << 8) | (c >> 8)

C_BG       = rgb565_swapped(10, 15, 25)
C_CARD     = rgb565_swapped(22, 33, 54)
C_AZUL     = rgb565_swapped(35, 135, 255)
C_CIANO    = rgb565_swapped(60, 230, 255)
C_VERDE    = rgb565_swapped(45, 225, 115)
C_AMARELO  = rgb565_swapped(255, 215, 45)
C_VERM     = rgb565_swapped(220, 45, 55)
C_CINZA    = rgb565_swapped(130, 145, 165)
C_BRANCO   = rgb565_swapped(245, 248, 252)

PTR_FB    = uctypes.addressof(buf)
PTR_LINHA = uctypes.addressof(linha_320)

@micropython.viper
def extrair_coluna_rot180_2x(src_addr: int, dst_addr: int, col_x: int):
    src: ptr16 = ptr16(src_addr)
    dst: ptr16 = ptr16(dst_addr)
    d_idx: int = 0
    y: int = 159
    while y >= 0:
        px: int = src[y * 240 + col_x]
        dst[d_idx] = px
        dst[d_idx + 1] = px
        d_idx += 2
        y -= 1

def enviar_tela():
    tft.set_window(0, 0, 319, 479)
    tft.dc(1)
    tft.cs(0)
    for x in range(240):
        extrair_coluna_rot180_2x(PTR_FB, PTR_LINHA, x)
        spi.write(linha_320)
        spi.write(linha_320)
    tft.cs(1)

# --- TOUCH GT911 ---
ultimo_toque_ms = 0
toque_ativo_ant = False

def ler_toque_240x160():
    global toque_ativo_ant, ultimo_toque_ms
    if not GT911_ADDR:
        return None
    st = i2c.readfrom_mem(GT911_ADDR, 0x814E, 1, addrsize=16)[0]
    if st & 0x80:
        n = st & 0x0F
        pt = None
        if n > 0:
            d = i2c.readfrom_mem(GT911_ADDR, 0x8150, 4, addrsize=16)
            raw_x = d[0] | (d[1] << 8)
            raw_y = d[2] | (d[3] << 8)
            tx = max(0, min(239, raw_y >> 1))
            ty = 159 - max(0, min(159, raw_x >> 1))
            pt = (tx, ty)
        i2c.writeto_mem(GT911_ADDR, 0x814E, b'\x00', addrsize=16)

        agora = time.ticks_ms()
        if pt and not toque_ativo_ant and time.ticks_diff(agora, ultimo_toque_ms) > 150:
            ultimo_toque_ms = agora
            toque_ativo_ant = True
            bip(2000, 14)
            return pt
        if not pt:
            toque_ativo_ant = False
    return None

def em_caixa(pt, x, y, w, h):
    if not pt:
        return False
    return (x <= pt[0] <= x + w) and (y <= pt[1] <= y + h)

def botao(x, y, w, h, rotulo, cor_fundo, cor_texto=C_BRANCO):
    fb.fill_rect(x, y, w, h, cor_fundo)
    fb.rect(x, y, w, h, C_BRANCO)
    tx = x + max(2, (w - len(rotulo) * 8) // 2)
    ty = y + max(2, (h - 8) // 2)
    fb.text(rotulo, tx, ty, cor_texto)

# --- WIFI (CYW43 no Pico 2 W) ---
wlan = network.WLAN(network.STA_IF)
wlan.active(True)

MAX_VISIVEIS = 5
redes_encontradas = []
scroll_offset = 0
rede_selecionada = None
senha_digitada = ""
ocultar_senha = False
modo_maiuscula = False
modo_simbolos = False
status_msg = ""
pag_sensores = 0

aws_log_1 = "Aguardando acao..."
aws_log_2 = ""
aws_log_3 = ""
aws_ok = False

def _mqtt_str(s):
    b = s.encode("utf-8")
    return bytes([(len(b) >> 8) & 0xFF, len(b) & 0xFF]) + b

def _mqtt_rem_len(n):
    out = bytearray()
    while True:
        byte = n % 128
        n //= 128
        if n > 0:
            byte |= 0x80
        out.append(byte)
        if n <= 0:
            break
    return bytes(out)

def publicar_mqtt_ec2():
    global aws_log_1, aws_log_2, aws_log_3, aws_ok
    if not wlan.isconnected():
        aws_ok = False
        aws_log_1 = "Sem WiFi conectado!"
        aws_log_2 = "Va em 2. SETTINGS"
        aws_log_3 = ""
        bip(900, 80)
        return

    temp_c, _ = ler_temp_rp2350()
    umid = umidade_aleatoria()
    rssi = wlan.status("rssi")
    payload = ujson.dumps({
        "dispositivo": DEVICE_DESC,
        "temperatura": round(temp_c, 1),
        "umidade": umid,
        "rssi": rssi,
    })

    sock = None
    try:
        addr = usocket.getaddrinfo(MQTT_HOST, MQTT_PORT)[0][-1]
        sock = usocket.socket()
        sock.settimeout(5)
        sock.connect(addr)

        # MQTT CONNECT (v3.1.1, clean session, keepalive 60s)
        flags = 0x02
        pl = _mqtt_str("pico2w_" + str(time.ticks_ms() & 0xFFFF))
        if MQTT_USER:
            flags |= 0x80
            pl += _mqtt_str(MQTT_USER)
        if MQTT_PASS:
            flags |= 0x40
            pl += _mqtt_str(MQTT_PASS)
        vh = _mqtt_str("MQTT") + b"\x04" + bytes([flags]) + b"\x00\x3c"
        pkt_conn = b"\x10" + _mqtt_rem_len(len(vh) + len(pl)) + vh + pl
        sock.write(pkt_conn)

        resp = sock.read(4)
        if not resp or len(resp) < 4:
            raise OSError("Sem CONNACK")
        if resp[3] != 0:
            raise OSError("CONNACK rc=" + str(resp[3]))

        # MQTT PUBLISH QoS 0
        pub_body = _mqtt_str(MQTT_TOPIC) + payload.encode("utf-8")
        pkt_pub = b"\x30" + _mqtt_rem_len(len(pub_body)) + pub_body
        sock.write(pkt_pub)
        time.sleep_ms(80)

        # MQTT DISCONNECT
        sock.write(b"\xe0\x00")
        aws_ok = True
        aws_log_1 = "MQTT OK: T={0:.1f}C U={1:.1f}%".format(temp_c, umid)
        aws_log_2 = "Dev: {0}".format(DEVICE_DESC[:18])
        aws_log_3 = "Top: {0}".format(MQTT_TOPIC[:18])
        bip(2400, 35)
    except Exception as e:
        aws_ok = False
        aws_log_1 = "Falha MQTT EC2"
        aws_log_2 = str(e)[:24]
        aws_log_3 = "{0}:{1}".format(MQTT_HOST, MQTT_PORT)
        bip(900, 80)
    finally:
        if sock:
            sock.close()

def testar_http_ec2():
    global aws_log_1, aws_log_2, aws_log_3, aws_ok
    if not wlan.isconnected():
        aws_ok = False
        aws_log_1 = "Sem WiFi conectado!"
        aws_log_2 = ""
        aws_log_3 = ""
        bip(900, 80)
        return

    sock = None
    try:
        t0 = time.ticks_ms()
        addr = usocket.getaddrinfo(MQTT_HOST, 80)[0][-1]
        sock = usocket.socket()
        sock.settimeout(4)
        sock.connect(addr)
        sock.write(b"HEAD / HTTP/1.0\r\nHost: 54.158.240.197\r\n\r\n")
        linha = sock.readline()
        dt = time.ticks_diff(time.ticks_ms(), t0)
        aws_ok = True
        aws_log_1 = "EC2 HTTP OK ({0} ms)".format(dt)
        aws_log_2 = linha.decode("utf-8", "ignore").strip()[:24]
        aws_log_3 = "IP: {0}".format(MQTT_HOST)
        bip(2200, 30)
    except Exception as e:
        aws_ok = False
        aws_log_1 = "Falha HTTP EC2"
        aws_log_2 = str(e)[:24]
        aws_log_3 = ""
        bip(900, 80)
    finally:
        if sock:
            sock.close()

def enviar_txt_s3():
    global aws_log_1, aws_log_2, aws_log_3, aws_ok
    if not wlan.isconnected():
        aws_ok = False
        aws_log_1 = "Sem WiFi conectado!"
        aws_log_2 = ""
        aws_log_3 = ""
        bip(900, 80)
        return

    if not S3_PRESIGNED_PUT_URL:
        aws_ok = False
        aws_log_1 = "Cole URL PUT em S3_PRESIGNED"
        aws_log_2 = "Destino: {0}{1}".format(S3_PREFIX, "pico2w_teste.txt")
        aws_log_3 = "Bucket: {0}".format(S3_BUCKET)
        bip(1200, 50)
        return

    try:
        import urequests
        temp_c, _ = ler_temp_rp2350()
        corpo = "bucket={0}\nprefix={1}\ndev={2}\ntemp={3:.1f}C\numid={4:.1f}%\nrssi={5}dBm\n".format(
            S3_BUCKET, S3_PREFIX, DEVICE_DESC, temp_c, umidade_aleatoria(), wlan.status("rssi")
        )
        r = urequests.put(S3_PRESIGNED_PUT_URL, data=corpo)
        code = r.status_code
        r.close()
        aws_ok = code in (200, 204)
        aws_log_1 = "S3 PUT HTTP {0}".format(code)
        aws_log_2 = "{0}pico2w_teste.txt".format(S3_PREFIX)
        aws_log_3 = "Bucket: {0}".format(S3_BUCKET)
        bip(2400 if aws_ok else 900, 40)
    except Exception as e:
        aws_ok = False
        aws_log_1 = "Falha S3 PUT"
        aws_log_2 = str(e)[:24]
        aws_log_3 = "Bucket: {0}".format(S3_BUCKET)
        bip(900, 80)

def escanear_wifi():
    global redes_encontradas, scroll_offset, status_msg
    status_msg = "Buscando..."
    desenhar_wifi_scan()
    enviar_tela()
    bruto = wlan.scan()
    vistas = {}
    for item in bruto:
        ssid = item[0].decode("utf-8", "ignore").strip()
        if not ssid:
            continue
        rssi = item[3]
        auth = item[4]
        if ssid not in vistas or rssi > vistas[ssid][1]:
            vistas[ssid] = (ssid, rssi, auth)
    redes_encontradas = sorted(vistas.values(), key=lambda r: r[1], reverse=True)
    scroll_offset = 0
    status_msg = "{0} rede(s)".format(len(redes_encontradas))

def rolar_redes(delta):
    global scroll_offset
    total = len(redes_encontradas)
    if total <= MAX_VISIVEIS:
        scroll_offset = 0
        return
    max_off = total - MAX_VISIVEIS
    scroll_offset = max(0, min(max_off, scroll_offset + delta))

def conectar_wifi(ssid, pwd):
    global status_msg, tela_atual
    status_msg = "Conectando..."
    fb.fill_rect(12, 58, 216, 44, C_CARD)
    fb.rect(12, 58, 216, 44, C_AMARELO)
    fb.text("Conectando a:", 20, 65, C_BRANCO)
    fb.text(ssid[:24], 20, 77, C_CIANO)
    fb.text("Aguarde...", 20, 89, C_AMARELO)
    enviar_tela()

    wlan.disconnect()
    time.sleep_ms(120)
    if pwd:
        wlan.connect(ssid, pwd)
    else:
        wlan.connect(ssid)

    t0 = time.ticks_ms()
    while not wlan.isconnected():
        if time.ticks_diff(time.ticks_ms(), t0) > 10000:
            status_msg = "Falha conexao"
            bip(900, 80)
            return False
        time.sleep_ms(200)
        led_d2.value(not led_d2.value())

    led_d2.value(1)
    status_msg = "Conectado!"
    bip(2400, 40)
    tela_atual = "WIFI_STATUS"
    return True

# --- TELAS ---
tela_atual = "SPLASH"
t_splash = time.ticks_ms()

def desenhar_splash():
    fb.fill(C_BG)
    fb.rect(4, 4, 232, 152, C_AZUL)
    fb.fill_rect(10, 12, 220, 22, C_CARD)
    fb.text("BEM-VINDO", 84, 19, C_CIANO)

    fb.text("Raspberry Pi Pico 2 W", 34, 46, C_BRANCO)
    fb.text("Microcontrolador RP2350", 26, 60, C_VERDE)

    fb.hline(20, 76, 200, C_AZUL)
    fb.text("Desenvolvido por:", 52, 85, C_CINZA)
    fb.text("Robison Junior", 64, 98, C_AMARELO)

    dt = time.ticks_diff(time.ticks_ms(), t_splash)
    prog = min(200, max(16, int((dt / 5000.0) * 200)))
    fb.rect(20, 118, 200, 10, C_BRANCO)
    fb.fill_rect(22, 120, prog - 4, 6, C_VERDE)
    fb.text("Toque para continuar", 44, 136, C_CIANO)

def desenhar_home():
    fb.fill(C_BG)
    fb.fill_rect(0, 0, 240, 18, C_CARD)
    fb.text("PICO 2W RP2350 - MENU", 36, 5, C_CIANO)
    st_wifi = "WiFi: " + (wlan.config("ssid") if wlan.isconnected() else "Desconectado")
    fb.text(st_wifi[:29], 6, 20, C_VERDE if wlan.isconnected() else C_CINZA)

    botao(14, 30, 102, 54, "1. SISTEMA", C_AZUL)
    botao(124, 30, 102, 54, "2. SETTINGS", C_VERDE, C_BG)
    botao(14, 92, 102, 54, "3. SENSORES", C_AMARELO, C_BG)
    botao(124, 92, 102, 54, "4. AWS", C_CIANO, C_BG)

def desenhar_sistema():
    fb.fill(C_BG)
    fb.fill_rect(0, 0, 240, 24, C_CARD)
    fb.text("SISTEMA - RP2350", 52, 8, C_CIANO)

    ram_kb = gc.mem_free() // 1024
    clk_mhz = freq() // 1_000_000
    conn = wlan.isconnected()
    ssid = wlan.config("ssid") if conn else "-"
    ip = wlan.ifconfig()[0] if conn else "0.0.0.0"

    fb.fill_rect(10, 32, 220, 84, C_CARD)
    fb.rect(10, 32, 220, 84, C_AZUL)
    fb.text("MCU: RP2350 (Pico 2 W)", 18, 40, C_BRANCO)
    fb.text("Clock: {0} MHz".format(clk_mhz), 18, 54, C_AMARELO)
    fb.text("RAM livre: {0} KB".format(ram_kb), 18, 68, C_VERDE)
    fb.text("WiFi: {0}".format(ssid[:18]), 18, 82, C_CIANO)
    fb.text("IP: {0}".format(ip), 18, 96, C_BRANCO)

    botao(18, 124, 204, 28, "VOLTAR", C_VERM)

def desenhar_sensores():
    fb.fill(C_BG)
    fb.fill_rect(0, 0, 240, 22, C_CARD)
    fb.text("SENSORES PICO 2 W", 6, 7, C_AMARELO)
    fb.text("PG {0}/2".format(pag_sensores + 1), 184, 7, C_CIANO)

    fb.fill_rect(6, 26, 228, 96, C_CARD)
    fb.rect(6, 26, 228, 96, C_AZUL)

    if pag_sensores == 0:
        temp_c, v_int = ler_temp_rp2350()
        v26 = adc_gp26.read_u16() * 3.3 / 65535.0
        v27 = adc_gp27.read_u16() * 3.3 / 65535.0
        v28 = adc_gp28.read_u16() * 3.3 / 65535.0
        rssi = wlan.status("rssi") if wlan.isconnected() else None

        fb.text("Sem sens. amb./IMU placa", 10, 31, C_VERM)
        fb.text("T.int RP2350:{0:.1f}C {1:.2f}V".format(temp_c, v_int), 10, 44, C_VERDE)
        fb.text("ADC GP26(JoyX): {0:.2f}V".format(v26), 10, 57, C_CIANO)
        fb.text("ADC GP27(JoyY): {0:.2f}V".format(v27), 10, 70, C_CIANO)
        fb.text("ADC GP28 (livre): {0:.2f}V".format(v28), 10, 83, C_AMARELO)
        if rssi is not None:
            fb.text("CYW43439 RSSI: {0} dBm".format(rssi), 10, 96, C_BRANCO)
        else:
            fb.text("CYW43439 WiFi: sem RSSI", 10, 96, C_CINZA)
        fb.text("Expansao: I2C GP8/GP9", 10, 109, C_BRANCO)
    else:
        fb.text("- Sem sensores externos", 10, 32, C_BRANCO)
        fb.text("  (temp amb, hum, IMU).", 10, 43, C_CINZA)
        fb.text("- Tem sensor interno de", 10, 56, C_VERDE)
        fb.text("  temperatura no RP2350.", 10, 67, C_VERDE)
        fb.text("- 3 canais ADC: GP26,27,28.", 10, 80, C_CIANO)
        fb.text("- CYW43439 tem RSSI WiFi.", 10, 93, C_AMARELO)
        fb.text("- Use I2C p/ SHT31/BME280.", 10, 106, C_BRANCO)

    botao(6, 128, 108, 26, "PROX PAG", C_AZUL)
    botao(126, 128, 108, 26, "VOLTAR", C_VERM)

def desenhar_aws():
    fb.fill(C_BG)
    fb.fill_rect(0, 0, 240, 20, C_CARD)
    fb.text("AWS CLOUD TEST", 6, 6, C_CIANO)
    fb.text("WiFi:" + ("OK" if wlan.isconnected() else "OFF"), 172, 6, C_VERDE if wlan.isconnected() else C_VERM)

    botao(6, 23, 74, 24, "PUB MQTT", C_VERDE, C_BG)
    botao(83, 23, 74, 24, "HTTP EC2", C_AZUL)
    botao(160, 23, 74, 24, "TXT S3", C_AMARELO, C_BG)

    fb.fill_rect(6, 51, 228, 72, C_CARD)
    fb.rect(6, 51, 228, 72, C_VERDE if aws_ok else C_AZUL)
    fb.text(aws_log_1[:27], 10, 58, C_VERDE if aws_ok else C_AMARELO)
    fb.text(aws_log_2[:27], 10, 74, C_CIANO)
    fb.text(aws_log_3[:27], 10, 90, C_BRANCO)
    fb.text("IP: {0}".format(MQTT_HOST), 10, 106, C_CINZA)

    botao(18, 128, 204, 26, "VOLTAR", C_VERM)

def desenhar_wifi_scan():
    fb.fill(C_BG)
    fb.fill_rect(0, 0, 240, 22, C_CARD)
    fb.text("WIFI SETUP", 6, 7, C_CIANO)
    total = len(redes_encontradas)
    pos_txt = "{0}/{1}".format(min(total, scroll_offset + 1), total) if total else status_msg[:12]
    fb.text(pos_txt, 148, 7, C_AMARELO)

    y = 25
    for i in range(MAX_VISIVEIS):
        idx = scroll_offset + i
        if idx < total:
            ssid, rssi, auth = redes_encontradas[idx]
            cadeado = "ABERTA" if auth == 0 else "SENHA"
            cor_b = C_VERDE if auth == 0 else C_CARD
            fb.fill_rect(6, y, 204, 18, cor_b)
            fb.rect(6, y, 204, 18, C_AZUL)
            fb.text("{0} ({1})".format(ssid[:14], rssi), 9, y + 5, C_BRANCO if auth != 0 else C_BG)
            fb.text(cadeado, 162, y + 5, C_AMARELO if auth != 0 else C_BG)
        else:
            fb.fill_rect(6, y, 204, 18, C_BG)
            fb.rect(6, y, 204, 18, C_CARD)
        y += 20

    botao(214, 25, 20, 16, "^", C_CARD)
    fb.fill_rect(214, 43, 20, 62, C_BG)
    fb.rect(214, 43, 20, 62, C_CINZA)

    if total > MAX_VISIVEIS:
        max_off = total - MAX_VISIVEIS
        thumb_h = max(12, int(58 * (MAX_VISIVEIS / total)))
        thumb_y = 45 + int((58 - thumb_h) * (scroll_offset / max_off))
        fb.fill_rect(217, thumb_y, 14, thumb_h, C_CIANO)
    else:
        fb.fill_rect(217, 45, 14, 58, C_AZUL)

    botao(214, 107, 20, 16, "v", C_CARD)

    botao(6, 130, 108, 25, "SCAN", C_AZUL)
    botao(126, 130, 108, 25, "VOLTAR", C_VERM)

TECLAS_LETRAS = [
    ["1", "2", "3", "4", "5", "6", "7", "8", "9", "0"],
    ["q", "w", "e", "r", "t", "y", "u", "i", "o", "p"],
    ["a", "s", "d", "f", "g", "h", "j", "k", "l", "@"],
    ["z", "x", "c", "v", "b", "n", "m", "_", "-", "."],
]

TECLAS_SIMBOLOS = [
    ["!", "@", "#", "$", "%", "^", "&", "*", "(", ")"],
    ["_", "-", "+", "=", "{", "}", "[", "]", "|", "\\"],
    [":", ";", "\"", "'", "<", ">", ",", ".", "?", "/"],
    ["~", "`", "1", "2", "3", "4", "5", "6", "7", "8"],
]

def obter_grade_teclado():
    if modo_simbolos:
        return TECLAS_SIMBOLOS
    if modo_maiuscula:
        return [[ch.upper() if ch.isalpha() else ch for ch in linha] for linha in TECLAS_LETRAS]
    return TECLAS_LETRAS

def desenhar_wifi_pwd():
    fb.fill(C_BG)
    ssid = rede_selecionada[0] if rede_selecionada else "WiFi"
    fb.text("Rede: {0}".format(ssid[:22]), 6, 3, C_CIANO)

    fb.fill_rect(6, 13, 144, 17, C_CARD)
    fb.rect(6, 13, 144, 17, C_AMARELO)
    exib = ("*" * len(senha_digitada)) if ocultar_senha else senha_digitada
    fb.text(exib[-16:], 10, 18, C_BRANCO)

    botao(153, 13, 27, 17, "ABC" if modo_maiuscula else "abc", C_AMARELO if modo_maiuscula else C_CARD, C_BG if modo_maiuscula else C_BRANCO)
    botao(182, 13, 27, 17, "#?1", C_CIANO if modo_simbolos else C_CARD, C_BG if modo_simbolos else C_BRANCO)
    botao(211, 13, 26, 17, "VER" if ocultar_senha else "OCL", C_AZUL)

    grade = obter_grade_teclado()
    for r, linha in enumerate(grade):
        for c, ch in enumerate(linha):
            kx = c * 24
            ky = 33 + r * 19
            fb.fill_rect(kx + 1, ky + 1, 22, 17, C_CARD)
            fb.rect(kx + 1, ky + 1, 22, 17, C_AZUL)
            fb.text(ch, kx + 8, ky + 5, C_BRANCO)

    botao(2, 132, 62, 24, "VOLTAR", C_VERM)
    botao(68, 132, 42, 24, "<-", C_CARD)
    botao(114, 132, 124, 24, "CONECTAR", C_VERDE, C_BG)

def desenhar_wifi_status():
    fb.fill(C_BG)
    fb.fill_rect(0, 0, 240, 24, C_CARD)
    fb.text("WIFI CONECTADO", 60, 8, C_VERDE)

    conn = wlan.isconnected()
    ssid = wlan.config("ssid") if conn else "-"
    ip, mask, gw, dns = wlan.ifconfig() if conn else ("0.0.0.0", "", "", "")
    rssi = wlan.status("rssi") if conn else 0

    fb.fill_rect(10, 32, 220, 84, C_CARD)
    fb.rect(10, 32, 220, 84, C_VERDE if conn else C_VERM)
    fb.text("Rede: {0}".format(ssid[:20]), 18, 42, C_BRANCO)
    fb.text("Status: {0}".format("Conectado" if conn else "Offline"), 18, 58, C_VERDE if conn else C_VERM)
    fb.text("IP: {0}".format(ip), 18, 74, C_CIANO)
    fb.text("Sinal: {0} dBm".format(rssi), 18, 90, C_AMARELO)

    botao(10, 124, 104, 28, "REDES", C_AZUL)
    botao(126, 124, 104, 28, "MENU", C_CARD)

# --- LOOP PRINCIPAL ---
escanear_wifi()
tela_atual = "SPLASH"
t_splash = time.ticks_ms()

while True:
    pt = ler_toque_240x160()

    if tela_atual == "SPLASH":
        desenhar_splash()
        if pt or time.ticks_diff(time.ticks_ms(), t_splash) > 5000:
            tela_atual = "HOME"

    elif tela_atual == "HOME":
        desenhar_home()
        if pt:
            if em_caixa(pt, 14, 30, 102, 54):
                tela_atual = "SISTEMA"
            elif em_caixa(pt, 124, 30, 102, 54):
                if wlan.isconnected():
                    tela_atual = "WIFI_STATUS"
                else:
                    tela_atual = "WIFI_SCAN"
                    escanear_wifi()
            elif em_caixa(pt, 14, 92, 102, 54):
                pag_sensores = 0
                tela_atual = "SENSORES"
            elif em_caixa(pt, 124, 92, 102, 54):
                tela_atual = "AWS"

    elif tela_atual == "SISTEMA":
        desenhar_sistema()
        if pt and em_caixa(pt, 18, 124, 204, 28):
            tela_atual = "HOME"

    elif tela_atual == "SENSORES":
        desenhar_sensores()
        if pt:
            if em_caixa(pt, 6, 128, 108, 26):
                pag_sensores = (pag_sensores + 1) % 2
            elif em_caixa(pt, 126, 128, 108, 26):
                tela_atual = "HOME"

    elif tela_atual == "AWS":
        desenhar_aws()
        if pt:
            if em_caixa(pt, 6, 23, 74, 24):
                publicar_mqtt_ec2()
            elif em_caixa(pt, 83, 23, 74, 24):
                testar_http_ec2()
            elif em_caixa(pt, 160, 23, 74, 24):
                enviar_txt_s3()
            elif em_caixa(pt, 18, 128, 204, 26):
                tela_atual = "HOME"

    elif tela_atual == "WIFI_SCAN":
        desenhar_wifi_scan()
        if pt:
            if em_caixa(pt, 214, 25, 20, 38):
                rolar_redes(-1)
            elif em_caixa(pt, 214, 85, 20, 38):
                rolar_redes(1)
            elif em_caixa(pt, 214, 63, 20, 22):
                rolar_redes(MAX_VISIVEIS)
            elif em_caixa(pt, 6, 130, 108, 25):
                escanear_wifi()
            elif em_caixa(pt, 126, 130, 108, 25):
                tela_atual = "HOME"
            else:
                y = 25
                for i in range(MAX_VISIVEIS):
                    idx = scroll_offset + i
                    if idx < len(redes_encontradas) and em_caixa(pt, 6, y, 204, 18):
                        rede_selecionada = redes_encontradas[idx]
                        senha_digitada = ""
                        modo_maiuscula = False
                        modo_simbolos = False
                        if rede_selecionada[2] == 0:
                            conectar_wifi(rede_selecionada[0], "")
                        else:
                            tela_atual = "WIFI_PWD"
                        break
                    y += 20

    elif tela_atual == "WIFI_PWD":
        desenhar_wifi_pwd()
        if pt:
            if em_caixa(pt, 153, 13, 27, 17):
                modo_maiuscula = not modo_maiuscula
                modo_simbolos = False
            elif em_caixa(pt, 182, 13, 27, 17):
                modo_simbolos = not modo_simbolos
            elif em_caixa(pt, 211, 13, 26, 17):
                ocultar_senha = not ocultar_senha
            elif em_caixa(pt, 2, 132, 62, 24):
                tela_atual = "WIFI_SCAN"
            elif em_caixa(pt, 68, 132, 42, 24):
                senha_digitada = senha_digitada[:-1]
            elif em_caixa(pt, 114, 132, 124, 24):
                if rede_selecionada:
                    conectar_wifi(rede_selecionada[0], senha_digitada)
            else:
                grade = obter_grade_teclado()
                for r, linha in enumerate(grade):
                    for c, ch in enumerate(linha):
                        kx = c * 24
                        ky = 33 + r * 19
                        if em_caixa(pt, kx + 1, ky + 1, 22, 17):
                            if len(senha_digitada) < 32:
                                senha_digitada += ch

    elif tela_atual == "WIFI_STATUS":
        desenhar_wifi_status()
        if pt:
            if em_caixa(pt, 10, 124, 104, 28):
                tela_atual = "WIFI_SCAN"
                escanear_wifi()
            elif em_caixa(pt, 126, 124, 104, 28):
                tela_atual = "HOME"

    enviar_tela()
    led_d1.value(not led_d1.value())
    time.sleep_ms(30)
