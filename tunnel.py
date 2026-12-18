"""
Pengelola Cloudflare Tunnel (cloudflared) untuk membuka aplikasi absensi ke internet.

Mode (atur di config.ini):
  quick  : tanpa akun Cloudflare. Alamat acak https://xxxx.trycloudflare.com,
           berubah setiap kali aplikasi dijalankan ulang.
  token  : named tunnel dengan domain tetap (mis. https://absensi.domainanda.ac.id).
           Butuh token dari Cloudflare Zero Trust dashboard.
  mati   : tanpa tunnel, hanya jaringan lokal (Wi-Fi/hotspot yang sama).
"""
import os
import platform
import re
import shutil
import stat
import subprocess
import tarfile
import tempfile
import threading
import time
import urllib.request
from datetime import datetime

RILIS = "https://github.com/cloudflare/cloudflared/releases/latest/download/"
POLA_URL = re.compile(r"https://[a-z0-9-]+\.trycloudflare\.com")


class Tunnel:
    def __init__(self, base_dir, port, mode="quick", token="", public_url="", protokol="http2", retries=50):
        self.base_dir = base_dir
        self.port = port
        self.mode = (mode or "quick").strip().lower()
        self.token = (token or "").strip()
        self.public_url = (public_url or "").strip().rstrip("/")
        self.protokol = (protokol or "http2").strip().lower()
        self.retries = max(1, int(retries or 50))
        self.status = "mati" if self.mode == "mati" else "menyiapkan"
        self.url = ""
        self.pesan = ""
        self.proc = None
        self._berhenti = False
        self.log_path = os.path.join(base_dir, "data", "cloudflared.log")

    # ------------------------------------------------------------ status
    def info(self):
        return {"mode": self.mode, "status": self.status, "url": self.url, "pesan": self.pesan}

    def _set(self, status, pesan=""):
        self.status, self.pesan = status, pesan

    def _log(self, teks):
        try:
            os.makedirs(os.path.dirname(self.log_path), exist_ok=True)
            with open(self.log_path, "a", encoding="utf-8") as f:
                f.write(teks.rstrip() + "\n")
        except OSError:
            pass

    # ------------------------------------------------------------ biner cloudflared
    def _nama_exe(self):
        return "cloudflared.exe" if os.name == "nt" else "cloudflared"

    def cari_exe(self):
        lokal = os.path.join(self.base_dir, "bin", self._nama_exe())
        if os.path.isfile(lokal):
            return lokal
        return shutil.which("cloudflared")

    def _nama_aset(self):
        sistem = platform.system()
        mesin = platform.machine().lower()
        if mesin in ("x86_64", "amd64"):
            arch = "amd64"
        elif mesin in ("arm64", "aarch64"):
            arch = "arm64"
        elif mesin in ("i386", "i686", "x86"):
            arch = "386"
        else:
            arch = "arm"
        if sistem == "Windows":
            return f"cloudflared-windows-{arch}.exe"
        if sistem == "Darwin":
            return f"cloudflared-darwin-{'arm64' if arch == 'arm64' else 'amd64'}.tgz"
        return f"cloudflared-linux-{arch}"

    def unduh_exe(self):
        """Unduh cloudflared resmi dari rilis GitHub Cloudflare ke folder bin/."""
        aset = self._nama_aset()
        tujuan_dir = os.path.join(self.base_dir, "bin")
        os.makedirs(tujuan_dir, exist_ok=True)
        tujuan = os.path.join(tujuan_dir, self._nama_exe())
        self._set("mengunduh", f"Mengunduh cloudflared ({aset}) dari GitHub Cloudflare…")
        print(f" [tunnel] Mengunduh cloudflared: {RILIS}{aset}")
        fd, tmp = tempfile.mkstemp(dir=tujuan_dir)
        os.close(fd)
        try:
            urllib.request.urlretrieve(RILIS + aset, tmp)
            if aset.endswith(".tgz"):
                with tarfile.open(tmp) as tf:
                    anggota = next(m for m in tf.getmembers() if m.name.endswith("cloudflared"))
                    with tf.extractfile(anggota) as src, open(tujuan, "wb") as dst:
                        shutil.copyfileobj(src, dst)
                os.remove(tmp)
            else:
                os.replace(tmp, tujuan)
        finally:
            if os.path.exists(tmp):
                os.remove(tmp)
        if os.name != "nt":
            os.chmod(tujuan, os.stat(tujuan).st_mode | stat.S_IEXEC)
        return tujuan

    # ------------------------------------------------------------ menjalankan
    def mulai(self):
        if self.mode == "mati":
            return
        if self.mode == "token" and not self.token:
            self._set("galat", "Mode 'token' dipilih tetapi token belum diisi di config.ini.")
            return
        threading.Thread(target=self._loop, daemon=True).start()

    def _loop(self):
        percobaan = 0
        while not self._berhenti:
            try:
                exe = self.cari_exe() or self.unduh_exe()
            except Exception as e:  # gagal unduh
                self._set("galat", f"Gagal mengunduh cloudflared: {e}. Pasang manual (lihat README).")
                print(f" [tunnel] {self.pesan}")
                return
            self._jalankan_sekali(exe)
            if self._berhenti:
                return
            percobaan += 1
            tunggu = min(30, 5 * percobaan)
            self._set("menyambung-ulang", f"Tunnel terputus. Mencoba lagi dalam {tunggu} detik… {self.pesan}")
            time.sleep(tunggu)

    def _jalankan_sekali(self, exe):
        if self.mode == "token":
            args = [exe, "tunnel", "--no-autoupdate", "--protocol", self.protokol,
                    "--retries", str(self.retries), "run", "--token", self.token]
            self.url = self.public_url
        else:
            args = [exe, "tunnel", "--no-autoupdate", "--protocol", self.protokol,
                    "--retries", str(self.retries), "--url", f"http://127.0.0.1:{self.port}"]
            self.url = ""
        self._set("menghubungkan", "Menghubungkan ke Cloudflare…")
        self._log(f"===== {datetime.now():%Y-%m-%d %H:%M:%S} mulai: mode={self.mode}")
        # Tetap di konsol yang sama: bila jendela server ditutup, cloudflared ikut berhenti.
        flags = 0
        try:
            self.proc = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                         stdin=subprocess.DEVNULL, text=True, bufsize=1,
                                         encoding="utf-8", errors="replace", creationflags=flags)
        except OSError as e:
            self._set("galat", f"cloudflared tidak dapat dijalankan: {e}")
            return
        galat_terakhir = ""
        terdaftar = False
        for baris in self.proc.stdout:
            self._log(baris)
            if self.mode == "quick" and not self.url:
                m = POLA_URL.search(baris)
                if m and "api.trycloudflare.com" not in m.group(0):
                    self.url = m.group(0)
                    print(f" [tunnel] Alamat publik: {self.url}")
            if "Registered tunnel connection" in baris:
                terdaftar = True
            if terdaftar and self.status != "online":
                if self.url:
                    self._set("online", "Tersambung")
                elif self.mode == "token":
                    self._set("online", "Tunnel tersambung, tetapi public_url di config.ini belum diisi.")
            if " ERR " in baris or "failed" in baris.lower():
                galat_terakhir = baris.split(" ", 2)[-1].strip()[:200]
        self.proc.wait()
        self.pesan = galat_terakhir
        if self.mode == "quick":
            self.url = ""

    def berhenti(self):
        self._berhenti = True
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()
