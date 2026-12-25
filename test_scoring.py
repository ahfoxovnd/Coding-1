"""scoring.py 자동 분석 테스트. 실행: python test_scoring.py"""
import scoring

cfg = scoring.load_config()
td = scoring.load_tier_data()


def _parsed(name, stage, tier):
    """확정 점수표 오버라이드를 빼고 등록 효과 문구 파싱 결과만 낸다."""
    calc = scoring.augment_calculation_of(name, stage)
    offer = scoring.parse_offer(calc["effect_ko"], cfg, stage, tier,
                                1 if stage == 2 else 2)
    return scoring._apply_partial_estimate(
        scoring.evaluate_offer(cfg, stage, tier, offer), calc)

# 가치 티어: 평균 대비 S130/A110/B90/C70
assert scoring.value_tier(cfg, 1.35) == 'S'
assert scoring.value_tier(cfg, 1.15) == 'A'
assert scoring.value_tier(cfg, 0.95) == 'B'
assert scoring.value_tier(cfg, 0.75) == 'C'
assert scoring.value_tier(cfg, 0.5) == 'D'

# 후보 3개: 돈 / 전투 / 아이템 + 이름·메타 티어 + 추천
text = """2-1 실버 증강 선택
새로고침의 날
무료 새로고침 10회 획득
절정
팀 전체 공격력 20% 증가
판도라의 대기석
조합 아이템 3개 획득
쇼진의 창
찬란한 쇼진의 창"""
r = scoring.analyze_screen_text(cfg, td, text)
assert r["stage"] == 2 and r["tier"] == "silver", r
assert len(r["candidates"]) == 3, r["candidates"]
c = r["candidates"]
assert c[0]["value"] == 20 and c[0]["avg"] == 10 and c[0]["value_tier"] == 'S'
# 스테이지·등급 기준 평균 대비 이득/손해 점수
assert c[0]["diff"] == 10 and c[0]["diff_label"] == "+10점 이득", c[0]
# 스탯 점수는 단위 변환으로 키우거나 줄이지 않고 그대로 센다.
# 팀 전체 공격력 20% = 20점, 조합 3개 x 스테이지 기준값 5 = 15점.
assert c[1]["value"] == 20 and c[1]["avg"] == 10
assert c[1]["diff"] == 10 and c[1]["diff_label"] == "+10점 이득", c[1]
# 판도라의 대기석은 2-1 확정 점수표 v18(9점, 풀 우회 보정)이 우선한다.
assert c[2]["kind"] == "composite" and c[2]["value"] == 9.0 and c[2]["avg"] == 10
assert c[2]["diff"] == -1.0 and c[2]["diff_label"] == "-1점 손해", c[2]
# 손해·동일·미확인 표시
assert scoring.diff_label(-3) == "-3점 손해"
assert scoring.diff_label(0) == "0점 (기준과 같음)"
assert scoring.diff_label(None) == "기준 대비 미확인"
# 하단 배지: '점'은 한 번만. '+6.1점점' 중복 금지
assert scoring.badge_diff_label(6.1) == "+6.1점"
assert scoring.badge_diff_label(-3) == "-3점"
assert scoring.badge_text({"value": 36.1, "diff": 6.1, "value_tier": None,
                           "meta_tier": "A", "recommended": False}) == \
    "+6.1점 · 가치 B(추정) · 메타 A"
assert "점점" not in scoring.badge_text(
    {"value": 37.6, "diff": 7.6, "value_tier": "A", "meta_tier": "A",
     "recommended": True})
# 조건부 효과는 원래 가치가 아니라 충족 확률을 곱한 기대값으로 센다
assert scoring.condition_probability(cfg, "45% 확률로 1골드를 획득") == 0.45
assert scoring.condition_probability(cfg, "동전을 던져 앞면이 나오면 6골드") == 0.5
assert scoring.condition_probability(cfg, "체력이 50% 이하이면 공격 속도 20%") == 0.6
assert scoring.has_unconfirmed_condition("체력이 50% 이하이면 공격 속도 20%")
assert scoring.condition_probability(cfg, "대기석에 챔피언이 없다면 3의 경험치") == 0.5
assert scoring.condition_probability(cfg, "치명타 확률 15%를 얻습니다") is None
assert scoring.condition_probability(cfg, "8골드를 획득합니다") is None
# 스테이지가 오르면 같은 돈 증강도 기준이 올라 이득이 줄어든다
assert scoring.score_money(cfg, 2, "silver", gold=20)["diff"] == 10
assert scoring.score_money(cfg, 4, "silver", gold=20)["diff"] == 0
assert scoring.score_money(cfg, 4, "gold", gold=20)["diff_label"] == "-10점 손해"
assert sum(1 for x in c if x["recommended"]) == 1
# 아이템: 긴 이름 우선, 중복 없음
names = [i["name"] for i in r["items"]]
assert names == ["찬란한 쇼진의 창", "쇼진의 창"], names
assert r["items"][0]["points"] == 5 and r["items"][0]["meta_tier"] == "S"
assert r["items"][1]["points"] == 2

# 이름만 찾은 경우: 전체 증강 데이터의 등록 효과로 계산하고 메타 티어 표시
r2 = scoring.analyze_screen_text(cfg, td, "3-2 골드\n계산된 패배\n금빛 운명")
assert r2["stage"] == 3 and r2["tier"] == "gold"
assert {x["name"]: x["meta_tier"] for x in r2["candidates"]} == {
    "계산된 패배": "S", "금빛 운명": "C"}
assert all(x["calculation"] for x in r2["candidates"])

# 아무것도 못 찾은 경우
r3 = scoring.analyze_screen_text(cfg, td, "전투 중")
assert r3["candidates"] == [] and r3["items"] == []

# 메타 티어 목록에 없는 이름은 미확인(None)
assert scoring.meta_tier_of(td, "없는증강") is None

# 조건부·복합 효과: 세 카드 모두 골드 등급, 기준 15점 (2-1)
text4 = """2-1
뻗어가는 뿌리
무작위 상징 1개를 획득합니다. 전투 3회 후 1개 더 획득합니다.
어수선한 마음
즉시 1단계 챔피언 4명을 획득합니다. 플레이어 대상 전투 종료 시 대기석에 챔피언이 가득 찼다면 3의 경험치를 획득합니다.
무작위 상자 II
무작위 프리즘 증강을 얻고 8골드를 잃습니다."""
r4 = scoring.analyze_screen_text(cfg, td, text4, stage=2, tier="prismatic")
assert r4["tier"] == "gold", r4  # 이름 등록부가 설명 속 프리즘·골드보다 우선
c4 = {x["name"]: x for x in r4["candidates"]}
# 상징은 완성 아이템 가치에 덱 적합 계수(추정)를 곱해 점수로 계산한다.
assert c4["뻗어가는 뿌리"]["value"] == 14.1, c4
assert c4["뻗어가는 뿌리"]["estimated"], c4
assert c4["뻗어가는 뿌리"]["value_tier"] == "B", c4
_imm, _delayed = _parsed("뻗어가는 뿌리", 2, "gold")["breakdown"]
assert _imm["value"] == 6.8 and _imm["estimated"], _imm
assert _delayed["delay_turns"] == 3 and _delayed["arrival"] == "2-4", _delayed
assert _delayed["value"] == 5.8, _delayed
assert scoring.emblem_deck_fit_factor(cfg, 2) == (0.68, 0.6, 0.2)
_r = scoring.analyze_screen_text(
    cfg, td, "4-2\n특성 나무\n무작위 상징 1개를 획득합니다.")
assert _r["candidates"][0]["value"] is not None, _r
# 챔피언 4명 + 조건부 경험치(추정)까지 점수로 계산한다.
assert c4["어수선한 마음"]["value"] == 19.8, c4
assert c4["어수선한 마음"]["estimated"], c4
_xp = [b for b in _parsed("어수선한 마음", 2, "gold")["breakdown"]
       if "경험치" in b["label"]][0]
