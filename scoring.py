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
import math
import os
import re


def _round1(value):
    """화면 표시용 소수 첫째 자리 반올림(0.05는 올림)."""
    value = float(value)
    return math.copysign(math.floor(abs(value) * 10 + 0.5 + 1e-9) / 10, value)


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
    # ---- 복합/조건부 효과 환산 (골드 환산, patch_data.json에서 수정 가능) ----
    # 상징은 완성템 환산(아이템 2점 x 스테이지 기준값)에 특성 프리미엄을 더한 추정
    "emblem_gold": 15,
    # 무작위 상징은 지금 덱(또는 가려는 덱)에 맞는 특성이 나와야 제값을 한다.
    # 스테이지가 오를수록 덱이 굳어 방향을 바꾸기 어려우므로 적합 확률을 낮춘다.
    # 안 맞는 상징도 방향 전환·대기 등 잔존 가치가 있어 0으로 치지 않는다.
    # 기대 계수 = 적합 확률 + (1-적합 확률) x 잔존 가치 비율.
    # 예: 2스테이지 0.6 + 0.4x0.2 = 0.68배. 전부 추정치다.
    "emblem_deck_fit_probability": {"2": 0.6, "3": 0.5, "4": 0.4},
    "emblem_unfit_value_factor": 0.2,
    # 상징을 직접 고를 수 있으면 덱에 맞는 것을 고르므로 할인이 거의 없다.
    "emblem_choice_fit_probability": 0.95,
    # 전투 스탯 점수는 그 자체가 점수다. 단위 변환으로 점수를 키우지 않는다.
    # 예: 피해 증폭 15% + 공격 속도 15% = 30점. 한 명만 받으면 범위
    # 계수 0.7을 곱해 21점으로 내려간다. 30 x (30/18)처럼 돈/전투
    # 평균 비율을 곱해 35점으로 올리는 계산은 쓰지 않는다.
    "combat_scope_factor": {
        "team": 1.0,
        "single_champion": 0.7,
        "spatula_pan_holders": 0.35,
    },
    # 처치 관여 반복 골드: 2명 정도 떨어지는 평균 라운드까지만 센다.
    # 실측(세트18 랭크 110,328판, TFTSense): 8위 탈락 중앙값 라운드
    # 26(5-1), 7위 27(5-2). 즉 2명이 떨어지는 시점은 평균 5-2다.
    # 4-2부터 5-2까지 플레이어 전투는 4-2~4-6(5판)+5-1·5-2(2판)
    # = 7판. 판당 관여 5회(사용자 지적 5~6회의 낮은 쪽)면 예상
    # 관여 35회다. 2-1부터는 20판, 3-2부터는 13판.
    # 실현 계수 0.85는 챔피언이 못 나가는 판·일찍 죽는 판과 늦게
    # 들어오는 골드의 할인이다. 세트19 실측은 미확인, 추정치다.
    "remaining_combats": {"2": 20, "3": 13, "4": 7},
    "takedowns_per_combat": 5,
    "repeat_gold_realization_factor": 0.85,
    # 판도라식 대기석 변환은 아이템을 새로 주는 게 아니라 이미 가진
    # 아이템을 무작위로 바꾸는 선택권이다. 확률은 임의의 %를 쓰지 않고
    # 아이템 개수 x 남은 변환 라운드 x 종류 수로 계산한다.
    # 일반 조합 아이템은 8종 안에서만, 뒤집개/프라이팬은 그 2종 안에서만
    # 변환되므로 풀을 따로 둔다. 일반 아이템이 뒤집개/프라이팬이 되거나
    # 그 반대가 되는 확률은 0으로 계산한다.
    # 예: 4-2 일반 조합 2개, 3라운드, 원하는 1종:
    # 성공 확률 = 1-(7/8)^(2x3)=55.1%, 기대 계수=0.551+0.449x0.2=0.641.
    "bench_item_transform_gross_value": {"2": 8, "3": 10, "4": 12},
    "item_transform_pools": {
        "standard_component": {"types": 8, "desired_types": 1},
        "special_component": {"types": 2, "desired_types": 1},
        "standard_completed": {"types": 36, "desired_types": 1},
        "spatula_emblem": {"types": 8, "desired_types": 1},
        "pan_emblem": {"types": 8, "desired_types": 1},
    },
    "bench_transform_rounds": {"2": 6, "3": 5, "4": 3},
    "assumed_bench_item_count": 1,
    "bench_item_unfit_value_factor": 0.2,
    # 지연 보상(예: 전투 3회 후 상징)은 도착까지의 턴 수만큼 복리로 할인한다.
    # 3턴 지연이면 (1-0.05)^3 = 0.857배. 즉시 받는 보상과 같은 값으로 치지 않는다.
    "delayed_discount_per_turn": 0.05,
    "champion_gold_per_cost": 1,    # 1단계 챔피언 1명 = 상점가 1골드
    # 조건부 반복 효과(예: 대기석 가득 시 턴마다 경험치)를 셀 남은 기회 턴 수.
    # 증강을 고르는 전형적인 라운드(2-1/3-2/4-2) 기준이며, 실제 라운드가
    # 그보다 늦으면 지난 턴만큼 기회가 줄어든다. 전부 추정치다.
    "conditional_remaining_turns": {"2": 8, "3": 6, "4": 4},
    "typical_augment_round": {"2": 1, "3": 2, "4": 2},
    # 턴이 지날수록 조건을 계속 채우기 어려워지고(대기석 유지 등),
    # 늦게 받는 경험치의 가치도 떨어지므로 턴마다 조금씩 낮춰 합산한다.
    "conditional_probability_decay_per_turn": 0.97,
    "conditional_value_decay_per_turn": 0.98,
    # 조건 할인: 조건부 효과의 원래 가치 x 예상 충족 확률.
    # 전부 추정치이며 patch_data.json에서 조정할 수 있다.
    "conditional_probability": {
        "default": 0.7,     # 그 외 조건(한다면/경우 등)
        "timing": 0.85,     # 종료 시/마다 같은 시점 조건만 있는 경우
        "bench_full": 0.6,  # 대기석 가득 (자리·기회비용이 듦)
        "bench_empty": 0.6,  # 대기석 비움 (자리·기회비용이 듦)
        "win": 0.5,         # 승리 시
        "loss": 0.6,        # 패배 시
        "kill": 0.6,        # 처치 시
        "survive": 0.6,     # 살아남으면
        "streak": 0.5,      # 연승/연패 유지 시
        "threshold": 0.6,   # 체력/골드/레벨 등 기준값 이상·이하
        "holding": 0.7,     # 특정 아이템/챔피언 보유·장착 시
        "no_item": 0.6,     # 아이템이 없는 챔피언에게만
        "trait": 0.65,      # 특성 활성화·단계 도달 시
        "level": 0.7,       # 특정 레벨 도달 시 (늦게 닿을수록 할인 필요)
        "purchase": 0.7,    # 구매·업그레이드 시
        "death": 0.6,       # 아군/적 사망 시
        "quest": 0.5,       # 퀘스트 완료 시
        "positioning": 0.8,  # 배치 조건 (플레이어가 맞출 수 있음)
    },
    "random_augment_factor": 1.0,   # 무작위 증강 = 그 등급 평균값 x 이 계수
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
    """기준 평균 대비 차이를 '+5점 이득' / '-3점 손해'로 표시한다. 하단 배지에서는 부호만 쓴다."""
    if diff is None:
        return "기준 대비 미확인"
    d = _round1(float(diff))
    if d == int(d):
        d = int(d)
    if d > 0:
        return f"+{d}점 이득"
    if d < 0:
        return f"{d}점 손해"
    return "0점 (기준과 같음)"


