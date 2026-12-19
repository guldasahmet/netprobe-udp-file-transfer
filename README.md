# NetProbe • UDP üzerinden dosya aktarımı

Paket kaybı, zaman aşımı ve paket boyutu aktarım süresini nasıl etkiliyor? NetProbe, her paket için alıcıdan onay bekleyen bir istemci ve sunucuyla bunu denemeyi sağlar. Deney olayları CSV dosyalarına kaydedilir.

<p align="center">
  <img src="docs/assets/cover.jpg" width="780" alt="Birbirine bağlı iki cihaz arasında paket kaybı ve yeniden iletim">
  <br><sub>Temsili kapak görseli yapay zekâ ile üretildi.</sub>
</p>

## Yerel doğrulama

Python 3 ile proje kökünde `python -m unittest discover -s tests -v` çalıştırın. Ağ bağlantısı açmadan istemci ve sunucunun veri paketlerini, onayları ve eksik başlıkları nasıl işlediğini kontrol eder.

[Deney betiği](run_experiments.py) · [Analiz](analyze.py) · [Rapor taslağı](docs/rapor_taslagi.md)

> **Grup No:** 46  
> **Proje Üyesi:** Ahmet Güldaş  
> **Teslim Adı:** Grup46_NetProbe  
> **GitHub:** [guldasahmet/netprobe-udp-file-transfer](https://github.com/guldasahmet/netprobe-udp-file-transfer)

---

## İçindekiler

1. [Proje Hakkında](#proje-hakkında)
2. [Özellikler](#özellikler)
3. [Proje Yapısı](#proje-yapısı)
4. [Kurulum](#kurulum)
5. [Çalıştırma](#çalıştırma)
6. [Deney Senaryoları](#deney-senaryoları)
7. [Analiz ve Grafik](#analiz-ve-grafik)
8. [Protokol Özeti](#protokol-özeti)

---

## Proje Hakkında

NetProbe, UDP soketi üzerinde **Stop-and-Wait ARQ** protokolü ile güvenilir dosya aktarımı gerçekleştiren, trafik olaylarını CSV formatında kaydeden ve performans metriklerini görselleştiren bir ağ analiz platformudur.

Hazır aktarım kütüphanesi kullanılmamış; sadece Python standart `socket` modülü ile sıfırdan protokol gerçeklenmiştir.

---

## Özellikler

| Özellik | Detay |
|---|---|
| Aktarım Protokolü | UDP + Stop-and-Wait ARQ |
| Paket Bölme | Yapılandırılabilir payload boyutu |
| Bütünlük Kontrolü | SHA-256 (paket başına + dosya bütünü) |
| Yeniden İletim | Max 5 deneme, yapılandırılabilir timeout |
| Duplicate Yönetimi | Seq. no takibi; duplicate ACK gönderilir, dosyaya yazılmaz |
| Yapay Kayıp | Client veya server tarafında `--loss` parametresi |
| Loglama | CSV (packet_sent, ack_received, timeout, retransmission, vb.) |
| Analiz | throughput, goodput, RTT, kayıp oranı, yeniden gönderim oranı |
| Görselleştirme | matplotlib ile tek/çoklu senaryo grafikleri |

---

## Proje Yapısı

```
netprobe-udp-file-transfer/
├── client.py           # UDP istemci – dosya gönderici
├── server.py           # UDP sunucu – dosya alıcı
├── analyze.py          # Metrik hesaplama ve grafik modülü
├── run_experiments.py  # Deney senaryoları otomatik çalıştırıcı
├── requirements.txt    # Bağımlılıklar
├── README.md           # Bu dosya
├── tests/              # Paket uyumluluk testleri
├── docs/rapor_taslagi.md    # Teknik rapor taslağı
├── test_files/         # Gönderilecek test dosyaları
├── received_files/     # Sunucunun kaydettiği dosyalar
├── logs/               # CSV trafik logları
└── results/            # Analiz grafikleri (PNG)
```

---

## Kurulum

### Gereksinimler

- Python 3.8+
- pip

### Adımlar

```bash
# 1. Proje klasörüne girin
git clone https://github.com/guldasahmet/netprobe-udp-file-transfer.git
cd netprobe-udp-file-transfer

# 2. Sanal ortam oluşturun (önerilen)
python -m venv .venv

# Windows
.venv\Scripts\activate

# Linux / macOS
source .venv/bin/activate

# 3. Bağımlılıkları yükleyin
pip install -r requirements.txt

# test_files/test.txt depoda hazır gelir.
```

---

## Çalıştırma

### 1. Sunucuyu Başlat

```bash
# Temel kullanım
python server.py --host 127.0.0.1 --port 9000

# Yapay kayıp ile (%10)
python server.py --host 127.0.0.1 --port 9000 --loss 0.1

# Özel log dosyası ile
python server.py --host 127.0.0.1 --port 9000 --log logs/server.csv
```

### 2. İstemciyi Çalıştır (yeni terminal)

```bash
# Temel kullanım
python client.py --host 127.0.0.1 --port 9000 --file test_files/test.txt

# Tüm parametrelerle
python client.py \
  --host 127.0.0.1 \
  --port 9000 \
  --file test_files/test.txt \
  --packet-size 1024 \
  --timeout 0.5 \
  --loss 0.1 \
  --log logs/transfer_log.csv
```

### Parametreler

| Parametre | Açıklama | Varsayılan |
|---|---|---|
| `--host` | Sunucu IP adresi | `127.0.0.1` |
| `--port` | Sunucu portu | `9000` |
| `--file` | Gönderilecek dosya | – (zorunlu) |
| `--packet-size` | Payload boyutu (byte) | `1024` |
| `--timeout` | ACK bekleme süresi (s) | `0.5` |
| `--loss` | Yapay kayıp oranı | `0.0` |
| `--log` | Log dosyası yolu | `logs/transfer_log_<ts>.csv` |

---

## Deney Senaryoları

### Senaryo 1 – Farklı Paket Boyutları

```bash
# Sunucu
python server.py --port 9001

# İstemci – 512 byte
python client.py --port 9001 --file test_files/test.txt --packet-size 512 --log logs/s1_512.csv

# İstemci – 1024 byte
python client.py --port 9001 --file test_files/test.txt --packet-size 1024 --log logs/s1_1024.csv

# İstemci – 4096 byte
python client.py --port 9001 --file test_files/test.txt --packet-size 4096 --log logs/s1_4096.csv
```

### Senaryo 2 – Farklı Timeout Değerleri

```bash
python server.py --port 9002

python client.py --port 9002 --file test_files/test.txt --timeout 0.2 --log logs/s2_t02.csv
python client.py --port 9002 --file test_files/test.txt --timeout 0.5 --log logs/s2_t05.csv
python client.py --port 9002 --file test_files/test.txt --timeout 1.0 --log logs/s2_t10.csv
```

### Senaryo 3 – Farklı Kayıp Oranları

```bash
# Kayıp sunucu tarafında simüle edilir
python server.py --port 9003 --loss 0.0  &
python client.py --port 9003 --file test_files/test.txt --log logs/s3_l0.csv

python server.py --port 9004 --loss 0.1  &
python client.py --port 9004 --file test_files/test.txt --log logs/s3_l10.csv

python server.py --port 9005 --loss 0.2  &
python client.py --port 9005 --file test_files/test.txt --log logs/s3_l20.csv
```

### Otomatik Çalıştırma

```bash
python run_experiments.py --all
```

---

## Analiz ve Grafik

```bash
# Tek log analizi
python analyze.py --log logs/transfer_log.csv

# Çoklu log karşılaştırması
python analyze.py \
  --log logs/s1_512.csv logs/s1_1024.csv logs/s1_4096.csv \
  --labels "512B" "1024B" "4096B" \
  --out results/
```

Grafikler `results/` klasörüne PNG olarak kaydedilir.

**Hesaplanan Metrikler:**

| Metrik | Tanım |
|---|---|
| `throughput` | Toplam gönderilen bit / süre (Kbps) |
| `goodput` | Faydalı veri / süre (Kbps) |
| `completion_time` | Transfer tamamlanma süresi (s) |
| `retransmission_rate` | Yeniden gönderim / toplam gönderim |
| `packet_loss_rate` | Timeout / (gönderim + timeout) |
| `average_rtt` | Ortalama Round-Trip Time (ms) |

---

## Protokol Özeti

```
İstemci                              Sunucu
   │                                    │
   │── META (seq=0, dosya adı, hash) ──▶│
   │◀─ ACK(0) ─────────────────────────│
   │                                    │
   │── DATA(seq=1, chunk_1) ───────────▶│
   │◀─ ACK(1) ─────────────────────────│
   │                                    │
   │── DATA(seq=2, chunk_2) ───────────▶│  (kayıp)
   │   [timeout]                        │
   │── DATA(seq=2, chunk_2) ───────────▶│  (yeniden iletim)
   │◀─ ACK(2) ─────────────────────────│
   │                                    │
   │      ... (tüm parçalar) ...        │
   │                                    │
   │── FIN ────────────────────────────▶│  (SHA-256 doğrulama)
   │◀─ FIN_ACK ────────────────────────│
```

### Paket Başlığı

| Alan | Boyut | Açıklama |
|---|---|---|
| `packet_type` | 1 byte | 0=DATA, 1=ACK, 2=FIN, 3=FIN_ACK |
| `sequence_number` | 4 byte | Paket sıra numarası |
| `total_packets` | 4 byte | Toplam parça sayısı |
| `checksum` | 32 byte | SHA-256 (payload) |
| `payload_length` | 4 byte | Payload boyutu (byte) |
| `payload` | değişken | Veri |

**Toplam sabit başlık boyutu: 45 byte**

---

*NetProbe – Bilgisayar Ağları Proje Ödevi, 2024-2025*
