# BulutBelge Masaüstü — Kullanım Kılavuzu

BulutBelge; PDF, Word (`.docx`), Excel (`.xlsx`), PowerPoint (`.pptx`), fotoğraf/görsel (`JPG, PNG, TIFF, BMP, WEBP`), ZIP arşivi (`.zip`) ve metin/veri (`XML` [imzalı e-Fatura UBL dahil], `CSV`, `JSON`, `TXT`, `LOG`, `MD`, `TSV`, `INI`, `YAML`) belgelerindeki kişisel ve ticari verileri (TC kimlik, VKN, MERSİS, ticaret sicil, kurum unvanı, vergi dairesi, IBAN, banka/şube, ETTN/e-imza, telefon, e-posta, ad soyad, anne/baba adı, adres, doğum yeri, tutar, doğum tarihi, plaka, imza/kaşe/QR, fotoğraftaki yüz…) tespit eder, önizlemede size gösterir ve onayınızla **gerçekten silerek** güvenli bir kopya kaydeder.

> **Temel Güvenlik Sözü:** Masaüstü uygulamasında tüm işlemler %100 bilgisayarınızda (çevrimdışı) gerçekleşir; hiçbir belge veya veri dışarıya gönderilmez ve orijinal dosyalarınıza asla dokunulmaz. Masaüstü uygulaması hiçbir API'yi ve kurum sunucusunu kullanmaz, hesap istemez. Kurumlar için ayrı bir sunucu ürünü vardır; masaüstü ona bağlanmaz ve bu kılavuz onu anlatmaz.

---

## İçindekiler

