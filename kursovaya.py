import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
import time
import json
import os
import math
import statistics
from datetime import datetime
from collections import defaultdict
from difflib import SequenceMatcher

# ============================================================
# 1. ДАННЫЕ И КОНСТАНТЫ
# ============================================================
TEXTS = [
    "Быстрая коричневая лиса перепрыгнула через ленивую собаку и побежала дальше по лесной тропинке навстречу новому дню.",
    "Программирование это искусство создания инструкций для компьютера которые позволяют решать сложные задачи эффективно и элегантно.",
    "В современном мире технологии развиваются с невероятной скоростью меняя наш образ жизни работу и способы общения между людьми.",
    "Клавиатурный почерк уникален как отпечатки пальцев каждый человек печатает со своей собственной скоростью и ритмом нажатий.",
    "Исследование поведенческой биометрии открывает новые возможности для систем безопасности позволяя идентифицировать пользователей по их манере работы.",
]

DATA_FILE = "keystroke_profiles.json"

MODIFIERS = {
    "shift_l", "shift_r", "control_l", "control_r",
    "alt_l", "alt_r", "caps_lock", "win_l", "win_r",
    "super_l", "super_r",
}

# физическая QWERTY-раскладка для моторных метрик
RU_TO_EN = str.maketrans(
    "ёйцукенгшщзхъфывапролджэячсмитьбю.",
    "`qwertyuiop[]asdfghjkl;'zxcvbnm,./",
)
LEFT_KEYS = set("`12345qwertasdfgzxcvb")
RIGHT_KEYS = set("67890-=yuiop[]\\hjkl;'nm,./")
FINGER_GROUPS = [
    set("`1qaz"), set("2wsx"), set("3edc"), set("45rfvtgb"),
    set("67yhnujm"), set("8ik,"), set("9ol."), set("0p;/-=[]'\\"),
]


# ============================================================
# 2. ПРОФИЛЬ
# ============================================================
class Profile:
    def __init__(self, name):
        self.name = name
        self.sessions = []

    def add_session(self, text, events):
        self.sessions.append({
            "text": text,
            "events": events,
            "timestamp": datetime.now().isoformat(),
        })

    def to_dict(self):
        return {"name": self.name, "sessions": self.sessions}

    @classmethod
    def from_dict(cls, data):
        p = cls(data["name"])
        p.sessions = data["sessions"]
        return p


# ============================================================
# 3. УТИЛИТЫ АНАЛИЗА
# ============================================================
def safe_mean(v, d=0.0):
    return statistics.mean(v) if v else d

def safe_std(v, d=0.0):
    return statistics.stdev(v) if len(v) > 1 else d

def percentile(v, p):
    if not v:
        return 0.0
    v = sorted(v)
    if len(v) == 1:
        return v[0]
    k = (len(v) - 1) * p
    f, c = math.floor(k), math.ceil(k)
    if f == c:
        return v[int(k)]
    return v[f] * (c - k) + v[c] * (k - f)

def robust_stats(values):
    if not values:
        return {}
    mean = statistics.mean(values)
    std = safe_std(values)
    p25 = percentile(values, 0.25)
    p75 = percentile(values, 0.75)
    return {
        "mean": mean, "median": statistics.median(values), "std": std,
        "min": min(values), "max": max(values),
        "p10": percentile(values, 0.10), "p25": p25,
        "p75": p75, "p90": percentile(values, 0.90),
        "iqr": p75 - p25,
        "cv": std / abs(mean) if abs(mean) > 1e-9 else 0.0,
    }

def normalize_key(ev):
    key = ev.get("key", "")
    if key == " " or key == "space":
        return "space"
    if not key:
        key = ev.get("char") or ev.get("keysym") or ""
    kl = str(key).lower()
    if kl in ("backspace", "delete", "return", "enter", "tab", "escape"):
        return kl
    return kl if len(str(key)) == 1 else kl

def is_modifier(ev):
    if ev.get("is_modifier"):
        return True
    s = str(ev.get("keysym", "")).lower()
    return s in MODIFIERS

def key_class(k):
    if k in MODIFIERS:
        return "modifier"
    if k == "space":
        return "space"
    if k in ("backspace", "delete"):
        return k
    if k in ("return", "enter"):
        return "enter"
    if len(k) == 1 and k.isdigit():
        return "digit"
    if len(k) == 1 and k.isalpha():
        return "letter"
    if len(k) == 1 and not k.isalnum():
        return "punct"
    return "other"

def physical_key(k):
    if k == "space":
        return "space"
    return k.lower().translate(RU_TO_EN) if len(k) == 1 else k

def hand_of(k):
    p = physical_key(k)
    if p in LEFT_KEYS:
        return "left"
    if p in RIGHT_KEYS:
        return "right"
    return None

def finger_of(k):
    p = physical_key(k)
    for i, g in enumerate(FINGER_GROUPS):
        if p in g:
            return i
    return None

def lag1_autocorr(v):
    if len(v) < 3:
        return 0.0
    x, y = v[:-1], v[1:]
    mx, my = statistics.mean(x), statistics.mean(y)
    num = sum((a - mx) * (b - my) for a, b in zip(x, y))
    dx = sum((a - mx) ** 2 for a in x)
    dy = sum((b - my) ** 2 for b in y)
    if dx <= 1e-12 or dy <= 1e-12:
        return 0.0
    return max(-1.0, min(1.0, num / math.sqrt(dx * dy)))

def timing_entropy(v):
    if not v:
        return 0.0
    bins = [0.05, 0.08, 0.12, 0.18, 0.25, 0.40, 0.70, 1.20, float("inf")]
    counts = [0] * len(bins)
    for x in v:
        for i, e in enumerate(bins):
            if x <= e:
                counts[i] += 1
                break
    total = sum(counts)
    h = 0.0
    for c in counts:
        if c > 0:
            p = c / total
            h -= p * math.log(p)
    return h / math.log(len(bins))

def burst_stats(iki, thr=0.50):
    if not iki:
        return 0.0, 0.0, 0.0
    bursts, cur = [], 1
    for v in iki:
        if v <= thr:
            cur += 1
        else:
            bursts.append(cur)
            cur = 1
    bursts.append(cur)
    return safe_mean(bursts), safe_std(bursts), max(bursts)

def correction_bursts(keys):
    bursts, cur = [], 0
    for k in keys:
        if k in ("backspace", "delete"):
            cur += 1
        else:
            if cur > 0:
                bursts.append(cur)
                cur = 0
    if cur > 0:
        bursts.append(cur)
    return bursts

def vector_from_values(d):
    return {k: {"mean": statistics.mean(v), "n": len(v)} for k, v in d.items() if v}


