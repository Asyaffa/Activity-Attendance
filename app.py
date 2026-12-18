"""
Sistem Absensi QR — multi-kegiatan
==================================
Satu aplikasi untuk banyak kegiatan. Setiap kegiatan punya judul, logo, warna tema,
jenis peserta, QR, dan daftar hadir sendiri — semuanya diatur dari panel admin.

Jalankan:  python app.py   (atau klik jalankan.bat)
  - Panel admin (hanya dari laptop host): http://localhost:5000/admin
  - Peserta memindai QR kegiatan:          http(s)://<alamat>/k/<kode-kegiatan>
  - Akses internet lewat Cloudflare Tunnel (atur di config.ini).
"""
import atexit
import base64
import configparser
import csv
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import socket
import sqlite3
import threading
import time
import webbrowser
from datetime import datetime
from functools import wraps

import qrcode
from flask import (Flask, Response, abort, g, jsonify, make_response, redirect, render_template, request,
                   send_file, url_for)
from PIL import Image as PILImage, ImageFilter, ImageOps

from pdf_rekap import buat_pdf
from tunnel import Tunnel

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_DIR = os.path.join(BASE_DIR, "data")
DB_PATH = os.path.join(DATA_DIR, "absensi.db")
LOGO_BAWAAN = os.path.join(BASE_DIR, "static", "logo_gunadarma.png")
PORT = int(os.environ.get("PORT", 5000))
WARNA_BAWAAN = "#5B2C8F"
INTERVAL_QR = (10, 15, 20, 30, 60)   # pilihan pergantian QR dinamis (detik)
BATAS_ISI_MENIT = 15                 # waktu mengisi form setelah QR dinamis dipindai
RAHASIA = b""                        # kunci HMAC per instalasi, diisi oleh init_db()

# Contoh kegiatan pertama (juga dipakai untuk memindahkan data versi lama)
KEGIATAN_CONTOH = {
    "judul": ("Daftar Hadir Pendampingan, Pembinaan, dan Pelatihan Inovasi Teknologi Tepat Guna "
              "Berbasis Robotika dan Otomasi"),
    "judul_kop": ("Daftar Hadir Pendampingan, Pembinaan, dan Pelatihan\n"
                  "Inovasi Teknologi Tepat Guna\nBerbasis Robotika dan Otomasi"),
    "kode": "pelatihan-ttg-robotika",
    "jenis": [
        {"nama": "Dosen", "ikon": "👨‍🏫", "label_asal": "Prodi", "contoh": "Contoh: Sistem Komputer",
         "saran": ["Sistem Komputer", "Teknik Informatika", "Sistem Informasi", "Teknik Elektro"],
         "label_induk": "NIDN / NUPTK", "induk_wajib": True, "induk_angka": True},
        {"nama": "Guru Pendamping", "ikon": "🧑‍🏫", "label_asal": "Asal Sekolah / Instansi",
         "contoh": "Contoh: SMK Negeri 1 Depok", "saran": [],
         "label_induk": "NUPTK / NIP", "induk_wajib": False, "induk_angka": True},
        {"nama": "Mahasiswa", "ikon": "🎓", "label_asal": "Prodi", "contoh": "Contoh: Sistem Komputer",
         "saran": ["Sistem Komputer", "Teknik Informatika", "Sistem Informasi", "Teknik Elektro"],
         "label_induk": "NPM", "induk_wajib": True, "induk_angka": True},
    ],
}

# ---------------------------------------------------------------- konfigurasi tunnel
CONFIG_PATH = os.path.join(BASE_DIR, "config.ini")
CONFIG_AWAL = """; Pengaturan akses internet (Cloudflare Tunnel)
[tunnel]
; mode = quick  -> otomatis, tanpa akun. Alamat acak https://xxxx.trycloudflare.com
;                  (berubah bila aplikasi dijalankan ulang / internet putus lama)
; mode = token  -> domain tetap via Cloudflare Zero Trust (isi token & public_url)
; mode = mati   -> tanpa internet, peserta harus satu Wi-Fi/hotspot dengan laptop
mode = quick

; Hanya untuk mode = token
token =
public_url =

; http2 paling andal di jaringan kampus/kantor; ganti ke quic atau auto bila perlu
protokol = http2

; Berapa kali cloudflared mencoba menyambung ulang saat internet putus sebelum
; tunnel dibuat ulang (alamat quick tunnel berganti). 50 = tahan putus +-20 menit.
retries = 50
"""


def baca_config():
    if not os.path.exists(CONFIG_PATH):
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            f.write(CONFIG_AWAL)
    cp = configparser.ConfigParser()
    cp.read(CONFIG_PATH, encoding="utf-8")
    t = cp["tunnel"] if cp.has_section("tunnel") else {}
    mode = os.environ.get("TUNNEL", t.get("mode", "quick"))
    try:
        retries = int(t.get("retries", "50") or 50)
    except ValueError:
        retries = 50
    return dict(mode=mode, token=t.get("token", ""), public_url=t.get("public_url", ""),
                protokol=t.get("protokol", "http2"), retries=retries)


tunnel = Tunnel(BASE_DIR, PORT, **baca_config())

app = Flask(__name__)
app.config["MAX_CONTENT_LENGTH"] = 15 * 1024 * 1024


# ---------------------------------------------------------------- database
def connect():
    con = sqlite3.connect(DB_PATH, timeout=15)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA busy_timeout=15000")
    return con


def get_db():
    if "db" not in g:
        g.db = connect()
    return g.db