def badge_diff_label(diff):
    """하단 배지용 부호 표시. '점'은 여기서 한 번만 붙인다.

    배지 문구를 diff_label 문자열에 '점'을 또 붙여 만들면
    '+6.1점점'처럼 중복되므로, 숫자 diff에서 직접 만든다.
    """
    if diff is None:
        return "기준 대비 미확인"
    d = _round1(float(diff))
    if d == int(d):
        d = int(d)
    if d > 0:
        return f"+{d}점"
    return f"{d}점"


def badge_text(cand):
    """카드 하단 배지 한 줄. 이름 없이 부호·가치 티어·메타만."""
    if cand.get("value") is None:
        text = (f"메타 {cand.get('meta_tier') or '미확인'} · 가치 미확인")
    else:
        text = (f"{badge_diff_label(cand.get('diff'))} · "
                f"가치 {cand.get('value_tier', '?')} · "
                f"메타 {cand.get('meta_tier') or '미확인'}")
    if cand.get("recommended"):
        text = "★추천 " + text
    # 어떤 경로로 들어와도 '점점' 중복은 표시하지 않는다.
    while "점점" in text:
        text = text.replace("점점", "점")
    return text


def _result(kind, value, avg):
    diff = _round1(value - avg)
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
    return _result("combat", _round1(value), avg)


# ---- 화면 글자(OCR 결과) 해석 ----
# 주의: 실제 TFT 화면 인식 정확도는 미확인. 해석 결과는 반드시 눈으로 확인할 것.

TIER_WORDS = {"실버": "silver", "골드": "gold", "프리즘": "prismatic",
              "silver": "silver", "gold": "gold", "prismatic": "prismatic"}


def augment_rarity(name):
    """이름 등록부(patch_data augment_rarities)로 카드 자체 등급을 찾는다.

    무작위 상자 II처럼 골드 카드가 프리즘 증강을 주는 경우, 설명 속
    '프리즘'은 획득 대상일 뿐 카드 등급이 아니므로 이름이 우선이다.
    """
    if not name:
        return None
    table = load_patch_data().get("augment_rarities", {})
    target = _norm(name)
    # 긴 이름 먼저: '무작위 상자 II'가 '무작위 상자'(실버)로 잡히지 않게
    for key in sorted(table, key=len, reverse=True):
        if _norm(key) == target:
            return table[key]
    entry = augment_calculation_of(name)
    return entry.get("rarity") if entry else None


def augment_calculation_entries():
    """patch_data의 전체 증강 계산 방식 데이터 목록."""
    data = load_patch_data().get("augment_calculations", {})
    if isinstance(data, dict):
        entries = data.get("entries", [])
    elif isinstance(data, list):
        entries = data
    else:
        entries = []
    return [e for e in entries if isinstance(e, dict) and e.get("name_ko")]


def augment_calculation_of(name, stage=None):
    """이름으로 증강 계산 방식 데이터를 찾는다.

    같은 이름이 스테이지별 변형으로 여러 개면(예: 무작위 상자)
    variant_stage가 현재 스테이지와 맞는 항목을 우선한다.
    """
    if not name:
        return None
    target = _norm(name)
    matches = [e for e in augment_calculation_entries()
               if _norm(e["name_ko"]) == target]
    if not matches:
        return None
    if stage is not None:
        for e in matches:
            if e.get("variant_stage") == stage:
                return e
    return matches[0]


def classify_rgb(r, g, b):
    """카드 테두리·아이콘 색상 하나로 등급을 추정한다.

    실버=채도 낮은 회색, 골드=노란빛(R·G 높고 B 낮음),
    프리즘=보라·분홍·청록 등 채도 높은 색. 애매하면 None.
    """
    mx, mn = max(r, g, b), min(r, g, b)
    if mx < 40:
        return None
    sat = (mx - mn) / mx
    if sat < 0.18:
        return "silver"
    if r > 120 and g > 80 and b < r * 0.55 and r >= g:
        return "gold"
    if sat > 0.35:
        return "prismatic"
    return None


def tier_from_color_samples(samples):
    """여러 색상 표본의 다수결로 등급을 정한다 (표본: [(r,g,b),...])."""
    votes = {}
    for rgb in samples or []:
        t = classify_rgb(*rgb[:3])
        if t:
            votes[t] = votes.get(t, 0) + 1
    if not votes:
        return None
    return max(votes, key=votes.get)


def detect_tier(text):
    """등급은 머리글에서만 읽는다.

    설명 속 '8골드를 잃습니다' 같은 문구를 골드 등급으로 오인하면
    프리즘 선택 화면 전체 기준이 틀어지기 때문이다.
    """
    for line in (text or "").splitlines()[:3]:
        low = line.lower()
        if "선택" in line or detect_stage(line) or len(line.strip()) <= 12:
            for word, tier in TIER_WORDS.items():
                if word in low:
                    return tier
    return None


def extract_numbers(text):
    return [float(x) for x in re.findall(r"\d+(?:\.\d+)?", text)]


CONDITION_WORDS = ("다면", "경우", "가득", "종료 시", "종료시", "마다",
                   "전투 후", "전투후", "승리", "패배", "처치", "살아남",
                   "연승", "연패", "없다면", "없으면", "이상", "이하",
                   "활성화", "도달하면", "구매하면", "사망하면", "죽으면")

# 시점만 정해진 조건(종료 시/마다)은 거의 매번 오므로 할인 폭이 작다.
_TIMING_WORDS = ("종료 시", "종료시", "마다", "전투 후", "전투후")
# 조건이 달린 효과는 원래 가치에 예상 충족 확률을 곱한 기대값으로만
# 센다. 종류별 확률은 config.conditional_probability에서 조정한다.
_CONDITION_KINDS = (
    ("bench_full", ("가득 찼", "가득 차", "가득찬", "가득 찬")),
    ("bench_empty", ("대기석에 챔피언이 없다", "대기석이 비", "대기석에 아이템이 없")),
    ("streak", ("연승", "연패")),
    ("win", ("승리",)),
    ("loss", ("패배",)),
    ("kill", ("처치",)),
    ("death", ("사망하면", "죽으면", "사망할 때", "죽을 때")),
    ("survive", ("살아남", "생존하면", "생존할 때")),
    ("no_item", ("아이템이 없는", "아이템을 장착하지 않은", "아이템이 없으면")),
    ("holding", ("보유하면", "보유한 경우", "장착하면", "착용하면",
                 "장착한 경우", "보유 중이면")),
    ("trait", ("활성화하면", "활성화된 경우", "특성이 활성화", "단계에 도달")),
    ("level", ("레벨에 도달", "레벨업하면", "레벨 업하면", "레벨에 오르면")),
    ("purchase", ("구매하면", "구매할 때", "업그레이드하면", "새로고침하면",
                  "새로고침할 때")),
    ("quest", ("퀘스트를 완료", "퀘스트 완료", "달성하면", "모으면")),
    ("threshold", ("이상", "이하", "미만", "초과", "넘으면", "아래로 떨어지면",
                   "떨어지면")),
    ("positioning", ("정확히", "고립된", "짝지어")),
)


