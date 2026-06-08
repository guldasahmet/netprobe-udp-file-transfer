"""
=============================================================
NetProbe - Performans Analiz ve Grafik Modülü
=============================================================
Grup No    : 46
Proje Üyesi: Ahmet Güldaş
Teslim Adı : Grup46_NetProbe

Açıklama:
  Transfer log CSV dosyasını okuyarak şu metrikleri hesaplar:
    - throughput      : Gönderilen toplam bit / süre (Kbps)
    - goodput         : Faydalı veri / süre (Kbps)
    - completion_time : Transfer süresi (saniye)
    - retransmission_rate : Yeniden gönderim oranı
    - packet_loss_rate    : Paket kayıp oranı tahmini
    - average_rtt         : Ortalama RTT (ms)

  Üretilen grafikler results/ klasörüne kaydedilir.

Kullanım:
  python analyze.py --log logs/transfer_log.csv
  python analyze.py --log logs/transfer_log.csv --compare  (çoklu log)
=============================================================
"""

import os
import sys
import argparse
import pandas as pd
import matplotlib
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from matplotlib.gridspec import GridSpec
from datetime import datetime

# GUI olmayan ortamlar için arka uç seçimi
matplotlib.use("Agg")

RESULTS_DIR = "results"


# ─────────────────────────────────────────────
# Metrikleri Hesapla
# ─────────────────────────────────────────────

def compute_metrics(df: pd.DataFrame, label: str = "") -> dict:
    """
    Transfer log DataFrame'inden performans metriklerini hesaplar.

    Parametreler:
      df    – CSV'den okunan pandas DataFrame
      label – (opsiyonel) senaryo etiketi

    Döndürür:
      Metrikleri içeren sözlük
    """
    # ── Zaman bilgisi ─────────────────────────────────────────────
    # format='mixed': her sat\u0131r ayr\u0131 ayr\u0131 ayr\u0131\u015ft\u0131r\u0131l\u0131r;
    # QUOTE_ALL ile yaz\u0131lm\u0131\u015f veya karma\u015f\u0131k format\u0131 olan dosyalarda da \u00e7al\u0131\u015f\u0131r.
    df["timestamp"] = (
        df["timestamp"]
        .astype(str)
        .str.strip('"')   # QUOTE_ALL'dan kalan tırnak karakterlerini temizle
        .pipe(pd.to_datetime, format="mixed")
    )
    df = df.sort_values("timestamp").reset_index(drop=True)


    start_row = df[df["event_type"] == "transfer_start"]
    end_row   = df[df["event_type"] == "transfer_end"]

    if start_row.empty or end_row.empty:
        print(f"[UYARI] {label}: transfer_start veya transfer_end bulunamadı.")
        # Mevcut verilerden süreyi tahmin et
        t_start = df["timestamp"].iloc[0]
        t_end   = df["timestamp"].iloc[-1]
    else:
        t_start = start_row["timestamp"].iloc[0]
        t_end   = end_row["timestamp"].iloc[-1]

    completion_time = (t_end - t_start).total_seconds()
    completion_time = max(completion_time, 1e-6)  # Sıfır bölme koruması

    # ── Gönderilen paketler ───────────────────────────────────────
    sent_df   = df[df["event_type"] == "packet_sent"]
    retx_df   = df[df["event_type"] == "retransmission"]
    ack_df    = df[df["event_type"] == "ack_received"]
    timeout_df = df[df["event_type"] == "timeout"]

    total_sent        = len(sent_df)
    total_retransmit  = len(retx_df)
    total_ack         = len(ack_df)
    total_timeout     = len(timeout_df)

    # Toplam byte (başlık dahil)
    total_bytes = sent_df["packet_size"].sum() if "packet_size" in sent_df.columns else 0
    # Yeniden gönderilen byte (tahmin: ortalama paket boyutu)
    avg_pkt_size = (total_bytes / total_sent) if total_sent > 0 else 0
    retx_bytes   = total_retransmit * avg_pkt_size

    # Faydalı veri ≈ toplam - yeniden gönderim overhead
    goodput_bytes = max(total_bytes - retx_bytes, 0)

    # ── Metrikler ─────────────────────────────────────────────────
    throughput_kbps = (total_bytes * 8) / completion_time / 1000
    goodput_kbps    = (goodput_bytes * 8) / completion_time / 1000

    retx_rate   = (total_retransmit / total_sent) if total_sent > 0 else 0
    # Kayıp oranı ≈ timeout / (gönderim + timeout)
    loss_rate   = (total_timeout / (total_sent + total_timeout)) \
                   if (total_sent + total_timeout) > 0 else 0

    # RTT istatistikleri
    rtt_series = ack_df["rtt_ms"].dropna()
    rtt_series = rtt_series[rtt_series > 0]
    avg_rtt    = rtt_series.mean() if not rtt_series.empty else 0.0
    min_rtt    = rtt_series.min()  if not rtt_series.empty else 0.0
    max_rtt    = rtt_series.max()  if not rtt_series.empty else 0.0
    std_rtt    = rtt_series.std()  if not rtt_series.empty else 0.0

    metrics = {
        "label"              : label,
        "completion_time"    : round(completion_time, 4),
        "throughput_kbps"    : round(throughput_kbps, 4),
        "goodput_kbps"       : round(goodput_kbps, 4),
        "retransmission_rate": round(retx_rate, 4),
        "packet_loss_rate"   : round(loss_rate, 4),
        "average_rtt_ms"     : round(avg_rtt, 4),
        "min_rtt_ms"         : round(min_rtt, 4),
        "max_rtt_ms"         : round(max_rtt, 4),
        "std_rtt_ms"         : round(std_rtt, 4),
        "total_packets"      : total_sent,
        "total_retransmits"  : total_retransmit,
        "total_timeouts"     : total_timeout,
        "total_bytes_sent"   : int(total_bytes),
        # Ham veri – grafik için
        "_rtt_series"        : rtt_series,
        "_sent_df"           : sent_df,
        "_ack_df"            : ack_df,
        "_retx_df"           : retx_df,
    }
    return metrics