1. [Uygulamayı Kurmak ve Başlatmak](#1-uygulamayı-kurmak-ve-başlatmak)
2. [Stüdyo Ekranını Tanıyalım (3 Panelli Düzen)](#2-stüdyo-ekranını-tanıyalım-3-panelli-düzen)
3. [Adım Adım Belge ve Klasör Maskeleme Akışı](#3-adım-adım-belge-ve-klasör-maskeleme-akışı)
4. [Klasör Ağacı ve Çoklu Belge Senkronizasyonu](#4-klasör-ağacı-ve-çoklu-belge-senkronizasyonu)
5. [Önizleme ve Belge Araçları](#5-önizleme-ve-belge-araçları)
6. [Desteklenen Dosya Biçimleri ve Özellikleri](#6-desteklenen-dosya-biçimleri-ve-özellikleri)
7. [Kural Takımları ve Ayarlar](#7-kural-takımları-ve-ayarlar)
8. [Takma Ad (Kişi-1) ve Şifreli Kasa](#8-takma-ad-kişi-1-ve-şifreli-kasa)
9. [Uygulama Neyi Garanti Eder, Neyi Etmez?](#9-uygulama-neyi-garanti-eder-neyi-etmez)
10. [Örnek Test Belgeleriyle Deneme](#10-örnek-test-belgeleriyle-deneme)
11. [Sık Karşılaşılan Sorunlar ve Çözümleri](#11-sık-karşılaşılan-sorunlar-ve-çözümleri)
12. [Uygulamayı Kaldırmak](#12-uygulamayı-kaldırmak)

---

## 1. Uygulamayı Kurmak ve Başlatmak

### 1.1 Kurulum programı ile (önerilen)

Kurulum programı Python, Rust ya da Node gerektirmez; her şey paketin içindedir.

1. Kurulum dosyasını [bulutbelge.com/indir](https://bulutbelge.com/indir) sayfasından indirin (Windows için `.exe` kurulum programı ya da `.msi`).
2. İndirdiğiniz dosyanın özetini sayfadaki SHA-256 ile karşılaştırın (PowerShell: `Get-FileHash -Algorithm SHA256 .\<dosya>`). Özet farklıysa dosyayı çalıştırmayın.
3. Çift tıklayıp kurun. Kurulum sırasında **Kullanım Koşulları** gösterilir. İlk açılışta kısa bir **"Başlamadan önce"** penceresi çıkar; okuyup kabul edince uygulama açılır.
4. Başlat menüsünden **BulutBelge**'yi açın.

> **Not:** Windows kurulum dosyaları henüz kod imzalı değildir; SmartScreen "bilinmeyen yayıncı" uyarısı çıkabilir (imza yayımlanınca bu not kalkacak). İlk sürümün indirme sayfası yayımlanana kadar kurulum dosyasını kurumunuzun BT ekibinden alın.

**Komut satırı (ajanlar ve otomasyon için):** `.exe` kurulum programı `bulutbelge` komutunu da tanımlar. Yeni bir PowerShell açıp `bulutbelge --help` ya da `bulutbelge kilavuz` yazın. Komutlar: `folders` (izinler, kural takımı ve ajanın hazır olup olmadığı), `scan` (değer göstermeden bulgu sayıları), `read` (maskeli metin; uzun belgede `--baslangic` ve `--en-cok` ile parça parça), `mask` (maskeli kopya; dosya adında kişi adı ya da kimlik no, telefon gibi bir veri görülürse kopya adsız bir adla yazılır), `mcp` (ajan araçları için yerel MCP sunucusu; yalnızca stdio, ağ portu açmaz; Claude Code'da `claude mcp add bulutbelge -- bulutbelge mcp`). `.msi` PATH'e dokunmaz; komutu kurulum klasöründeki `engine\bulutbelge-engine.exe` ile çalıştırın (varsayılan `C:\Program Files\BulutBelge`; kurulum klasörünü PowerShell'de `(Get-ItemProperty 'HKCU:\Software\proteksistem\BulutBelge').InstallDir` gösterir). Ayrıntı: `docs/AJAN-KOMUT-SATIRI.md`.

**Kaldırma:** Ayarlar › Uygulamalar'dan kaldırın. Belgeleriniz ve ayarlarınız silinmez; ayarlar kullanıcı klasörünüzde kalır.

### 1.2 Kaynaktan çalıştırmak (geliştiriciler)

Aşağıdaki adımlar yalnızca uygulamayı geliştirmek ya da denemek isteyenler içindir.

#### Gerekli Programlar

| Program | Ne İşe Yarar | Windows | macOS |
|---|---|---|---|
| **Git** | Kodu indirmek ve güncellemek | `git-scm.com` | `xcode-select --install` |
| **Node.js (LTS)** | Arayüz paketlerini kurar ve başlatır | `nodejs.org` | `brew install node` |
| **Python 3.12** | Belgeleri okuyan ve maskeleyen yerel motor | `python.org` | `brew install python@3.12` |
| **Rust** | Masaüstü penceresini (Tauri) derler | `rustup.rs` + VS C++ Build Tools | `rustup.rs` |

#### İlk Kurulum (Bir Kez Yapılır)

**Windows (PowerShell / CMD):**
```bash
git clone <depo-adresi>
cd bulutbelge/desktop
npm install
python -m venv engine/.venv
engine/.venv/Scripts/python -m pip install -e "../core[dev]" -e "engine[dev]"
engine/.venv/Scripts/python engine/tessdata_indir.py
```

**macOS / Linux (Terminal):**
```bash
git clone <depo-adresi>
cd bulutbelge/desktop
npm install
python3.12 -m venv engine/.venv
engine/.venv/bin/python -m pip install -e "../core[dev]" -e "engine[dev]"
engine/.venv/bin/python engine/tessdata_indir.py
```

#### Uygulamayı Açmak

- **Windows'ta:** `desktop\BASLAT.cmd` dosyasına çift tıklayın.
- **Terminalden (macOS / Windows):**
  ```bash
  cd bulutbelge/desktop
  npm run tauri dev
  ```

---

### 1.3 Hazır Kurulum Paketi (Windows): Hangi Paket Kime?

Hazır kurulum dosyasını kullanacaksanız (yukarıdaki geliştirici kurulumu gerekmez) iki paketten birini seçin:

| Paket | Kime | Not |
|---|---|---|
| Normal (`...-setup.exe`, `....msi`) | İnternet erişimi olan bilgisayarlar | Küçüktür. WebView2 çalışma ortamı bilgisayarda yoksa kurulum sırasında Microsoft'tan indirilir. |
| Çevrimdışı (`...-cevrimdisi` ekli dosyalar) | İnternet erişimi olmayan kurumlar | Yaklaşık 170 MB daha büyüktür. WebView2 paketin içindedir, indirme gerekmez. |

**WebView2 notu:** Uygulama penceresi Microsoft WebView2 ile çalışır. Windows 10 ve 11'in güncel sürümlerinde zaten kuruludur; normal paket yalnızca eksikse indirir. İnternetsiz ve WebView2'si olmayan bir bilgisayarda normal paket kurulumu tamamlayamaz, çevrimdışı paketi kullanın.

---

## 2. Stüdyo Ekranını Tanıyalım (3 Panelli Düzen)

Uygulama, tüm işlemlerin tek ekranda rahatça yönetilebildiği **3 panelli Stüdyo** arayüzüyle çalışır. Aşağıda açılış ekranı (sol: belgeler, orta: çalışma alanı, sağ: kural ve denetçi):

![Açılış ekranı: belge bırakma alanı ve 1. Adım kural kartı](img/01-ana-ekran.png)

Bu ekran görüntüleri tamamen sahte örnek belgelerle alınmıştır.

| Bölge | İçerik ve Görevleri | Boyutlandırma |
|---|---|---|
| **Üst Çubuk** | Sol tarafta `BulutBelge` logosu; sağ tarafta **`← Ana Sayfa`** (açık belge varken başlangıca döner), motor durum ışığı (yeşil nokta) ve **`Ayarlar`** butonu. | Sabit üst bar |
| **1. Sol Panel (`Belgeler ve Kural Bilgisi`)** | • **Belgeler & Klasör Ağacı:** Seçilen tekil belgeler veya klasördeki alt klasör/belge yapısı.<br>• **Sayfa Gezgini:** Çok sayfalı PDF ve sunumlarda sayfalar arası hızlı geçiş ve sayfa çıkarma.<br>• **Son yapılanlar (Sol Alt):** Daha önce maskelediğiniz belgelerin kısa listesi; satırdaki çöp kutusu kaydı listeden siler (dosyaya dokunmaz). | Kenar çizgisinden **sürükleyerek genişletilebilir/daraltılabilir** veya **`«`** butonuyla tamamen gizlenebilir. |
| **2. Orta Panel (`Çalışma Alanı ve Belge Önizleme`)** | • Belge seçilmeden önce: **Belge Çalışma Alanı** (sürükle-bırak) ve **Metin Yapıştır** sekmeleri.<br>• Belge seçildikten sonra: Üst araç çubuğunda dosya adı, **`Orijinal / Maskelenmiş hâli`** görünüm anahtarı, **`Belge seç`** / **`Klasör seç`** butonları; ortada ise yakınlaştırılabilir belge önizlemesi. | Sol ve sağ paneller daraltıldığında otomatik genişler. |
| **3. Sağ Panel (`Denetçi: 1. Adım ve 2. Adım`)** | • **1. Adım — Maskeleme Kuralı:** Kural takımını seçip **`Uygula`** (`Tüm Belgelere Uygula`) butonuna basma alanı.<br>• **2. Adım — Seçim Yapın (Bulgular):** Taranan belgedeki bulgu kategorileri, kişi adları, **Ara ve maskele** kutusu, uyarılar ve en altta **`Maskele ve Kaydet`** (`Tüm Belgeleri Maskele ve Kaydet`) butonu. | Kenar çizgisinden **sürükleyerek genişletilebilir/daraltılabilir** veya **`»`** butonuyla gizlenebilir. |

---

## 3. Adım Adım Belge ve Klasör Maskeleme Akışı

BulutBelge **körlemesine otomatik maskeleme yapmaz**; her zaman şu 4 adımı izler:

### Adım 1: Belge veya Klasör Seçin
- Orta alandaki kutuya belge/klasör sürükleyin ya da sol/orta paneldeki **`Belge seç`** veya **`Klasör seç`** butonuna tıklayın.
- Belge hemen orta ekranda **orijinal haliyle** açılır (henüz taranmamıştır). Klasör seçtiyseniz klasörün içindeki tüm desteklenen belgeler sol panelde klasör ağacı olarak listelenir.

![Altı belge açıldı: solda liste, ortada ilk belgenin orijinali](img/02-belgeler-acildi.png)

### Adım 2: Maskeleme Kuralını Seçip "Uygula"ya Basın
- Sağ paneldeki **`1. Adım — Maskeleme Kuralı`** kartından kullanmak istediğiniz kural takımını seçin:
  - **Varsayılan**
  - **Müşteriye** *(Kişiyi tanıtan her şey maskelenir)*
  - **Denetçiye** *(Baş harfler, son 4 hane, il/ilçe gibi iz sürülebilir kısmi maskeleme; tutarlar `10.000-100.000` gibi aralığa çevrilir, tablodaki para birimsiz tutarlar dahil)*
  - **Kurum içine** *(Yalnızca kimlik ve banka/hesap numaraları maskelenir)*
  - **e-Fatura** *(GİB e-Fatura/e-Arşiv PDF, imzalı UBL XML ve `.zip` paketleri için: alıcı/satıcı kurum unvanı, adres, vergi dairesi, VKN/TCKN, MERSİS, ticaret sicil, banka/IBAN, tutar, ETTN/e-imza ve QR karekod maskelenir)*
- **`Uygula`** (klasör/çoklu belgede **`Tüm Belgelere Uygula (N belge)`**) butonuna basın. Tarama sürerken ortada belge animasyonu ve (çoklu belgede) ilerleme şeridi görünür.
- Uygulama seçilen kuralı sıradaki tüm belgelere tek seferde uygular ve kişisel verileri tarar.

![Tarama bitti: belgelerin yanında bulgu sayıları, orta alanda Maskelenmiş hâli](img/03-tarama-sonucu.png)

### Adım 3: Bulguları İnceleyin ve Seçim Yapın (`2. Adım — Seçim Yapın`)
- Tarama bittiğinde sağ panelde **`2. Adım — Seçim Yapın`** bölümü açılır ve orta ekranda belgenin **`Maskelenmiş hâli`** gösterilir.
- **Kategori Kartları (`İsimler`, `Kimlik numaraları`, `Telefon ve e-posta`, `Adres`…):**
  - Mavi tikli olanlar maskelenecek, boş olanlar açık bırakılacaktır.
  - Bir kategorinin sağındaki oka tıklayarak içindeki tekil bulguları (veya kişi isimlerini) ayrı ayrı açıp kapatabilirsiniz.
- **Ara ve Maskele:** Sağ paneldeki arama kutusuna belgede maskelenmesini istediğiniz özel bir kelime/proje adı yazıp **`Bul ve maskele`**'ye basabilirsiniz.
- **Elle Alan Seç (`Alan seç`):** PDF veya fotoğrafta otomatik bulunamayan bir imza, kaşe veya bölge varsa önizleme üstündeki **`Alan seç`** butonuyla fareyle dikdörtgen çizerek maskeye ekleyebilirsiniz.

![Bulguları aç: kategori kartları, Ara ve maskele kutusu ve kaydetme düğmeleri](img/04-bulgular.png)

### Adım 4: Maskele ve Kaydet
- Sağ alt köşedeki:
  - **`N bilgiyi maskele ve kaydet`**: Yalnızca o an ekranda açık olan belgeyi maskeleyip kaydeder.
  - **`Tüm Belgeleri Maskele ve Kaydet (N belge)`**: Klasördeki/sıradaki tüm belgeleri seçimlerinizle tek seferde maskeleyip güvenli kopyalarını (`_maskeli` ekiyle) kaydeder.

Kaydetme bitince sağ panelde **Güvenli kopya hazır** özeti açılır: kaç bilginin silindiği, dosyanın yeniden okunarak denetlendiği, varsa uyarılar (ör. kutu genişliğinin değerin uzunluğunu ele verebileceği), kopyanın tam yolu, **Sıradaki belge** ve **Klasörde göster** düğmeleri. Kopyayı değiştirmek için **Seçimleri değiştirip yeniden kaydet**'e basın.

![Güvenli kopya hazır: özet, uyarılar ve kopyanın yolu](img/05-guvenli-kopya.png)

Kopya seçtiğiniz yerden ya da addan farklı kaydedildiyse **Kaydedildi** ekranında sarı bir not nedenini söyler. Örneğin seçtiğiniz adda bir dosya varsa uygulama o dosyanın üzerine yazmaz, kopyayı `_2` gibi yeni bir adla kaydeder. Klasöre yazma izni yoksa (Mac'te Sistem Ayarları › Gizlilik ve Güvenlik › Dosyalar ve Klasörler) hata mesajı bunu söyler.

---

## 4. Klasör Ağacı ve Çoklu Belge Senkronizasyonu

Bir klasör seçtiğinizde BulutBelge klasörü kör bir toplu işlem ekranına atmak yerine doğrudan **Stüdyo** çalışma alanına yükler:

1. **Hiyerarşik Klasör Ağacı:**
   - Seçilen ana klasörün içindeki doğrudan belgeler **`Ana Klasördeki Belgeler`** altında, alt klasörler ise (`01-Insan-Kaynaklari`, `2026-Ise-Giris` vb.) kendi klasör başlıkları altında girintili olarak gösterilir.
   - Her klasör başlığına tıklayarak o alt klasörü açıp kapatabilir, üstteki **`Daralt / Aç`** butonuyla tüm ağacı tek tıkla yönetebilirsiniz.
2. **Klasör Genelinde Ortak Seçim Senkronizasyonu:**
   - Klasördeki 20 belgede tek tek aynı ayarı yapmanız gerekmez!
   - Bir belgede bir kategoriyi (ör. `Telefon ve e-posta`) veya bir kişi adını (ör. `Zeynep Kaya`) maskelediğinizde ya da açtığınızda, bu tercihiniz **klasördeki diğer tüm belgelere otomatik olarak yansır**.
   - Aynı şekilde **Ara ve maskele** ile eklediğiniz bir sözcük klasördeki tüm belgelerde aranıp maskelenir.

---

## 5. Önizleme ve Belge Araçları

| Araç | Konumu | Açıklama |
|---|---|---|
| **`Orijinal` / `Maskelenmiş hâli`** | Orta üst araç çubuğu | Belgenin orijinal hali ile maskelendiğinde nasıl görüneceği arasında anında geçiş yapar. |
| **`− %100 +`** | Belge önizleme üst çubuğu | Belgeyi yakınlaştırır veya uzaklaştırır; yüzde değerine tıklayınca sayfaya sığdırır. |
| **`Alan seç`** | PDF ve fotoğraf önizlemesi | Fareyle kutu çizerek imza, kaşe veya özel alanı karartmaya ekler. |
| **`Bu sayfayı kopyadan çıkar`** | PDF önizlemesi ve sol Sayfa Gezgini | Kimlik fotokopisi gibi tamamen çıkarılması gereken sayfaları kaydedilecek PDF kopyasından siler. |
| **`Kopyayı parolayla koru`** | Sağ alt kaydetme alanı (PDF) | Kaydedilen PDF kopyasını AES-256 parolasıyla şifreler. Kasa açıksa listeden kayıtlı bir parola (`Kayıtlı: Muhasebe`) seçilebilir ya da o seferlik yeni parola yazılır. |
| **Word önizlemesi** | Orta panel (`.docx`) | Belge Word'deki gibi çizilir ama uygulamadan yalıtılmıştır: belgenin stilleri uygulamanın görünümünü değiştiremez, belgedeki bağlantılar önizlemede tıklanmaz (adres açılmaz). |
| **`Metin Yapıştır`** | Ana ekran üst sekmesi | Dosya olmadan e-posta, not veya ChatGPT/Claude'a gönderilecek metinleri bellekte temizleyip panoya kopyalar. Bulunan bir değerin metindeki öteki geçişleri de (ör. `ayşe yılmaz`, tek başına `Yılmaz`) maskelenir. Bir işarete tıklayıp açtığınızda aynı değerin bütün geçişleri açılır; soyad, aynı soyadı taşıyan maskeli başka biri varsa maskeli kalır. |

---

## 6. Desteklenen Dosya Biçimleri ve Özellikleri

| Biçim | Uzantılar | Nasıl Maskelenir ve Neler Temizlenir? |
|---|---|---|
| **PDF (Metinli & Taranmış)** | `.pdf` | Metin katmanından karakterler kalıcı olarak silinir; taranmış sayfalar yerel OCR ile okunup pikselleri silinir. Yazar, yorum, form alanı, gömülü ek ve JavaScript temizlenir. |
| **Word** | `.docx` | Yazı tipi, tablolar ve paragraf düzeni korunarak maskelenir. İzlenen değişiklikler (track changes), yorumlar, yazar bilgisi (yorum yazarları listesi `people.xml` ve hesap kimlikleri dahil) ve `mailto:` bağlantıları temizlenir. Grafiklerin başlık, etiket ve önbellek değerleri de taranıp maskelenir. |
| **Excel** | `.xlsx` | Tüm çalışma sayfaları, sayısal hücreler ve hücre yorumları taranır; tablo yapısı korunur. **Özet tablo (pivot) önbelleği:** kaynak verinin kopyası olan önbellek kayıtları maskeli kopyada silinir, önbellekteki alan değerleri taranıp maskelenir ve tablo "açılışta yenile" olarak işaretlenir; Excel tabloyu açılışta maskeli hücrelerden yeniden oluşturur (aynı etikete düşen değerler tek satırda toplanabilir). Grafik önbelleğindeki değerler de taranır. |
| **PowerPoint** | `.pptx` | Tüm slaytlar, şekiller, tablolar ve konuşmacı notları taranır; slayt tasarımı korunur. Grafiklerin başlık, kategori ve değer önbelleği de taranıp maskelenir (grafiğin gömülü çalışma kitabı silindiği için grafik önbellekten çizilir; maskelenen sayı değerleri boş görünür). |
| **Fotoğraf ve Görsel** | `.jpg`, `.jpeg`, `.png`, `.tif`, `.tiff`, `.bmp`, `.webp` | Yazılar yerel OCR ile okunur, **fotoğraftaki yüzler** otomatik tespit edilip maskelenir; EXIF/GPS konum ve cihaz meta verileri tamamen silinir. Çok sayfalı görsel (TIFF, WEBP) en çok 1000 kare ve kareler toplamında 1 milyar piksel olabilir (300 dpi'lık A4 taramasında yaklaşık 115 sayfa); aşan dosya güvenlik nedeniyle açılmaz. Bu sınır ZIP, e-posta ve Office içindeki görseller için de geçerlidir. **Office içindeki görseller:** JPG, PNG, TIFF, BMP ve WEBP görseller taranır; bulgu olmasa da EXIF/XMP/metin meta verisi silinir (görsel yeniden kodlanmaz, JPEG'de yalnızca yön bilgisi kalır). EMF, WMF, SVG ve GIF görseller taranamaz; uygulama bunları "taranmadı, kendiniz kontrol edin" diye bildirir ve kopyada olduğu gibi kalırlar. |
| **Yapısal Metin ve e-Fatura** | `.xml` (imzalı UBL e-Fatura), `.csv`, `.txt`, `.log`, `.md`, `.json`, `.tsv`, `.ini`, `.yaml`, `.yml` | XML etiket yapısı, CSV sütun yapısı, JSON yapısı ve karakter kodlaması (`UTF-8`, `Windows-1254`) bozulmadan yalnızca kişisel ve ticari veriler maskelenir. JSON'da yalnızca değerler taranır; `first_name`, `last_name`, `email`, `username`, `phone` gibi alanların değeri doğrudan o türden sayılır. Metin biçimlerinde bir yerde bulunan değerin belgedeki öteki geçişleri de maskelenir; GİB e-Fatura içindeki alıcı/satıcı unvanı, VKN, MERSİS, banka, tutar, ETTN, XAdES dijital imza özeti (`DigestValue`, `SignatureValue`, `X509Certificate`) ve gömülü `base64` PDF/XSLT temizlenir. |
| **E-posta** | `.eml` | Başlıklar (Kimden, Kime, Konu…) ve metin/HTML gövde maskelenir, MIME yapısı korunur. Ekler kendi biçimlerinin kurallarıyla maskelenir; taranamayan ekler kopyadan silinir, ek adları `ek_N.uzantı` olur. Outlook `.msg` desteklenmez. |
| **UYAP Belgesi** | `.udf` | Metin uzunluğu korunarak maskelenir (her karakter `█` olur), böylece paragraf ve tablo düzeni bozulmaz; etiket ya da takma ad seçilse de UDF'de karartma uygulanır. Belge özellikleri (yazar, kurum, belge no) boşaltılır; elektronik imza (`sign.sgn`) içerik değiştiği için çıkarılır. UDF içindeki görseller **taranmaz** ve kopyada olduğu gibi kalır; uygulama bunu "taranmadı, kendiniz kontrol edin" diye bildirir. |
| **ZIP Arşivi (Paket)** | `.zip` | Arşiv içindeki tüm desteklenen belgeler (ör. toplu UBL `.xml` / `.pdf` e-Faturalar) açılıp ayrı ayrı maskelenir ve yeni `.zip` olarak kaydedilir; iç dosya adlarındaki ETTN UUID ve kişi adları da maskelenir. Zip bombası, güvensiz `../` yollar ve desteklenmeyen dosyalar reddedilir / güvenlik için çıktıya alınmaz. |

---

## 7. Kural Takımları ve Ayarlar

Sağ üstteki **`Ayarlar`** butonuna tıklayarak kural takımlarını ve uygulama görünümünü yönetebilirsiniz:

- **Sol Sütun (`Kural Takımları` ve `Görünüm`):**
  - Hazır kural takımları (`Varsayılan`, `Müşteriye`, `Denetçiye`, `Kurum içine`, `e-Fatura`) arasında geçiş yapabilir veya **`+ Yeni kural takımı`** ile kuruma özel yeni bir takım oluşturabilirsiniz (toplam `29` yapılandırılabilir veri türü; dahili özel ifade ve özel kalıplarla `31` tanım).
  - Alt kısımdan uygulama temasını **`Açık`**, **`Koyu`** veya **`Sistem`** olarak değiştirebilirsiniz.
![Ayarlar: kural takımları solda, her veri türü için yöntem seçimi sağda](img/06-ayarlar.png)

- **Sağ Ana Alan (`Hangi bilgiler maskelensin, nasıl?`):**
  - 6 ana bilgi grubu (*Kişisel bilgiler, İletişim ve adres, Banka ve para, Şirket ve kurum bilgileri, İmza/kaşe ve görseller, Araç ve teknik bilgiler*) altında her veri türünü açıp kapatabilir ve maskeleme yöntemini (`Karartma`, `Etiket`, `Baş harfler`, `Son 4 hane açık`, `Yalnızca il / İl ve ilçe`, `Takma ad`, `Bulanık`) tek tıkla seçebilirsiniz.
- **Gelişmiş Ayarlar (Alt Bölüm):**
  - Sayfanın altındaki **`Gelişmiş Ayarlar`** başlığına tıklayarak **Beyaz Liste** (asla maskelenmeyecek kurum adı/e-postası), **Özel İfadeler Kasası**, **İmza ve Kaşe Etiketleri**, **Özel Kalıplar (Regex)** ve **Hiç Maskelenmeyenler** ayarlarına ulaşabilirsiniz.
- Yaptığınız değişiklikleri kaydetmek için sağ alttaki **`Kaydet`** butonuna basın.
- **Excel'de satır ya da sütunun tamamını maskelemek:** "Uygula"dan sonra tablo önizlemesinde sütun harfine (A, B, C…) ya da satır numarasına tıklayın; o sütunun ya da satırın bütün dolu hücreleri "Elle seçilen alan" olarak maskelenir (önizlemede görünmeyen satırlar dahil). Tablonun üstünde seçtiğiniz satır ve sütunlar listelenir; her birinin yanından yöntemi seçebilirsiniz: Karartma, Etiket, Son 4 hane açık, Baş harfler ya da Takma ad (aynı değer her yerde aynı "Değer-3" olur; kasanın açık olması gerekir). Bir hücre hem seçilen satırda hem seçilen sütundaysa daha sıkı yöntem uygulanır. İkinci tıklama ya da listedeki × seçimi kaldırır. Değer ve formül dosyadan gerçekten silinir. O hücrelere başvuran formüllerin son hesaplanan değerleri başka hücrelerde kalabilir; uygulama bunu uyarır.
- **Ajan erişimi (Alt Bölüm):** Yapay zekâ ajanının BulutBelge'yi komut satırından kullanabileceği klasörleri, maskeli kopya yazma iznini ve ajanın kural takımını buradan belirlersiniz. Ajan için seçtiğiniz kural takımı (seçmezseniz etkin takım) **üst sınırdır**: ajan komutta `--profil` ile yalnızca bu takımı ya da ondan sıkısını seçebilir; bu takımın maskelediği bir türü açık bırakan (ör. adları açık bırakan "Kurum içine") ya da beyaz listesi daha geniş olan takım reddedilir ve işlem günlüğüne "reddedildi" olarak yazılır. Bu bölüm `Kaydet` beklemeden hemen kaydedilir. Ayrıntı ve ajana verilecek hazır yönerge: `docs/AJAN-KOMUT-SATIRI.md`. **`Ajan yönergesini kopyala`** düğmesinin verdiği yönerge ajana, kişisel veri içerebilecek bir belgede önce `bulutbelge scan` ile değer görmeden bakmasını ve size maskeli okumayı önermesini söyler. **`MCP ayarını kopyala`** düğmesi, ajan aracınızın (Claude Code, Cursor vb.) BulutBelge'yi yerel MCP sunucusu olarak başlatması için hazır ayarı (JSON) panoya alır; bunu aracın MCP ayar dosyasına ekleyin (ör. `.cursor/mcp.json`). Dosyada başka sunucular varsa yalnızca `bulutbelge` bölümünü ekleyin. Klasör izni yine yalnızca bu bölümden verilir; MCP paketinin ayarında seçilen klasörler yalnızca uygulama kurulu değilken (sınırlı kip) kullanılır. **`Okuma yasağını kopyala`** düğmesi, Claude Code'un izinli klasörlerdeki belgeleri alışılmış yollarla (dosya okuma aracı, `cat`, `grep`) doğrudan okumasını kapatan metni panoya alır. Metni `~/.claude/settings.json` dosyasındaki `permissions.deny` listesine ekleyin; dosyanın yerine yapıştırmayın. Klasör listesi değişince yeniden kopyalayın. O klasörlerde düzenlemeyi de kapatır; tam engel değildir, betikle okumayı kapatmaz. Ağ yolu ya da yolda `* ? [ ] !` gibi karakter taşıyan klasör için satır üretilmez, sayısı düğmenin yanında yazar; üretilecek satır yoksa düğme kapalıdır. Claude Code için hazır beceri: `bulutbelge kilavuz --skill` çıktısını `~/.claude/skills/bulutbelge/SKILL.md` olarak kaydedin; Cursor ve Codex için `bulutbelge kilavuz --yonerge` çıktısını projedeki `AGENTS.md` dosyasına ekleyin.
- **Hakkında ve koşullar (Alt Bölüm):** Kullanım koşullarının özeti, tam metnin bağlantısı ve **`Kullanım kılavuzu`** bağlantısı (bu belge; bulutbelge.com/belgeler sayfası tarayıcıda açılır, uygulama hiçbir veri göndermez).
- **Sorun bildir (Alt Bölüm):** Hata ya da öneri için **`E-posta ile bildir`** düğmesi, e-posta programınızda `info@bulutbelge.com` adresine hazır bir taslak açar; gönderen sizsiniz, uygulama kendisi hiçbir şey göndermez. Taslağa gidecek metin önce ekranda gösterilir: uygulama ve motor sürümü, işletim sistemi ve bu oturumdaki son hata iletisi. Hata iletisindeki dosya yolları, belge adları ve e-posta adresleri silinir; belge içeriği ve kural takımı eklenmez. **`Metni kopyala`** metni panoya alır (e-posta programı yoksa), **`GitHub'da bildir`** açık depodaki sorun sayfasını açar. Belgenizi eklemeyin; örnek gerekiyorsa yalnızca içine bakıp emin olduğunuz maskeli kopyayı ekleyin.
- **İşlem günlüğü (Alt Bölüm):** Uygulamadan ya da ajandan önizlenen, taranan, maskelenen ve dışa aktarılan her belge ile her takma ad geri çevirme (maske kaldırma) tarih, dosya, işlem ve çağırana göre süzülerek listelenir. **`Zinciri denetle`** sonradan değiştirilen ya da silinen kaydı bulur; **`CSV olarak dışa aktar`** süzülen kayıtları Excel'de açılabilir dosyaya yazar. Günlükte bulunan değerler ve belge içeriği yoktur, yalnızca tür bazında sayılar. Dosya yolu yer alır, ama klasör ve dosya adlarındaki kişi adı ve diğer kişisel veriler (ör. `Ayşe Yılmaz/kira_12345678950.pdf` → `[AD SOYAD]/kira_█████.pdf`) yazılmadan önce maskelenir. Güvenlik ayarlarındaki değişiklikler de **Ayar değişikliği** olarak günlüğe girer: ajan erişimi (klasör sayısı ve izinler, klasör yolu değil), istisna ekleme ve silme, kasa oluşturma, terimler, parola değiştirme ve silme, takma adları silme, kural takımları, son yapılanları temizleme. Değer, terim ve parola yazılmaz. Günlük yazılamıyorsa ayar da değişmez.
  - **Anahtarlı mühür:** Her kayıt, bu bilgisayarda ilk kullanımda üretilen rastgele bir anahtarla mühürlenir (HMAC-SHA256). Anahtar günlükten ayrı bir dosyadadır: ayar klasöründe `gunluk-anahtari.json` (macOS ve Linux'ta yalnızca sizin okuyabileceğiniz izinle; Windows'ta `%APPDATA%` klasörü zaten kullanıcıya özeldir). İsterseniz `BULUTBELGE_JOURNAL_KEY_FILE` ortam değişkeniyle başka bir yere (ör. ayrı bir sürücü) koyabilirsiniz. Günlük dosyasını değiştirip zinciri baştan hesaplayan biri anahtarı bilmeden mührü tutturamaz; `Zinciri denetle` bunu "Kayıt mührü (HMAC) tutmuyor" diye bildirir. Bu, dosyaya yazabilen ama anahtarı okuyamayan kişiye karşı korur; bilgisayarınızda sizin hesabınızla her şeyi okuyabilen biri anahtarı da okuyabilir.
  - **Eski günlükler:** Önceki sürümlerin yazdığı mühürsüz kayıtlar okunur ve zincirle doğrulanır; denetim "N kayıt, zincir sağlam (M eski kayıt mühürsüz)" der. Anahtar üretildikten sonra mühürsüz kayıt kabul edilmez.
  - **Anahtar dosyası silinirse:** günlükte mühürlü kayıt varken yeni anahtar üretilmez ve uygulama işlem yapmaz (günlük yazılamıyor uyarısı). Anahtarı yedekten geri koyun; ya da eski günlüğü (`islem-gunlugu.jsonl`) başka bir klasöre taşıyın, yeni günlük yeni anahtarla başlar. Anahtar dosyasını kimseyle paylaşmayın; günlüğü (CSV) paylaşmanız anahtarı vermez.

---

## 8. Takma Ad (`Kişi-1`) ve Şifreli Kasa

- **Özel İfadeler Kasası:** Kurumunuza özel müşteri, kişi veya gizli proje adlarını **AES-256** ile şifrelenmiş yerel kasada saklayabilirsiniz.
- **Tutarlı Takma Ad (`Kişi-1`, `TC-1`, `Kurum-1`, `ETTN-1`):** Bir veri türünün yöntemini `Takma ad` yaptığınızda, aynı kişi veya kurum/fatura verisi belgenin her yerinde ve farklı belgelerde tutarlı olarak aynı takma adı alır (ör. `Ayşe Yılmaz` ve `AYŞE YILMAZ` → her yerde `Kişi-1`, VKN → `VKN-1`, tutar → `Tutar-1`, fatura ETTN → `ETTN-1`).
- Eşleme tablosu yalnızca şifreli kasada tutulur; yetkili kişi **Ayarlar → Gelişmiş Ayarlar → Takma adlar** bölümünden kasa kilidini açarak `Kişi-1` kodunun gerçek değerini sorgulayabilir.
- **Kopya parolaları:** Aynı alıcıya giden PDF kopyalarda hep aynı parolayı kullanıyorsanız **Ayarlar → Gelişmiş Ayarlar → Kopya parolaları** bölümünde ona bir ad verip (ör. `Muhasebe`, `Denetçi firma`) kasaya kaydedin. Kaydederken `Kopyayı parolayla koru` işaretlenince listeden adıyla seçilir; parolanın kendisi ekrana gelmez. Alıcıya iletmek için aynı bölümde **`Göster`** ya da **`Kopyala`** kullanılır (kopyalanan parola 30 saniye sonra panodan silinir). Parolalar kasada şifreli durur; kasa kilitliyken kullanılamaz, kasa parolası değişince yeni anahtarla yeniden şifrelenir, kasa silinirse onlar da silinir. Ekleme, değiştirme, gösterme ve silme işlem günlüğüne ad ve değer olmadan **Ayar değişikliği** olarak girer. Kayıtlı parolalar yalnızca uygulamanın arayüzünden kullanılır; ajan komutu ve MCP bunlarla parolalı kopya üretemez.

---

## 9. Uygulama Neyi Garanti Eder, Neyi Etmez?

### Garanti Ettikleri
- **Gerçek Silme:** Değerlerin üzerini yalnızca siyah kutuyla örtmez; altındaki metni, pikseli ve gizli meta veriyi dosyadan kalıcı olarak çıkarır.
- **Kaçak Tespiti (Son Kontrol):** Kaydedilen her kopya motor tarafından yeniden okunur; maskelenmesi seçilen bir bilgi çıktıda hâlâ okunabiliyorsa dosya **yazılmaz** ve uyarı verilir.
- **Orijinal Dosya Güvenliği:** Orijinal belgelere hiçbir zaman dokunulmaz; her zaman yeni bir `_maskeli` kopya üretilir.

### Sizin Kontrolünüz Gereken Noktalar
- Office'te şunlar **taranmaz** (açık kalan işler): özel XML parçaları (`customXml`), Excel tanımlı adları, çizim metin kutuları ve tanınmayan iç parçalar. Bunlarda geçen bir değer görünen metinde de maskelendiyse kaçak denetimi dosyayı yazmaz; yalnızca bu yerlerde geçen bir değer bulunamaz.
- Taranmış eğri/bulanık belgelerde veya standart dışı yazılmış isimlerde OCR/otomatik tespit bazı yerleri kaçırabilir. Kaydetmeden önce **`Maskelenmiş hâli`** önizlemesini gözden geçirin; kaçan bir alan varsa **`Alan seç`** veya **`Ara ve maskele`** ile ekleyin.
- **Kimlik kartı fotoğrafı:** Kartta değer etiketin altında yazar ("Soyadı / Surname" altında soyadı); uygulama bunu satırların konumundan bulur. Kartın renkli güvenlik deseni yazıyı zor okunur yaptığı için görsel ikinci bir OCR motoruyla (RapidOCR, bilgisayarda çalışır, internete çıkmaz) da okunur ve daha çok alan bulan okuma kullanılır. Intel işlemcili Mac'lerde bu ikinci motor yoktur; orada ad, soyad ya da doğum tarihi kaçabilir. Her durumda önizlemede kontrol edin, kaçanı **`Alan seç`** ile ekleyin.

---

## 10. Örnek Test Belgeleriyle Deneme

Masaüstünüzdeki **`BulutBelge-Test-Belgeleri`** klasörü (veya `core/tools/ornek_veri_uret.py` aracı) tamamen sahte verilerle üretilmiş zengin bir test seti içerir:
- Ana klasördeki doğrudan belgeler (`genel-mudurluk-duyurusu.docx`, `kurumsal-iletisim-rehberi.csv`, `proje-ozet-raporu.txt`)
- Alt klasörler (`01-Insan-Kaynaklari`, `02-Muhasebe-ve-Finans`, `03-Hukuk-ve-Sozlesmeler`, `04-BT-ve-Loglar`) ve bunların altındaki 2. seviye alt klasörler.

Uygulamada **`Klasör seç`** diyerek `BulutBelge-Test-Belgeleri` klasörünü seçip tüm akışı güvenle test edebilirsiniz.

---

## 11. Sık Karşılaşılan Sorunlar ve Çözümleri

| Sorun / Uyarı | Çözüm |
|---|---|
| **`Port 1420 is already in use`** | Uygulama zaten arka planda çalışıyordur. Açık olan BulutBelge penceresini kullanın veya önceki terminali kapatıp yeniden başlatın. |
| **`OCR dil dosyaları kurulu değil`** / **`OCR kullanılamıyor (kurulum bozuk olabilir)`** | OCR uygulamayla gelir; bu uyarı kurulumun bozuk olduğunu gösterir. Metin katmanı olmayan (taranmış) sayfa ya da görsel maskelenecekse uygulama **maskeli kopyayı yazmaz**, çünkü o sayfadaki kişisel veri bulunamaz ve kopyada açık kalırdı (tarama uyarıyla devam eder; sayfayı "maskelenmesin" dediğiniz ya da kopyadan çıkardığınız durumda yazılır). Uygulamayı yeniden kurun. Geliştirme ortamında `engine/.venv/bin/python engine/tessdata_indir.py` (Windows'ta `Scripts\python`) komutunu çalıştırın. |
| **`Kaçak tespiti … Dosya yazılmadı`** | Maskelenmesi seçilen bir değer dosyanın iç yapısında kaldığı için güvenlik gereği çıktı engellenmiştir. İletideki parantez, kalan değerlerin türlerini söyler (ör. `(Adres)`); değerin kendisi gösterilmez. O türdeki bulguları ve belgede aynı değerin geçtiği başka yerleri kontrol edin. Bir yerde bulunan değerin belgedeki öteki geçişleri (başka sayfa, hücre ya da paragraf; büyük/küçük harf farkıyla da) kendiliğinden aynı türden maskelenir. Excel'de sayfa adı kişisel veri içeriyorsa (ör. her çalışana adıyla açılmış bordro sayfası) sayfa `Sayfa N` olarak yeniden adlandırılır, formül ve grafik başvuruları yeni ada göre güncellenir ve uyarı şeridinde bildirilir. İleti kaydet düğmesinin hemen altında ve üstteki uyarı şeridinde görünür. Klasörü ya da birden çok belgeyi birlikte kaydederken reddedilen belge diğerlerini durdurmaz; diğerleri kaydedilir ve reddedilenler dosya adlarıyla listelenir. **Yine de kaydetmek isterseniz:** iletinin altındaki **`Yine de kaydet`** düğmesine basın; açık kalacak türler ve paylaşım riski yeniden gösterilir, **`Evet, kaçağa rağmen kaydet`** ile onaylarsanız kopya yazılır. Sonuç ekranı bu durumda "Güvenli kopya hazır" demez, açık kalan tür sayısını söyler; işlem günlüğünde kayıt **Kaçağa rağmen kaydedildi** sonucuyla ve kalan türlerle (değer değil) görünür; belge listesinde ve **Son yapılanlar**'da da uyarı işaretiyle "kaçağa rağmen kaydedildi" yazar. Bu seçenek yalnızca tek belgede vardır: toplu kaydetmede reddedilen belgeyi açıp kontrol ettikten sonra tek başına kaydedin. Ajan komutu ve MCP bu seçeneği kullanamaz. Makro gibi etkin içerik kaldığında (`Aktif içerik kaldı`) ya da dosya okunamadığında yine de kaydetme yoktur. |
| **Uygulama beklenmedik bir hata veriyor** | Ayarlar → **Sorun bildir** ile hazır e-posta taslağını açın; sürüm ve son hata iletisi taslağa kendiliğinden eklenir. Ne yaptığınızı birkaç cümleyle yazıp gönderin. |
| **`Takma ad yöntemi için kasanın kilidini açın`** | Ayarlar → Gelişmiş Ayarlar → Özel ifadeler bölümünden kasa parolanızı girerek kilidi açın. |

---

## 12. Uygulamayı Kaldırmak

Windows'ta uygulama iki paketle dağıtılır; kaldırma davranışı farklıdır.

- **NSIS (`...-setup.exe`):** Kaldırıcıda **"Uygulama verilerini sil"** kutusu bulunur. İşaretlerseniz ayarlar, işlem günlüğü ve WebView2 önbelleği de silinir. İşaretlemezseniz veriler kalır ve kaldırıcı kalan yeri bildirir.
- **MSI:** Veri silme seçeneği yoktur; program silinir, **uygulama verisi kalır**. Silmek isterseniz kaldırdıktan sonra şu klasörleri elle silin:
  - `%APPDATA%\com.proteksistem.bulutbelge` (ayarlar ve işlem günlüğü)
  - `%LOCALAPPDATA%\com.proteksistem.bulutbelge` (WebView2 önbelleği)

**`.exe`'den `.msi`'ye geçerken:** önce `.exe` ile kurulan sürümü kaldırın, sonra `.msi`'yi kurun. Her iki kaldırıcı da kurulum yerini tutan `HKCU\Software\proteksistem\BulutBelge` kayıt anahtarını siler. Eski bir sürümü kaldırdığınız hâlde `.msi` yine `%LOCALAPPDATA%\BulutBelge` altına kuruluyorsa bu anahtar önceki sürümden kalmıştır: `.msi`'yi kaldırın, PowerShell'de `Remove-Item 'HKCU:\Software\proteksistem\BulutBelge' -Recurse` ile anahtarı silin ve yeniden kurun; uygulama `C:\Program Files\BulutBelge` altına kurulur.

**Not:** İşlem günlüğü bir denetim kaydıdır (hash zincirli). Silmeden önce kurumunuzun saklama kurallarına bakın; gerekiyorsa `CSV olarak dışa aktar` ile bir kopya alın. Günlüğü sildikten sonra geçmiş işlemler denetlenemez.
