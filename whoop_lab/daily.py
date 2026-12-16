"""Ham WHOOP kayıtlarından gün bazlı tablo.

Her satır bir "uyanış günü"dür (ana uykunun bittiği yerel tarih):
  - o sabahki recovery/HRV/RHR,
  - bir önceki geceki uyku,
  - o gün biriken strain (recovery'nin bağlı olduğu cycle).
"Gece D" (D akşamı yatılan) → D+1 satırının uyku/recovery değerleri.
"""

from __future__ import annotations

import datetime as dt
from collections import defaultdict

from . import store

MS_H = 3_600_000

METRICS = {
    "recovery": "Recovery skoru (%)",
    "hrv": "HRV (ms, RMSSD)",
    "rhr": "Dinlenme nabzı (bpm)",
    "spo2": "SpO2 (%)",
    "skin_temp": "Cilt sıcaklığı (°C)",
    "resp_rate": "Solunum hızı (nefes/dk)",
    "sleep_perf": "Uyku performansı (%)",
    "sleep_eff": "Uyku verimliliği (%)",
    "sleep_consistency": "Uyku tutarlılığı (%)",
    "sleep_h": "Uyku süresi (saat, ana uyku)",
    "total_sleep_h": "Toplam uyku (saat, şekerlemeler dahil)",
    "deep_h": "Derin uyku (saat)",
    "rem_h": "REM (saat)",
    "deep_pct": "Derin uyku oranı (%)",
    "rem_pct": "REM oranı (%)",
    "disturbances": "Uyku bölünmesi (adet)",
    "bedtime": "Yatış saati (24+ = gece yarısından sonra)",
    "wake_time": "Uyanış saati",
    "day_strain": "Günlük strain",
    "kilojoule": "Günlük enerji (kJ)",
    "workout_min": "Antrenman süresi (dk)",
}