# ─────────────────────────────────────────────
# Grafik Üretimi
# ─────────────────────────────────────────────

def _apply_style():
    """Matplotlib global stilini ayarlar."""
    plt.rcParams.update({
        "figure.facecolor"  : "#1a1a2e",
        "axes.facecolor"    : "#16213e",
        "axes.edgecolor"    : "#0f3460",
        "axes.labelcolor"   : "#e0e0e0",
        "axes.titlecolor"   : "#e0e0e0",
        "axes.grid"         : True,
        "grid.color"        : "#0f3460",
        "grid.linestyle"    : "--",
        "grid.alpha"        : 0.5,
        "xtick.color"       : "#a0a0c0",
        "ytick.color"       : "#a0a0c0",
        "text.color"        : "#e0e0e0",
        "legend.facecolor"  : "#0f3460",
        "legend.edgecolor"  : "#e94560",
        "font.family"       : "DejaVu Sans",
        "font.size"         : 10,
    })


PALETTE = ["#e94560", "#0f3460", "#533483", "#e84393", "#2ecc71", "#f39c12"]


def plot_single(metrics: dict, out_dir: str) -> str:
    """
    Tek bir log dosyası için 2x3'lük kapsamlı grafik paneli oluşturur.

    Grafikler:
      1. RTT zaman serisi
      2. RTT dağılımı (histogram)
      3. Paket tipi dağılımı (pasta)
      4. Throughput vs Goodput (bar)
      5. Kümülatif gönderilen paket sayısı
      6. Metrik özet tablosu
    """
    _apply_style()
    fig = plt.figure(figsize=(16, 10))
    fig.suptitle(
        f"NetProbe Performans Analizi – {metrics['label']}",
        fontsize=15, fontweight="bold", color="#e94560", y=0.98
    )
    gs = GridSpec(2, 3, figure=fig, hspace=0.4, wspace=0.35)

    rtt_s   = metrics["_rtt_series"]
    sent_df = metrics["_sent_df"]
    ack_df  = metrics["_ack_df"]
    retx_df = metrics["_retx_df"]

    # ── 1. RTT Zaman Serisi ───────────────────────────────────────
    ax1 = fig.add_subplot(gs[0, 0])
    if not rtt_s.empty and not ack_df.empty:
        times = pd.to_datetime(ack_df["timestamp"]).reset_index(drop=True)
        rtt_vals = rtt_s.reset_index(drop=True)
        ax1.plot(range(len(rtt_vals)), rtt_vals,
                 color=PALETTE[0], linewidth=1.2, alpha=0.85, label="RTT (ms)")
        ax1.axhline(metrics["average_rtt_ms"], color=PALETTE[2],
                    linestyle="--", linewidth=1, label=f"Ort={metrics['average_rtt_ms']:.1f}ms")
        ax1.fill_between(range(len(rtt_vals)), rtt_vals,
                         alpha=0.15, color=PALETTE[0])
    ax1.set_title("RTT Zaman Serisi")
    ax1.set_xlabel("Paket No")
    ax1.set_ylabel("RTT (ms)")
    ax1.legend(fontsize=8)

    # ── 2. RTT Histogramı ────────────────────────────────────────
    ax2 = fig.add_subplot(gs[0, 1])
    if not rtt_s.empty:
        ax2.hist(rtt_s, bins=20, color=PALETTE[0], edgecolor="#0f3460",
                 alpha=0.85, rwidth=0.85)
        ax2.axvline(metrics["average_rtt_ms"], color=PALETTE[2],
                    linestyle="--", linewidth=1.5,
                    label=f"Ort={metrics['average_rtt_ms']:.1f}ms")
        ax2.legend(fontsize=8)
    ax2.set_title("RTT Dağılımı")
    ax2.set_xlabel("RTT (ms)")
    ax2.set_ylabel("Frekans")

    # ── 3. Paket Tipi Dağılımı ────────────────────────────────────
    ax3 = fig.add_subplot(gs[0, 2])
    labels_pie  = []
    sizes_pie   = []
    colors_pie  = []
    n_sent = metrics["total_packets"]
    n_retx = metrics["total_retransmits"]
    n_tout = metrics["total_timeouts"]
    if n_sent  > 0: labels_pie.append("Gönderim");    sizes_pie.append(n_sent);  colors_pie.append(PALETTE[0])
    if n_retx  > 0: labels_pie.append("Yeniden G."); sizes_pie.append(n_retx);  colors_pie.append(PALETTE[2])
    if n_tout  > 0: labels_pie.append("Timeout");     sizes_pie.append(n_tout);  colors_pie.append(PALETTE[5])
    if sizes_pie:
        wedges, texts, autotexts = ax3.pie(
            sizes_pie, labels=labels_pie, colors=colors_pie,
            autopct="%1.1f%%", startangle=140,
            textprops={"color": "#e0e0e0", "fontsize": 9},
            wedgeprops={"edgecolor": "#1a1a2e", "linewidth": 1.5}
        )
        for at in autotexts:
            at.set_color("#ffffff")
    ax3.set_title("Paket Olayları Dağılımı")

    # ── 4. Throughput vs Goodput ──────────────────────────────────
    ax4 = fig.add_subplot(gs[1, 0])
    categories = ["Throughput\n(Kbps)", "Goodput\n(Kbps)"]
    values     = [metrics["throughput_kbps"], metrics["goodput_kbps"]]
    bars = ax4.bar(categories, values, color=[PALETTE[0], PALETTE[4]],
                   edgecolor="#0f3460", linewidth=1.2, width=0.5)
    for bar, val in zip(bars, values):
        ax4.text(bar.get_x() + bar.get_width() / 2,
                 bar.get_height() + max(values) * 0.02,
                 f"{val:.1f}", ha="center", va="bottom",
                 fontsize=9, color="#e0e0e0")
    ax4.set_title("Throughput ve Goodput")
    ax4.set_ylabel("Hız (Kbps)")
    ax4.yaxis.set_major_formatter(mticker.FormatStrFormatter("%.1f"))

    # ── 5. Kümülatif Paket İlerlemesi ────────────────────────────
    ax5 = fig.add_subplot(gs[1, 1])
    if not sent_df.empty:
        cum = pd.to_datetime(sent_df["timestamp"]).sort_values().reset_index(drop=True)
        ax5.step(range(len(cum)), range(1, len(cum) + 1),
                 where="post", color=PALETTE[0], linewidth=1.5)
        ax5.fill_between(range(len(cum)), range(1, len(cum) + 1),
                         step="post", alpha=0.15, color=PALETTE[0])
    ax5.set_title("Kümülatif Gönderilen Paket")
    ax5.set_xlabel("Zaman (paket adımı)")
    ax5.set_ylabel("Toplam Gönderim")

    # ── 6. Özet Tablo ─────────────────────────────────────────────
    ax6 = fig.add_subplot(gs[1, 2])
    ax6.axis("off")
    table_data = [
        ["Metrik", "Değer"],
        ["Süre (s)",           f"{metrics['completion_time']:.3f}"],
        ["Throughput (Kbps)",  f"{metrics['throughput_kbps']:.2f}"],
        ["Goodput (Kbps)",     f"{metrics['goodput_kbps']:.2f}"],
        ["Ort. RTT (ms)",      f"{metrics['average_rtt_ms']:.2f}"],
        ["Min RTT (ms)",       f"{metrics['min_rtt_ms']:.2f}"],
        ["Max RTT (ms)",       f"{metrics['max_rtt_ms']:.2f}"],
        ["Yeniden Gönderim %", f"{metrics['retransmission_rate']*100:.1f}"],
        ["Paket Kayıp %",      f"{metrics['packet_loss_rate']*100:.1f}"],
        ["Toplam Paket",       str(metrics["total_packets"])],
        ["Toplam Byte",        str(metrics["total_bytes_sent"])],
    ]
    tbl = ax6.table(
        cellText   = table_data[1:],
        colLabels  = table_data[0],
        cellLoc    = "center",
        loc        = "center",
        colColours = [PALETTE[0], PALETTE[0]],
    )
    tbl.auto_set_font_size(False)
    tbl.set_fontsize(9)
    tbl.scale(1, 1.4)
    # Hücre renkleri
    for (row, col), cell in tbl.get_celld().items():
        cell.set_edgecolor("#0f3460")
        if row == 0:
            cell.set_text_props(color="white", fontweight="bold")
            cell.set_facecolor("#e94560")
        else:
            cell.set_facecolor("#16213e" if row % 2 == 0 else "#0f3460")
            cell.set_text_props(color="#e0e0e0")
    ax6.set_title("Performans Özeti", pad=10)

    # Kaydet
    os.makedirs(out_dir, exist_ok=True)
    ts       = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(out_dir, f"analysis_{ts}.png")
    plt.savefig(out_path, dpi=150, bbox_inches="tight",
                facecolor=fig.get_facecolor())
    plt.close()
    return out_path


