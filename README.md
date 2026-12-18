# Sistem Absensi QR — Multi-Kegiatan

Satu aplikasi untuk **banyak kegiatan**. Setiap kegiatan punya **judul, satu atau dua logo, warna tema,
jenis peserta, QR, dan daftar hadir sendiri**, semuanya diatur dari panel admin tanpa
mengubah kode.

Peserta memindai QR → memilih jenis peserta (bila lebih dari satu) → mengisi nama, asal
(prodi/sekolah/instansi), nomor telepon, dan **tanda tangan langsung di layar** (jari/stylus).
Laptop panitia (host) memantau secara langsung dan mengekspor **PDF** berkop logo kegiatan
atau **CSV** untuk Excel.

Kegiatan contoh *"Pendampingan, Pembinaan, dan Pelatihan Inovasi TTG Berbasis Robotika dan
Otomasi"* sudah tersedia. Data dari versi sebelumnya otomatis dipindahkan ke kegiatan itu.

## Persiapan (sekali saja)
1. Pasang **Python 3.9+** dari https://www.python.org/downloads/
   (Windows: centang **"Add Python to PATH"**).
2. Saat pertama kali dijalankan, laptop perlu internet untuk mengunduh pustaka & cloudflared.

## Alur pakai
1. Klik dua kali **`jalankan.bat`** (Windows) atau `./jalankan.sh` (Linux/macOS).
   Browser membuka **http://localhost:5000/admin** → **Daftar Kegiatan**.
2. **Kegiatan baru:** klik **+ Kegiatan Baru**, atau **Duplikat** dari kegiatan serupa
   (logo, warna, dan jenis peserta ikut tersalin). Atur:
   - Judul kegiatan, pemenggalan judul di kop PDF (opsional), penyelenggara/subjudul,
     hari/tanggal, tempat.
   - **Logo** (PNG/JPG, latar transparan paling bagus) atau logo bawaan Gunadarma.
   - **Jumlah logo:** *1 logo* (kiri) atau *2 logo* (kiri & kanan). Logo kedua bisa berupa logo
     mitra, sekolah, sponsor, atau pemda, dan tampil di kanan kop PDF, halaman peserta, serta layar QR.
     Judul kop tetap di tengah halaman. Pilih kembali *1 logo* untuk menghapus logo kedua.
   - **Warna tema**: dipakai di halaman peserta, panel, dan judul kolom tabel PDF.
   - **Label kolom nama**, misalnya "Nama Lengkap & Gelar" atau "Nama Lengkap".
   - **Jenis peserta**: pakai template (Dosen · Guru Pendamping · Mahasiswa, Dosen · Mahasiswa,
     Guru · Siswa, Narasumber · Panitia · Peserta, Peserta umum) atau buat sendiri.
     Tiap jenis punya **label kolom asal** sendiri (Prodi, Asal Sekolah, Instansi, Jabatan, …),
     contoh isian, ikon, dan daftar saran pilihan.
     Hanya satu jenis? Pilihan jenis otomatis disembunyikan dari form.
   - **Nomor induk per jenis** (opsional): mis. Dosen *NIDN / NUPTK*, Mahasiswa *NPM*,
     Guru *NUPTK / NIP*, Siswa *NISN*. Atur labelnya, apakah **wajib**, dan apakah **hanya angka**
     (HP menampilkan keyboard angka). Kosongkan label bila jenis itu tidak perlu nomor induk.
     Nomor induk tampil di PDF (kolom sesudah nama, label sesuai jenisnya), panel, dan CSV.
     Spasi/titik/strip otomatis dibuang (mis. NIP "1987 0101 2010 01 1 001"), dan nomor induk
     yang sama tidak bisa absen dua kali di jenis yang sama.
   - Pratinjau halaman peserta di sisi kanan berubah langsung saat Anda mengisi.
3. Di **panel kegiatan**: tunggu indikator hijau **"Internet AKTIF"**, lalu klik
   **Tampilkan QR Layar Penuh** untuk proyektor atau **Salin tautan** untuk grup WhatsApp.
4. Selesai acara: **Tutup** absensi → **Unduh PDF** (semua jenis atau satu jenis saja) / **CSV**.

Beberapa kegiatan bisa dibuka bersamaan. Masing-masing punya QR sendiri
(`…/k/<kode-kegiatan>`), dan datanya tidak tercampur.

