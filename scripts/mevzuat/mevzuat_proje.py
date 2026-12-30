"""Mevzuat atıf denetçisinin Disiplin Defteri ayarları.

Bu klasördeki öteki dosyalar evrakmotoru deposundan AYNEN kopyadır, burada düzeltilmez
(`mevzuat_esitle.py` farkı gösterir). Projeye özgü her şey yalnız bu dosyadadır.
"""

import os

KOK = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
MEVZUAT = os.path.join(KOK, "docs", "mevzuat")

UZANTI = (".py", ".ts", ".tsx", ".html", ".md", ".json", ".txt", ".yml", ".sh", ".ps1")
UZANTI += (".iss", ".css", ".spec", ".tmpl")
TARA = ()  # bütün depo
# Denetçinin kendisi; git bulunmayan konteynerde klasör yürüyüşüne giren yerel veri ve derleme çıktısı.
ATLA = {"scripts/mevzuat/", "data", "dist", "media", "backups", "logs", "htmlcov"}

# Program tek yönetmeliğe dayanır; adı yazılmamış "md. 169/3" hep odur.
VARSAYILAN = [("", "ortaogretim-kurumlari-yonetmeligi.md")]