# ============================================================
# 4. ГЛАВНЫЙ АНАЛИЗ СЕССИИ
# ============================================================
def analyze_events(events):
    events = sorted(
        [e for e in events if "press_time" in e and "release_time" in e],
        key=lambda e: e["press_time"],
    )
    typed = [e for e in events if not is_modifier(e)]
    mods = [e for e in events if is_modifier(e)]
    keys = [normalize_key(e) for e in typed]

    res = {"n_events": len(events), "n_typed": len(typed),
           "n_modifiers": len(mods), "_vectors": {}}
    if not typed:
        return res

    # dwell
    dw = [e["release_time"] - e["press_time"] for e in typed
          if 0 < (e["release_time"] - e["press_time"]) < 3.0]
    for n, v in robust_stats(dw).items():
        res[f"dwell_{n}"] = v
    res["dwell_q1"] = res.get("dwell_p25", 0.0)
    res["dwell_q3"] = res.get("dwell_p75", 0.0)

    # flight / iki
    fl, ik = [], []
    for i in range(1, len(typed)):
        f = typed[i]["press_time"] - typed[i - 1]["release_time"]
        k = typed[i]["press_time"] - typed[i - 1]["press_time"]
        if -2.0 < f < 5.0:
            fl.append(f)
        if 0 < k < 10.0:
            ik.append(k)
    for n, v in robust_stats(fl).items():
        res[f"flight_{n}"] = v
    for n, v in robust_stats(ik).items():
        res[f"iki_{n}"] = v
    res["flight_q1"] = res.get("flight_p25", 0.0)
    res["flight_q3"] = res.get("flight_p75", 0.0)

    # скорость
    tot = typed[-1]["release_time"] - typed[0]["press_time"]
    res["total_time"] = tot
    res["chars_per_min"] = len(typed) / (tot / 60) if tot > 0 else 0.0
    active = [v for v in ik if v <= 0.70]
    at = sum(active)
    res["active_time"] = at
    res["active_cpm"] = len(typed) / (at / 60) if at > 0 else 0.0

    # rollover
    neg = [v for v in fl if v < 0]
    res["negative_flight_rate"] = len(neg) / len(fl) if fl else 0.0
    res["overlap_mean"] = safe_mean([abs(v) for v in neg])

    # длинные паузы
    res["long_pause_rate"] = sum(1 for v in ik if v > 0.70) / len(ik) if ik else 0.0
    res["very_long_pause_rate"] = sum(1 for v in ik if v > 2.0) / len(ik) if ik else 0.0

    # паузы после пробела / пунктуации
    pa, pp = [], []
    for i in range(len(keys) - 1):
        if i < len(ik):
            if keys[i] == "space":
                pa.append(ik[i])
            elif key_class(keys[i]) == "punct":
                pp.append(ik[i])
    res["pause_after_space_mean"] = safe_mean(pa)
    res["pause_after_punct_mean"] = safe_mean(pp)

    # пробел и залипания
    sd = [e["release_time"] - e["press_time"] for e, k in zip(typed, keys)
          if k == "space" and 0 < (e["release_time"] - e["press_time"]) < 3.0]
    res["space_dwell_mean"] = safe_mean(sd)
    res["long_hold_rate"] = sum(1 for d in dw if d > 0.30) / len(dw) if dw else 0.0

    # ошибки
    bc, dc = keys.count("backspace"), keys.count("delete")
    res["backspace_rate"] = bc / len(keys) if keys else 0.0
    res["delete_rate"] = dc / len(keys) if keys else 0.0
    cb = correction_bursts(keys)
    res["correction_burst_mean"] = safe_mean(cb)
    res["correction_burst_max"] = max(cb) if cb else 0.0

    # ритм
    res["iki_entropy"] = timing_entropy(ik)
    res["iki_lag1_autocorr"] = lag1_autocorr(ik)
    res["dwell_lag1_autocorr"] = lag1_autocorr(dw)
    bm, bs, bx = burst_stats(ik)
    res["burst_len_mean"], res["burst_len_std"], res["burst_len_max"] = bm, bs, bx

    # руки / пальцы
    lk = [k for k in keys if key_class(k) == "letter"]
    hs = [hand_of(k) for k in lk]
    hs = [h for h in hs if h]
    if len(hs) >= 2:
        res["hand_alternation_rate"] = sum(1 for i in range(1, len(hs)) if hs[i] != hs[i - 1]) / (len(hs) - 1)
        res["left_key_rate"] = sum(1 for h in hs if h == "left") / len(hs)
    else:
        res["hand_alternation_rate"] = 0.0
        res["left_key_rate"] = 0.0
    fg = [finger_of(k) for k in lk]
    fg = [f for f in fg if f is not None]
    res["same_finger_rate"] = (sum(1 for i in range(1, len(fg)) if fg[i] == fg[i - 1]) / (len(fg) - 1)) if len(fg) >= 2 else 0.0

    # shift
    sh = [e for e in mods if "shift" in str(e.get("keysym", "")).lower()]
    lsh = sum(1 for e in sh if "shift_l" in str(e.get("keysym", "")).lower())
    pr = sum(1 for k in keys if key_class(k) in ("letter", "digit", "punct", "space"))
    res["shift_usage_rate"] = len(sh) / pr if pr else 0.0
    res["shift_left_rate"] = lsh / len(sh) if sh else 0.0

    # векторы
    dk, ia, di, df = (defaultdict(list) for _ in range(4))
    for i, (e, k) in enumerate(zip(typed, keys)):
        if key_class(k) in ("letter", "digit", "punct", "space"):
            d = e["release_time"] - e["press_time"]
            if 0 < d < 3.0:
                dk[k].append(d)
        if i < len(keys) - 1:
            pair = f"{k}>{keys[i + 1]}"
            if i < len(ik):
                ia[k].append(ik[i])
                di[pair].append(ik[i])
            if i < len(fl):
                df[pair].append(fl[i])
    res["_vectors"] = {
        "dwell_by_key": vector_from_values(dk),
        "iki_after_key": vector_from_values(ia),
        "digraph_iki": vector_from_values(di),
        "digraph_flight": vector_from_values(df),
    }
    return res


# ============================================================
# 5. АГРЕГАЦИЯ ПО ПРОФИЛЮ
# ============================================================
def merge_vectors(vs):
    m = {}
    for v in vs:
        for name, items in v.items():
            m.setdefault(name, {})
            for k, d in items.items():
                m[name].setdefault(k, {"sum": 0.0, "n": 0})
                m[name][k]["sum"] += d["mean"] * d["n"]
                m[name][k]["n"] += d["n"]
    out = {}
    for name, items in m.items():
        out[name] = {k: {"mean": d["sum"] / d["n"], "n": d["n"]}
                     for k, d in items.items() if d["n"] > 0}
    return out