## QR dinamis (anti titip absen)
Bisa dinyalakan per kegiatan, langsung dari **panel kegiatan** (sakelar *QR dinamis* di kartu QR)
atau dari **Pengaturan → Keamanan QR**. Pilihan interval: 10, 15, 20, 30, atau 60 detik.

- QR di panel dan di layar proyektor **berganti otomatis** setiap interval, dengan bilah hitung mundur.
- QR yang **baru saja** berganti masih diterima selama satu interval berikutnya, jadi peserta
  yang sedang memindai saat pergantian tidak gagal.
- Setelah memindai, HP peserta mendapat **tiket isi form selama 15 menit** (cookie). Tiket ini
  **hanya berlaku sekali** dan hanya di HP itu. Jadi tautan yang difoto atau diteruskan lewat
  WhatsApp sudah kedaluwarsa saat dibuka orang lain.
- Peserta lain yang meminjam HP yang sama cukup **memindai ulang QR**.
- Saat QR dinamis aktif, tombol **Salin tautan** dinonaktifkan karena tautannya terus berganti.
  Matikan QR dinamis bila absensi memang perlu dibagikan lewat tautan.
- Token dibuat dengan HMAC dan kunci rahasia acak per instalasi (tersimpan di database).
  Endpoint token hanya bisa diakses dari laptop host.

## Panel admin
| Halaman | Isi |
|---|---|
| **Daftar Kegiatan** (`/admin`) | Semua kegiatan: logo, jumlah hadir, status buka/tutup, cari, Kelola / Pengaturan / Duplikat. |
| **Pengaturan** | Judul, logo, warna, label, jenis peserta, beserta pratinjau. Juga tempat menghapus kegiatan. |
| **Panel Kegiatan** | QR (statis/dinamis), status internet, buka/tutup absensi, tabel hadir (filter per jenis, cari, hapus entri), export PDF/CSV. |

Aturan yang menjaga data tetap konsisten:
- **Mengganti nama jenis** yang sudah punya peserta otomatis ikut memperbarui data mereka.
- **Jenis yang sudah punya peserta tidak bisa dihapus.** Hapus atau pindahkan pesertanya dulu.
- **Satu nomor telepon hanya bisa absen sekali per kegiatan.** Di kegiatan lain boleh.
  Begitu juga nomor induk (NPM/NIDN/…) di jenis peserta yang sama.
- Saat **duplikat**, pemenggalan kop PDF dikosongkan agar tidak terbawa judul lama, dan
  editor memberi peringatan bila isi kop tidak cocok dengan judul.

## Kapasitas
Diuji di laptop biasa: **300 peserta mengirim absen bersamaan** (30 sekaligus) selesai
dalam ±2 detik tanpa gagal, dan **PDF 300 peserta (25 halaman)** dibuat dalam <1 detik.
Database SQLite memakai mode WAL dan indeks per kegiatan. Panel admin hanya mengambil
data bila ada perubahan, jadi tetap ringan walau tabelnya panjang.

## Akses internet (Cloudflare Tunnel)
Diatur di **`config.ini`** (dibuat otomatis saat pertama dijalankan).

| Mode | Keterangan |
|---|---|
| `quick` (bawaan) | Tanpa akun & tanpa domain. Alamat acak `https://xxxx.trycloudflare.com`. **Berganti bila aplikasi dijalankan ulang** atau internet putus terlalu lama. Tampilkan QR dari layar admin, jangan dicetak jauh hari. |
| `token` | Domain tetap, mis. `https://absensi.domainanda.ac.id`, sehingga QR bisa dicetak permanen. Butuh akun Cloudflare dan domain yang dikelola di Cloudflare. |
| `mati` | Tanpa internet; peserta harus satu Wi-Fi/hotspot dengan laptop. |

`retries = 50` (bawaan) membuat cloudflared terus mencoba menyambung ulang selama
±20 menit internet putus **dengan alamat yang sama**. Lebih lama dari itu, tunnel dibuat
ulang dan alamat quick tunnel berganti (QR di layar admin ikut diperbarui otomatis).

cloudflared diunduh otomatis dari rilis resmi Cloudflare di GitHub ke folder `bin/`.
Bila unduhan diblokir: Windows `winget install --id Cloudflare.cloudflared`, atau unduh
`cloudflared-windows-amd64.exe` dari https://github.com/cloudflare/cloudflared/releases,
ganti namanya menjadi `cloudflared.exe`, lalu taruh di folder `bin/`.