@app.teardown_appcontext
def close_db(_exc):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def sekarang():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def init_db():
    os.makedirs(DATA_DIR, exist_ok=True)
    con = connect()
    con.execute("PRAGMA journal_mode=WAL")  # baca & tulis bersamaan saat banyak peserta
    con.executescript("""
        CREATE TABLE IF NOT EXISTS kegiatan (
            id            INTEGER PRIMARY KEY AUTOINCREMENT,
            kode          TEXT UNIQUE NOT NULL,
            judul         TEXT NOT NULL,
            judul_kop     TEXT NOT NULL DEFAULT '',
            penyelenggara TEXT NOT NULL DEFAULT '',
            tanggal       TEXT NOT NULL DEFAULT '',
            tempat        TEXT NOT NULL DEFAULT '',
            warna         TEXT NOT NULL DEFAULT '#5B2C8F',
            label_nama    TEXT NOT NULL DEFAULT 'Nama Lengkap & Gelar',
            jenis         TEXT NOT NULL,
            logo          BLOB,
            buka          INTEGER NOT NULL DEFAULT 1,
            dibuat        TEXT NOT NULL,
            diubah        TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS hadir (
            id       INTEGER PRIMARY KEY AUTOINCREMENT,
            nama     TEXT NOT NULL,
            prodi    TEXT NOT NULL,
            telepon  TEXT NOT NULL,
            ttd      BLOB NOT NULL,
            waktu    TEXT NOT NULL,
            jenis    TEXT NOT NULL DEFAULT 'Mahasiswa'
        );
        CREATE TABLE IF NOT EXISTS pengaturan (kunci TEXT PRIMARY KEY, nilai TEXT);
    """)
    kolom = [r[1] for r in con.execute("PRAGMA table_info(hadir)")]
    if "jenis" not in kolom:
        con.execute("ALTER TABLE hadir ADD COLUMN jenis TEXT NOT NULL DEFAULT 'Mahasiswa'")
    if "kegiatan_id" not in kolom:
        con.execute("ALTER TABLE hadir ADD COLUMN kegiatan_id INTEGER")
    if "nomor_induk" not in kolom:
        con.execute("ALTER TABLE hadir ADD COLUMN nomor_induk TEXT NOT NULL DEFAULT ''")
    kolom_keg = [r[1] for r in con.execute("PRAGMA table_info(kegiatan)")]
    if "logo2" not in kolom_keg:
        con.execute("ALTER TABLE kegiatan ADD COLUMN logo2 BLOB")  # logo kedua (kanan), opsional
    if "qr_dinamis" not in kolom_keg:
        con.execute("ALTER TABLE kegiatan ADD COLUMN qr_dinamis INTEGER NOT NULL DEFAULT 0")
        con.execute("ALTER TABLE kegiatan ADD COLUMN qr_interval INTEGER NOT NULL DEFAULT 15")
    con.execute("CREATE TABLE IF NOT EXISTS tiket_terpakai (nonce TEXT PRIMARY KEY, waktu TEXT NOT NULL)")
    global RAHASIA
    row = con.execute("SELECT nilai FROM pengaturan WHERE kunci='rahasia'").fetchone()
    if not row:
        con.execute("INSERT INTO pengaturan VALUES ('rahasia', ?)", (secrets.token_hex(32),))
        row = con.execute("SELECT nilai FROM pengaturan WHERE kunci='rahasia'").fetchone()
    RAHASIA = bytes.fromhex(row[0])
    con.execute("CREATE INDEX IF NOT EXISTS ix_hadir_keg ON hadir(kegiatan_id, id)")
    con.execute("CREATE INDEX IF NOT EXISTS ix_hadir_tel ON hadir(kegiatan_id, telepon)")

    # Instalasi baru / data versi lama -> buat kegiatan contoh dan pindahkan data lama ke sana
    if con.execute("SELECT COUNT(*) FROM kegiatan").fetchone()[0] == 0:
        lama = {r["kunci"]: r["nilai"] for r in con.execute("SELECT * FROM pengaturan")}
        k = KEGIATAN_CONTOH
        cur = con.execute(
            "INSERT INTO kegiatan (kode, judul, judul_kop, tanggal, tempat, jenis, buka, dibuat, diubah)"
            " VALUES (?,?,?,?,?,?,?,?,?)",
            (k["kode"], k["judul"], k["judul_kop"], lama.get("tanggal", ""), lama.get("tempat", ""),
             json.dumps(k["jenis"], ensure_ascii=False), 1 if lama.get("buka", "1") == "1" else 0,
             sekarang(), sekarang()))
        con.execute("UPDATE hadir SET kegiatan_id=? WHERE kegiatan_id IS NULL", (cur.lastrowid,))
    con.commit()
    con.close()


def baris_kegiatan(row):
    if row is None:
        return None
    d = dict(row)
    d["jenis"] = json.loads(d["jenis"])
    d["ada_logo"] = d.pop("logo", None) is not None
    d["ada_logo2"] = d.pop("logo2", None) is not None
    return d


def ambil_kegiatan(kid=None, kode=None):
    db = get_db()
    if kid is not None:
        row = db.execute("SELECT * FROM kegiatan WHERE id=?", (kid,)).fetchone()
    else:
        row = db.execute("SELECT * FROM kegiatan WHERE kode=?", (kode,)).fetchone()
    return baris_kegiatan(row)


def ambil_kegiatan_atau_404(kid=None, kode=None):
    k = ambil_kegiatan(kid, kode)
    if not k:
        abort(404, "Kegiatan tidak ditemukan.")
    return k


def logo_png(kid, pos=1):
    """pos=1: logo utama (kiri, bawaan Gunadarma bila kosong); pos=2: logo kedua (kanan) atau None."""
    kolom = "logo2" if pos == 2 else "logo"
    row = get_db().execute(f"SELECT {kolom} FROM kegiatan WHERE id=?", (kid,)).fetchone()
    if row and row[kolom]:
        return row[kolom]
    if pos == 2:
        return None
    with open(LOGO_BAWAAN, "rb") as f:
        return f.read()


# ---------------------------------------------------------------- utilitas
HEADER_PROXY = ("Cf-Connecting-Ip", "Cf-Ray", "Cdn-Loop", "X-Forwarded-For",
                "X-Forwarded-Host", "X-Real-Ip", "Forwarded")