def condition_probability(cfg, clause):
    """문구에 붙은 조건의 예상 충족 확률을 돌려준다. 조건이 없으면 None.

    조건부 효과는 원래 가치가 아니라 원래 가치 x 충족 확률인
    기대값으로 센다. 효과에 확률이 명시돼 있으면 그 값을 쓴다.
    """
    clause = clause or ""
    probs = cfg.get("conditional_probability",
                    DEFAULT_CONFIG["conditional_probability"])
    # '45% 확률로 1골드'처럼 명시된 확률. '치명타 확률 15%를 얻습니다'
    # 같은 스탯 표기와 구분하기 위해 '확률로' 형태만 잡는다.
    m = re.search(r"(\d+(?:\.\d+)?)\s*%\s*확률로", clause)
    if m:
        return min(1.0, float(m.group(1)) / 100)
    if "동전을 던져" in clause or "동전 던지기" in clause:
        return 0.5
    for kind, words in _CONDITION_KINDS:
        if any(w in clause for w in words):
            return probs.get(kind, probs.get("default", 0.7))
    if any(w in clause for w in ("다면", "경우", "하면", "되면", "없으면",
                                 "있으면", "일 때", "될 때", "때마다")):
        return probs.get("default", 0.7)
    # '전투 3회 후' 같은 지연은 지연 할인으로 따로 계산한다.
    # 여기서 시점 조건 85%를 또 곱하면 이중 할인이다.
    timing_clause = re.sub(r"전투\s*\d+\s*회\s*후|\d+\s*(?:턴|라운드)\s*후",
                           "", clause)
    if any(w in timing_clause for w in _TIMING_WORDS):
        return probs.get("timing", 0.85)
    return None


def _record_discount(comp, kind, before, value, factor, note, **extra):
    """할인 한 단계를 누적 기록한다.

    덱 적합·조건·지연 할인이 겹쳐도 gross_value는 맨 처음 가치,
    discount_value는 전체 할인분으로 유지하고, 단계별 내역은
    discounts 목록에 남겨 오버레이가 한 줄씩 보여줄 수 있게 한다.
    """
    comp = dict(comp)
    gross = comp.get("gross_value", before)
    comp["value"] = value
    comp["gross_value"] = gross
    comp["discount_value"] = _round1(value - gross)
    entry = {"kind": kind, "before": before, "value": value,
             "factor": round(factor, 3),
             "discount_value": _round1(value - before)}
    entry.update(extra)
    comp["discounts"] = list(comp.get("discounts", [])) + [entry]
    comp["note"] = f"{comp['note']} {note}" if comp.get("note") else note
    return comp


def apply_condition_discount(comp, clause, cfg):
    """조건부 구성요소에 조건 할인(예상 충족 확률)을 적용한다.

    원래 가치(gross_value)와 할인분(discount_value, 음수)을 함께 남겨
    오버레이가 '원래 X점 x 충족 확률 60% = Y점 (-Z점)'으로 보여줄 수 있게 한다.
    """
    p = condition_probability(cfg, clause)
    if p is None or p >= 1:
        return comp
    before = comp["value"]
    value = _round1(before * p)
    note = f"조건 할인: {before:g}점 x 예상 충족 확률 {p * 100:.0f}% " \
           f"= {value:g}점 ({_round1(value - before):g}점). " \
           "조건을 못 채우면 0이다."
    comp = _record_discount(comp, "condition", before, value, p, note,
                            conditional_probability=p)
    comp["conditional_probability"] = p
    comp["label"] = f"{comp['label']} · 조건 할인 {p * 100:.0f}%"
    return comp


def emblem_deck_fit_factor(cfg, stage, choice=False):
    """무작위 상징의 덱 적합 기대 계수와 (적합 확률, 잔존 비율)을 돌려준다."""
    if choice:
        p = cfg.get("emblem_choice_fit_probability", 0.95)
    else:
        table = cfg.get("emblem_deck_fit_probability",
                        DEFAULT_CONFIG["emblem_deck_fit_probability"])
        p = table.get(str(stage), 0.5) if isinstance(table, dict) else table
    salvage = cfg.get("emblem_unfit_value_factor", 0.2)
    return round(p + (1 - p) * salvage, 3), p, salvage


def apply_emblem_deck_fit(comp, cfg, stage, choice=False):
    """무작위 상징에 덱 적합 할인을 적용한다.

    덱에 맞는 특성이 나올 확률만큼만 제값을 치고, 안 맞는 상징은
    방향 전환 등 잔존 가치 비율만큼만 인정한다. 지연 상징은 이 할인
    위에 지연 할인까지 겹쳐 적용된다.
    """
    factor, p, salvage = emblem_deck_fit_factor(cfg, stage, choice)
    if factor >= 1:
        return comp
    before = comp["value"]
    value = _round1(before * factor)
    note = f"덱 적합 할인: {before:g}점 x 적합 계수 {factor:g} " \
           f"(덱에 맞을 확률 {p * 100:.0f}%, 안 맞으면 가치 " \
           f"{salvage * 100:.0f}%만 인정) = {value:g}점 " \
           f"({_round1(value - before):g}점). " \
           "상징에 맞춰 덱 방향을 바꿀 수 있으면 실제 가치는 더 높다."
    comp = _record_discount(comp, "deck_fit", before, value, factor, note,
                            deck_fit_probability=p,
                            unfit_value_factor=salvage)
    comp["deck_fit_probability"] = p
    comp["deck_fit_factor"] = factor
    comp["unfit_value_factor"] = salvage
    comp["label"] = f"{comp['label']} · 덱 적합 할인 {factor * 100:.0f}%"
    return comp


def bench_transform_rounds(cfg, stage, round_num=None):
    """남은 유용한 대기석 변환 라운드 수."""
    table = cfg.get("bench_transform_rounds",
                    DEFAULT_CONFIG["bench_transform_rounds"])
    rounds = table.get(str(stage), 3) if isinstance(table, dict) else table
    typical = cfg.get("typical_augment_round", {}).get(str(stage))
    if round_num and typical:
        rounds = rounds - (round_num - typical)
    return max(1, int(rounds))


