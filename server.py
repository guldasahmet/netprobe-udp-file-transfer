"""
=============================================================
NetProbe - UDP Tabanlı Güvenilir Dosya Aktarım Sunucusu
=============================================================
Grup No    : 46
Proje Üyesi: Ahmet Güldaş
Teslim Adı : Grup46_NetProbe

Açıklama:
  Bu modül, UDP üzerinden gönderilen veri paketlerini alır,
  sequence number sırasına göre dosyayı yeniden oluşturur.
  - Her başarılı paket için ACK gönderilir.
  - Duplicate paket gelirse dosyaya yazılmaz, sadece ACK gönderilir.
  - Transfer sonunda SHA-256 hash ile bütünlük doğrulanır.
  - Yapay kayıp simülasyonu sunucu tarafında da desteklenir.
=============================================================
"""

import socket
import struct
import hashlib
import os
import sys
import time
import csv
import random
import argparse
import logging
from datetime import datetime

# ─────────────────────────────────────────────
# Sabitler (client.py ile aynı tanımlar)
# ─────────────────────────────────────────────
RECEIVED_DIR = "received_files"
LOG_DIR      = "logs"

PKT_DATA    = 0
PKT_ACK     = 1
PKT_FIN     = 2
PKT_FIN_ACK = 3

HEADER_FORMAT = "!BII32sI"
HEADER_SIZE   = struct.calcsize(HEADER_FORMAT)

# Sunucunun tampon boyutu: başlık + maksimum payload
BUFFER_SIZE = 65535


# ─────────────────────────────────────────────
# Yardımcı Fonksiyonlar
# ─────────────────────────────────────────────

def setup_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(logging.DEBUG)
    handler = logging.StreamHandler()
    fmt = logging.Formatter("[%(asctime)s] %(levelname)s  %(message)s",
                            datefmt="%H:%M:%S")
    handler.setFormatter(fmt)
    logger.addHandler(handler)
    return logger


def compute_checksum(data: bytes) -> bytes:
    """SHA-256 özeti – 32 byte döndürür."""
    return hashlib.sha256(data).digest()


def build_packet(packet_type: int,
                 seq_num: int,
                 total_packets: int,
                 payload: bytes) -> bytes:
    """Protokol paketi oluşturur (client.py ile aynı yapı)."""
    checksum    = compute_checksum(payload)
    payload_len = len(payload)
    header = struct.pack(
        HEADER_FORMAT,
        packet_type,
        seq_num,
        total_packets,
        checksum,
        payload_len,
    )
    return header + payload


def parse_packet(raw: bytes) -> dict:
    """Ham byte dizisini ayrıştırır; hatalıysa None döndürür."""
    if len(raw) < HEADER_SIZE:
        return None
    pkt_type, seq, total, checksum, payload_len = struct.unpack(
        HEADER_FORMAT, raw[:HEADER_SIZE]
    )
    return {
        "packet_type"    : pkt_type,
        "sequence_number": seq,
        "total_packets"  : total,
        "checksum"       : checksum,
        "payload_length" : payload_len,
        "payload"        : raw[HEADER_SIZE: HEADER_SIZE + payload_len],
    }


def verify_checksum(pkt: dict) -> bool:
    """Paketteki checksum ile payload'dan hesaplanan checksum'ı karşılaştırır."""
    expected = compute_checksum(pkt["payload"])
    return pkt["checksum"] == expected


# ─────────────────────────────────────────────
# CSV Log Yöneticisi (sunucu tarafı)
# ─────────────────────────────────────────────

class TransferLogger:
    FIELDS = [
        "timestamp", "event_type", "sequence_number",
        "packet_size", "rtt_ms", "extra"
    ]

    def __init__(self, log_path: str):
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        self._file   = open(log_path, "w", newline="", encoding="utf-8")
        # QUOTE_ALL: extra alanındaki virgüller CSV'yi bozmasın.
        self._writer = csv.DictWriter(
            self._file,
            fieldnames=self.FIELDS,
            quoting=csv.QUOTE_ALL,
        )
        self._writer.writeheader()

    def log(self, event_type: str, seq: int = -1,
            pkt_size: int = 0, rtt_ms: float = 0.0, extra: str = ""):
        self._writer.writerow({
            "timestamp"      : datetime.now().isoformat(timespec="milliseconds"),
            "event_type"     : event_type,
            "sequence_number": seq,
            "packet_size"    : pkt_size,
            "rtt_ms"         : round(rtt_ms, 4),
            "extra"          : extra,
        })
        self._file.flush()

    def close(self):
        self._file.close()


