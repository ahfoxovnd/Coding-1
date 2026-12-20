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
    # 근거 있는 계수만 둔다. 출처는 patch_data.json의 coefficient_basis.
    # 등급 가치·스테이지 기준값·전투 평균·아이템 점수·스탯 환산은
    # 영상(https://youtu.be/QZbFXcQ-Wp8) 공식이다.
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
    # 게임 규칙: 새로고침 1회 2골드, 경험치 4에 4골드(1당 1골드),
    # 챔피언 가격은 단계와 같은 골드다.
    "reroll_gold_each": 2,
    "xp_gold_each": 1,
    "champion_gold_per_cost": 1,
    # 변환 풀 종류 수만 둔다. 일반 조합 8종, 뒤집개/프라이팬 2종,
    # 일반 완성 아이템은 8종에서 중복 허용 2개 조합 8x9/2=36종,
    # 뒤집개/프라이팬 상징은 각각 조합 아이템 8종과 결합해 8종이다.
    # 변환 가치는 종류 수 확률로 계산하고, 쓸 만한 종류 수는 (추정)이다.
    "item_transform_pools": {
        "standard_component": {"types": 8},
        "special_component": {"types": 2},
        "standard_completed": {"types": 36},
        "spatula_emblem": {"types": 8},
        "pan_emblem": {"types": 8},
    },
    # 남은 라운드: 순위별 탈락 중앙값 라운드(1~8위 37,37,34,33,30,28,27,26,
    # 세트18 랭크 110,328판 실측)의 평균 31.5를 기대 종료 라운드로 쓴다.
    # https://tftsense.gg/study-hall/how-long-is-a-tft-game/
    "expected_last_round_index": 31.5,
    # 한 명 적용 계수: 메인 딜러 한 명이 전체 딜의 70~80%를
    # 담당한다는 기준의 중간값 0.75를 쓴다 (추정).
    "main_dealer_damage_share": {"min": 0.70, "max": 0.80},
    # 조건 확률: 승리/패배/동전/명시 확률은 대칭·문구 근거, 나머지는 (추정).
    "conditional_probability": {
        "bench_full": 0.6, "bench_empty": 0.5, "streak": 0.5,
        "win": 0.5, "loss": 0.5, "kill": 0.6, "death": 0.6,
        "survive": 0.6, "no_item": 0.5, "holding": 0.7, "trait": 0.6,
        "level": 0.8, "purchase": 0.7, "quest": 0.6, "threshold": 0.6,
        "positioning": 0.6, "timing": 1.0, "other": 0.7,
    },
    # 상징 덱 적합 확률·안 맞는 상징 잔존 가치·선택 상징 적합도는 (추정).
    "emblem_fit_probability": {"2": 0.6, "3": 0.5, "4": 0.4},
    "emblem_unfit_residual": 0.2,
    "emblem_choice_fit": 0.95,
    # 대기석 변환: 종류 수는 확인, 쓸 만한 종류 수·유효 라운드·잔존 가치는 (추정).
    "bench_transform": {"desired_types": 3, "effective_rounds": 3,
                        "unfit_residual": 0.2},
    # 처치 관여: 라운드당 5~6회(사용자 실측 범위)의 중간값 5.5회.
    "takedowns_per_round": 5.5,
    # 이름으로 지급되는 챔피언의 단계(상점가). 이거나 들어봐의
    # 루시안 2단계·갈리오 3단계만 등록한다.
    "champion_costs": {"루시안": 2, "갈리오": 3},
    # 재즈 특성: 활성 특성 하나당 체력·피해 증폭 (2재즈 1%, 3재즈
    # 1.5%, 4재즈는 재즈 챔피언이 50% 추가). 이거나 들어봐의
    # 220%는 피해 증폭 +220%가 아니라 이 특성 보너스를 220% 더
    # 받는 배율이다. 예상 재즈 단계·활성 특성 수·재즈 챔피언만
    # 받는 범위 계수·체력% 환산 기준 체력은 (추정)이다.
    "jazz_trait_bonus": {
        "per_trait_pct": {"2": 1.0, "3": 1.5},
        "expected_tier": {"2": 2.5, "3": 3, "4": 3},
        "expected_active_traits": {"2": 6, "3": 7, "4": 8},
        # 추가분은 팀 전체가 아니라 재즈 챔피언만 받는다. 재즈는
        # 루시안·바드·갈리오·스미치 4명뿐이고, 증강이 주는
        # 루시안·갈리오 2명이 기본이라 예상 재즈 인원을 팀
        # 인원으로 나눈 비율만 반영한다 (인원수는 추정).
        "expected_jazz_champions": {"2": 2, "3": 3, "4": 3},
        "expected_team_size": {"2": 6, "3": 7, "4": 8},
        "hp_pct_base_hp": 900,
    },
    # 특성 한정 등 일부 챔피언만 받는 스탯: 팀 전체가 아니라
    # 예상 해당 인원을 팀 인원으로 나눈 비율만 반영한다 (추정).
    "trait_limited_scope": {
        "expected_trait_champions": {"2": 3, "3": 4, "4": 5},
        "expected_team_size": {"2": 6, "3": 7, "4": 8},
    },
    # 탐사 보상: 15골드 + 5단계 챔피언 2명 + 조합 아이템 모루 +
    # 걸작 업그레이드(완성 아이템을 찬란한 아이템으로 업그레이드).
    # 보상 구성은 확인, 예상 완료 라운드·완료 확률·실패 시 이미
    # 잃은 챔피언 가치는 (추정)이다.
    "expedition_reward": {
        "gold": 15,
        "five_cost_champions": 2,
        "component_anvils": 1,
        "masterwork_upgrades": 1,
        "expected_delay_rounds": {"2": 12, "3": 11, "4": 9},
        "completion_probability": {"2": 0.85, "3": 0.65, "4": 0.4},
        "partial_sacrifice_rate": 0.5,
    },
    # 아래 비율은 근거를 찾기 어려워 (추정)으로 쓰고 팝업에 표시한다.
    "movement_restriction_loss_rate": 0.10,
    "spatula_upside_rate": 0.20,
    # 아이템 칸 소모: 그 칸에 완성 아이템을 넣을 수 있었으므로
    # 완성 아이템 가치 전부를 기회비용으로 뺀다 (추정). 보유자
    # 스탯은 따로 더하므로 칸 비용을 할인하면 U.R.F처럼 과대평가된다.
    "item_slot_cost_rate": 1.0,
    "xp_condition_decay": 0.9,
    # 가치 티어 구간: 평균 대비 비율 (영상 공식)
    "value_tier_thresholds": {"S": 1.3, "A": 1.1, "B": 0.9, "C": 0.7},
    "auto_scan": True,
    "scan_interval_sec": 2.5,
    "scan_region": {"left": 0.08, "top": 0.12, "right": 0.98, "bottom": 0.92},
    # 추정 계수는 팝업에 (추정)으로 표시한다.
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
    meta = cand.get('meta_tier') or 'B(추정)'
    if cand.get("value") is None:
        text = (f"메타 {meta} · 가치 미확인")
    else:
        text = (f"{badge_diff_label(cand.get('diff'))} · "
                f"가치 {cand.get('value_tier') or 'B(추정)'} · "
                f"메타 {meta}")
    if cand.get("recommended"):
        text = "★추천 " + text
    # 어떤 경로로 들어와도 '점점' 중복은 표시하지 않는다.
    while "점점" in text:
        text = text.replace("점점", "점")
    return text