def item_transform_probability(cfg, pool="standard_component",
                               item_count=1, rounds=1):
    """아이템 개수·라운드·종류 수로 원하는 아이템이 나올 확률을 계산한다.

    일반 조합 아이템(8종)과 뒤집개/프라이팬(2종)은 변환 풀이 분리돼
    있다. 따라서 pool을 섞어 계산하지 않는다.
    """
    pools = cfg.get("item_transform_pools",
                    DEFAULT_CONFIG["item_transform_pools"])
    info = pools.get(pool, {})
    types = max(1, int(info.get("types", 8)))
    desired = min(types, max(1, int(info.get("desired_types", 1))))
    item_count = max(1, int(item_count or 1))
    rounds = max(1, int(rounds or 1))
    trials = item_count * rounds
    p_one = desired / types
    p_eventual = 1 - (1 - p_one) ** trials
    return {
        "pool": pool,
        "types": types,
        "desired_types": desired,
        "item_count": item_count,
        "rounds": rounds,
        "trials": trials,
        "probability_one": round(p_one, 4),
        "probability_eventual": round(p_eventual, 4),
    }


def bench_item_transform_factor(cfg, stage, item_count=1, round_num=None,
                                pool="standard_component"):
    """대기석 변환 기대 계수와 (성공 확률, 잔존 비율, 확률 상세)."""
    rounds = bench_transform_rounds(cfg, stage, round_num)
    detail = item_transform_probability(cfg, pool, item_count, rounds)
    p = detail["probability_eventual"]
    salvage = cfg.get("bench_item_unfit_value_factor", 0.2)
    factor = round(p + (1 - p) * salvage, 3)
    return factor, p, salvage, detail


def apply_bench_item_transform_risk(comp, cfg, stage, item_count=1,
                                    round_num=None,
                                    pool="standard_component"):
    """판도라식 대기석 변환에 원하는 아이템을 못 뽑을 위험을 할인한다.

    변환 고점은 원하는 아이템이 나왔을 때의 값일 뿐이다. 성공 확률은
    종류 수(일반 8종/뒤집개·프라이팬 2종), 변환 가능한 아이템 개수,
    남은 변환 라운드로 계산한다.
    """
    factor, p, salvage, detail = bench_item_transform_factor(
        cfg, stage, item_count, round_num, pool)
    if factor >= 1:
        return comp
    before = comp["value"]
    value = _round1(before * factor)
    pool_label = ("뒤집개/프라이팬 2종" if pool == "special_component"
                  else f"일반 조합 {detail['types']}종"
                  if pool == "standard_component" else f"{detail['types']}종")
    note = (f"무작위 위험 할인: {pool_label} 중 원하는 "
            f"{detail['desired_types']}종, 아이템 {detail['item_count']}개 x "
            f"{detail['rounds']}라운드 = {detail['trials']}회, "
            f"성공 확률 {p * 100:.1f}%. "
            f"{before:g}점 x 기대 계수 {factor:g} = {value:g}점 "
            f"({_round1(value - before):g}점). "
            "뒤집개/프라이팬은 그 안에서만 변환되며 일반 조합 아이템과 "
            "서로 바뀌지 않는다.")
    comp = _record_discount(comp, "random_item_risk", before, value, factor,
                            note, desired_probability=p,
                            unfit_value_factor=salvage,
                            transform_pool=pool,
                            transform_types=detail["types"],
                            transform_desired_types=detail["desired_types"],
                            transform_item_count=detail["item_count"],
                            transform_rounds=detail["rounds"],
                            transform_trials=detail["trials"],
                            transform_probability_one=detail["probability_one"])
    comp["desired_probability"] = p
    comp["random_item_factor"] = factor
    comp["unfit_value_factor"] = salvage
    comp["transform_pool"] = pool
    comp["transform_types"] = detail["types"]
    comp["transform_desired_types"] = detail["desired_types"]
    comp["transform_item_count"] = detail["item_count"]
    comp["transform_rounds"] = detail["rounds"]
    comp["transform_trials"] = detail["trials"]
    comp["label"] = f"{comp['label']} · 무작위 위험 할인 {factor * 100:.0f}%"
    return comp


def detect_round(text):
    """화면 글자에서 '2-1' 같은 표기를 찾아 (스테이지, 라운드)를 돌려준다."""
    m = re.search(r"\b([234])\s*[-–]\s*([1-7])\b", text or "")
    return (int(m.group(1)), int(m.group(2))) if m else (None, None)


def effective_remaining_turns(cfg, stage, round_num=None):
    """조건부 반복 효과가 터질 수 있는 남은 기회 턴 수.

    전형적인 증강 라운드보다 늦게 고르면 지난 턴만큼 기회가 줄고,
    일찍 고르면 그만큼 늘어난다.
    """
    table = cfg.get("conditional_remaining_turns") or \
        cfg.get("conditional_expected_triggers") or {}
    base = table.get(str(stage), 6)
    typical = cfg.get("typical_augment_round", {}).get(str(stage))
    if round_num and typical:
        base = base - (round_num - typical)
    return max(1, int(base))


def parse_delay_turns(clause):
    """'전투 3회 후'·'3턴 후'·'3라운드 후'에서 지연 턴 수를 읽는다."""
    m = re.search(r"전투\s*(\d+)\s*회\s*후|(\d+)\s*(?:턴|라운드)\s*후",
                  clause or "")
    if not m:
        return 0
    return int(m.group(1) or m.group(2))


def _arrival_label(stage, round_num, delay_turns):
    if not stage or not round_num or not delay_turns:
        return None
    total = (round_num - 1) + delay_turns
    return f"{stage + total // 7}-{total % 7 + 1}"


def apply_delay_discount(comp, delay_turns, cfg, stage=None, round_num=None):
    """지연 보상에 턴 수만큼 복리 할인을 적용한다.

    원래 가치와 할인분을 남겨 '3턴 후 도착, 원래 15점 x 0.95^3 = 12.9점'
    으로 보여줄 수 있게 한다.
    """
    if not delay_turns:
        return comp
    per_turn = cfg.get("delayed_discount_per_turn", 0.05)
    factor = (1 - per_turn) ** delay_turns
    before = comp["value"]
    value = _round1(before * factor)
    arrival = _arrival_label(stage, round_num, delay_turns)
    when = f"{delay_turns}턴 후" + (f"({arrival}쯤)" if arrival else "")
    note = f"지연 할인: {when} 도착해 그만큼 늦게 쓴다. " \
           f"{before:g}점 x {1 - per_turn:g}^{delay_turns} " \
           f"= {value:g}점 ({_round1(value - before):g}점)."
    comp = _record_discount(comp, "delay", before, value, factor, note,
                            delay_turns=delay_turns, arrival=arrival)
    comp["delay_turns"] = delay_turns
    comp["delay_factor"] = round(factor, 3)
    comp["arrival"] = arrival
    if "지연 할인" not in comp["label"]:
        comp["label"] = f"{comp['label']} · 지연 할인"
    return comp


def _maybe_delay(comp, clause, cfg, stage, round_num):
    if comp.get("value", 0) == 0:
        return comp
    return apply_delay_discount(comp, parse_delay_turns(clause), cfg,
                                stage, round_num)


