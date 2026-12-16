"""Bağımlılığı az istatistik yardımcıları (yalnızca numpy).

Yaklaşım: parametrik varsayımlar yerine bootstrap güven aralıkları ve
permütasyon/randomizasyon testleri. Küçük örneklemlerde daha dürüst.
"""

from __future__ import annotations

import math

import numpy as np


def clean(values) -> np.ndarray:
    a = np.array([np.nan if v is None else float(v) for v in values], dtype=float)
    return a[~np.isnan(a)]


def describe(values) -> dict:
    a = clean(values)
    if a.size == 0:
        return {"n": 0}
    return {
        "n": int(a.size),
        "ort": round(float(a.mean()), 2),
        "medyan": round(float(np.median(a)), 2),
        "sd": round(float(a.std(ddof=1)), 2) if a.size > 1 else None,
        "min": round(float(a.min()), 2),
        "max": round(float(a.max()), 2),
    }


def ols(y: np.ndarray, X: np.ndarray) -> np.ndarray:
    beta, *_ = np.linalg.lstsq(X, y, rcond=None)
    return beta


def design(columns: list[np.ndarray]) -> np.ndarray:
    """Sabit terim + verilen sütunlar; sabit (varyanssız) sütunları atar."""
    cols = [np.ones(len(columns[0]))]
    for c in columns:
        if np.nanstd(c) > 1e-9:
            cols.append(c)
    return np.column_stack(cols)


def verdict(ci_low: float, ci_high: float, p: float, p_pos: float) -> str:
    if p < 0.05 and (ci_low > 0 or ci_high < 0):
        return "Güçlü kanıt: etki büyük ihtimalle gerçek."
    if p < 0.15 or p_pos > 0.85 or p_pos < 0.15:
        return "Olası bir etki var ama kesin değil; daha fazla gün topla."
    return "Belirgin bir etki görünmüyor (ya da veri henüz yetersiz)."


def treatment_effect(
    y: np.ndarray,
    treat: np.ndarray,
    covariates: list[np.ndarray] | None = None,
    pairs: np.ndarray | None = None,
    n_iter: int = 4000,
    seed: int = 7,
) -> dict:
    """Müdahalenin (treat=1) y üzerindeki etkisi.

    - ham fark ve kovaryatlarla düzeltilmiş fark (OLS katsayısı)
    - %90 bootstrap güven aralığı
    - randomizasyon testi p değeri: `pairs` verilirse yalnızca çift içi
      yer değiştirme (deney tasarımına birebir uygun), yoksa serbest karıştırma.
    """
    rng = np.random.default_rng(seed)
    y = np.asarray(y, float)
    treat = np.asarray(treat, float)
    covs = [np.asarray(c, float) for c in (covariates or [])]
    X = design([treat] + covs)
    obs = float(ols(y, X)[1])
    raw = float(y[treat == 1].mean() - y[treat == 0].mean())

    boots = np.empty(n_iter)
    n = len(y)
    for i in range(n_iter):
        idx = rng.integers(0, n, n)
        t = treat[idx]
        if t.min() == t.max():
            boots[i] = np.nan
            continue
        boots[i] = ols(y[idx], design([t] + [c[idx] for c in covs]))[1]
    boots = boots[~np.isnan(boots)]

    perm = np.empty(n_iter)
    for i in range(n_iter):
        if pairs is not None:
            t = treat.copy()
            for g in np.unique(pairs):
                m = pairs == g
                if rng.random() < 0.5:
                    t[m] = 1 - t[m]
        else:
            t = rng.permutation(treat)
        perm[i] = ols(y, design([t] + covs))[1]
    p = float((np.sum(np.abs(perm) >= abs(obs)) + 1) / (n_iter + 1))

    lo, hi = np.percentile(boots, [5, 95])
    p_pos = float((boots > 0).mean())
    sd = float(y.std(ddof=1)) if n > 1 else float("nan")
    return {
        "n_mudahale": int(treat.sum()),
        "n_kontrol": int(n - treat.sum()),
        "ort_mudahale": round(float(y[treat == 1].mean()), 2),
        "ort_kontrol": round(float(y[treat == 0].mean()), 2),
        "ham_fark": round(raw, 2),
        "duzeltilmis_fark": round(obs, 2),
        "guven_araligi_90": [round(float(lo), 2), round(float(hi), 2)],
        "p_degeri": round(p, 3),
        "pozitif_olma_olasiligi": round(p_pos, 2),
        "etki_buyuklugu_d": round(obs / sd, 2) if sd and not math.isnan(sd) and sd > 0 else None,
        "yorum": verdict(lo, hi, p, p_pos),
    }


def correlation(x, y, n_iter: int = 4000, seed: int = 11) -> dict:
    """Spearman sıra korelasyonu + permütasyon p değeri."""
    x = np.asarray(x, float)
    y = np.asarray(y, float)
    m = ~(np.isnan(x) | np.isnan(y))
    x, y = x[m], y[m]
    if len(x) < 8 or x.std() == 0 or y.std() == 0:
        return {"n": int(len(x)), "rho": None, "yorum": "Yeterli veri yok."}

    def ranks(a):
        return np.argsort(np.argsort(a)).astype(float)

    rx, ry = ranks(x), ranks(y)
    rho = float(np.corrcoef(rx, ry)[0, 1])
    rng = np.random.default_rng(seed)
    perm = np.array([np.corrcoef(rx, rng.permutation(ry))[0, 1] for _ in range(n_iter)])
    p = float((np.sum(np.abs(perm) >= abs(rho)) + 1) / (n_iter + 1))
    strength = "zayıf" if abs(rho) < 0.2 else "orta" if abs(rho) < 0.4 else "güçlü"
    direction = "pozitif" if rho > 0 else "negatif"
    return {
        "n": int(len(x)),
        "rho": round(rho, 3),
        "p_degeri": round(p, 3),
        "yorum": f"{strength} {direction} ilişki" + ("" if p < 0.05 else " (istatistiksel olarak belirsiz)"),
    }


def adjusted_slope(y, x, covariates: list) -> float | None:
    y = np.asarray(y, float)
    x = np.asarray(x, float)
    covs = [np.asarray(c, float) for c in covariates]
    m = ~np.isnan(y) & ~np.isnan(x)
    for c in covs:
        m &= ~np.isnan(c)
    if m.sum() < 10:
        return None
    return float(ols(y[m], design([x[m]] + [c[m] for c in covs]))[1])


def days_needed(sd: float, effect: float) -> int | None:
    """Kabaca: %80 güçle iki grup karşılaştırması için gereken toplam gün."""
    if not sd or not effect:
        return None
    n_per_group = 2 * ((1.645 + 0.84) * sd / abs(effect)) ** 2
    return int(math.ceil(2 * n_per_group))
