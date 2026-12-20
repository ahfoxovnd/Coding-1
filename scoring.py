"""TFT 증강·아이템 가치 점수 계산 (영상 기준, 계수는 config.json에서 수정 가능).

출처: https://youtu.be/QZbFXcQ-Wp8 (입만산_김루윈)
- 등급 가치: 실버 2, 골드 3, 프리즘 5
- 돈 증강 평균 골드 = 스테이지 기준값(2스 5, 3스 7, 4스 10) x 등급 가치
- 전투 증강 평균: 실버 12, 골드 18, 프리즘 30점
- 아이템: 조합 1, 완성 2, 뒤집개/프라이팬 2, 유물 3, 찬란한 5점
- 스탯: 공격력/주문력/공속/피해증폭 1%=1점, 체력 15=1, 내구력 0.5%=1,
  방어력/마저 2=1, 마나재생 1=8. 공격력+주문력은 큰 쪽만, 방어+마저도 큰 쪽만.
"""
import json
import os
import re

DEFAULT_CONFIG = {
    "patch": "19.2",
    "tier_value": {"silver": 2, "gold": 3, "prismatic": 5},
    "stage_base": {"2": 5, "3": 7, "4": 10},
    "combat_avg": {"silver": 12, "gold": 18, "prismatic": 30},
    "item_points": {"component": 1, "completed": 2, "spatula": 2,
                    "artifact": 3, "radiant": 5},
    "stat_points": {  # 1점당 필요한 수치 (마나재생은 1당 점수)
        "ad_pct_per_point": 1, "ap_pct_per_point": 1,
        "as_pct_per_point": 1, "amp_pct_per_point": 1,
        "hp_per_point": 15, "durability_pct_per_point": 0.5,
        "armor_per_point": 2, "mr_per_point": 2,
        "mana_regen_points_each": 8,
    },
    "reroll_gold_each": 2,   # 영상: 리롤 10번 = 20골드어치
    "xp_gold_each": 1,       # 유추 (영상에서 직접 확인 못 함)
    "auto_scan": True,
    "scan_interval_sec": 2.5,
    # 화면에서 증강 후보가 뜨는 중앙 영역 (전체 화면 대비 비율)
    "scan_region": {"left": 0.08, "top": 0.12, "right": 0.98, "bottom": 0.92},
    # 가치 티어: 평균 대비 비율 구간 (영상 공식 기반 추정, 메타 티어 아님)
    "value_tier_thresholds": {"S": 1.3, "A": 1.1, "B": 0.9, "C": 0.7},
}


def _app_dir():
    import sys
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def load_patch_data(path=None):
    """패치 수치·티어를 담은 단일 데이터 파일 patch_data.json을 읽는다.

    exe 옆 파일이 우선이라, 이 파일만 바꾸면(또는 자동 업데이트가
    교체하면) 다음 실행·재읽기부터 새 패치 기준으로 계산한다.
    """
    for cand in ([path] if path else
                 [os.path.join(_app_dir(), "patch_data.json"),
                  os.path.join(os.path.dirname(os.path.abspath(__file__)),
                               "patch_data.json")]):
        if cand and os.path.exists(cand):
            with open(cand, encoding="utf-8") as f:
                return json.load(f)
    return {}


def load_config(path=None):
    cfg = json.loads(json.dumps(DEFAULT_CONFIG))
    patch = load_patch_data().get("config")
    if isinstance(patch, dict):
        for k, v in patch.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
        return cfg
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "config.json")
    if os.path.exists(path):
        with open(path, encoding="utf-8") as f:
            user = json.load(f)
        for k, v in user.items():
            if isinstance(v, dict) and isinstance(cfg.get(k), dict):
                cfg[k].update(v)
            else:
                cfg[k] = v
    return cfg


def averages(cfg, stage, tier):
    """선택한 스테이지·등급의 평균값 3종."""
    return {
        "money_gold": cfg["stage_base"][str(stage)] * cfg["tier_value"][tier],
        "item_points": cfg["tier_value"][tier],
        "combat_points": cfg["combat_avg"][tier],
    }


def diff_label(diff):
    """기준 평균 대비 차이를 '+5점 이득' / '-3점 손해'로 표시한다."""
    if diff is None:
        return "기준 대비 미확인"
    d = round(float(diff), 1)
    if d == int(d):
        d = int(d)
    if d > 0:
        return f"+{d}점 이득"
    if d < 0:
        return f"{d}점 손해"
    return "0점 (기준과 같음)"


def _result(kind, value, avg):
    diff = round(value - avg, 1)
    return {"kind": kind, "value": value, "avg": avg, "diff": diff,
            "diff_label": diff_label(diff),
            "ratio": value / avg if avg else 0}


def verdict(ratio):
    if ratio >= 1.1:
        return "평균 이상"
    if ratio >= 0.9:
        return "평균 수준"
    return "평균 이하"