def dari_host():
    """True hanya untuk permintaan yang benar-benar dibuat di laptop host.
    Permintaan lewat Cloudflare Tunnel juga datang dari 127.0.0.1 (proses cloudflared),
    sehingga dibedakan lewat header Cloudflare/proxy dan nama host."""
    if request.remote_addr not in ("127.0.0.1", "::1"):
        return False
    if any(h in request.headers for h in HEADER_PROXY):
        return False
    host = request.host or ""
    host = host[1:host.find("]")] if host.startswith("[") else host.split(":")[0]
    return host.lower() in ("localhost", "127.0.0.1", "::1")


def hanya_host(f):
    """Batasi akses ke laptop host saja (localhost)."""
    @wraps(f)
    def wrapper(*args, **kwargs):
        if not dari_host():
            abort(403, "Halaman ini hanya dapat dibuka dari laptop host.")
        return f(*args, **kwargs)
    return wrapper


def alamat_ip_lan():
    """Daftar alamat IPv4 laptop di jaringan lokal (yang utama di urutan pertama)."""
    ips = []
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("10.255.255.255", 1))  # tidak mengirim paket apa pun
        ips.append(s.getsockname()[0])
        s.close()
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip not in ips and not ip.startswith("127."):
                ips.append(ip)
    except OSError:
        pass
    return ips or ["127.0.0.1"]


def proses_ttd(data_url):
    """Olah TTD dari kanvas (PNG transparan, digambar dengan jari/stylus).
    Juga tetap menerima foto JPG: diputar sesuai EXIF, latar kertas diputihkan,
    lalu dipotong ke area tinta."""
    try:
        _, b64 = data_url.split(",", 1)
        img = PILImage.open(io.BytesIO(base64.b64decode(b64)))
        if img.format not in ("JPEG", "PNG", "WEBP"):
            return None
        img = ImageOps.exif_transpose(img)
    except Exception:
        return None

    # Latar transparan (PNG dari kanvas) -> potong ke goresan, lalu latar putih
    if img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        bbox = img.getchannel("A").getbbox()
        if not bbox:
            return None
        img = img.crop(bbox)
        pad = 12
        bg = PILImage.new("RGB", (img.width + 2 * pad, img.height + 2 * pad), "white")
        bg.paste(img, (pad, pad), mask=img.getchannel("A"))
        bg = bg.convert("L")
        bg.thumbnail((560, 220))
        out = io.BytesIO()
        bg.save(out, "PNG")
        return out.getvalue()

    # Foto JPG (kompatibilitas): putihkan latar kertas
    img = img.convert("L")
    img.thumbnail((1400, 1400))
    if img.width < 40 or img.height < 20:
        return None

    # Tingkat warna: latar (median) jadi putih, tinta paling gelap jadi hitam
    hist = img.histogram()
    total = sum(hist)

    def persentil(p):
        acc = 0
        for v, n in enumerate(hist):
            acc += n
            if acc >= total * p:
                return v
        return 255

    latar = persentil(0.5)
    gelap = persentil(0.001)
    if latar - gelap < 40:  # tidak ada kontras berarti -> anggap tidak ada TTD
        return None
    putih = max(gelap + 30, latar - 25)
    skala = 255.0 / (putih - gelap)
    img = img.point(lambda v: 0 if v <= gelap else 255 if v >= putih else int((v - gelap) * skala))

    # Potong ke area tinta (abaikan bintik kecil di tepi foto)
    tinta = img.point(lambda v: 255 if v < 140 else 0).filter(ImageFilter.MinFilter(3)).filter(ImageFilter.MaxFilter(5))
    bbox = tinta.getbbox()
    if bbox:
        pad = int(max(img.size) * 0.02) + 6
        x0, y0, x1, y1 = bbox
        img = img.crop((max(0, x0 - pad), max(0, y0 - pad),
                        min(img.width, x1 + pad), min(img.height, y1 + pad)))
    img.thumbnail((560, 220))
    out = io.BytesIO()
    img.save(out, "PNG")
    return out.getvalue()


def bersihkan_telepon(t):
    return "".join(ch for ch in t if ch.isdigit() or ch == "+")


def cek_nomor_induk(cfg, nilai):
    """Validasi nomor induk sesuai pengaturan jenis peserta. Kembalikan (nilai_bersih, pesan_galat)."""
    label = (cfg.get("label_induk") or "").strip()
    if not label:
        return "", None
    nilai = re.sub(r"[\s.\-]", "", str(nilai or ""))[:30]   # spasi/titik/strip diabaikan
    if not nilai:
        return ("", f"{label} wajib diisi.") if cfg.get("induk_wajib") else ("", None)
    if cfg.get("induk_angka", True):
        if not nilai.isdigit() or not 5 <= len(nilai) <= 20:
            return "", f"{label} harus berupa angka (5–20 digit)."
    elif not re.fullmatch(r"[0-9A-Za-z/]{3,30}", nilai):
        return "", f"{label} tidak valid (3–30 huruf/angka)."
    return nilai, None


def bersih(teks, maks):
    return " ".join(str(teks or "").split())[:maks]


def buat_kode(judul):
    dasar = re.sub(r"[^a-z0-9]+", "-", judul.lower()).strip("-")
    dasar = re.sub(r"^(daftar-hadir|absensi|presensi)-", "", dasar)
    dasar = "-".join(dasar.split("-")[:5])[:40].strip("-") or "kegiatan"
    return f"{dasar}-{secrets.token_hex(2)}"


def warna_teks(hex_warna):
    """Warna teks (putih/gelap) yang terbaca di atas warna tema."""
    h = hex_warna.lstrip("#")
    r, g_, b = (int(h[i:i + 2], 16) / 255 for i in (0, 2, 4))
    lum = 0.2126 * r + 0.7152 * g_ + 0.0722 * b
    return "#1d1b22" if lum > 0.6 else "#ffffff"