def _result(kind, value, avg, confirmed_value=None, unconfirmed_count=0):
    if value is None:
        return {"kind": kind, "value": None, "avg": avg, "diff": None,
                "diff_label": "가치 미확인", "ratio": None,
                "confirmed_value": confirmed_value,
                "unconfirmed_count": unconfirmed_count}
    diff = _round1(value - avg)
    return {"kind": kind, "value": value, "avg": avg, "diff": diff,
            "diff_label": diff_label(diff),
            "ratio": value / avg if avg else 0,
            "confirmed_value": value, "unconfirmed_count": 0}


def verdict(ratio):
    if ratio is None:
        return "수치 미확인"
    if ratio > 1:
        return "평균 이상"
    if ratio < 1:
        return "평균 이하"
    return "평균과 같음"


def value_tier(cfg, ratio):
    """평균 대비 비율로 가치 티어를 나눈다 (S 130%·A 110%·B 90%·C 70%)."""
    if ratio is None:
        return None
    th = (cfg or {}).get("value_tier_thresholds",
                         DEFAULT_CONFIG["value_tier_thresholds"])
    for tier in ("S", "A", "B", "C"):
        if ratio >= th[tier]:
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


def condition_kind(clause):
    """조건 종류를 찾는다. 명시 확률·동전은 'explicit'/'coin'."""
    clause = clause or ""
    if re.search(r"\d+(?:\.\d+)?\s*%\s*확률로", clause):
        return "explicit"
    if "동전을 던져" in clause or "동전 던지기" in clause:
        return "coin"
    for kind, words in _CONDITION_KINDS:
        if any(w in clause for w in words):
            return kind
    timing_clause = re.sub(r"전투\s*\d+\s*회\s*후|\d+\s*(?:턴|라운드)\s*후",
                           "", clause)
    if any(w in timing_clause for w in _TIMING_WORDS):
        return "timing"
    if any(w in clause for w in ("다면", "경우", "하면", "되면", "없으면",
                                 "있으면", "일 때", "될 때", "때마다")):
        return "other"
    return None


def condition_probability(cfg, clause):
    """조건 충족 확률. 명시 확률·동전·승패는 근거, 나머지는 (추정) 표."""
    clause = clause or ""
    m = re.search(r"(\d+(?:\.\d+)?)\s*%\s*확률로", clause)
    if m:
        return min(1.0, float(m.group(1)) / 100)
    kind = condition_kind(clause)
    if kind is None:
        return None
    if kind == "coin":
        return 0.5
    table = (cfg or {}).get("conditional_probability",
                            DEFAULT_CONFIG["conditional_probability"])
    return table.get(kind, table.get("other", 0.7))


# 근거가 있어 (추정) 표시가 필요 없는 조건 종류
_CONFIRMED_CONDITIONS = ("explicit", "coin", "win", "loss", "timing")

def has_unconfirmed_condition(clause):
    """조건이 붙었는지 본다 (이름은 옛 호출 호환용)."""
    return condition_kind(clause) is not None

def mark_unconfirmed(comp, reason):
    """근거 없는 계수가 필요한 구성요소를 미확인으로 표시한다.

    확인된 원래 수치는 gross_value에 남기되 value는 None으로 두어
    합계·이득·추천 계산에 추정값이 들어가지 않게 한다.
    """
    comp = dict(comp)
    if comp.get("value") is not None and "gross_value" not in comp:
        comp["gross_value"] = comp["value"]
    comp["value"] = None
    comp["unconfirmed"] = True
    reasons = list(comp.get("unconfirmed_reasons", []))
    if reason not in reasons:
        reasons.append(reason)
    comp["unconfirmed_reasons"] = reasons
    note = f"미확인: {reason}"
    comp["note"] = f"{comp['note']} {note}" if comp.get("note") else note
    if "미확인" not in comp.get("label", ""):
        comp["label"] = f"{comp.get('label', '')} · 미확인"
    return comp

def mark_estimated(comp, reason):
    """추정 계수를 쓴 구성요소에 (추정) 표시를 남긴다."""
    comp = dict(comp)
    comp["estimated"] = True
    reasons = list(comp.get("estimated_reasons", []))
    if reason not in reasons:
        reasons.append(reason)
    comp["estimated_reasons"] = reasons
    return comp


