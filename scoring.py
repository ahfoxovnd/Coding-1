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
    # 선택 프리미엄 확률식 설정(추정). 고정 배수가 아니라 원하는
    # 종류 수·선택지 수·잔존가치로 choice_premium()이 계산한다.
    # 조합 모루(8종 중 원하는 3종, 4개 선택, 잔존가치 0.65)는
    # 약 1.248배로 점수표 x1.25에 맞춘 값이다. 완성 모루·행운 상자
    # 선택지 수와 유물·찬란 풀 종류 수는 미확인이라 표 계수에 가깝게
    # 잡은 추정값이며, patch_data config에서 조정할 수 있다.
    "choice_premium": {
        "component": {"pool_types": 8, "desired_types": 3, "options": 4,
                      "residual_value": 0.65},
        "completed": {"pool_types": 36, "desired_types": 12,
                      "options": 4, "residual_value": 0.68},
        "artifact": {"pool_types": 20, "desired_types": 5, "options": 4,
                     "residual_value": 0.62},
        "radiant": {"pool_types": 20, "desired_types": 8, "options": 5,
                    "residual_value": 0.84},
        "lucky_chest": {"pool_types": 36, "desired_types": 18,
                        "options": 4, "residual_value": 0.56},
        "radiant_lucky_chest": {"pool_types": 20, "desired_types": 10,
                                "options": 5, "residual_value": 0.72},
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
    "situational_value": {"single_holder_stat_conversion": 0.4,
                          "holder_takedown_share": 0.55},
    # 초반 약함·후반 강함(v18, 전부 추정): 탈락 조건 골드는
    # 수령 확률(버티기 비용 포함)×활용률, 레벨 조건은 레벨별
    # 도달 확률×한계 가치로 할인한다. 버티기 비용을 별도로 또
    # 빼면 이중 계산이라 확률에만 반영한다. 재빠른 더블 킬은
    # 10+40x0.62x0.40=19.9점(범위 17.5~24.4, 가정)이다.
    "temporal_value": {
        "elimination_receipt_probability":
            {"1": 0.75, "2": 0.62, "3": 0.52, "4": 0.44},
        "elimination_utilization": 0.40,
        "level_reach_probability":
            {"5": 0.98, "6": 0.95, "7": 0.88, "8": 0.75,
             "9": 0.55, "10": 0.35},
        "level_marginal_value": 0.80,
        "split_stage_discount": [1.0, 0.85, 0.70],
    },
    # 기준 체력(추정, 회의실 결론 2026-12-21): 옛 단일값은
    # 3코 2성보다도 낮아 스테이지별 팀 평균으로 나눈다.
    # 2-1 1100·3-2 1500·4-2 1800, 실측 평균은 미확인이라 (추정).
    "stage_base_hp": {"2": 1100, "3": 1500, "4": 1800},
    "badge_top_y": 0.832,
    "badge_center_xs": [0.275, 0.5, 0.725],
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
        "stage_base_hp": {"2": 1100, "3": 1500, "4": 1800},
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
    # 극단값 감사(2026-12-20)에서 추가한 계수. 전부 (추정)이며
    # 팝업·점수표에 (추정)으로 표시한다. 반복 보상은 남은 라운드에
    # 걸쳐 나눠 받으므로 즉시 골드보다 활용·지연 할인을 적용하고,
    # 무료 새로고침은 개수가 많을수록 한계 가치가 줄어든다.
    "audit_coefficients": {
        # 남은 레벨업 횟수·경험치 구매 횟수 (스테이지별 추정)
        "expected_level_ups": {"2": 5, "3": 3, "4": 2},
        "expected_xp_purchases": {"2": 16, "3": 11, "4": 6},
        # 특성 하나당·공유 아군 하나당 등 인원/특성 수 추정
        "expected_active_traits": {"2": 5, "3": 6, "4": 7},
        "expected_bronze_traits": {"2": 3, "3": 3, "4": 4},
        "expected_shared_allies": 3,
        "expected_frontline": 3,
        "expected_backline": 3,
        "expected_survivors": 3,
        "expected_items_equipped": {"2": 6, "3": 8, "4": 10},
        "expected_lost_player_hp": {"2": 35, "3": 30, "4": 25},
        "expected_player_level": {"2": 5, "3": 6, "4": 7},
        # 전투 시간·시점 할인: 12초 후 효과는 생존 아군만 받는다
        "combat_duration_sec": 15,
        "late_combat_factor": 0.4,
        # 배율 표기 환산 기준 체력은 stage_base_hp를 쓴다.
        # 이름만 적힌 챔피언 평균 단계(상점가) 추정
        "named_champion_avg_cost": 2,
        # 반복 보상 활용·지연 할인 (추정)
        "repeat_spread_factor": 0.55,
        "reroll_repeat_utilization": 0.4,
        # 팀 슬롯 1칸 가치 = 스테이지 기준값 x 이 비율 (추정)
        "team_slot_value_rate": 1.6,
        # 플레이어 체력 1당 가치 (추정)
        "player_hp_value": 0.5,
    },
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


def stage_base_hp(cfg, stage):
    """스테이지별 기준 체력(추정)."""
    table = (cfg or {}).get("stage_base_hp") or {}
    if str(stage) in table:
        return float(table[str(stage)])
    jazz = ((cfg or {}).get("jazz_trait_bonus") or {}).get("stage_base_hp") or {}
    if str(stage) in jazz:
        return float(jazz[str(stage)])
    return float(DEFAULT_CONFIG["stage_base_hp"].get(str(stage), 1500))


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

def choice_premium(cfg, kind, options=None):
    """무작위 지급 대비 선택권 프리미엄 배수를 확률식으로 구한다(추정).

    전체 pool_types종 중 원하는 종류가 desired_types종이라 원하는
    종류 비율 p = desired/pool이다. 원하는 아이템 가치를 1, 원하지
    않는 아이템의 잔존가치를 r(residual_value, 설정값)이라 두면

    - 무작위 1개 기대값: p + (1-p) x r
    - 선택지 n개 중 원하는 종류가 하나라도 있을 확률(중복 없는
      선택지 기준 초기하분포): P = 1 - C(pool-desired, n)/C(pool, n)
    - 선택 기대값: P + (1-P) x r
    - 프리미엄 = 선택 기대값 / 무작위 기대값

    예: 조합 모루(pool 8, desired 3, n 4, r 0.65)는 P=92.9%,
    프리미엄 약 1.248배로 점수표의 x1.25와 맞는다(추정). 설정이
    없거나 값이 이상하면 1.0(프리미엄 없음)을 준다.
    """
    settings = ((cfg or {}).get("choice_premium")
                or DEFAULT_CONFIG["choice_premium"])
    spec = settings.get(kind) if isinstance(settings, dict) else None
    if not isinstance(spec, dict):
        return 1.0
    try:
        pool = int(spec["pool_types"])
        desired = int(spec["desired_types"])
        n = int(options) if options else int(spec["options"])
        r = float(spec["residual_value"])
    except (KeyError, TypeError, ValueError):
        return 1.0
    if pool <= 0 or not 0 < desired < pool or n <= 1 or not 0 <= r <= 1:
        return 1.0
    n = min(n, pool)
    p = desired / pool
    miss = (math.comb(pool - desired, n) / math.comb(pool, n)
            if pool - desired >= n else 0.0)
    hit = 1.0 - miss
    random_value = p + (1 - p) * r
    choice_value = hit + (1 - hit) * r
    return choice_value / random_value if random_value else 1.0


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
    # 같은 이름이 두 등급으로 표기된 증강(버섯 한 다발 실버·골드)은
    # 이름만으로 등급을 정할 수 없어 카드 색상·머리글 판정에 맡긴다.
    score_rarities = {e.get("rarity") for e in augment_stage_score_entries()
                      if _norm(e.get("name", "")) == _norm(name)}
    if len(score_rarities) > 1:
        return None
    table = load_patch_data().get("augment_rarities", {})
    target = _norm(name)
    # 긴 이름 먼저: '무작위 상자 II'가 '무작위 상자'(실버)로 잡히지 않게
    for key in sorted(table, key=len, reverse=True):
        if _norm(key) == target:
            return table[key]
    if len(score_rarities) == 1:
        return score_rarities.pop()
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


# 증강 선택 라운드는 스테이지마다 하나로 정해져 있다.
OFFER_ROUND = {2: "2-1", 3: "3-2", 4: "4-2"}


def augment_stage_score_entries():
    """patch_data의 등장 라운드별 확정 점수표(augment_stage_scores)."""
    data = load_patch_data().get("augment_stage_scores", {})
    entries = data.get("entries", []) if isinstance(data, dict) else []
    return [e for e in entries if isinstance(e, dict) and e.get("name")]


def augment_offered_stages(name, rarity=None):
    """이름(필요하면 등급)으로 실제 등장 라운드 목록을 찾는다."""
    if not name:
        return []
    data = load_patch_data().get("augment_offered_stages", {})
    entries = data.get("entries", []) if isinstance(data, dict) else []
    aliases = load_patch_data().get("augment_stage_scores", {}) \
        .get("aliases", {})
    target = _norm(aliases.get(name, name))
    for e in entries:
        if _norm(e.get("name", "")) != target:
            continue
        if rarity and e.get("rarity") != rarity:
            continue
        return list(e.get("stages") or [])
    return []


def augment_stage_score(name, stage, rarity=None, round_num=None):
    """이름·등급·라운드가 확정 점수표 행과 정확히 맞으면 그 행을 준다.

    등장하지 않는 라운드(예: 권투 교습 2-1)나 선택 라운드가 아닌
    라운드에서는 None이라 기존 설명 파싱 계산으로 폴백한다.
    라운드 번호를 못 읽으면 그 스테이지의 선택 라운드로 본다.
    """
    if not name or stage not in OFFER_ROUND:
        return None
    label = f"{stage}-{round_num}" if round_num else OFFER_ROUND[stage]
    aliases = load_patch_data().get("augment_stage_scores", {}) \
        .get("aliases", {})
    target = _norm(aliases.get(name, name))
    matches = [e for e in augment_stage_score_entries()
               if _norm(e["name"]) == target and e.get("stage") == label]
    if rarity:
        matches = [e for e in matches if e.get("rarity") == rarity]
    # 등급을 모른 채 두 등급 행이 걸리면 어느 쪽인지 정할 수 없다.
    return matches[0] if len(matches) == 1 else None


def _apply_stage_score_override(cfg, stage, tier, name, round_num=None):
    """확정 점수표 행이 있으면 그 점수로 계산 결과를 만든다. 없으면 None."""
    entry = augment_stage_score(name, stage, rarity=tier,
                                round_num=round_num)
    if not entry:
        return None
    avg = averages(cfg, stage, tier)["money_gold"]
    r = _result("composite", _round1(entry["score"]), avg)
    r["estimated"] = bool(entry.get("estimated"))
    formula = entry.get("formula") or ""
    r["breakdown"] = [{
        "label": "확정 점수표",
        "value": r["value"],
        "estimated": r["estimated"],
        "note": formula,
        "short_notes": [f"{entry['stage']} 확정 점수 · {formula}"],
    }]
    r["notes"] = [formula] if formula else []
    r["stage_score"] = entry
    # 수치화 불가 항목 등 임시 추정은 신뢰도·범위를 함께 실어 보낸다.
    r["confidence"] = entry.get("confidence")
    r["score_range"] = entry.get("score_range")
    r["provisional"] = bool(entry.get("provisional"))
    if r["score_range"]:
        lo, hi = r["score_range"]
        r["breakdown"][0]["short_notes"].append(
            f"임시 추정 범위 {lo:g}~{hi:g}점 · 신뢰도 낮음 (추정)")
    # 메타 티어는 기존 데이터가 우선이고, 없을 때만 표 값으로 채운다.
    meta = entry.get("meta_tier")
    r["meta_tier"] = meta if meta and meta != "미확인" else None
    return r


def _apply_provisional_estimate(cfg, stage, tier, name):
    """등장 라운드 미확인 항목의 임시 추정 점수를 적용한다.

    patch_data augment_provisional_estimates의 스테이지별 점수를
    쓰고, 넓은 범위와 신뢰도 낮음을 결과에 실어 보낸다(추정).
    확정 점수표 행이 있는 이름은 이 경로를 타지 않는다.
    """
    if not name or stage not in OFFER_ROUND:
        return None
    data = load_patch_data().get("augment_provisional_estimates", {})
    entries = data.get("entries", []) if isinstance(data, dict) else []
    target = _norm(name)
    entry = next((e for e in entries
                  if _norm(e.get("name", "")) == target
                  and (not tier or e.get("rarity") == tier)), None)
    if not entry:
        return None
    label = OFFER_ROUND[stage]
    score = (entry.get("scores") or {}).get(label)
    if score is None:
        return None
    avg = averages(cfg, stage, tier)["money_gold"]
    r = _result("composite", _round1(score), avg)
    r["estimated"] = True
    r["confidence"] = entry.get("confidence", "low")
    r["score_range"] = (entry.get("score_ranges") or {}).get(label)
    r["provisional"] = True
    basis = entry.get("basis") or "임시 추정"
    short = f"{label} 임시 추정 · {basis}"
    if r["score_range"]:
        lo, hi = r["score_range"]
        short += f" · 범위 {lo:g}~{hi:g}점 · 신뢰도 낮음 (추정)"
    r["breakdown"] = [{
        "label": "임시 추정", "value": r["value"], "estimated": True,
        "note": basis, "short_notes": [short],
    }]
    r["notes"] = [basis]
    r["stage_score"] = None
    return r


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
    if "앞면이 나오면" in clause or "뒷면이 나오면" in clause:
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


def temporal_value(cfg):
    return cfg.get("temporal_value") or {}


def elimination_gold_value(cfg, eliminated, amount):
    """탈락 조건 골드 기대값(추정): 수령 확률×활용률."""
    tv = temporal_value(cfg)
    prob = (tv.get("elimination_receipt_probability") or {}).get(
        str(eliminated), 0.5)
    util = tv.get("elimination_utilization", 0.4)
    return amount * prob * util, prob, util


def level_reach_factor(cfg, level):
    """레벨 도달 확률×한계 가치(추정)."""
    tv = temporal_value(cfg)
    prob = (tv.get("level_reach_probability") or {}).get(str(level), 0.7)
    marginal = tv.get("level_marginal_value", 0.8)
    return prob * marginal, prob, marginal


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


def _audit(cfg, key, stage=None, default=None):
    """극단값 감사 계수 조회. 스테이지별 표면 해당 스테이지 값을 쓴다."""
    table = dict(DEFAULT_CONFIG["audit_coefficients"])
    table.update((cfg or {}).get("audit_coefficients") or {})
    value = table.get(key, default)
    if isinstance(value, dict) and stage is not None:
        return value.get(str(stage), default)
    return value


def remaining_rounds(cfg, stage, round_num=None):
    """기대 종료 라운드까지 남은 전체 라운드 수 (PvE·공동 선택 포함)."""
    cfg = cfg or DEFAULT_CONFIG
    last = cfg.get("expected_last_round_index", 31.5)
    return max(0.0, last - _round_index(stage, round_num) + 1)


def reroll_value(cfg, count, spread=False):
    """무료 새로고침 가치. 개수가 많으면 한계 가치가 줄어든다 (추정).

    처음 10회는 2골드 전액, 다음 20회는 절반, 그 이후는 1/4만
    센다. 라운드에 걸쳐 받는 새로고침은 활용 할인도 적용한다.
    """
    count = max(0.0, float(count))
    each = cfg.get("reroll_gold_each", 2)
    value = (min(count, 10) * each
             + min(max(count - 10, 0), 10) * each * 0.5
             + max(count - 20, 0) * each * 0.125)
    if spread:
        # 라운드마다 받는 새로고침은 쓸 수 있는 시점이 제한돼
        # 즉시 새로고침보다 활용률이 낮다 (추정).
        value *= 0.4
    return _round1(value)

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


def _stat_kwargs(text, base_hp=1500):
    text = _strip_trait_multiplier_phrases(text)
    stat_keys = [("공격력", "ad"), ("주문력", "ap"),
                 ("공격 속도", "attack_speed"), ("공격속도", "attack_speed"),
                 ("피해 증폭", "amp"), ("체력", "hp"),
                 ("내구력", "durability"), ("방어력", "armor"),
                 ("마법 저항력", "mr"), ("마나 재생", "mana_regen")]
    kwargs = {}
    for word, key in stat_keys:
        # 체력은 고정 체력과 최대 체력 배율이 함께 적힐 수 있다
        # (거대하고 강력한: 체력 225, 최대 체력 1.1). 첫 수치만
        # 읽으면 배율이 누락되므로 체력만 복수 표기를 합산한다.
        # % 체력은 기본+고정 체력 총합에 곱해진다.
        if key == "hp":
            flat = 0.0
            mult_pct = 0.0
            # '체력이 50% 아래' 같은 문턱 표기는 배율이 아니므로
            # 목적격(을/를) 표기만 센다.
            for m in re.finditer(
                    re.escape(word) +
                    r"(?:을|를)\s*(\+?\d+(?:\.\d+)?)(\s*%)?",
                    text or ""):
                value = float(m.group(1))
                if not m.group(2) and 1 < value < 2 and "." in m.group(1):
                    mult_pct += (value - 1) * 100
                elif m.group(2):
                    mult_pct += value
                else:
                    flat += value
            if flat or mult_pct:
                kwargs[key] = flat + (base_hp + flat) * mult_pct / 100
            continue
        m = re.search(re.escape(word) + r"(?:을|를|이|가)?\s*(\+?\d+(?:\.\d+)?)(\s*%)?",
                      text or "")
        if m:
            value = float(m.group(1))
            # '공격 속도를 1.15 얻습니다'·'최대 체력을 1.17 얻습니다'는
            # +1.15가 아니라 1.15배다. %가 붙은 1.5%와 구분해
            # 배율 표기를 % 증가분으로 바꾼다. 체력 배율은 기준
            # 스테이지별 기준 체력(추정)에 증가분을 곱한다.
            if not m.group(2) and 1 < value < 2 and "." in m.group(1):
                if key == "hp":
                    value = (value - 1) * base_hp
                elif key in ("ad", "ap", "attack_speed", "amp"):
                    value = (value - 1) * 100
            # '내구력을 0.97 얻습니다'는 받는 피해 0.97배, 즉
            # 내구력 +3%다.
            if (not m.group(2) and key == "durability"
                    and 0 < value < 1 and "." in m.group(1)):
                value = (1 - value) * 100
            kwargs[key] = value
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
        r"아군 \d단계 챔피언",
        r"상징을 장착한",
        r"\S+ 챔피언 또는",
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
    kwargs = _stat_kwargs(text, stage_base_hp(cfg, stage))
    if not kwargs:
        return None
    t = text or ""
    # 유리 대포: '체력이 80%로 조정'은 체력 +80이 아니라 최대
    # 체력 20% 손실이다. 보호막·회복으로 일부 상쇄되는 몫을
    # 감안해 손실 점수를 차감한다 (추정).
    glass_cannon = "체력이 80%로 조정" in t
    if glass_cannon:
        kwargs.pop("hp", None)
    points = _round1(_combat_points(cfg, kwargs))
    if glass_cannon:
        points = _round1(points - 4)
    if points <= 0:
        return None
    # 인원·특성·아이템 수에 비례하는 스탯은 예상 개수만큼 곱하고,
    # 매초·전투마다 쌓이는 스탯은 평균 중첩만큼, 늦게 켜지는
    # 스탯은 생존 아군 비율만큼 할인한다 (전부 추정).
    scale = 1.0
    scale_notes = []
    def _scale(factor, note):
        nonlocal scale
        if factor and factor != 1.0:
            scale *= factor
            scale_notes.append(note)
    if "브론즈 단계 특성당" in t:
        _scale(_audit(cfg, "expected_bronze_traits", stage, 3),
               "브론즈 특성 수 추정")
    elif re.search(r"특성 하나당|활성화된[^.]{0,12}특성[^.]{0,6}하나당", t):
        _scale(_audit(cfg, "expected_active_traits", stage, 5),
               "활성 특성 수 추정")
    if "특성을 공유하는 아군 하나당" in t:
        _scale(_audit(cfg, "expected_shared_allies", default=3),
               "특성 공유 아군 수 추정")
    if "전방에서 전투를 시작하는 아군 하나당" in t:
        _scale(_audit(cfg, "expected_frontline", default=3),
               "전방 아군 수 추정")
    if "전방에서 전투를 시작하는 아군 한 명당" in t:
        _scale(2, "전방 아군 수·후방 범위 추정")
    if "인접한 아군에게" in t and "중첩" in t:
        _scale(2, "인접 아군 수 추정")
    if "체력이 50% 아래일 때 두 배" in t:
        # 체력 절반 아래 시간 비율 40% 추정: 평균 1.4배.
        # 문턱 50%를 체력 +50으로 세면 안 된다.
        _scale(1.4, "체력 절반 아래 두 배 시간 비율 추정")
    if "커지거나 작아집니다" in t:
        # 커진 유닛과 작아진 유닛 스탯을 합산하면 안 되고
        # 무작위 한쪽 평균으로 센다.
        _scale(0.5, "커짐/작아짐 무작위 평균 추정")
    if "잃은 플레이어 체력당" in t:
        _scale(_audit(cfg, "expected_lost_player_hp", stage, 30),
               "잃은 플레이어 체력 추정")
    if "장착한 아이템 하나당" in t:
        _scale(_audit(cfg, "expected_items_equipped", stage, 8),
               "장착 아이템 수 추정")
    if "해금 챔피언 하나당" in t:
        _scale(2, "해금 챔피언 수 추정")
    if "플레이어 레벨당" in t:
        level = _audit(cfg, "expected_player_level", stage, 6)
        _scale((15 + 2 * level) / 15, "플레이어 레벨 추정")
    m_dur0 = re.search(r"(\d+(?:\.\d+)?)초 동안", t)
    if re.search(r"매초.{0,24}얻습니다|매초.{0,24}얻고", t):
        if m_dur0:
            _scale(float(m_dur0.group(1)) / 2,
                   "매초 누적 평균 중첩 추정")
        else:
            _scale(3.5, "매초 누적 평균 중첩 추정")
    if re.search(r"\d+초마다.{0,24}(감소|얻습니다)", t) \
            and "영구" not in t:
        _scale(3 if "감소" in t else 1.5,
               "초마다 누적 평균 중첩 추정")
    if "영구" in t and ("마다" in t or "당" in t) \
            and "이자로 획득한 골드당" not in t:
        # 영구 누적은 최종값이 아니라 게임 평균값(절반)으로 센다.
        # 기본 스탯이 따로 있는 경우(영원히 불타는 빛)는 증가분만
        # 작으므로 배율을 낮춘다.
        if "mana_regen" in kwargs:
            _scale(1.8, "영구 누적 평균 중첩 추정")
        elif "처치 관여" in t:
            _scale(8, "처치 관여 영구 누적 평균 추정")
        elif re.search(r"영구[^.]{0,20}증가", t) and points >= 4:
            _scale(1.6, "영구 증가 평균 추정")
        else:
            _scale(4, "영구 누적 평균 중첩 추정")
    if "이자로 획득한 골드당" in t:
        _scale(12, "누적 이자 평균 추정")
    if "각 플레이어 대상 전투 후" in t and "증가" in t:
        _scale(3, "전투마다 영구 증가 평균 추정")
    if "플레이어 대상 전투 후" in t and "얻습니다" in t and points < 2:
        _scale(6, "전투마다 누적 평균 추정")
    if re.search(r"전투 시작\s*(?:8|10|12)초 후", t) \
            and "매초" not in t:
        _scale(_audit(cfg, "late_combat_factor", default=0.4),
               "늦게 켜지는 효과 생존 비율 추정")
    m_dur = re.search(r"(\d+(?:\.\d+)?)초 동안", t)
    if m_dur and float(m_dur.group(1)) < 15 and "매초" not in t:
        factor = float(m_dur.group(1)) / _audit(
            cfg, "combat_duration_sec", default=15)
        if "다시 얻" in t or "동일한 추가 효과" in t:
            factor += 0.2
        _scale(factor, "지속 시간 비율 추정")
    if scale != 1.0:
        points = _round1(points * scale)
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
        if scope == "spatula_pan_holders":
            # 뒤집개/프라이팬 보유자는 상징이 덱에 맞아야 메인
            # 딜러가 될 수 있어 덱 적합 계수를 추가로 곱한다 (추정).
            fit_factor, _fit, _res = emblem_deck_fit_factor(cfg, stage)
            factor = round(factor * fit_factor, 3)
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
    m_mana = re.search(r"마나를\s*(\d+)\s*얻", text or "")
    if m_mana:
        # 고정 마나: 마나 10당 1점 (추정, 전수 확인 합의 계수).
        mana_pts = _round1(float(m_mana.group(1)) * 0.1)
        comp["value"] = _round1(comp["value"] + mana_pts)
        comp = mark_estimated(comp, "고정 마나 환산")
        comp["note"] += f" 고정 마나 {m_mana.group(1)} 환산 +{mana_pts:g}점 (추정)."
    if scale_notes:
        comp = mark_estimated(comp, "·".join(scale_notes))
        comp["note"] = (comp.get("note", "")
                        + f" 스케일링 계수 {scale:g} 적용 (추정)")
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
    # 골드를 게임 전체에 걸쳐 나눠 받으므로 즉시 골드보다
    # 활용·지연 할인을 적용한다 (추정).
    spread = _audit(cfg, "repeat_spread_factor", default=0.55)
    value = _round1(takedowns / per * gold * spread)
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
    hp_points = (extra_pct / 100 * stage_base_hp(cfg, stage)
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
        * choice_premium(cfg, "component")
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
                    f"걸작 업그레이드(조합 모루 선택 프리미엄 "
                    f"x{choice_premium(cfg, 'component'):.2f} 포함, "
                    f"추정) = {reward:g}점. 잃는 챔피언 "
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


# 이름으로 지급되는 아이템. 종류별 점수는 item_points를 쓴다.
# '정의의 손길'·'덤불 조끼'는 찬란한 버전이 따로 있어 기본형은
# 완성 아이템으로 센다.
_NAMED_ITEMS = {
    "곡궁": "component", "BF 대검": "component",
    "여신의 눈물": "component", "쓸데없이 큰 지팡이": "component",
    "거인의 허리띠": "component", "음전자 망토": "component",
    "쇠사슬 조끼": "component", "연습용 장갑": "component",
    "도적의 장갑": "completed", "가고일 돌갑옷": "completed",
    "정령의 형상": "completed", "힘의 성배": "completed",
    "지크의 전령": "completed", "죽음의 검": "completed",
    "굳건한 심장": "completed", "라바돈의 죽음모자": "completed",
    "구인수의 격노검": "completed", "전략가의 왕관": "completed",
    "전략가의 망토": "completed", "마법공학 총검": "completed",
    "쇼진의 창": "completed", "무한의 대검": "completed",
    "보석 건틀릿": "completed", "거인 학살자": "completed",
    "공허의 지팡이": "completed", "모렐로노미콘": "completed",
    "붉은 덩굴정령": "completed", "스테락의 도전": "completed",
    "워모그의 갑옷": "completed", "최후의 속삭임": "completed",
    "크라운가드": "completed", "푸른 파수꾼": "completed",
    "덤불 조끼": "completed", "정의의 손길": "completed",
    "거물의 갑옷": "artifact", "거대한 히드라": "artifact",
    "도박꾼의 칼날": "artifact", "리치베인": "artifact",
    "역병의 보석": "artifact", "지옥불 손도끼": "artifact",
    "지평선의 초점": "artifact", "황금 징수의 총": "artifact",
    "찬란한 도적의 장갑": "radiant", "찬란한 쇼진의 창": "radiant",
    "즈롯 차원문": "completed",
}
# 모루·소모품 등 이름으로 지급되는 기타 보상. 모루·행운 상자는
# 고를 수 있는 지급이라 무작위 기준값에 선택 프리미엄 확률식
# (choice_premium, 추정)을 곱한다. 값은 (아이템 종류, 프리미엄
# 설정 이름)이고, 소모품은 (None, 스테이지 기준값 비율)이다.
_NAMED_EXTRAS = {
    "유물 모루": ("artifact", "artifact"),
    "완성 아이템 모루": ("completed", "completed"),
    "조합 아이템 모루": ("component", "component"),
    "찬란한 아이템 모루": ("radiant", "radiant"),
    "찬란한 행운의 아이템 상자": ("radiant", "radiant_lucky_chest"),
    "행운의 아이템 상자": ("completed", "lucky_chest"),
    "자석 제거기": (None, 0.25), "재조합기": (None, 0.25),
}


def _est_comp(label, value, note):
    comp = {"label": label, "value": _round1(value), "note": note}
    comp = mark_estimated(comp, note)
    return _short(comp, f"{label}: {_round1(value):g} (추정)")


def _named_item_components(t, cfg, stage, round_num):
    """이름 아이템·모루·소모품 지급을 센다.

    획득 문장이 있는 절에서만 세고, 지연 지급(전투 N회 후)은
    지연 할인을 적용한다. 퀘스트 달성 후 'N개 더'는 완료 확률·
    지연을 감안해 할인한다 (추정).
    """
    comps = []
    stage_base = cfg["stage_base"][str(stage)]
    pts = cfg["item_points"]
    counted = set()
    # 긴 이름 먼저: '찬란한 도적의 장갑'이 '도적의 장갑'으로 잡히지 않게
    names = sorted(list(_NAMED_ITEMS) + list(_NAMED_EXTRAS),
                   key=len, reverse=True)
    for name in names:
        if name not in t:
            continue
        for clause in _clauses(t):
            if name not in clause:
                continue
            if not re.search(r"획득|얻|받|선택|장착한 훈련 봇", clause):
                continue
            # 'BF 대검으로 제작되는 완성 아이템'은 대검 지급이 아니다.
            if "제작되는" in clause:
                continue
            if any(name in c and c != name for c in counted):
                continue
            m = re.search(re.escape(name) + r"\s*(\d+)?\s*개?", clause)
            n = int(m.group(1)) if m and m.group(1) else 1
            premium = 1.0
            if name in _NAMED_ITEMS:
                unit = pts[_NAMED_ITEMS[name]] * stage_base
            else:
                kind, rate = _NAMED_EXTRAS[name]
                if kind:
                    # 모루·행운 상자 선택 프리미엄(확률식, 추정)
                    premium = choice_premium(cfg, rate)
                    unit = pts[kind] * stage_base * premium
                else:
                    unit = stage_base * rate
            comp = {"label": f"{name} {n}개",
                    "value": _round1(n * unit),
                    "note": f"{name} {n}개 가치 {_round1(n * unit):g}점"}
            if premium != 1.0:
                comp = mark_estimated(
                    comp, "모루·행운 상자 선택 프리미엄 확률식")
                comp["choice_premium"] = round(premium, 3)
                comp["note"] += (f" (무작위 기준값 x 선택 프리미엄 "
                                 f"{premium:.2f}배, 추정)")
            # 동전 앞/뒷면 중 하나만 받는 보상과 퀘스트 조건 보상은
            # 확률·완료 할인을 적용한다 (추정).
            comp = apply_condition_discount(comp, clause, cfg)
            if re.search(r"\d+회\s*(이후|후)", clause) \
                    and "전투" not in clause:
                comp = _est_comp(comp["label"],
                                 comp["value"] * 0.75,
                                 "퀘스트 완료·지연 할인 (추정)")
            comp = _maybe_delay(comp, clause, cfg, stage, round_num)
            comps.append(comp)
            counted.add(name)
            # 퀘스트 후 같은 아이템 추가 지급
            m2 = re.search(r"(\d+)\s*개\s*더\s*획득", t)
            if m2 and _NAMED_ITEMS.get(name) == "component":
                extra = int(m2.group(1)) * unit * 0.55
                comps.append(_est_comp(
                    f"{name} 추가 {m2.group(1)}개", extra,
                    "퀘스트 완료 확률·지연 할인 (추정)"))
            break
    # 복제기·소모품
    for word, unit_value in (("하급 챔피언 복제기", 4),
                             ("소형 챔피언 복제기", 4),
                             ("챔피언 복제기", 6)):
        if word == "챔피언 복제기" and ("하급 챔피언 복제기" in t
                                        or "소형 챔피언 복제기" in t):
            continue
        for clause in _clauses(t):
            if word in clause and re.search(r"획득|얻|받", clause):
                m = re.search(re.escape(word) + r"\s*(\d+)?\s*개?", clause)
                n = int(m.group(1)) if m and m.group(1) else 1
                comps.append(_est_comp(
                    f"{word} {n}개", n * unit_value,
                    "복제기 개당 가치 (추정)"))
                m2 = re.search(r"전투\s*(\d+)\s*회\s*후[^.]{0,16}1개",
                               t)
                if m2:
                    delay = int(m2.group(1))
                    now = remaining_player_combats(cfg, stage, round_num)
                    after = remaining_player_combats(
                        cfg, stage, round_num, delay)
                    comps.append(_est_comp(
                        f"{word} 추가 1개",
                        unit_value * (after / now if now else 0),
                        "지연 할인 (추정)"))
                break
    return comps


def _named_champion_value_components(t, cfg, stage, round_num):
    """이름만 적힌 챔피언 지급을 평균 단계 가치로 센다 (추정).

    '엘리스, 유나라, 애니를 획득합니다'처럼 쉼표로 나열된 이름과
    '2성 키아나'·'안무가 2명'·'특성 챔피언 3명' 형태를 잡는다.
    단계가 등록된 챔피언(루시안·갈리오)은 따로 세므로 제외한다.
    """
    comps = []
    avg_cost = _audit(cfg, "named_champion_avg_cost", default=2)
    registered = set((cfg.get("champion_costs") or {}).keys())
    for clause in _clauses(t):
        if not re.search(r"획득|얻|받", clause):
            continue
        if "매니저" in clause or "복사본" in clause:
            continue
        # 특성 챔피언 N명 (프리즘 투어 등)
        m = re.search(r"챔피언\s*(\d+)\s*명", clause)
        if m and "단계" not in clause:
            n = int(m.group(1))
            comps.append(_est_comp(
                f"챔피언 {n}명", n * avg_cost,
                "이름 챔피언 평균 단계 가치 (추정)"))
            continue
        # 쉼표 나열 이름: 'A, B, C를 획득'
        m = re.search(r"([가-힣A-Za-z][가-힣A-Za-z ,·]+?)(?:을|를)\s*획득",
                      clause)
        if m:
            names = [x.strip() for x in
                     re.split(r",|·|와 |과 ", m.group(1)) if x.strip()]
            # 절 앞부분 설명이 이름에 섞이면 마지막 이름들만 남긴다.
            names = [re.split(r"[! ]", n)[-1] if "," not in m.group(1)
                     and len(n) > 8 else n for n in names]
            champ_names = []
            for name in names:
                name = re.sub(r"^(?:무작위\s*)?(?:\d성\s*)?", "", name)
                if (name in _NAMED_ITEMS or name in _NAMED_EXTRAS
                        or name in registered or len(name) > 8
                        or any(w in name for w in (
                            "상징", "골드", "아이템", "퀘스트", "칸",
                            "알", "보상", "챔피언", "새로고침", "경험치",
                            "코드", "전리품", "꾸러미", "상자", "모루",
                            "복제기", "소모품", "봇", "팀 규모",
                            "의", "를", "을"))):
                    continue
                champ_names.append(name)
            if champ_names:
                two_star = "2성" in clause
                value = len(champ_names) * avg_cost * (3 if two_star else 1)
                comps.append(_est_comp(
                    "·".join(champ_names) + " 획득", value,
                    "이름 챔피언 평균 단계 가치 (추정)"))
                continue
        # '안무가 2명을 획득'처럼 역할명 + 명수
        m = re.search(r"([가-힣]{2,6})\s*(\d+)\s*명을\s*획득", clause)
        if m and "챔피언" not in m.group(1):
            n = int(m.group(2))
            comps.append(_est_comp(
                f"{m.group(1)} {n}명", n * avg_cost,
                "이름 챔피언 평균 단계 가치 (추정)"))
    return comps


def parse_components(text, cfg, stage, tier, round_num=None):
    """설명 전체를 골드 환산 구성요소 목록으로 쪼갠다.

    조건부·반복·손실·증강 획득처럼 한 줄 수치로 못 잡는 효과를
    빠뜨리지 않기 위한 것이다. 각 항목: {label, value, note?}
    value는 골드 환산 점수다. round_num은 남은 기회 턴 수와
    지연 보상 도착 시점을 계산하는 데 쓴다.
    """
    # 숫자 쉼표만 지운다. 이름 나열 쉼표(엘리스, 유나라, 애니)를
    # 지우면 이름 챔피언을 셀 수 없다. B.F. 대검의 마침표는 절
    # 분리를 깨므로 붙여 쓴다.
    t = re.sub(r"(\d),(\d)", r"\1\2", text or "")
    t = t.replace("B.F. 대검", "BF 대검")
    comps = []
    stage_base = cfg["stage_base"][str(stage)]
    spread = _audit(cfg, "repeat_spread_factor", default=0.55)
    combats = remaining_player_combats(cfg, stage, round_num)
    rounds_left = remaining_rounds(cfg, stage, round_num)
    level_ups = _audit(cfg, "expected_level_ups", stage, 3)
    skip_stat = False
    handled_clauses = set()

    # ---- 극단값 감사: 숫자 오독이 확인된 형태 ----
    # 투자+/++: '50골드를 모은 상태에서 초과 10골드마다'는 보유
    # 임계값이지 골드 획득이 아니다. 임계값을 획득으로 읽어
    # 81점까지 부풀던 것을 라운드당 새로고침 기대값으로 바꾼다.
    if "골드를 모은 상태에서 초과" in t:
        for clause in _clauses(t):
            if "모은 상태" in clause:
                handled_clauses.add(clause)
        # 평균 보유 60골드 유지 시 라운드당 새로고침 1회 (추정)
        comps.append(_est_comp(
            "초과 골드 새로고침", reroll_value(cfg, rounds_left, spread=True),
            "보유 골드 유지 시 라운드당 새로고침 1회, 활용 할인 (추정)"))
    # 대출 선지급: 다음 증강 한 등급 하락 손실을 차감한다.
    # 4-2에는 다음 증강이 없어 손실이 없다.
    if "다음 증강이 한 등급 낮아집니다" in t and stage < 4:
        next_base = cfg["stage_base"][str(stage + 1)]
        loss = next_base * (cfg["tier_value"]["gold"]
                            - cfg["tier_value"]["silver"])
        comps.append({"label": "다음 증강 등급 하락 손실",
                      "value": -loss,
                      "note": f"다음 증강 골드-실버 평균 차이 {loss:g}점 차감"})
    # 증강된 힘: 다음 증강 한 등급 상승 이득. 4-2는 다음 증강이
    # 없어 0점이 맞다.
    if "다음 증강이 한 등급 높아집니다" in t or \
            "다음 증강의 등급이 한 단계" in t:
        if stage < 4:
            next_base = cfg["stage_base"][str(stage + 1)]
            gain = next_base * (cfg["tier_value"]["gold"]
                                - cfg["tier_value"]["silver"])
            comps.append(_est_comp(
                "다음 증강 등급 상승", gain,
                "다음 증강 실버-골드 평균 차이 (추정)"))
        else:
            comps.append({"label": "다음 증강 등급 상승", "value": 0,
                          "note": "4-2에는 다음 증강이 없어 0점"})
    # 훈련 봇 변환: 잃는 챔피언 전부를 체력 1150 스탯으로 세면
    # 안 된다. 챔피언을 잃고 훈련 봇으로 바꾸는 순가치만 센다.
    if "모든 챔피언을 잃습니다" in t and "훈련 봇" in t:
        skip_stat = True
        comps.append(_est_comp(
            "훈련 봇 변환 순가치", stage_base * 1.0,
            "잃은 챔피언을 훈련 봇으로 바꾸는 순가치, "
            "스테이지당 체력 증가 포함 (추정)"))
    # 황금 드래곤: 거물의 갑옷 스탯 전액이 아니라 유물 가치에서
    # 팀 슬롯 1칸 손실을 빼고 골드 생성을 더한다.
    if "거물의 갑옷" in t and "팀 슬롯" in t:
        skip_stat = True
        slot_loss = stage_base * _audit(
            cfg, "team_slot_value_rate", default=1.6)
        comps.append(_est_comp(
            "팀 슬롯 1칸 손실", -slot_loss,
            "챔피언 1명분 팀 슬롯 상실 (추정)"))
        comps.append(_est_comp(
            "거물의 갑옷 골드 생성", stage_base * 0.4,
            "골드 생성 기대값 (추정)"))
    # 매니저 칸: 칸 2개 + 매니저 배율 스탯 + 챔피언 2명.
    # '최대 체력을 1.1'은 1.1배이지 +1.1이 아니다.
    if "매니저 칸" in t:
        skip_stat = True
        comps.append(_est_comp(
            "매니저 칸 2개", stage_base * 1.6,
            "매니저 칸 2개 가치 (추정)"))
        comps.append(_est_comp(
            "매니저 배율 스탯", stage_base * 0.6,
            "체력 1.1배·칸 효과 1.5배 (추정)"))
        avg_cost = _audit(cfg, "named_champion_avg_cost", default=2)
        champ_value = 2 * avg_cost
        if "4라운드 후" in t:
            champ_value *= 0.8
        comps.append(_est_comp(
            "레오나·신동 획득", champ_value,
            "이름 챔피언 평균 단계 가치, 지연 할인 (추정)"))
        for clause in _clauses(t):
            if "레오나" in clause:
                handled_clauses.add(clause)
    # 경험치 구매 할인·추가 경험치와 레벨업 보상 (출세가도·레벨 업!)
    if "경험치 구매 비용이" in t:
        purchases = _audit(cfg, "expected_xp_purchases", stage, 11)
        m_disc = re.search(r"경험치 구매 비용이\s*(\d+)", t)
        discount = float(m_disc.group(1)) if m_disc else 1
        comps.append(_est_comp(
            "경험치 구매 할인", purchases * discount * spread,
            "남은 경험치 구매 횟수 추정, 분산 할인 (추정)"))
        skip_stat = True
    if "경험치를 구매하면" in t and "추가 경험치" in t:
        purchases = _audit(cfg, "expected_xp_purchases", stage, 11)
        m_xp = re.search(r"(\d+)\s*의 추가 경험치", t)
        extra_xp = float(m_xp.group(1)) if m_xp else 2
        comps.append(_est_comp(
            "구매 시 추가 경험치", purchases * extra_xp * 0.45,
            "남은 경험치 구매 횟수·후반 가치 하락 (추정)"))
        m_now = re.search(r"즉시\s*(\d+)\s*얻습니다", t)
        if m_now:
            comps.append({"label": f"경험치 {m_now.group(1)}",
                          "value": float(m_now.group(1)),
                          "note": "즉시 경험치"})
        for clause in _clauses(t):
            if "경험치" in clause:
                handled_clauses.add(clause)
    # 프리즘 티켓: 45%는 골드량이 아니라 무료 새로고침 확률이다.
    if "확률로 무료 새로고침" in t:
        m_p = re.search(r"(\d+(?:\.\d+)?)%\s*확률로 무료 새로고침", t)
        p = float(m_p.group(1)) / 100 if m_p else 0.45
        paid = {2: 25, 3: 20, 4: 12}.get(stage, 20)
        free = paid * p / max(0.05, 1 - p)
        comps.append(_est_comp(
            "무료 새로고침 기대값", reroll_value(cfg, free) * 0.85,
            "유료 새로고침 횟수 추정, 연쇄 확률·활용 할인 (추정)"))
        for clause in _clauses(t):
            handled_clauses.add(clause)
    # 주사위 숫자만큼 골드: 기대값 3.5
    if "주사위를 굴려 나온 숫자만큼 골드" in t:
        comps.append(_est_comp(
            "주사위 골드", 3.5, "주사위 기대값 3.5 (추정)"))
    # 이자 저장 (자본 이익): 저장된 이자는 골드 획득 문구가 아니다.
    m_store = re.search(r"저장된 골드의\s*(\d+)%를 획득", t)
    if m_store:
        stored = {2: 12, 3: 6, 4: 0}.get(stage, 6)
        comps.append(_est_comp(
            "저장된 이자", stored * float(m_store.group(1)) / 100 * 0.8,
            "3-3까지 누적 이자 추정, 지연 할인 (추정)"))
        for clause in _clauses(t):
            if "저장된 골드" in clause:
                handled_clauses.add(clause)
    # 연승 설정·진행도 두 배: 추가 연승 골드 기대값 (추정)
    if "연승을 +" in t or "진행도를 두 배로" in t:
        comps.append(_est_comp(
            "연승·연패 추가 골드", 4, "추가 연승 골드 기대값 (추정)"))
    # 1단계 챔피언 3성 변환 (동료 제작)
    if "1단계 챔피언이 3성으로 변합니다" in t:
        comps.append(_est_comp(
            "1단계 3성 변환 순가치", 5.6,
            "3성 가치에서 구매 비용·조건 확률 차감 (추정)"))
    # 전장 챔피언 단계 상승 (대격변 생성기)
    if "1단계 더 높은 무작위 챔피언으로" in t:
        team = {2: 6, 3: 7, 4: 8}.get(stage, 7)
        comps.append(_est_comp(
            "전장 챔피언 단계 상승", team * 0.7,
            "챔피언당 단계 상승 순가치 (추정)"))
    # 대기석 챔피언 변환 (판도라의 대기석)
    if "대기석 가장 오른쪽" in t and "변신합니다" in t:
        comps.append(_est_comp(
            "대기석 챔피언 변환", stage_base * 1.2,
            "원하는 챔피언을 뽑을 선택권 가치 (추정)"))
    # N골드 가치 챔피언 지급 (재결합 공연·부스터 팩)
    m_worth = re.search(r"(\d+)\s*골드 가치의[^.]{0,24}챔피언을 획득(?!하면)", t)
    if m_worth:
        comps.append({"label": f"{m_worth.group(1)}골드 가치 챔피언",
                      "value": float(m_worth.group(1)),
                      "note": "챔피언 가치 총합 그대로"})
        for clause in _clauses(t):
            if "골드 가치" in clause:
                handled_clauses.add(clause)
    # 전략가 체력 손실 (미래 집중)
    m_php = re.search(r"전략가 체력을\s*(\d+)\s*잃", t)
    if m_php:
        skip_stat = True
        comps.append(_est_comp(
            "전략가 체력 손실",
            -float(m_php.group(1)) * _audit(
                cfg, "player_hp_value", default=0.5),
            "플레이어 체력 가치 (추정)"))
    # 레벨업마다 레벨+1 새로고침 (흥청망청)
    if "레벨+1만큼 상점 새로고침" in t:
        avg_level = _audit(cfg, "expected_player_level", stage, 6)
        total_rerolls = level_ups * (avg_level + 1)
        comps.append(_est_comp(
            "레벨업 새로고침", reroll_value(cfg, total_rerolls, spread=True),
            "남은 레벨업 횟수·평균 레벨 추정 (추정)"))
    # 특성 단계 보상 (특성 사다리)
    if "요구 특성 개수 및 보상이 증가" in t:
        comps.append(_est_comp(
            "특성 단계 보상", stage_base * 1.5,
            "단계별 보상 달성 확률 추정 (추정)"))
    # 라운드마다 영구 체력 부여 (요리용 냄비)
    if "영구적으로 체력을" in t and "부여" in t:
        skip_stat = True
        comps.append(_est_comp(
            "영구 체력 부여", stage_base * 0.8,
            "라운드마다 누적 체력 평균 가치 (추정)"))
    # 공동 선택 보상 (유리한 조건): 체력·골드·미선택 보상에서
    # 선택권 상실 가치를 뺀다.
    if "공동 선택 보상을 선택할 수 없습니다" in t:
        skip_stat = True
        carousels = {2: 2, 3: 1, 4: 1}.get(stage, 1)
        comps.append(_est_comp(
            "공동 선택 반복 보상",
            carousels * (8 + 3 + 3) - stage_base,
            "공동 선택 횟수·미선택 보상·선택권 상실 (추정)"))
        for clause in _clauses(t):
            if "공동 선택" in clause:
                handled_clauses.add(clause)
    # 거대 훈련 봇 (탑)
    if "거대 훈련 봇을 획득" in t:
        comps.append(_est_comp(
            "거대 훈련 봇", stage_base * 1.4,
            "훈련 봇 전투 가치 (추정)"))
        skip_stat = True
    if "꾸러미를 다시 획득" in t:
        for clause in _clauses(t):
            handled_clauses.add(clause)
    # 회색 전리품 구 (추가 선물): 즉시 구 + 열 때마다 확률 추가
    m_orb = re.search(r"회색 전리품 구\s*(\d+)개를 획득", t)
    if m_orb:
        remaining_orbs = {2: 6, 3: 4, 4: 2.5}.get(stage, 4)
        comps.append(_est_comp(
            "회색 전리품 구",
            (int(m_orb.group(1)) + 0.35 * remaining_orbs) * 4,
            "전리품 구 개당 가치·남은 구 수 (추정)"))
        for clause in _clauses(t):
            if "전리품 구" in clause:
                handled_clauses.add(clause)
    # 치명타·정밀 (보석 연꽃): 치명타 확률은 피해 증폭으로
    # 그대로 읽지 않고 절반으로 환산한다 (추정).
    m_crit = re.search(r"치명타 확률(?:을|를)?\s*(\d+(?:\.\d+)?)%", t)
    if m_crit and "정밀" in t:
        skip_stat = True
        crit = float(m_crit.group(1))
        m_cdmg = re.search(r"치명타 피해량\s*(\d+(?:\.\d+)?)%", t)
        cdmg = float(m_cdmg.group(1)) if m_cdmg else 0
        comps.append(_est_comp(
            "치명타·정밀 스탯",
            crit * 0.5 + cdmg * 0.3 + 5
            + (0.9 if "추가 정밀" in t else 0),
            "치명타 환산·정밀 가치 (추정)"))
    elif m_crit:
        # 정밀 없는 치명타 확률(치명타 룬+)도 같은 환산으로 센다.
        comps.append(_est_comp(
            "치명타 확률 스탯", float(m_crit.group(1)) * 0.5,
            "치명타 환산 (추정)"))
    # 환산이 애매해 빠져 있던 항목 (전수 확인, 전부 추정):
    # 이동 속도·주사위 행운·돌진은 각 +0.5점, 상대 정보와
    # 같은 특성 조건부 피해 증폭 증가분은 확률로 환산한다.
    if "이동 속도가 증가" in t:
        comps.append(_est_comp(
            "이동 속도", 0.5, "이동 속도 가치 (추정)"))
    if "행운이 깃듭니다" in t:
        comps.append(_est_comp(
            "주사위·동전 행운", 0.5,
            "행운 크기 미확인 (추정)"))
    if "다음 대상에게 돌진" in t:
        comps.append(_est_comp(
            "돌진", 0.5, "돌진 위치 가치 (추정)"))
    if "다음에 싸울 상대를 알 수 있습니다" in t:
        comps.append(_est_comp(
            "상대 정보·조건부 증폭", 2.6,
            "정보 0.5 + 증폭 증가분 7% x 확률 30% (추정)"))
    # 피해 흡혈·보호막 (천상의 축복)
    m_vamp = re.search(r"피해 흡혈을\s*(\d+(?:\.\d+)?)%", t)
    if m_vamp:
        skip_stat = True
        vamp = float(m_vamp.group(1))
        m_shield = re.search(r"최대\s*(\d+)의 피해를 흡수하는 보호막", t)
        shield = float(m_shield.group(1)) if m_shield else 0
        comps.append(_est_comp(
            "흡혈·보호막 스탯",
            vamp * 0.5 + shield / cfg["stat_points"]["hp_per_point"] * 0.2,
            "흡혈 환산·보호막 상한 할인 (추정)"))
    # 상점 비활성 후 경험치 (시간 건너뛰기): 지연·상실 차감
    if "상점이 비활성화됩니다" in t:
        m_xp = re.search(r"경험치를\s*(\d+)", t)
        if m_xp:
            comps.append(_est_comp(
                "지연 경험치", float(m_xp.group(1)) * 0.7 - stage_base,
                "상점 비활성 손실·지연 할인 (추정)"))
            for clause in _clauses(t):
                if "경험치" in clause or "비활성화" in clause:
                    handled_clauses.add(clause)
    # A면/B면 선택 효과 (고통을 열정으로): 양면을 합산하지 않는다.
    if "A면에서는" in t and "B면에서는" in t:
        skip_stat = True
        loss_gold = combats * 0.5 * 3 * spread
        comps.append(_est_comp(
            "A면/B면 중 큰 쪽", max(loss_gold, stage_base),
            "양면 중 하나만 적용, 패배 골드 기대값 (추정)"))
        for clause in _clauses(t):
            if "B면" in clause or "반짝이" in clause:
                handled_clauses.add(clause)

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
    # '재즈 상징, 정령의 형상, 갈리오를 획득'처럼 개수 없이
    # 나열된 상징도 1개로 센다.
    m = re.search(r"상징\s*(\d+)\s*개", t)
    if not m and re.search(r"상징[^.]{0,30}(획득|얻|받)", t) \
            and "상징이" not in t:
        class _M:
            def group(self, i):
                return "1"
        m = _M()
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

    # 챔피언 지급: 단계 x 명수 = 상점가 환산. 2성은 복사본
    # 3명분이라 3배로 센다.
    for clause in _clauses(t):
        if clause in handled_clauses:
            continue
        for m in re.finditer(r"(\d+)\s*단계\s*(?:\d성\s*)?(?:비탱커\s*|탱커\s*)?챔피언\s*(\d+)\s*명", clause):
            cost, n = int(m.group(1)), int(m.group(2))
            two_star = bool(re.search(
                r"2성\s*(?:비탱커\s*|탱커\s*)?챔피언",
                clause[max(0, m.start() - 4):m.end() + 4]))
            value = cost * n * (3 if two_star else 1)
            comps.append(_maybe_delay(apply_condition_discount(
                {"label": f"{cost}단계 {'2성 ' if two_star else ''}챔피언 {n}명",
                 "value": value},
                clause, cfg), clause, cfg, stage, round_num))
        # '무작위 2단계 2성 챔피언 1명'처럼 명수가 뒤에 없는 형태와
        # '1단계 2성 탱커 챔피언 및 상징' 형태
        if not re.search(r"챔피언\s*\d+\s*명", clause):
            m = re.search(r"(\d+)\s*단계\s*(2성\s*)?(?:비탱커\s*|탱커\s*)?챔피언", clause)
            if m and re.search(r"획득|얻|받", clause) \
                    and "복사본" not in clause and "상징" not in clause[:m.start()]:
                cost = int(m.group(1))
                value = cost * (3 if m.group(2) else 1)
                comps.append(_maybe_delay(
                    {"label": f"{cost}단계 {'2성 ' if m.group(2) else ''}챔피언",
                     "value": value},
                    clause, cfg, stage, round_num))
    # 지연 추가 챔피언: '5라운드 후 3명 더 획득' (챔피언 공중 보급)
    m_more = re.search(r"(\d+)\s*라운드\s*후\s*(\d+)\s*명\s*더\s*획득", t)
    if m_more:
        delay, n = int(m_more.group(1)), int(m_more.group(2))
        comps.append(apply_delay_discount(
            _est_comp(f"{delay}라운드 후 챔피언 {n}명", n * 2,
                      "추가 챔피언 평균 단계 가치 (추정)"),
            delay, cfg, stage, round_num))
        if "공중 보급" in t:
            comps.append(_est_comp(
                "이후 공중 보급 증가분", stage_base * 0.8,
                "지연·인원 증가분 기대값 (추정)"))
    # 레벨업마다 챔피언/골드 (생일 선물·수호자의 친구·출세가도)
    if "레벨 업할 때마다" in t:
        if "2성 챔피언" in t:
            # 상점 레벨-4단계 2성 평균 가치 + 1골드, 분산 할인
            comps.append(_est_comp(
                "레벨업마다 2성 챔피언+골드",
                level_ups * 7 * spread,
                "남은 레벨업 횟수·평균 챔피언 가치 (추정)"))
            for clause in _clauses(t):
                if "레벨 업할 때마다" in clause:
                    handled_clauses.add(clause)
        elif "동일한 챔피언" in t:
            m_cost = re.search(r"(\d+)\s*단계\s*챔피언", t)
            cost = int(m_cost.group(1)) if m_cost else 2
            comps.append(_est_comp(
                "레벨업마다 동일 챔피언",
                level_ups * cost * spread,
                "남은 레벨업 횟수 추정, 분산 할인 (추정)"))
        if "상점 새로고침" in t:
            m_r = re.search(r"상점 새로고침을\s*(\d+)\s*회", t)
            n_r = int(m_r.group(1)) if m_r else 2
            comps.append(_est_comp(
                "레벨업마다 새로고침+체력",
                level_ups * (n_r * cfg["reroll_gold_each"] * 0.6
                             + 2 * _audit(cfg, "player_hp_value",
                                          default=0.5)) * spread / 0.55 * 0.8,
                "남은 레벨업 횟수 추정 (추정)"))
            for clause in _clauses(t):
                if "레벨 업할 때마다" in clause:
                    handled_clauses.add(clause)
    # 라운드마다 챔피언 복사본 (기다림의 미학·복제 생성·슬쩍하기)
    if "복사본을 각 라운드" in t or "복사본 1개를 획득" in t \
            or "복사본 1명을 획득" in t:
        m_cost = re.search(r"(\d+)\s*단계\s*챔피언", t)
        cost = int(m_cost.group(1)) if m_cost else 2
        # 복사본은 대기석·3성 상한 때문에 전부 쓸 수 없다 (추정)
        effective = min(rounds_left, 12)
        comps.append(_est_comp(
            "라운드마다 챔피언 복사본",
            effective * cost * 0.6,
            "대기석·3성 상한으로 유효 복사본 제한 (추정)"))
        for clause in _clauses(t):
            if "복사본" in clause:
                handled_clauses.add(clause)
    # 스테이지마다 챔피언 (일상물): 단계가 오르며 5단계에서 종료
    if "스테이지당 두 번" in t and "챔피언" in t:
        comps.append(_est_comp(
            "스테이지마다 챔피언", stage_base * 1.7,
            "단계 상승 챔피언 순가치, 특성 적합 할인 (추정)"))
    # 꾸러미 반복 (호화로운 정기 구독)
    if "꾸러미를 다시 획득" in t:
        bundle = 5 + 3 + 5  # 5단계 + 1단계 2성 + 5골드
        comps.append(_est_comp(
            "꾸러미 3회", bundle * (1 + 0.7 + 0.5),
            "다음 스테이지 반복분 지연 할인 (추정)"))
        for clause in _clauses(t):
            handled_clauses.add(clause)

    # 이름으로 지급되는 챔피언 (루시안·갈리오 등 등록된 단계만)
    comps.extend(_named_champion_components(t, cfg))
    # 이름만 적힌 챔피언·아이템 지급
    if "매니저 칸" not in t:
        comps.extend(_named_champion_value_components(
            t, cfg, stage, round_num))
    comps.extend(_named_item_components(t, cfg, stage, round_num))

    # 탐사 퀘스트 보상: 잃는 챔피언 가치는 보상에서 빼서 계산하므로
    # 아래 골드 손실로 또 세지 않는다.
    expedition = _expedition_component(t, cfg, stage, round_num)
    if expedition:
        comps.append(expedition)

    repeat_gold = _repeat_takedown_gold_component(t, cfg, stage, round_num)
    if repeat_gold:
        comps.append(repeat_gold)

    # 반복 보상: 라운드마다·전투 후·스테이지마다 받는 골드/경험치/
    # 새로고침은 한 번만 세지 않고 남은 횟수에 분산 할인을 적용한다.
    # 이자 상실(수완가·장기 투자)은 반복 보상에서 차감한다.
    interest_loss = 0.0
    if "이자가 없는 대신" in t or "더 이상 이자를 획득하지 않으며" in t:
        interest_loss = combats * 2 * spread
        comps.append(_est_comp(
            "이자 상실", -interest_loss,
            "전투당 평균 이자 2골드 상실 추정, 분산 할인 (추정)"))
    if "최대 이자가" in t:
        m_int = re.search(r"최대 이자가\s*(\d+)\s*증가", t)
        extra = float(m_int.group(1)) if m_int else 2
        comps.append(_est_comp(
            "최대 이자 증가", combats * extra * 0.2,
            "추가 이자 활용률 추정 (추정)"))

    def _occurrences(clause):
        if "공동 선택" in clause:
            return {2: 2, 3: 1, 4: 1}.get(stage, 1), "공동 선택 횟수"
        if "매 스테이지" in clause or "스테이지마다" in clause \
                or "스테이지 시작 시" in clause:
            return max(0, 6 - stage), "남은 스테이지 수"
        if "라운드마다" in clause or "각 라운드" in clause \
                or "매 라운드" in clause:
            return rounds_left, "남은 라운드 수"
        if re.search(r"전투[^.]{0,16}(후|종료|때마다|승리|패배)", clause) \
                or "전투 승리 후" in clause \
                or "전투 패배 후" in clause:
            return combats, "남은 전투 수"
        return None, None

    repeat_handled = set()
    for clause in _clauses(t):
        if clause in handled_clauses:
            continue
        occ, occ_label = _occurrences(clause)
        if occ is None:
            continue
        # '전투 5회 후'·'6라운드 후'는 반복이 아니라 지연이다.
        if re.search(r"(전투|라운드)\s*\d+\s*(회|라운드)?\s*후", clause):
            continue
        if "훔치" in clause:
            continue
        # 조건부 경험치(대기석 가득 등)는 전용 계산이 따로 있다.
        if "경험치" in clause and ("가득" in clause or "없다면" in clause):
            continue
        if "복사본" in clause or "상징" in clause:
            continue
        prob = 1.0
        if "승리" in clause:
            prob = 0.5
        elif "패배" in clause:
            prob = 0.5
        elif "구매하지 않았다면" in clause:
            prob = 0.5
        elif "없을 때마다" in clause or "가득" in clause:
            prob = 0.5
        got = False
        gold_amounts = [float(m.group(1)) for m in
                        re.finditer(r"(\d+(?:\.\d+)?)\s*골드", clause)]
        if gold_amounts and "저축한" not in clause \
                and "모은 상태" not in clause \
                and re.search(r"획득|얻|받|훔치|떨어뜨립니다", clause):
            if "즉시" in clause and len(gold_amounts) > 1:
                # '즉시 7골드, 이후 매 스테이지 7골드'는 즉시분과
                # 반복분을 나눠 센다. 반복 횟수는 이후 스테이지 수다.
                comps.append({"label": f"{gold_amounts[0]:g}골드 획득",
                              "value": gold_amounts[0],
                              "note": "즉시 골드"})
                for amount in gold_amounts[1:]:
                    comps.append(_est_comp(
                        f"반복 {amount:g}골드",
                        amount * max(0, occ - 1) * prob * spread,
                        f"{occ_label} 추정, 분산 할인 (추정)"))
            else:
                for amount in gold_amounts:
                    comps.append(_est_comp(
                        f"반복 {amount:g}골드",
                        amount * occ * prob * spread,
                        f"{occ_label} 추정, 분산 할인 (추정)"))
            got = True
        xp_amounts = [float(x) for x in re.findall(
            r"(\d+(?:\.\d+)?)\s*(?:의\s*)?경험치", clause)]
        m_xp = re.search(r"경험치(?:를|을)?\s*(\d+(?:\.\d+)?)", clause)
        if (m_xp or xp_amounts) and re.search(r"획득|얻|받", clause):
            if "승리" in clause and "패배" in clause and xp_amounts:
                xp = sum(xp_amounts) / len(xp_amounts)
                prob = 1.0
            elif m_xp:
                xp = float(m_xp.group(1))
            else:
                xp = xp_amounts[0]
            comps.append(_est_comp(
                f"반복 경험치 {xp:g}",
                xp * occ * prob * 0.35,
                f"{occ_label} 추정, 후반 경험치 가치 하락 (추정)"))
            got = True
        # '즉시 새로고침 16회, 라운드마다 3회'는 즉시분과 반복분을
        # 나눠 센다. 반복 횟수는 라운드마다 뒤 숫자를 쓴다.
        m_r = re.search(r"라운드마다\s*(\d+)\s*회", clause) or \
            re.search(r"(?:새로고침|리롤)(?:을|를)?\s*(\d+)?\s*회?", clause)
        if m_r and re.search(r"획득|얻|받", clause) \
                and "새로고침" in clause:
            n_r = int(m_r.group(1)) if m_r.group(1) else 1
            m_imm = re.search(
                r"즉시[^.]{0,16}새로고침(?:을|를)?\s*(\d+)\s*회", clause)
            if m_imm:
                comps.append(_est_comp(
                    f"새로고침 {m_imm.group(1)}회",
                    reroll_value(cfg, int(m_imm.group(1))),
                    "새로고침 한계 가치 (추정)"))
            comps.append(_est_comp(
                f"반복 새로고침 {n_r}회",
                reroll_value(cfg, n_r * occ * prob, spread=True),
                f"{occ_label} 추정, 한계 가치·활용 할인 (추정)"))
            got = True
        if got:
            repeat_handled.add(clause)
    # 피라미드 사기: 상대가 감염될수록 훔칠 상대가 줄어든다.
    if "피라미드 사기" in t and "훔치" in t:
        m_steal = re.search(r"(\d+)\s*골드를 훔치", t)
        steal = float(m_steal.group(1)) if m_steal else 1
        effective = {2: 6, 3: 5, 4: 4}.get(stage, 5)
        comps.append(_est_comp(
            "피라미드 사기 골드 훔치기", steal * effective,
            "감염 확산으로 유효 전투 수 제한 (추정)"))
        if "사기 상태인 플레이어 하나당" in t:
            comps.append(_est_comp(
                "사기 인원당 골드", rounds_left * 1.5 * 0.4,
                "평균 사기 인원·분산 할인 (추정)"))
        for clause in _clauses(t):
            if "훔치" in clause or "사기 상태인 플레이어" in clause:
                repeat_handled.add(clause)
                handled_clauses.add(clause)
    # 아이템 없는 챔피언 사망 시 골드 (다 쓸 데가 있다니까):
    # 45%는 골드량이 아니라 확률이다.
    if "사망하면" in t and "확률로" in t and "골드" in t:
        m_p = re.search(r"(\d+(?:\.\d+)?)%\s*확률로\s*(\d+)\s*골드", t)
        if m_p:
            p = float(m_p.group(1)) / 100
            amount = float(m_p.group(2))
            comps.append(_est_comp(
                "사망 시 골드", combats * 2 * p * amount * spread,
                "전투당 아이템 없는 챔피언 사망 수 추정 (추정)"))
            for clause in _clauses(t):
                if "사망하면" in clause:
                    handled_clauses.add(clause)
    # 승리 시 생존자당 확률 골드 (댄스 파티)
    if "생존한 챔피언 1명당" in t and "확률로" in t:
        m_p = re.search(r"(\d+(?:\.\d+)?)%\s*확률로\s*(\d+)\s*골드", t)
        m_bonus = re.search(r"안무가 1명당 확률이\s*(\d+)%", t)
        if m_p:
            p = float(m_p.group(1)) / 100
            if m_bonus:
                p += 2 * float(m_bonus.group(1)) / 100
            survivors = _audit(cfg, "expected_survivors", default=3)
            comps.append(_est_comp(
                "승리 시 확률 골드",
                combats * 0.5 * survivors * p * float(m_p.group(2))
                * spread,
                "생존 챔피언 수 추정, 분산 할인 (추정)"))
            for clause in _clauses(t):
                if "생존한 챔피언" in clause or "안무가 1명당" in clause:
                    handled_clauses.add(clause)

    # 골드 획득/손실 (증강 획득 문구의 등급 단어와 겹치지 않게 숫자+골드만)
    # 임계값(50골드를 모은 상태)·상한(최대 80골드)·이자 설명
    # (저축한 10골드당)·챔피언 가치(N골드 가치)는 획득이 아니다.
    for clause in _clauses(t):
        if clause in handled_clauses or clause in repeat_handled:
            continue
        if repeat_gold and "처치" in clause and "회마다" in clause:
            continue
        if expedition and "강력한 보상" in clause:
            continue
        for m in re.finditer(r"(\d+(?:\.\d+)?)\s*골드", clause):
            amount = float(m.group(1))
            tail = clause[m.end():m.end() + 8]
            head = clause[max(0, m.start() - 8):m.start()]
            if "가치" in tail or "최대" in head or "저축한" in clause \
                    or "모은 상태" in clause or "초과" in head \
                    or "모으면" in tail:
                continue
            # 레벨 도달·탈락 조건 골드는 늦게 받으므로 지연 할인
            m_level = re.search(r"(\d+)\s*레벨에 도달하면", clause)
            m_elim = re.search(r"플레이어\s*(\d+)\s*명이 탈락하면", clause)
            if m_level and re.search(r"획득|얻|받", clause):
                factor, prob, marginal = level_reach_factor(
                    cfg, int(m_level.group(1)))
                comps.append(_est_comp(
                    f"{m_level.group(1)}레벨 도달 {amount:g}골드",
                    amount * factor,
                    f"도달 확률 {prob:g}×한계 가치 {marginal:g} (추정)"))
                continue
            if m_elim and re.search(r"획득|얻|받", clause):
                value, prob, util = elimination_gold_value(
                    cfg, int(m_elim.group(1)), amount)
                comps.append(_est_comp(
                    f"탈락 후 {amount:g}골드", value,
                    f"수령 확률 {prob:g}×활용률 {util:g} (추정)"))
                continue
            tail30 = clause[m.end():m.end() + 30]
            if re.search(r"획득|얻|받|증가|떨어뜨립니다", tail30):
                comps.append(_maybe_delay(apply_condition_discount(
                    {"label": f"{amount:g}골드 획득", "value": amount},
                    clause, cfg), clause, cfg, stage, round_num))
            elif re.search(r"잃|소모|지불|차감", clause):
                comps.append(apply_condition_discount(
                    {"label": f"{amount:g}골드 손실", "value": -amount},
                    clause, cfg))
            elif re.search(r"획득|얻|받|증가|떨어뜨립니다", clause):
                comps.append(_maybe_delay(apply_condition_discount(
                    {"label": f"{amount:g}골드 획득", "value": amount},
                    clause, cfg), clause, cfg, stage, round_num))

    # 경험치: 조건부 반복 vs 즉시. '경험치를 20 얻습니다'처럼
    # 조사가 붙은 형태와 '즉시 및 다음 N번' 반복을 잡는다.
    for clause in _clauses(t):
        if clause in handled_clauses or clause in repeat_handled:
            continue
        m = re.search(r"경험치(?:를|을)?\s*(\d+(?:\.\d+)?)", clause) or \
            re.search(r"(\d+(?:\.\d+)?)\s*(?:의\s*)?경험치", clause)
        if not m:
            continue
        xp = float(m.group(1))
        m_rep = re.search(r"즉시 및 다음\s*(\d+)\s*번", clause)
        if m_rep:
            count = 1 + int(m_rep.group(1))
            comps.append(_est_comp(
                f"경험치 {xp:g} x {count}회",
                xp * count * 0.55,
                "반복 지급 지연·후반 가치 하락 (추정)"))
        elif any(w in clause for w in CONDITION_WORDS):
            # 턴마다 조건을 채워야 받는 경험치는 남은 기회 턴 수와
            # 턴별 충족 확률·가치 감소를 반영해 합산한다.
            comps.append(turn_based_conditional_xp(
                cfg, stage, round_num, xp, clause))
        else:
            comps.append(_maybe_delay(
                {"label": f"경험치 {xp:g}",
                 "value": xp * cfg["xp_gold_each"]},
                clause, cfg, stage, round_num))

    # 리롤/새로고침: '새로고침을 10회' 조사 형태 포함.
    # 레벨 도달 조건 새로고침은 지연 할인한다.
    for clause in _clauses(t):
        if clause in handled_clauses or clause in repeat_handled:
            continue
        m = re.search(r"(?:리롤|새로고침)(?:을|를)?\s*(\d+)\s*회", clause)
        if not m:
            continue
        n = int(m.group(1))
        m_level = re.search(r"(\d+)\s*레벨에 도달하면", clause)
        if m_level:
            factor, prob, marginal = level_reach_factor(
                cfg, int(m_level.group(1)))
            comps.append(_est_comp(
                f"{m_level.group(1)}레벨 도달 새로고침 {n}회",
                n * cfg["reroll_gold_each"] * factor,
                f"도달 확률 {prob:g}×한계 가치 {marginal:g} (추정)"))
        else:
            comp = {"label": f"새로고침 {n}회",
                    "value": reroll_value(cfg, n)}
            if n > 10:
                comp = mark_estimated(comp, "새로고침 한계 가치")
            comps.append(_maybe_delay(apply_condition_discount(
                comp, clause, cfg), clause, cfg, stage, round_num))

    # 아이템 지급 (상징은 위에서 따로 셌으므로 제외)
    item_words = [("찬란한 아이템", "radiant"), ("유물 아이템", "artifact"),
                  ("완성 아이템", "completed"), ("조합 아이템", "component"),
                  ("재료 아이템", "component"), ("탱커 아이템", "completed"),
                  ("임시 추천 아이템", "completed"),
                  ("뒤집개", "spatula"), ("프라이팬", "spatula")]
    gained_component_count = 0
    gained_special_count = 0
    for word, key in item_words:
        # 획득 문장이 있는 절에서만 센다. '뒤집개 및 프라이팬이 스탯을
        # 얻습니다' 같은 스탯 문장을 아이템 지급으로 또 세지 않는다.
        # 모루는 이름 보상에서 따로 세므로 여기서 또 세지 않는다.
        clause = next((c for c in _clauses(t)
                       if word in c and re.search(r"획득|얻|받|선택", c)
                       and "모루" not in c
                       and c not in handled_clauses
                       and not _stat_kwargs(c)), "")
        if not clause:
            continue
        # '조합 아이템 3개 중 1개를 선택'은 3개가 아니라 1개다.
        m_choice = re.search(r"(\d+)\s*(?:개|가지)\s*중\s*(\d+)\s*개", clause)
        m = re.search(re.escape(word) + r"\s*(\d+)?\s*개?", clause)
        if not m:
            continue
        n = int(m_choice.group(2)) if m_choice else (
            int(m.group(1)) if m.group(1) else 1)
        # '즉시 및 다음 N번 라운드 시작 시 조합 아이템 1개' 반복 지급
        m_rep = re.search(r"즉시 및 다음\s*(\d+)\s*번", clause)
        repeat_factor = 1.0
        if m_rep:
            repeat_factor = 1 + int(m_rep.group(1)) * 0.75
        # '다음 N라운드 동안 복사본을 1개씩' 추가 지급
        m_copy = re.search(r"다음\s*(\d+)\s*라운드 동안[^.]{0,24}복사본", t)
        if m_copy and key == "component":
            repeat_factor += int(m_copy.group(1)) * 0.85
        # 마나 사용량마다 추가 조합 아이템 (얽힌 마법, 최대 3개)
        if "마나를" in t and "추가로 조합 아이템" in t \
                and key == "component":
            repeat_factor += 1.5
        if key == "component":
            gained_component_count += n
        if key == "spatula":
            gained_special_count += n
        pts = cfg["item_points"][key]
        # 'N개 중 M개 선택'·'~ 중 1개 선택'은 고를 수 있는 지급이라
        # 선택 프리미엄 확률식(추정)을 곱한다. 선택지 수를 못 읽으면
        # 설정의 기본 선택지 수를 쓴다.
        premium = 1.0
        if m_choice:
            premium = choice_premium(cfg, key, int(m_choice.group(1)))
        elif re.search(r"중\s*1개(?:를)?\s*선택", clause):
            premium = choice_premium(cfg, key)
        value = _round1(n * pts * stage_base * repeat_factor * premium)
        comp = {"label": f"{word} {n}개",
                "value": value,
                "note": f"아이템 {pts:g}점 x 스테이지 기준값 "
                        f"{stage_base:g} = {value:g}점"}
        if premium != 1.0:
            comp = mark_estimated(comp, "선택 프리미엄 확률식")
            comp["choice_premium"] = round(premium, 3)
            comp["note"] += f" (선택 프리미엄 {premium:.2f}배, 추정)"
        if repeat_factor != 1.0:
            comp = mark_estimated(comp, "반복 지급 지연·완료 확률")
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

    # 유물 선택 (휴대용 대장간): '유물 4개 중 1개를 선택'
    _m_artifact_choice = re.search(r"유물\s*(\d+)개\s*중\s*1개를\s*선택", t)
    if _m_artifact_choice:
        _premium = choice_premium(cfg, "artifact",
                                  int(_m_artifact_choice.group(1)))
        _comp = {"label": "유물 선택 1개",
                 "value": _round1(cfg["item_points"]["artifact"]
                                  * stage_base * _premium),
                 "note": f"유물 평균 가치 x 선택 프리미엄 "
                         f"{_premium:.2f}배 (추정)"}
        _comp = mark_estimated(_comp, "선택 프리미엄 확률식")
        _comp["choice_premium"] = round(_premium, 3)
        comps.append(_comp)
    # 능력치 강화 소모품 반복 지급
    m_cons = re.search(r"(\d+)\s*라운드마다 능력치 강화 소모품\s*(\d+)개", t)
    if m_cons:
        every, n_cons = int(m_cons.group(1)), int(m_cons.group(2))
        count = n_cons * (1 + rounds_left / every)
        comps.append(_est_comp(
            "능력치 강화 소모품", count * 1.2 * spread / 0.55 * 0.7,
            "소모품 개당 가치·지연 할인 (추정)"))
    # 매 스테이지 상징 반복 (유연함)
    if "매 스테이지 시작 시 무작위 상징" in t:
        factor, _fit, _res = emblem_deck_fit_factor(cfg, stage)
        extra = max(0, 5 - stage) * cfg["item_points"]["completed"] \
            * stage_base * factor * 0.7
        comps.append(_est_comp(
            "스테이지마다 상징", extra,
            "상징 덱 적합·지연 할인 (추정)"))
    # 도적의 장갑 최적화 (행운의 장갑)
    if "도적의 장갑이 항상" in t and "최적의 아이템" in t:
        comps.append(_est_comp(
            "도적의 장갑 최적화", stage_base * 1.2,
            "최적 아이템 보장 추가 가치 (추정)"))
    # 최대 체력 비례 회복·피해·보호막: % 수치를 골드로 그대로
    # 읽지 않고 스테이지별 기준 체력(추정)으로 환산해 할인.
    for clause in _clauses(t):
        if clause in handled_clauses:
            continue
        for m in re.finditer(
                r"최대 체력의\s*(\d+(?:\.\d+)?)%[^.]{0,20}"
                r"(회복|고정 피해|마법 피해|보호막|피해)", clause):
            pct = float(m.group(1))
            factor = 0.35
            if "12초 후" in clause:
                factor = 0.5
            if "3초마다" in clause or "4초마다" in clause \
                    or "5초마다" in clause:
                factor = 0.8
            value = pct / 100 * stage_base_hp(cfg, stage) / cfg["stat_points"]["hp_per_point"] \
                * factor
            comps.append(_est_comp(
                f"최대 체력 {pct:g}% {m.group(2)}", value,
                "기준 체력·대상·시점 할인 (추정)"))
        m_heal = re.search(r"잃은 체력의\s*(\d+(?:\.\d+)?)%만큼 회복",
                           clause)
        if m_heal:
            pct = float(m_heal.group(1))
            comps.append(_est_comp(
                f"잃은 체력 {pct:g}% 회복",
                pct / 100 * (stage_base_hp(cfg, stage) / 2) / cfg["stat_points"]["hp_per_point"] * 0.8,
                "잃은 체력 평균·대상 할인 (추정)"))

    # 재즈 특성 배율(이거나 들어봐)은 특성 보너스 기준으로 따로
    # 계산한다. 배율 수치는 _stat_kwargs가 지우므로 중복되지 않는다.
    jazz_comp = _jazz_multiplier_component(t, cfg, stage)
    if jazz_comp:
        comps.append(jazz_comp)

    # 이름 아이템 자체의 스탯 설명(힘의 성배·지크의 전령 오라)은
    # 아이템 가치에 이미 포함돼 있어 또 세지 않는다. 영구 누적·
    # 조건부 추가 스탯은 증강 추가분이라 센다.
    if not skip_stat:
        stat_clause = next((c for c in _clauses(t) if _stat_kwargs(c)), "")
        item_aura = (
            any(name in t for name in _NAMED_ITEMS)
            and ("장착 유닛과" in stat_clause
                 or "같은 열의 아군" in stat_clause)
            and "영구" not in t)
        if not item_aura:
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
    # 첫 숫자를 무조건 골드/경험치로 읽으면 '45% 확률로 1골드'의
    # 45를 골드로 오독한다. 단위가 붙은 숫자만 쓴다.
    m_r = re.search(r"(?:리롤|새로고침)(?:을|를)?\s*(\d+)\s*회", t)
    if m_r:
        return {"kind": "money",
                "kwargs": {"rerolls": float(m_r.group(1))}, "raw": text}
    m_xp = re.search(r"경험치(?:를|을)?\s*(\d+(?:\.\d+)?)", t) or \
        re.search(r"(\d+(?:\.\d+)?)\s*(?:의\s*)?경험치", t)
    if m_xp:
        return {"kind": "money",
                "kwargs": {"xp": float(m_xp.group(1))}, "raw": text}
    m_gold = re.search(r"(\d+(?:\.\d+)?)\s*골드", t)
    if m_gold and "%" not in t[max(0, m_gold.start() - 4):m_gold.start()]:
        return {"kind": "money",
                "kwargs": {"gold": float(m_gold.group(1))}, "raw": text}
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


def _apply_partial_estimate(r, calc):
    """챔피언 지급만 잡히고 본효과가 수치화 안 되는 항목 보정.

    영웅 변환·전리품처럼 본효과를 숫자로 못 바꾸는 증강은
    챔피언 값만으로 0.1~2점이 돼 과소평가된다. 등록 데이터가
    추정(estimate) 등급이고 구성요소가 챔피언 지급뿐이면
    기준값에 메타 티어 계수를 곱한 추정값으로 바꾼다 (추정).
    """
    if not r or r.get("value") is None or not calc:
        return r
    if calc.get("calculable") not in ("estimate", "unquantified",
                                      "partial"):
        return r
    breakdown = r.get("breakdown") or []
    if not breakdown or len(breakdown) > 2:
        return r
    if not all("획득" in b.get("label", "") for b in breakdown):
        return r
    avg = r.get("avg")
    if not avg or r["value"] / avg >= 0.35:
        return r
    factor = {"S": 1.1, "A": 1.05, "B": 0.95, "C": 0.85,
              "D": 0.75}.get(calc.get("meta_tier"), 0.95)
    value = _round1(avg * factor)
    out = _result(r.get("kind") or "composite", value, avg)
    out["estimated"] = True
    out["breakdown"] = breakdown + [_est_comp(
        "본효과 추정 보정", value - r["value"],
        "수치화 안 되는 본효과를 메타 티어 기준으로 추정 (추정)")]
    out["notes"] = list(r.get("notes") or []) + [
        "본효과는 수치화할 수 없어 메타 티어 기준 추정값으로 보정함 (추정)"]
    return out


def _name_at_token_start(line, name):
    """이름이 단어 경계에서 시작하는지 본다.

    OCR 글자를 공백 없이 붙이면 '마법사 신속타격대'에서 '사신'처럼
    단어 경계를 넘는 이름이 생겨 상점 화면이 증강 후보로 오탐된다.
    이름은 줄 맨 앞이나 공백 뒤에서 시작해야 한다.
    """
    if not line or not name:
        return False
    pattern = r"(?:^|\s)" + r"\s*".join(re.escape(ch) for ch in _norm(name))
    return re.search(pattern, line, re.IGNORECASE) is not None


def standalone_augment_names(lines, known):
    """한 줄에 이름만 있는 증강 이름 목록(카드 제목 줄)."""
    found = []
    for line in lines or []:
        best = None
        for n in known:
            if _norm(n) and len(_norm(line)) <= len(_norm(n)) + 2 \
                    and _name_at_token_start(line, n):
                if best is None or len(n) > len(best):
                    best = n
        if best and best not in found:
            found.append(best)
    return found


def title_augment_names(lines, known):
    """카드 제목으로 보이는 증강 이름 목록.

    실제 OCR은 제목과 설명 첫머리를 한 줄로 붙이거나 제목 앞뒤에
    기호를 섞어 읽는 일이 잦다. '한 줄에 이름만' 조건만 쓰면
    증강 선택 화면인데도 후보가 0개가 된다. 줄 맨 앞(기호 제외)에
    이름이 오면 뒤에 설명이 붙어 있어도 제목으로 인정하고,
    한 글자 오인식은 유사도로 보정한다.
    """
    import difflib
    found = []
    for line in lines or []:
        stripped = re.sub(r"^[^0-9A-Za-z가-힣]+", "", line.strip())
        if not stripped:
            continue
        best = None
        for n in known:
            nn = _norm(n)
            if len(nn) >= 2 and _norm(stripped).startswith(nn):
                if best is None or len(n) > len(best):
                    best = n
        if best is None:
            flat = _norm(stripped)
            best_ratio = 0.82
            for n in known:
                nn = _norm(n)
                # 긴 설명 줄까지 유사도로 제목 취급하면 '무작위 상징…'
                # 같은 설명이 새 후보로 갈라진다. 제목+짧은 잡음까지만.
                if len(nn) < 4 or len(flat) < len(nn) - 1 \
                        or len(flat) > len(nn) + 8:
                    continue
                for take in (len(nn) - 1, len(nn), len(nn) + 1):
                    if take <= 0 or take > len(flat):
                        continue
                    ratio = difflib.SequenceMatcher(
                        None, flat[:take], nn).ratio()
                    if ratio > best_ratio:
                        best, best_ratio = n, ratio
        if best and best not in found:
            found.append(best)
    return found


def is_augment_choice_screen(text, lines, known, round_num=None,
                             offer_round=False):
    """증강 선택 화면인지 판정한다.

    상점·전투 화면의 특성 이름·챔피언 이름이 후보로 오탐돼
    엉뚱한 배지가 뜨는 것을 막는다. 카드 제목이 3개 보이거나,
    2개 이상 보이면서 선택 라운드(2-1·3-2·4-2) 표기가 있거나,
    '하나 선택' 머리글과 제목 1개 이상이 함께 보여야 한다.
    """
    names = title_augment_names(lines, known)
    # 카드 제목이 2개 이상 줄 맨 앞에서 읽히면 선택 화면으로 본다.
    # 라운드 표기(2-1 등)는 OCR이 자주 놓쳐서 필수 조건으로 두면
    # 선택 화면인데도 후보가 0개가 된다. 상점 화면의 특성·챔피언
    # 이름은 증강 이름과 달라 제목 2개가 잡히지 않는다.
    if len(names) >= 2:
        return True
    # '하나 선택' 머리글은 한 글자 오인식이 잦아 느슨하게 본다.
    if names and re.search(r"하나.{0,2}선택", _norm(text)):
        return True
    return False


def permanent_growth_value(cfg, stage, per_takedown_pct=1.0,
                           holder_share=0.55, round_num=None):
    """영구 누적 스탯의 성장 가치(추정).

    최종 중첩이 아니라 게임 평균 중첩(절반)으로 센다. 관여 횟수는
    팀 전체 기준이라 착용자 관여 비율을 곱하고, 팀 전체 전투
    점수 단위(스탯 1%=1점)를 골드 환산 단위로 바꾸는 단일 기물
    유효 환산 계수를 곱한다. 계수는 config situational_value에 있다.
    """
    sit = (cfg or {}).get("situational_value", {})
    combats = remaining_player_combats(cfg, stage, round_num)
    team_takedowns = combats * cfg.get("takedowns_per_round", 5.5)
    avg_stacks = team_takedowns * holder_share * 0.5
    conversion = sit.get("single_holder_stat_conversion", 0.4)
    return _round1(avg_stacks * per_takedown_pct * conversion)


def carousel_priority_value(cfg, carousels=3, prob_gain=0.25,
                            value_gap=2.0, reach_prob=0.9):
    """공동 선택 우선권 가치(추정).

    순서는 연패 횟수가 아니라 현재 체력 순위로 정해진다. 먼저
    고르면 원하는 부품을 얻을 확률이 오르는 만큼만 센다.
    """
    return _round1(carousels * reach_prob * prob_gain * value_gap)



def analyze_screen_text(cfg, tier_data, text, stage=2, tier="silver", color_samples=None,
                        require_choice_screen=False, card_texts=None):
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
    # 확정 점수표에만 있는 이름(4단계 집중 등)과 별칭(초대격변)도 찾는다.
    score_names = [e["name"] for e in augment_stage_score_entries()]
    aliases = load_patch_data().get("augment_stage_scores", {}) \
        .get("aliases", {})
    known = list(dict.fromkeys(
        list(tier_data.get("augments", {})) + list(effects) + calc_names
        + score_names + list(aliases)))
    aug_names = find_named(text, {"augments": {n: None for n in known}},
                           "augments")
    # 자동 인식에서는 증강 선택 화면일 때만 후보를 만든다.
    # 상점·전투 화면의 특성·챔피언 이름 오탐으로 배지가 뜨지 않게 한다.
    _offer_round = (stage, round_num) in ((2, 1), (3, 2), (4, 2))
    choice_screen = is_augment_choice_screen(
        text, lines, known, round_num=round_num, offer_round=_offer_round)
    # 카드 영역별로 따로 읽은 글자가 있으면 어느 카드인지(자리)를 안다.
    # 3장이 다 안 읽혀도 읽힌 카드 자리에 배지를 붙일 수 있다.
    slot_names = []
    for card_text in (card_texts or []):
        card_lines = [ln.strip() for ln in (card_text or "").splitlines()
                      if ln.strip()]
        titles = title_augment_names(card_lines, known)
        slot_names.append(titles[0] if titles else None)
    # 제목을 못 읽은 카드는 설명 문구와 등록 효과의 겹침으로
    # 이름을 특정한다. 유일하게 가장 많이 겹치는 후보만 인정해
    # 엉뚱한 이름으로 확정하지 않는다.
    if card_texts and any(n is None for n in slot_names):
        _entries = augment_calculation_entries()
        for _i, _card_text in enumerate(card_texts):
            if _i >= len(slot_names) or slot_names[_i]:
                continue
            _flat = _norm(_card_text)
            if len(_flat) < 8:
                continue
            _scored = []
            for _entry in _entries:
                _name = _entry.get("name_ko")
                _effect = _entry.get("effect_ko") or ""
                if not _name or _name in slot_names or not _effect:
                    continue
                _words = [w for w in re.split(
                    r"[^0-9A-Za-z가-힣]+", _effect) if len(w) >= 2]
                if not _words:
                    continue
                _hits = sum(1 for w in set(_words) if _norm(w) in _flat)
                if _hits >= 3:
                    _scored.append((_hits, _name))
            _scored.sort(reverse=True)
            if _scored and (len(_scored) == 1
                            or _scored[0][0] > _scored[1][0]):
                slot_names[_i] = _scored[0][1]
    if sum(1 for n in slot_names if n) >= 2:
        choice_screen = True
    elif any(slot_names) and re.search(r"하나.{0,2}선택", _norm(text)):
        choice_screen = True
    elif any(slot_names) and sum(
            1 for ct in (card_texts or [])
            if re.search(r"획득|증강|선택", ct or "")) >= 2:
        # 제목 1장만 읽혀도 다른 카드 자리에서 설명 문구(획득 등)가
        # 함께 읽히면 선택 화면으로 본다. 상점·전투 화면의 카드
        # 자리(보드 중앙)에서는 증강 제목이 잡히지 않는다.
        choice_screen = True
    if require_choice_screen and not choice_screen:
        return {"stage": stage, "round": round_num, "tier": tier,
                "candidates": [], "items": [],
                "choice_screen": False, "slot_names": slot_names}

    def name_of(line):
        best = None
        for n in known:
            # 단어 경계를 넘는 부분 문자열은 이름으로 보지 않는다.
            # 예: '마법사 신속타격대' 속 '사신' 오탐 방지.
            if _norm(n) and _name_at_token_start(line, n):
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
        if nm is None:
            _titles = title_augment_names([line], known)
            nm = _titles[0] if _titles else None
        # 이름만 있는 줄이거나, 줄 맨 앞이 카드 제목이면 새 후보 시작.
        # OCR이 제목과 설명을 한 줄로 붙여도 앞 후보에 섞이지 않게 한다.
        _stripped = re.sub(r"^[^0-9A-Za-z가-힣]+", "", line.strip())
        if nm and (len(_norm(line)) <= len(_norm(nm)) + 2
                   or _norm(_stripped).startswith(_norm(nm))
                   or title_augment_names([line], known)):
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
        if not name and candidates:
            # 이름 없는 설명 조각이 이미 잡힌 후보의 등록 효과와
            # 겹치면 같은 카드의 중복이다. 실기기에서 피냐타 설명
            # '거인의 허리띠 3개'가 이름 미확인·프리즘 후보로 따로
            # 잡혀 실제 셋째 카드를 밀어내고 배지를 전부 숨겼다.
            _frag = [w for w in re.split(r"[^0-9A-Za-z가-힣]+", raw)
                     if len(w) >= 2]
            _dup = False
            for _prev in candidates:
                if not _prev.get("name"):
                    continue
                _calc = augment_calculation_of(_prev["name"], stage)
                _effect = (_calc or {}).get("effect_ko") or ""
                if _frag and _effect:
                    _hit = sum(1 for w in _frag if w in _effect)
                    if _hit / len(_frag) >= 0.6:
                        _dup = True
                        break
            if _dup:
                continue
        # 카드 자체 등급: 이름 등록부 최우선 (설명 속 획득 등급과 분리)
        if name:
            cand_tier = augment_rarity(name) or tier
        else:
            # 이름 미확인 후보 등급을 색상 표본(프리즘 오판 가능)만으로
            # 정하지 않고, 이미 잡힌 후보들의 다수 등급을 따른다.
            _known_tiers = [c["tier"] for c in candidates if c.get("name")]
            cand_tier = (max(set(_known_tiers), key=_known_tiers.count)
                         if _known_tiers else tier)
        calc = augment_calculation_of(name, stage) if name else None
        offer = parse_offer(raw, cfg, stage, cand_tier, round_num)
        if not offer and calc and calc.get("effect_ko"):
            # 설명을 못 읽어도 이름만 알면 등록된 효과 문구로 계산한다.
            # 조건부 효과는 parse_components가 충족 확률을 곱한다.
            offer = parse_offer(calc["effect_ko"], cfg, stage, cand_tier,
                                round_num)
        # 등장 라운드별 확정 점수표가 있으면 설명 파싱보다 우선한다.
        override = (_apply_stage_score_override(
            cfg, stage, cand_tier, name, round_num)
            or _apply_provisional_estimate(cfg, stage, cand_tier, name)
            ) if name else None
        if not offer and not override:
            continue
        r = override or _apply_partial_estimate(
            evaluate_offer(cfg, stage, cand_tier, offer), calc)
        candidates.append({
            "name": name,
            "kind": offer["kind"] if offer else r["kind"], "raw": raw,
            "stage_score": r.get("stage_score"),
            "offered_stages": augment_offered_stages(name, cand_tier),
            "tier": cand_tier,
            "value": r["value"], "avg": r["avg"], "diff": r["diff"],
            "confirmed_value": r.get("confirmed_value"),
            "unconfirmed_count": r.get("unconfirmed_count", 0),
            "estimated": r.get("estimated", False),
            "confidence": r.get("confidence"),
            "score_range": r.get("score_range"),
            "provisional": bool(r.get("provisional")),
            "dominance_unconfirmed": False,
            "diff_label": r["diff_label"], "ratio": r["ratio"],
            "value_tier": value_tier(cfg, r["ratio"]),
            "verdict": verdict(r["ratio"]),
            "meta_tier": (meta_tier_of(tier_data, name) if name else None)
                         or (calc.get("meta_tier") if calc else None)
                         or r.get("meta_tier"),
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
        for n in dict.fromkeys(
                list(aug_names) + [s for s in slot_names if s]):
            if _norm(n) in shown:
                continue
            if _norm(n) not in name_lines and n not in slot_names:
                continue
            cand_tier = augment_rarity(n) or tier
            calc = augment_calculation_of(n, stage)
            offer = (parse_offer(calc["effect_ko"], cfg, stage, cand_tier,
                                 round_num)
                     if calc and calc.get("effect_ko") else None)
            override = (_apply_stage_score_override(
                cfg, stage, cand_tier, n, round_num)
                or _apply_provisional_estimate(cfg, stage, cand_tier, n))
            if offer or override:
                r = override or _apply_partial_estimate(
                    evaluate_offer(cfg, stage, cand_tier, offer), calc)
                candidates.append({
                    "name": n,
                    "kind": offer["kind"] if offer else r["kind"],
                    "raw": n,
                    "stage_score": r.get("stage_score"),
                    "offered_stages": augment_offered_stages(n, cand_tier),
                    "tier": cand_tier,
                    "value": r["value"], "avg": r["avg"], "diff": r["diff"],
            "confirmed_value": r.get("confirmed_value"),
            "unconfirmed_count": r.get("unconfirmed_count", 0),
            "estimated": r.get("estimated", False),
            "confidence": r.get("confidence"),
            "score_range": r.get("score_range"),
            "provisional": bool(r.get("provisional")),
            "dominance_unconfirmed": False,
                    "diff_label": r["diff_label"], "ratio": r["ratio"],
                    "value_tier": value_tier(cfg, r["ratio"]),
                    "verdict": verdict(r["ratio"]),
                    "meta_tier": meta_tier_of(tier_data, n)
                                 or (calc.get("meta_tier") if calc else None)
                                 or r.get("meta_tier"),
                    "breakdown": r.get("breakdown", []),
                    "notes": r.get("notes", []),
                    "calculation": ({k: calc.get(k) for k in
                                     ("methods", "conditional", "delay_turns",
                                      "random", "repeat", "calculable",
                                      "formula")} if calc else None),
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

    # 후보 순서를 카드 제목 줄이 읽힌 순서로 맞춘다. OCR 블록
    # 순서가 흔들려 배지 위치가 서로 바뀌는 것을 막는다.
    _order = {n: i for i, n in enumerate(title_augment_names(lines, known))}
    for c in candidates:
        c["slot"] = (slot_names.index(c["name"])
                     if c.get("name") in slot_names else None)
    candidates.sort(key=lambda c: (c["slot"] if c.get("slot") is not None
                                   else _order.get(c.get("name"), 99)))
    scored = [c for c in candidates if c["ratio"] is not None]
    if scored:
        top = max(scored, key=lambda c: c["ratio"])
        # 임시 추정 범위가 다른 후보 점수·범위와 겹치면 우세 미확인이라
        # 추천 표시를 붙이지 않는다(회의실 합의).
        def _range_of(c):
            rng = c.get("score_range")
            return (rng[0], rng[1]) if rng else (c["value"], c["value"])
        top_lo, top_hi = _range_of(top)
        overlap = [c for c in scored if c is not top
                   and _range_of(c)[0] <= top_hi
                   and top_lo <= _range_of(c)[1]
                   and (top.get("score_range") or c.get("score_range"))]
        if overlap:
            top["dominance_unconfirmed"] = True
            for c in overlap:
                c["dominance_unconfirmed"] = True
        else:
            top["recommended"] = True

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
            "candidates": candidates, "items": items,
            "choice_screen": choice_screen, "slot_names": slot_names}