assert _xp["value"] == 15.8 and _xp["per_turn_xp"] == 3, _xp
assert scoring.effective_remaining_turns(cfg, 2, 1) == 20.5
_late = scoring.turn_based_conditional_xp(
    cfg, 2, 5, 3, "대기석에 챔피언이 가득 찼다면 3의 경험치를 획득합니다")
assert _late["value"] is not None and _late["estimated"], _late
# 지연 턴 파싱과 도착 라운드
assert scoring.parse_delay_turns("전투 3회 후 1개 더") == 3
assert scoring.parse_delay_turns("3턴 후 획득") == 3
assert scoring.parse_delay_turns("즉시 획득") == 0
assert scoring.detect_round("2-1 선택") == (2, 1)
# 조건 확률: 승패는 대칭 50%, 그 외는 종류별 확률표(추정)
assert scoring.condition_probability(cfg, "대기석이 가득 찼다면") == 0.6
assert scoring.condition_probability(cfg, "승리하면") == 0.5
assert scoring.condition_probability(cfg, "전투 종료 시") == 1.0
assert scoring.condition_probability(cfg, "즉시 획득합니다") is None
_r = scoring.analyze_screen_text(cfg, td, "2-1\n승리하면 10골드를 획득합니다.")
assert _r["candidates"][0]["value"] == 5, _r
_r = scoring.analyze_screen_text(cfg, td, "2-1\n승리하면 팀 전체 공격력 20% 증가")
assert _r["candidates"][0]["value"] == 10, _r
_r = scoring.analyze_screen_text(cfg, td, "2-1\n팀 전체 공격력 20% 증가")
assert _r["candidates"][0]["value"] == 20, _r
# 지연 골드는 남은 전투 비율로 할인한다.
_r = scoring.analyze_screen_text(cfg, td, "2-1\n전투 3회 후 10골드를 획득합니다.")
assert _r["candidates"][0]["value"] == 8.5, _r
# 첫 상징 자체가 지연 보상이면 즉시분으로 세지 않는다.
_r = scoring.analyze_screen_text(
    cfg, td, "2-1\n전투 3회 후 무작위 상징 1개를 획득합니다.")
assert _r["candidates"][0]["value"] == 5.8, _r
assert len(_r["candidates"][0]["breakdown"]) == 1, _r
# 무작위 프리즘 증강은 프리즘 평균값 25점, 8골드 손실 차감.
assert c4["무작위 상자 II"]["tier"] == "gold" and c4["무작위 상자 II"]["avg"] == 15, c4
assert c4["무작위 상자 II"]["value"] == 17, c4
assert c4["무작위 상자 II"]["meta_tier"] == "S", c4
assert [b["value"] for b in
        _parsed("무작위 상자 II", 2, "gold")["breakdown"]] == [25, -8]

# 판도라의 아이템 II++ (4-2 골드, 기준 30점): 조합 2개 20 + 7골드 +
# 대기석 변환 6.1(추정) = 33.1점.
text5 = """4-2
판도라의 아이템 II++
라운드 시작: 대기석의 아이템이 무작위로 변합니다.
무작위 조합 아이템 2개와 7골드를 획득합니다.
이 몸 등장
우측 하단 모서리에 챔피언십 칸을 획득합니다. 해당 칸에 있는 챔피언은 피해 증폭을 15%, 공격 속도를 15% 얻고 처치 관여 5회마다 1골드를 떨어뜨립니다.
U.R.F
뒤집개 1개를 획득합니다. 뒤집개 및 프라이팬이 공격 속도를 20%, 마나 재생을 3 얻습니다."""
r5 = scoring.analyze_screen_text(cfg, td, text5, stage=4, tier="gold")
assert len(r5["candidates"]) == 3, r5
c5 = {x["name"]: x for x in r5["candidates"]}
_pandora = c5["판도라의 아이템 II++"]
assert _pandora["tier"] == "gold" and _pandora["avg"] == 30, _pandora
assert _pandora["value"] == 33.1 and _pandora["estimated"], _pandora
assert _pandora["value_tier"] == "A" and _pandora["meta_tier"] == "S+", _pandora
_transform = [b for b in
              _parsed("판도라의 아이템 II++", 4, "gold")["breakdown"]
              if "대기석 변환" in b["label"]][0]
assert _transform["value"] == 6.1 and _transform["estimated"], _transform
assert _transform["transform_pool"] == "standard_component", _transform
assert _transform["transform_types"] == 8, _transform
assert _transform["transform_item_count"] == 2, _transform
assert "일반 조합 8종" in _transform["note"]
# 확률식: 일반 8종과 특수 2종(뒤집개/프라이팬 서로만 변환) 분리.
_std = scoring.item_transform_probability(
    cfg, "standard_component", item_count=2, rounds=3, desired_types=1)
assert _std["types"] == 8 and _std["trials"] == 6, _std
assert _std["probability_one"] == 0.125, _std
assert _std["probability_eventual"] == 0.5512, _std
_special = scoring.item_transform_probability(
    cfg, "special_component", item_count=1, rounds=3, desired_types=1)
assert _special["types"] == 2 and _special["probability_one"] == 0.5, _special
assert _special["probability_eventual"] == 0.875, _special
assert scoring.bench_item_transform_factor(
    cfg, 4, item_count=2, round_num=2)[0] is not None

# 이 몸 등장: 스탯 30점 x 한 명 계수 0.75(메인 딜러 딜 70~80% 중간값)
# - 이동 제약 10% + 처치 골드 5.7(분산 할인 추정) = 25.9점.
_body = c5["이 몸 등장"]
assert _body["value"] == 25.9 and _body["estimated"], _body
assert _body["value_tier"] == "C", _body
assert _body["meta_tier"] == "A", _body
_body_stat, _body_gold = _parsed("이 몸 등장", 4, "gold")["breakdown"]
assert _body_stat["combat_points"] == 30, _body_stat
assert _body_stat["scope_factor"] == 0.75, _body_stat
assert _body_stat["value"] == 20.2, _body_stat
assert _body_stat["movement_restriction"], _body_stat
assert _body_stat["movement_penalty"] == 2.3, _body_stat
assert _body_gold["value"] == 5.7, _body_gold
assert _body_gold["takedowns_per_gold"] == 5, _body_gold
assert "남은 9.5라운드" in " ".join(_body_gold.get("short_notes",[])), _body_gold
assert "라운드당 5.5관여" in " ".join(_body_gold.get("short_notes",[])), _body_gold
assert "판" not in " ".join(_body_gold.get("short_notes",[])), _body_gold

# U.R.F 파서 값: 뒤집개 20 + 상징 고점·왕관 4(추정) - 아이템 칸 20(추정,
# 완성 아이템 가치 전부) + 보유자 스탯 44 x 0.75 x 덱 적합
# 0.52(4스테이지, 추정) = 21.2점. 표시는 아이템 비교 재계산 확정
# 점수 30점(완성템 1.5개분, 4-2)이 우선한다.
_urf = c5["U.R.F"]
assert _urf["value"] == 30.0 and _urf["estimated"], _urf
assert _urf["value_tier"] == "B" and _urf["meta_tier"] == "A", _urf
_urf_parsed = _parsed("U.R.F", 4, "gold")
assert _urf_parsed["value"] == 21.2, _urf_parsed
_urf_item = [b for b in _urf_parsed["breakdown"] if b["label"] == "뒤집개 1개"][0]
_urf_upside = [b for b in _urf_parsed["breakdown"] if "상징 고점" in b["label"]][0]
_urf_slot = [b for b in _urf_parsed["breakdown"] if b.get("item_slot_cost")][0]
_urf_stat = [b for b in _urf_parsed["breakdown"] if "보유자 스탯" in b["label"]][0]
assert _urf_item["value"] == 20, _urf_item
assert _urf_upside["value"] == 4 and _urf_upside["estimated"], _urf_upside
assert _urf_slot["value"] == -20 and _urf_slot["estimated"], _urf_slot
assert _urf_stat["combat_points"] == 44, _urf_stat
assert _urf_stat["scope_factor"] == 0.39, _urf_stat
assert _urf_stat["value"] == 17.2, _urf_stat