def aggregate_metrics(ms):
    if not ms:
        return {"_vectors": {}}
    res, num, vecs = {}, defaultdict(list), []
    for m in ms:
        for k, v in m.items():
            if k == "_vectors":
                vecs.append(v)
            elif isinstance(v, (int, float)):
                num[k].append(v)
    for k, v in num.items():
        res[k] = statistics.mean(v)
    res["_vectors"] = merge_vectors(vecs)
    return res

def profile_metrics(p):
    return aggregate_metrics([analyze_events(s["events"]) for s in p.sessions])


# ============================================================
# 6. СХОДСТВО МЕТРИК
# ============================================================
def sim_ratio(t, a, tol):
    if t is None or a is None:
        return None
    if abs(t) < 1e-6 and abs(a) < 1e-6:
        return 1.0
    if t <= 1e-6 or a <= 1e-6:
        return 0.0
    return math.exp(-0.5 * (abs(math.log(a / t)) / tol) ** 2)

def sim_abs(t, a, tol):
    if t is None or a is None:
        return None
    return math.exp(-0.5 * (abs(a - t) / tol) ** 2)

def vec_sim(t, a, tol=0.45):
    if not t or not a:
        return None
    common = set(t) & set(a)
    if not common:
        return 0.0
    ws, wt, cov = 0.0, 0.0, 0.0
    ttotal = sum(v["n"] for v in t.values())
    for k in common:
        s = sim_ratio(t[k]["mean"], a[k]["mean"], tol)
        if s is None:
            continue
        w = min(math.sqrt(min(t[k]["n"], a[k]["n"])), 4.0)
        ws += s * w
        wt += w
        cov += min(t[k]["n"], a[k]["n"])
    if wt <= 0:
        return 0.0
    cover = cov / ttotal if ttotal else 0.0
    return (ws / wt) * (0.60 + 0.40 * min(1.0, cover))

def timing_seq(events):
    ev = sorted([e for e in events if not is_modifier(e)], key=lambda e: e["press_time"])
    keys = [normalize_key(e) for e in ev]
    seq = []
    for i, e in enumerate(ev):
        d = e["release_time"] - e["press_time"]
        k = (ev[i + 1]["press_time"] - e["press_time"]) if i < len(ev) - 1 else 0.0
        seq.append((max(0.001, d), max(0.001, k)))
    return keys, seq

def dtw(s1, s2):
    n, m = len(s1), len(s2)
    if n == 0 or m == 0:
        return 999.0
    dp = [[float("inf")] * (m + 1) for _ in range(n + 1)]
    dp[0][0] = 0.0
    eps = 0.02
    for i in range(1, n + 1):
        for j in range(1, m + 1):
            d1, k1 = s1[i - 1]
            d2, k2 = s2[j - 1]
            cost = min(3.0, (abs(math.log((d1 + eps) / (d2 + eps))) +
                             abs(math.log((k1 + eps) / (k2 + eps)))) / 2)
            dp[i][j] = cost + min(dp[i - 1][j], dp[i][j - 1], dp[i - 1][j - 1])
    return dp[n][m] / ((n + m) / 2)

def seq_sim(target, attempt_events, text):
    same = [s for s in target.sessions if s.get("text") == text]
    if not same:
        return None
    ak, aq = timing_seq(attempt_events)
    if not aq:
        return None
    scores = []
    for s in same:
        tk, tq = timing_seq(s["events"])
        if not tq:
            continue
        ks = SequenceMatcher(None, tk, ak).ratio()
        ts = math.exp(-0.5 * (dtw(tq, aq) / 0.55) ** 2)
        f = 0.5 * ks + 0.5 * ts
        if ks < 0.80:
            f *= 0.70
        scores.append(f)
    if not scores:
        return None
    scores.sort(reverse=True)
    return statistics.mean(scores[:3])


# ============================================================
# 7. ВЕСА (методология)
# ============================================================
SCALAR = [
    ("Общая скорость", "chars_per_min", 4, "ratio", 0.35),
    ("Общая скорость", "active_cpm", 3, "ratio", 0.40),
    ("Общая скорость", "iki_median", 3, "ratio", 0.35),
    ("Удержание клавиш", "dwell_median", 4, "ratio", 0.35),
    ("Удержание клавиш", "dwell_iqr", 3, "ratio", 0.55),
    ("Удержание клавиш", "dwell_cv", 3, "abs", 0.35),
    ("Удержание клавиш", "space_dwell_mean", 2, "ratio", 0.50),
    ("Удержание клавиш", "long_hold_rate", 3, "abs", 0.08),
    ("Межклавишные переходы", "flight_median", 4, "ratio", 0.40),
    ("Межклавишные переходы", "flight_iqr", 3, "ratio", 0.60),
    ("Межклавишные переходы", "flight_cv", 3, "abs", 0.50),
    ("Межклавишные переходы", "long_pause_rate", 3, "abs", 0.08),
    ("Межклавишные переходы", "pause_after_space_mean", 3, "ratio", 0.55),
    ("Межклавишные переходы", "negative_flight_rate", 4, "abs", 0.10),
    ("Ошибки и исправления", "backspace_rate", 4, "abs", 0.06),
    ("Ошибки и исправления", "delete_rate", 1, "abs", 0.04),
    ("Ошибки и исправления", "correction_burst_mean", 3, "ratio", 0.70),
    ("Моторные особенности", "hand_alternation_rate", 4, "abs", 0.15),
    ("Моторные особенности", "same_finger_rate", 3, "abs", 0.15),
    ("Моторные особенности", "left_key_rate", 2, "abs", 0.15),
    ("Моторные особенности", "shift_usage_rate", 1, "abs", 0.08),
    ("Моторные особенности", "shift_left_rate", 2, "abs", 0.20),
    ("Структура ритма", "iki_entropy", 3, "abs", 0.20),
    ("Структура ритма", "iki_lag1_autocorr", 3, "abs", 0.35),
    ("Структура ритма", "burst_len_mean", 2, "ratio", 0.55),
    ("Структура ритма", "burst_len_std", 2, "ratio", 0.70),
]
VECTOR = [
    ("Личные последовательности", "dwell_by_key", 5, 0.45),
    ("Личные последовательности", "iki_after_key", 5, 0.50),
    ("Личные последовательности", "digraph_iki", 7, 0.55),
]
SEQ_WEIGHT = 8


# ============================================================
# 8. СРАВНЕНИЕ С ОТЧЁТОМ
# ============================================================
def fmt(key, v):
    if v is None:
        return "—"
    if isinstance(v, str):
        return v
    if "rate" in key or key.endswith("_cv") or "entropy" in key or "autocorr" in key:
        return f"{v:.3f}"
    if "cpm" in key:
        return f"{v:.1f} зн/мин"
    if any(x in key for x in ["mean", "median", "std", "iqr", "min", "max", "p10", "p25", "p75", "p90"]):
        return f"{v * 1000:.1f} мс"
    return f"{v:.3f}"