def plot_compare(metrics_list: list, out_dir: str) -> str:
    """
    Birden fazla senaryo için karşılaştırmalı grafik oluşturur.

    Grafik içeriği:
      1. Throughput karşılaştırması
      2. Goodput karşılaştırması
      3. Ortalama RTT karşılaştırması
      4. Yeniden gönderim oranı
      5. Tamamlanma süresi
      6. Throughput / Goodput oranı
    """
    _apply_style()
    labels     = [m["label"] for m in metrics_list]
    n          = len(labels)
    bar_colors = [PALETTE[i % len(PALETTE)] for i in range(n)]

    fig, axes = plt.subplots(2, 3, figsize=(17, 9))
    fig.suptitle(
        "NetProbe – Senaryo Karşılaştırması",
        fontsize=15, fontweight="bold", color="#e94560"
    )
    fig.patch.set_facecolor("#1a1a2e")

    def _bar(ax, vals, title, ylabel, color_list):
        x = range(len(labels))
        bars = ax.bar(x, vals, color=color_list,
                      edgecolor="#0f3460", linewidth=1.2, width=0.5)
        ax.set_xticks(x)
        ax.set_xticklabels(labels, fontsize=8, rotation=15, ha="right")
        ax.set_title(title, fontsize=10)
        ax.set_ylabel(ylabel, fontsize=9)
        for bar, val in zip(bars, vals):
            ax.text(bar.get_x() + bar.get_width() / 2,
                    bar.get_height() + max(vals, default=1) * 0.02,
                    f"{val:.2f}", ha="center", va="bottom",
                    fontsize=8, color="#e0e0e0")

    _bar(axes[0, 0], [m["throughput_kbps"]     for m in metrics_list],
         "Throughput (Kbps)", "Kbps", bar_colors)
    _bar(axes[0, 1], [m["goodput_kbps"]         for m in metrics_list],
         "Goodput (Kbps)", "Kbps", bar_colors)
    _bar(axes[0, 2], [m["average_rtt_ms"]       for m in metrics_list],
         "Ortalama RTT (ms)", "ms", bar_colors)
    _bar(axes[1, 0], [m["retransmission_rate"]*100 for m in metrics_list],
         "Yeniden Gönderim (%)", "%", bar_colors)
    _bar(axes[1, 1], [m["completion_time"]      for m in metrics_list],
         "Tamamlanma Süresi (s)", "saniye", bar_colors)

    # Throughput / Goodput oranı
    ratios = [
        (m["goodput_kbps"] / m["throughput_kbps"] * 100)
        if m["throughput_kbps"] > 0 else 0
        for m in metrics_list
    ]
    _bar(axes[1, 2], ratios, "Goodput/Throughput Oranı (%)", "%", bar_colors)

    plt.tight_layout(rect=[0, 0, 1, 0.96])

    os.makedirs(out_dir, exist_ok=True)
    ts       = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = os.path.join(out_dir, f"comparison_{ts}.png")
    plt.savefig(out_path, dpi=150, bbox_inches="tight",
                facecolor=fig.get_facecolor())
    plt.close()
    return out_path