# 이거나 들어봐: 220%는 피해 증폭 +220%가 아니라 재즈 특성 보너스
# (활성 특성 하나당 체력·피해 증폭 2재즈 1%, 3재즈 1.5%)의 배율이다.
# 2-1: 특성 6개 x 1.25% x 220% = +16.5%, 스탯 26.4점. 추가분은
# 재즈 챔피언만 받으므로 재즈 2명/팀 6명 비율(추정)만 반영해
# 8.8점 + 루시안 2단계·갈리오 3단계 5점 = 13.8점 (골드 기준 15점).
assert scoring._stat_kwargs(
    "체력 및 피해 증폭을 220% 더 얻습니다") == {}
_jazz = scoring.analyze_screen_text(cfg, td, "2-1\n이거나 들어봐",
                                    stage=2, tier="gold")
_jazz = _jazz["candidates"][0]
assert _jazz["value"] == 13.5 and _jazz["avg"] == 15, _jazz
assert _jazz["diff"] == -1.5 and _jazz["estimated"], _jazz
assert [b["value"] for b in
        _parsed("이거나 들어봐", 2, "gold")["breakdown"]] == [5, 9.5]
_jazz3 = scoring.analyze_screen_text(cfg, td, "3-2\n이거나 들어봐",
                                     stage=3, tier="gold")
assert _jazz3["candidates"][0]["value"] == 23.3, _jazz3
assert _jazz3["candidates"][0]["avg"] == 21, _jazz3

# 특성 한정 스탯은 팀 전체가 아니라 예상 해당 인원/팀 인원만 반영한다.
# 밤새도록 락: 락 챔피언만 공격력·주문력 10%(누적 포함 원점수
# 15점)에 2스테이지 예상 3명/팀 6명(추정)을 곱해 7.5점,
# 바루스·올라프·카밀 6점을 더해 13.5점이다.
_rock = scoring.analyze_screen_text(cfg, td, "2-1\n밤새도록 락",
                                    stage=2, tier="gold")["candidates"][0]
assert _rock["value"] == 13.5 and _rock["estimated"], _rock
_rock_stat = [b for b in _parsed("밤새도록 락", 2, "gold")["breakdown"]
              if "스탯" in b["label"]][0]
assert _rock_stat["scope"] == "trait_limited", _rock
# 팀 전체 스탯(영원한 브론즈)은 특성 한정으로 깎지 않는다.
_bronze = scoring.analyze_screen_text(cfg, td, "2-1\n영원한 브론즈",
                                      stage=2, tier="silver")["candidates"][0]
assert _bronze["breakdown"][0]["scope"] == "team", _bronze

# 탐사: 33골드는 골드 손실이 아니라 잃어야 하는 챔피언 가치다.
# 표시는 모루 재계산 확정 점수 7.8점(조합 모루 x1.25 반영)이 우선한다.
# 파서 값은 보상 15골드+5단계 2명+조합 모루(선택 프리미엄 확률식
# 약 1.248배, 추정)+걸작 업그레이드에서 희생 33골드를 빼고 완료
# 확률 85%·12라운드 지연(추정)을 적용한 4.9점 + 즉시 3단계 챔피언
# 3점 = 7.9점이다.
_exp = scoring.analyze_screen_text(cfg, td, "2-1\n탐사",
                                   stage=2, tier="silver")
_exp = _exp["candidates"][0]
assert _exp["value"] == 6.8 and _exp["avg"] == 10, _exp
assert _exp["diff"] == -3.2 and _exp["estimated"], _exp
_exp_parsed = _parsed("탐사", 2, "silver")
assert [b["value"] for b in _exp_parsed["breakdown"]] == [3, 4.9]
assert all("33골드 손실" not in b["label"]
           for b in _exp_parsed["breakdown"])

# 극단값 감사(2026-12-20): 숫자 오독 회귀 테스트
def _audit_value(name, stage, tier):
    _r = scoring.analyze_screen_text(
        cfg, td, f"{stage}-{'1' if stage == 2 else '2'}\n{name}",
        stage=stage, tier=tier)
    return _r["candidates"][0]
# 투자++: 50골드 임계값·초과 10골드를 획득으로 읽지 않는다.
assert _audit_value("투자++", 2, "prismatic")["value"] == 57.8
# 훈련 봇 변환: 체력 1150을 스탯으로 세지 않는다.
assert _audit_value("훈련 봇 변환", 2, "silver")["value"] == 11.0
# 황금 드래곤: 유물 가치 - 팀 슬롯 손실 + 골드 생성.
assert _audit_value("황금 드래곤", 2, "gold")["value"] == 9.0
# 출세가도·투자자 관리+: 배율·반복 보상을 센다.
assert _audit_value("출세가도", 2, "prismatic")["value"] == 24.4
assert _audit_value("투자자 관리+", 2, "gold")["value"] == 15.0
# 행운의 기운+: 동전 추가 골드만 50% 할인한다.
assert _audit_value("행운의 기운+", 2, "silver")["value"] == 21.0
# 다 쓸 데가 있다니까·프리즘 티켓: %를 골드로 읽지 않는다.
assert _audit_value("다 쓸 데가 있다니까", 2, "silver")["value"] == 10.1
# 프리즘 티켓은 재계산 확정 점수 29점(2-1)이 파서 값 25.6점보다 우선.
assert _audit_value("프리즘 티켓", 2, "prismatic")["value"] == 31.0
assert _parsed("프리즘 티켓", 2, "prismatic")["value"] == 25.6
# 대출: 다음 증강 등급 하락 차감. 증강된 힘 4-2는 0점이 맞다.
assert _audit_value("대출 선지급+", 2, "gold")["value"] == 26.0
assert _audit_value("증강된 힘", 4, "silver")["value"] == 0
# 배율 표기 환산
assert abs(scoring._stat_kwargs(
    "공격 속도를 1.15 얻습니다")["attack_speed"] - 15) < 0.01
assert abs(scoring._stat_kwargs(
    "최대 체력을 1.17 얻습니다", 1500)["hp"] - 255) < 0.01
assert abs(scoring._stat_kwargs(
    "내구력을 0.97 얻습니다")["durability"] - 3) < 0.01

print("모든 테스트 통과")

# 등급 구분: 이름 등록부·색상
assert scoring.augment_rarity("무작위 상자 II") == "gold"
assert scoring.augment_rarity("무작위 상자") == "silver"
assert scoring.augment_rarity("프리즘 티켓") == "prismatic"
assert scoring.augment_rarity("가지 뻗기") == "silver"
assert scoring.augment_rarity("이 몸 등장") == "gold"
assert scoring.augment_rarity("U.R.F") == "gold"
assert scoring.classify_rgb(180, 180, 185) == "silver"
assert scoring.classify_rgb(222, 173, 52) == "gold"
assert scoring.classify_rgb(150, 80, 220) == "prismatic"
assert scoring.tier_from_color_samples([(220,170,50),(200,160,60),(180,180,180)]) == "gold"
# 실버/프리즘 기준값
assert scoring.averages(cfg, 2, "silver")["money_gold"] == 10
assert scoring.averages(cfg, 2, "gold")["money_gold"] == 15
assert scoring.averages(cfg, 2, "prismatic")["money_gold"] == 25

# 전체 증강 계산 방식 데이터(patch_data augment_calculations)
_entries = scoring.augment_calculation_entries()
assert len(_entries) == 365, len(_entries)
from collections import Counter as _Counter
assert _Counter(e["rarity"] for e in _entries) == {
    "prismatic": 122, "gold": 144, "silver": 99}
for _e in _entries:
    assert _e["methods"] and _e["formula"], _e
    if _e["conditional"]["types"] != ["none"]:
        assert _e["conditional"]["probability"] is not None, _e