def turn_based_conditional_xp(cfg, stage, round_num, xp, clause):
    """턴마다 조건을 채워야 받는 경험치를 턴 단위로 합산한다.

    남은 기회 턴마다 '경험치 x 그 턴의 충족 확률'을 더하되, 확률과
    늦게 받는 경험치의 가치를 턴마다 조금씩 낮춘다. 조건을 못 채운
    턴은 0이므로, 매 턴 받는다고 가정한 원래 가치보다 낮아진다.
    """
    turns = effective_remaining_turns(cfg, stage, round_num)
    p0 = condition_probability(cfg, clause)
    if p0 is None:
        p0 = cfg.get("conditional_probability", {}).get("default", 0.7)
    p_decay = cfg.get("conditional_probability_decay_per_turn", 0.97)
    v_decay = cfg.get("conditional_value_decay_per_turn", 0.98)
    xp_gold = cfg["xp_gold_each"]
    gross = _round1(xp * turns * xp_gold)
    expected_triggers = sum(p0 * p_decay ** t for t in range(turns))
    value = _round1(sum(xp * xp_gold * p0 * (p_decay * v_decay) ** t
                        for t in range(turns)))
    bench = "가득" in (clause or "")
    label = (f"대기석 가득 시 경험치 {xp:g}/턴" if bench
             else f"조건 충족 시 경험치 {xp:g}/턴")
    note = (f"턴 계산: 남은 기회 {turns}턴 동안 턴마다 경험치 {xp:g}, "
            f"첫 턴 충족 확률 {p0 * 100:.0f}%가 턴마다 낮아져 "
            f"예상 충족 {expected_triggers:.1f}회"
            f"(경험치 약 {xp * expected_triggers:.1f}). "
            f"늦게 받는 경험치 할인까지 적용해 {value:g}점 "
            f"(매 턴 받는다고 치면 {gross:g}점, "
            f"{_round1(value - gross):g}점). 못 채운 턴은 0이다.")
    return {
        "label": f"{label} · 남은 기회 {turns}턴 · 조건 할인",
        "value": value,
        "gross_value": gross,
        "conditional_probability": p0,
        "discount_value": _round1(value - gross),
        "turn_based": True,
        "remaining_turns": turns,
        "per_turn_xp": xp,
        "expected_triggers": _round1(expected_triggers),
        "note": note,
    }


def _clauses(t):
    return [c.strip() for c in re.split(r"[.。\n]", t) if c.strip()]


def combat_points_to_gold(cfg, stage, tier, combat_points):
    """전투 점수는 변환 없이 그대로 점수로 쓴다.

    돈/전투 평균 비율을 곱하면 스탯 30점이 50점으로 부풀어, 한 명만
    받는 제한을 곱해도 원래 점수보다 커지는 오류가 생긴다.
    """
    return combat_points


def _stat_kwargs(text):
    stat_keys = [("공격력", "ad"), ("주문력", "ap"),
                 ("공격 속도", "attack_speed"), ("공격속도", "attack_speed"),
                 ("피해 증폭", "amp"), ("체력", "hp"),
                 ("내구력", "durability"), ("방어력", "armor"),
                 ("마법 저항력", "mr"), ("마나 재생", "mana_regen")]
    kwargs = {}
    for word, key in stat_keys:
        m = re.search(re.escape(word) + r"(?:을|를|이|가)?\s*(\d+(?:\.\d+)?)",
                      text or "")
        if m:
            kwargs[key] = float(m.group(1))
    return kwargs


def _combat_points(cfg, kwargs):
    s = cfg["stat_points"]
    return (
        max(kwargs.get("ad", 0) / s["ad_pct_per_point"],
            kwargs.get("ap", 0) / s["ap_pct_per_point"])
        + kwargs.get("attack_speed", 0) / s["as_pct_per_point"]
        + kwargs.get("amp", 0) / s["amp_pct_per_point"]
        + kwargs.get("hp", 0) / s["hp_per_point"]
        + kwargs.get("durability", 0) / s["durability_pct_per_point"]
        + max(kwargs.get("armor", 0) / s["armor_per_point"],
              kwargs.get("mr", 0) / s["mr_per_point"])
        + kwargs.get("mana_regen", 0) * s["mana_regen_points_each"]
    )


def _stat_scope(text):
    t = text or ""
    if ("뒤집개" in t and "프라이팬" in t and
            any(w in t for w in ("보유", "착용", "장착", "아이템이",
                                  "아이템은", "프라이팬이", "프라이팬은"))):
        return "spatula_pan_holders", "뒤집개/프라이팬 보유자 스탯"
    if any(w in t for w in ("해당 칸에 있는 챔피언", "챔피언 1명",
                            "한 챔피언", "가장 강한 챔피언")):
        return "single_champion", "챔피언 1명 스탯"
    return "team", "팀 전체 스탯"


def _stat_component(text, cfg, stage, tier, round_num):
    kwargs = _stat_kwargs(text)
    if not kwargs:
        return None
    points = _round1(_combat_points(cfg, kwargs))
    if points <= 0:
        return None
    scope, label = _stat_scope(text)
    factors = cfg.get("combat_scope_factor",
                      DEFAULT_CONFIG["combat_scope_factor"])
    scope_factor = factors.get(scope, 1.0)
    # 스탯 점수는 변환으로 키우지 않는다. 범위 제한이면 내려가기만 한다.
    value = _round1(points * scope_factor)
    comp = {
        "label": label,
        "value": value,
        "gross_value": points,
        "discount_value": _round1(value - points),
        "combat_points": points,
        "scope": scope,
        "scope_factor": scope_factor,
        "note": (f"스탯 {points:g}점, 범위 계수 {scope_factor:g} 적용 "
                 f"= {value:g}점."),
    }
    if scope_factor < 1:
        comp["discounts"] = [{
            "kind": "scope", "before": points, "value": value,
            "factor": scope_factor,
            "discount_value": _round1(value - points),
            "combat_points": points,
            "scope": scope,
        }]
        comp["label"] = f"{label} · 범위 할인 {scope_factor * 100:.0f}%"
    clause = next((c for c in _clauses(text)
                   if _stat_kwargs(c)), text)
    # 같은 문장 뒤의 처치 골드 조건을 앞의 스탯까지 할인하지 않는다.
    clause = re.sub(r"처치\s*관여\s*\d+(?:\.\d+)?\s*회마다.*$", "", clause)
    comp = apply_condition_discount(comp, clause, cfg)
    return _maybe_delay(comp, clause, cfg, stage, round_num)