def print_metrics(m: dict):
    """Metrikleri düzgün biçimde terminale yazdırır."""
    print("\n" + "=" * 55)
    print(f"  Senaryo: {m['label']}")
    print("=" * 55)
    print(f"  Tamamlanma süresi : {m['completion_time']:.4f} s")
    print(f"  Throughput        : {m['throughput_kbps']:.4f} Kbps")
    print(f"  Goodput           : {m['goodput_kbps']:.4f} Kbps")
    print(f"  Ort. RTT          : {m['average_rtt_ms']:.4f} ms")
    print(f"  Min RTT           : {m['min_rtt_ms']:.4f} ms")
    print(f"  Max RTT           : {m['max_rtt_ms']:.4f} ms")
    print(f"  Std RTT           : {m['std_rtt_ms']:.4f} ms")
    print(f"  Yeniden gönderim  : {m['retransmission_rate']*100:.2f}%")
    print(f"  Paket kayıp oranı : {m['packet_loss_rate']*100:.2f}%")
    print(f"  Toplam paket      : {m['total_packets']}")
    print(f"  Toplam yeniden G  : {m['total_retransmits']}")
    print(f"  Toplam timeout    : {m['total_timeouts']}")
    print(f"  Toplam byte       : {m['total_bytes_sent']}")
    print("=" * 55 + "\n")