assert scoring.augment_calculation_of("무작위 상자", stage=4)["variant_stage"] == 4
assert scoring.augment_calculation_of("무작위 상자 II", stage=3)["variant_stage"] == 3
# 이름만 읽혀도 등록 효과로 계산한다
_name_only = scoring.analyze_screen_text(cfg, td, "4-2\n이 몸 등장",
                                         stage=4, tier="gold")
assert _name_only["candidates"][0]["name"] == "이 몸 등장", _name_only
assert _name_only["candidates"][0]["value"] is not None, _name_only
assert _name_only["candidates"][0]["calculation"]["methods"], _name_only
print("전체 증강 데이터 테스트 통과")

# 등장 라운드별 확정 점수표(2026-12-20, patch_data data_version 16)
assert scoring.load_patch_data()["data_version"] == 21
_stage_scores = scoring.augment_stage_score_entries()
assert len(_stage_scores) == 500, len(_stage_scores)
assert sum(1 for e in _stage_scores if e.get("recalculated")) == 60
assert scoring.augment_offered_stages("하나, 둘, 다섯!", "silver") == ["4-2"]
assert scoring.augment_offered_stages("권투 교습", "silver") == ["3-2", "4-2"]
# 권투 교습 재계산(기본 아이템 비교 기준): 챔피언 체력 허리띠
# 기준 3-2 11.2점(C), 4-2 20점(B). 등장하지 않는 2-1은 확정
# 점수표가 적용되지 않고 기존 파싱으로 폴백한다.
_box3 = scoring.analyze_screen_text(cfg, td, "3-2\n권투 교습",
                                    stage=3, tier="silver")["candidates"][0]
assert _box3["value"] == 11.2 and _box3["value_tier"] == "C", _box3
assert _box3["diff"] == -2.8 and _box3["estimated"], _box3
_box4 = scoring.analyze_screen_text(cfg, td, "4-2\n권투 교습",
                                    stage=4, tier="silver")["candidates"][0]
assert _box4["value"] == 20.0 and _box4["value_tier"] == "B", _box4
assert _box4["diff"] == 0.0, _box4
# 수호자의 호의는 이견 보류 4행이라 v17 값 14.7점 유지(기존 +1 상황 보정 포함).
_guard = scoring.analyze_screen_text(
    cfg, td, "2-1\n수호자의 호의", stage=2,
    tier="gold")["candidates"][0]
assert _guard["value"] == 14.7 and _guard["diff"] == -0.3, _guard
assert _guard["value_tier"] == "B" and _guard["estimated"], _guard
_box2 = scoring.analyze_screen_text(cfg, td, "2-1\n권투 교습",
                                    stage=2, tier="silver")["candidates"][0]
assert _box2["stage_score"] is None, _box2
# 별칭 초대격변은 판도라의 상자(3-2 프리즘 34.9점 v18)로 계산한다.
_alias = scoring.analyze_screen_text(cfg, td, "3-2\n초대격변",
                                     stage=3, tier="prismatic")
assert _alias["candidates"][0]["value"] == 34.9, _alias
# 확정 점수표에만 있던 이름도 이름만으로 계산한다.
_new = scoring.analyze_screen_text(cfg, td, "3-2 골드\n4단계 집중",
                                   stage=3, tier="gold")
assert _new["candidates"][0]["value"] == 20.0, _new
# 버섯 한 다발은 실버·골드 중복 표기라 머리글 등급으로 행을 고른다.
_mush_gold = scoring.analyze_screen_text(
    cfg, td, "2-1 골드\n버섯 한 다발", stage=2,
    tier="gold")["candidates"][0]
assert _mush_gold["tier"] == "gold" and _mush_gold["diff"] == -0.5, _mush_gold
assert _mush_gold["value"] == 14.5, _mush_gold
_mush_silver = scoring.analyze_screen_text(
    cfg, td, "2-1 실버\n버섯 한 다발", stage=2,
    tier="silver")["candidates"][0]
assert _mush_silver["tier"] == "silver" and _mush_silver["diff"] == 4.5, \
    _mush_silver
assert _mush_silver["value"] == 14.5, _mush_silver
print("확정 점수표 테스트 통과")

# 선택 프리미엄 확률식(회의실 합의): 고정 배수가 아니라 원하는 종류
# 수·선택지 수·잔존가치로 계산한다. 조합 모루(8종 중 원하는 3종,
# 4개 선택, 잔존가치 0.65)는 약 1.248배로 표 x1.25와 맞는다(추정).
assert abs(scoring.choice_premium(cfg, "component") - 1.248) < 0.001
assert abs(scoring.choice_premium(cfg, "component", 3) - 1.2) < 0.001
assert abs(scoring.choice_premium(cfg, "completed") - 1.198) < 0.001
assert abs(scoring.choice_premium(cfg, "artifact") - 1.249) < 0.001
assert abs(scoring.choice_premium(cfg, "radiant") - 1.097) < 0.001
assert scoring.choice_premium(cfg, "없는종류") == 1.0
# 잔존가치는 patch_data config 설정값으로 노출된다.
assert cfg["choice_premium"]["component"]["residual_value"] == 0.65
# 폴백 파싱에도 프리미엄이 적용돼 표 값에 가깝게 나온다(추정).
assert _parsed("복제", 2, "gold")["value"] == 16.2
assert _parsed("휴대용 대장간", 2, "gold")["value"] == 18.7
assert _parsed("찬란한 유물", 2, "prismatic")["value"] == 28.7
assert _parsed("유용한 금속", 2, "silver")["value"] == 9.2
print("선택 프리미엄 확률식 테스트 통과")

# 수치화 불가 4개: 점수를 비우지 않고 임시 추정+넓은 범위+신뢰도 낮음.
for _name, _stage, _tier, _value in (
        ("치트 코드 III", 2, "prismatic", 19.0),
        ("혼돈의 부름", 4, "prismatic", 57.0),
        ("치트 코드", 2, "silver", 9.0),
        ("약간 신비한 주사위", 2, "silver", 11.0)):
    _c = scoring.analyze_screen_text(
        cfg, td, f"{_stage}-{'1' if _stage == 2 else '2'}\n{_name}",
        stage=_stage, tier=_tier)["candidates"][0]
    assert _c["value"] == _value and _c["estimated"], _c
    assert _c["confidence"] == "low" and _c["provisional"], _c
    assert _c["score_range"] == [round(_value * 0.6, 1),
                                 round(_value * 1.4, 1)], _c
# 등장 라운드 미확인 항목도 임시 추정 점수·범위·신뢰도 낮음으로 낸다.
_prov = scoring.load_patch_data()["augment_provisional_estimates"]
assert len(_prov["entries"]) == 10
_part = scoring.analyze_screen_text(
    cfg, td, "2-1\n입맛대로 고르는 부품", stage=2,
    tier="silver")["candidates"][0]
assert _part["value"] == 11.0 and _part["estimated"], _part
assert _part["confidence"] == "low" and _part["provisional"], _part
assert _part["score_range"] == [6.6, 15.4], _part
# 범위와 겹치면 우세 미확인이라 추천 표시를 붙이지 않는다.
_overlap = scoring.analyze_screen_text(
    cfg, td, "2-1\n치트 코드\n은수저", stage=2, tier="silver")
assert not any(c["recommended"] for c in _overlap["candidates"]), _overlap
assert all(c["dominance_unconfirmed"]
           for c in _overlap["candidates"]), _overlap
print("임시 추정·신뢰도 테스트 통과")