def compare_detailed(target, attempt, text=None):
    tm = profile_metrics(target)
    am = aggregate_metrics([analyze_events(s["events"]) for s in attempt.sessions])

    ws, aw = 0.0, 0.0
    gw, gwt, details = defaultdict(float), defaultdict(float), []

    for grp, k, w, kind, tol in SCALAR:
        t, a = tm.get(k), am.get(k)
        if t is None or a is None:
            continue
        s = sim_ratio(t, a, tol) if kind == "ratio" else sim_abs(t, a, tol)
        if s is None:
            continue
        ws += w * s
        aw += w
        gw[grp] += w * s
        gwt[grp] += w
        details.append({"group": grp, "metric": k, "weight": w,
                        "target": t, "attempt": a, "similarity": s,
                        "loss": w * (1 - s)})

    tv, av = tm.get("_vectors", {}), am.get("_vectors", {})
    for grp, vn, w, tol in VECTOR:
        s = vec_sim(tv.get(vn, {}), av.get(vn, {}), tol)
        if s is None:
            continue
        ws += w * s
        aw += w
        gw[grp] += w * s
        gwt[grp] += w
        details.append({"group": grp, "metric": vn, "weight": w,
                        "target": "вектор", "attempt": "вектор",
                        "similarity": s, "loss": w * (1 - s)})

    if text and attempt.sessions:
        s = seq_sim(target, attempt.sessions[-1]["events"], text)
        if s is not None:
            ws += SEQ_WEIGHT * s
            aw += SEQ_WEIGHT
            gw["Личные последовательности"] += SEQ_WEIGHT * s
            gwt["Личные последовательности"] += SEQ_WEIGHT
            details.append({"group": "Личные последовательности",
                            "metric": "sequence_similarity", "weight": SEQ_WEIGHT,
                            "target": "последовательность", "attempt": "последовательность",
                            "similarity": s, "loss": SEQ_WEIGHT * (1 - s)})

    score = 100 * ws / aw if aw else 0.0
    gsc = {g: 100 * gw[g] / gwt[g] if gwt[g] else 0.0 for g in gwt}
    conf = (min(1.0, len(target.sessions) / 3.0)
            * min(1.0, sum(am.get("n_typed", 0) for _ in [0]) / 120.0)
            * min(1.0, aw / 75.0))
    crit = gsc.get("Личные последовательности", 100) >= 65 and gsc.get("Межклавишные переходы", 100) >= 60

    if score >= 85 and conf >= 0.60 and crit:
        verdict = "Очень высокое соответствие. Имитация близка к эталону."
    elif score >= 75 and conf >= 0.50:
        verdict = "Высокое сходство, но есть заметные отличия."
    elif score >= 60:
        verdict = "Среднее сходство. Часть особенностей совпала."
    elif score >= 40:
        verdict = "Низкое сходство. Подделка слабая."
    else:
        verdict = "Очень низкое сходство. Почерк не совпадает."
    if not crit and score >= 70:
        verdict += " Важные личные паттерны не совпали — подделку нельзя считать успешной."
    if conf < 0.45:
        verdict += " Данных мало, уверенность низкая."

    rep = ["РЕЗУЛЬТАТ СРАВНЕНИЯ", "=" * 60,
           f"Итоговое сходство: {score:.1f}%",
           f"Уверенность оценки: {conf * 100:.1f}%",
           f"Вердикт: {verdict}", "",
           "ОЦЕНКИ ПО ГРУППАМ", "-" * 60]
    for g in sorted(gsc):
        rep.append(f"{g:32s} {gsc[g]:6.1f}%")
    rep += ["", "САМЫЕ СИЛЬНЫЕ НЕСОВПАДЕНИЯ", "-" * 60]
    for d in sorted(details, key=lambda x: x["loss"], reverse=True)[:12]:
        rep.append(f"{d['metric']:28s} | вес {d['weight']:>2} | "
                   f"сходство {d['similarity'] * 100:5.1f}% | "
                   f"эталон: {fmt(d['metric'], d['target']):>14s} | "
                   f"попытка: {fmt(d['metric'], d['attempt']):>14s}")
    rep += ["", "ИНТЕРПРЕТАЦИЯ", "-" * 60,
            "Высокий общий процент не равен успешной подделке.",
            "Ключевые группы — «Личные последовательности» и «Межклавишные переходы»."]
    return {"score": score, "confidence": conf, "verdict": verdict,
            "group_scores": gsc, "details": details, "report": "\n".join(rep)}

def compare_profiles(p1, p2):
    return compare_detailed(p1, p2)["score"] / 100.0