### Domain tetap (mode `token`)
1. Buka https://one.dash.cloudflare.com → **Networks → Tunnels → Create a tunnel** → **Cloudflared**.
2. Beri nama, lalu salin **token** dari perintah instalasi yang ditampilkan (teks panjang setelah `--token`).
3. Tab **Public Hostname** → tambahkan mis. `absensi.domainanda.ac.id`, Service **HTTP** → `localhost:5000`.
4. Isi `config.ini`: `mode = token`, `token = …`, `public_url = https://absensi.domainanda.ac.id`.
5. Jalankan ulang aplikasi. QR setiap kegiatan menjadi `https://absensi.domainanda.ac.id/k/<kode>`.

### Keamanan saat online
- **Seluruh panel admin**, termasuk pengaturan kegiatan, export PDF/CSV, dan foto TTD,
  **hanya bisa dibuka dari laptop host**. Permintaan lewat tunnel dikenali dari header
  Cloudflare dan ditolak (403). Yang terbuka ke internet hanya form absensi dan logo kegiatan.
- Tautan bisa diteruskan ke orang yang tidak hadir. Klik **Tutup** setelah sesi absensi
  selesai dan hapus entri yang tidak sah.
- Laptop harus menyala & tersambung internet selama absensi. Semua data tersimpan di laptop.

## Data & cadangan
- Semua kegiatan tersimpan di satu file **`data/absensi.db`** (SQLite).
- Cadangkan dengan menyalin file tersebut (saat aplikasi ditutup).
- Menghapus kegiatan juga menghapus seluruh data hadirnya. Unduh PDF/CSV dulu.

## Kendala umum
| Masalah | Solusi |
|---|---|
| Indikator tunnel tidak kunjung hijau | Cek internet laptop; lihat `data/cloudflared.log`. Bila jaringan kantor memblokir, coba hotspot HP untuk laptop, atau ubah `protokol = quic` / `auto`. |
| Tautan trycloudflare sesekali tidak bisa dibuka | Quick tunnel tidak dijamin selalu tersedia. Untuk acara penting gunakan mode `token`. Cadangan: pilih alamat "Jaringan lokal" di dropdown QR. |
| HP tidak bisa membuka alamat jaringan lokal | Pastikan satu jaringan; izinkan Python di Firewall. Wi-Fi kampus sering memblokir antar-perangkat. Gunakan hotspot sendiri. |
| Port 5000 sudah dipakai | `set PORT=8080` lalu `python app.py` (Windows). |
| Logo tampak kecil / berbingkai putih | Gunakan PNG berlatar transparan; tepi kosong dipotong otomatis. |

## Git
- **`.gitignore`** mengecualikan `data/` (database berisi nama, nomor telepon, dan TTD peserta),
  `config.ini` (bisa berisi token Cloudflare), `bin/` (cloudflared), hasil export, cache Python,
  dan file sistem. Folder `data/` tetap ada lewat `data/.gitkeep`.
- **`.gitattributes`** menjaga akhir baris: `.bat` selalu CRLF (agar jalankan.bat bisa
  dijalankan di Windows), `.sh` dan kode selalu LF. Gambar, PDF, dan database ditandai biner.
- Setelah `git clone`, cukup jalankan `jalankan.bat` / `jalankan.sh`. `config.ini` dan database
  dibuat otomatis.

## Struktur
```
app.py                  server: kegiatan, form peserta, panel admin, QR, export
pdf_rekap.py            pembuat PDF (logo, judul, warna, jenis peserta dari data kegiatan)
tunnel.py               pengelola Cloudflare Tunnel (cloudflared)
config.ini              pengaturan tunnel (dibuat otomatis)
templates/dashboard.html  daftar kegiatan
templates/atur.html       pengaturan / kegiatan baru (dengan pratinjau)
templates/kelola.html     panel satu kegiatan
templates/form.html       form peserta (menyesuaikan kegiatan)
templates/qr.html         QR layar penuh untuk proyektor
templates/pilih.html      halaman utama bila beberapa kegiatan dibuka
static/                 logo bawaan Gunadarma & gaya panel admin
data/absensi.db         database semua kegiatan (otomatis dibuat)
bin/                    cloudflared (diunduh otomatis)
```