def _short(comp, line):
    comp = dict(comp)
    notes = list(comp.get("short_notes", []))
    if line not in notes:
        notes.append(line)
    comp["short_notes"] = notes
    return comp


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
    """조건부 효과는 충족 확률을 곱한 기대값으로 계산한다."""
    if comp.get("value") is None:
        return comp
    kind = condition_kind(clause)
    p = condition_probability(cfg, clause)
    if p is None or p >= 1:
        return comp
    before = comp["value"]
    value = _round1(before * p)
    estimated = kind not in _CONFIRMED_CONDITIONS
    note = f"조건 확률: {before:g}점 x {p * 100:g}% = {value:g}점."
    comp = _record_discount(comp, "condition", before, value, p, note,
                            conditional_probability=p)
    comp["conditional_probability"] = p
    comp["label"] = f"{comp['label']} · 조건 확률 {p * 100:g}%"
    if estimated:
        comp = mark_estimated(comp, "조건 충족 확률")
    comp = _short(comp, f"조건 확률: {before:g} × {p * 100:g}% = {value:g}"
                  + (" (추정)" if estimated else ""))
    return comp

def emblem_deck_fit_factor(cfg, stage, choice=False):
    """상징 덱 적합 계수 = 적합 확률 + (1-적합 확률) x 잔존 가치 (추정)."""
    cfg = cfg or DEFAULT_CONFIG
    if choice:
        fit = cfg.get("emblem_choice_fit", 0.95)
    else:
        fit = cfg.get("emblem_fit_probability", {}).get(str(stage), 0.5)
    residual = cfg.get("emblem_unfit_residual", 0.2)
    factor = fit + (1 - fit) * residual
    return round(factor, 3), fit, residual

def apply_emblem_deck_fit(comp, cfg, stage, choice=False):
    """상징 가치는 완성 아이템 가치에 덱 적합 계수를 곱한다 (추정)."""
    cfg = cfg or DEFAULT_CONFIG
    stage_base = cfg["stage_base"][str(stage)]
    m = re.search(r"(\d+)\s*개", comp.get("label", ""))
    n = int(m.group(1)) if m else 1
    gross = _round1(n * cfg["item_points"]["completed"] * stage_base)
    factor, fit, residual = emblem_deck_fit_factor(cfg, stage, choice)
    value = _round1(gross * factor)
    comp = dict(comp)
    comp["gross_value"] = gross
    comp["value"] = value
    comp["emblem_fit_probability"] = fit
    comp["note"] = (f"상징 {n}개 완성 아이템 가치 {gross:g}점에 덱 적합 "
                    f"계수 {factor:g}를 곱함 (추정)")
    comp = mark_estimated(comp, "상징 덱 적합 확률")
    comp = _short(comp, f"덱 적합 할인: {gross:g} × {factor:g} = {value:g} (추정)")
    return comp

def spatula_upside_component(word="뒤집개", count=1, cfg=None, stage=4):
    """원하는 상징 고점·왕관 인원+1 추가 가치 (추정 비율).

    뒤집개/프라이팬 기본 가치는 따로 계산한다. 원하는 상징을 만들거나
    다른 뒤집개/프라이팬으로 전략가의 왕관을 만들어 인원을 한 명 더
    추가하는 경우의 추가분만 기본 가치의 일정 비율로 더한다.
    """
    cfg = cfg or DEFAULT_CONFIG
    base = count * cfg["item_points"]["spatula"] * cfg["stage_base"][str(stage)]
    rate = cfg.get("spatula_upside_rate", 0.2)
    value = _round1(base * rate)
    comp = {"label": f"{word} 상징 고점·왕관 추가", "value": value,
            "note": f"상징 고점·왕관 인원+1 추가 {base:g} × {rate:g} (추정)"}
    comp = mark_estimated(comp, "상징 고점·왕관 추가 비율")
    comp = _short(comp, f"상징 고점·왕관 추가: {base:g} × {rate:g} = {value:g} (추정)")
    return comp

def bench_transform_rounds(cfg, stage, round_num=None):
    """대기석 변환이 실제로 쓸모 있는 유효 라운드 수 (추정)."""
    return (cfg or DEFAULT_CONFIG).get("bench_transform", {}).get(
        "effective_rounds", 3)

def item_transform_probability(cfg, pool="standard_component",
                               item_count=1, rounds=1, desired_types=1):
    """종류 수·아이템 개수·라운드·원하는 종류 수가 주어졌을 때의 확률.

    확률식 자체는 1-(1-원하는 종류/전체 종류)^(아이템x라운드)다.
    원하는 종류 수와 남은 라운드는 화면에서 알 수 없어 실제 후보
    계산에는 넣지 않고 미확인으로 표시한다.
    """
    pools = cfg.get("item_transform_pools",
                    DEFAULT_CONFIG["item_transform_pools"])
    info = pools.get(pool, {})
    types = max(1, int(info.get("types", 8)))
    desired = min(types, max(1, int(desired_types)))
    item_count = max(1, int(item_count or 1))
    rounds = max(1, int(rounds or 1))
    trials = item_count * rounds
    p_one = desired / types
    p_eventual = 1 - (1 - p_one) ** trials
    return {
        "pool": pool, "types": types, "desired_types": desired,
        "item_count": item_count, "rounds": rounds, "trials": trials,
        "probability_one": round(p_one, 4),
        "probability_eventual": round(p_eventual, 4),
    }

def bench_item_transform_factor(cfg, stage, item_count=1, round_num=None,
                                pool="standard_component"):
    """대기석 변환 기대 계수.

    종류 수 확률로 쓸 만한 종류를 얻을 확률 상승분을 구한다.
    쓸 만한 종류 수·유효 라운드·잔존 가치는 (추정)이다.
    """
    cfg = cfg or DEFAULT_CONFIG
    bt = cfg.get("bench_transform", {})
    rounds = bench_transform_rounds(cfg, stage, round_num)
    types = cfg.get("item_transform_pools", {}).get(pool, {}).get("types", 8)
    desired = 1 if pool == "special_component" else bt.get("desired_types", 3)
    desired = min(types, desired)
    p_initial = desired / types
    p_eventual = 1 - (1 - p_initial) ** rounds
    residual = bt.get("unfit_residual", 0.2)
    factor = (p_eventual - p_initial) * (1 - residual)
    info = {"pool": pool, "types": types, "desired_types": desired,
            "rounds": rounds, "probability_initial": round(p_initial, 4),
            "probability_eventual": round(p_eventual, 4)}
    return round(factor, 4), p_eventual, residual, info

