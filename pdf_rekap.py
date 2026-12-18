"""Pembuat PDF rekap daftar hadir — umum untuk semua kegiatan.

Logo, judul kop, warna, label kolom, dan jenis peserta diambil dari data kegiatan.
"""
import io
from datetime import datetime

from PIL import Image as PILImage
from reportlab import rl_config
from reportlab.lib import colors
from reportlab.lib.enums import TA_CENTER
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import cm
from reportlab.lib.utils import ImageReader
from reportlab.platypus import CondPageBreak, Image, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

rl_config.useA85 = 0  # tanpa ASCII85 -> ukuran PDF lebih kecil


def esc(s):
    return (str(s or "").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;"))


def campur_putih(hex_warna, porsi_putih):
    """Warna muda: campur warna tema dengan putih."""
    h = hex_warna.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    f = porsi_putih
    return colors.Color((r + (255 - r) * f) / 255, (g + (255 - g) * f) / 255, (b + (255 - b) * f) / 255)


def buat_pdf(keg, rows, logo_png, jenis_dicetak=None, logo2_png=None):
    """
    keg   : dict kegiatan (judul, judul_kop, penyelenggara, tanggal, tempat, warna, label_nama, jenis)
    rows  : daftar baris hadir (jenis, nama, induk, asal, telepon, ttd)
    logo_png : bytes PNG logo utama (kiri)
    logo2_png: bytes PNG logo kedua (kanan) atau None untuk satu logo
    jenis_dicetak : daftar nama jenis yang dicetak (None = semua)
    """
    semua_jenis = keg["jenis"]
    if jenis_dicetak is None:
        jenis_dicetak = [j["nama"] for j in semua_jenis]
    label_asal = {j["nama"]: j.get("label_asal") or "Asal" for j in semua_jenis}
    label_induk = {j["nama"]: (j.get("label_induk") or "").strip() for j in semua_jenis}

    buf = io.BytesIO()
    W, H = A4
    margin = 1.5 * cm
    logo_h = 2.3 * cm
    lg = PILImage.open(io.BytesIO(logo_png)).convert("RGBA")
    lg.thumbnail((400, 400))
    logo_w = min(logo_h * lg.width / lg.height, 4.5 * cm)
    logo_img = ImageReader(lg)
    logo2_img, logo2_w = None, 0
    if logo2_png:
        lg2 = PILImage.open(io.BytesIO(logo2_png)).convert("RGBA")
        lg2.thumbnail((400, 400))
        logo2_w = min(logo_h * lg2.width / lg2.height, 4.5 * cm)
        logo2_img = ImageReader(lg2)
    # ruang kiri-kanan dibuat sama agar judul tetap di tengah halaman
    sisi = max(logo_w, logo2_w) + 0.4 * cm
    header_h = logo_h + 0.7 * cm

    warna = keg.get("warna") or "#5B2C8F"
    gaya_judul = ParagraphStyle("judul", fontName="Helvetica-Bold", fontSize=13.5, leading=17, alignment=TA_CENTER)
    gaya_sub = ParagraphStyle("sub", fontName="Helvetica", fontSize=10, leading=13, alignment=TA_CENTER)
    gaya_sel = ParagraphStyle("sel", fontName="Helvetica", fontSize=10, leading=12.5)
    gaya_sel_c = ParagraphStyle("selc", parent=gaya_sel, alignment=TA_CENTER)
    gaya_head = ParagraphStyle("head", fontName="Helvetica-Bold", fontSize=10.5, leading=13, alignment=TA_CENTER)
    gaya_info = ParagraphStyle("info", fontName="Helvetica", fontSize=10.5, leading=15)
    # Tanpa keepWithNext: itu mengikat judul dengan SELURUH tabel sehingga tabel panjang
    # terlempar utuh ke halaman berikutnya. Diganti CondPageBreak di bawah.
    gaya_bagian = ParagraphStyle("bagian", fontName="Helvetica-Bold", fontSize=11.5, leading=15,
                                 spaceBefore=4, spaceAfter=5)

    baris_kop = [b.strip() for b in (keg.get("judul_kop") or "").splitlines() if b.strip()]
    teks_kop = "<br/>".join(esc(b) for b in baris_kop) if baris_kop else esc(keg["judul"])
    penyelenggara = (keg.get("penyelenggara") or "").strip()
    dicetak = datetime.now().strftime("%d-%m-%Y %H:%M")

    def kop(canv, doc):
        canv.saveState()
        top = H - margin
        canv.drawImage(logo_img, margin, top - logo_h, width=logo_w, height=logo_h,
                       mask="auto", preserveAspectRatio=True, anchor="w")
        if logo2_img:
            canv.drawImage(logo2_img, W - margin - logo2_w, top - logo_h, width=logo2_w, height=logo_h,
                           mask="auto", preserveAspectRatio=True, anchor="e")
        lebar = W - 2 * margin - 2 * sisi
        p = Paragraph(teks_kop, gaya_judul)
        _, ph = p.wrap(lebar, logo_h * 2)
        tinggi = ph
        ps = None
        if penyelenggara:
            ps = Paragraph(esc(penyelenggara), gaya_sub)
            _, psh = ps.wrap(lebar, logo_h)
            tinggi += psh + 2
        y_atas = top - logo_h / 2 + tinggi / 2
        p.drawOn(canv, margin + sisi, y_atas - ph)
        if ps:
            ps.drawOn(canv, margin + sisi, y_atas - ph - 2 - psh)
        y = top - max(logo_h, tinggi) - 0.25 * cm
        canv.setStrokeColor(colors.black)
        canv.setLineWidth(1.6)
        canv.line(margin, y, W - margin, y)
        canv.setLineWidth(0.5)
        canv.line(margin, y - 0.1 * cm, W - margin, y - 0.1 * cm)
        canv.setFont("Helvetica", 8)
        canv.setFillColor(colors.HexColor("#555555"))
        canv.drawString(margin, margin - 0.5 * cm, f"Dicetak: {dicetak}")
        canv.drawRightString(W - margin, margin - 0.5 * cm, f"Halaman {doc.page}")
        canv.restoreState()

    # Ruang kop menyesuaikan tinggi judul (judul panjang / ada penyelenggara)
    _, ph = Paragraph(teks_kop, gaya_judul).wrap(W - 2 * margin - 2 * sisi, 50 * cm)
    if penyelenggara:
        ph += Paragraph(esc(penyelenggara), gaya_sub).wrap(W - 2 * margin - 2 * sisi, 10 * cm)[1] + 2
    header_h = max(logo_h, ph) + 0.7 * cm

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=margin, rightMargin=margin,
                            topMargin=margin + header_h, bottomMargin=margin,
                            title=keg["judul"], author=penyelenggara or "Sistem Absensi QR")

    kelompok = {j: [r for r in rows if r["jenis"] == j] for j in jenis_dicetak}
    total = sum(len(v) for v in kelompok.values())

    info = []
    if keg.get("tanggal"):
        info.append(["Hari/Tanggal", ":", keg["tanggal"]])
    if keg.get("tempat"):
        info.append(["Tempat", ":", keg["tempat"]])
    if len(jenis_dicetak) > 1:
        rincian = ", ".join(f"{j} {len(kelompok[j])}" for j in jenis_dicetak)
        info.append(["Jumlah Peserta", ":", f"{total} orang ({rincian})"])
    else:
        info.append(["Jumlah Peserta", ":", f"{total} orang"])
    t_info = Table([[Paragraph(a, gaya_info), b, Paragraph(esc(c), gaya_info)] for a, b, c in info],
                   colWidths=[3.2 * cm, 0.4 * cm, None], hAlign="LEFT")
    t_info.setStyle(TableStyle([
        ("FONT", (1, 0), (1, -1), "Helvetica", 10.5),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 0),
        ("TOPPADDING", (0, 0), (-1, -1), 0),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 1),
    ]))
    story = [t_info, Spacer(1, 0.3 * cm)]

    warna_head = campur_putih(warna, 0.82)

    def tabel(daftar, jenis):
        # Kolom Nomor Induk hanya muncul bila jenis ini menanyakannya (atau ada datanya)
        ada_induk = bool(label_induk.get(jenis)) or any(r["induk"] for r in daftar)
        if ada_induk:
            col = [1.0 * cm, 4.3 * cm, 3.3 * cm, 3.1 * cm, 3.0 * cm, 3.3 * cm]   # total 18 cm
            judul = ("No", esc(keg.get("label_nama") or "Nama"), esc(label_induk.get(jenis) or "Nomor Induk"),
                     esc(label_asal.get(jenis, "Asal")), "Nomor Telepon", "TTD")
        else:
            col = [1.1 * cm, 5.8 * cm, 3.9 * cm, 3.5 * cm, 3.7 * cm]               # total 18 cm
            judul = ("No", esc(keg.get("label_nama") or "Nama"), esc(label_asal.get(jenis, "Asal")),
                     "Nomor Telepon", "TTD")
        ttd_w, ttd_h = col[-1] - 0.3 * cm, 1.25 * cm
        data = [[Paragraph(h, gaya_head) for h in judul]]
        for i, r in enumerate(daftar, 1):
            with PILImage.open(io.BytesIO(r["ttd"])) as im:
                iw, ih = im.size
                jpg = io.BytesIO()  # JPEG disisipkan langsung oleh reportlab -> PDF kecil
                im.convert("L").save(jpg, "JPEG", quality=85)
            jpg.seek(0)
            s = min(ttd_w / iw, ttd_h / ih)
            baris = [Paragraph(str(i), gaya_sel_c), Paragraph(esc(r["nama"]), gaya_sel)]
            if ada_induk:
                # NUPTK (16 digit) / NIP (18 digit) dicetak lebih kecil agar tetap satu baris
                ukuran = 10 if len(r["induk"] or "") <= 13 else 8.6 if len(r["induk"]) <= 16 else 7.8
                gaya_induk = ParagraphStyle("induk", parent=gaya_sel_c, fontSize=ukuran, leading=ukuran + 2)
                baris.append(Paragraph(esc(r["induk"] or "–"), gaya_induk))
            # kolom asal (Prodi / Asal Sekolah / Instansi) rata tengah
            baris += [Paragraph(esc(r["asal"]), gaya_sel_c), Paragraph(esc(r["telepon"]), gaya_sel_c),
                      Image(jpg, width=iw * s, height=ih * s)]
            data.append(baris)
        if not daftar:
            data.append(["", Paragraph("<i>Belum ada peserta</i>", gaya_sel)] + [""] * (len(col) - 2))
        tbl = Table(data, colWidths=col, repeatRows=1,
                    rowHeights=[None] + [(1.6 if daftar else 0.9) * cm] * (len(data) - 1))
        tbl.setStyle(TableStyle([
            ("GRID", (0, 0), (-1, -1), 0.6, colors.black),
            ("BACKGROUND", (0, 0), (-1, 0), warna_head),
            ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
            ("ALIGN", (-1, 1), (-1, -1), "CENTER"),
            ("TOPPADDING", (0, 0), (-1, -1), 3),
            ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
        ]))
        return tbl

    huruf = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    for n, j in enumerate(jenis_dicetak):
        if len(jenis_dicetak) > 1:
            # Pindah halaman hanya bila sisa ruang tak cukup untuk judul + kepala tabel + 2 baris,
            # supaya judul bagian tidak tertinggal sendirian di bawah halaman.
            story.append(CondPageBreak(5.2 * cm))
            gaya = gaya_bagian if n == 0 else ParagraphStyle("b2", parent=gaya_bagian, spaceBefore=16)
            story.append(Paragraph(f"{huruf[n % 26]}. Peserta {esc(j)}", gaya))
        story.append(tabel(kelompok[j], j))

    doc.build(story, onFirstPage=kop, onLaterPages=kop)
    buf.seek(0)
    return buf