# ─────────────────────────────────────────────
# Komut Satırı Arayüzü
# ─────────────────────────────────────────────

def parse_args():
    parser = argparse.ArgumentParser(
        description="NetProbe Analiz – Transfer loglarını analiz eder ve grafik üretir"
    )
    parser.add_argument(
        "--log", nargs="+", required=True,
        help="Analiz edilecek CSV log dosya(ları) – birden fazla için boşlukla ayır"
    )
    parser.add_argument(
        "--labels", nargs="+", default=None,
        help="Her log dosyası için etiket (opsiyonel)"
    )
    parser.add_argument(
        "--out", default=RESULTS_DIR,
        help=f"Grafik çıktı klasörü (varsayılan: {RESULTS_DIR})"
    )
    parser.add_argument(
        "--no-compare", action="store_true",
        help="Birden fazla log olsa da karşılaştırma grafiği üretme"
    )
    return parser.parse_args()


if __name__ == "__main__":
    args   = parse_args()
    logs   = args.log
    labels = args.labels or [os.path.basename(p).replace(".csv", "") for p in logs]

    if len(labels) < len(logs):
        labels += [os.path.basename(p) for p in logs[len(labels):]]

    all_metrics = []

    for log_path, label in zip(logs, labels):
        if not os.path.isfile(log_path):
            print(f"[HATA] Dosya bulunamadı: {log_path}")
            sys.exit(1)

        df      = pd.read_csv(log_path)
        metrics = compute_metrics(df, label=label)
        print_metrics(metrics)
        all_metrics.append(metrics)

        # Tek log grafiği
        path = plot_single(metrics, args.out)
        print(f"  Grafik kaydedildi: {path}")

    # Karşılaştırma grafiği (birden fazla log varsa)
    if len(all_metrics) > 1 and not args.no_compare:
        cmp_path = plot_compare(all_metrics, args.out)
        print(f"\n  Karşılaştırma grafiği: {cmp_path}")