def apply_bench_item_transform_risk(comp, cfg, stage, item_count=1,
                                    round_num=None,
                                    pool="standard_component"):
    """대기석 변환 가치를 확률 상승분으로 계산한다.

    일반 조합 8종과 뒤집개/프라이팬 2종은 서로 섞이지 않는다.
    변환은 아이템을 새로 주는 게 아니라 원하는 종류를 뽑을 확률을
    올리는 선택권이라, 확률 상승분만큼만 가치로 센다.
    """
    cfg = cfg or DEFAULT_CONFIG
    item_count = max(1, int(item_count or 1))
    factor, p_eventual, residual, info = bench_item_transform_factor(
        cfg, stage, item_count, round_num, pool)
    unit_points = (cfg["item_points"]["spatula"]
                   if pool == "special_component"
                   else cfg["item_points"]["component"])
    unit_value = unit_points * cfg["stage_base"][str(stage)]
    value = _round1(item_count * unit_value * factor)
    pool_label = ("뒤집개/프라이팬 2종" if pool == "special_component"
                  else f"일반 조합 {info['types']}종")
    comp = dict(comp)
    comp["value"] = value
    comp["transform_pool"] = pool
    comp["transform_types"] = info["types"]
    comp["transform_item_count"] = item_count
    comp["transform_probability"] = info["probability_eventual"]
    comp["note"] = (f"{pool_label} 안에서만 변환. 아이템 {item_count}개 x "
                    f"{unit_value:g}점 x 확률 상승 계수 {factor:g} (추정)")
    comp = mark_estimated(comp, "대기석 변환 쓸 만한 종류 수·유효 라운드")
    comp = _short(comp, f"대기석 변환: {info['types']}종 중 쓸 만한 "
                  f"{info['desired_types']}종, {info['rounds']}라운드 확률 "
                  f"{info['probability_eventual'] * 100:.0f}% (추정)")
    return comp

def detect_round(text):
    """화면 글자에서 '2-1' 같은 표기를 찾아 (스테이지, 라운드)를 돌려준다."""
    m = re.search(r"\b([234])\s*[-–]\s*([1-7])\b", text or "")
    return (int(m.group(1)), int(m.group(2))) if m else (None, None)


def _round_index(stage, round_num):
    """2-1을 5로 세는 누적 라운드 번호."""
    if not stage:
        return 5
    return 4 + (stage - 2) * 7 + (round_num or 1)


def remaining_player_combats(cfg, stage, round_num=None, delay_turns=0):
    """기대 종료 라운드까지 남은 플레이어 전투 수.

    스테이지마다 플레이어 전투는 x-1·2·3·5·6 다섯 판이고
    x-4는 공동 선택, x-7은 PvE다. 기대 종료는 순위별 탈락
    중앙값 라운드의 평균 31.5다.
    """
    cfg = cfg or DEFAULT_CONFIG
    last = cfg.get("expected_last_round_index", 31.5)
    start = _round_index(stage, round_num) + delay_turns
    count = 0.0
    idx = start
    while idx <= last:
        # 누적 번호 -> 스테이지 내 라운드 (2-1=5 기준)
        r = (idx - 5) % 7 + 1
        if r in (1, 2, 3, 5, 6):
            count += 1
        idx += 1
    if last % 1:
        r = (int(last) - 5) % 7 + 1
        if r in (1, 2, 3, 5, 6):
            count += last % 1
    return count


def effective_remaining_turns(cfg, stage, round_num=None):
    """남은 플레이어 전투 수 (기대 종료 라운드 기준)."""
    return remaining_player_combats(cfg, stage, round_num)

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
    """지연 보상은 남은 전투 비율만큼 할인한다.

    늦게 받을수록 쓸 수 있는 남은 전투가 줄어드는 만큼만 깎는다.
    """
    if not delay_turns or comp.get("value") is None:
        return comp
    now = remaining_player_combats(cfg, stage, round_num)
    after = remaining_player_combats(cfg, stage, round_num, delay_turns)
    factor = after / now if now else 0
    before = comp["value"]
    value = _round1(before * factor)
    comp = dict(comp)
    comp["delay_turns"] = delay_turns
    comp["arrival"] = _arrival_label(stage, round_num, delay_turns)
    comp = _record_discount(
        comp, "delay", before, value, factor,
        f"지연 할인: 남은 전투 {now:g}판 중 {after:g}판만 사용 "
        f"({factor:.2f}배).",
        delay_turns=delay_turns)
    comp = _short(comp, f"지연 할인: {before:g} × {factor:.2f} = {value:g}")
    return comp

def _maybe_delay(comp, clause, cfg, stage, round_num):
    if comp.get("value") == 0:
        return comp
    return apply_delay_discount(comp, parse_delay_turns(clause), cfg,
                                stage, round_num)


def turn_based_conditional_xp(cfg, stage, round_num, xp, clause):
    """조건부 반복 경험치를 남은 전투 기대 충족 횟수로 계산한다.

    충족 확률과 턴마다 줄어드는 비율은 (추정)이다.
    """
    cfg = cfg or DEFAULT_CONFIG
    bench = "가득" in (clause or "")
    label = (f"대기석 가득 시 경험치 {xp:g}/턴" if bench
             else f"조건 충족 시 경험치 {xp:g}/턴")
    kind = condition_kind(clause) or "other"
    p = condition_probability(cfg, clause)
    if p is None:
        p = cfg.get("conditional_probability", {}).get("other", 0.7)
    turns = int(remaining_player_combats(cfg, stage, round_num))
    decay = cfg.get("xp_condition_decay", 0.9)
    fills = sum(p * decay ** i for i in range(max(0, turns)))
    value = _round1(xp * fills * cfg["xp_gold_each"])
    comp = {"label": label, "value": value, "per_turn_xp": xp,
            "expected_fills": round(fills, 1),
            "note": f"남은 전투 {turns}판, 예상 충족 {fills:.1f}회 x "
                    f"경험치 {xp:g} (추정)"}
    comp = mark_estimated(comp, "조건 충족 확률·감쇠")
    comp = _short(comp, f"턴 계산: 남은 {turns}판 · 예상 충족 {fills:.1f}회 (추정)")
    return comp

