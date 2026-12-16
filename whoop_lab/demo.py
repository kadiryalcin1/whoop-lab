"""Sentetik demo verisi: gerçek WHOOP API'sinin JSON biçiminde.

İçine bilinen etkiler gömülüdür, böylece analizlerin bunları bulup bulmadığı test edilebilir:
  - alkol geceleri: HRV -%14, RHR +4, derin uyku -%20
  - geç antrenman (20:00 sonrası): uyku verimliliği -4
  - sıcak geceler (>21°C): verimlilik ve derin uyku düşer
  - toplantı saati: her saat ertesi sabah HRV -1.2 ms
  - Ramazan 2026: bölünmüş uyku, HRV önce düşer sonra toparlanır
"""

from __future__ import annotations

import datetime as dt
import math
import random
import uuid

from . import config, store

TZ = "+03:00"
DAYS = 420
RAMADAN_2026 = (dt.date(2026, 2, 19), dt.date(2026, 3, 19))


def _rng(d: dt.date, salt: str) -> random.Random:
    return random.Random(f"{d.isoformat()}-{salt}")


def demo_night_temp(d: dt.date) -> float:
    """İstanbul benzeri mevsimsel gece sıcaklığı (D akşamı → D+1 sabahı)."""
    doy = d.timetuple().tm_yday
    return round(14 + 9 * math.sin(2 * math.pi * (doy - 110) / 365) + _rng(d, "t").gauss(0, 2), 1)


def demo_meeting_hours(d: dt.date) -> float:
    if d.weekday() >= 5:
        return 0.0
    return round(max(0.0, _rng(d, "m").gauss(3, 1.8)), 1)


def demo_alcohol(d: dt.date) -> bool:
    return _rng(d, "a").random() < (0.35 if d.weekday() in (4, 5) else 0.06)


def demo_weather(start: str, end: str) -> dict[str, dict]:
    s, e = dt.date.fromisoformat(start), dt.date.fromisoformat(end)
    out = {}
    while s <= e:
        out[s.isoformat()] = {"night_temp": demo_night_temp(s), "night_rh": 60 + _rng(s, "h").gauss(0, 10)}
        s += dt.timedelta(days=1)
    return out


