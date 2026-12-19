# Teknik Rapor Taslağı

---

## Kapak

| Alan | Bilgi |
|---|---|
| **Proje Adı** | NetProbe: UDP Tabanlı Güvenilir Dosya Aktarımı, Trafik İzleme ve Ağ Performans Analiz Platformu |
| **Ders** | Bilgisayar Ağları |
| **Grup No** | 46 |
| **Proje Üyesi** | Ahmet Güldaş |
| **Teslim Adı** | Grup46_NetProbe |
| **GitHub** | [guldasahmet/netprobe-udp-file-transfer](https://github.com/guldasahmet/netprobe-udp-file-transfer) |
| **Tarih** | Haziran 2025 |

---

## 1. Giriş

Bu rapor, UDP (User Datagram Protocol) üzerinde güvenilir dosya aktarımı gerçekleştiren, trafik olaylarını izleyen ve ağ performansını analiz eden **NetProbe** platformunun tasarımını, gerçekleme ayrıntılarını ve deney sonuçlarını sunmaktadır.

UDP, düşük gecikme ve basit yapısı sayesinde yaygın kullanılan bir taşıma katmanı protokolüdür. Ancak UDP; güvenilirlik, sıralama ve akış kontrolü garantisi sağlamaz. Bu çalışmada uygulama katmanında **Stop-and-Wait ARQ** (Automatic Repeat reQuest) mekanizması gerçeklenerek UDP üzerinde güvenilir veri transferi sağlanmıştır.

Çalışmanın temel hedefleri:

- UDP soketi üzerinde özel bir dosya aktarım protokolü tasarlamak ve gerçeklemek.
- Kayıp, gecikme ve yeniden iletim gibi ağ olaylarını kayıt altına almak.
- Throughput, goodput, RTT ve paket kayıp oranı gibi metrikleri ölçmek.
- Farklı parametreler altında (paket boyutu, timeout, kayıp oranı) sistemin davranışını analiz etmek.

---

## 2. Problem Tanımı

UDP protokolü doğası gereği güvenilir değildir:

- Paketler kaybolabilir.
- Paketler sırası dışında ulaşabilir.
- Yinelenen (duplicate) paketler oluşabilir.
- Akış kontrolü yoktur.

Hedef: Bu kısıtlamaları aşarak UDP üzerinden büyük dosyaların eksiksiz ve sıralı aktarımını sağlamak; bu süreçteki ağ performansını detaylı şekilde ölçmek.

**Kısıtlamalar:**

- Hazır aktarım kütüphanesi (FTP, SFTP, Twisted vb.) kullanılmayacaktır.
- Yalnızca Python standart `socket` modülü kullanılacaktır.
- Analiz için `pandas` ve `matplotlib` kullanılabilir.

---

## 3. Sistem Mimarisi

### 3.1 Bileşenler

```
┌──────────────────────────────────────────────────────────┐
│                    NetProbe Platformu                     │
│                                                          │
│  ┌────────────────┐         ┌────────────────────────┐  │
│  │   client.py    │─ UDP ──▶│      server.py         │  │
│  │                │◀────────│                        │  │
│  │ • Dosya bölme  │  ACK    │ • Paket alma           │  │
│  │ • Stop&Wait    │         │ • Sıralama             │  │
│  │ • Timeout/Retx │         │ • Duplicate kontrolü   │  │
│  │ • CSV log      │         │ • SHA-256 doğrulama    │  │
│  │ • Yapay kayıp  │         │ • CSV log              │  │
│  └────────────────┘         └────────────────────────┘  │
│           │                          │                   │
│           └──────────┬───────────────┘                   │
│                      ▼                                   │
│              ┌───────────────┐                           │
│              │  analyze.py   │                           │
│              │               │                           │
│              │ • Metrik hesap│                           │
│              │ • matplotlib  │                           │
│              │ • CSV → PNG   │                           │
│              └───────────────┘                           │
└──────────────────────────────────────────────────────────┘
```

### 3.2 Klasör Yapısı

| Klasör/Dosya | İşlev |
|---|---|
| `client.py` | Dosya gönderici istemci |
| `server.py` | Dosya alıcı sunucu |
| `analyze.py` | Metrik hesaplama ve görselleştirme |
| `run_experiments.py` | Deney senaryoları otomatik çalıştırıcı |
| `test_files/` | Gönderilecek test dosyaları |
| `received_files/` | Sunucunun kaydettiği dosyalar |
| `logs/` | CSV formatında trafik logları |
| `results/` | Analiz grafikleri (PNG) |

---

## 4. Protokol Tasarımı

### 4.1 Paket Yapısı

Her UDP datagramı şu alanlara sahip sabit uzunluklu bir başlık ve değişken uzunluklu payload içerir:

```
 0               1               2               3
 0 1 2 3 4 5 6 7 0 1 2 3 4 5 6 7 0 1 2 3 4 5 6 7 0 1 2 3 4 5 6 7
├───────────────┼───────────────────────────────────────────────────┤
│  packet_type  │            sequence_number (4 byte)               │
├───────────────────────────────────────────────────────────────────┤
│            total_packets (4 byte)                                 │
├───────────────────────────────────────────────────────────────────┤
│            checksum / SHA-256 (32 byte)                           │
│                        ...                                        │
├───────────────────────────────────────────────────────────────────┤
│            payload_length (4 byte)                                │
├───────────────────────────────────────────────────────────────────┤
│            payload (değişken uzunluk)                             │
└───────────────────────────────────────────────────────────────────┘
```

| Alan | Boyut | Tip | Açıklama |
|---|---|---|---|
| `packet_type` | 1 byte | uint8 | 0=DATA, 1=ACK, 2=FIN, 3=FIN_ACK |
| `sequence_number` | 4 byte | uint32 | Paket sıra numarası (1'den başlar) |
| `total_packets` | 4 byte | uint32 | Dosyanın toplam parça sayısı |
| `checksum` | 32 byte | bytes | Payload SHA-256 özeti |
| `payload_length` | 4 byte | uint32 | Payload boyutu (byte) |
| **Toplam başlık** | **45 byte** | | |

### 4.2 Transfer Akışı

```
İstemci                                       Sunucu
   │                                             │
   │─── META(seq=0, dosyaAdı|toplamPkt|hash) ──▶│
   │◀── ACK(0) ──────────────────────────────────│
   │                                             │
   │─── DATA(seq=1, payload_1) ────────────────▶│
   │◀── ACK(1) ──────────────────────────────────│
   │                                             │
   │─── DATA(seq=2, payload_2) ────────────────▶│ ← kayıp
   │    [timeout]                                │
   │─── DATA(seq=2, payload_2) ────────────────▶│ ← yeniden iletim
   │◀── ACK(2) ──────────────────────────────────│
   │                                             │
   │    ... (tüm parçalar tamamlanana kadar) ... │
   │                                             │
   │─── FIN ───────────────────────────────────▶│
   │                                        ┌───┤
   │                                        │SHA-256 doğrula
   │                                        │Dosyayı kaydet
   │                                        └───┤
   │◀── FIN_ACK ─────────────────────────────────│
```

### 4.3 Stop-and-Wait ARQ

- İstemci bir paketi gönderir ve ACK bekler.
- Timeout süresi içinde ACK gelmezse aynı paket yeniden gönderilir.
- Maksimum 5 yeniden gönderim denemesi yapılır.
- ACK alınırsa bir sonraki pakete geçilir.

### 4.4 Duplicate Paket Yönetimi

- Sunucu her alınan paketin `sequence_number`'ını bir kümede (set) saklar.
- Aynı seq. no. tekrar gelirse **tampona yazılmaz**, yalnızca ACK tekrar gönderilir.
- Bu sayede veri bütünlüğü korunur.

### 4.5 Bütünlük Kontrolü

1. **Paket düzeyinde:** Her paket için payload'ın SHA-256 özeti başlığa eklenir. Sunucu her alınan paketin checksum'ını doğrular; hatalı paket yok sayılır.

2. **Dosya düzeyinde:** İstemci dosyanın bütününün SHA-256 özetini meta veri paketi ile gönderir. Sunucu transfer tamamlandığında birleştirilen verinin özetini hesaplar ve karşılaştırır.

### 4.6 Yapay Kayıp Simülasyonu

```python
if random.random() < loss_rate:
    # Paketi düşür (ACK gönderme)
    continue
```

Hem istemci hem sunucu tarafında `--loss` parametresiyle etkinleştirilebilir.

---

## 5. Gerçekleme Detayları

### 5.1 client.py

**Ana fonksiyon:** `send_file(host, port, filepath, packet_size, timeout, loss_rate, log_path)`

| Bölüm | Açıklama |
|---|---|
| Dosya okuma | `open(filepath, "rb")` ile ikili okuma |
| Bölme | `file_data[i:i+packet_size]` dilimlemesi |
| Paket inşa | `struct.pack("!BII32sI", ...)` |
| Gönderim döngüsü | `sock.sendto(packet, server_addr)` |
| ACK bekleme | `sock.recvfrom()` + `sock.settimeout(timeout)` |
| Yeniden iletim | `_send_with_retry()` yardımcı fonksiyonu |
| Loglama | `TransferLogger` sınıfı → CSV |

### 5.2 server.py

**Ana fonksiyon:** `run_server(host, port, loss_rate, log_path)`

| Bölüm | Açıklama |
|---|---|
| Soket | `socket.bind((host, port))` |
| Meta işleme | `filename | total_packets | hash` ayrıştırma |
| Tampona yazma | `buffer[seq_num] = pkt["payload"]` |
| Duplicate tespiti | `received_seqs: set` kümesi |
| ACK gönderimi | `sock.sendto(ack_pkt, addr)` |
| FIN işleme | `_finalize_transfer()` → dosya yazma + hash doğrulama |

### 5.3 analyze.py

**Ana fonksiyon:** `compute_metrics(df, label)`

| Metrik | Hesaplama |
|---|---|
| `throughput` | `(total_bytes * 8) / elapsed / 1000` Kbps |
| `goodput` | `((total_bytes - retx_bytes) * 8) / elapsed / 1000` Kbps |
| `completion_time` | `t_end - t_start` (pandas Timestamp farkı) |
| `retransmission_rate` | `total_retransmit / total_sent` |
| `packet_loss_rate` | `total_timeout / (total_sent + total_timeout)` |
| `average_rtt` | `ack_df["rtt_ms"].mean()` |

---

## 6. Deney Ortamı

| Özellik | Değer |
|---|---|
| İşletim Sistemi | Windows 11 / Ubuntu 22.04 |
| Python Sürümü | 3.10+ |
| Ağ | Loopback (127.0.0.1) |
| Test Dosyası | 50 KB ikili dosya (rastgele veri) |

> Not: Deneyler loopback arayüzü üzerinde gerçekleştirilmiştir. Gerçek ağ koşullarını simüle etmek amacıyla yazılımsal kayıp ekleme mekanizması kullanılmıştır.

---

## 7. Performans Metrikleri

### 7.1 Senaryo 1 – Farklı Paket Boyutları

| Paket Boyutu | Throughput (Kbps) | Goodput (Kbps) | Ort. RTT (ms) | Yeniden G. % |
|---|---|---|---|---|
| 512 B | *(deney sonucu)* | *(deney sonucu)* | *(deney sonucu)* | *(deney sonucu)* |
| 1024 B | *(deney sonucu)* | *(deney sonucu)* | *(deney sonucu)* | *(deney sonucu)* |
| 4096 B | *(deney sonucu)* | *(deney sonucu)* | *(deney sonucu)* | *(deney sonucu)* |

> Deneyleri çalıştırarak tabloyu doldurun: `python run_experiments.py --all`

### 7.2 Senaryo 2 – Farklı Timeout Değerleri

| Timeout (s) | Throughput (Kbps) | Tamamlanma (s) | Yeniden G. % |
|---|---|---|---|
| 0.2 | *(deney sonucu)* | *(deney sonucu)* | *(deney sonucu)* |
| 0.5 | *(deney sonucu)* | *(deney sonucu)* | *(deney sonucu)* |
| 1.0 | *(deney sonucu)* | *(deney sonucu)* | *(deney sonucu)* |

### 7.3 Senaryo 3 – Farklı Kayıp Oranları

| Kayıp Oranı | Throughput (Kbps) | Yeniden G. % | Paket Kayıp % |
|---|---|---|---|
| %0 | *(deney sonucu)* | *(deney sonucu)* | *(deney sonucu)* |
| %10 | *(deney sonucu)* | *(deney sonucu)* | *(deney sonucu)* |
| %20 | *(deney sonucu)* | *(deney sonucu)* | *(deney sonucu)* |

---

## 8. Sonuçlar ve Tartışma

*(Bu bölüm deney verileri toplandıktan sonra doldurulacaktır.)*

**Beklenen gözlemler:**

- **Paket boyutu arttıkça** başlık overhead'i görece azalacağından throughput artması beklenir; ancak çok büyük paketlerde UDP fragmantasyon riski doğar.
- **Timeout değeri azaldıkça** ağ gecikmesini aşan yeniden iletimler artar, bu da gereksiz bant genişliği tüketimine yol açar.
- **Kayıp oranı arttıkça** yeniden iletim sayısı artar, goodput düşer ve tamamlanma süresi uzar.
- **Stop-and-Wait ARQ** pencere boyutunun 1 olması nedeniyle yüksek RTT değerlerinde verimsizdir; kayan pencere protokolleri daha iyi throughput sağlar.

---

## 9. Karşılaşılan Sorunlar

| Sorun | Çözüm |
|---|---|
| UDP'nin sırasız paket teslimi | Sequence number tabanlı tampon (buffer dict) |
| Duplicate paketlerin dosyayı bozması | `received_seqs` kümesi ile dup tespiti |
| FIN sonrası "port zaten kullanımda" hatası | `SO_REUSEADDR` soketi veya farklı port numarası |
| Loopback'te RTT'nin çok küçük olması | Yapay gecikme veya gerçek ağ ortamı önerilir |
| Büyük paketlerin UDP sınırını aşması | Payload boyutunu ≤ 8192 byte sınırlandırma |
| Struct format hataları | `!` (network byte order) ile tutarlı seri/deserializasyon |
| Sunucunun FIN'i almaması | FIN için de retry mekanizması uygulandı |

---

## 10. Sonuç ve Gelecek Geliştirmeler

### 10.1 Sonuç

Bu çalışmada UDP üzerinde güvenilir dosya aktarımı gerçekleştirilmiş, Stop-and-Wait ARQ protokolü başarıyla uygulanmıştır. Oluşturulan platform:

- Dosyaları parametrik paket boyutlarında UDP ile aktarabilmektedir.
- SHA-256 ile hem paket hem de dosya bütünlüğünü doğrulamaktadır.
- Trafik olaylarını CSV formatında kayıt altına almaktadır.
- Throughput, goodput, RTT ve kayıp oranı gibi temel ağ metriklerini hesaplayıp görselleştirmektedir.

### 10.2 Gelecek Geliştirmeler

| Geliştirme | Açıklama | Öncelik |
|---|---|---|
| Kayan Pencere (Go-Back-N / SR) | Throughput artırımı için çoklu uçuştaki paket | Yüksek |
| TLS/DTLS şifreleme | Transfer güvenliği | Orta |
| Çok istemcili sunucu | Thread/asyncio ile eş zamanlı aktarım | Orta |
| Gerçek ağ ortamı deneyleri | LAN/WAN koşullarında test | Yüksek |
| Adaptif timeout (RTT tabanlı) | Kahn algoritması gibi dinamik timeout | Orta |
| Akış kontrolü | Alıcı tampon taşması önleme | Düşük |
| GUI | Transfer izleme arayüzü | Düşük |

---

*Bu taslak, teknik rapor yazımında yol gösterici olarak hazırlanmıştır. Deney sonuçları tamamlandıkça ilgili bölümler güncellenmelidir.*
