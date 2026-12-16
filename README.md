# whoop-lab

WHOOP verini Claude'a bağlayan kişisel bir MCP sunucusu. WHOOP uygulamasında **olmayan** şeyler yapar:

| Özellik | Ne yapar |
|---|---|
| 🧪 **Deney Laboratuvarı** | "Ekran yasağı HRV'imi artırıyor mu?" gibi soruları randomize kişisel deneyle test eder. Sonuçta güven aralığı ve p değeri verir; WHOOP Journal'ın basit korelasyonu yerine gerçek bir randomizasyon testi kullanır. 8 hazır şablon var. |
| 📅 **Takvim × Toparlanma** | Toplantı yükünün o geceki uykuna ve ertesi sabahki HRV/recovery'ne etkisini ölçer (Claude'un Google Takvim bağlayıcısıyla). |
| 🌡️ **Hava × Uyku** | Gece sıcaklığı ve nemin uyku verimliliği, derin uyku ve solunum hızına etkisi. Senin için en iyi sıcaklık aralığını bulur. |
| 🌙 **Ramazan Modu** | Ramazan öncesi, Ramazan ve sonrası karşılaştırması: HRV/RHR değişimi, sahur yüzünden bölünen uyku, haftalık adaptasyon. |
| 🎁 **Wrapped Kartları** | Spotify Wrapped tarzı, hikâye boyutunda (9:16) paylaşılabilir yıllık ya da 30 günlük özet. |
| 📈 **Trend Raporu** | Son 7 günün kişisel bazından sapması (z-skoru), RHR↑ ile HRV↓ gibi erken uyarılar, haftanın günü desenleri. |

> Tıbbi cihaz ya da tavsiye değildir. WHOOP'un resmi ürünü değildir; WHOOP'un herkese açık Developer API'sini kullanır.

---

## 1. Önce demo ile dene (WHOOP hesabı gerekmez)

**a) `uv` kur** (Python paket yöneticisi):

macOS / Linux:
```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```
Windows (PowerShell):
```powershell
powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
```

**b) Claude Desktop'a ekle.** Claude Desktop → Ayarlar → Developer → *Edit Config*. Açılan `claude_desktop_config.json` dosyasına şunu yaz (`kadiryalcin1` yerine GitHub kullanıcı adın):

```json
{
  "mcpServers": {
    "whoop-lab": {
      "command": "uvx",
      "args": ["--from", "git+https://github.com/kadiryalcin1/whoop-lab", "whoop-lab"],
      "env": { "WHOOP_LAB_DEMO": "1" }
    }
  }
}
```

> macOS'ta "uvx bulunamadı" hatası alırsan `command` alanına tam yolu yaz. Yolu terminalde `which uvx` gösterir (genelde `/Users/<sen>/.local/bin/uvx`).

**c)** Claude Desktop'ı tamamen kapatıp yeniden aç. Sohbette 🔌 araçlar menüsünde `whoop-lab` görünmeli. Şunu sor:

> *"whoop-lab demo verisiyle Ramazan raporumu çıkar ve yorumla."*

---

## 2. Kendi WHOOP verine bağlan

**a) WHOOP geliştirici uygulaması oluştur**
1. https://developer-dashboard.whoop.com adresine WHOOP hesabınla gir ve bir Team, ardından bir **App** oluştur.
2. **Redirect URL:** `http://localhost:8765/callback`
3. **Scopes:** hepsini işaretle: `read:recovery`, `read:cycles`, `read:sleep`, `read:workout`, `read:profile`, `read:body_measurement`. `offline` da açık olsun; token yenileme için gerekli.
4. **Client ID** ve **Client Secret** değerlerini kopyala. Secret'ı kimseyle paylaşma.

**b) Giriş yap ve verini indir** (terminalde, kendi değerlerinle):

macOS / Linux:
```bash
export WHOOP_CLIENT_ID="..." WHOOP_CLIENT_SECRET="..."
```
```bash
uvx --from git+https://github.com/kadiryalcin1/whoop-lab whoop-lab login
```
```bash
uvx --from git+https://github.com/kadiryalcin1/whoop-lab whoop-lab sync
```

Tarayıcı açılır, WHOOP'a izin verirsin, token `~/.whoop-lab/token.json` dosyasına kaydedilir. `sync` 2 yıllık geçmişi indirir.

**c) Claude Desktop ayarını güncelle**: `WHOOP_LAB_DEMO` satırını kaldırıp anahtarları ekle:

```json
"env": { "WHOOP_CLIENT_ID": "...", "WHOOP_CLIENT_SECRET": "..." }
```

Claude Desktop'ı yeniden başlat.

---

## 3. Claude'a sorabileceklerin

- *"Son 90 günümün trend raporunu çıkar. Dikkat etmem gereken bir şey var mı?"*
- *"Ekran şablonuyla 4 haftalık bir deney başlat ve takvimini göster."*
- *"Bu akşam deneyde ne yapmam gerekiyor?"* (her akşam)
- *"Dün akşam deneye uyamadım, işaretle."*
- *"1 numaralı deneyin ara sonucu ne?"*
- *"Google Takvim'imden son 6 ayda her gün kaç saat toplantım olduğunu çıkar ve recovery'mle karşılaştır."* (Claude'da Google Calendar bağlayıcısı açık olmalı)
- *"İstanbul'daki gece sıcaklıkları uykumu nasıl etkiliyor?"*
- *"2026 Ramazan raporumu çıkar."*
- *"2026 Wrapped kartlarımı oluştur."* (dosya `~/.whoop-lab/cikti/` klasörüne kaydedilir)
- *"Şu tarihlerde alkol aldım: … Ertesi sabah HRV'im ne kadar etkilenmiş?"*

## Deneyler nasıl çalışır?

- Akşamlar **çiftler hâlinde rastgele** atanır: her iki günden biri MÜDAHALE, biri KONTROL. Böylece hafta içi/sonu ve zaman trendi dengelenir.
- Etki **ertesi sabah** ölçülür (HRV, recovery, RHR, uyku verimliliği…).
- Analiz önceki günün strain'i, hafta sonu ve zaman trendi için düzeltme yapar. %90 bootstrap güven aralığı ve tasarıma uygun **randomizasyon testi** p değeri verir. Etkiyi netleştirmek için kaç gün daha gerektiğini de söyler.
- Takviye gibi uzun etkili şeyler için haftalık bloklar ve geçiş (washout) günleri kullanılır (`magnezyum` şablonu).
- Uyamadığın akşamları işaretlersen analizden çıkarılır.

## Gizlilik

Tüm veriler **kendi bilgisayarında** (`~/.whoop-lab/`) durur. Hiçbir sunucuya gönderilmez; yalnızca Claude'a, sorduğun soruların cevabı için araç çıktısı olarak gider. Hava analizi için yalnızca şehir/koordinat ve tarih aralığı Open-Meteo'ya gönderilir.

## Geliştirici

```bash
git clone https://github.com/kadiryalcin1/whoop-lab && cd whoop-lab
```
```bash
uv venv && uv pip install -e ".[dev]"
```
```bash
uv run pytest
```

Testler demo verisine bilinen etkiler gömer (ör. alkol → HRV −%14, toplantı saati başına HRV −1.2 ms, Ramazan'da bölünmüş uyku) ve analizlerin bunları doğru bulduğunu doğrular.

## Yol haritası

- [ ] Uzak (remote) MCP connector: herkes claude.ai'den tek tıkla bağlansın
- [ ] Takım/antrenör paneli: birden çok sporcunun günlük durumu
- [ ] Deney sonuçları için paylaşılabilir kart