def value_tier(cfg, ratio):
    """평균 대비 비율을 S~D 가치 티어로 바꾼다.

    영상 공식으로 계산한 '평균 대비 몇 %'를 구간으로 나눈 추정 티어다.
    실제 경기 통계로 매기는 메타 티어와는 다르다.
    """
    th = cfg.get("value_tier_thresholds",
                 DEFAULT_CONFIG["value_tier_thresholds"])
    for tier in ("S", "A", "B", "C"):
        if ratio >= th.get(tier, 0):
            return tier
    return "D"


def score_money(cfg, stage, tier, gold=0, xp=0, rerolls=0):
    value = gold + xp * cfg["xp_gold_each"] + rerolls * cfg["reroll_gold_each"]
    avg = averages(cfg, stage, tier)["money_gold"]
    return _result("money", value, avg)


def score_items(cfg, tier, component=0, completed=0, spatula=0,
                artifact=0, radiant=0):
    p = cfg["item_points"]
    value = (component * p["component"] + completed * p["completed"]
             + spatula * p["spatula"] + artifact * p["artifact"]
             + radiant * p["radiant"])
    avg = cfg["tier_value"][tier]
    return _result("item", value, avg)


def score_combat(cfg, tier, ad=0, ap=0, attack_speed=0, amp=0, hp=0,
                 durability=0, armor=0, mr=0, mana_regen=0):
    s = cfg["stat_points"]
    value = (
        max(ad / s["ad_pct_per_point"], ap / s["ap_pct_per_point"])
        + attack_speed / s["as_pct_per_point"]
        + amp / s["amp_pct_per_point"]
        + hp / s["hp_per_point"]
        + durability / s["durability_pct_per_point"]
        + max(armor / s["armor_per_point"], mr / s["mr_per_point"])
        + mana_regen * s["mana_regen_points_each"]
    )
    avg = cfg["combat_avg"][tier]
    return _result("combat", round(value, 1), avg)


# ---- 화면 글자(OCR 결과) 해석 ----
# 주의: 실제 TFT 화면 인식 정확도는 미확인. 해석 결과는 반드시 눈으로 확인할 것.

TIER_WORDS = {"실버": "silver", "골드": "gold", "프리즘": "prismatic",
              "silver": "silver", "gold": "gold", "prismatic": "prismatic"}


def detect_tier(text):
    low = text.lower()
    for word, tier in TIER_WORDS.items():
        if word in low:
            return tier
    return None


def extract_numbers(text):
    return [float(x) for x in re.findall(r"\d+(?:\.\d+)?", text)]


def parse_offer(text):
    """증강/아이템 설명 문구에서 종류와 수치를 추정한다.

    반환: dict(kind, kwargs, raw) 또는 None. 추정이므로 확인 필요.
    """
    t = text.replace(",", "")
    nums = extract_numbers(t)
    # 아이템 지급 문구 (숫자가 없으면 1개로 추정)
    item_words = [("찬란한", "radiant"), ("유물", "artifact"),
                  ("뒤집개", "spatula"), ("프라이팬", "spatula"),
                  ("완성 아이템", "completed"), ("완성템", "completed"),
                  ("조합 아이템", "component"), ("짤템", "component"),
                  ("재료 아이템", "component")]
    for word, key in item_words:
        if word in t and ("획득" in t or "얻" in t or "받" in t
                          or "모루" in t or nums):
            count = 1
            m = re.search(re.escape(word) + r"[^0-9]{0,8}(\d+)\s*개", t)
            if m:
                count = int(m.group(1))
            elif nums and nums[0] <= 9:
                count = int(nums[0])
            return {"kind": "item", "kwargs": {key: count}, "raw": text}
    if not nums:
        return None
    if "리롤" in t or "새로고침" in t:
        return {"kind": "money", "kwargs": {"rerolls": nums[0]}, "raw": text}
    if "경험치" in t:
        return {"kind": "money", "kwargs": {"xp": nums[0]}, "raw": text}
    if "골드" in t:
        return {"kind": "money", "kwargs": {"gold": nums[0]}, "raw": text}
    stat_keys = [("공격력", "ad"), ("주문력", "ap"), ("공격 속도", "attack_speed"),
                 ("공격속도", "attack_speed"), ("피해 증폭", "amp"),
                 ("체력", "hp"), ("내구력", "durability"),
                 ("방어력", "armor"), ("마법 저항력", "mr"),
                 ("마나 재생", "mana_regen")]
    kwargs = {}
    for word, key in stat_keys:
        m = re.search(re.escape(word) + r"[^0-9]{0,6}(\d+(?:\.\d+)?)", t)
        if m:
            kwargs[key] = float(m.group(1))
    if kwargs:
        return {"kind": "combat", "kwargs": kwargs, "raw": text}
    return None


def evaluate_offer(cfg, stage, tier, offer):
    if offer is None:
        return None
    if offer["kind"] == "money":
        return score_money(cfg, stage, tier, **offer["kwargs"])
    if offer["kind"] == "combat":
        return score_combat(cfg, tier, **offer["kwargs"])
    if offer["kind"] == "item":
        return score_items(cfg, tier, **offer["kwargs"])
    return None


