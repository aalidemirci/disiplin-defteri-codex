# Disiplin Defteri — Kurulum ve Sorun Giderme Kılavuzu

Bu belge programı bir okul bilgisayarına kurup çalıştırmak içindir. Teknik
bilgi gerektirmez; adımlar sırayla izlenir.

> **Program internet bağlantısı gerektirmez.** Kurulduktan sonra tüm veriler
> yalnız o bilgisayarda kalır; hiçbir yere gönderilmez. İnternet varsa program
> açılışta GitHub'dan yeni sürüm olup olmadığını sorar; bu sorguda okul ve
> öğrenci bilgisi yer almaz.

---

## 1. Hangi dosyayı indirmeliyim?

| Dosya | Ne zaman |
|---|---|
| `disiplin-defteri-<sürüm>-win64-setup.exe` | **Windows** — normal kurulum. Yönetici parolası GEREKMEZ. |
| `disiplin-defteri-<sürüm>-win64-portable.zip` | **Windows** — kurulum yapılamıyorsa (kilitli bilgisayar, USB'den çalıştırma). |
| `disiplin-defteri_<sürüm>_amd64.deb` | **Pardus / Debian / Ubuntu** — normal kurulum. Yönetici (sudo) parolası gerekir. |
| `disiplin-defteri-<sürüm>-linux-x64.tar.gz` | **Pardus / Linux** — yönetici parolanız yoksa. |

`SHA256SUMS-<sürüm>.txt` dosyası (GitHub'da adı `SHA256SUMS.txt`) indirilen
dosyaların bozulmadığını doğrulamak içindir (bkz. §8).

---

## 2. Windows kurulumu

### 2.1 Kurulum paketi ile (önerilen)

1. `disiplin-defteri-<sürüm>-win64-setup.exe` dosyasına çift tıklayın.
2. **"Windows bilgisayarınızı korudu" uyarısı çıkarsa:** bu, programın dijital
   imzası olmadığı içindir, virüs olduğu anlamına gelmez.
   **Daha fazla bilgi** → **Yine de çalıştır** deyin.
   * Dosyayı USB bellekten veya okulun yerel ağından kopyaladıysanız bu uyarı
     genellikle hiç çıkmaz.
3. Kurulum sihirbazında **İleri** ile ilerleyin. Kurulum klasörünü
   değiştirmenize gerek yoktur; program kendi kullanıcı klasörünüze kurulur:
   `C:\Users\<kullanıcı>\AppData\Local\Programs\Disiplin Defteri`
4. Kurulum sırasında "Microsoft Edge WebView2 bileşeni kuruluyor" adımı
   görünebilir — bu, programın pencereyi çizebilmesi için gereklidir.
5. Bitince Başlat menüsünden **Disiplin Defteri** ile açın.

### 2.2 Taşınabilir sürüm (kurulum yapmadan)

1. `disiplin-defteri-<sürüm>-win64-portable.zip` dosyasına sağ tıklayıp
   **Tümünü ayıkla** deyin. Hedef olarak Belgeler altında bir klasör seçin.
   *Program Files altına ayıklamayın — yazma yetkisi olmayabilir.*
2. Klasördeki `disiplin-defteri.exe` dosyasına çift tıklayın.

> **Not:** Taşınabilir sürüm WebView2 bileşenini kurmaz. Program açılmıyor ve
> "WebView2 bulunamadı" diyorsa §6.1'e bakın.

---

## 3. Pardus / Linux kurulumu

### 3.1 `.deb` paketi ile (önerilen)

**Grafik arayüzden:** `.deb` dosyasına çift tıklayın, açılan yazılım
yükleyicisinde **Kur** deyin ve yönetici parolanızı girin.

**Uçbirimden:**

```bash
sudo apt install ./disiplin-defteri_<sürüm>_amd64.deb
```

Bu komut programın ihtiyaç duyduğu sistem paketlerini (yazı tipi ve metin
dizme kütüphaneleri) kendiliğinden kurar.

Kurulduktan sonra program menüde **Ofis** (veya **Eğitim**) altında
**Disiplin Defteri** olarak görünür.

### 3.2 Taşınabilir arşiv ile (yönetici parolası olmadan)

```bash
tar -xzf disiplin-defteri-<sürüm>-linux-x64.tar.gz
cd disiplin-defteri-<sürüm>
./kur.sh
```

Program ev dizininize kurulur, menüye eklenir. Ayrıntılar arşivin içindeki
`BENIOKU.txt` dosyasındadır.

---

## 4. İlk açılış

Program ilk açıldığında **kurulum sihirbazı** çıkar:

1. Okul bilgileri (okul adı, il/ilçe, müdür adı) — evrak antetinde kullanılır.
2. Ders yılı (örn. 2026-2027) ve başlangıç/bitiş tarihleri.
3. Tatil takvimi — **resmî ve idari tatiller**. *Ara tatili burada resmî
   tatil olarak GİRMEYİN:* yasal süreler (itiraz, sevk vb.) iş günü üzerinden
   hesaplanır ve ara tatil iş günüdür. Kasım/nisan ara tatilini sihirbazdan
   sonra **Ayarlar → Tatiller** ekranından **"Ara tatil (okul kapalı)"**
   türüyle ekleyin: böylece yasal süreler değişmez, ama uzaklaştırma cezasının
   günleri (md. 172, "okulun açık olduğu günler") ara tatile denk getirilmez.
4. Öğrenci ve personel listelerinin içe aktarılması (e-Okul Excel dosyası veya
   panodan yapıştırma). En kolay yol **Şablon indir** ile alınan dosyayı
   doldurmaktır; örnek satır (ÖRNEK ÖĞRENCİ) silinmese de aktarılmaz. Excel'den
   yapıştırırken başlık satırını da kopyalayın; başlıksız yapıştırırsanız
   sütunlar şablon sırasında olmalıdır (Sınıf, Okul Numarası, Öğrenci Adı,
   Öğrenci Soyadı, Doğum Tarihi). Önizlemedeki uyarılar aktarmayı engellemez;
   aktarılmayacak satırlar "Atlanan satırlar" listesinde gerekçesiyle görünür
   (ör. dosyada iki kez geçen okul numarası).

Sihirbaz tamamlanmadan disiplin dosyası açılamaz.

---

## 5. Verileriniz nerede? Yedekleme

| | Windows | Pardus / Linux |
|---|---|---|
| Veritabanı | `%LOCALAPPDATA%\DisiplinDefteri\data` | `~/.local/share/disiplin-defteri/data` |
| Otomatik yedekler | `%LOCALAPPDATA%\DisiplinDefteri\backups` | `~/.local/share/disiplin-defteri/backups` |
| Günlük kayıtları | `%LOCALAPPDATA%\DisiplinDefteri\logs` | `~/.local/state/disiplin-defteri/logs` |

* Program **her açılışta** o günün yedeğini alır (`gunluk-<tarih>`) ve günlük
  yedekleri 14 gün saklar.
* Program **güncellenmeden önce** ayrıca bir yedek alır
  (`pre-migrate-<sürüm>-<tarih>`; son 5 tanesi saklanır).
* Yedeğin biçimi uygulama parolasına bağlıdır:
  * **Parola kurulu değilse** (varsayılan) yedek, veritabanının kendisi gibi düz
    bir dosyadır: uzantısı `.sqlite3`.
  * **Parola kuruluysa** yedek şifrelidir: uzantısı `.ddbak`. Parolayı kurduğunuz
    anda eski düz günlük ve güncelleme öncesi yedekler de şifrelenir.
    (`geri-yukleme-oncesi-…` klasörleri şifrelenmez; bkz. §5.1.)
* Son otomatik yedeğin tarihini **Ayarlar → Güvenlik → Otomatik yedekler ve geri
  yükleme** kartında görürsünüz. Kart "Bugünün yedeği alınmamış" uyarısını art
  arda iki gün gösteriyorsa yedekleme çalışmıyor demektir (çoğu kez disk
  doludur); okul bilişim sorumlusuna haber verin.
* **Yedekler aynı bilgisayardadır.** Disk arızasına karşı `backups` klasörünü
  ayda en az bir kez USB belleğe kopyalayın.
* Yedek yalnız **veritabanını** içerir. Dosyalara eklediğiniz belgeler (taranmış
  dilekçe vb.) `data\media` klasöründedir; onları korumak için `data` klasörünü de
  USB belleğe kopyalayın.

> **`2026.10.0-beta.2` ve önceki sürümler:** Parola kurulmamış kurulumlarda
> otomatik yedek **alınmıyordu** (yedek klasörü boş kalıyordu). Sonraki sürüme
> güncelledikten sonraki açılışlarda yedekler oluşmaya başlar.

> **Önemli:** Programı kaldırmak veya yeniden kurmak bu klasörleri silmez.
> Bu davranış güncelleme sırasında kayıtların kaybolmasını önler. Aynı Windows
> kullanıcısıyla yeniden kurulan program bu nedenle önceki kayıtları tekrar
> görür.

### 5.1 Yedekten geri dönme

**Program açılıyorsa (yanlış bir işlemi geri almak, eski bir güne dönmek):**

1. **Ayarlar → Güvenlik → Otomatik yedekler ve geri yükleme** kartını açın.
2. Listeden yedeği seçin (ya da USB bellekteki yedek dosyasını gösterin).
   Yedek şifreliyse (`.ddbak`) ve program parola isterse **yedeğin alındığı
   tarihteki** uygulama parolasını ya da kurtarma anahtarını girin.
3. **Geri yüklemeyi hazırla** deyin. Program yedeği doğrular; bu aşamada
   kayıtlarınız değişmez ve **Vazgeç** ile işlemi iptal edebilirsiniz.
4. Programı **hemen kapatıp yeniden açın**. Yedek yerine konur. Hazırlıktan sonra
   programı kapatmadan girdiğiniz kayıtlar da geri yüklemeyle birlikte kaybolur;
   program bunu her ekranın üstünde kırmızı bir uyarıyla hatırlatır.

**Parolanız ne olur?** Aynı kurulumun eski bir yedeğine dönüyorsanız parolanız
**değişmez** (parolayı sonradan değiştirmiş olsanız bile bugünkü parolanız
geçerlidir). Yedek başka bir kurulumdan geliyorsa ya da parolayı kaldırıp yeniden
kurduysanız, geri yüklemeden sonra geçerli parola ve kurtarma anahtarı **yedeğin
alındığı tarihteki** parola ve anahtardır; program bunu hazırlık sırasında söyler.

Geri yüklemeden önceki veriniz silinmez: `backups` klasöründe
`geri-yukleme-oncesi-<tarih-saat>` adlı bir klasöre taşınır ve orada **14 gün**
saklanır (sonra program siler). Bu klasördeki veritabanı, parola kurulu olsa da
`.ddbak` biçiminde değildir: içindeki kimlik/veli alanları şifreli, diğer
kayıtlar düz durur. Yanlış yedeği seçtiyseniz, program kapalıyken:

1. `data` klasöründeki `db.sqlite3`, `db.sqlite3-wal` ve `db.sqlite3-shm`
   dosyalarını başka bir yere taşıyın.
2. `geri-yukleme-oncesi-…` klasöründeki **bütün dosyaları** (`db.sqlite3`,
   varsa `db.sqlite3-wal`, `db.sqlite3-shm` ve `guvenlik.json`) `data`
   klasörüne kopyalayın.
3. Klasörde `guvenlik.json` varsa `data` klasöründeki `yedekleme.json`
   dosyasını silin (program ilk kilit açılışında yeniden üretir).

**Hazırlanan yedek yerine konamadıysa (çıkış kodu 10):** kayıtlarınız
değişmemiştir. Birkaç saniye bekleyip programı yeniden açın. Sorun sürerse ve
geri yüklemeden vazgeçmek isterseniz `data` klasöründeki
`geri-yukleme-bekliyor.sqlite3` dosyasını silin.

**Program açılmıyorsa ("Veritabanı bozuk" ya da "güncellenemedi" iletisi, çıkış
kodu 3 veya 5):**

1. `data` klasöründeki `db.sqlite3` dosyasını — varsa `db.sqlite3-wal` ve
   `db.sqlite3-shm` ile birlikte — **silmeden** başka bir klasöre taşıyın.
   (Bu iki yan dosya `data` klasöründe kalırsa yeni veritabanını bozar.)
2. En güncel yedeğin uzantısı **`.sqlite3`** ise: onu `data` klasörüne kopyalayıp
   adını **`db.sqlite3`** yapın ve programı açın.
3. Uzantısı **`.ddbak`** ise (şifreli): adını değiştirip kopyalamak **işe
   yaramaz**. Programı açın. Parola kurulu olduğu için **kilit ekranı** gelir;
   altındaki **"Kilidi açamıyor musunuz? Yedekten geri yükleyin"** bölümünü açıp
   yedeği seçin, yedeğin parolasını girin, sonra programı kapatıp yeniden açın.
   (Kilit ekranı yerine kurulum sihirbazı gelirse aynı bölüm sihirbazın üstünde
   **"Elinizde yedek mi var?"** adıyla durur.)

**Yeni bilgisayara taşıma** da aynı yoldan yapılır: programı yeni bilgisayara
kurun, ilk açılıştaki sihirbazda yedeği seçin. Şifreli yedek kendi güvenlik
bilgisini taşır; parolanız (ya da kurtarma anahtarınız) yeterlidir. Dosya ekleri
için `data\media` klasörünü ayrıca kopyalayın.

> Programın daha **yeni** bir sürümüyle alınmış yedek eski sürüme geri
> yüklenemez; önce programı güncelleyin.

### 5.2 Bütün verileri silip temiz başlama

Bu işlem kurum, personel, öğrenci/veli, kurul dosyaları, ekler ve bütün
yedekleri **geri alınamayacak biçimde siler**:

1. Programı kapatın.
2. Saklamak istediğiniz bir kayıt varsa önce §5'teki klasörü güvenli bir yere
   yedekleyin.
3. Windows'ta Dosya Gezgini adres çubuğuna
   `%LOCALAPPDATA%\DisiplinDefteri` yazıp açılan klasörün tamamını silin.
   Pardus/Linux'ta `~/.local/share/disiplin-defteri` klasörünü silin.
4. Programı yeniden açın. Kurum bilgilerini isteyen ilk kurulum sihirbazı
   görünmelidir.

Kurulum dosyaları kullanıcı verisi içermez. Paketleme işlemi; veritabanı,
yüklenen medya ve Excel dosyası pakete karışırsa otomatik olarak başarısız olur.

---

## 6. Sık karşılaşılan sorunlar

### 6.1 "Microsoft Edge WebView2 Çalışma Zamanı bulunamadı" (Windows)

Program pencereyi çizmek için WebView2 bileşenini kullanır. Windows 11'de
kuruludur, bazı Windows 10 kurulumlarında yoktur.

* Kurulum klasöründeki `MicrosoftEdgeWebView2Setup.exe` dosyasını çalıştırın.
* Yoksa okul bilişim sorumlusundan **"WebView2 Runtime"** kurulumunu isteyin.
* Program bileşen olmadan **bilerek açılmaz**: eski motorla açılsaydı boş beyaz
  bir pencere görürdünüz.

### 6.2 "Disiplin Defteri zaten çalışıyor"

Program aynı anda tek kopya çalışır (iki kopya veritabanını bozardı).
Görev çubuğunda açık pencereyi arayın. Pencere görünmüyorsa bilgisayarı
yeniden başlatın.

### 6.3 "Program başlatılamadı: yerel sunucuya bağlanılamadı"

Program kendi içinde küçük bir yerel sunucu çalıştırır ve **boş portu kendisi
seçer** — yani "port meşgul" hatası vermez. Bu ileti genellikle güvenlik
duvarı veya antivirüsün `127.0.0.1` (kendi bilgisayarınız) bağlantısını
engellediğini gösterir.

* Antivirüs/güvenlik duvarı ayarlarında programa izin verin.
* Kurumsal olarak yönetilen bilgisayarlarda bilişim sorumlusuna başvurun.

### 6.4 "Veritabanı bozuk"

Program açılışta veriyi denetler; bozuksa **açılmaz** (bozuk veriyle çalışıp
kayıtları büsbütün kaybetmemek için). §5.1'deki adımlarla en son yedeğe dönün.

### 6.5 "Program sürümü eski"

Veri, programın daha yeni bir sürümüyle oluşturulmuş. Bu bilgisayardaki
programı güncel sürüme yükseltip yeniden açın. (Örneğin veriyi başka bir
bilgisayardan kopyaladıysanız bu ileti çıkar.)

### 6.6 PDF/evrak üretilmiyor, boş sayfa veya bozuk karakter çıkıyor

Programın PDF motorunu tek komutla sınayabilirsiniz.

**Windows** (Başlat → `cmd`):

```
"%LOCALAPPDATA%\Programs\Disiplin Defteri\disiplin-defteri.exe" --pdf-duman "%USERPROFILE%\Desktop\deneme.pdf"
```

**Pardus / Linux:**

```bash
disiplin-defteri --pdf-duman ~/deneme.pdf
```

Oluşan `deneme.pdf` dosyasında **ĞÜŞİÖÇ ığüşiöç** yazısı düzgün görünüyorsa PDF
motoru sağlamdır; sorun belgeye özeldir. Görünmüyorsa veya komut hata verirse
`logs` klasöründeki `uygulama.log` dosyasıyla birlikte bilişim sorumlusuna
başvurun.

Linux'ta eksik sistem paketleri şu komutla tamamlanır:

```bash
sudo apt install libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz0b \
                 libfontconfig1 libglib2.0-0 fonts-dejavu-core
```

### 6.7 Program hiç açılmıyor, hata da vermiyor

`logs` klasöründeki `uygulama.log` dosyasının son satırlarına bakın (§5'teki
tablo). Program her hatayı buraya yazar; kişisel veri yazmaz, bu yüzden dosya
paylaşılabilir.

### 6.8 Parola koyarken ya da kilidi açarken program çöküyor

Programın parola/şifreleme bileşenini tek komutla sınayabilirsiniz (veriye
dokunmaz):

```
"%LOCALAPPDATA%\Programs\Disiplin Defteri\disiplin-defteri.exe" --kripto-duman
```

```bash
disiplin-defteri --kripto-duman
```

Çıkış kodu 0 ise bileşen sağlamdır. 9 dönerse kurulum eksiktir: programı
kaldırıp yeniden kurun; sürerse `uygulama.log` ile bilişim sorumlusuna başvurun.

---

## 7. Çıkış kodları (bilişim sorumlusu için)

Program bir sorun nedeniyle açılmadığında süreç çıkış kodu ile sebebi bildirir.
Uçbirimden `disiplin-defteri --autotest` çalıştırıp kodu okuyabilirsiniz
(pencere açmadan tüm açılış zincirini dener).

| Kod | Anlamı | Yapılacak |
|---|---|---|
| 0 | Her şey yolunda | — |
| 1 | Beklenmeyen hata | `uygulama.log` son satırları |
| 2 | Program zaten çalışıyor | Açık pencereyi bul / yeniden başlat |
| 3 | Veritabanı bozuk | §5.1 yedekten dönüş |
| 4 | Program sürümü veriden eski | Programı güncelle |
| 5 | Veritabanı güncellenemedi | §5.1 yedekten dönüş (`pre-migrate-*`) |
| 6 | Yerel sunucu başlamadı | §6.3 güvenlik duvarı/antivirüs |
| 7 | Pencere motoru yok (WebView2) | §6.1 |
| 8 | PDF duman testi başarısız | §6.6 |
| 9 | Parola/şifreleme duman testi başarısız | §6.8 |
| 10 | Hazırlanan yedek yerine konamadı (kayıtlar değişmedi) | §5.1 |

---

## 8. İndirilen dosyayı doğrulama

`SHA256SUMS-<sürüm>.txt` içindeki özet ile indirdiğiniz dosyanın özetini
karşılaştırın. GitHub'dan indirdiyseniz dosyanın adı `SHA256SUMS.txt`'dir.

**Windows (PowerShell):**

```powershell
Get-FileHash .\disiplin-defteri-<sürüm>-win64-setup.exe -Algorithm SHA256
```

**Pardus / Linux:**

```bash
sha256sum -c --ignore-missing SHA256SUMS-<sürüm>.txt
```

---

## 9. Programı kaldırma

* **Windows:** Ayarlar → Uygulamalar → **Disiplin Defteri** → Kaldır.
  Taşınabilir sürümde klasörü silmek yeterlidir.
* **Pardus / Linux (.deb):** `sudo apt remove disiplin-defteri`
* **Pardus / Linux (taşınabilir):** arşivin içindeki `./kaldir.sh`

**Kaldırma verilerinizi SİLMEZ.** Disiplin kayıtları ve yedekler §5'teki
klasörlerde kalır; programı yeniden kurduğunuzda kaldığınız yerden devam
edersiniz. Veriyi de silmek isterseniz o klasörleri elle silin — geri dönüşü
yoktur.
