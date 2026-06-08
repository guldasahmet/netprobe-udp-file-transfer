"""
=============================================================
NetProbe - UDP Tabanlı Güvenilir Dosya Aktarım İstemcisi
=============================================================
Grup No    : 46
Proje Üyesi: Ahmet Güldaş
Teslim Adı : Grup46_NetProbe

Açıklama:
  Bu modül, dosyayı UDP paketlerine bölerek sunucuya gönderir.
  Stop-and-Wait ARQ protokolü uygulanmıştır:
    - Her paket için ACK beklenir.
    - Timeout'ta aynı paket yeniden gönderilir (max 5 kez).
  Tüm transfer olayları CSV log dosyasına kaydedilir.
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
# Sabitler
# ─────────────────────────────────────────────
MAX_RETRANSMISSIONS = 5      # Bir paket için maksimum yeniden gönderim sayısı
LOG_DIR             = "logs" # Log dosyalarının kaydedileceği klasör

# Paket tipleri
PKT_DATA = 0   # Veri paketi
PKT_ACK  = 1   # Onay (ACK) paketi
PKT_FIN  = 2   # Transfer sonu bildirimi
PKT_FIN_ACK = 3  # FIN onayı

# Başlık formatı (struct pack/unpack için)
# packet_type   : 1 byte  (B)
# sequence_number: 4 byte  (I)
# total_packets : 4 byte  (I)
# payload_length: 4 byte  (I)
# checksum      : 32 byte (32s) — SHA-256 hex özeti
HEADER_FORMAT = "!BII32sI"          # ağ baytı sırası
HEADER_SIZE   = struct.calcsize(HEADER_FORMAT)


# ─────────────────────────────────────────────
# Yardımcı Fonksiyonlar
# ─────────────────────────────────────────────

def setup_logger(name: str) -> logging.Logger:
    """Konsol çıktısı için basit logger oluşturur."""
    logger = logging.getLogger(name)
    logger.setLevel(logging.DEBUG)
    handler = logging.StreamHandler()
    fmt = logging.Formatter("[%(asctime)s] %(levelname)s  %(message)s",
                            datefmt="%H:%M:%S")
    handler.setFormatter(fmt)
    logger.addHandler(handler)
    return logger


def compute_checksum(data: bytes) -> bytes:
    """Verilen byte dizisinin SHA-256 özetini döndürür (32 byte)."""
    return hashlib.sha256(data).digest()


def build_packet(packet_type: int,
                 seq_num: int,
                 total_packets: int,
                 payload: bytes) -> bytes:
    """
    Protokol paketini oluşturur.

    Başlık alanları:
      packet_type    – paketin türü (DATA/ACK/FIN)
      sequence_number – sıra numarası
      total_packets  – dosyanın toplam parça sayısı
      checksum       – payload'ın SHA-256 özeti (32 byte)
      payload_length – payload boyutu (byte)

    Döndürür:
      header + payload şeklinde birleştirilmiş bytes
    """
    checksum     = compute_checksum(payload)
    payload_len  = len(payload)
    header = struct.pack(
        HEADER_FORMAT,
        packet_type,    # B
        seq_num,        # I
        total_packets,  # I
        checksum,       # 32s
        payload_len,    # I
    )
    return header + payload


def parse_packet(raw: bytes) -> dict:
    """
    Ham byte dizisini ayrıştırır ve sözlük olarak döndürür.
    Başlık bütünlüğü bozuksa None döndürür.
    """
    if len(raw) < HEADER_SIZE:
        return None
    header_bytes = raw[:HEADER_SIZE]
    payload      = raw[HEADER_SIZE:]

    pkt_type, seq, total, checksum, payload_len = struct.unpack(
        HEADER_FORMAT, header_bytes
    )
    return {
        "packet_type"    : pkt_type,
        "sequence_number": seq,
        "total_packets"  : total,
        "checksum"       : checksum,
        "payload_length" : payload_len,
        "payload"        : payload[:payload_len],
    }


def compute_file_hash(filepath: str) -> str:
    """Dosyanın SHA-256 karma değerini hex string olarak döndürür."""
    sha256 = hashlib.sha256()
    with open(filepath, "rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            sha256.update(chunk)
    return sha256.hexdigest()


# ─────────────────────────────────────────────
# CSV Log Yöneticisi
# ─────────────────────────────────────────────

class TransferLogger:
    """
    Transfer olaylarını CSV dosyasına kaydeden yardımcı sınıf.

    Desteklenen olay tipleri:
      transfer_start, transfer_end,
      packet_sent, ack_received,
      timeout, retransmission
    """

    FIELDS = [
        "timestamp", "event_type", "sequence_number",
        "packet_size", "rtt_ms", "extra"
    ]

    def __init__(self, log_path: str):
        os.makedirs(os.path.dirname(log_path), exist_ok=True)
        self._file   = open(log_path, "w", newline="", encoding="utf-8")
        # QUOTE_ALL: tüm alanları tırnak içine alır;
        # böylece extra alandaki virgüller CSV'yi bozmaz.
        self._writer = csv.DictWriter(
            self._file,
            fieldnames=self.FIELDS,
            quoting=csv.QUOTE_ALL,
        )
        self._writer.writeheader()

    def log(self, event_type: str, seq: int = -1,
            pkt_size: int = 0, rtt_ms: float = 0.0, extra: str = ""):
        """Tek bir satır yazar."""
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
# Ana Gönderim Mantığı
# ─────────────────────────────────────────────

def send_file(host: str, port: int, filepath: str,
              packet_size: int, timeout: float,
              loss_rate: float, log_path: str):
    """
    Dosyayı UDP üzerinden Stop-and-Wait ARQ ile gönderir.

    Parametreler:
      host        – sunucu IP adresi
      port        – sunucu portu
      filepath    – gönderilecek dosyanın yolu
      packet_size – payload boyutu (byte)
      timeout     – ACK bekleme süresi (saniye)
      loss_rate   – yapay paket kaybı oranı [0.0 – 1.0]
      log_path    – CSV log dosyasının yolu
    """
    logger     = setup_logger("CLIENT")
    tlog       = TransferLogger(log_path)

    # ── Dosyayı oku ve parçalara böl ──────────────────────────────
    if not os.path.isfile(filepath):
        logger.error(f"Dosya bulunamadı: {filepath}")
        sys.exit(1)

    with open(filepath, "rb") as f:
        file_data = f.read()

    file_hash = hashlib.sha256(file_data).hexdigest()
    filename  = os.path.basename(filepath)

    # Dosyayı packet_size byte'lık parçalara böl
    chunks = [
        file_data[i : i + packet_size]
        for i in range(0, len(file_data), packet_size)
    ]
    if not chunks:
        chunks = [b""]   # Boş dosya desteği

    total_packets = len(chunks)
    logger.info(f"Dosya: {filename} | Boyut: {len(file_data)} byte "
                f"| Parça: {total_packets} | Paket boyutu: {packet_size} byte")
    logger.info(f"SHA-256: {file_hash}")

    # ── UDP soketi oluştur ─────────────────────────────────────────
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.settimeout(timeout)

    server_addr = (host, port)

    # ── Transfer başlangıcı – ilk mesaj: dosya meta verisi ────────
    # Meta veri: "FILENAME|TOTAL_PACKETS|FILE_HASH" formatında gönderilir
    meta_payload = f"{filename}|{total_packets}|{file_hash}".encode("utf-8")
    meta_packet  = build_packet(PKT_DATA, 0, total_packets, meta_payload)
    # Meta paket gönderimi (seq = 0, server bu paketi özel olarak işler)
    # Not: meta paket seq 0 ile gider, asıl veri seq 1'den başlar

    tlog.log("transfer_start", extra=f"file={filename} total={total_packets}")
    start_time = time.time()

    # Meta veriyi ilet (retry mantığı aynı)
    _send_with_retry(sock, server_addr, meta_packet, seq_num=0,
                     pkt_size=len(meta_packet), timeout=timeout,
                     loss_rate=0.0,   # meta paket kayıpsız gönderilir
                     tlog=tlog, logger=logger, is_meta=True)

    # ── Veri paketlerini gönder (seq 1 … total_packets) ───────────
    total_bytes_sent    = 0
    total_retransmits   = 0
    rtt_list            = []

    for i, chunk in enumerate(chunks):
        seq_num = i + 1   # Sıra numarası 1'den başlar
        packet  = build_packet(PKT_DATA, seq_num, total_packets, chunk)
        pkt_size_bytes = len(packet)

        retransmits, rtt = _send_with_retry(
            sock, server_addr, packet,
            seq_num    = seq_num,
            pkt_size   = pkt_size_bytes,
            timeout    = timeout,
            loss_rate  = loss_rate,
            tlog       = tlog,
            logger     = logger,
        )

        total_bytes_sent  += pkt_size_bytes
        total_retransmits += retransmits
        if rtt > 0:
            rtt_list.append(rtt)

        logger.info(f"[{seq_num}/{total_packets}] Gönderildi  "
                    f"RTT={rtt*1000:.1f}ms  Yeniden={retransmits}")

    end_time       = time.time()
    elapsed        = end_time - start_time
    avg_rtt_ms     = (sum(rtt_list) / len(rtt_list) * 1000) if rtt_list else 0.0
    throughput_kbps = (total_bytes_sent * 8) / elapsed / 1000 if elapsed > 0 else 0

    # ── FIN paketi gönder ─────────────────────────────────────────
    fin_payload = b"FIN"
    fin_packet  = build_packet(PKT_FIN, total_packets + 1, total_packets, fin_payload)
    _send_fin(sock, server_addr, fin_packet, timeout, logger)

    tlog.log("transfer_end",
             extra=(f"elapsed={elapsed:.3f}s "
                    f"throughput={throughput_kbps:.2f}kbps "
                    f"retransmits={total_retransmits} "
                    f"avg_rtt={avg_rtt_ms:.2f}ms"))

    logger.info("=" * 55)
    logger.info(f"Transfer tamamlandı!")
    logger.info(f"  Süre          : {elapsed:.3f} saniye")
    logger.info(f"  Throughput    : {throughput_kbps:.2f} Kbps")
    logger.info(f"  Yeniden gönder: {total_retransmits}")
    logger.info(f"  Ort. RTT      : {avg_rtt_ms:.2f} ms")
    logger.info("=" * 55)

    sock.close()
    tlog.close()


def _send_with_retry(sock, server_addr, packet, seq_num,
                     pkt_size, timeout, loss_rate, tlog, logger,
                     is_meta=False):
    """
    Stop-and-Wait: paketi gönder, ACK bekle; timeout'ta tekrar dene.

    Döndürür:
      (retransmit_count, rtt_seconds)
    """
    retransmit_count = 0
    sent_time        = None

    for attempt in range(MAX_RETRANSMISSIONS + 1):
        # ── Yapay kayıp simülasyonu ──────────────────────────────
        if not is_meta and random.random() < loss_rate:
            logger.debug(f"[seq={seq_num}] Yapay kayıp – paket düşürüldü.")
            tlog.log("retransmission", seq=seq_num, pkt_size=pkt_size,
                     extra="simulated_loss")
            # Timeout simüle etmek için bekliyoruz
            time.sleep(timeout)
            retransmit_count += 1
            continue

        # ── Paketi gönder ────────────────────────────────────────
        sock.sendto(packet, server_addr)
        sent_time = time.time()

        if attempt == 0:
            tlog.log("packet_sent", seq=seq_num, pkt_size=pkt_size)
        else:
            tlog.log("retransmission", seq=seq_num, pkt_size=pkt_size,
                     extra=f"attempt={attempt}")

        # ── ACK bekle ────────────────────────────────────────────
        try:
            ack_raw, _ = sock.recvfrom(HEADER_SIZE + 64)
            recv_time  = time.time()
            rtt        = recv_time - sent_time

            ack = parse_packet(ack_raw)
            if ack and ack["packet_type"] == PKT_ACK \
                    and ack["sequence_number"] == seq_num:
                # Doğru ACK alındı
                tlog.log("ack_received", seq=seq_num,
                         rtt_ms=rtt * 1000)
                return retransmit_count, rtt

        except socket.timeout:
            # Timeout: yeniden gönderim
            tlog.log("timeout", seq=seq_num,
                     extra=f"attempt={attempt+1}")
            logger.warning(f"[seq={seq_num}] Timeout! Yeniden gönderiliyor "
                           f"({attempt+1}/{MAX_RETRANSMISSIONS})...")
            retransmit_count += 1

    # Maksimum deneme aşıldı
    logger.error(f"[seq={seq_num}] Maksimum yeniden gönderim aşıldı! "
                 "Paket iletimi başarısız.")
    return retransmit_count, 0.0


def _send_fin(sock, server_addr, fin_packet, timeout, logger):
    """FIN paketini gönderir ve FIN_ACK bekler."""
    for attempt in range(MAX_RETRANSMISSIONS):
        sock.sendto(fin_packet, server_addr)
        try:
            raw, _ = sock.recvfrom(512)
            pkt = parse_packet(raw)
            if pkt and pkt["packet_type"] == PKT_FIN_ACK:
                logger.info("FIN_ACK alındı – bağlantı kapatılıyor.")
                return
        except socket.timeout:
            logger.warning(f"FIN için timeout ({attempt+1}/{MAX_RETRANSMISSIONS})")
    logger.warning("FIN_ACK alınamadı, bağlantı kapatılıyor.")


# ─────────────────────────────────────────────
# Komut Satırı Arayüzü
# ─────────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(
        description="NetProbe UDP İstemci – Güvenilir dosya gönderici"
    )
    parser.add_argument("--host",        default="127.0.0.1",
                        help="Sunucu IP adresi (varsayılan: 127.0.0.1)")
    parser.add_argument("--port",        type=int, default=9000,
                        help="Sunucu portu (varsayılan: 9000)")
    parser.add_argument("--file",        required=True,
                        help="Gönderilecek dosya yolu")
    parser.add_argument("--packet-size", type=int, default=1024,
                        help="Payload boyutu byte cinsinden (varsayılan: 1024)")
    parser.add_argument("--timeout",     type=float, default=0.5,
                        help="ACK bekleme süresi saniye (varsayılan: 0.5)")
    parser.add_argument("--loss",        type=float, default=0.0,
                        help="Yapay paket kayıp oranı 0.0-1.0 (varsayılan: 0.0)")
    parser.add_argument("--log",         default="",
                        help="Log dosyası yolu (varsayılan: logs/transfer_log_<ts>.csv)")
    return parser.parse_args()


if __name__ == "__main__":
    args = parse_args()

    # Log dosyası yolunu belirle
    if args.log:
        log_path = args.log
    else:
        os.makedirs(LOG_DIR, exist_ok=True)
        ts       = datetime.now().strftime("%Y%m%d_%H%M%S")
        log_path = os.path.join(LOG_DIR, f"transfer_log_{ts}.csv")

    send_file(
        host        = args.host,
        port        = args.port,
        filepath    = args.file,
        packet_size = args.packet_size,
        timeout     = args.timeout,
        loss_rate   = args.loss,
        log_path    = log_path,
    )
