"""'Wrapped' tarzı paylaşılabilir özet kartları (tek dosyalık HTML, 1080x1920 hikâye boyutu)."""

from __future__ import annotations

import datetime as dt
import html
from collections import Counter, defaultdict

import numpy as np

from . import config, daily, stats

MONTHS = ["Oca", "Şub", "Mar", "Nis", "May", "Haz", "Tem", "Ağu", "Eyl", "Eki", "Kas", "Ara"]
WEEKDAYS = ["Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar"]
PIZZA_KJ = 1190  # bir dilim pizza ≈ 285 kcal


def _fmt_h(h: float) -> str:
    h = h % 24
    return f"{int(h):02d}:{int(round((h % 1) * 60)) % 60:02d}"


def compute(period: str = "yil", year: int | None = None, rows: list[dict] | None = None) -> dict:
    rows = rows if rows is not None else daily.build()
    if not rows:
        raise ValueError("Veri yok; önce sync çalıştır.")
    last = dt.date.fromisoformat(rows[-1]["date"])
    if period == "30gun":
        start, end, title = last - dt.timedelta(days=29), last, "Son 30 gün"
    else:
        year = year or last.year
        start, end, title = dt.date(year, 1, 1), dt.date(year, 12, 31), str(year)
    sel = daily.filter_range(rows, start.isoformat(), end.isoformat())
    if len(sel) < 7:
        raise ValueError("Bu dönem için en az 7 günlük veri gerekli.")

    def col(k):
        return np.array([r.get(k) if r.get(k) is not None else np.nan for r in sel], float)

    rec = col("recovery")
    hrv = col("hrv")
    green = int(np.sum(rec >= 67))
    yellow = int(np.sum((rec >= 34) & (rec < 67)))
    red = int(np.sum(rec < 34))

    streak = best_streak = 0
    for v in rec:
        streak = streak + 1 if v >= 67 else 0
        best_streak = max(best_streak, streak)

    def argbest(arr, fn=np.nanargmax):
        if np.all(np.isnan(arr)):
            return None
        return sel[int(fn(arr))]

    best_hrv = argbest(hrv)
    top_strain = argbest(col("day_strain"))
    best_sleep = argbest(col("sleep_perf"))

    sports = Counter()
    sport_min = defaultdict(float)
    for r in sel:
        for s in r.get("sports", []):
            sports[s] += 1
    workout_h = float(np.nansum(col("workout_min"))) / 60

    by_month = defaultdict(list)
    for r in sel:
        if r.get("hrv") is not None:
            by_month[r["date"][:7]].append(r["hrv"])
    monthly_hrv = [(k, float(np.mean(v))) for k, v in sorted(by_month.items())]

    by_wd = defaultdict(list)
    for r in sel:
        if r.get("recovery") is not None:
            by_wd[r["weekday"]].append(r["recovery"])
    wd_means = {k: np.mean(v) for k, v in by_wd.items() if len(v) >= 2}
    best_wd = WEEKDAYS[max(wd_means, key=wd_means.get)] if wd_means else None
    worst_wd = WEEKDAYS[min(wd_means, key=wd_means.get)] if wd_means else None

    bed = stats.clean(col("bedtime"))
    bed_mean = float(bed.mean()) if bed.size else None
    bed_sd_min = float(bed.std(ddof=1) * 60) if bed.size > 1 else None
    if bed_mean is None:
        chrono = "Gizemli"
    elif bed_mean < 23:
        chrono = "Erkenci Kuş"
    elif bed_mean < 24.25:
        chrono = "Dengeli Baykuş"
    else:
        chrono = "Gece Kuşu"
    consistent = bed_sd_min is not None and bed_sd_min < 45
    avg_strain = float(np.nanmean(col("day_strain")))
    avg_rec = float(np.nanmean(rec))
    if avg_strain >= 14 and avg_rec >= 55:
        persona = ("Makine", "Yüksek yük taşıyor ve yine de toparlanıyorsun.")
    elif avg_strain >= 14:
        persona = ("Savaşçı", "Çok yükleniyorsun; toparlanma bazen geride kalıyor.")
    elif avg_rec >= 60:
        persona = ("Zen Ustası", "Dengeli yük, istikrarlı toparlanma.")
    elif consistent:
        persona = ("Saat Gibi", "Ritmin oturmuş; şimdi sıra toparlanmayı yükseltmekte.")
    else:
        persona = ("Gezgin", "Ritim arayışındasın; tutarlılık en büyük kazancın olabilir.")

    kj = float(np.nansum(col("workout_kj")))
    return {
        "baslik": title,
        "aralik": [sel[0]["date"], sel[-1]["date"]],
        "gun": len(sel),
        "toplam_uyku_saat": round(float(np.nansum(col("total_sleep_h"))), 0),
        "ort_uyku_saat": round(float(np.nanmean(col("sleep_h"))), 2),
        "ort_recovery": round(avg_rec, 1),
        "yesil": green, "sari": yellow, "kirmizi": red,
        "en_uzun_yesil_seri": best_streak,
        "en_iyi_hrv": {"tarih": best_hrv["date"], "deger": best_hrv["hrv"]} if best_hrv else None,
        "en_yuksek_strain": {"tarih": top_strain["date"], "deger": top_strain["day_strain"]} if top_strain else None,
        "en_iyi_uyku": {"tarih": best_sleep["date"], "deger": best_sleep["sleep_perf"]} if best_sleep else None,
        "antrenman_saat": round(workout_h, 1),
        "en_sik_spor": sports.most_common(3),
        "toplam_kj": round(kj),
        "pizza_dilimi": int(kj / PIZZA_KJ),
        "aylik_hrv": [(k, round(v, 1)) for k, v in monthly_hrv],
        "en_iyi_gun": best_wd,
        "en_zor_gun": worst_wd,
        "ort_yatis": _fmt_h(bed_mean) if bed_mean is not None else None,
        "yatis_sapma_dk": round(bed_sd_min) if bed_sd_min is not None else None,
        "kronotip": chrono,
        "tutarli": consistent,
        "persona": persona[0],
        "persona_aciklama": persona[1],
    }