# ============================================================
# 9. ОПИСАНИЕ ПОЧЕРКА
# ============================================================
def describe_features(m):
    if not m:
        return "Недостаточно данных."
    L = []
    cpm, acpm = m.get("chars_per_min", 0), m.get("active_cpm", 0)
    dm = m.get("dwell_median", m.get("dwell_mean", 0)) * 1000
    diqr = m.get("dwell_iqr", 0) * 1000
    dstd = m.get("dwell_std", 0) * 1000
    fm = m.get("flight_median", m.get("flight_mean", 0)) * 1000
    fiqr = m.get("flight_iqr", 0) * 1000
    fstd = m.get("flight_std", 0) * 1000
    iki = m.get("iki_median", 0) * 1000

    L += ["ОСНОВНЫЕ ПОКАЗАТЕЛИ", "-" * 50,
          f"Скорость общая:          {cpm:.0f} зн/мин",
          f"Скорость без пауз:       {acpm:.0f} зн/мин",
          f"Медианный интервал:      {iki:.1f} мс",
          f"Удержание клавиши:       {dm:.1f} мс  (IQR {diqr:.1f}, STD {dstd:.1f})",
          f"Пауза между клавишами:   {fm:.1f} мс  (IQR {fiqr:.1f}, STD {fstd:.1f})", "",
          "РИТМ И СТАБИЛЬНОСТЬ", "-" * 50,
          f"Энтропия ритма:          {m.get('iki_entropy', 0):.3f}",
          f"Автокорреляция ритма:    {m.get('iki_lag1_autocorr', 0):.3f}",
          f"Средняя быстрая серия:   {m.get('burst_len_mean', 0):.2f} клавиш", "",
          "ОСОБЕННОСТИ ПЕРЕХОДОВ", "-" * 50,
          f"Rollover-доля:           {m.get('negative_flight_rate', 0):.3f}",
          f"Среднее перекрытие:      {m.get('overlap_mean', 0) * 1000:.1f} мс",
          f"Длинные паузы:           {m.get('long_pause_rate', 0):.3f}",
          f"Пауза после пробела:     {m.get('pause_after_space_mean', 0) * 1000:.1f} мс",
          f"Пауза после пунктуации:  {m.get('pause_after_punct_mean', 0) * 1000:.1f} мс", "",
          "ОШИБКИ", "-" * 50,
          f"Backspace-доля:          {m.get('backspace_rate', 0):.3f}",
          f"Средняя серия исправл.:  {m.get('correction_burst_mean', 0):.2f}", "",
          "МОТОРНЫЕ ОСОБЕННОСТИ", "-" * 50,
          f"Чередование рук:         {m.get('hand_alternation_rate', 0):.3f}",
          f"Один и тот же палец:     {m.get('same_finger_rate', 0):.3f}",
          f"Доля левой руки:         {m.get('left_key_rate', 0):.3f}",
          f"Использование Shift:     {m.get('shift_usage_rate', 0):.3f}",
          f"Доля левого Shift:       {m.get('shift_left_rate', 0):.3f}"]

    v = m.get("_vectors", {})
    if v.get("dwell_by_key"):
        L += ["", "САМЫЕ ДОЛГИЕ УДЕРЖАНИЯ", "-" * 50]
        for k, d in sorted(v["dwell_by_key"].items(), key=lambda x: x[1]["mean"], reverse=True)[:8]:
            L.append(f"{('пробел' if k == 'space' else k):10s} {d['mean'] * 1000:7.1f} мс  n={d['n']}")
    if v.get("iki_after_key"):
        L += ["", "БОЛЬШИЕ ПАУЗЫ ПОСЛЕ КЛАВИШИ", "-" * 50]
        for k, d in sorted(v["iki_after_key"].items(), key=lambda x: x[1]["mean"], reverse=True)[:8]:
            L.append(f"{('пробел' if k == 'space' else k):10s} {d['mean'] * 1000:7.1f} мс  n={d['n']}")
    if v.get("digraph_iki"):
        L += ["", "САМЫЕ МЕДЛЕННЫЕ БИГРАММЫ", "-" * 50]
        for p, d in sorted(v["digraph_iki"].items(), key=lambda x: x[1]["mean"], reverse=True)[:10]:
            L.append(f"{p:12s} {d['mean'] * 1000:7.1f} мс  n={d['n']}")

    L += ["", "ВЫВОД", "-" * 50]
    if m.get("negative_flight_rate", 0) > 0.20:
        L.append("Заметный rollover: следующая клавиша часто нажимается до отпускания предыдущей.")
    if m.get("long_pause_rate", 0) > 0.15:
        L.append("Много длинных пауз — печать идёт фрагментами.")
    if m.get("iki_entropy", 0) < 0.55:
        L.append("Ритм регулярный и предсказуемый.")
    else:
        L.append("Ритм вариативный, с неоднородными паузами.")
    return "\n".join(L)