def warna_muda(hex_warna, porsi=0.88):
    h = hex_warna.lstrip("#")
    r, g_, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return "#{:02x}{:02x}{:02x}".format(*(int(c + (255 - c) * porsi) for c in (r, g_, b)))


@app.context_processor
def bantuan_template():
    return {"warna_teks": warna_teks, "warna_muda": warna_muda}


_cache_logo = {}


def logo_ukuran(kid, diubah, sisi, pos=1):
    kunci = (kid, diubah, sisi, pos)
    if kunci not in _cache_logo:
        data = logo_png(kid, pos)
        if data is None:
            abort(404)
        im = PILImage.open(io.BytesIO(data)).convert("RGBA")
        im.thumbnail((sisi, sisi))
        out = io.BytesIO()
        im.save(out, "PNG")
        if len(_cache_logo) > 200:
            _cache_logo.clear()
        _cache_logo[kunci] = out.getvalue()
    return _cache_logo[kunci]


# ---------------------------------------------------------------- QR dinamis
# QR berisi /k/<kode>?t=<token>. Token berganti tiap `qr_interval` detik dan hanya diterima
# pada jendela waktu saat ini & satu jendela sebelumnya. Setelah dipindai, HP peserta
# mendapat "tiket" (cookie) untuk mengisi form dalam BATAS_ISI_MENIT; tiket hanya bisa
# dipakai sekali. Tautan yang difoto/diteruskan ke orang lain cepat kedaluwarsa.
def _hmac(teks, panjang):
    return hmac.new(RAHASIA, teks.encode(), hashlib.sha256).hexdigest()[:panjang]