def _repeat_takedown_gold_component(text, cfg, stage, round_num):
    """'처치 관여 N회마다 M골드'를 남은 전투 수 x 판당 관여로 계산한다.

    예: 4-2는 2명 떨어지는 평균 라운드 5-2까지 7판 x 판당 관여
    5회 = 예상 관여 35회. 5회마다 1골드면 7골드, 실현 계수 0.85
    적용 6.0점.
    """
    m = re.search(r"처치\s*관여\s*(\d+(?:\.\d+)?)\s*회마다\s*"
                  r"(\d+(?:\.\d+)?)\s*골드", text or "")
    if not m:
        return None
    per, gold = float(m.group(1)), float(m.group(2))
    table = cfg.get("remaining_combats",
                    DEFAULT_CONFIG["remaining_combats"])
    combats = table.get(str(stage), 10) if isinstance(table, dict) else table
    typical = cfg.get("typical_augment_round", {}).get(str(stage))
    if round_num and typical and round_num > typical:
        combats = max(1, combats - (round_num - typical))
    per_combat = cfg.get("takedowns_per_combat",
                         DEFAULT_CONFIG["takedowns_per_combat"])
    expected = combats * per_combat
    gross = _round1(expected / per * gold)
    factor = cfg.get("repeat_gold_realization_factor", 0.85)
    value = _round1(gross * factor)
    return {
        "label": "처치 골드",
        "value": value,
        "gross_value": gross,
        "discount_value": _round1(value - gross),
        "remaining_combats": combats,
        "takedowns_per_combat": per_combat,
        "expected_takedowns": expected,
        "takedowns_per_gold": per,
        "gold_per_trigger": gold,
        "realization_factor": factor,
        "discounts": [{
            "kind": "repeat_realization", "before": gross, "value": value,
            "factor": factor, "discount_value": _round1(value - gross),
            "remaining_combats": combats,
            "takedowns_per_combat": per_combat,
            "expected_takedowns": expected, "takedowns_per_gold": per,
        }],
        "note": (f"처치 골드: 남은 전투 {combats:g}판 x 판당 관여 "
                 f"{per_combat:g}회 = 예상 관여 {expected:g}회, "
                 f"{per:g}회마다 {gold:g}골드 = {gross:g}점, "
                 f"실현 계수 {factor:g} 적용 = {value:g}점."),
    }



def parse_components(text, cfg, stage, tier, round_num=None):
    """설명 전체를 골드 환산 구성요소 목록으로 쪼갠다.

    조건부·반복·손실·증강 획득처럼 한 줄 수치로 못 잡는 효과를
    빠뜨리지 않기 위한 것이다. 각 항목: {label, value, note?}
    value는 골드 환산 점수다. round_num은 남은 기회 턴 수와
    지연 보상 도착 시점을 계산하는 데 쓴다.
    """
    t = (text or "").replace(",", "")
    comps = []
    stage_base = cfg["stage_base"][str(stage)]

    # 무작위/추가 증강 획득: 그 등급 증강의 평균값으로 환산
    for word, gtier in (("프리즘", "prismatic"), ("골드", "gold"),
                        ("실버", "silver")):
        if re.search(word + r"\s*증강[^.]{0,12}(얻|획득|받)", t):
            avg = averages(cfg, stage, gtier)["money_gold"]
            val = _round1(avg * cfg.get("random_augment_factor", 1.0))
            clause = next((c for c in _clauses(t)
                           if word + " 증강" in c.replace("  ", " ")), t)
            comps.append(_maybe_delay(apply_condition_discount(
                {"label": f"무작위 {word} 증강 획득(평균값)",
                 "value": val,
                 "note": "실제로 뽑히는 증강에 따라 달라짐"}, clause, cfg),
                clause, cfg, stage, round_num))
            break

    # 상징(엠블럼): 즉시 받는 것과 N턴 후 받는 것을 구분한다.
    # 무작위 상징은 덱에 맞는 특성이 나올 확률만큼 덱 적합 할인을 받고,
    # 지연분은 그 위에 도착까지의 턴 수만큼 복리 할인까지 겹친다
    # (예: 2스테이지 무작위 상징 3턴 후 = 15 x 적합 0.68 x 0.95^3).
    # 직접 고르거나 특정 특성 상징이면 고르는 쪽이 덱을 아니까 할인이 작다.
    emblem_gold = cfg.get("emblem_gold", 15)
    m = re.search(r"상징\s*(\d+)\s*개", t)
    if m:
        n = int(m.group(1))
        clause = next((c for c in _clauses(t) if "상징" in c), "")
        is_random = "무작위" in clause or "무작위" in t
        choice = not is_random
        kind_label = "무작위 상징" if is_random else "상징"
        first_delay = parse_delay_turns(clause)
        # '전투 3회 후 상징 1개'처럼 첫 상징 자체가 지연 보상이면
        # 즉시분으로 세지 않는다.
        if first_delay and not re.search(r"즉시[^.]{0,12}상징|상징[^.]{0,12}즉시", clause):
            comps.append(apply_delay_discount(apply_condition_discount(
                apply_emblem_deck_fit(
                    {"label": f"{first_delay}턴 후 {kind_label} {n}개",
                     "value": _round1(n * emblem_gold)},
                    cfg, stage, choice),
                clause, cfg),
                first_delay, cfg, stage, round_num))
        else:
            comps.append(apply_condition_discount(apply_emblem_deck_fit(
                {"label": f"{kind_label} {n}개(즉시)",
                 "value": _round1(n * emblem_gold)}, cfg, stage, choice),
                clause, cfg))
        m2 = re.search(r"(?:전투\s*(\d+)\s*회|(\d+)\s*(?:턴|라운드))\s*후"
                       r"[^.]{0,12}?(\d+)\s*개\s*더", t)
        if m2:
            delay_turns = int(m2.group(1) or m2.group(2))
            n2 = int(m2.group(3))
            comps.append(apply_delay_discount(apply_condition_discount(
                apply_emblem_deck_fit(
                    {"label": f"{delay_turns}턴 후 {kind_label} {n2}개",
                     "value": _round1(n2 * emblem_gold)},
                    cfg, stage, choice),
                clause, cfg),
                delay_turns, cfg, stage, round_num))

    # 챔피언 지급: 단계 x 명수 = 상점가 환산
    for m in re.finditer(r"(\d+)\s*단계\s*챔피언\s*(\d+)\s*명", t):
        cost, n = int(m.group(1)), int(m.group(2))
        clause = next((c for c in _clauses(t)
                       if f"{cost}단계" in c.replace(" ", "")
                       or "챔피언" in c and "획득" in c), "")
        comps.append(_maybe_delay(apply_condition_discount(
            {"label": f"{cost}단계 챔피언 {n}명",
             "value": cost * n * cfg.get("champion_gold_per_cost", 1)},
            clause, cfg), clause, cfg, stage, round_num))

    repeat_gold = _repeat_takedown_gold_component(t, cfg, stage, round_num)
    if repeat_gold:
        comps.append(repeat_gold)

    # 골드 획득/손실 (증강 획득 문구의 등급 단어와 겹치지 않게 숫자+골드만)
    for clause in _clauses(t):
        if repeat_gold and "처치" in clause and "회마다" in clause:
            continue
        for m in re.finditer(r"(\d+(?:\.\d+)?)\s*골드", clause):
            amount = float(m.group(1))
            if re.search(r"잃|소모|지불|차감", clause):
                comps.append(apply_condition_discount(
                    {"label": f"{amount:g}골드 손실", "value": -amount},
                    clause, cfg))
            elif re.search(r"획득|얻|받|증가", clause):
                comps.append(_maybe_delay(apply_condition_discount(
                    {"label": f"{amount:g}골드 획득", "value": amount},
                    clause, cfg), clause, cfg, stage, round_num))

    # 경험치: 조건부 반복 vs 즉시
    for clause in _clauses(t):
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:의\s*)?경험치", clause) or \
            re.search(r"경험치\s*(\d+(?:\.\d+)?)", clause)
        if not m:
            continue
        xp = float(m.group(1))
        if any(w in clause for w in CONDITION_WORDS):
            # 턴마다 조건을 채워야 받는 경험치는 남은 기회 턴 수와
            # 턴별 충족 확률·가치 감소를 반영해 합산한다.
            comps.append(turn_based_conditional_xp(
                cfg, stage, round_num, xp, clause))
        else:
            comps.append(_maybe_delay(
                {"label": f"경험치 {xp:g}",
                 "value": xp * cfg["xp_gold_each"]},
                clause, cfg, stage, round_num))

    # 리롤/새로고침
    m = re.search(r"(?:리롤|새로고침)\s*(\d+)\s*회", t)
    if m:
        n = int(m.group(1))
        clause = next((c for c in _clauses(t)
                       if "리롤" in c or "새로고침" in c), "")
        comps.append(_maybe_delay(apply_condition_discount(
            {"label": f"새로고침 {n}회",
             "value": n * cfg["reroll_gold_each"]}, clause, cfg),
            clause, cfg, stage, round_num))

    # 아이템 지급 (상징은 위에서 따로 셌으므로 제외)
    item_words = [("찬란한 아이템", "radiant"), ("유물 아이템", "artifact"),
                  ("완성 아이템", "completed"), ("조합 아이템", "component"),
                  ("재료 아이템", "component"), ("뒤집개", "spatula"),
                  ("프라이팬", "spatula")]
    gained_component_count = 0
    gained_special_count = 0
    for word, key in item_words:
        # 획득 문장이 있는 절에서만 센다. '뒤집개 및 프라이팬이 스탯을
        # 얻습니다' 같은 스탯 문장을 아이템 지급으로 또 세지 않는다.
        clause = next((c for c in _clauses(t)
                       if word in c and re.search(r"획득|얻|받|모루", c)
                       and not _stat_kwargs(c)), "")
        if not clause:
            continue
        m = re.search(re.escape(word) + r"\s*(\d+)?\s*개?", clause)
        if not m:
            continue
        n = int(m.group(1)) if m.group(1) else 1
        if key == "component":
            gained_component_count += n
        if key == "spatula":
            gained_special_count += n
        pts = cfg["item_points"][key]
        comp = {"label": f"{word} {n}개",
                "value": _round1(n * pts * stage_base)}
        if key == "spatula":
            # 뒤집개/프라이팬 자체는 상징 방향이 덱과 맞아야 제값을 한다.
            comp = apply_emblem_deck_fit(comp, cfg, stage, choice=False)
        comps.append(_maybe_delay(apply_condition_discount(
            comp, clause, cfg), clause, cfg, stage, round_num))

    # 판도라식 대기석 변환: 아이템 자체가 아니라 무작위 교체 선택권이다.
    # 고점 가치(스테이지별 추정)를 그대로 더하지 않고, 원하는 아이템을
    # 뽑지 못할 위험을 할인한 기대값만 반영한다.
    if re.search(r"대기석(?:의|에\s*있는)?[^.]{0,24}아이템[^.]{0,24}"
                 r"(?:무작위|랜덤)[^.]{0,24}(?:변|바뀌)", t):
        gross_table = cfg.get(
            "bench_item_transform_gross_value",
            DEFAULT_CONFIG["bench_item_transform_gross_value"])
        gross = gross_table.get(str(stage), 10) \
            if isinstance(gross_table, dict) else gross_table
        # 변환 가능한 아이템 개수는 설명에서 확인되는 획득 조합 아이템
        # 개수를 우선 쓴다. 기존 대기석 아이템 수는 화면 글자만으로
        # 알 수 없어 임의로 더하지 않는다.
        pool = ("special_component"
                if re.search(r"대기석[^.]{0,20}(뒤집개|프라이팬)", t)
                else "standard_component")
        item_count = (gained_special_count if pool == "special_component"
                      else gained_component_count) or cfg.get(
            "assumed_bench_item_count", 1)
        comps.append(apply_bench_item_transform_risk(
            {"label": "대기석 변환", "value": _round1(float(gross))},
            cfg, stage, item_count=item_count, round_num=round_num,
            pool=pool))

    stat_comp = _stat_component(t, cfg, stage, tier, round_num)
    if stat_comp:
        comps.append(stat_comp)

    def order(comp):
        label = comp.get("label", "")
        if "증강 획득" in label:
            return 0
        if "상징" in label:
            return 1
        if "챔피언" in label:
            return 2
        if "아이템" in label and "대기석 변환" not in label:
            return 3
        if "뒤집개" in label or "프라이팬" in label:
            return 3
        if "골드" in label:
            return 4
        if "경험치" in label:
            return 5
        if "새로고침" in label:
            return 6
        if "대기석 변환" in label:
            return 7
        if "스탯" in label:
            return 8
        if "처치 골드" in label:
            return 9
        return 10

    return sorted(comps, key=order)


