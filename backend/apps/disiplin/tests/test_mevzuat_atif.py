"""Mevzuat atıf kilidi — depodaki her atıf ve kural sayısı korpus metnine karşı sınanır.

Korpus: `docs/mevzuat/`. Denetçi: `scripts/mevzuat/` (evrakmotoru'dan aynen kopya).
Atfın VAR OLDUĞUNU denetçi, hükmün kuralı DOĞRULADIĞINI aşağıdaki `KURALLAR` tablosu
sınar: her satırda koddaki değer, hükümden beklenen değer ve hükmün birebir alıntısı durur.
Yönetmelik değişip korpus yenilenince değişen hükmün alıntısı burada düşer.
"""

from __future__ import annotations

import importlib
import os
import re
import sys
from pathlib import Path
from typing import Any, NamedTuple

import pytest

from apps.disiplin import discipline_periods as dp
from apps.disiplin import documents
from apps.disiplin.models import ApprovalAuthority, PenaltyType
from apps.disiplin.selectors.decisions import PENALTY_SEVERITY
from apps.disiplin.services import purge

KOK = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(KOK / "scripts" / "mevzuat"))
MA: Any = importlib.import_module("mevzuat_atif")

OKY = "ortaogretim-kurumlari-yonetmeligi.md"
MUDUR = ApprovalAuthority.PRINCIPAL
ILCE = ApprovalAuthority.DISTRICT_BOARD
IL = ApprovalAuthority.PROVINCIAL_BOARD
UST = ApprovalAuthority.UPPER_BOARD
KINAMA = PenaltyType.REPRIMAND
UZAKLASTIRMA = PenaltyType.SHORT_TERM_SUSPENSION
OKUL_DEGISTIRME = PenaltyType.SCHOOL_CHANGE
ORGUN_DISI = PenaltyType.EXPULSION


def _belgeler() -> list[str]:
    """Taranacak dosyalar: git listesi; git yoksa (geliştirme konteyneri) klasör yürüyüşü."""
    try:
        yollar = list(MA._git_belgeleri(None))
    except FileNotFoundError:
        yollar = []
    if yollar:
        return yollar
    sonuc = []
    for klasor, alt, dosyalar in os.walk(KOK):
        alt[:] = [a for a in alt if a not in MA.ATLA and not a.endswith("_cache")]
        for ad in dosyalar:
            goreli = Path(klasor, ad).relative_to(KOK).as_posix()
            if MA._kapsamda(goreli):
                sonuc.append(str(KOK / goreli))
    return sonuc


def _sade(metin: str) -> str:
    return " ".join(metin.split())


# ------------------------------------------------------------------ 1. atıflar gerçekten var mı


@pytest.fixture(scope="module")
def denetim() -> list[dict[str, Any]]:
    return [MA.denetle(yol) for yol in _belgeler()]


def test_depoda_hatali_atif_yok(denetim: list[dict[str, Any]]) -> None:
    """Olmayan ya da mülga madde/fıkra/bent ve korpusta bulunmayan mevzuat (UYARI) kalmaz."""
    assert sum(r["sayi"] for r in denetim) > 2000  # tarama boş kümede "geçmesin"
    bulgu = [f"{r['yol']}: {MA.kisa(b)}" for r in denetim for b in r["bulgu"]]
    assert not bulgu, "\n".join(bulgu)


@pytest.mark.parametrize("atif", ["999", "169/9", "163/1-z", "200/Ç"])
def test_denetci_hatayi_gercekten_yakalar(tmp_path: Path, atif: str) -> None:
    dosya = tmp_path / "x.md"
    dosya.write_text(f"Ortaöğretim Kurumları Yönetmeliği md. {atif}", encoding="utf-8")
    assert [b for b in MA.denetle(str(dosya))["bulgu"] if b["duzey"] == "HATA"]


# Denetçi "157 nci maddesinin" biçimini tanır; resmî evrakımızdaki "157. maddesinin
# 7. fıkrasının (b) bendi" biçimini ve büyük harfli bendi ("200/1-Ç") tanımaz. İkisi de burada.
_NOKTALI = re.compile(
    r"(\d{1,3})\. madde\w*(?:\s+(\d{1,2})\. fıkra\w*(?:\s+\(([a-zçğıöşü])\) ben[dt]\w*)?)?"
)
_BUYUK_BENT = re.compile(r"\d{1,3}/(?:\d{1,2}-)?[A-ZÇĞİÖŞÜ]\b")


def _noktali_atiflar(metin: str) -> list[tuple[str, int | None, str | None]]:
    metin = re.sub(r"['\"]\s*\n\s*['\"]", "", metin)  # bölünmüş Python dizgesi
    metin = _sade(re.sub(r"<[^>]+>", "", metin))
    return [(m[1], int(m[2]) if m[2] else None, m[3]) for m in _NOKTALI.finditer(metin)]


