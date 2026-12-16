"""MCP sunucusu: Claude'a açılan araçlar."""

from __future__ import annotations

import datetime as dt
import json

from mcp.server.fastmcp import FastMCP

from . import client, config, daily, experiments, insights, store, wrapped

mcp = FastMCP(
    "whoop-lab",
    instructions=(
        "Kullanıcının WHOOP verisine (recovery, HRV, uyku, strain, antrenman) erişim ve WHOOP "
        "uygulamasında olmayan analizler: kişisel deneyler (N-of-1), takvim/hava etkisi, Ramazan "
        "raporu, Wrapped kartları. Veri yerel önbellekte durur; güncel değilse önce `sync` çağır. "
        "Kullanıcıyla Türkçe konuş. Tıbbi teşhis koyma; sonuçları belirsizlikleriyle birlikte, "
        "abartmadan aktar."
    ),
)


AUTO_SYNC_MINUTES = 60


def _ensure_data() -> str | None:
    """Veri yoksa ya da son senkron 1 saatten eskiyse WHOOP'tan yenilerini çeker.
    Ağ hatasında önbellekteki veriyle devam eder ve bir not döndürür."""
    if store.count("sleep") == 0:
        client.sync()
        return None
    if config.demo_mode():
        return None
    last = store.get_meta("last_sync")
    if last:
        age = dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(last)
        if age < dt.timedelta(minutes=AUTO_SYNC_MINUTES):
            return None
    try:
        client.sync()
        return None
    except Exception as e:  # çevrimdışı vb.
        return f"Otomatik güncelleme yapılamadı ({e}); önbellekteki veri kullanıldı."


def _with_note(result: dict, note: str | None) -> dict:
    if note and isinstance(result, dict):
        result = {**result, "guncelleme_notu": note}
    return result


@mcp.tool()
def status() -> dict:
    """Bağlantı ve veri durumu: demo mu, son senkron, kayıt sayıları, veri aralığı."""
    out = {"demo_modu": config.demo_mode(), "son_senkron": store.get_meta("last_sync"),
           "kayitlar": {k: store.count(k) for k in ("sleep", "recovery", "cycle", "workout")}}
    rows = daily.build() if out["kayitlar"]["sleep"] else []
    if rows:
        out["veri_araligi"] = [rows[0]["date"], rows[-1]["date"]]
    prof = store.get_meta("profile")
    if prof:
        p = json.loads(prof)
        out["profil"] = {k: p.get(k) for k in ("first_name", "height_meter", "weight_kilogram", "max_heart_rate")}
    return out


@mcp.tool()
def sync(days: int | None = None) -> dict:
    """WHOOP'tan yeni verileri hemen çeker (diğer araçlar zaten saatte bir kendiliğinden günceller).
    İlk çalıştırmada 2 yıl geriye gider.
    `days` verilirse o kadar gün geriden yeniden çeker."""
    return client.sync(days)


@mcp.tool()
def daily_data(start: str | None = None, end: str | None = None, metrics: list[str] | None = None) -> dict:
    """Gün bazlı tablo (tarih = uyanış günü). Satırda o sabahki recovery/HRV/RHR, önceki gecenin
    uykusu ve o günün strain'i bulunur. `metrics` ile sütun seçilebilir. Tarih biçimi YYYY-AA-GG.
    Varsayılan: son 30 gün."""
    note = _ensure_data()
    rows = daily.build()
    if not start and rows:
        start = (dt.date.fromisoformat(rows[-1]["date"]) - dt.timedelta(days=29)).isoformat()
    rows = daily.filter_range(rows, start, end)
    if metrics:
        rows = [{"date": r["date"], **{m: r.get(m) for m in metrics}} for r in rows]
    else:
        rows = [{k: v for k, v in r.items() if k not in ("sleep_id",)} for r in rows]
    return _with_note({"satir_sayisi": len(rows), "metrik_aciklamalari": daily.METRICS, "satirlar": rows}, note)


@mcp.tool()
def trend_report(days: int = 90) -> dict:
    """Son N günün özeti: son 7 günün kişisel 60 günlük bazdan sapması (z-skoru), erken uyarılar
    (RHR↑ + HRV↓ vb.), haftanın günlerine göre recovery, strain→recovery ilişkisi, yatış düzeni."""
    note = _ensure_data()
    return _with_note(insights.trend_report(days), note)


# ------------------------------------------------------------------ deneyler
@mcp.tool()
def list_experiment_templates() -> dict:
    """Hazır deney şablonları (kafein, alkol, ekran, akşam antrenmanı, yatış saati, akşam yemeği,
    soğuk duş, magnezyum)."""
    return {k: {kk: v.get(kk) for kk in ("name", "intervention", "metric", "secondary")} for k, v in experiments.TEMPLATES.items()}