# 상황 가치 v17 + 증강 선택 화면 게이트 (2026-12-20)
_friend = scoring.analyze_screen_text(cfg, td, "2-1\n친구 만들기", stage=2, tier="prismatic")["candidates"][0]
assert _friend["value"] == 21.0 and _friend["diff"] == -4.0, _friend
_lethal = scoring.analyze_screen_text(cfg, td, "2-1\n치명적인 칼날", stage=2, tier="prismatic")["candidates"][0]
assert _lethal["value"] == 22.4 and _lethal["diff"] == -2.6, _lethal
assert scoring.permanent_growth_value(cfg, 2) == 12.4
# 상점 화면 오탐 방지: 특성·챔피언 이름만으로는 후보를 만들지 않는다.
_shop = "K/DA\n경호대\n신동\n앙코르\n전쟁기계\n3레벨\n경험치 구매 4\n새로고침 2\n하이퍼팝\n비전 마법사\n신속타격대\n직스 1\n비치 팝\n조이 1\nIonic Spark\n럭스 2"
_shop_r = scoring.analyze_screen_text(cfg, td, _shop, stage=2, tier="silver", require_choice_screen=True)
assert _shop_r["candidates"] == [] and not _shop_r["choice_screen"], _shop_r
# 단어 경계를 넘는 이름 오탐 방지 ('마법사 신속' 속 '사신')
assert not scoring._name_at_token_start("비전 마법사 신속타격대", "사신")
_choice = "2-1\n친구 만들기\n치명적인 칼날\n계산된 패배"
_choice_r = scoring.analyze_screen_text(cfg, td, _choice, stage=2, tier="prismatic", require_choice_screen=True)
assert _choice_r["choice_screen"] and len(_choice_r["candidates"]) == 3, _choice_r
print("상황 가치·선택 화면 게이트 테스트 통과")

# OCR이 제목+설명을 한 줄로 붙여도 선택 화면으로 판독 (2026-12-20 사진)
_photo = ("2-1\n하나 선택\n"
          "끈질긴 연구 플레이어 전투가 끝나고 승리 시 2의 경험치\n"
          "재빠른 더블 킬 구인수의 격노검을 획득합니다\n"
          "투자 전략 이자로 획득한 골드당 아군 챔피언이")
_photo_r = scoring.analyze_screen_text(
    cfg, td, _photo, stage=2, tier="prismatic", require_choice_screen=True)
assert _photo_r["choice_screen"], _photo_r
assert [c["name"] for c in _photo_r["candidates"]] == [
    "끈질긴 연구", "재빠른 더블 킬", "투자 전략"], _photo_r
print("제목+설명 한 줄 OCR 판독 테스트 통과")


# 초반 약함·후반 강함 v19 (2026-12-21 사용자 승인: 이견 없는 4행만 반영)
for _name, _stage, _tier, _value, _diff in (
        ("재빠른 더블 킬", 2, "gold", 19.9, 4.9),
        ("서사적 새로고침", 3, "gold", 24.0, 3.0),
        ("허리띠 제작자 II", 4, "gold", 37.0, 7.0),
        ("빛비늘 정수", 2, "prismatic", 26.3, 1.3)):
    _c = scoring.analyze_screen_text(
        cfg, td, f"{_stage}-{'1' if _stage == 2 else '2'}\n{_name}",
        stage=_stage, tier=_tier)["candidates"][0]
    assert _c["value"] == _value and _c["diff"] == _diff, _c
    assert _c["estimated"], _c
# 이견 보류 4행은 v17 값 유지(텔레그램 재토의 중, v19)
for _name, _stage, _tier, _value, _diff in (
        ("신중한 제작", 2, "silver", 13.3, 3.3),
        ("부스터 박스", 2, "prismatic", 21.8, -3.2),
        ("예상된 예상 밖의 결과", 2, "prismatic", 29.0, 4.0),
        ("수호자의 호의", 2, "gold", 14.7, -0.3)):
    _c = scoring.analyze_screen_text(
        cfg, td, f"{_stage}-{'1' if _stage == 2 else '2'}\n{_name}",
        stage=_stage, tier=_tier)["candidates"][0]
    assert _c["value"] == _value and _c["diff"] == _diff, _c
    assert _c["estimated"], _c
# 폴백: 탈락 조건은 수령 확률×활용률, 레벨 조건은 도달 확률×한계 가치
assert scoring.elimination_gold_value(cfg, 2, 40)[0] == 40 * 0.62 * 0.40
assert scoring.level_reach_factor(cfg, 8) == (0.75 * 0.80, 0.75, 0.80)
_parsed_double = _parsed("재빠른 더블 킬", 2, "gold")
assert _parsed_double["value"] == 19.9, _parsed_double
_parsed_epic = _parsed("서사적 새로고침", 3, "gold")
assert _parsed_epic["value"] == 24.0, _parsed_epic
print("초반 약함·후반 강함 v19 테스트 통과")

# 인식 실패 수정 (2026-12-21): 라운드 표기를 못 읽어도 제목 2개면 선택 화면,
# 카드 자리(slot)를 알면 2장만 읽혀도 그 자리에 배지를 붙인다.
_two = scoring.analyze_screen_text(
    cfg, td, "끈질긴 연구\n투자 전략", stage=2, tier="gold",
    require_choice_screen=True)
assert _two["choice_screen"] and len(_two["candidates"]) == 2, _two
_slot = scoring.analyze_screen_text(
    cfg, td, "하나 선택\n재빠른 더블 킬\n투자 전략", stage=2, tier="gold",
    require_choice_screen=True,
    card_texts=["", "재빠른 더블 킬", "투자 전략"])
assert _slot["choice_screen"], _slot
assert [(c["name"], c["slot"]) for c in _slot["candidates"]] == [
    ("재빠른 더블 킬", 1), ("투자 전략", 2)], _slot
_shop2 = scoring.analyze_screen_text(
    cfg, td, _shop, stage=2, tier="silver", require_choice_screen=True,
    card_texts=["경호대", "신동", "전쟁기계"])
assert _shop2["candidates"] == [] and not _shop2["choice_screen"], _shop2
print("인식 게이트·카드 자리 테스트 통과")

# 인식 실패 재수정 (2026-12-21): 제목 1장 + 다른 카드 설명 문구면 선택 화면.
# 상점 화면(제목 없음)은 여전히 후보 0개여야 한다.
_one = scoring.analyze_screen_text(
    cfg, td, "재빠른 더블 킬\n구인수의 격노검을 획득합니다",
    stage=2, tier="gold", require_choice_screen=True,
    card_texts=["플레이어 전투가 끝나고 승리 시 경험치를 획득합니다",
                "재빠른 더블 킬\n구인수의 격노검을 획득합니다",
                "즉시 3골드를 획득합니다"])
assert _one["choice_screen"] and _one["slot_names"][1] == "재빠른 더블 킬", _one
assert any(c["name"] == "재빠른 더블 킬" for c in _one["candidates"]), _one
_shop3 = scoring.analyze_screen_text(
    cfg, td, _shop, stage=2, tier="silver", require_choice_screen=True,
    card_texts=["경호대 획득", "신동", "전쟁기계 획득"])
assert _shop3["candidates"] == [] and not _shop3["choice_screen"], _shop3

# 실행 처음 패처: 내장 빌드가 기준이고, 깨진 zip은 거부하며,
# 교체 실패 시 옛 파일로 롤백한다.
import hashlib as _hashlib
import json as _json
import os as _os
import shutil as _shutil
import tempfile as _tempfile
import updater as _updater

