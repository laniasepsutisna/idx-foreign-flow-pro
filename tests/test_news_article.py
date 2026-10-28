"""Ekstraksi isi artikel IHSG Flow: zona terkait, paywall, pagination, <p> tanpa tutup."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import ihsg as ih  # noqa: E402
import thresholds as TH  # noqa: E402

# --- HTML ringkas meniru struktur portal nyata (Emitennews / Kontan Insight / Kompas / Detik) ---

EMITENNEWS = """
<html><head><meta property="og:title" content="Wall Street Perkasa, Aksi Jual Tekan IHSG">
<meta property="og:description" content="IHSG diprediksi melemah."></head>
<body>
<div class="article-body">
  <div id="post-content" data-total-words="211">
    <p><strong>EmitenNews.com -</strong> Indeks bursa Wall Street kembali melanjutkan penguatan. Itu ditopang optimisme investor terhadap emiten produsen chip dan rilis laporan keuangan kuartal ketiga.
    <p>Penguatan Broadcom membuat saham produsen chip lain ikut terdongkrak naik. Micron Technology melesat 2,77 persen setelah sentimen pembiayaan data center.
    <div class="home-ads"><script>ads();</script></div>
    <p>Sementara itu, aksi jual investor asing berlanjut, dan pelemahan nilai tukar rupiah berpeluang menjadi sentimen negatif untuk IHSG. Support di 5.185.
    <p>Retail Research CGS International Sekuritas menjagokan saham HMSP, GGRM, dan AALI pada perdagangan hari ini.
  </div>
</div>
<h2 class="title-content">Related News</h2>
<div class="news-container other-emiten-news-wrapper">
  <a class="news-card-1 other-emiten-news-card" href="/a">
    <p class="news-list m-0">IHSG Siang Ini Anjlok 1,65%, Meski Net Sell Asing Cuma Rp166,73 Miliar</p>
  </a>
  <a class="news-card-1" href="/b">
    <p class="news-list m-0">Dibuka Melemah, IHSG Lanjut Terkoreksi 0,35 Persen ke 5.247</p>
  </a>
  <a class="news-card-1" href="/c">
    <p class="news-list m-0">IHSG Kembali Tertekan, ini Ramalan Fitch</p>
  </a>
</div>
</body></html>
"""

KONTAN_PAYWALL = """
<html><head>
<meta property="og:title" content="Menakar Potensi Dampak Outflow Asing">
<meta property="og:description" content="Intervensi Danantara belum tentu cukup.">
<script type="application/ld+json">
{"@type":"NewsArticle","isAccessibleForFree":false,
 "hasPart":{"@type":"WebPageElement","isAccessibleForFree":"False","cssSelector":".paywall"}}
</script>
</head>
<body>
<article>
<p><strong>KONTAN.CO.ID - JAKARTA.</strong> Indeks Harga Saham Gabungan (IHSG) berisiko mengalami koreksi jauh lebih dalam jika arus keluar dana asing jumbo.</p>
<p>Risiko tersebut semakin besar apabila disertai pelemahan nilai tukar rupiah dan meningkatnya persepsi risiko.</p>
</article>
<div class="kgmPWall">
  <div class="kgmPWall-head">Kontan Digital Premium Access</div>
  <a href="/subscription">Berlangganan Sekarang</a>
</div>
<p>Pengusaha smelter mesti bersiap mengamankan pasokan batubara untuk PLTU.</p>
</body></html>
"""

KOMPAS = """
<html><head>
<meta property="og:title" content="IHSG Turun 1,48 Persen, Ada Potensi Pulih Sesi 2?">
<meta property="og:description" content="IHSG melemah 1,48 persen ke 5.188.">
</head>
<body>
<p class="social--dshare">IHSG Turun 1,48 Persen, Ada Potensi Pulih Sesi 2?</p>
<p>Tim Redaksi</p>
<div class="read__content">
<div class="clearfix">
<p><strong>JAKARTA, KOMPAS.com-</strong> Indeks Harga Saham Gabungan (IHSG) melemah 77,786 poin atau 1,48 persen ke level 5.188,344 pada perdagangan Rabu sekitar pukul 10.05 WIB.</p>
<p>Berdasarkan data perdagangan Bursa Efek Indonesia (BEI), IHSG dibuka pada area 5.249,069. Indeks sempat menyentuh angka tertinggi 5.256,381, sebelum merosot ke level terendah 5.182,406.</p>
<p>Sebanyak 500 saham melemah, 160 saham menguat dan 123 saham bergerak stagnan.</p>
<p>Volume perdagangan mencapai 10,567 miliar saham dengan nilai transaksi Rp 4,546 triliun. Untuk frekuensi transaksi menyentuh 572.778 kali.</p>
<p><strong>Baca juga: <a class="inner-link-baca-juga" href="/x">IHSG Hari Ini Dibuka Melemah 0,32 Persen ke Level 5.249,07</a></strong></p>
<p>BRI Danareksa Sekuritas mencatat IHSG bisa mengalami technical rebound jika mampu bertahan di area support 5.118-5.182. Namun momentum indeks mulai melemah setelah muncul pola bearish engulfing.</p>
<p>IHSG sebelumnya mengalami technical rebound dari area 4.900-5.000. Akan tetapi, trennya mulai kehilangan momentum setelah indeks membentuk pola bearish engulfing di area resistance.</p>
<p><i>Bayangkan seorang anak Indonesia bercita-cita menjadi dokter. Bersama Ekspedisi Kata ke Nyata Kompas.com, Anda bisa membantu melalui donasi lewat tautan.</i></p>
</div>
</div>
<template id="paywallArsip-tpl"><div class="paywallArsip">Berlangganan untuk membacanya kembali kapan saja.</div></template>
<div class="most ga--most"><p>Saham HSC Keluar dari IHSG, Sudah Cukup Perbaiki Pasar?</p></div>
</body></html>
"""

DETIK_PAGE1 = """
<html><head><meta property="og:title" content="IHSG Anjlok, Asing Net Sell"></head>
<body>
<div class="detail__body-text" id="detikdetailtext">
<p>Jakarta, CNN — Indeks Harga Saham Gabungan melemah pada sesi pertama perdagangan hari ini karena tekanan jual investor asing yang masih dominan di pasar saham.</p>
<p>Nilai transaksi tercatat Rp 7,41 triliun dengan frekuensi 570 ribu kali. Sektor infrastruktur menjadi pemberat utama indeks.</p>
</div>
<div class="pagination">
  <a href="/bursa/d-1/ihsg-anjlok-asing-net-sell?page=2">2</a>
  <a href="/bursa/d-1/ihsg-anjlok-asing-net-sell?page=3">3</a>