def _clauses(t):
    return [c.strip() for c in re.split(r"[.。\n]", t) if c.strip()]


def combat_points_to_gold(cfg, stage, tier, combat_points):
    """전투 점수는 변환 없이 그대로 점수로 쓴다.

    돈/전투 평균 비율을 곱하면 스탯 30점이 50점으로 부풀어, 한 명만
    받는 제한을 곱해도 원래 점수보다 커지는 오류가 생긴다.
    """
    return combat_points


def _strip_trait_multiplier_phrases(text):
    """'피해 증폭을 220% 더 얻습니다'의 220을 스탯 수치로 읽지 않는다.

    이 수치는 특성 보너스를 몇 % 더 받는지 나타내는 배율이지
    피해 증폭 +220%가 아니다. 이거나 들어봐를 150점으로
    계산하던 오인식의 원인이라, 스탯 파싱 전에 지운다.
    """
    return re.sub(r"\d+(?:\.\d+)?\s*%\s*더\s*(?:얻|획득|받)[가-힣]*",
                  "", text or "")


def _stat_kwargs(text):
    text = _strip_trait_multiplier_phrases(text)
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
        return "spatula_pan_holders", "뒤집개/프라이팬 보유자 스탯", None
    if any(w in t for w in ("해당 칸에 있는 챔피언", "챔피언 1명",
                            "한 챔피언", "가장 강한 챔피언")):
        return "single_champion", "챔피언 1명 스탯", 1
    # 명시된 인원만 받는 경우 (예: 가장 강한 아군 K/DA 챔피언 2명)
    m = re.search(r"챔피언\s*(\d+)명이", t)
    if m:
        return "trait_limited", "일부 챔피언만 받는 스탯", int(m.group(1))
    if re.search(r"똑같은 챔피언이 정확히\s*(\d+)명", t):
        m = re.search(r"똑같은 챔피언이 정확히\s*(\d+)명", t)
        return "trait_limited", "일부 챔피언만 받는 스탯", int(m.group(1))
    # 특성·단계·아이템 보유·위치 등 일부 챔피언만 받는 제한.
    # "아군이/아군 챔피언이"처럼 팀 전체인 문구는 제외한다.
    subset_patterns = (
        r"해당 특성을 가진 아군",
        r"아군\s+\S+(?:\s+\S+)?\s*챔피언(?:이|은|들이|에게)",
        r"아군\s+\S+와\s+\S+가",
        r"아이템이 없는 챔피언",
        r"아이템을 장착한 아군 챔피언",
        r"전방[^.]{0,24}아군 챔피언",
        r"(?<![가-힣])\S+\s+챔피언(?:이|은|들이)\s+[^.]{0,40}(?:얻|증가)",
    )
    for pat in subset_patterns:
        m = re.search(pat, t)
        if not m:
            continue
        frag = m.group(0)
        # 팀 전체 표현과, 팀 전체에 더해 특정 단계만 두 배인 경우는 제외
        if frag.startswith("아군 챔피언") or "아군이 공격력" in t:
            continue
        if "1~4단계 챔피언" in t:
            continue  # 팀 대부분이 받는 효과
        if "특성을 공유하는 아군" in t:
            continue  # 모든 챔피언이 받는 효과
        return "trait_limited", "특성 한정 스탯", None
    return "team", "팀 전체 스탯", None


def _stat_component(text, cfg, stage, tier, round_num):
    kwargs = _stat_kwargs(text)
    if not kwargs:
        return None
    points = _round1(_combat_points(cfg, kwargs))
    if points <= 0:
        return None
    scope, label, subset_count = _stat_scope(text)
    if scope == "trait_limited":
        # 특성 한정 등 일부만 받으면 팀 전체 점수를 그대로 세지 않고
        # 예상 해당 인원/팀 인원 비율만 반영한다 (추정).
        model = dict(DEFAULT_CONFIG["trait_limited_scope"])
        model.update(cfg.get("trait_limited_scope") or {})
        team = float((model.get("expected_team_size") or {})
                     .get(str(stage), 7))
        trait_n = float(subset_count) if subset_count else float(
            (model.get("expected_trait_champions") or {})
            .get(str(stage), 4))
        factor = trait_n / team if team else 0
        value = _round1(points * factor)
        comp = {"label": label, "value": value, "gross_value": points,
                "combat_points": points, "scope": scope,
                "scope_factor": round(factor, 3),
                "note": f"특성 한정이라 팀 전체가 아니라 예상 "
                        f"{trait_n:g}명/팀 {team:g}명만 받음: "
                        f"{points:g}점 x {factor:.2f} (추정)"}
        comp = mark_estimated(comp, "특성 한정 인원 비율")
        comp = _short(comp, f"특성 한정 {trait_n:g}/{team:g}명: "
                      f"{points:g} × {factor:.2f} = {value:g} (추정)")
    elif scope == "team":
        comp = {"label": label, "value": points, "gross_value": points,
                "combat_points": points, "scope": scope,
                "note": f"팀 전체 스탯 {points:g}점."}
    else:
        # 한 명/보유자 적용은 이 몸 등장과 U.R.F 모두 같은 계수를 쓴다.
        # 메인 딜러 한 명이 전체 딜의 70~80%를 담당하므로 그
        # 중간값 0.75를 계수로 쓴다 (추정).
        share = cfg.get("main_dealer_damage_share") or {}
        lo = float(share.get("min", 0.70))
        hi = float(share.get("max", 0.80))
        factor = (lo + hi) / 2
        value = _round1(points * factor)
        comp = {"label": label, "value": value, "gross_value": points,
                "combat_points": points, "scope": scope,
                "scope_factor": round(factor, 3),
                "note": f"스탯 원점수 {points:g}점 x 한 명 적용 계수 "
                        f"{factor:.2f} (메인 딜러 딜 {lo * 100:g}~"
                        f"{hi * 100:g}% 중간값, 추정)"}
        comp = mark_estimated(comp, "한 명 적용 계수")
        comp = _short(comp, f"한 명 적용: {points:g} × {factor:.2f} = "
                      f"{value:g} (딜 {lo * 100:g}~{hi * 100:g}%, 추정)")
        if "챔피언십 칸" in (text or "") or "우측 하단" in (text or ""):
            # 이 몸 등장: 챔피언십 칸 챔피언은 위치를 움직이지 못한다.
            # 이동 제약 손해는 스탯 가치의 일정 비율로 뺀다 (추정).
            rate = cfg.get("movement_restriction_loss_rate", 0.10)
            penalty = _round1(value * rate)
            comp["movement_restriction"] = True
            comp["movement_restriction_probability"] = rate
            comp["movement_penalty"] = penalty
            comp["value"] = _round1(value - penalty)
            comp["note"] += (f" 챔피언십 칸 이동 제약으로 {penalty:g}점 "
                             f"차감 (추정)")
            comp = mark_estimated(comp, "이동 제약 손실 비율")
            comp = _short(comp, f"이동 제약: -{penalty:g} (추정)")
    clause = next((c for c in _clauses(text) if _stat_kwargs(c)), text)
    clause = re.sub(r"처치\s*관여\s*\d+(?:\.\d+)?\s*회마다.*$", "", clause)
    comp = apply_condition_discount(comp, clause, cfg)
    return _maybe_delay(comp, clause, cfg, stage, round_num)