# ─────────────────────────────────────────────
# Ana Alma Mantığı
# ─────────────────────────────────────────────

def run_server(host: str, port: int, loss_rate: float, log_path: str):
    """
    UDP sunucusunu başlatır ve gelen paketleri işler.

    Davranış:
      1. İlk paket (seq=0): Meta veri (dosya adı, toplam paket, hash).
      2. Veri paketleri (seq=1..N): Payload alınır, checksum doğrulanır.
         - Yeni paket   → tampona yaz, ACK gönder.
         - Duplicate    → tampona yazma, sadece ACK gönder.
         - Checksum hatalı → paketi yok say (kayıp simülasyonu etkisi).
      3. FIN paketi: Dosyayı diske kaydet, SHA-256 doğrulaması yap.
    """
    logger = setup_logger("SERVER")
    tlog   = TransferLogger(log_path)

    os.makedirs(RECEIVED_DIR, exist_ok=True)

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.bind((host, port))
    logger.info(f"Sunucu dinliyor: {host}:{port}")
    logger.info(f"Yapay kayıp oranı: {loss_rate:.0%}")

    # ── Durum değişkenleri ────────────────────────────────────────
    buffer: dict       = {}     # {seq_num: payload} – alınan veri parçaları
    received_seqs: set = set()  # Daha önce alınan sequence numaraları (dup kontrolü)
    total_packets      = None
    filename           = None
    expected_hash      = None
    meta_received      = False
    transfer_active    = False
    client_addr        = None

    logger.info("İstemci bağlantısı bekleniyor...")

    while True:
        try:
            raw, addr = sock.recvfrom(BUFFER_SIZE)
        except KeyboardInterrupt:
            logger.info("Sunucu durduruldu.")
            break

        # İlk paketten istemci adresini kaydet
        if client_addr is None:
            client_addr = addr
            logger.info(f"İstemci bağlandı: {addr[0]}:{addr[1]}")

        # ── Yapay kayıp simülasyonu (sunucu tarafı) ───────────────
        if random.random() < loss_rate:
            pkt_tmp = parse_packet(raw)
            seq_tmp = pkt_tmp["sequence_number"] if pkt_tmp else -1
            logger.debug(f"[seq={seq_tmp}] Yapay kayıp – paket düşürüldü (sunucu).")
            tlog.log("retransmission", seq=seq_tmp, extra="server_simulated_loss")
            continue  # ACK göndermeden paketi yok say

        # ── Paketi ayrıştır ───────────────────────────────────────
        pkt = parse_packet(raw)
        if pkt is None:
            logger.warning("Bozuk paket alındı, yok sayılıyor.")
            continue

        pkt_type = pkt["packet_type"]
        seq_num  = pkt["sequence_number"]

        # ── FIN paketi ────────────────────────────────────────────
        if pkt_type == PKT_FIN:
            logger.info("FIN paketi alındı – transfer tamamlanıyor...")
            tlog.log("transfer_end", seq=seq_num)

            # FIN_ACK gönder
            fin_ack = build_packet(PKT_FIN_ACK, seq_num, total_packets or 0, b"FIN_ACK")
            sock.sendto(fin_ack, addr)

            if filename and total_packets:
                _finalize_transfer(
                    buffer, total_packets, filename,
                    expected_hash, logger, tlog
                )

            # Durumu sıfırla – bir sonraki transfere hazır
            buffer         = {}
            received_seqs  = set()
            total_packets  = None
            filename       = None
            expected_hash  = None
            meta_received  = False
            transfer_active = False
            client_addr    = None
            logger.info("─" * 50)
            logger.info("Yeni bağlantı bekleniyor...")
            continue

        # ── Meta veri paketi (seq = 0) ────────────────────────────
        if seq_num == 0 and not meta_received:
            try:
                meta      = pkt["payload"].decode("utf-8")
                parts     = meta.split("|")
                filename  = parts[0]
                total_packets = int(parts[1])
                expected_hash = parts[2] if len(parts) > 2 else None
                meta_received  = True
                transfer_active = True

                tlog.log("transfer_start",
                         extra=f"file={filename} total={total_packets}")
                logger.info(f"Meta alındı → Dosya: {filename} | "
                            f"Toplam paket: {total_packets}")
                logger.info(f"Beklenen SHA-256: {expected_hash}")
            except Exception as e:
                logger.error(f"Meta veri ayrıştırma hatası: {e}")
                continue

            # Meta için ACK gönder
            ack_pkt = build_packet(PKT_ACK, 0, total_packets, b"ACK")
            sock.sendto(ack_pkt, addr)
            continue

        # ── Veri paketi (seq = 1 … total_packets) ─────────────────
        if pkt_type == PKT_DATA:
            # Checksum doğrulaması
            if not verify_checksum(pkt):
                logger.warning(f"[seq={seq_num}] Checksum hatası – paket yok sayıldı.")
                tlog.log("packet_sent", seq=seq_num,
                         extra="checksum_error_dropped")
                continue

            pkt_size = len(raw)

            # Duplicate kontrol
            if seq_num in received_seqs:
                logger.debug(f"[seq={seq_num}] Duplicate paket – "
                             "tampona YAZILMIYOR, ACK yeniden gönderiliyor.")
                tlog.log("ack_received", seq=seq_num, pkt_size=pkt_size,
                         extra="duplicate_ack_resent")
            else:
                # Yeni paket – tampona yaz
                buffer[seq_num] = pkt["payload"]
                received_seqs.add(seq_num)
                tlog.log("packet_sent", seq=seq_num, pkt_size=pkt_size)
                logger.info(f"[{seq_num}/{total_packets}] Paket alındı "
                            f"({pkt_size} byte)")

            # ACK gönder
            ack_pkt = build_packet(PKT_ACK, seq_num, total_packets or 0, b"ACK")
            sock.sendto(ack_pkt, addr)

    sock.close()
    tlog.close()


