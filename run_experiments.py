"""
=============================================================
NetProbe - Deney Senaryoları Çalıştırıcı
=============================================================
Grup No    : 46
Proje Üyesi: Ahmet Güldaş
Teslim Adı : Grup46_NetProbe

Açıklama:
  Bu betik üç farklı deney senaryosunu otomatik olarak çalıştırır:
    Senaryo 1 – Farklı paket boyutları (512 / 1024 / 4096 byte)
    Senaryo 2 – Farklı timeout değerleri (0.2 / 0.5 / 1.0 saniye)
    Senaryo 3 – Farklı yapay kayıp oranları (%0 / %10 / %20)

  Her senaryo için server başlatılır, transfer gerçekleştirilir,
  log kaydedilir ve analyze.py ile grafik üretilir.
=============================================================
"""

import os
import sys
import subprocess
import time
import argparse

# Senaryo parametreleri
SCENARIOS = [
    # (açıklama, paket_boyutu, timeout, kayıp_oranı)
    ("pkt512_t05_l0",  512,  0.5, 0.0),
    ("pkt1024_t05_l0", 1024, 0.5, 0.0),
    ("pkt4096_t05_l0", 4096, 0.5, 0.0),
    ("pkt1024_t02_l0", 1024, 0.2, 0.0),
    ("pkt1024_t10_l0", 1024, 1.0, 0.0),
    ("pkt1024_t05_l10", 1024, 0.5, 0.1),
    ("pkt1024_t05_l20", 1024, 0.5, 0.2),
]

HOST      = "127.0.0.1"
PORT      = 9001          # run_experiments için farklı port
FILE      = os.path.join("test_files", "sample.bin")
LOG_DIR   = "logs"
RESULTS   = "results"


def run_scenario(name, pkt_size, timeout, loss, port=PORT):
    """Tek bir senaryo için server+client çifti çalıştırır."""
    os.makedirs(LOG_DIR, exist_ok=True)

    # │ ÖNEMLİ: Server ve client FARKLI log dosyasına yazar.
    # │ Aynı dosyaya eş zamanlı yazım CSV'yi bozar.
    client_log = os.path.join(LOG_DIR, f"{name}_client.csv")
    server_log = os.path.join(LOG_DIR, f"{name}_server.csv")

    print(f"\n{'='*55}")
    print(f"Senaryo: {name}")
    print(f"  Paket boyutu: {pkt_size} B | Timeout: {timeout}s | Kayıp: {loss:.0%}")
    print(f"{'='*55}")

    # Server'ı arka planda başlat
    server_cmd = [
        sys.executable, "server.py",
        "--host", HOST, "--port", str(port),
        "--loss", str(loss),
        "--log", server_log,   # server kendi dosyasına yazar
    ]
    server_proc = subprocess.Popen(server_cmd)
    time.sleep(0.5)  # Server'ın ayağa kalkmasını bekle

    # Client'ı çalıştır
    client_cmd = [
        sys.executable, "client.py",
        "--host", HOST, "--port", str(port),
        "--file", FILE,
        "--packet-size", str(pkt_size),
        "--timeout", str(timeout),
        "--loss", str(loss),
        "--log", client_log,   # client kendi dosyasına yazar
    ]
    subprocess.run(client_cmd, timeout=120)

    # Server'ı durdur
    time.sleep(1)
    server_proc.terminate()
    server_proc.wait(timeout=5)

    print(f"  Client log : {client_log}")
    print(f"  Server log : {server_log}")
    # Analiz için client log'u döndür (RTT, ACK, timeout verileri orada)
    return client_log, name


def main():
    parser = argparse.ArgumentParser(
        description="NetProbe deney senaryolarını otomatik çalıştır"
    )
    parser.add_argument("--all", action="store_true",
                        help="Tüm senaryoları çalıştır")
    parser.add_argument("--scenario", type=int, default=None,
                        help="Tek senaryo çalıştır (0-6 indeks)")
    args = parser.parse_args()

    # Test dosyasını oluştur (yoksa)
    os.makedirs("test_files", exist_ok=True)
    if not os.path.isfile(FILE):
        with open(FILE, "wb") as f:
            f.write(os.urandom(50 * 1024))  # 50 KB rastgele veri
        print(f"Test dosyası oluşturuldu: {FILE} (50 KB)")

    logs_and_labels = []
    scenarios_to_run = []

    if args.scenario is not None:
        scenarios_to_run = [SCENARIOS[args.scenario]]
    else:
        scenarios_to_run = SCENARIOS

    for i, (name, pkt, tmo, loss) in enumerate(scenarios_to_run):
        port = PORT + i   # Her senaryo için farklı port
        log, label = run_scenario(name, pkt, tmo, loss, port=port)
        logs_and_labels.append((log, label))
        time.sleep(1)

    # Analiz et
    if logs_and_labels:
        print(f"\n{'='*55}")
        print("Analiz ve grafik üretimi başlatılıyor...")
        log_args  = [l for l, _ in logs_and_labels]
        lbl_args  = [lb for _, lb in logs_and_labels]
        analyze_cmd = [
            sys.executable, "analyze.py",
            "--log",    *log_args,
            "--labels", *lbl_args,
            "--out",    RESULTS,
        ]
        subprocess.run(analyze_cmd)
        print(f"Grafikler '{RESULTS}/' klasörüne kaydedildi.")


if __name__ == "__main__":
    main()