def _is_composite(text, comps):
    # 후보 가치는 종류와 상관없이 골드 환산으로 통일한다.
    # 돈/전투/아이템 점수를 섞어 표시하면 기준과 이득 점수가 어긋난다.
    return bool(comps)


def parse_offer(text, cfg=None, stage=2, tier="silver", round_num=None):
    """증강/아이템 설명 문구에서 종류와 수치를 추정한다.

    반환: dict(kind, kwargs, raw) 또는 None. 추정이므로 확인 필요.
    조건부·복합 효과는 kind="composite"로 구성요소 breakdown을 함께 낸다.
    """
    cfg = cfg or load_config()
    comps = parse_components(text, cfg, stage, tier, round_num)
    if _is_composite(text, comps):
        return {"kind": "composite", "kwargs": {"components": comps},
                "raw": text}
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


def score_composite(cfg, stage, tier, components):
    """복합 효과를 골드 환산 합계로, 기준은 돈 증강 평균과 비교한다."""
    value = _round1(sum(c["value"] for c in components))
    avg = averages(cfg, stage, tier)["money_gold"]
    r = _result("composite", value, avg)
    r["breakdown"] = components
    r["notes"] = [c["note"] for c in components if c.get("note")]
    return r


def evaluate_offer(cfg, stage, tier, offer):
    if offer is None:
        return None
    if offer["kind"] == "composite":
        # 구성요소별로 이미 조건 할인이 적용돼 있다.
        return score_composite(cfg, stage, tier, **offer["kwargs"])
    if offer["kind"] == "money":
        r = score_money(cfg, stage, tier, **offer["kwargs"])
    elif offer["kind"] == "combat":
        r = score_combat(cfg, tier, **offer["kwargs"])
    elif offer["kind"] == "item":
        r = score_items(cfg, tier, **offer["kwargs"])
    else:
        return None
    # 단순 효과라도 설명에 조건이 붙어 있으면 예상 충족 확률을 곱한다.
    comp = apply_condition_discount(
        {"label": "조건부 효과", "value": r["value"]},
        offer.get("raw", ""), cfg)
    if "conditional_probability" in comp:
        discounted = _result(offer["kind"], comp["value"], r["avg"])
        discounted["breakdown"] = [comp]
        discounted["notes"] = [comp["note"]]
        return discounted
    return r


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
    # 긴 이름 먼저: '무작위 상자 II'가 '무작위 상자'로 잡히지 않게
    for key in sorted(table, key=len, reverse=True):
        val = table[key]
        if _norm(key) == target or _norm(key) in target or target in _norm(key):
            return val.get("tier") if isinstance(val, dict) else val
    return None