def _spark(points: list[tuple[str, float]], w=860, h=520) -> str:
    if len(points) < 2:
        return ""
    vals = [v for _, v in points]
    mid = (min(vals) + max(vals)) / 2
    half = max((max(vals) - min(vals)) / 2, 10)  # küçük dalgalanmaları abartma
    lo, hi = mid - half, mid + half
    span = hi - lo
    xs = [40 + i * (w - 80) / (len(vals) - 1) for i in range(len(vals))]
    ys = [h - 50 - (v - lo) / span * (h - 100) for v in vals]
    path = " ".join(f"{'M' if i == 0 else 'L'}{x:.1f},{y:.1f}" for i, (x, y) in enumerate(zip(xs, ys)))
    labels = "".join(
        f'<text x="{x:.0f}" y="{h - 12}" text-anchor="middle" font-size="30" fill="#ffffffb0">{MONTHS[int(k[5:7]) - 1]}</text>'
        for (k, _), x in zip(points, xs)
    )
    dots = "".join(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="9" fill="#7CFFB2"/>' for x, y in zip(xs, ys))
    ends = (f'<text x="{xs[0]:.0f}" y="{ys[0] - 22:.0f}" text-anchor="middle" font-size="34" font-weight="700" fill="#fff">{vals[0]:.0f}</text>'
            f'<text x="{xs[-1]:.0f}" y="{ys[-1] - 22:.0f}" text-anchor="middle" font-size="34" font-weight="700" fill="#fff">{vals[-1]:.0f}</text>')
    return (f'<svg viewBox="0 0 {w} {h}" width="100%"><path d="{path}" fill="none" stroke="#7CFFB2" '
            f'stroke-width="6" stroke-linejoin="round"/>{dots}{ends}{labels}</svg>')


def render_html(s: dict) -> str:
    e = html.escape
    total = max(1, s["yesil"] + s["sari"] + s["kirmizi"])
    bar = "".join(
        f'<div style="flex:{n};background:{c}"></div>'
        for n, c in ((s["yesil"], "#16EC06"), (s["sari"], "#FFDE00"), (s["kirmizi"], "#FF0026")) if n
    )
    sports = "".join(f"<li>{e(str(n))} <span>{c} kez</span></li>" for n, c in s["en_sik_spor"]) or "<li>Kayıt yok</li>"
    cards = [
        ("#1a1f4b", "#6a3df0", f"""
            <p class="k">whoop-lab Wrapped</p><h1>{e(s['baslik'])}</h1>
            <p class="big">{s['gun']}</p><p class="lbl">gün boyunca bileğindeki veriler</p>
            <p class="big">{int(s['toplam_uyku_saat']):,}</p><p class="lbl">saat uyku</p>""".replace(",", ".")),
        ("#08332a", "#0fa37f", f"""
            <p class="k">Toparlanma</p><h2>Ortalama recovery<br><b>%{s['ort_recovery']}</b></h2>
            <div class="bar">{bar}</div>
            <p class="lbl">{s['yesil']} yeşil · {s['sari']} sarı · {s['kirmizi']} kırmızı gün</p>
            <p class="big">{s['en_uzun_yesil_seri']}</p><p class="lbl">gün üst üste yeşil: en uzun serin</p>
            <p class="lbl">En iyi günün genelde <b>{e(s['en_iyi_gun'] or '-')}</b>, en zoru <b>{e(s['en_zor_gun'] or '-')}</b>.</p>"""),
        ("#1b1b2f", "#e94560", f"""
            <p class="k">Kalp</p><h2>HRV yolculuğun</h2><p class="lbl">Aylık ortalama, ms</p>{_spark(s['aylik_hrv'])}
            <p class="lbl">Zirve: <b>{s['en_iyi_hrv']['deger'] if s['en_iyi_hrv'] else '-'} ms</b>
            ({e(s['en_iyi_hrv']['tarih'] if s['en_iyi_hrv'] else '')})</p>"""),
        ("#2b1406", "#ff7a00", f"""
            <p class="k">Efor</p><h2>{s['antrenman_saat']} saat antrenman</h2><ul>{sports}</ul>
            <p class="lbl">En yüksek strain: <b>{s['en_yuksek_strain']['deger'] if s['en_yuksek_strain'] else '-'}</b>
            ({e(s['en_yuksek_strain']['tarih'] if s['en_yuksek_strain'] else '')})</p>
            <p class="big">🍕 {s['pizza_dilimi']:,}</p><p class="lbl">dilim pizza: antrenmanlarda yaktığın enerji</p>""".replace(",", ".")),
        ("#0b1d3a", "#3a7bd5", f"""
            <p class="k">Uyku kimliğin</p><h1>{e(s['kronotip'])}</h1>
            <p class="lbl">Ortalama yatış <b>{e(s['ort_yatis'] or '-')}</b>, gecelik sapma ±{s['yatis_sapma_dk'] or '-'} dk</p>
            <p class="lbl">{'İstikrarlı bir ritmin var. 👏' if s['tutarli'] else 'Yatış saatini sabitlemek en kolay kazancın olabilir.'}</p>
            <p class="big">{s['ort_uyku_saat']}</p><p class="lbl">saat ortalama gecelik uyku</p>"""),
        ("#111", "#7CFFB2", f"""
            <p class="k">Ve sen…</p><h1>{e(s['persona'])}</h1><p class="lbl">{e(s['persona_aciklama'])}</p>
            <p class="foot">whoop-lab ile oluşturuldu · WHOOP'un resmi ürünü değildir</p>"""),
    ]
    body = "".join(
        f'<section class="card" style="background:linear-gradient(160deg,{a},{b})">{c}</section>' for a, b, c in cards
    )
    return f"""<!DOCTYPE html><html lang="tr"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Wrapped {e(s['baslik'])}</title>
<style>
body{{margin:0;background:#000;font-family:system-ui,-apple-system,"Segoe UI",sans-serif;color:#fff;
display:flex;flex-direction:column;align-items:center;gap:32px;padding:32px 0}}
.card{{width:min(540px,94vw);aspect-ratio:9/16;border-radius:36px;padding:48px 40px;box-sizing:border-box;
display:flex;flex-direction:column;justify-content:center;gap:10px;box-shadow:0 20px 60px #0008}}
.k{{text-transform:uppercase;letter-spacing:.2em;font-size:14px;opacity:.75;margin:0}}
h1{{font-size:56px;margin:0 0 16px;line-height:1.05}} h2{{font-size:36px;margin:0 0 12px;line-height:1.15}}
h2 b{{font-size:72px}} .big{{font-size:76px;font-weight:800;margin:12px 0 0;line-height:1}}
.lbl{{font-size:20px;opacity:.9;margin:4px 0 10px;line-height:1.4}}
.bar{{display:flex;height:28px;border-radius:14px;overflow:hidden;margin:12px 0}}
ul{{list-style:none;padding:0;font-size:26px;margin:8px 0}} li{{margin:6px 0}} li span{{opacity:.6;font-size:18px}}
.foot{{margin-top:auto;font-size:13px;opacity:.6}}
</style></head><body>{body}</body></html>"""


def generate(period: str = "yil", year: int | None = None, rows: list[dict] | None = None) -> dict:
    s = compute(period, year, rows)
    name = f"wrapped-{s['baslik'].replace(' ', '-').lower()}.html"
    path = config.output_dir() / name
    path.write_text(render_html(s), encoding="utf-8")
    return {"dosya": str(path), "ozet": s,
            "ipucu": "Dosyayı tarayıcıda aç; her kart telefon hikâyesi oranında (9:16), ekran görüntüsü alıp paylaşabilirsin."}