def _repeat_takedown_gold_component(text, cfg, stage, round_num):
    """처치 관여 반복 골드를 남은 라운드 수로 계산한다.

    남은 라운드는 기대 종료 라운드 기준, 라운드당 관여는
    라운드당 5~6회의 중간값 5.5회를 쓴다 (추정).
    """
    m = re.search(r"처치\s*관여\s*(\d+(?:\.\d+)?)\s*회마다\s*"
                  r"(\d+(?:\.\d+)?)\s*골드", text or "")
    if not m:
        return None
    per, gold = float(m.group(1)), float(m.group(2))
    rounds = remaining_player_combats(cfg, stage, round_num)
    per_round = cfg.get("takedowns_per_round",
                        cfg.get("takedowns_per_combat", 5.5))
    takedowns = rounds * per_round
    value = _round1(takedowns / per * gold)
    comp = {"label": "처치 골드", "value": value,
            "takedowns_per_gold": per, "gold_per_trigger": gold,
            "expected_takedowns": round(takedowns, 1),
            "note": f"남은 {rounds:g}라운드 x 라운드당 {per_round:g}관여 "
                    f"= {takedowns:.0f}회, {per:g}회마다 {gold:g}골드 (추정)"}
    comp = mark_estimated(comp, "라운드당 처치 관여 횟수")
    comp = _short(comp, f"처치 골드: 남은 {rounds:g}라운드 × "
                  f"라운드당 {per_round:g}관여 ÷ {per:g} = {value:g} (추정)")
    return comp

def _named_champion_components(text, cfg):
    """'루시안과 갈리오를 획득합니다'처럼 이름으로 주는 챔피언.

    단계가 등록된 챔피언만 상점가로 계산한다. 등록이 없으면
    단계를 지어내지 않고 세지 않는다.
    """
    costs = (cfg or {}).get("champion_costs") or {}
    comps = []
    for clause in _clauses(text):
        if not re.search(r"획득|얻|받", clause):
            continue
        names = [n for n in costs if n in clause]
        if not names:
            continue
        value = sum(costs[n] for n in names) * \
            cfg.get("champion_gold_per_cost", 1)
        detail = "+".join(str(costs[n]) for n in names)
        comp = {"label": "·".join(names) + " 획득", "value": value,
                "note": f"{'·'.join(names)} 상점가 {detail} = {value:g}점"}
        comp = _short(comp, f"{'·'.join(names)}: {detail} = {value:g}")
        comps.append(comp)
    return comps


def _jazz_multiplier_component(text, cfg, stage):
    """이거나 들어봐: 재즈 특성 보너스를 220% 더 받는 효과.

    재즈 특성은 활성 특성(고유 제외) 하나당 체력·피해 증폭을
    2재즈 1%, 3재즈 1.5%씩 준다. 증강은 재즈 챔피언만 이
    보너스를 220% 더 받으므로, 추가분은
    특성당 수치 x 예상 활성 특성 수 x 220%다. 피해 증폭
    +220%로 읽으면 안 된다. 추가분은 재즈 챔피언만 받으므로
    예상 재즈 인원/팀 인원 비율을 곱한다. 예상 재즈 단계·활성
    특성 수, 재즈 인원 비율, 체력% 환산은 (추정)이다.
    """
    m = re.search(r"재즈 특성으로부터 체력 및 피해 증폭을\s*"
                  r"(\d+(?:\.\d+)?)\s*%\s*더", text or "")
    if not m:
        return None
    multiplier = float(m.group(1)) / 100
    model = dict(DEFAULT_CONFIG["jazz_trait_bonus"])
    model.update((cfg or {}).get("jazz_trait_bonus") or {})
    per_trait_table = model.get("per_trait_pct", {})
    lo = float(per_trait_table.get("2", 1.0))
    hi = float(per_trait_table.get("3", 1.5))
    tier = float((model.get("expected_tier") or {}).get(str(stage), 3))
    # 2재즈와 3재즈 사이면 특성당 수치를 비례로 잇는다.
    per_trait = lo + (hi - lo) * min(1.0, max(0.0, tier - 2))
    active = float((model.get("expected_active_traits") or {})
                   .get(str(stage), 7))
    extra_pct = per_trait * active * multiplier
    s = cfg["stat_points"]
    amp_points = extra_pct / s["amp_pct_per_point"]
    hp_points = (extra_pct / 100 * float(model.get("hp_pct_base_hp", 900))
                 / s["hp_per_point"])
    raw = _round1(amp_points + hp_points)
    # 추가분은 팀 전체가 아니라 재즈 챔피언만 받는다. 루시안·갈리오를
    # 받으므로 재즈 활성화 자체는 보장돼 특성 조건 확률을 또 곱하지
    # 않고, 예상 재즈 인원/팀 인원 비율만 반영한다 (인원수는 추정).
    jazz_n = float((model.get("expected_jazz_champions") or {})
                   .get(str(stage), 3))
    team = float((model.get("expected_team_size") or {})
                 .get(str(stage), 7))
    scope = jazz_n / team if team else 0
    value = _round1(raw * scope)
    comp = {"label": "재즈 특성 추가 스탯", "value": value,
            "gross_value": raw, "combat_points": raw,
            "jazz_multiplier": multiplier,
            "expected_active_traits": active,
            "note": f"재즈 특성당 체력·피해 증폭 {per_trait:g}% x "
                    f"활성 특성 {active:g}개 x {multiplier * 100:g}% "
                    f"추가 = 체력·피해 증폭 +{extra_pct:g}%. "
                    f"추가분은 재즈 챔피언만 받으므로 스탯 {raw:g}점에 "
                    f"재즈 {jazz_n:g}명/팀 {team:g}명 비율 {scope:.2f}를 "
                    f"곱함 (추정)"}
    comp = mark_estimated(comp, "예상 활성 특성 수·재즈 인원 비율·"
                                "체력% 환산")
    comp = _short(comp, f"재즈 추가: 특성 {active:g}개 × {per_trait:g}% "
                  f"× {multiplier * 100:g}% = +{extra_pct:g}% (추정)")
    comp = _short(comp, f"재즈 {jazz_n:g}/{team:g}명만: {raw:g} × "
                  f"{scope:.2f} = {value:g} (추정)")
    return comp