@mcp.tool()
def create_experiment(
    template: str | None = None,
    name: str | None = None,
    intervention: str | None = None,
    control: str | None = None,
    metric: str | None = None,
    secondary: list[str] | None = None,
    days: int | None = None,
    start_date: str | None = None,
    block_days: int | None = None,
    washout_days: int | None = None,
) -> dict:
    """Randomize kişisel deney oluşturur. Ya bir `template` seç ya da name+intervention ver.
    Akşamlar çiftler hâlinde rastgele MÜDAHALE/KONTROL olarak atanır; etki ertesi sabah ölçülür.
    `metric`: hrv, recovery, rhr, sleep_eff, deep_h, ... (bkz. daily_data metrik açıklamaları).
    Uzun etkili şeyler (takviye) için block_days=7 ve washout_days=2 gibi kullan.
    Dönen takvimi kullanıcıya özetle; her akşam `tonight` ile ne yapacağını söyleyebilirsin."""
    exp = experiments.create(name, intervention, control, metric, secondary, days, start_date, template,
                             block_days, washout_days)
    return {
        "deney_id": exp["id"], "isim": exp["name"], "baslangic": exp["start"], "bitis": exp["end"],
        "ana_metrik": exp["metric"],
        "takvim": [{"tarih": s["date"], "aksam": "MÜDAHALE" if s["arm"] == "A" else "KONTROL"} for s in exp["schedule"]],
        "not": "Takvimi önceden bilmek sorun değil; önemli olan atamaya uymak. Uymadığın akşamları log_experiment_day ile işaretle.",
    }


@mcp.tool()
def tonight(date: str | None = None) -> dict:
    """Aktif deneylerde bu akşam (ya da verilen tarihte) ne yapılacağı."""
    items = experiments.tonight(date)
    return {"gorevler": items} if items else {"gorevler": [], "not": "Bu akşam için aktif deney görevi yok."}


@mcp.tool()
def log_experiment_day(experiment_id: int, date: str, done: bool, note: str | None = None) -> dict:
    """O akşam atanan kola uyuldu mu? Uyulmayan akşamlar analizden çıkarılır."""
    return experiments.log(experiment_id, date, done, note)


@mcp.tool()
def list_experiments() -> dict:
    """Tüm deneyler ve durumları."""
    today = dt.date.today().isoformat()
    return {"deneyler": [
        {"id": e["id"], "isim": e["name"], "metrik": e["metric"], "baslangic": e["start"], "bitis": e["end"],
         "durum": e["status"] if e["end"] >= today else "tamamlandı"}
        for e in experiments.all_experiments()
    ]}


@mcp.tool()
def analyze_experiment(experiment_id: int) -> dict:
    """Deney sonucunu analiz eder: ham ve kovaryat (önceki gün strain, hafta sonu, zaman trendi)
    düzeltmeli fark, %90 bootstrap güven aralığı, tasarıma uygun randomizasyon testi p değeri,
    etkiyi netleştirmek için gereken tahmini gün. Deney bitmeden de ara sonuç verir."""
    note = _ensure_data()
    return _with_note(experiments.analyze(experiment_id), note)


@mcp.tool()
def compare_dates(dates: list[str], metric: str = "hrv") -> dict:
    """Geriye dönük karşılaştırma: verilen akşamlardan (ör. kullanıcının alkol aldığı, geç yediği
    günler) sonraki sabahlar vs diğer sabahlar. Gözlemseldir; nedensellik iddiası için deney öner."""
    note = _ensure_data()
    return _with_note(experiments.compare_dates(dates, metric), note)


# ------------------------------------------------------------------ dış veri
@mcp.tool()
def correlate_daily_values(values: dict[str, float], label: str) -> dict:
    """Günlük herhangi bir değerin o geceki uyku ve ertesi sabah recovery/HRV ile ilişkisi.
    Takvim için: Google Calendar bağlayıcısıyla her gün için toplantı saatini (ya da sayısını)
    hesapla, {"2026-11-03": 4.5, ...} biçiminde ve label="toplantı saati" ile çağır.
    Aynı araç kafein bardağı, adım sayısı, ekran süresi, iş stresi puanı gibi şeyler için de olur."""
    note = _ensure_data()
    return _with_note(insights.correlate_daily_values(values, label), note)


@mcp.tool()
def weather_sleep_analysis(city: str | None = None, latitude: float | None = None,
                           longitude: float | None = None, days: int = 365) -> dict:
    """Gece dış sıcaklığı ve nemin uyku verimliliği, derin uyku, solunum hızı ve HRV üzerindeki etkisi.
    Open-Meteo arşivi kullanılır (ücretsiz, anahtar gerekmez). Şehir adı ya da koordinat ver."""
    note = _ensure_data()
    return _with_note(insights.weather_sleep_analysis(city, latitude, longitude, days), note)


@mcp.tool()
def ramadan_report(year: int | None = None, start: str | None = None, end: str | None = None) -> dict:
    """Ramazan modu: Ramazan öncesi 4 hafta / Ramazan / sonrası 4 hafta karşılaştırması, haftalık
    adaptasyon seyri, sahur yüzünden bölünen uyku oranı. Yıl verilmezse en son Ramazan.
    Tarihler Türkiye (Diyanet) takvimine göre; farklıysa start/end ver."""
    note = _ensure_data()
    return _with_note(insights.ramadan_report(year, start, end), note)


@mcp.tool()
def generate_wrapped(period: str = "yil", year: int | None = None) -> dict:
    """Spotify Wrapped tarzı paylaşılabilir kartlar (HTML dosyası). period: 'yil' ya da '30gun'.
    Dönen dosya yolunu kullanıcıya ver; tarayıcıda açıp ekran görüntüsü alabilir."""
    note = _ensure_data()
    return _with_note(wrapped.generate(period, year), note)


def main():
    if config.demo_mode():
        from . import demo

        demo.ensure_demo_data()
    mcp.run()


if __name__ == "__main__":
    main()