_old_build = _updater.BUILD_VERSION
try:
    with _tempfile.TemporaryDirectory() as _td:
        # version.txt가 최신으로 속아 있어도 내장 빌드를 믿는다.
        with open(_os.path.join(_td, "version.txt"), "w",
                  encoding="utf-8") as _f:
            _f.write("build-999\n")
        _updater.BUILD_VERSION = "build-40"
        assert _updater.current_version(_td) == "build-40"

        # 자식 exe 환경에서 PyInstaller _MEI 흔적이 빠져야 부모
        # 임시 폴더 삭제가 막히지 않는다(실기기 교체 실패 원인).
        _os.environ["_PYI_APPLICATION_HOME_DIR"] = "C:\\Temp\\_MEI1"
        _os.environ["_MEIPASS2"] = "C:\\Temp\\_MEI1"
        try:
            _env = _updater.clean_child_env()
            assert "_PYI_APPLICATION_HOME_DIR" not in _env
            assert "_MEIPASS2" not in _env
            assert _env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"
        finally:
            _os.environ.pop("_PYI_APPLICATION_HOME_DIR", None)
            _os.environ.pop("_MEIPASS2", None)

        # 깨진 zip(digest 불일치)은 교체 전에 거부한다.
        _zip = _os.path.join(_td, "update.zip")
        with open(_zip, "wb") as _f:
            _f.write(b"broken")
        try:
            _updater.verify_sha256(_zip, "sha256:" + "0" * 64)
            raise AssertionError("깨진 zip이 거부되지 않음")
        except ValueError:
            pass

        def _make_pkg(folder, exe_text, data_text, tess_hash):
            _os.makedirs(_os.path.join(folder, "tesseract"),
                         exist_ok=True)
            with open(_os.path.join(folder, _updater.EXE_NAME), "w",
                      encoding="utf-8") as _f:
                _f.write(exe_text)
            with open(_os.path.join(folder, "patch_data.json"), "w",
                      encoding="utf-8") as _f:
                _f.write(data_text)
            with open(_os.path.join(
                    folder, "tesseract", "tesseract.exe"), "w",
                    encoding="utf-8") as _f:
                _f.write("tess")
            manifest = {
                "build": "build-44",
                "exe_sha256": _hashlib.sha256(
                    exe_text.encode()).hexdigest(),
                "patch_data_sha256": _hashlib.sha256(
                    data_text.encode()).hexdigest(),
                "tesseract_sha256": tess_hash,
            }
            with open(_os.path.join(folder, "manifest.json"), "w",
                      encoding="utf-8") as _f:
                _json.dump(manifest, _f)
            with open(_os.path.join(folder, "version.txt"), "w",
                      encoding="utf-8") as _f:
                _f.write("build-44\n")

        _target = _os.path.join(_td, "target")
        _extract = _os.path.join(_td, "extract")
        _make_pkg(_target, "old-exe", "old-data", "same-tess")
        # 대상 manifest 빌드는 옛것으로 둔다.
        with open(_os.path.join(_target, "manifest.json"),
                  encoding="utf-8") as _f:
            _m = _json.load(_f)
        _m["build"] = "build-40"
        with open(_os.path.join(_target, "manifest.json"), "w",
                  encoding="utf-8") as _f:
            _json.dump(_m, _f)
        with open(_os.path.join(_target, "version.txt"), "w",
                  encoding="utf-8") as _f:
            _f.write("build-999\n")
        _make_pkg(_extract, "new-exe", "new-data", "same-tess")
        _updater.apply_update_files(_target, _extract, "build-44")
        assert open(_os.path.join(
            _target, _updater.EXE_NAME), encoding="utf-8").read() == "new-exe"
        assert open(_os.path.join(
            _target, "version.txt"), encoding="utf-8").read().strip() == "build-44"

        # 교체 중 실패하면 옛 exe·데이터·버전이 그대로 돌아온다.
        _target2 = _os.path.join(_td, "target2")
        _make_pkg(_target2, "old-exe", "old-data", "same-tess")
        with open(_os.path.join(_target2, "version.txt"), "w",
                  encoding="utf-8") as _f:
            _f.write("build-40\n")
        _real_copy2 = _shutil.copy2
        def _failing_copy2(src, dst, *a, **kw):
            if str(src).endswith("patch_data.json") and "extract" in str(src):
                raise OSError("simulated copy failure")
            return _real_copy2(src, dst, *a, **kw)
        _updater.shutil.copy2 = _failing_copy2
        try:
            try:
                _updater.apply_update_files(_target2, _extract, "build-44")
                raise AssertionError("교체 실패가 전파되지 않음")
            except OSError:
                pass
        finally:
            _updater.shutil.copy2 = _real_copy2
        assert open(_os.path.join(
            _target2, _updater.EXE_NAME), encoding="utf-8").read() == "old-exe"
        assert open(_os.path.join(
            _target2, "patch_data.json"), encoding="utf-8").read() == "old-data"
        assert open(_os.path.join(
            _target2, "version.txt"), encoding="utf-8").read().strip() == "build-40"

        # API 확인이 실패해도 대체 경로로 최신이면 실패 표시 없음.
        # 화면 문구에 '<urlopen' 원문이 새지 않는다.
        import urllib.error as _urlerr
        _real_get_json = _updater._get_json
        _real_redirect = _updater._latest_tag_via_redirect
        _real_log = _updater.log
        _updater.log = lambda *a, **kw: None
        try:
            def _boom(url, timeout, attempts=3):
                raise _urlerr.URLError("timed out")
            _updater._get_json = _boom
            _updater._latest_tag_via_redirect = lambda timeout=8: "build-40"
            assert _updater.check_release() is None
            assert _updater.LAST_ERROR is None
            _updater._latest_tag_via_redirect = lambda timeout=8: None
            assert _updater.check_release() is None
            assert "시간 초과" in _updater.LAST_ERROR
            assert "urlopen" not in _updater.LAST_ERROR
        finally:
            _updater._get_json = _real_get_json
            _updater._latest_tag_via_redirect = _real_redirect
            _updater.log = _real_log
        # 도우미 시작 신호가 없으면 부모가 종료하지 않고 옛 버전으로
        # 실행해야 한다(다운로드·도우미 시작만 반복되는 루프 방지).
        _extract3 = _os.path.join(_td, "extract3")
        _os.makedirs(_extract3, exist_ok=True)
        with open(_os.path.join(_extract3, _updater.EXE_NAME), "w",
                  encoding="utf-8") as _f:
            _f.write("helper")
        _real_popen = _updater.subprocess.Popen
        _real_frozen = getattr(_updater.sys, "frozen", False)
        _real_app_dir = _updater.app_dir
        _real_log2 = _updater.log
        _real_start_timeout = _updater.HELPER_START_TIMEOUT
        _updater.log = lambda *a, **kw: None
        _updater.app_dir = lambda: _target
        _updater.sys.frozen = True
        _updater.HELPER_START_TIMEOUT = 1

        class _DeadProc:
            pid = 424242
            def poll(self):
                return 1

        class _AliveProc:
            pid = 424243
            def poll(self):
                return None

        try:
            _updater.subprocess.Popen = lambda *a, **kw: _DeadProc()
            assert _updater.launch_helper(_extract3, "build-44") is False
            assert _updater.read_status(
                _target, "cancel.json")["tag"] == "build-44"

            def _starting_popen(args, **kw):
                _token = args[args.index("--update-token") + 1]
                _updater.write_status(
                    _target, "helper-started.json",
                    {"token": _token, "tag": "build-44"})
                return _AliveProc()
            _updater.subprocess.Popen = _starting_popen
            assert _updater.launch_helper(_extract3, "build-44") is True
        finally:
            _updater.subprocess.Popen = _real_popen
            _updater.sys.frozen = _real_frozen
            _updater.app_dir = _real_app_dir
            _updater.log = _real_log2
            _updater.HELPER_START_TIMEOUT = _real_start_timeout

        # 재실행 준비 신호: 신호가 오면 성공, 프로세스가 죽으면 실패.
        _real_launch_target = _updater._launch_target
        _updater.log = lambda *a, **kw: None
        try:
            def _ready_launch(target_dir, flag, tag):
                _updater.write_status(target_dir, "ready.json",
                                      {"build": tag})
                return _AliveProc()
            _updater._launch_target = _ready_launch
            assert _updater._launch_and_wait_ready(
                _target, "--patched", "build-44",
                expect_build="build-44", timeout=2) is True
            _updater._launch_target = lambda *a: _DeadProc()
            assert _updater._launch_and_wait_ready(
                _target, "--patched", "build-44",
                expect_build="build-44", timeout=2) is False
        finally:
            _updater._launch_target = _real_launch_target
            _updater.log = _real_log2

        # 교체는 됐지만 새 버전이 안 뜨면 옛 버전으로 롤백·재실행.
        _target3 = _os.path.join(_td, "target3")
        _make_pkg(_target3, "old-exe", "old-data", "same-tess")
        with open(_os.path.join(_target3, "version.txt"), "w",
                  encoding="utf-8") as _f:
            _f.write("build-40\n")
        _real_ensure = _updater._ensure_parent_gone
        _real_wait_ready = _updater._launch_and_wait_ready
        _updater._ensure_parent_gone = lambda *a: None
        _updater.log = lambda *a, **kw: None
        _ready_calls = []
        def _fake_wait_ready(target_dir, flag, tag, expect_build=None,
                             timeout=60, progress=None):
            _ready_calls.append(flag)
            return flag == "--update-failed"
        _updater._launch_and_wait_ready = _fake_wait_ready
        try:
            _rc = _updater.apply_update_cli(
                ["--target-dir", _target3, "--extract-dir", _extract,
                 "--tag", "build-44", "--parent-pid", "0",
                 "--update-token", "tok-test"])
            assert _rc == 1
            assert _ready_calls == ["--patched", "--update-failed"]
            assert open(_os.path.join(
                _target3, _updater.EXE_NAME),
                encoding="utf-8").read() == "old-exe"
            assert open(_os.path.join(
                _target3, "version.txt"),
                encoding="utf-8").read().strip() == "build-40"
        finally:
            _updater._ensure_parent_gone = _real_ensure
            _updater._launch_and_wait_ready = _real_wait_ready
            _updater.log = _real_log2

        # 진행률은 전체 과정 기준: 교체·재실행 확인 전에는 100%가
        # 아니고, 준비 신호가 온 뒤에만 100%가 된다.
        _target4 = _os.path.join(_td, "target4")
        _make_pkg(_target4, "old-exe", "old-data", "same-tess")
        with open(_os.path.join(_target4, "version.txt"), "w",
                  encoding="utf-8") as _f:
            _f.write("build-40\n")
        _progress_seen = []
        _updater._ensure_parent_gone = lambda *a: None
        _updater.log = lambda *a, **kw: None
        _updater._launch_target = _ready_launch
        try:
            _rc = _updater.apply_update_cli(
                ["--target-dir", _target4, "--extract-dir", _extract,
                 "--tag", "build-44", "--parent-pid", "0",
                 "--update-token", "tok-progress"],
                progress=lambda p, t: _progress_seen.append(p))
            assert _rc == 0
            assert _progress_seen[0] == 70
            assert _progress_seen[-1] == 100
            assert all(p < 100 for p in _progress_seen[:-1]), _progress_seen
            assert _progress_seen == sorted(_progress_seen), _progress_seen
        finally:
            _updater._ensure_parent_gone = _real_ensure
            _updater._launch_target = _real_launch_target
            _updater.log = _real_log2
        _main_src2 = open("main.py", encoding="utf-8").read()
        assert "p * 60 // 100" in _main_src2
        assert "교체 도우미 시작 확인 중… 68%" in _main_src2