</div>
</body></html>
"""

DETIK_PAGE2 = """
<html><body>
<div class="detail__body-text">
<p>Analis menilai peluang rebound masih terbuka selama IHSG bertahan di area support 5.118 sampai 5.182 pada sesi kedua nanti.</p>
<p>Rekomendasi saham yang dicermati meliputi BBCA, BBRI, dan BMRI dengan catatan sentimen The Fed masih menekan sentimen jangka pendek.</p>
</div>
</body></html>
"""

RELATED_ONLY = """
<html><head><meta property="og:title" content="IHSG Hari Ini"></head>
<body>
<div class="article-body">
  <p>IHSG Siang Ini Anjlok 1,65 Persen ke Level 5179</p>
  <p>Dibuka Melemah, IHSG Lanjut Terkoreksi ke 5247</p>
  <p>IHSG Kembali Tertekan, ini Ramalan Fitch</p>
  <p>Saham HSC Keluar dari IHSG, Sudah Cukup Perbaiki Pasar?</p>
</div>
</body></html>
"""


def test_emitennews_unclosed_p_not_related_titles():
    ex = ih._extract(EMITENNEWS, "Wall Street Perkasa, Aksi Jual Tekan IHSG")
    text = " ".join(ex["body"])
    assert not ex["locked"]
    assert "Wall Street" in text
    assert "CGS International" in text
    assert "Ramalan Fitch" not in text
    assert "Net Sell Asing Cuma" not in text
    ok, err = ih._ok_body(ex)
    assert ok and err is None


def test_kontan_paywall_is_locked_not_teaser():
    ex = ih._extract(KONTAN_PAYWALL, "Menakar Potensi Dampak Outflow Asing")
    assert ex["locked"] is True
    ok, err = ih._ok_body(ex)
    assert not ok and "paywall" in (err or "").lower()


def test_kompas_read_content_skips_baca_juga_and_donation():
    ex = ih._extract(KOMPAS, "IHSG Turun 1,48 Persen, Ada Potensi Pulih Sesi 2?")
    text = " ".join(ex["body"])
    assert "5.188,344" in text
    assert "BRI Danareksa" in text
    assert "Baca juga" not in text
    assert "Ekspedisi Kata" not in text
    assert "Sudah Cukup Perbaiki Pasar" not in text
    ok, _ = ih._ok_body(ex)
    assert ok


def test_related_titles_only_is_not_ok():
    ex = ih._extract(RELATED_ONLY, "IHSG Hari Ini")
    ok, err = ih._ok_body(ex)
    assert not ok
    assert "terkait" in (err or "").lower() or "javascript" in (err or "").lower()


def test_full_page_query_per_portal():
    assert "page=all" in ih._full_page("https://money.kompas.com/read/2026/10/28/x")
    assert "single=1" in ih._full_page("https://finance.detik.com/bursa/d-1/x")
    assert "page=all" in ih._full_page("https://www.cnbcindonesia.com/market/x")
    assert "readfull=1" in ih._full_page("https://market.bisnis.com/read/x")
    assert ih._full_page("https://emitennews.com/news/x").endswith("/news/x")


def test_page_urls_same_article_not_gallery():
    html = DETIK_PAGE1
    url = "https://finance.detik.com/bursa/d-1/ihsg-anjlok-asing-net-sell"
    pages = ih._page_urls(url, html)
    assert any("page=2" in p for p in pages)
    assert any("page=3" in p for p in pages)
    gal = ih._page_urls(
        "https://money.kompas.com/image/2026/10/28/x",
        '<a href="https://money.kompas.com/image/2026/10/28/x?page=2">2</a>',
    )
    assert gal == []
    allp = ih._page_urls(
        "https://money.kompas.com/read/x?page=all",
        '<a href="https://money.kompas.com/read/x?page=2">2</a>',
    )
    assert allp == []


def test_whitelist_ignores_port_and_www():
    assert ih._whitelist("market.bisnis.com")
    assert ih._whitelist("www.kontan.co.id:443")
    assert ih._whitelist("MONEY.KOMPAS.COM")
    assert not ih._whitelist("evil.com")
    assert not ih._whitelist("")


def test_ok_body_thresholds_match_config():
    long = "A" * (TH.ART_MIN_CHARS // 2) + " harga saham melemah pada sesi pertama perdagangan."
    ex = {"locked": False, "body": [long, long]}
    assert ih._ok_body(ex)[0] is True
    assert TH.ART_MIN_PARAS == 2
    assert TH.ART_MIN_CHARS == 400
    assert TH.ART_MAX_PAGES == 6