def test_noktali_sira_sayili_evrak_atiflari() -> None:
    kaynak = KOK / "backend" / "apps" / "disiplin"
    atiflar = [
        (dosya.name, atif)
        for dosya in [kaynak / "documents.py", *sorted((kaynak / "templates").rglob("*.html"))]
        for atif in _noktali_atiflar(dosya.read_text(encoding="utf-8"))
    ]
    assert ("parent_invite.html", ("157", 7, "b")) in atiflar
    assert ("documents.py", ("169", 3, "c")) in atiflar
    hatali = [(ad, a, MA.sina(OKY, *a)) for ad, a in atiflar if MA.sina(OKY, *a)[0] != "TAMAM"]
    assert not hatali
    assert MA.sina(OKY, *_noktali_atiflar("157. maddesinin 9. fıkrası")[0])[0] == "HATA"


def test_bilgi_notu_etiketlerindeki_atiflar() -> None:
    """Yazdırılan bilgi notunda atıf `<span class="ref">` içindedir; denetçi etiketi ayıklamaz."""
    not_ = KOK / "docs" / "disiplin-kurulu-sene-basi-bilgi-notu.html"
    etiketler = re.findall(r'class="ref"[^>]*>([^<]*)<', not_.read_text(encoding="utf-8"))
    desen = re.compile(r"(?:MADDE |M\.)?(\d{1,3})(?:/(\d{1,2})|/([a-zçğıöşü]))?")
    atiflar = [m for e in etiketler if (m := desen.fullmatch(e.strip()))]
    assert len(atiflar) > 50
    hatali = []
    for m in atiflar:
        duzey, ileti = MA.sina(OKY, m[1], int(m[2]) if m[2] else None, m[3])
        if duzey != "TAMAM":
            hatali.append(f"{m[0]}: {ileti}")
    assert not hatali


def test_okul_kurulu_tutanaginda_ust_kurul_maddesi_yok() -> None:
    """md. 205-206 ilçe, il ve üst kurulların usulüdür; okul kurulu tutanağına basılmaz."""
    sablon = KOK / "backend/apps/disiplin/templates/disiplin/documents/council_meeting_minutes.html"
    govde = re.sub(
        r"{% comment %}.*?{% endcomment %}", "", sablon.read_text(encoding="utf-8"), flags=re.S
    )
    basilan = [govde, documents._COUNCIL_ARTICLES_DEFAULT, *documents._COUNCIL_ARTICLES.values()]
    assert not re.search(r"20[56]", str(basilan))


def test_bent_harfi_kucuk_yazilir() -> None:
    """Büyük harfli bendi denetçi sessizce atlar; korpustaki "Ç)" de atıfta "ç" yazılır."""
    bulgu = []
    for yol in _belgeler():
        if Path(yol).name == Path(__file__).name:
            continue
        for satir in Path(yol).read_text(encoding="utf-8").splitlines():
            for m in re.finditer(r"[Mm]d\. ?([\d/a-zA-ZÇĞİÖŞÜçğıöşü, -]+)", satir):
                if _BUYUK_BENT.search(m[1]):
                    bulgu.append(f"{yol}: {m[0]}")
    assert not bulgu, "\n".join(bulgu)


# ------------------------------------------------------------------ 2. sayılar hükme uyuyor mu


class Kural(NamedTuple):
    ad: str
    koddaki: object
    hukumdeki: object
    madde: str
    alinti: str