def parse_time(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def parse_offset(off: str | None) -> dt.timedelta:
    if not off:
        return dt.timedelta(0)
    sign = -1 if off.startswith("-") else 1
    hh, mm = off.lstrip("+-").split(":")[:2]
    return sign * dt.timedelta(hours=int(hh), minutes=int(mm))


def local(s: str, off: str | None) -> dt.datetime:
    return (parse_time(s) + parse_offset(off)).replace(tzinfo=None)


def _hour(t: dt.datetime, evening: bool) -> float:
    h = t.hour + t.minute / 60
    if evening and h < 15:  # gece yarısından sonra yatış → 24+
        h += 24
    return round(h, 2)


def build(sleeps=None, recoveries=None, cycles=None, workouts=None) -> list[dict]:
    sleeps = store.load("sleep") if sleeps is None else sleeps
    recoveries = store.load("recovery") if recoveries is None else recoveries
    cycles = store.load("cycle") if cycles is None else cycles
    workouts = store.load("workout") if workouts is None else workouts

    rec_by_sleep = {str(r.get("sleep_id")): r for r in recoveries if r.get("score_state") == "SCORED"}
    cyc_by_id = {str(c["id"]): c for c in cycles}

    episodes: dict[dt.date, list[dict]] = defaultdict(list)
    for s in sleeps:
        if s.get("score_state") != "SCORED" or not s.get("end"):
            continue
        episodes[local(s["end"], s.get("timezone_offset")).date()].append(s)

    wk: dict[dt.date, list[dict]] = defaultdict(list)
    for w in workouts:
        if w.get("score_state") == "SCORED":
            wk[local(w["start"], w.get("timezone_offset")).date()].append(w)

    rows = []
    for day in sorted(episodes):
        eps = episodes[day]
        mains = [s for s in eps if not s.get("nap")]
        if not mains:
            continue
        main = max(mains, key=lambda s: parse_time(s["end"]) - parse_time(s["start"]))
        sc = main.get("score") or {}
        st = sc.get("stage_summary") or {}
        need = sc.get("sleep_needed") or {}
        light, deep, rem = (
            st.get("total_light_sleep_time_milli", 0),
            st.get("total_slow_wave_sleep_time_milli", 0),
            st.get("total_rem_sleep_time_milli", 0),
        )
        asleep = light + deep + rem
        total = sum(
            sum((e.get("score") or {}).get("stage_summary", {}).get(k, 0) for k in
                ("total_light_sleep_time_milli", "total_slow_wave_sleep_time_milli", "total_rem_sleep_time_milli"))
            for e in eps
        )
        off = main.get("timezone_offset")
        row = {
            "date": day.isoformat(),
            "weekday": day.weekday(),
            "sleep_h": round(asleep / MS_H, 2),
            "total_sleep_h": round(total / MS_H, 2),
            "sleep_episodes": len(eps),
            "deep_h": round(deep / MS_H, 2),
            "rem_h": round(rem / MS_H, 2),
            "deep_pct": round(100 * deep / asleep, 1) if asleep else None,
            "rem_pct": round(100 * rem / asleep, 1) if asleep else None,
            "awake_h": round(st.get("total_awake_time_milli", 0) / MS_H, 2),
            "disturbances": st.get("disturbance_count"),
            "sleep_need_h": round(sum(v or 0 for v in need.values()) / MS_H, 2) if need else None,
            "sleep_perf": sc.get("sleep_performance_percentage"),
            "sleep_eff": sc.get("sleep_efficiency_percentage"),
            "sleep_consistency": sc.get("sleep_consistency_percentage"),
            "resp_rate": sc.get("respiratory_rate"),
            "bedtime": _hour(local(main["start"], off), evening=True),
            "wake_time": _hour(local(main["end"], off), evening=False),
            "sleep_id": str(main.get("id")),
        }
        rec = rec_by_sleep.get(str(main.get("id")))
        if rec:
            rs = rec.get("score") or {}
            row.update(
                recovery=rs.get("recovery_score"),
                hrv=round(rs["hrv_rmssd_milli"], 1) if rs.get("hrv_rmssd_milli") is not None else None,
                rhr=rs.get("resting_heart_rate"),
                spo2=rs.get("spo2_percentage"),
                skin_temp=rs.get("skin_temp_celsius"),
                calibrating=rs.get("user_calibrating"),
            )
            cyc = cyc_by_id.get(str(rec.get("cycle_id")))
            if cyc and cyc.get("score_state") == "SCORED":
                cs = cyc.get("score") or {}
                row.update(day_strain=cs.get("strain"), kilojoule=cs.get("kilojoule"))
        ws = wk.get(day, [])
        row["workouts"] = len(ws)
        row["workout_min"] = round(
            sum((parse_time(w["end"]) - parse_time(w["start"])).total_seconds() / 60 for w in ws), 1
        )
        row["workout_kj"] = round(sum((w.get("score") or {}).get("kilojoule") or 0 for w in ws))
        row["workout_strain"] = round(sum((w.get("score") or {}).get("strain", 0) for w in ws), 1)
        row["sports"] = sorted({w.get("sport_name") or str(w.get("sport_id")) for w in ws})
        row["last_workout_hour"] = (
            max(_hour(local(w["start"], w.get("timezone_offset")), evening=False) for w in ws) if ws else None
        )
        rows.append(row)

    # bir önceki günün strain'i (bu gecenin uykusundan önceki gün)
    by_date = {r["date"]: r for r in rows}
    for r in rows:
        prev = (dt.date.fromisoformat(r["date"]) - dt.timedelta(days=1)).isoformat()
        r["prev_strain"] = by_date.get(prev, {}).get("day_strain")
    return rows


def index(rows: list[dict]) -> dict[str, dict]:
    return {r["date"]: r for r in rows}


def night_outcome(rows_by_date: dict[str, dict], evening: str) -> dict | None:
    """D akşamı yapılan bir şeyin etkisini gösteren satır (D+1 sabahı)."""
    nxt = (dt.date.fromisoformat(evening) + dt.timedelta(days=1)).isoformat()
    return rows_by_date.get(nxt)


def filter_range(rows: list[dict], start: str | None = None, end: str | None = None) -> list[dict]:
    return [r for r in rows if (not start or r["date"] >= start) and (not end or r["date"] <= end)]