def token_qr(k, jendela=None):
    interval = k.get("qr_interval") or 15
    if jendela is None:
        jendela = int(time.time() // interval)
    return _hmac(f"qr|{k['id']}|{interval}|{jendela}", 10)


def token_qr_valid(k, t):
    if not t:
        return False
    interval = k.get("qr_interval") or 15
    sekarang_j = int(time.time() // interval)
    return any(hmac.compare_digest(token_qr(k, j), t) for j in (sekarang_j, sekarang_j - 1))


def nama_cookie_tiket(k):
    return f"tiket_{k['id']}"


def buat_tiket(k):
    ts, nonce = int(time.time()), secrets.token_hex(8)
    sig = _hmac("tiket|%s|%s|%s" % (k["id"], ts, nonce), 24)
    return "%s.%s.%s" % (ts, nonce, sig)


def cek_tiket(k, nilai):
    """Kembalikan nonce bila tiket sah, belum kedaluwarsa, dan belum dipakai."""
    try:
        ts, nonce, sig = (nilai or "").split(".")
        ts = int(ts)
    except ValueError:
        return None
    if not hmac.compare_digest(sig, _hmac("tiket|%s|%s|%s" % (k["id"], ts, nonce), 24)):
        return None
    if time.time() - ts > BATAS_ISI_MENIT * 60:
        return None
    if get_db().execute("SELECT 1 FROM tiket_terpakai WHERE nonce=?", (nonce,)).fetchone():
        return None
    return nonce


# ---------------------------------------------------------------- halaman peserta
@app.route("/")
def beranda():
    rows = get_db().execute("SELECT * FROM kegiatan WHERE buka=1 ORDER BY id DESC").fetchall()
    daftar = [baris_kegiatan(r) for r in rows]
    if len(daftar) == 1:
        return redirect(url_for("form_peserta", kode=daftar[0]["kode"]))
    return render_template("pilih.html", daftar=daftar)


@app.route("/k/<kode>")
def form_peserta(kode):
    k = ambil_kegiatan_atau_404(kode=kode)
    if not (k["qr_dinamis"] and k["buka"]):
        return render_template("form.html", k=k, kedaluwarsa=False)
    # QR dinamis: butuh token QR yang masih berlaku, atau tiket yang sudah didapat sebelumnya
    if token_qr_valid(k, request.args.get("t", "")):
        resp = make_response(render_template("form.html", k=k, kedaluwarsa=False))
        resp.set_cookie(nama_cookie_tiket(k), buat_tiket(k), max_age=BATAS_ISI_MENIT * 60,
                        path="/", httponly=True, samesite="Lax")
    elif cek_tiket(k, request.cookies.get(nama_cookie_tiket(k))):
        resp = make_response(render_template("form.html", k=k, kedaluwarsa=False))
    else:
        resp = make_response(render_template("form.html", k=k, kedaluwarsa=True), 403)
    resp.headers["Cache-Control"] = "no-store"
    return resp


@app.route("/logo/<kode>.png")
def logo_publik(kode):
    k = ambil_kegiatan_atau_404(kode=kode)
    sisi = 800 if request.args.get("ukuran") == "besar" else 256
    pos = 2 if request.args.get("pos") == "2" else 1
    resp = send_file(io.BytesIO(logo_ukuran(k["id"], k["diubah"], sisi, pos)), mimetype="image/png")
    resp.headers["Cache-Control"] = "public, max-age=300"
    return resp


@app.route("/api/k/<kode>/hadir", methods=["POST"])
def simpan_hadir(kode):
    k = ambil_kegiatan_atau_404(kode=kode)
    db = get_db()
    if not k["buka"]:
        return jsonify(ok=False, pesan="Absensi kegiatan ini sudah ditutup oleh panitia."), 403

    data = request.get_json(silent=True) or {}
    nama_jenis = [j["nama"] for j in k["jenis"]]
    jenis = str(data.get("jenis", "")).strip()
    if len(nama_jenis) == 1:
        jenis = nama_jenis[0]
    cocok = [n for n in nama_jenis if n.lower() == jenis.lower()]
    if not cocok:
        return jsonify(ok=False, pesan="Pilih jenis peserta: " + ", ".join(nama_jenis) + "."), 400
    jenis = cocok[0]
    cfg = next(j for j in k["jenis"] if j["nama"] == jenis)
    label_asal = cfg.get("label_asal") or "Asal"

    nama = bersih(data.get("nama"), 150)
    asal = bersih(data.get("asal", data.get("prodi")), 150)
    telepon = bersihkan_telepon(str(data.get("telepon", "")))[:20]
    if len(nama) < 2:
        return jsonify(ok=False, pesan=f"{k['label_nama']} wajib diisi."), 400
    if len(asal) < 2:
        return jsonify(ok=False, pesan=f"{label_asal} wajib diisi."), 400
    induk, galat_induk = cek_nomor_induk(cfg, data.get("induk", ""))
    if galat_induk:
        return jsonify(ok=False, pesan=galat_induk), 400
    digit = sum(ch.isdigit() for ch in telepon)
    if digit < 9 or digit > 15:
        return jsonify(ok=False, pesan="Nomor telepon tidak valid (9–15 digit)."), 400
    ttd = proses_ttd(str(data.get("ttd", "")))
    if ttd is None:
        return jsonify(ok=False, pesan="Tanda tangan wajib diisi."), 400
    if db.execute("SELECT 1 FROM hadir WHERE kegiatan_id=? AND telepon=?", (k["id"], telepon)).fetchone():
        return jsonify(ok=False, pesan="Nomor telepon ini sudah tercatat hadir di kegiatan ini."), 409
    if induk and db.execute("SELECT 1 FROM hadir WHERE kegiatan_id=? AND jenis=? AND nomor_induk=?",
                            (k["id"], jenis, induk)).fetchone():
        return jsonify(ok=False, pesan=f"{cfg['label_induk']} {induk} sudah tercatat hadir di kegiatan ini."), 409

    waktu = sekarang()
    nonce = None
    if k["qr_dinamis"]:
        nonce = cek_tiket(k, request.cookies.get(nama_cookie_tiket(k)))
        if not nonce:
            return jsonify(ok=False, kedaluwarsa=True,
                           pesan="Waktu pengisian habis atau QR tidak valid. Pindai ulang QR di layar."), 403
        try:  # tiket hanya bisa dipakai sekali (PRIMARY KEY mencegah pemakaian ganda bersamaan)
            db.execute("INSERT INTO tiket_terpakai (nonce, waktu) VALUES (?,?)", (nonce, waktu))
        except sqlite3.IntegrityError:
            return jsonify(ok=False, kedaluwarsa=True, pesan="QR ini sudah dipakai. Pindai ulang QR di layar."), 403
    cur = db.execute("INSERT INTO hadir (kegiatan_id, jenis, nama, nomor_induk, prodi, telepon, ttd, waktu)"
                     " VALUES (?,?,?,?,?,?,?,?)", (k["id"], jenis, nama, induk, asal, telepon, ttd, waktu))
    db.commit()
    urut = db.execute("SELECT COUNT(*) FROM hadir WHERE kegiatan_id=? AND jenis=? AND id<=?",
                      (k["id"], jenis, cur.lastrowid)).fetchone()[0]
    resp = jsonify(ok=True, nama=nama, jenis=jenis, urut=urut, waktu=waktu,
                   tampil_jenis=len(nama_jenis) > 1, dinamis=bool(k["qr_dinamis"]))
    if nonce:
        resp.delete_cookie(nama_cookie_tiket(k), path="/")
    return resp


# ---------------------------------------------------------------- admin: daftar & pengaturan kegiatan
@app.route("/admin")
@hanya_host
def admin_beranda():
    return render_template("dashboard.html")


@app.route("/admin/api/kegiatan")
@hanya_host
def admin_daftar_kegiatan():
    db = get_db()
    rows = db.execute("""
        SELECT k.*, (SELECT COUNT(*) FROM hadir h WHERE h.kegiatan_id=k.id) AS jumlah
        FROM kegiatan k ORDER BY k.id DESC""").fetchall()
    out = []
    for r in rows:
        d = baris_kegiatan(r)
        out.append({key: d[key] for key in ("id", "kode", "judul", "tanggal", "tempat", "warna",
                                            "buka", "jumlah", "diubah", "dibuat")}
                   | {"jenis": [j["nama"] for j in d["jenis"]]})
    return jsonify(kegiatan=out, tunnel=tunnel.info())


@app.route("/admin/baru")
@hanya_host
def admin_kegiatan_baru():
    salin = request.args.get("salin", type=int)
    k = ambil_kegiatan(salin) if salin else None
    if k:
        # judul_kop dikosongkan agar tidak terbawa judul kegiatan lama
        k = dict(k, id=None, judul=k["judul"] + " (salinan)", judul_kop="", kode="", buka=1)
    return render_template("atur.html", k=k, salin_dari=salin if k else None)


@app.route("/admin/k/<int:kid>/atur")
@hanya_host
def admin_atur(kid):
    k = ambil_kegiatan_atau_404(kid)
    jumlah = get_db().execute("SELECT jenis, COUNT(*) n FROM hadir WHERE kegiatan_id=? GROUP BY jenis",
                              (kid,)).fetchall()
    return render_template("atur.html", k=k, salin_dari=None,
                           jumlah_per_jenis={r["jenis"]: r["n"] for r in jumlah})


def olah_logo(berkas):
    try:
        im = PILImage.open(berkas.stream)
        im = ImageOps.exif_transpose(im).convert("RGBA")
    except Exception:
        return None
    bbox = im.getchannel("A").getbbox()  # buang tepi transparan
    if bbox:
        im = im.crop(bbox)
    im.thumbnail((1000, 1000))
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def validasi_kegiatan(d):
    judul = bersih(d.get("judul"), 300)
    if len(judul) < 3:
        return None, "Judul kegiatan wajib diisi."
    warna = str(d.get("warna") or WARNA_BAWAAN).strip()
    if not re.fullmatch(r"#[0-9a-fA-F]{6}", warna):
        warna = WARNA_BAWAAN
    jenis = []
    for j in d.get("jenis") or []:
        nama = bersih(j.get("nama"), 60)
        if not nama:
            continue
        if nama.lower() in (x["nama"].lower() for x in jenis):
            return None, f"Jenis peserta \"{nama}\" tercantum dua kali."
        saran = j.get("saran") or []
        if isinstance(saran, str):
            saran = saran.split(",")
        jenis.append({"nama": nama, "lama": bersih(j.get("lama"), 60),
                      "ikon": bersih(j.get("ikon"), 8),
                      "label_asal": bersih(j.get("label_asal"), 60) or "Asal / Instansi",
                      "contoh": bersih(j.get("contoh"), 100),
                      "label_induk": bersih(j.get("label_induk"), 40),
                      "induk_wajib": bool(j.get("induk_wajib")),
                      "induk_angka": j.get("induk_angka", True) is not False,
                      "saran": [bersih(s, 80) for s in saran if bersih(s, 80)][:40]})
    if not jenis:
        return None, "Minimal harus ada satu jenis peserta."
    judul_kop = "\n".join(bersih(b, 120) for b in str(d.get("judul_kop") or "").splitlines() if b.strip())
    return {
        "judul": judul, "judul_kop": judul_kop[:500],
        "penyelenggara": bersih(d.get("penyelenggara"), 200),
        "tanggal": bersih(d.get("tanggal"), 120), "tempat": bersih(d.get("tempat"), 200),
        "warna": warna, "label_nama": bersih(d.get("label_nama"), 60) or "Nama Lengkap",
        "qr_dinamis": 1 if d.get("qr_dinamis") else 0,
        "qr_interval": int(d.get("qr_interval") or 15) if str(d.get("qr_interval") or 15).isdigit()
                       and int(d.get("qr_interval") or 15) in INTERVAL_QR else 15,
        "jenis": jenis,
    }, None


@app.route("/admin/api/kegiatan/simpan", methods=["POST"])
@hanya_host
def admin_simpan_kegiatan():
    db = get_db()
    try:
        d = json.loads(request.form.get("data", "{}"))
    except ValueError:
        return jsonify(ok=False, pesan="Data tidak valid."), 400
    v, galat = validasi_kegiatan(d)
    if galat:
        return jsonify(ok=False, pesan=galat), 400

    logo = None
    if "logo" in request.files and request.files["logo"].filename:
        logo = olah_logo(request.files["logo"])
        if logo is None:
            return jsonify(ok=False, pesan="File logo bukan gambar yang dapat dibaca (gunakan PNG/JPG)."), 400
    logo2 = None
    if "logo2" in request.files and request.files["logo2"].filename:
        logo2 = olah_logo(request.files["logo2"])
        if logo2 is None:
            return jsonify(ok=False, pesan="File logo kedua bukan gambar yang dapat dibaca (gunakan PNG/JPG)."), 400

    kid = d.get("id")
    jenis_simpan = [{k2: j[k2] for k2 in ("nama", "ikon", "label_asal", "contoh", "saran",
                                          "label_induk", "induk_wajib", "induk_angka")} for j in v["jenis"]]
    if kid:  # ubah kegiatan
        k = ambil_kegiatan_atau_404(int(kid))
        lama = {j["nama"] for j in k["jenis"]}
        dipakai = {r["jenis"]: r["n"] for r in db.execute(
            "SELECT jenis, COUNT(*) n FROM hadir WHERE kegiatan_id=? GROUP BY jenis", (k["id"],))}
        ganti = {j["lama"]: j["nama"] for j in v["jenis"] if j["lama"] in lama and j["lama"] != j["nama"]}
        tetap = {j["lama"] or j["nama"] for j in v["jenis"]}
        for nama_lama, n in dipakai.items():
            if nama_lama not in tetap and nama_lama not in ganti:
                return jsonify(ok=False, pesan=f"Jenis \"{nama_lama}\" tidak bisa dihapus karena sudah "
                                               f"ada {n} peserta. Hapus/pindahkan pesertanya dulu."), 400
        for a, b in ganti.items():
            db.execute("UPDATE hadir SET jenis=? WHERE kegiatan_id=? AND jenis=?", (b, k["id"], a))
        db.execute("""UPDATE kegiatan SET judul=?, judul_kop=?, penyelenggara=?, tanggal=?, tempat=?,
                      warna=?, label_nama=?, jenis=?, qr_dinamis=?, qr_interval=?, diubah=? WHERE id=?""",
                   (v["judul"], v["judul_kop"], v["penyelenggara"], v["tanggal"], v["tempat"], v["warna"],
                    v["label_nama"], json.dumps(jenis_simpan, ensure_ascii=False), v["qr_dinamis"],
                    v["qr_interval"], sekarang(), k["id"]))
        kid = k["id"]
    else:  # kegiatan baru
        kode = buat_kode(v["judul"])
        cur = db.execute("""INSERT INTO kegiatan (kode, judul, judul_kop, penyelenggara, tanggal, tempat, warna,
                            label_nama, jenis, qr_dinamis, qr_interval, buka, dibuat, diubah)
                            VALUES (?,?,?,?,?,?,?,?,?,?,?,1,?,?)""",
                         (kode, v["judul"], v["judul_kop"], v["penyelenggara"], v["tanggal"], v["tempat"],
                          v["warna"], v["label_nama"], json.dumps(jenis_simpan, ensure_ascii=False),
                          v["qr_dinamis"], v["qr_interval"], sekarang(), sekarang()))
        kid = cur.lastrowid
        salin = d.get("salin_logo_dari")
        if salin:
            db.execute("UPDATE kegiatan SET logo=(SELECT logo FROM kegiatan WHERE id=?),"
                       " logo2=(SELECT logo2 FROM kegiatan WHERE id=?) WHERE id=?", (int(salin), int(salin), kid))
    if logo:
        db.execute("UPDATE kegiatan SET logo=? WHERE id=?", (logo, kid))
    elif d.get("logo_bawaan"):
        db.execute("UPDATE kegiatan SET logo=NULL WHERE id=?", (kid,))
    if logo2:
        db.execute("UPDATE kegiatan SET logo2=? WHERE id=?", (logo2, kid))
    elif d.get("hapus_logo2"):  # kembali ke satu logo
        db.execute("UPDATE kegiatan SET logo2=NULL WHERE id=?", (kid,))
    db.commit()
    for kunci in [c for c in _cache_logo if c[0] == kid]:  # buang cache logo lama kegiatan ini
        _cache_logo.pop(kunci, None)
    return jsonify(ok=True, id=kid)


@app.route("/admin/api/kegiatan/<int:kid>/hapus", methods=["POST"])
@hanya_host
def admin_hapus_kegiatan(kid):
    db = get_db()
    ambil_kegiatan_atau_404(kid)
    db.execute("DELETE FROM hadir WHERE kegiatan_id=?", (kid,))
    db.execute("DELETE FROM kegiatan WHERE id=?", (kid,))
    db.commit()
    return jsonify(ok=True)


@app.route("/admin/logo/<int:kid>.png")
@hanya_host
def admin_logo(kid):
    k = ambil_kegiatan_atau_404(kid)
    pos = 2 if request.args.get("pos") == "2" else 1
    return send_file(io.BytesIO(logo_ukuran(kid, k["diubah"], 256, pos)), mimetype="image/png")


# ---------------------------------------------------------------- admin: kelola satu kegiatan
@app.route("/admin/k/<int:kid>")
@hanya_host
def admin_kelola(kid):
    k = ambil_kegiatan_atau_404(kid)
    ada_induk = any((j.get("label_induk") or "").strip() for j in k["jenis"]) or bool(get_db().execute(
        "SELECT 1 FROM hadir WHERE kegiatan_id=? AND nomor_induk<>'' LIMIT 1", (kid,)).fetchone())
    return render_template("kelola.html", k=k, port=PORT, ada_induk=ada_induk)


@app.route("/admin/api/k/<int:kid>/data")
@hanya_host
def admin_data(kid):
    db = get_db()
    k = ambil_kegiatan_atau_404(kid)
    n, maks = db.execute("SELECT COUNT(*), COALESCE(MAX(id),0) FROM hadir WHERE kegiatan_id=?", (kid,)).fetchone()
    versi = f"{n}-{maks}-{k['diubah']}-{k['buka']}-{k['qr_dinamis']}-{k['qr_interval']}"
    if request.args.get("versi") == versi:  # tidak ada perubahan -> hemat
        return jsonify(sama=True)
    rows = db.execute("SELECT id, jenis, nama, nomor_induk AS induk, prodi AS asal, telepon, waktu FROM hadir"
                      " WHERE kegiatan_id=? ORDER BY id", (kid,)).fetchall()
    return jsonify(versi=versi, peserta=[dict(r) for r in rows],
                   kegiatan={"buka": k["buka"], "jenis": [j["nama"] for j in k["jenis"]],
                             "qr_dinamis": k["qr_dinamis"], "qr_interval": k["qr_interval"]})


@app.route("/admin/api/k/<int:kid>/token")
@hanya_host
def admin_token(kid):
    """Token QR saat ini + sisa detik sampai berganti (dipakai panel & layar proyektor)."""
    k = ambil_kegiatan_atau_404(kid)
    if not k["qr_dinamis"]:
        return jsonify(dinamis=False)
    interval = k["qr_interval"]
    sisa = interval - (time.time() % interval)
    return jsonify(dinamis=True, interval=interval, token=token_qr(k), sisa=round(sisa, 2))


@app.route("/admin/api/k/<int:kid>/qr-dinamis", methods=["POST"])
@hanya_host
def admin_qr_dinamis(kid):
    db = get_db()
    ambil_kegiatan_atau_404(kid)
    d = request.get_json(silent=True) or {}
    interval = int(d.get("interval", 15)) if str(d.get("interval", 15)).isdigit() else 15
    if interval not in INTERVAL_QR:
        interval = 15
    db.execute("UPDATE kegiatan SET qr_dinamis=?, qr_interval=? WHERE id=?",
               (1 if d.get("dinamis") else 0, interval, kid))
    db.commit()
    return jsonify(ok=True)


@app.route("/admin/api/k/<int:kid>/buka", methods=["POST"])
@hanya_host
def admin_buka(kid):
    db = get_db()
    ambil_kegiatan_atau_404(kid)
    buka = 1 if (request.get_json(silent=True) or {}).get("buka") else 0
    db.execute("UPDATE kegiatan SET buka=? WHERE id=?", (buka, kid))
    db.commit()
    return jsonify(ok=True, buka=buka)


@app.route("/admin/ttd/<int:pid>.png")
@hanya_host
def admin_ttd(pid):
    row = get_db().execute("SELECT ttd FROM hadir WHERE id=?", (pid,)).fetchone()
    if not row:
        abort(404)
    return send_file(io.BytesIO(row["ttd"]), mimetype="image/png")


@app.route("/admin/api/hadir/<int:pid>/hapus", methods=["POST"])
@hanya_host
def admin_hapus_hadir(pid):
    db = get_db()
    db.execute("DELETE FROM hadir WHERE id=?", (pid,))
    db.commit()
    return jsonify(ok=True)


@app.route("/admin/api/k/<int:kid>/hapus-semua", methods=["POST"])
@hanya_host
def admin_hapus_semua(kid):
    db = get_db()
    db.execute("DELETE FROM hadir WHERE kegiatan_id=?", (kid,))
    db.commit()
    return jsonify(ok=True)


def jenis_dari_param(k):
    pilih = request.args.get("jenis", "semua")
    nama = [j["nama"] for j in k["jenis"]]
    if pilih.isdigit() and int(pilih) < len(nama):
        return [nama[int(pilih)]]
    return nama


@app.route("/admin/k/<int:kid>/export.pdf")
@hanya_host
def admin_export_pdf(kid):
    db = get_db()
    k = ambil_kegiatan_atau_404(kid)
    rows = db.execute("SELECT jenis, nama, nomor_induk AS induk, prodi AS asal, telepon, ttd FROM hadir"
                      " WHERE kegiatan_id=? ORDER BY id", (kid,)).fetchall()
    jenis = jenis_dari_param(k)
    pdf = buat_pdf(k, rows, logo_png(kid), jenis, logo2_png=logo_png(kid, 2))
    akhiran = "_" + re.sub(r"\W+", "_", jenis[0]) if len(jenis) == 1 and len(k["jenis"]) > 1 else ""
    nama_file = f"Daftar_Hadir_{k['kode']}{akhiran}_{datetime.now():%Y%m%d_%H%M}.pdf"
    return send_file(pdf, mimetype="application/pdf", download_name=nama_file,
                     as_attachment=request.args.get("unduh") == "1")


@app.route("/admin/k/<int:kid>/export.csv")
@hanya_host
def admin_export_csv(kid):
    db = get_db()
    k = ambil_kegiatan_atau_404(kid)
    jenis = jenis_dari_param(k)
    label = {j["nama"]: j["label_asal"] for j in k["jenis"]}
    out = io.StringIO()
    w = csv.writer(out, delimiter=";")  # titik koma: langsung rapi saat dibuka Excel (lokal Indonesia)
    w.writerow(["No", "Jenis", k["label_nama"], "Nomor Induk", "Jenis Nomor Induk", "Prodi / Asal",
                "Nomor Telepon", "Waktu Hadir"])
    label_induk = {x["nama"]: x.get("label_induk", "") for x in k["jenis"]}
    no = 0
    for j in jenis:
        for r in db.execute("SELECT nama, nomor_induk, prodi, telepon, waktu FROM hadir WHERE kegiatan_id=? AND jenis=?"
                            " ORDER BY id", (kid, j)):
            no += 1
            # ="..." agar angka 0 di depan & nomor panjang (NUPTK/NIP) tidak rusak saat dibuka di Excel
            induk = f'="{r["nomor_induk"]}"' if r["nomor_induk"] else ""
            w.writerow([no, j, r["nama"], induk, label_induk.get(j, "") if r["nomor_induk"] else "",
                        r["prodi"], f'="{r["telepon"]}"', r["waktu"]])
    nama_file = f"Daftar_Hadir_{k['kode']}_{datetime.now():%Y%m%d_%H%M}.csv"
    return Response("\ufeff" + out.getvalue(), mimetype="text/csv",
                    headers={"Content-Disposition": f"attachment; filename={nama_file}"})


# ---------------------------------------------------------------- QR & alamat
def dasar_alamat():
    """Alamat dasar yang bisa dipakai QR: internet (tunnel) + IP jaringan lokal."""
    pilihan = []
    t = tunnel.info()
    if t["mode"] != "mati":
        pilihan.append({"id": "internet", "label": "Internet (Cloudflare Tunnel)",
                        "dasar": t["url"], "siap": t["status"] == "online" and bool(t["url"])})
    for ip in alamat_ip_lan():
        pilihan.append({"id": ip, "label": f"Jaringan lokal {ip}", "dasar": f"http://{ip}:{PORT}", "siap": True})
    return pilihan


@app.route("/admin/api/alamat")
@hanya_host
def admin_alamat():
    return jsonify(tunnel=tunnel.info(), pilihan=dasar_alamat())


@app.route("/admin/k/<int:kid>/qr")
@hanya_host
def admin_layar_qr(kid):
    return render_template("qr.html", k=ambil_kegiatan_atau_404(kid), pilih=request.args.get("pilih", "auto"))


@app.route("/admin/qr.png")
@hanya_host
def admin_qr_png():
    url = request.args.get("u", "")
    m = re.fullmatch(r"(https?://[^/]+)/k/([a-z0-9-]+)(\?t=[0-9a-f]{10})?", url)
    if not m or m.group(1) not in [p["dasar"] for p in dasar_alamat() if p["dasar"]] \
            or not ambil_kegiatan(kode=m.group(2)):
        abort(400)
    img = qrcode.make(url, box_size=12, border=2)
    buf = io.BytesIO()
    img.save(buf, "PNG")
    buf.seek(0)
    resp = send_file(buf, mimetype="image/png")
    resp.headers["Cache-Control"] = "no-store"
    return resp


# ---------------------------------------------------------------- main
if __name__ == "__main__":
    init_db()
    print("=" * 66)
    print(" SISTEM ABSENSI QR - multi-kegiatan")
    print("=" * 66)
    print(f" Panel admin (laptop ini) : http://localhost:{PORT}/admin")
    for ip in alamat_ip_lan():
        print(f" Jaringan lokal           : http://{ip}:{PORT}/")
    if tunnel.mode == "mati":
        print(" Akses internet           : MATI (ubah mode di config.ini)")
    else:
        print(f" Akses internet           : Cloudflare Tunnel mode '{tunnel.mode}' (lihat panel admin)")
    print(" Tutup jendela ini / Ctrl+C untuk menghentikan server.")
    print("=" * 66)
    tunnel.mulai()
    atexit.register(tunnel.berhenti)
    if os.environ.get("NO_BROWSER") != "1":
        threading.Timer(1.5, lambda: webbrowser.open(f"http://localhost:{PORT}/admin")).start()
    try:
        from waitress import serve
        serve(app, host="0.0.0.0", port=PORT, threads=24)
    except ImportError:
        app.run(host="0.0.0.0", port=PORT, threaded=True)
    finally:
        tunnel.berhenti()