KURALLAR = [
    # --- süreler (iş günü) ---
    Kural(
        "itiraz süresi",
        dp.APPEAL_FILING_WORKING_DAYS,
        5,
        "169",
        "Cezalara itiraz; cezanın tebliğini izleyen beş iş günü içinde",
    ),
    Kural(
        "itirazın üst kurula gönderilmesi",
        dp.APPEAL_FORWARD_WORKING_DAYS,
        5,
        "169",
        "başvurunun yapıldığı tarihten itibaren en geç beş iş günü içinde",
    ),
    Kural(
        "kurulun karar süresi",
        dp.COMMITTEE_DECISION_WORKING_DAYS,
        10,
        "192",
        "konuyu kurula gelişinden itibaren en geç on iş günü içinde karara bağlar",
    ),
    Kural(
        "karar süresinin uzatılması",
        dp.COMMITTEE_EXTENSION_MAX_COUNT,
        1,
        "192",
        "alınacak ara karar ve okul müdürünün onayıyla bu süre ancak bir kez uzatılabilir",
    ),
    Kural(
        "tedbir süresi",
        dp.PRECAUTION_MAX_WORKING_DAYS,
        10,
        "175",
        "on iş gününü geçmemek kaydıyla millî eğitim müdürünü bilgilendirerek",
    ),
    Kural(
        "tedbirden sonra işleme başlama",
        dp.PRECAUTION_PROCESS_START_WORKING_DAYS,
        3,
        "175",
        "Tedbir kararının alınmasını izleyen en geç üç iş günü içinde disiplin işlemine başlanır",
    ),
    Kural(
        "tedbirin uzatılması",
        dp.PRECAUTION_EXTENSION_MAX_COUNT,
        2,
        "175",
        "millî eğitim müdürünün onayına bağlı olarak tedbir kararı, iki kez daha uzatılabilir",
    ),
    Kural(
        "kısa süreli uzaklaştırma günü",
        (dp.SUSPENSION_MIN_DAYS, dp.SUSPENSION_MAX_DAYS),
        (1, 5),
        "164",
        "Okuldan 1-5 gün arasında kısa süreli uzaklaştırma cezasını gerektiren",
    ),
    Kural(
        "nakilde uyarı belgelerinin imhası",
        purge.PURGE_AFTER_TRANSFER_WORKING_DAYS,
        5,
        "157",
        "öğrencinin nakil olduğu tarihten itibaren 5 iş günü içinde imha edilir",
    ),
    # --- davranış puanı ---
    Kural(
        "başlangıç puanı",
        dp.BEHAVIOR_POINT_START,
        100,
        "170",
        "Her ders yılı başında öğrencilerin davranış puanı 100’dür",
    ),
    Kural(
        "kınama indirimi",
        dp.BEHAVIOR_POINT_DEDUCTION[KINAMA],
        10,
        "170",
        "a) Kınama cezası için 10,",
    ),
    Kural(
        "uzaklaştırma indirimi",
        dp.BEHAVIOR_POINT_DEDUCTION[UZAKLASTIRMA],
        20,
        "170",
        "b) Okuldan kısa süreli uzaklaştırma cezası için 20,",
    ),
    Kural(
        "okul değiştirme indirimi",
        dp.BEHAVIOR_POINT_DEDUCTION[OKUL_DEGISTIRME],
        40,
        "170",
        "c) Okul değiştirme cezası için 40,",
    ),
    Kural(
        "örgün eğitim dışına çıkarma indirimi",
        dp.BEHAVIOR_POINT_DEDUCTION[ORGUN_DISI],
        80,
        "170",
        "ç) Örgün eğitim dışına çıkarma cezası için 80 puan indirilir",
    ),
    # --- onay mercii ---
    Kural(
        "kınama ve uzaklaştırmanın onayı",
        (dp.APPROVAL_AUTHORITY[KINAMA], dp.APPROVAL_AUTHORITY[UZAKLASTIRMA]),
        (MUDUR, MUDUR),
        "163",
        "a) Kınama ve okuldan kısa süreli uzaklaştırma cezaları okul müdürünün,",
    ),
    Kural(
        "okul değiştirmenin onayı",
        dp.APPROVAL_AUTHORITY[OKUL_DEGISTIRME],
        ILCE,
        "163",
        "b) Okul değiştirme cezası, ilçe öğrenci disiplin kurulunun,",
    ),
    Kural(
        "örgün eğitim dışına çıkarmanın onayı",
        dp.APPROVAL_AUTHORITY[ORGUN_DISI],
        IL,
        "163",
        "c) Örgün eğitim dışına çıkarma cezası, il öğrenci disiplin kurulunun,",
    ),
    # --- itiraz mercii ---
    Kural(
        "kınama ve uzaklaştırmada itiraz",
        (dp.APPEAL_AUTHORITY[KINAMA], dp.APPEAL_AUTHORITY[UZAKLASTIRMA]),
        (ILCE, ILCE),
        "169",
        "Kınama ve okuldan kısa süreli uzaklaştırma cezalarına itiraz "
        "ilçe öğrenci disiplin kurulunca",
    ),
    Kural(
        "okul değiştirmede itiraz",
        dp.APPEAL_AUTHORITY[OKUL_DEGISTIRME],
        IL,
        "169",
        "Okul değiştirme cezasına itiraz il öğrenci disiplin kurulunca",
    ),
    Kural(
        "örgün eğitim dışına çıkarmada itiraz",
        dp.APPEAL_AUTHORITY[ORGUN_DISI],
        UST,
        "169",
        "Örgün eğitim dışına çıkarma cezasına itiraz öğrenci üst disiplin kurulunca",
    ),
    # --- tekrar ve ağırlık sırası ---
    Kural(
        "ceza ağırlık sırası",
        sorted(PENALTY_SEVERITY, key=PENALTY_SEVERITY.__getitem__),
        [KINAMA, UZAKLASTIRMA, OKUL_DEGISTIRME, ORGUN_DISI],
        "166",
        "bir derece ağır ceza uygulanır",
    ),
    # --- karar defterine basılan atıflar (md. 206 okul kurullarının DEĞİLDİR) ---
    Kural(
        "karar gerekçeli yazılır",
        documents._COUNCIL_ARTICLES["DISCIPLINE"]["decision"],
        "md. 196/1",
        "196",
        "Kararlar gerekçeli olarak okul öğrenci ödül ve disiplin kurulu karar defterine",
    ),
    Kural(
        "karşı görüş",
        documents._COUNCIL_ARTICLES["DISCIPLINE"]["dissent"],
        "md. 196/2",
        "196",
        "(2) Karara katılmayan üye veya üyeler gerekçelerini yazarak imza ederler",
    ),
    Kural(
        "salt çoğunluk ve oy çoğunluğu",
        documents._COUNCIL_ARTICLES["DISCIPLINE"]["closing"],
        "md. 191",
        "191",
        "üyelerin salt çoğunluğuyla toplanır ve oy çoğunluğuyla karar alır",
    ),
    Kural(
        "onur kurulu karar defteri",
        documents._COUNCIL_ARTICLES["HONOR"]["subtitle"].rsplit("-", 1)[1],
        "184",
        "184",
        "Onur kurulunun aldığı kararlar, onur kurulu karar defterine yazılır",
    ),
    # --- değeri başka testlerde sabitlenen kurallar: burada yalnız hükmün durduğu sınanır ---
    Kural(
        "kurul bileşimi: iki öğretmen",
        None,
        None,
        "185",
        "öğretmenler kurulunca gizli oyla seçilecek iki öğretmen,",
    ),
    Kural(
        "itirazda bir üst kurul",
        None,
        None,
        "169",
        "Kararı onayan kurul aynı karara yönelik itirazları görüşemez, "
        "itirazlar bir üst kurulda görüşülerek karara bağlanır",
    ),
    Kural(
        "müdürün bir kez iadesi",
        None,
        None,
        "197",
        "Müdür, kararı uygun bulmazsa bir defa daha görüşülmek üzere dosyayı "
        "gerekçeleriyle birlikte kurula iade eder",
    ),
    Kural(
        "itiraz kurulu kararı değiştirebilir",
        None,
        None,
        "200",
        "gerekçelerini belirtmek şartıyla kaldırır, değiştirir veya itirazı reddeder",
    ),
    *[
        Kural(
            f"itiraz kurulunun kaldırma yetkisi: {merci}",
            documents._APPEAL_REMOVAL_ARTICLE[merci],
            f"md. {atif}",
            atif.split("/")[0],
            alinti,
        )
        for merci, atif, alinti in [
            (ILCE, "200/1-ç", "itiraza konu kararı, gerekçelerini belirtmek şartıyla kaldırır"),
            (IL, "202/1-c", "itiraza konu kararı, gerekçelerini belirtmek şartıyla kaldırır"),
            (UST, "204/1-b", "daha önce verilmiş bulunan kararı kaldırır"),
        ]
    ],
    Kural(
        "onur belgesi: puan indirilmemiş",
        None,
        None,
        "161",
        "davranış puanı indirilmemiş öğrencileri",
    ),
    Kural(
        "onur kurulu: her seviyeden bir üye",
        None,
        None,
        "180",
        "her sınıf seviyesinde bir öğrenciyi onur kurulu üyeliğine",
    ),
    Kural(
        "md. 205-206 yalnız üst kurulların usulü",
        None,
        None,
        "205",
        "İlçe öğrenci disiplin kurulu, il öğrenci disiplin kurulu ve öğrenci üst disiplin "
        "kurulu çalışmalarında aşağıdaki hususlara uyarlar",
    ),
]


@pytest.mark.parametrize("kural", KURALLAR, ids=lambda k: k.ad)
def test_kural_hukme_uyar(kural: Kural) -> None:
    assert _sade(kural.alinti) in _sade(MA.yukle(OKY).maddeler[kural.madde])
    assert kural.koddaki == kural.hukumdeki


def test_itiraz_yazisindaki_alintilar_birebir() -> None:
    """Form-18 hükmü tırnak içinde basar; basılan alıntı md. 169 metniyle aynı olmalı."""
    metinler = [*documents._APPEAL_BOARD_TEXT.values(), documents._APPEAL_BOARD_TEXT_REFERRED]
    madde = _sade(MA.yukle(OKY).maddeler["169"])
    for metin in metinler:
        alintilar = re.findall(r'"([^"]+)"', metin)
        assert alintilar
        assert all(_sade(a) in madde for a in alintilar), metin