finally:
    _updater.BUILD_VERSION = _old_build
print("실행 처음 패처·해시 검증·롤백 테스트 통과")

# 환산 누락 전수 확인(2026-12-21): 최대 체력 배율·치명타·고정 마나
assert abs(scoring._stat_kwargs(
    "아군의 크기가 커져 체력을 225, 최대 체력을 1.1 얻습니다.")["hp"]
    - 397.5) < 0.01
assert "hp" not in scoring._stat_kwargs(
    "체력이 50% 아래로 떨어지면 방어력을 40 얻습니다.")
assert _audit_value("거대하고 강력한", 3, "prismatic")["value"] == 26.5
assert _audit_value("거대하고 강력한", 4, "prismatic")["value"] == 28.5
assert _parsed("거대하고 강력한", 3, "prismatic")["value"] == 26.5
assert _parsed("거대하고 강력한", 4, "prismatic")["value"] == 28.5
assert scoring.stage_base_hp(cfg, 2) == 1100
assert scoring.stage_base_hp(cfg, 3) == 1500
assert scoring.stage_base_hp(cfg, 4) == 1800
assert _audit_value("치명타 룬+", 2, "silver")["value"] == 14.5
assert _audit_value("치명타 룬+", 2, "silver")["estimated"]
assert _parsed("치명타 룬+", 2, "silver")["value"] == 14.5
assert _audit_value("엄청나게 이로운 효과!", 3, "gold")["value"] == 13.3
assert _audit_value("엄청나게 이로운 효과!", 3, "gold")["estimated"]
assert _parsed("엄청나게 이로운 효과!", 3, "gold")["estimated"]
print("환산 누락 전수 확인 테스트 통과")

assert _parsed("엄청나게 이로운 효과!", 3, "gold")["value"] == 13.3
assert _audit_value("전사 출격 II", 3, "gold")["value"] == 14.9
assert _parsed("전사 출격 II", 3, "gold")["value"] == 14.9
assert _audit_value("보석 연꽃", 3, "gold")["value"] == 13.4
assert _parsed("보석 연꽃", 3, "gold")["value"] == 13.4
assert _audit_value("사기 주사위", 2, "silver")["value"] == 4.5
assert _audit_value("도전자의 은총", 3, "gold")["value"] == 14.5
print("환산 누락 확장 반영 테스트 통과")

# 오른쪽 위 창 프레임리스 배지 스타일(2026-12-22): 제목 표시줄 제거,
# 닫기·드래그는 창 안에서, 크기·내용은 그대로
_main_src = open("main.py", encoding="utf-8").read()
_app_src = _main_src.split("class App(tk.Tk):", 1)[1]
assert "self.overrideredirect(True)" in _app_src
assert 'self.attributes("-topmost", True)' in _app_src
assert 'text="✕"' in _app_src and "command=self.destroy" in _app_src
assert '"<ButtonPress-1>", self._drag_start' in _app_src
assert '"<B1-Motion>", self._drag_move' in _app_src
assert "POPUP_WIDTH = 312" in _main_src
assert "POPUP_HEIGHT = 408" in _main_src
assert "POPUP_COLLAPSED_HEIGHT = 40" in _main_src
print("프레임리스 배지 창 테스트 통과")

# 부분 인식 회귀(2026-12-22 실기기): 피냐타 설명 조각이 이름 미확인
# 후보로 따로 잡혀 간 큰 도박을 밀어내고 배지를 전부 숨기면 안 된다.
_phantom = scoring.analyze_screen_text(
    cfg, td,
    "하나 선택\n투자 전략\n피냐타\n"
    "거인의 허리띠 3개를 장착한 훈련 봇을 획득합니다\n간 큰 도박",
    stage=2, tier="gold", require_choice_screen=True,
    card_texts=["투자 전략", "피냐타", "간 큰 도박"])
assert [c["name"] for c in _phantom["candidates"]] == [
    "투자 전략", "피냐타", "간 큰 도박"], _phantom["candidates"]
assert all(c["name"] for c in _phantom["candidates"])
_main_src3 = open("main.py", encoding="utf-8").read()
assert "displayable = [(i, c)" in _main_src3
assert "any(not c.get(\"name\") for c in candidates)" not in _main_src3
print("부분 인식·배지 표시 회귀 테스트 통과")

# 제목을 못 읽은 카드는 설명-등록효과 겹침으로 이름을 특정한다.
_effect_match = scoring.analyze_screen_text(
    cfg, td,
    "하나 선택\n투자 전략\n피냐타\n"
    "거인의 허리띠 3개를 장착한 훈련 봇을 획득합니다",
    stage=2, tier="gold", require_choice_screen=True,
    card_texts=["투자 전략", "피냐타",
                "무법자가 적을 처치할 때마다 전리품을 떨어뜨립니다 "
                "키아나를 획득합니다"])
assert _effect_match["slot_names"][2] == "간 큰 도박", _effect_match
assert [c["name"] for c in _effect_match["candidates"]] == [
    "투자 전략", "피냐타", "간 큰 도박"]