def detect_stage(text):
    """화면 글자에서 '2-1' 같은 라운드 표기를 찾아 스테이지를 추정한다."""
    return detect_round(text)[0]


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


def analyze_screen_text(cfg, tier_data, text, stage=2, tier="silver", color_samples=None):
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
    _det_stage, round_num = detect_round(text)
    stage = _det_stage or stage
    # 머리글 등급 단어 > 카드 색상 > 입력값. 이름 등록부는 후보별로 최우선.
    header_tier = detect_tier(text)
    color_tier = tier_from_color_samples(color_samples)
    tier = header_tier or color_tier or tier
    lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]
    # 이름 목록: 메타 티어표 + patch_data의 augment_effects +
    # 전체 증강 계산 방식 데이터(augment_calculations)의 이름 전부
    effects = load_patch_data().get("augment_effects", {})
    calc_names = [e["name_ko"] for e in augment_calculation_entries()]
    known = list(dict.fromkeys(
        list(tier_data.get("augments", {})) + list(effects) + calc_names))
    aug_names = find_named(text, {"augments": {n: None for n in known}},
                           "augments")

    def name_of(line):
        best = None
        for n in known:
            if _norm(n) and _norm(n) in _norm(line):
                if best is None or len(n) > len(best):
                    best = n
        return best

    # 후보 블록으로 묶기: 증강 이름 줄에서 새 블록, 뒤 설명 줄은 같은 블록.
    # 설명이 여러 줄로 쪼개져 OCR돼도 조건부 효과를 한 후보로 계산한다.
    blocks = []
    for line in lines:
        if detect_stage(line) and len(line) <= 12:
            continue
        nm = name_of(line)
        # 이름만 있는 줄(설명 수치 없음)이면 새 후보 시작
        if nm and len(_norm(line)) <= len(_norm(nm)) + 2:
            blocks.append({"name": nm, "lines": [line]})
        elif blocks and (
                not parse_offer(" ".join(blocks[-1]["lines"]), cfg, stage, tier,
                                round_num)
                or any(k in line for k in
                       ("경험치", "잃", "가득", "종료", "전투", "개 더",
                        "추가로", "또한", "상징", "획득", "골드", "아이템",
                        "변합니다", "변환"))):
            # 아직 수치 없는 블록의 설명 줄, 또는 조건부·추가 효과 줄은
            # 같은 후보로 붙인다. 그 외 줄(아이템 이름 등)은 새 블록.
            blocks[-1]["lines"].append(line)
        else:
            blocks.append({"name": nm, "lines": [line]})

    candidates = []
    for block in blocks:
        raw = " ".join(block["lines"])
        name = block["name"] or name_of(raw)
        # 카드 자체 등급: 이름 등록부 최우선 (설명 속 획득 등급과 분리)
        cand_tier = augment_rarity(name) or tier
        calc = augment_calculation_of(name, stage) if name else None
        offer = parse_offer(raw, cfg, stage, cand_tier, round_num)
        if not offer and calc and calc.get("effect_ko"):
            # 설명을 못 읽어도 이름만 알면 등록된 효과 문구로 계산한다.
            # 조건부 효과는 parse_components가 충족 확률을 곱한다.
            offer = parse_offer(calc["effect_ko"], cfg, stage, cand_tier,
                                round_num)
        if not offer:
            continue
        r = evaluate_offer(cfg, stage, cand_tier, offer)
        candidates.append({
            "name": name, "kind": offer["kind"], "raw": raw,
            "tier": cand_tier,
            "value": r["value"], "avg": r["avg"], "diff": r["diff"],
            "diff_label": r["diff_label"], "ratio": r["ratio"],
            "value_tier": value_tier(cfg, r["ratio"]),
            "verdict": verdict(r["ratio"]),
            "meta_tier": (meta_tier_of(tier_data, name) if name else None)
                         or (calc.get("meta_tier") if calc else None),
            "breakdown": r.get("breakdown", []),
            "notes": r.get("notes", []),
            "calculation": ({k: calc.get(k) for k in
                             ("methods", "conditional", "delay_turns",
                              "random", "repeat", "calculable", "formula")}
                            if calc else None),
            "recommended": False,
        })
        if len(candidates) >= 3:
            break

    # 수치 문구를 못 읽었지만 이름만 찾은 증강도 후보로 보여준다.
    # 전체 증강 이름이 등록돼 있어 설명 속 단어가 이름으로 오탐될 수
    # 있으므로, 이름만 있는 줄로 나타난 경우에만 후보로 삼는다.
    if len(candidates) < 3:
        shown = {_norm(c["name"]) for c in candidates if c["name"]}
        name_lines = {_norm(name_of(ln)) for ln in lines
                      if name_of(ln) and
                      len(_norm(ln)) <= len(_norm(name_of(ln))) + 2}
        for n in aug_names:
            if _norm(n) in shown or _norm(n) not in name_lines:
                continue
            cand_tier = augment_rarity(n) or tier
            calc = augment_calculation_of(n, stage)
            offer = (parse_offer(calc["effect_ko"], cfg, stage, cand_tier,
                                 round_num)
                     if calc and calc.get("effect_ko") else None)
            if offer:
                r = evaluate_offer(cfg, stage, cand_tier, offer)
                candidates.append({
                    "name": n, "kind": offer["kind"], "raw": n,
                    "tier": cand_tier,
                    "value": r["value"], "avg": r["avg"], "diff": r["diff"],
                    "diff_label": r["diff_label"], "ratio": r["ratio"],
                    "value_tier": value_tier(cfg, r["ratio"]),
                    "verdict": verdict(r["ratio"]),
                    "meta_tier": meta_tier_of(tier_data, n)
                                 or (calc.get("meta_tier") if calc else None),
                    "breakdown": r.get("breakdown", []),
                    "notes": r.get("notes", []),
                    "calculation": {k: calc.get(k) for k in
                                    ("methods", "conditional", "delay_turns",
                                     "random", "repeat", "calculable",
                                     "formula")},
                    "recommended": False,
                })
            else:
                candidates.append({
                    "name": n, "kind": None, "raw": n, "value": None,
                    "tier": cand_tier,
                    "avg": None, "diff": None,
                    "diff_label": diff_label(None),
                    "ratio": None, "value_tier": None,
                    "verdict": "수치 미확인",
                    "meta_tier": meta_tier_of(tier_data, n)
                                 or (calc.get("meta_tier") if calc else None),
                    "breakdown": [], "notes": [],
                    "calculation": ({k: calc.get(k) for k in
                                     ("methods", "conditional", "delay_turns",
                                      "random", "repeat", "calculable",
                                      "formula")} if calc else None),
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
    cand_tiers = [c.get("tier") for c in candidates if c.get("tier")]
    if cand_tiers:
        tier = max(set(cand_tiers), key=cand_tiers.count)
    return {"stage": stage, "round": round_num, "tier": tier,
            "candidates": candidates, "items": items}