def _iso(local_dt: dt.datetime) -> str:
    return (local_dt - dt.timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def _sleep_record(start: dt.datetime, end: dt.datetime, nap: bool, deep_frac: float, eff: float,
                  dist: int, resp: float, perf: float) -> dict:
    in_bed = (end - start).total_seconds() * 1000
    asleep = in_bed * eff / 100
    deep = asleep * deep_frac
    rem = asleep * 0.22
    return {
        "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"sleep-{start.isoformat()}")),
        "user_id": 1, "start": _iso(start), "end": _iso(end), "timezone_offset": TZ,
        "nap": nap, "score_state": "SCORED",
        "score": {
            "stage_summary": {
                "total_in_bed_time_milli": int(in_bed), "total_awake_time_milli": int(in_bed - asleep),
                "total_no_data_time_milli": 0, "total_light_sleep_time_milli": int(asleep - deep - rem),
                "total_slow_wave_sleep_time_milli": int(deep), "total_rem_sleep_time_milli": int(rem),
                "sleep_cycle_count": 4, "disturbance_count": dist,
            },
            "sleep_needed": {"baseline_milli": 27_000_000, "need_from_sleep_debt_milli": 1_200_000,
                             "need_from_recent_strain_milli": 600_000, "need_from_recent_nap_milli": 0},
            "respiratory_rate": round(resp, 1), "sleep_performance_percentage": round(perf),
            "sleep_consistency_percentage": 75, "sleep_efficiency_percentage": round(eff, 1),
        },
    }


def generate(end: dt.date | None = None, days: int = DAYS, extra_effects=None) -> dict[str, list]:
    """`extra_effects(evening_date) -> dict` testler için ek etki enjekte etmeye yarar
    (anahtarlar: hrv_mult, eff_add)."""
    end = end or (dt.date.today() - dt.timedelta(days=1))
    sleeps, recs, cycles, workouts = [], [], [], []
    prev_strain = 11.0
    for i in range(days, 0, -1):
        wake = end - dt.timedelta(days=i - 1)
        eve = wake - dt.timedelta(days=1)
        r = _rng(wake, "x")
        ramadan = RAMADAN_2026[0] <= wake <= RAMADAN_2026[1]
        rday = (wake - RAMADAN_2026[0]).days if ramadan else None

        alcohol = demo_alcohol(eve)
        temp = demo_night_temp(eve)
        meet = demo_meeting_hours(eve)
        late_workout = _rng(eve, "lw").random() < 0.15
        extra = extra_effects(eve) if extra_effects else {}

        bed_h = 23.3 + r.gauss(0, 0.5) + (0.8 if eve.weekday() in (4, 5) else 0) + (0.4 if alcohol else 0)
        sleep_len = 7.4 + r.gauss(0, 0.6) - (0.5 if eve.weekday() in (4, 5) else 0)
        eff = 92 + r.gauss(0, 2.2) - (4 if late_workout else 0) - max(0, temp - 21) * 1.3 + extra.get("eff_add", 0)
        deep_frac = 0.21 + r.gauss(0, 0.02) - max(0, temp - 21) * 0.008 - (0.04 if alcohol else 0)
        resp = 14.6 + r.gauss(0, 0.3) + max(0, temp - 22) * 0.05
        dist = max(2, int(r.gauss(9, 3) + (4 if alcohol else 0)))

        hrv = 64 * (1 - 0.012 * (prev_strain - 11)) * (0.86 if alcohol else 1) * extra.get("hrv_mult", 1)
        hrv -= 1.2 * meet
        rhr = 52 + 0.25 * (prev_strain - 11) + (4 if alcohol else 0) + r.gauss(0, 1.3)

        bed_dt = dt.datetime.combine(eve, dt.time()) + dt.timedelta(hours=bed_h)
        if ramadan:
            hrv -= max(1.5, 7 - rday * 0.2)
            rhr += 3 - rday * 0.06
            bed_dt = dt.datetime.combine(eve, dt.time()) + dt.timedelta(hours=24.3 + r.gauss(0, 0.3))
            sahur = dt.datetime.combine(wake, dt.time(3, 35))
            sleeps.append(_sleep_record(bed_dt, sahur, False, deep_frac, eff - 2, dist + 2, resp, 70))
            nap_s = dt.datetime.combine(wake, dt.time(4, 50)) + dt.timedelta(minutes=r.gauss(0, 10))
            nap_e = nap_s + dt.timedelta(hours=2.8 + r.gauss(0, 0.3))
            sleeps.append(_sleep_record(nap_s, nap_e, True, 0.15, eff - 3, dist, resp, 60))
            main = sleeps[-2]
        else:
            wake_dt = bed_dt + dt.timedelta(hours=sleep_len / (eff / 100))
            perf = min(100, 100 * sleep_len / 8.2 + r.gauss(0, 3))
            sleeps.append(_sleep_record(bed_dt, wake_dt, False, deep_frac, eff, dist, resp, perf))
            main = sleeps[-1]
        hrv = max(18, hrv + r.gauss(0, 5.5))

        perf = main["score"]["sleep_performance_percentage"]
        recovery = max(1, min(99, 52 + 1.6 * (hrv - 60) - 2.2 * (rhr - 52) + 0.35 * (perf - 80) + r.gauss(0, 6)))

        # gün: antrenman ve strain
        workout_today = r.random() < (0.55 if not ramadan else 0.3)
        strain = 7 + r.gauss(0, 1.5)
        if workout_today:
            sport = r.choice(["Running", "Functional Fitness", "Weightlifting", "Soccer", "Cycling"])
            w_strain = max(4, r.gauss(11, 2.5))
            hour = 20.5 if _rng(wake, "lw").random() < 0.15 else r.choice([7, 12.5, 18])
            ws = dt.datetime.combine(wake, dt.time()) + dt.timedelta(hours=hour)
            we = ws + dt.timedelta(minutes=max(20, r.gauss(60, 15)))
            workouts.append({
                "id": str(uuid.uuid5(uuid.NAMESPACE_URL, f"w-{ws.isoformat()}")), "user_id": 1,
                "start": _iso(ws), "end": _iso(we), "timezone_offset": TZ, "sport_name": sport,
                "score_state": "SCORED",
                "score": {"strain": round(w_strain, 1), "average_heart_rate": 140, "max_heart_rate": 178,
                          "kilojoule": round(w_strain * 160), "percent_recorded": 100,
                          "zone_durations": {"zone_zero_milli": 0, "zone_one_milli": 600000,
                                             "zone_two_milli": 1200000, "zone_three_milli": 900000,
                                             "zone_four_milli": 400000, "zone_five_milli": 60000}},
            })
            strain += w_strain * 0.55
        strain = round(min(21, max(3, strain)), 1)

        cycle_id = 10_000 + len(cycles)
        cycles.append({
            "id": cycle_id, "user_id": 1, "start": main["start"], "end": None, "timezone_offset": TZ,
            "score_state": "SCORED",
            "score": {"strain": strain, "kilojoule": round(8500 + strain * 320 + r.gauss(0, 300)),
                      "average_heart_rate": 68, "max_heart_rate": 170},
        })
        recs.append({
            "cycle_id": cycle_id, "sleep_id": main["id"], "user_id": 1,
            "created_at": main["end"], "updated_at": main["end"], "score_state": "SCORED",
            "score": {"user_calibrating": False, "recovery_score": round(recovery),
                      "resting_heart_rate": round(rhr), "hrv_rmssd_milli": round(hrv, 2),
                      "spo2_percentage": round(96 + r.gauss(0, 0.8), 1),
                      "skin_temp_celsius": round(33.6 + r.gauss(0, 0.25), 2)},
        })
        prev_strain = strain
    return {"sleep": sleeps, "recovery": recs, "cycle": cycles, "workout": workouts}


def ensure_demo_data(force: bool = False) -> dict:
    assert config.demo_mode(), "Demo verisi yalnızca WHOOP_LAB_DEMO=1 iken yazılır."
    today = dt.date.today().isoformat()
    if not force and store.get_meta("demo_generated") == today:
        return {"demo": True, "durum": "demo verisi güncel"}
    data = generate()
    counts = {k: store.upsert(k, v) for k, v in data.items()}
    store.set_meta("demo_generated", today)
    store.set_meta("last_sync", dt.datetime.now(dt.timezone.utc).isoformat())
    return {"demo": True, "uretilen_kayit": counts}