# ---- 메타 티어 데이터 (tier_data.json) ----
# 출처·기준 패치는 tier_data.json의 source/patch_basis 참조.
# 목록에 없는 이름은 메타 티어 미확인으로 표시한다.

def load_tier_data(path=None):
    patch = load_patch_data().get("tier_data")
    if isinstance(patch, dict) and patch:
        return patch
    path = path or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "tier_data.json")
    if not os.path.exists(path):
        return {"augments": {}, "items": {}}
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def _norm(name):
    return re.sub(r"[\s·,]+", "", str(name)).lower()


def meta_tier_of(tier_data, name, section="augments"):
    if not name:
        return None
    table = tier_data.get(section, {})
    target = _norm(name)
    for key, val in table.items():
        if _norm(key) == target or _norm(key) in target or target in _norm(key):
            return val.get("tier") if isinstance(val, dict) else val
    return None


def detect_stage(text):
    """화면 글자에서 '2-1' 같은 라운드 표기를 찾아 스테이지를 추정한다."""
    m = re.search(r"\b([234])\s*[-–]\s*[1-7]\b", text or "")
    return int(m.group(1)) if m else None


def find_named(text, tier_data, section):
    """OCR 글자 안에 tier_data에 등록된 이름이 있는지 찾는다."""
    found = []
    flat = _norm(text)
    # 긴 이름 먼저: '찬란한 쇼진의 창' 안의 '쇼진의 창'은 빼고 세되,
    # 따로 또 나오면 그건 별도 아이템으로 인정한다
    counts = {}
    for name in sorted(tier_data.get(section, {}), key=len, reverse=True):
        n = _norm(name)
        if not n:
            continue
        count = flat.count(n)
        for longer, longer_count in counts.items():
            if n in _norm(longer) and n != _norm(longer):
                count -= longer_count
        if count > 0:
            counts[name] = count
            found.append(name)
    return found


def analyze_screen_text(cfg, tier_data, text, stage=2, tier="silver"):
    """OCR 전체 글자를 후보 3개 + 아이템 목록으로 분석한다.

    반환 dict:
      stage, tier: 감지됐으면 그 값, 아니면 입력값
      candidates: [{name, meta_tier, value, avg, diff, diff_label, ratio,
                    value_tier, verdict, kind, raw}] 최대 3개, 추천 표시
                    recommended. diff는 스테이지·등급 기준 평균 대비
                    이득(+)·손해(-) 점수다
      items: [{name, meta_tier, points, kind}] 화면에서 찾은 아이템
    이름·수치를 못 읽은 후보는 value=None, 티어는 미확인(None)이다.
    """
    stage = detect_stage(text) or stage
    tier = detect_tier(text) or tier
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    aug_names = find_named(text, tier_data, "augments")

    candidates = []
    used_raw = set()
    for line in lines:
        # '3-2 골드' 같은 머리글을 돈 증강으로 오인하지 않는다
        if detect_stage(line) and len(line) <= 12:
            continue
        offer = parse_offer(line)
        if not offer or line in used_raw:
            continue
        used_raw.add(line)
        r = evaluate_offer(cfg, stage, tier, offer)
        name = None
        for n in aug_names:
            if _norm(n) in _norm(line):
                name = n
                break
        candidates.append({
            "name": name, "kind": offer["kind"], "raw": line,
            "value": r["value"], "avg": r["avg"], "diff": r["diff"],
            "diff_label": r["diff_label"], "ratio": r["ratio"],
            "value_tier": value_tier(cfg, r["ratio"]),
            "verdict": verdict(r["ratio"]),
            "meta_tier": meta_tier_of(tier_data, name) if name else None,
            "recommended": False,
        })
        if len(candidates) >= 3:
            break

    # 수치 문구를 못 읽었지만 이름만 찾은 증강도 후보로 보여준다
    if len(candidates) < 3:
        shown = {_norm(c["name"]) for c in candidates if c["name"]}
        for n in aug_names:
            if _norm(n) in shown:
                continue
            candidates.append({
                "name": n, "kind": None, "raw": n, "value": None,
                "avg": None, "diff": None, "diff_label": diff_label(None),
                "ratio": None, "value_tier": None,
                "verdict": "수치 미확인",
                "meta_tier": meta_tier_of(tier_data, n),
                "recommended": False,
            })
            if len(candidates) >= 3:
                break

    scored = [c for c in candidates if c["ratio"] is not None]
    if scored:
        max(scored, key=lambda c: c["ratio"])["recommended"] = True

    items = []
    for name in find_named(text, tier_data, "items"):
        info = tier_data["items"][name]
        kind = info.get("kind", "completed") if isinstance(info, dict) else "completed"
        items.append({
            "name": name, "kind": kind,
            "meta_tier": info.get("tier") if isinstance(info, dict) else info,
            "points": cfg["item_points"].get(kind),
        })
    return {"stage": stage, "tier": tier,
            "candidates": candidates, "items": items}