def _expedition_component(text, cfg, stage, round_num):
    """탐사: 챔피언 33골드 가치를 잃으면 받는 강력한 보상.

    보상은 15골드 + 5단계 챔피언 2명 + 조합 아이템 모루 +
    걸작 업그레이드(완성 아이템을 찬란한 아이템으로 업그레이드,
    가치 차이는 찬란한 5점-완성 2점)다. 33골드는 골드 손실이
    아니라 잃어야 하는 챔피언 가치라, 보상에서 빼고 계산한다.
    아이템 가치는 다른 구성요소와 같이 선택 스테이지 기준값으로
    환산한다. 완료까지 걸리는 라운드와 완료 확률, 실패했을 때
    이미 잃은 챔피언 가치는 (추정)이며, 순보상에는 남은 전투
    비율로 지연 할인을 적용한다.
    """
    m = re.search(r"(\d+(?:\.\d+)?)\s*골드 가치에 해당하는 챔피언을 "
                  r"잃으면 강력한 보상", text or "")
    if not m:
        return None
    sacrifice = float(m.group(1))
    model = dict(DEFAULT_CONFIG["expedition_reward"])
    model.update((cfg or {}).get("expedition_reward") or {})
    stage_base = cfg["stage_base"][str(stage)]
    pts = cfg["item_points"]
    reward = _round1(
        float(model.get("gold", 15))
        + float(model.get("five_cost_champions", 2)) * 5
        * cfg.get("champion_gold_per_cost", 1)
        + float(model.get("component_anvils", 1))
        * pts["component"] * stage_base
        + float(model.get("masterwork_upgrades", 1))
        * (pts["radiant"] - pts["completed"]) * stage_base)
    p = float((model.get("completion_probability") or {})
              .get(str(stage), 0.65))
    delay = int((model.get("expected_delay_rounds") or {})
                .get(str(stage), 11))
    partial = sacrifice * float(model.get("partial_sacrifice_rate", 0.5))
    expected_net = p * (reward - sacrifice) - (1 - p) * partial
    now = remaining_player_combats(cfg, stage, round_num)
    after = remaining_player_combats(cfg, stage, round_num, delay)
    factor = after / now if now else 0
    value = _round1(expected_net * factor)
    comp = {"label": "탐사 보상", "value": value,
            "gross_value": reward, "sacrifice_gold": sacrifice,
            "completion_probability": p, "delay_rounds": delay,
            "note": f"보상 15골드+5단계 챔피언 2명+조합 아이템 모루+"
                    f"걸작 업그레이드 = {reward:g}점. 잃는 챔피언 "
                    f"{sacrifice:g}골드를 빼고 완료 확률 {p * 100:g}%와 "
                    f"실패 시 손실 {partial:g}점, {delay}라운드 지연 "
                    f"할인 {factor:.2f}배를 적용함 (추정)"}
    comp = mark_estimated(comp, "탐사 완료 확률·완료까지 라운드·"
                                "실패 시 손실")
    comp = _short(comp, f"보상: 15골드+5단계 2명+조합 모루+걸작 "
                  f"= {reward:g}")
    comp = _short(comp, f"희생 {sacrifice:g}골드·완료 {p * 100:g}%·"
                  f"{delay}라운드 후 = {value:g} (추정)")
    return comp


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

    # 무작위/추가 증강 획득: 해당 등급 평균값으로 계산
    for word, gtier in (("프리즘", "prismatic"), ("골드", "gold"),
                        ("실버", "silver")):
        if re.search(word + r"\s*증강[^.]{0,12}(얻|획득|받)", t):
            clause = next((c for c in _clauses(t)
                           if word + " 증강" in c.replace("  ", " ")), t)
            avg_value = stage_base * cfg["tier_value"][gtier]
            comps.append(_maybe_delay(apply_condition_discount(
                {"label": f"무작위 {word} 증강 획득", "value": avg_value,
                 "note": f"무작위 {word} 증강은 {word} 평균값 "
                         f"{avg_value:g}점으로 계산"},
                clause, cfg), clause, cfg, stage, round_num))
            break

    # 상징(엠블럼): 완성 아이템 가치에 덱 적합 계수(추정)를 곱한다.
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
                     "value": None},
                    cfg, stage, choice),
                clause, cfg),
                first_delay, cfg, stage, round_num))
        else:
            comps.append(apply_condition_discount(apply_emblem_deck_fit(
                {"label": f"{kind_label} {n}개(즉시)",
                 "value": None}, cfg, stage, choice),
                clause, cfg))
        m2 = re.search(r"(?:전투\s*(\d+)\s*회|(\d+)\s*(?:턴|라운드))\s*후"
                       r"[^.]{0,12}?(\d+)\s*개\s*더", t)
        if m2:
            delay_turns = int(m2.group(1) or m2.group(2))
            n2 = int(m2.group(3))
            comps.append(apply_delay_discount(apply_condition_discount(
                apply_emblem_deck_fit(
                    {"label": f"{delay_turns}턴 후 {kind_label} {n2}개",
                     "value": None},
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

    # 이름으로 지급되는 챔피언 (루시안·갈리오 등 등록된 단계만)
    comps.extend(_named_champion_components(t, cfg))

    # 탐사 퀘스트 보상: 잃는 챔피언 가치는 보상에서 빼서 계산하므로
    # 아래 골드 손실로 또 세지 않는다.
    expedition = _expedition_component(t, cfg, stage, round_num)
    if expedition:
        comps.append(expedition)

    repeat_gold = _repeat_takedown_gold_component(t, cfg, stage, round_num)
    if repeat_gold:
        comps.append(repeat_gold)

    # 골드 획득/손실 (증강 획득 문구의 등급 단어와 겹치지 않게 숫자+골드만)
    for clause in _clauses(t):
        if repeat_gold and "처치" in clause and "회마다" in clause:
            continue
        if expedition and "강력한 보상" in clause:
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
                "value": _round1(n * pts * stage_base),
                "note": f"아이템 {pts:g}점 x 스테이지 기준값 "
                        f"{stage_base:g} = {_round1(n * pts * stage_base):g}점"}
        comps.append(_maybe_delay(apply_condition_discount(
            comp, clause, cfg), clause, cfg, stage, round_num))
        if key == "spatula":
            # 원하는 상징 고점과 왕관 인원+1 추가분 (추정 비율)
            comps.append(spatula_upside_component(word, n, cfg, stage))
            # 상징/왕관 아이템은 챔피언 아이템 칸을 하나 소모한다.
            # 완성 아이템 가치 전부를 기회비용으로 뺀다 (추정).
            slot_rate = cfg.get("item_slot_cost_rate", 1.0)
            completed_value = _round1(
                n * cfg["item_points"]["completed"] * stage_base)
            slot_value = _round1(completed_value * slot_rate)
            slot_comp = {"label": f"{word} 아이템 칸 소모",
                         "value": -slot_value, "item_slot_cost": True,
                         "note": f"아이템 칸 하나 소모 불이익: 완성 아이템 "
                                 f"{completed_value:g}점 x {slot_rate:g} "
                                 f"(추정)"}
            slot_comp = mark_estimated(slot_comp, "아이템 칸 소모 비율")
            slot_comp = _short(
                slot_comp, f"아이템 칸 소모: 완성 {completed_value:g} × "
                           f"{slot_rate:g} = -{slot_value:g} (추정)")
            comps.append(slot_comp)

    # 판도라식 대기석 변환: 종류 수 확률로 계산한다 (추정 포함).
    if re.search(r"대기석(?:의|에\s*있는)?[^.]{0,24}아이템[^.]{0,24}"
                 r"(?:무작위|랜덤)[^.]{0,24}(?:변|바뀌)", t):
        pool = ("special_component"
                if re.search(r"대기석[^.]{0,20}(뒤집개|프라이팬)", t)
                else "standard_component")
        item_count = (gained_special_count if pool == "special_component"
                      else gained_component_count)
        comps.append(apply_bench_item_transform_risk(
            {"label": "대기석 변환", "value": None},
            cfg, stage, item_count=item_count, round_num=round_num,
            pool=pool))

    # 재즈 특성 배율(이거나 들어봐)은 특성 보너스 기준으로 따로
    # 계산한다. 배율 수치는 _stat_kwargs가 지우므로 중복되지 않는다.
    jazz_comp = _jazz_multiplier_component(t, cfg, stage)
    if jazz_comp:
        comps.append(jazz_comp)

    stat_comp = _stat_component(t, cfg, stage, tier, round_num)
    if stat_comp:
        comps.append(stat_comp)

    def order(comp):
        label = comp.get("label", "")
        if "증강 획득" in label:
            return 0
        if "아이템 칸 소모" in label:
            return 3.6
        if "상징 고점" in label:
            return 3.5
        if "상징" in label:
            return 1
        if "탐사 보상" in label:
            return 2.5
        if "챔피언" in label or "획득" in label and "·" in label:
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
    stat_text = _strip_trait_multiplier_phrases(t)
    for word, key in stat_keys:
        m = re.search(re.escape(word) + r"[^0-9]{0,6}(\d+(?:\.\d+)?)",
                      stat_text)
        if m:
            kwargs[key] = float(m.group(1))
    if kwargs:
        return {"kind": "combat", "kwargs": kwargs, "raw": text}
    return None


def score_composite(cfg, stage, tier, components):
    """구성요소를 모두 합친다. 추정 계수를 쓴 항목은 estimated로 남긴다."""
    total = _round1(sum(c["value"] for c in components
                        if c.get("value") is not None))
    unconfirmed = [c for c in components if c.get("value") is None]
    avg = averages(cfg, stage, tier)["money_gold"]
    if unconfirmed:
        r = _result("composite", None, avg, confirmed_value=total,
                    unconfirmed_count=len(unconfirmed))
    else:
        r = _result("composite", total, avg)
    r["estimated"] = any(c.get("estimated") for c in components)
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
    comp = apply_condition_discount(
        {"label": "조건부 효과", "value": r["value"]},
        offer.get("raw", ""), cfg)
    if comp.get("value") is None:
        out = _result(offer["kind"], None, r["avg"], confirmed_value=0,
                      unconfirmed_count=1)
        out["breakdown"] = [comp]
        out["notes"] = [comp.get("note", "")]
        return out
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
            "confirmed_value": r.get("confirmed_value"),
            "unconfirmed_count": r.get("unconfirmed_count", 0),
            "estimated": r.get("estimated", False),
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
            "confirmed_value": r.get("confirmed_value"),
            "unconfirmed_count": r.get("unconfirmed_count", 0),
            "estimated": r.get("estimated", False),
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