assert all(c["tier"] == "gold" for c in _effect_match["candidates"])
assert [c["slot"] for c in _effect_match["candidates"]] == [0, 1, 2]
_main_src4 = open("main.py", encoding="utf-8").read()
assert "_last_badge_sig" in _main_src4
assert "_complete = (len(result[\"candidates\"]) == 3" in _main_src4
assert "ocr_debug_history.txt" in _main_src4
print("설명 효과 이름 특정·배지 겹침 방지 테스트 통과")
_main_src5 = open("main.py", encoding="utf-8").read()
assert "ThreadPoolExecutor" in _main_src5
assert "ocr_passes" in _main_src5 and "scan_seconds" in _main_src5
assert "초 간격 시작" in _main_src5
print("인식 속도·표시 문구 테스트 통과")

# build-55 실기기 조용한 종료 대응(2026-12-25): 예외·크래시 로그,
# PatchWindow/도우미 큐 기반 스레드 안전성, OCR 사전 크롭·라운드
# 별도 캡처, 64비트 ctypes 시그니처, 메인루프 종료 사유 기록
_main_src6 = open("main.py", encoding="utf-8").read()
assert "faulthandler.enable" in _main_src6
assert "sys.excepthook" in _main_src6
assert "threading.excepthook" in _main_src6
assert "report_callback_exception" in _main_src6
assert "atexit.register" in _main_src6
assert "오버레이 메인루프 진입" in _main_src6
assert "오버레이 메인루프 반환" in _main_src6
assert "오버레이 창 닫힘" in _main_src6
assert "self._ui_queue = queue.Queue()" in _main_src6
assert "self.after(0, apply)" not in _main_src6
assert "root.after(0, apply)" not in _main_src6
assert "round_orig" in _main_src6
assert "orig.load()" in _main_src6
assert "user32.GetParent.restype = wintypes.HWND" in _main_src6
assert "user32.SetWindowLongW.argtypes" in _main_src6

with _tempfile.TemporaryDirectory() as _log_td:
    try:
        raise RuntimeError("boom-log-test")
    except RuntimeError:
        _updater.log_exception("unit-test", base=_log_td)
    _crash_txt = open(_os.path.join(_log_td, "crash_log.txt"),
                      encoding="utf-8").read()
    _upd_txt = open(_os.path.join(_log_td, "update_log.txt"),
                    encoding="utf-8").read()
    assert "RuntimeError: boom-log-test" in _crash_txt
    assert "context=unit-test" in _crash_txt
    assert "예외 [unit-test]" in _upd_txt
    assert "boom-log-test" in _upd_txt
print("종료·예외 로그 및 스레드 안전성 테스트 통과")

# build-57 자동 패치 자폭(/T)·중복 도우미·64비트 ctypes·도우미 크래시 훅 회귀(2026-12-25)
_upd_src = open("updater.py", encoding="utf-8").read()
assert '"/T"' not in _upd_src, "taskkill /T 트리 종료가 남아 있습니다"
assert "def _win32_kernel32" in _upd_src
assert "def _self_protected_pids" in _upd_src
assert "def _kill_single_process" in _upd_src
assert "def is_update_helper_running" in _upd_src
assert "acquire_single_instance(wait_seconds=0" in _upd_src
# 뮤텍스 획득이 helper-started.json 기록보다 먼저 와야 한다.
assert (_upd_src.index("acquire_single_instance(wait_seconds=0")
        < _upd_src.index('write_status(target_dir, "helper-started.json"'))
for _fn in ("CreateMutexW", "OpenMutexW", "OpenProcess", "WaitForSingleObject",
            "CloseHandle", "CreateToolhelp32Snapshot", "Process32FirstW",
            "Process32NextW", "QueryFullProcessImageNameW"):
    assert f"k32.{_fn}.argtypes" in _upd_src
    assert f"k32.{_fn}.restype" in _upd_src
_main_helper_part = _main_src6.split('if "--apply-update" in sys.argv:', 1)[1].split("import queue", 1)[0]
assert '_install_crash_hooks("helper")' in _main_helper_part
assert "_updater.set_log_base" in _main_helper_part
assert "updater.is_update_helper_running()" in _main_src6

# --apply-update 플래그가 맨 앞에 있어도 --target-dir을 삼키지 않아야 한다(build-57/58 실측 버그).
with _tempfile.TemporaryDirectory() as _arg_td, \
        _tempfile.TemporaryDirectory() as _arg_ext:
    _updater.set_log_base(_arg_ext)
    try:
        _real_acq2 = _updater.acquire_single_instance
        _updater.acquire_single_instance = lambda *a, **kw: False
        try:
            _rc_arg = _updater.apply_update_cli(
                ["--apply-update", "--target-dir", _arg_td,
                 "--extract-dir", _arg_ext, "--tag", "build-59",
                 "--parent-pid", "0", "--update-token", "arg-tok"])
            assert _rc_arg == 2
        finally:
            _updater.acquire_single_instance = _real_acq2
        assert _os.path.isfile(_os.path.join(_arg_td, "update_log.txt")), \
            "--apply-update가 --target-dir 값을 삼켰습니다"
        assert not _os.path.isfile(_os.path.join(_arg_ext, "update_log.txt"))
    finally:
        _updater.set_log_base(None)

# 자기 자신 보호 검증 + 중복 도우미 차단 시 helper-started.json 무손상 검증
assert _updater._kill_single_process(_os.getpid(), protected={_os.getpid()}) is False
with _tempfile.TemporaryDirectory() as _dup_td:
    _updater.set_log_base(_dup_td)
    try:
        _updater.write_status(_dup_td, "helper-started.json",
                              {"token": "first-tok", "tag": "build-57"})
        _real_acq = _updater.acquire_single_instance
        _updater.acquire_single_instance = lambda *a, **kw: False
        try:
            _rc_dup = _updater.apply_update_cli(
                ["--target-dir", _dup_td, "--extract-dir", _dup_td,
                 "--tag", "build-57", "--parent-pid", "0",
                 "--update-token", "dup-tok"])
            assert _rc_dup == 2, _rc_dup
        finally:
            _updater.acquire_single_instance = _real_acq
        _saved = _updater.read_status(_dup_td, "helper-started.json")
        assert _saved and _saved.get("token") == "first-tok", _saved
        _dup_log = open(_os.path.join(_dup_td, "update_log.txt"),
                        encoding="utf-8").read()
        assert "중복 차단" in _dup_log
        _updater.log_exception("helper-base-test",
                               RuntimeError, RuntimeError("redirected"), None)
        assert "redirected" in open(_os.path.join(_dup_td, "crash_log.txt"),
                                    encoding="utf-8").read()
    finally:
        _updater.set_log_base(None)
# launch_helper가 이미 실행 중인 도우미를 감지하면 상태 파일을 지우지 않고 False 반환
import sys as _sys
with _tempfile.TemporaryDirectory() as _lh_td:
    _old_running = _updater.is_update_helper_running
    _old_frozen = getattr(_sys, "frozen", False)
    _old_app_dir = _updater.app_dir
    _fake_exe = _os.path.join(_lh_td, _updater.EXE_NAME)
    open(_fake_exe, "wb").close()
    _updater.write_status(_lh_td, "helper-started.json",
                          {"token": "keep-me", "tag": "build-57"})
    _updater.is_update_helper_running = lambda: True
    _sys.frozen = True
    _updater.app_dir = lambda: _lh_td
    try:
        assert _updater.launch_helper(_lh_td, "build-57") is False
        assert (_updater.read_status(_lh_td, "helper-started.json") or {}).get("token") == "keep-me"
    finally:
        _updater.is_update_helper_running = _old_running
        _sys.frozen = _old_frozen
        _updater.app_dir = _old_app_dir
print("자동 패치 단건 종료·중복 차단·64비트 ctypes·도우미 크래시 훅 테스트 통과")
