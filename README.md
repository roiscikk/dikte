# 🎙️ Dikte — Windows için Yapay Zeka Destekli Sesli Dikte

Windows'un yerleşik dikte aracına çok daha hızlı, doğru ve temiz bir alternatif.  
Arka planda sessizce çalışır; tek tuşa (`AltGr`) bastığınızda ekranın altında odak çalmayan şık bir mikrofon çubuğu açılır, konuşmanızı bitirip sustuğunuzda otomatik olarak metne çevirip imlecin bulunduğu yere yazar ve kaybolur.

![Python](https://img.shields.io/badge/Python-3.10+-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%2010%2F11-0078D6?logo=windows&logoColor=white)
![UI](https://img.shields.io/badge/UI-PySide6-41CD52?logo=qt&logoColor=white)
![Providers](https://img.shields.io/badge/API-Groq%20%7C%20Gemini%20%7C%20OpenRouter%20%7C%20Custom-6366f1)

---

## ✨ Özellikler

- **🚀 Çoklu Sağlayıcı & Çevrimdışı (Offline) Yedek Modu:**
  - **Groq** (`whisper-large-v3` & `whisper-large-v3-turbo`) — ultra hızlı ve en yüksek Türkçe doğruluğu
  - **Google Gemini** (`gemini-2.5-flash`, `gemini-2.0-flash`, `gemini-2.5-pro`)
  - **OpenRouter** (`google/gemini-2.5-flash`, `openai/gpt-4o-mini-audio-preview` vb.)
  - **Özel (Custom)** — OpenAI `/audio/transcriptions` uyumlu herhangi bir API veya yerel sunucu
  - **Yerel OpenAI Whisper (Çevrimdışı)** — İnternet kesilirse veya API limiti dolarsa seçtiğiniz yerel OpenAI Whisper modeliyle (`tiny`, `base`, `small`, `medium`, `turbo`, `large-v3`) internetsiz devam eder (Windows'ta `ffmpeg` gerektirmez!).
- **📖 Kişisel Sözlük / Özel Terimler:** Whisper'ın sık yanlış yazdığı özel isimleri, marka/proje adlarını veya kod terimlerini (`Groq`, `PySide6`, `grok -> Groq` şeklinde) ekleyerek %100 doğru yazılmasını sağlayabilirsiniz.
- **⚡ Windows Başlangıçta Otomatik Açılma:** Ayarlar'dan tek tıkla bilgisayar açıldığında arka planda sessizce başlamasını aktif edebilirsiniz.
- **🔑 Çoklu API Anahtarı & Otomatik Yedekleme:** Her sağlayıcı için birden fazla API anahtarı ekleyebilirsiniz. Bir anahtar hız limitine (`429`) takılırsa veya hata verirse otomatik olarak sıradaki anahtara geçer.
- **🎯 Tek Dokunuş Kısayol (`AltGr`) & Susunca Otomatik Kapanma:**
  - `AltGr` tuşuna bir kez basıp konuşun; konuşmayı bitirdiğinizde (varsayılan **1.8 sn** sessizlik sonrası) otomatik durur, çevirir, yazar ve gizlenir.
  - Akıllı `AltGr` algılaması sayesinde `AltGr + Q` (`@`), `AltGr + E` (`€`), `AltGr + 7` (`{`) gibi karakterler bozulmadan çalışmaya devam eder.
- **🧹 Gürültü, Sessizlik & Dolgu Kelime Temizleyici:**
  - 85 Hz yüksek geçiren filtre + spektral dip ses azaltma + otomatik ses seviyesi normalizasyonu.
  - Klasik Whisper sessizlik halüsinasyonlarını (*"Altyazı M.K."*, *"İzlediğiniz için teşekkürler"* vb.) ve `[Müzik]` etiketlerini otomatik ayıklar.
  - İsteğe bağlı **Akıllı Temizleme** ile *"ııı, eee, şey"* gibi dolgu seslerini ve kekelemeleri temizleyip noktalamayı düzeltir.
- **🪟 Odak Çalmayan Yüzen Mikrofon Çubuğu:**
  - Win32 `WS_EX_NOACTIVATE` ile yazmakta olduğunuz pencerenin (Chrome, Word, Discord, WhatsApp, VS Code vb.) odağını bozmaz.
  - Türkçe karakterleri (`ğ, ü, ş, ı, İ, ö, ç`) eksiksiz yapıştırır.
  - Çubuk üzerindeki **`⚙` (Ayarlar)** butonundan kısayolları, mikrofonu, sağlayıcıları ve API anahtarlarını anında değiştirebilirsiniz.

---

## 📦 Kurulum

### ⚡ Hızlı Kurulum (Tek Tıkla `.exe` — Python Gerektirmez)
1. [GitHub Releases](https://github.com/roiscikk/dikte/releases/latest) sayfasından **`Dikte.exe`** dosyasını indirin.
2. Çift tıklayıp çalıştırın — sağ alttan bildirim gelecek ve arka planda hazır bekleyecektir.
3. Yeni sürüm yayınlandığında **otomatik olarak GitHub'dan indirip kendini günceller!**

### 🛠️ Kaynak Koddan Çalıştırma (Geliştiriciler için)

#### 1. Projeyi İndirin
```bash
git clone https://github.com/roiscikk/dikte.git
cd dikte
```

#### 2. Sanal Ortam Oluşturun ve Bağımlılıkları Yükleyin
```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

#### 3. Uygulamayı Başlatın
- **Sessiz başlatma (önerilen, konsol penceresi açmaz):** `Dikte_Baslat.vbs` dosyasına çift tıklayın.
- **Konsol ile başlatma:** `Dikte_Baslat.bat` dosyasına çift tıklayın veya `.\.venv\Scripts\python.exe main.py` çalıştırın.

#### 4. Nuitka ile Kendi `.exe` Dosyanızı Derleme
```powershell
pip install nuitka ordered-set zstandard
python build_nuitka.py
```
Çıktı `dist/Dikte.exe` olarak oluşturulur. Ayrıca `v*` etiketi (ör. `v1.0.0`) push'landığında GitHub Actions otomatik olarak Nuitka ile `Dikte.exe` derleyip Releases sayfasında yayınlar.

İlk açılışta sağ alttaki sistem tepsisindeki mikrofon ikonuna sağ tıklayıp **Ayarlar ve API Sağlayıcıları** bölümünden API anahtarınızı (ör. [Groq Console](https://console.groq.com/keys)) ekleyin.

> **Güvenlik Notu:** Kişisel API anahtarlarınız yalnızca yerel `config.json` dosyasında saklanır ve `.gitignore` ile GitHub'a yüklenmesi engellenmiştir. Örnek yapılandırma için `config.example.json` dosyasına bakabilirsiniz.

---

## ⌨️ Kullanım

| Eylem | Kısayol / Kontrol |
|---|---|
| Dikteyi Başlat | `AltGr` (tek basış) |
| Otomatik Bitir & Yazdır | Konuşmayı bitirip ~1.8 sn susun *(veya tekrar `AltGr` basın)* |
| Kaydı İptal Et | `Esc` veya çubuktaki `×` ikonu |
| Ayarlar / Kısayol / API | Çubuktaki `⚙` ikonu veya sistem tepsisi sağ tık menüsü |
| Çubuğu Taşı | Mikrofon çubuğunu sürükleyip bırakın (konumu hatırlanır) |

---

## 📁 Proje Yapısı

```text
dikte/
├── main.py               # Ana uygulama, sistem tepsisi ve akış kontrolcüsü
├── audio_engine.py       # 16kHz kayıt, canlı ses dalgası, DSP gürültü filtresi ve VAD
├── transcriber.py        # Groq, Google Gemini, OpenRouter ve Custom API istemcisi
├── hotkey_manager.py     # Win32 RegisterHotKey + akıllı AltGr / GetAsyncKeyState
├── text_inserter.py      # Win32 SendInput ile güvenli Türkçe Unicode yapıştırma
├── ui_pill.py            # Odak çalmayan yüzen mikrofon çubuğu (PySide6)
├── ui_settings.py        # Ayarlar, çoklu sağlayıcı / API anahtarı ve geçmiş arayüzü
├── config.py             # Yapılandırma yükleyici / kaydedici
├── config.example.json   # Örnek ayar şablonu (API anahtarsız)
├── Dikte_Baslat.vbs      # Konsolsuz tek tık başlatıcı
├── Dikte_Baslat.bat      # Konsollu başlatıcı
├── requirements.txt      # Python bağımlılıkları
└── .gitignore            # config.json, .venv ve log koruması
```

---

## 🛠️ Gereksinimler

- Windows 10 / 11
- Python 3.10+
- Çalışan bir mikrofon ve internet bağlantısı (Groq, Google Gemini, OpenRouter veya özel sunucu için)

## 📄 Lisans

MIT Lisansı — dilediğiniz gibi kullanabilir, değiştirebilir ve paylaşabilirsiniz.