def _finalize_transfer(buffer: dict, total_packets: int,
                       filename: str, expected_hash: str,
                       logger, tlog):
    """
    Transfer tamamlandığında dosyayı diske yazar ve SHA-256 ile doğrular.
    """
    # Tüm parçaları sıralı birleştir
    assembled = bytearray()
    missing   = []
    for i in range(1, total_packets + 1):
        if i in buffer:
            assembled.extend(buffer[i])
        else:
            missing.append(i)

    if missing:
        logger.warning(f"Eksik paketler: {missing}")

    # Dosyayı kaydet
    out_path  = os.path.join(RECEIVED_DIR, filename)
    with open(out_path, "wb") as f:
        f.write(assembled)
    logger.info(f"Dosya kaydedildi: {out_path} ({len(assembled)} byte)")

    # SHA-256 bütünlük kontrolü
    actual_hash = hashlib.sha256(assembled).hexdigest()
    if expected_hash:
        if actual_hash == expected_hash:
            logger.info(f"✓ Bütünlük doğrulandı – SHA-256 eşleşiyor.")
            tlog.log("transfer_end", extra=f"integrity=OK hash={actual_hash[:16]}...")
        else:
            logger.error(f"✗ Bütünlük HATASI! "
                         f"Beklenen: {expected_hash[:16]}... "
                         f"Alınan  : {actual_hash[:16]}...")
            tlog.log("transfer_end",
                     extra=f"integrity=FAIL expected={expected_hash[:16]} "
                           f"actual={actual_hash[:16]}")
    else:
        logger.info(f"SHA-256: {actual_hash}")


# ─────────────────────────────────────────────
# Komut Satırı Arayüzü
# ─────────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(
        description="NetProbe UDP Sunucusu – Güvenilir dosya alıcı"
    )
    parser.add_argument("--host", default="127.0.0.1",
                        help="Dinlenecek arayüz (varsayılan: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=9000,
                        help="Dinlenecek port (varsayılan: 9000)")
    parser.add_argument("--loss", type=float, default=0.0,
                        help="Yapay kayıp oranı 0.0-1.0 (varsayılan: 0.0)")
    parser.add_argument("--log", default="",
                        help="Log dosyası yolu (varsayılan: logs/server_log_<ts>.csv)")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()

    if args.log:
        log_path = args.log
    else:
        os.makedirs(LOG_DIR, exist_ok=True)
        ts       = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_path = os.path.join(LOG_DIR, f"server_log_{ts}.csv")

    run_server(
        host      = args.host,
        port      = args.port,
        loss_rate = args.loss,
        log_path  = log_path,
    )