# ============================================================
# 10. ПРИЛОЖЕНИЕ
# ============================================================
class KeystrokeApp:
    def __init__(self, root):
        self.root = root
        self.root.title("🔐 Лаборатория клавиатурного почерка")
        self.root.geometry("1150x780")
        self.root.configure(bg="#f5f5f5")

        self.profiles, self.current_profile, self.target_profile = [], None, None
        self.current_text_index = 0
        self.events, self.pressed_keys, self.session_start = [], {}, None

        self.load_data()
        self.build_ui()
        self.update_profile_list()
        self.update_text_display()

    # ---------- данные ----------
    def load_data(self):
        if os.path.exists(DATA_FILE):
            try:
                with open(DATA_FILE, "r", encoding="utf-8") as f:
                    self.profiles = [Profile.from_dict(d) for d in json.load(f)]
            except Exception:
                self.profiles = []

    def save_data(self):
        with open(DATA_FILE, "w", encoding="utf-8") as f:
            json.dump([p.to_dict() for p in self.profiles], f, ensure_ascii=False, indent=2)

    # ---------- UI ----------
    def build_ui(self):
        st = ttk.Style()
        st.theme_use("clam")
        st.configure("TNotebook.Tab", padding=[14, 6], font=("Arial", 10, "bold"))

        hdr = tk.Frame(self.root, bg="#2c3e50", height=58)
        hdr.pack(fill=tk.X)
        hdr.pack_propagate(False)
        tk.Label(hdr, text="🔐 Лаборатория клавиатурного почерка",
                 font=("Arial", 15, "bold"), fg="white", bg="#2c3e50").pack(side=tk.LEFT, padx=18, pady=14)
        tk.Label(hdr, text="Исследование подделки поведенческой биометрии",
                 font=("Arial", 9, "italic"), fg="#bdc3c7", bg="#2c3e50").pack(side=tk.LEFT, padx=8)

        self.nb = ttk.Notebook(self.root)
        self.nb.pack(fill=tk.BOTH, expand=True, padx=10, pady=8)
        self.build_profiles_tab(tk.Frame(self.nb, bg="white"))
        self.build_typing_tab(tk.Frame(self.nb, bg="white"))
        self.build_forgery_tab(tk.Frame(self.nb, bg="white"))

        self.status = tk.Label(self.root, text="💡 Начните с создания профиля на вкладке «Профили»",
                               anchor=tk.W, bg="#ecf0f1", fg="#34495e", font=("Arial", 9), padx=10, pady=5)
        self.status.pack(fill=tk.X, side=tk.BOTTOM)

    def build_profiles_tab(self, p):
        self.nb.add(p, text="  👤 Профили и база  ")
        top = tk.Frame(p, bg="white")
        top.pack(fill=tk.X, padx=15, pady=10)
        tk.Label(top, text="База клавиатурных почерков", font=("Arial", 13, "bold"),
                 bg="white", fg="#2c3e50").pack(side=tk.LEFT)
        bf = tk.Frame(top, bg="white")
        bf.pack(side=tk.RIGHT)
        tk.Button(bf, text="➕ Добавить", command=self.add_profile, bg="#27ae60", fg="white",
                  relief=tk.FLAT, padx=12, pady=5, cursor="hand2").pack(side=tk.LEFT, padx=3)
        tk.Button(bf, text="🗑 Удалить", command=self.delete_profile, bg="#e74c3c", fg="white",
                  relief=tk.FLAT, padx=12, pady=5, cursor="hand2").pack(side=tk.LEFT, padx=3)
        ttk.Separator(p, orient=tk.HORIZONTAL).pack(fill=tk.X, padx=15)

        body = tk.PanedWindow(p, orient=tk.HORIZONTAL, bg="white", bd=0)
        body.pack(fill=tk.BOTH, expand=True, padx=15, pady=10)

        left = tk.Frame(body, bg="#fafafa", relief=tk.GROOVE, bd=1)
        body.add(left, width=300)
        tk.Label(left, text="📋 Список профилей", font=("Arial", 10, "bold"),
                 bg="#fafafa", fg="#34495e").pack(anchor=tk.W, padx=10, pady=(10, 5))
        self.plist = tk.Listbox(left, font=("Arial", 10), bg="white",
                                selectbackground="#3498db", selectforeground="white")
        self.plist.pack(fill=tk.BOTH, expand=True, padx=10, pady=(0, 10))
        self.plist.bind("<<ListboxSelect>>", self.on_profile_select)

        right = tk.Frame(body, bg="white")
        body.add(right)
        tk.Label(right, text="📊 Информация о почерке профиля", font=("Arial", 11, "bold"),
                 bg="white", fg="#2c3e50").pack(anchor=tk.W, padx=10, pady=(10, 5))
        self.phead = tk.Label(right, text="Выберите профиль из списка слева",
                              font=("Arial", 10, "italic"), bg="white", fg="gray")
        self.phead.pack(anchor=tk.W, padx=10)
        fr = tk.Frame(right, bg="#f8f9fa", relief=tk.GROOVE, bd=1)
        fr.pack(fill=tk.BOTH, expand=True, padx=10, pady=5)
        sb = tk.Scrollbar(fr)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        self.pinfo = tk.Text(fr, font=("Consolas", 10), bg="#f8f9fa", relief=tk.FLAT,
                             wrap=tk.WORD, padx=10, pady=10, state=tk.DISABLED,
                             yscrollcommand=sb.set)
        self.pinfo.pack(fill=tk.BOTH, expand=True)
        sb.config(command=self.pinfo.yview)

    def build_typing_tab(self, p):
        self.nb.add(p, text="  ⌨️ Набор текста  ")
        info = tk.Frame(p, bg="#eaf4fc", relief=tk.GROOVE, bd=1)
        info.pack(fill=tk.X, padx=15, pady=10)
        tk.Label(info, text="ℹ️ Как это работает:", font=("Arial", 10, "bold"),
                 bg="#eaf4fc", fg="#2c3e50").pack(anchor=tk.W, padx=10, pady=(5, 0))
        tk.Label(info, text="Выберите профиль → набирайте текст → «Завершить сессию». "
                            "Для надёжного профиля нужно 5 текстов. После каждой сессии "
                            "покажется полный анализ вашего почерка.",
                 font=("Arial", 9), bg="#eaf4fc", fg="#34495e",
                 justify=tk.LEFT, wraplength=1050).pack(anchor=tk.W, padx=10, pady=(2, 5))

        bar = tk.Frame(p, bg="white")
        bar.pack(fill=tk.X, padx=15)
        tk.Label(bar, text="Активный профиль:", font=("Arial", 10, "bold"), bg="white").pack(side=tk.LEFT)
        self.cur_label = tk.Label(bar, text="  (не выбран)  ", font=("Arial", 10, "bold"),
                                  fg="gray", bg="#ecf0f1")
        self.cur_label.pack(side=tk.LEFT, padx=5)

        tk.Label(p, text="📝 Текст для набора:", font=("Arial", 10, "bold"),
                 bg="white", fg="#2c3e50").pack(anchor=tk.W, padx=15, pady=(10, 2))
        nav = tk.Frame(p, bg="white")
        nav.pack(fill=tk.X, padx=15)
        tk.Button(nav, text="◀ Пред.", command=self.prev_text, relief=tk.FLAT,
                  bg="#bdc3c7", padx=10, cursor="hand2").pack(side=tk.LEFT)
        self.tcount = tk.Label(nav, text="1 / 5", font=("Arial", 10, "bold"), bg="white")
        self.tcount.pack(side=tk.LEFT, padx=15)
        tk.Button(nav, text="След. ▶", command=self.next_text, relief=tk.FLAT,
                  bg="#bdc3c7", padx=10, cursor="hand2").pack(side=tk.LEFT)

        self.tdisp = tk.Text(p, height=3, wrap=tk.WORD, font=("Arial", 11), bg="#fffbe6",
                             relief=tk.GROOVE, bd=1, padx=10, pady=8, state=tk.DISABLED)
        self.tdisp.pack(fill=tk.X, padx=15, pady=5)

        tk.Label(p, text="⌨️ Поле ввода (запись идёт автоматически):",
                 font=("Arial", 10, "bold"), bg="white", fg="#2c3e50").pack(anchor=tk.W, padx=15, pady=(10, 2))
        self.inp = tk.Text(p, height=5, wrap=tk.WORD, font=("Arial", 11), bg="white",
                           relief=tk.GROOVE, bd=1, padx=10, pady=8)
        self.inp.pack(fill=tk.BOTH, expand=True, padx=15, pady=5)
        self.inp.bind("<KeyPress>", self.on_key_press)
        self.inp.bind("<KeyRelease>", self.on_key_release)

        btns = tk.Frame(p, bg="white")
        btns.pack(fill=tk.X, padx=15, pady=5)
        tk.Button(btns, text="✅ Завершить сессию", command=self.finish_session,
                  bg="#27ae60", fg="white", font=("Arial", 10, "bold"),
                  relief=tk.FLAT, padx=15, pady=6, cursor="hand2").pack(side=tk.LEFT, padx=3)
        tk.Button(btns, text="🔄 Очистить", command=self.clear_input,
                  bg="#95a5a6", fg="white", relief=tk.FLAT, padx=15, pady=6, cursor="hand2").pack(side=tk.LEFT, padx=3)
        self.live = tk.Label(btns, text="Символов: 0 | Время: 0.0 с",
                             font=("Consolas", 10), bg="white", fg="#7f8c8d")
        self.live.pack(side=tk.RIGHT, padx=10)

    def build_forgery_tab(self, p):
        self.nb.add(p, text="  🎭 Подделка и сравнение  ")
        info = tk.Frame(p, bg="#fdf2e9", relief=tk.GROOVE, bd=1)
        info.pack(fill=tk.X, padx=15, pady=10)
        tk.Label(info, text="🎭 Режим подделки", font=("Arial", 11, "bold"),
                 bg="#fdf2e9", fg="#d35400").pack(anchor=tk.W, padx=10, pady=(5, 0))
        tk.Label(info, text="Выберите цель → изучите её метрики → набирайте текст, имитируя "
                            "ритм → «Сравнить с целью». Система учтёт скорость, паузы, "
                            "rollover, ошибки, руки и личные биграммы.",
                 font=("Arial", 9), bg="#fdf2e9", fg="#784212",
                 justify=tk.LEFT, wraplength=1050).pack(anchor=tk.W, padx=10, pady=(2, 5))

        tf = tk.Frame(p, bg="white")
        tf.pack(fill=tk.X, padx=15, pady=5)
        tk.Label(tf, text="🎯 Цель:", font=("Arial", 10, "bold"), bg="white").pack(side=tk.LEFT)
        self.tcombo = ttk.Combobox(tf, state="readonly", width=30, font=("Arial", 10))
        self.tcombo.pack(side=tk.LEFT, padx=10)
        tk.Button(tf, text="Установить цель", command=self.set_target, bg="#e67e22",
                  fg="white", relief=tk.FLAT, padx=10, cursor="hand2").pack(side=tk.LEFT, padx=5)
        tk.Button(tf, text="📊 Метрики цели", command=self.show_target_metrics,
                  bg="#3498db", fg="white", relief=tk.FLAT, padx=10, cursor="hand2").pack(side=tk.LEFT, padx=5)

        self.tlabel = tk.Label(p, text="Текущая цель: (не выбрана)",
                               font=("Arial", 10, "bold"), bg="white", fg="gray")
        self.tlabel.pack(anchor=tk.W, padx=15, pady=5)

        tk.Label(p, text="📝 Текст для подделки:", font=("Arial", 10, "bold"),
                 bg="white").pack(anchor=tk.W, padx=15, pady=(10, 2))
        nav = tk.Frame(p, bg="white")
        nav.pack(fill=tk.X, padx=15)
        tk.Button(nav, text="◀ Пред.", command=self.prev_text, relief=tk.FLAT,
                  bg="#bdc3c7", padx=10, cursor="hand2").pack(side=tk.LEFT)
        self.tcount2 = tk.Label(nav, text="1 / 5", font=("Arial", 10, "bold"), bg="white")
        self.tcount2.pack(side=tk.LEFT, padx=15)
        tk.Button(nav, text="След. ▶", command=self.next_text, relief=tk.FLAT,
                  bg="#bdc3c7", padx=10, cursor="hand2").pack(side=tk.LEFT)

        self.tdisp2 = tk.Text(p, height=3, wrap=tk.WORD, font=("Arial", 11), bg="#fffbe6",
                              relief=tk.GROOVE, bd=1, padx=10, pady=8, state=tk.DISABLED)
        self.tdisp2.pack(fill=tk.X, padx=15, pady=5)

        tk.Label(p, text="⌨️ Печатайте здесь, имитируя почерк цели:",
                 font=("Arial", 10, "bold"), bg="white").pack(anchor=tk.W, padx=15, pady=(10, 2))
        self.inp2 = tk.Text(p, height=4, wrap=tk.WORD, font=("Arial", 11), bg="white",
                            relief=tk.GROOVE, bd=1, padx=10, pady=8)
        self.inp2.pack(fill=tk.BOTH, expand=True, padx=15, pady=5)
        self.inp2.bind("<KeyPress>", self.on_key_press)
        self.inp2.bind("<KeyRelease>", self.on_key_release)

        btns = tk.Frame(p, bg="white")
        btns.pack(fill=tk.X, padx=15, pady=5)
        tk.Button(btns, text="🔍 Сравнить с целью", command=self.compare_with_target,
                  bg="#e67e22", fg="white", font=("Arial", 10, "bold"),
                  relief=tk.FLAT, padx=15, pady=6, cursor="hand2").pack(side=tk.LEFT, padx=3)
        tk.Button(btns, text="🔄 Очистить", command=self.clear_input,
                  bg="#95a5a6", fg="white", relief=tk.FLAT, padx=15, pady=6, cursor="hand2").pack(side=tk.LEFT, padx=3)
        self.res_label = tk.Label(p, text="", font=("Arial", 10, "bold"),
                                  bg="white", fg="#2c3e50", justify=tk.LEFT, anchor=tk.W)
        self.res_label.pack(fill=tk.X, padx=15, pady=5)

    # ---------- профили ----------
    def add_profile(self):
        name = simpledialog.askstring("Новый профиль", "Имя пользователя:", parent=self.root)
        if not name:
            return
        if any(p.name == name for p in self.profiles):
            messagebox.showwarning("Ошибка", "Такой профиль уже есть", parent=self.root)
            return
        self.profiles.append(Profile(name))
        self.save_data()
        self.update_profile_list()
        self.update_status(f"✅ Профиль '{name}' создан. Перейдите на «Набор текста».")

    def delete_profile(self):
        sel = self.plist.curselection()
        if not sel:
            messagebox.showinfo("Инфо", "Выберите профиль", parent=self.root)
            return
        name = self.profiles[sel[0]].name
        if messagebox.askyesno("Подтверждение", f"Удалить '{name}'?", parent=self.root):
            del self.profiles[sel[0]]
            if self.target_profile and self.target_profile.name == name:
                self.target_profile = None
                self.tlabel.config(text="Текущая цель: (не выбрана)", fg="gray")
            if self.current_profile and self.current_profile.name == name:
                self.current_profile = None
                self.cur_label.config(text="  (не выбран)  ", fg="gray")
            self.save_data()
            self.update_profile_list()
            self.set_info("Выберите профиль из списка слева")

    def update_profile_list(self):
        self.plist.delete(0, tk.END)
        for p in self.profiles:
            m = profile_metrics(p) if p.sessions else {}
            cpm = m.get("chars_per_min", 0)
            self.plist.insert(tk.END, f"👤 {p.name}  ({len(p.sessions)} сессий, ~{cpm:.0f} зн/мин)")
        self.tcombo["values"] = [p.name for p in self.profiles]

    def on_profile_select(self, e):
        sel = self.plist.curselection()
        if not sel:
            return
        self.current_profile = self.profiles[sel[0]]
        self.cur_label.config(text=f"  {self.current_profile.name}  ", fg="#27ae60")
        self.show_profile_info(self.current_profile)
        self.update_status(f"Выбран профиль: {self.current_profile.name}")

    def show_profile_info(self, p):
        if not p.sessions:
            self.set_info(f"Профиль: {p.name}\n\nУ профиля нет сессий. Наберите тексты на вкладке «Набор текста».")
            self.phead.config(text=f"Профиль: {p.name}")
            return
        m = profile_metrics(p)
        head = (f"ПРОФИЛЬ: {p.name}\n{'=' * 60}\n"
                f"Сессий: {len(p.sessions)}   "
                f"Последняя: {p.sessions[-1].get('timestamp', '—')[:19]}\n\n")
        sess = ["СЕССИИ", "-" * 60]
        for i, s in enumerate(p.sessions, 1):
            sm = analyze_events(s["events"])
            sess.append(f"{i:02d}. {sm.get('chars_per_min', 0):6.1f} зн/мин | "
                        f"D={sm.get('dwell_median', 0) * 1000:6.1f} мс | "
                        f"F={sm.get('flight_median', 0) * 1000:6.1f} мс | "
                        f"BS={sm.get('backspace_rate', 0):.3f} | "
                        f"RO={sm.get('negative_flight_rate', 0):.3f}")
            sess.append(f"    {s['text'][:48]}...")
        self.phead.config(text=f"Профиль: {p.name}", fg="#2c3e50")
        self.set_info(head + describe_features(m) + "\n\n" + "\n".join(sess))

    def set_info(self, t):
        self.pinfo.config(state=tk.NORMAL)
        self.pinfo.delete("1.0", tk.END)
        self.pinfo.insert(tk.END, t)
        self.pinfo.config(state=tk.DISABLED)

    # ---------- тексты ----------
    def prev_text(self):
        self.current_text_index = (self.current_text_index - 1) % len(TEXTS)
        self.update_text_display()

    def next_text(self):
        self.current_text_index = (self.current_text_index + 1) % len(TEXTS)
        self.update_text_display()

    def update_text_display(self):
        txt = TEXTS[self.current_text_index]
        cnt = f"{self.current_text_index + 1} / {len(TEXTS)}"
        for d in (self.tdisp, self.tdisp2):
            d.config(state=tk.NORMAL)
            d.delete("1.0", tk.END)
            d.insert(tk.END, txt)
            d.config(state=tk.DISABLED)
        self.tcount.config(text=cnt)
        self.tcount2.config(text=cnt)

    # ---------- клавиатура ----------
    def on_key_press(self, ev):
        ident = ev.keysym or ev.char
        if ident not in self.pressed_keys:
            now = time.time()
            self.pressed_keys[ident] = {"time": now, "keysym": ev.keysym,
                                       "char": ev.char,
                                       "is_modifier": ev.keysym.lower() in MODIFIERS}
            if self.session_start is None:
                self.session_start = now

    def on_key_release(self, ev):
        ident = ev.keysym or ev.char
        if ident in self.pressed_keys:
            info = self.pressed_keys.pop(ident)
            key = ev.char if (ev.char and ev.char.isprintable()) else ev.keysym
            self.events.append({"key": key, "keysym": ev.keysym, "char": ev.char,
                                "is_modifier": ev.keysym.lower() in MODIFIERS,
                                "press_time": info["time"], "release_time": time.time()})
            self.update_live()

    def update_live(self):
        n = sum(1 for e in self.events if not is_modifier(e))
        el = time.time() - self.session_start if self.session_start else 0.0
        self.live.config(text=f"Символов/действий: {n} | Время: {el:.1f} с")

    # ---------- действия ----------
    def clear_input(self):
        for i in (self.inp, self.inp2):
            i.delete("1.0", tk.END)
        self.events, self.pressed_keys, self.session_start = [], {}, None
        self.live.config(text="Символов: 0 | Время: 0.0 с")
        self.res_label.config(text="")

    def finish_session(self):
        if not self.current_profile:
            messagebox.showwarning("Ошибка", "Выберите профиль на вкладке «Профили»", parent=self.root)
            return
        if len(self.events) < 5:
            messagebox.showwarning("Ошибка", "Слишком мало данных. Наберите текст.", parent=self.root)
            return
        text = TEXTS[self.current_text_index]
        self.current_profile.add_session(text, list(self.events))
        n = len(self.current_profile.sessions)
        self.save_data()
        self.update_profile_list()
        m = analyze_events(self.events)
        report = (f"✅ СЕССИЯ #{n} СОХРАНЕНА\n"
                  f"Профиль: {self.current_profile.name}\n"
                  f"Текст: «{text[:40]}...»\n{'=' * 50}\n\n" + describe_features(m))
        self.show_report("Отчёт о сессии", report)
        self.events, self.pressed_keys, self.session_start = [], {}, None
        self.inp.delete("1.0", tk.END)
        self.live.config(text="Символов: 0 | Время: 0.0 с")
        self.update_status(f"✅ Сессия #{n} сохранена для '{self.current_profile.name}'")
        self.next_text()

    def set_target(self):
        name = self.tcombo.get()
        if not name:
            messagebox.showinfo("Инфо", "Выберите цель", parent=self.root)
            return
        t = next((p for p in self.profiles if p.name == name), None)
        if not t or not t.sessions:
            messagebox.showwarning("Ошибка", "У цели нет сессий", parent=self.root)
            return
        self.target_profile = t
        self.tlabel.config(text=f"🎯 Цель: {t.name}", fg="#d35400")
        self.update_status(f"🎯 Цель: {t.name}. Изучите метрики и начинайте подделку!")

    def show_target_metrics(self):
        if not self.target_profile:
            messagebox.showinfo("Инфо", "Сначала установите цель", parent=self.root)
            return
        m = profile_metrics(self.target_profile)
        self.show_report(f"Метрики цели: {self.target_profile.name}", describe_features(m))

    def compare_with_target(self):
        if not self.target_profile:
            messagebox.showinfo("Инфо", "Установите цель", parent=self.root)
            return
        if len(self.events) < 5:
            messagebox.showwarning("Ошибка", "Наберите текст перед сравнением.", parent=self.root)
            return
        text = TEXTS[self.current_text_index]
        temp = Profile("__temp__")
        temp.add_session(text, list(self.events))
        r = compare_detailed(self.target_profile, temp, text=text)
        pct, conf = r["score"], r["confidence"] * 100
        color = ("#27ae60" if pct >= 85 and conf >= 60 else
                 "#f39c12" if pct >= 70 else
                 "#e67e22" if pct >= 50 else "#e74c3c")
        self.show_report("Детальный результат подделки", r["report"])
        self.res_label.config(
            text=f"Сходство с «{self.target_profile.name}»: {pct:.1f}% | "
                 f"уверенность {conf:.1f}% | {r['verdict']}", fg=color)

    def show_report(self, title, text):
        win = tk.Toplevel(self.root)
        win.title(title)
        win.geometry("700x600")
        win.configure(bg="white")
        tk.Label(win, text=title, font=("Arial", 13, "bold"),
                 bg="white", fg="#2c3e50").pack(anchor=tk.W, padx=15, pady=(10, 5))
        fr = tk.Frame(win, bg="white")
        fr.pack(fill=tk.BOTH, expand=True, padx=15, pady=5)
        sb = tk.Scrollbar(fr)
        sb.pack(side=tk.RIGHT, fill=tk.Y)
        t = tk.Text(fr, font=("Consolas", 10), bg="#f8f9fa", relief=tk.FLAT,
                    wrap=tk.WORD, padx=15, pady=10, yscrollcommand=sb.set)
        t.pack(fill=tk.BOTH, expand=True)
        sb.config(command=t.yview)
        t.insert(tk.END, text)
        t.config(state=tk.DISABLED)
        tk.Button(win, text="Закрыть", command=win.destroy, bg="#3498db", fg="white",
                  relief=tk.FLAT, padx=20, pady=5, cursor="hand2").pack(pady=10)

    def update_status(self, t):
        self.status.config(text=f"💡 {t}")


# ============================================================
if __name__ == "__main__":
    root = tk.Tk()
    KeystrokeApp(root)
    root.mainloop()