"""scoring.py 자동 분석 테스트. 실행: python test_scoring.py"""
import scoring

cfg = scoring.load_config()
td = scoring.load_tier_data()

# 가치 티어 구간
assert scoring.value_tier(cfg, 1.35) == "S"
assert scoring.value_tier(cfg, 1.1) == "A"
assert scoring.value_tier(cfg, 0.95) == "B"
assert scoring.value_tier(cfg, 0.75) == "C"
assert scoring.value_tier(cfg, 0.5) == "D"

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
assert c[0]["value"] == 20 and c[0]["avg"] == 10 and c[0]["value_tier"] == "S"
# 스테이지·등급 기준 평균 대비 이득/손해 점수
assert c[0]["diff"] == 10 and c[0]["diff_label"] == "+10점 이득", c[0]
# 스탯 점수는 단위 변환으로 키우거나 줄이지 않고 그대로 센다.
# 팀 전체 공격력 20% = 20점, 조합 3개 x 스테이지 기준값 5 = 15점.
assert c[1]["value"] == 20 and c[1]["avg"] == 10
assert c[1]["diff"] == 10 and c[1]["diff_label"] == "+10점 이득", c[1]
assert c[2]["kind"] == "composite" and c[2]["value"] == 15 and c[2]["avg"] == 10
assert c[2]["diff"] == 5 and c[2]["diff_label"] == "+5점 이득", c[2]
# 손해·동일·미확인 표시
assert scoring.diff_label(-3) == "-3점 손해"
assert scoring.diff_label(0) == "0점 (기준과 같음)"
assert scoring.diff_label(None) == "기준 대비 미확인"
# 하단 배지: '점'은 한 번만. '+6.1점점' 중복 금지
assert scoring.badge_diff_label(6.1) == "+6.1점"
assert scoring.badge_diff_label(-3) == "-3점"
assert scoring.badge_text({"value": 36.1, "diff": 6.1, "value_tier": "A",
                           "meta_tier": "A", "recommended": False}) == \
    "+6.1점 · 가치 A · 메타 A"
assert "점점" not in scoring.badge_text(
    {"value": 37.6, "diff": 7.6, "value_tier": "A", "meta_tier": "A",
     "recommended": True})
# 조건부 효과는 원래 가치가 아니라 충족 확률을 곱한 기대값으로 센다
assert scoring.condition_probability(cfg, "45% 확률로 1골드를 획득") == 0.45
assert scoring.condition_probability(cfg, "동전을 던져 앞면이 나오면 6골드") == 0.5
assert scoring.condition_probability(cfg, "체력이 50% 이하이면 공격 속도 20%") == \
    cfg["conditional_probability"]["threshold"]
assert scoring.condition_probability(cfg, "대기석에 챔피언이 없다면 3의 경험치") == \
    cfg["conditional_probability"]["bench_empty"]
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
# 무작위 상징은 덱 적합 할인(2스: 맞을 확률 60%, 안 맞으면 20%만 인정
# -> 계수 0.68)을 먼저 받는다. 즉시 15 x 0.68 = 10.2,
# 3턴 후 상징은 지연 할인까지 겹쳐 15 x 0.68 x 0.95^3 = 8.7. 합계 18.9.
assert c4["뻗어가는 뿌리"]["value"] == 18.9 and c4["뻗어가는 뿌리"]["diff"] == 3.9, c4
assert c4["뻗어가는 뿌리"]["value_tier"] == "A", c4
_imm, _delayed = c4["뻗어가는 뿌리"]["breakdown"]
assert _imm["gross_value"] == 15 and _imm["value"] == 10.2, _imm
assert _imm["deck_fit_probability"] == 0.6 and _imm["deck_fit_factor"] == 0.68, _imm
assert _imm["discount_value"] == -4.8, _imm
assert _delayed["delay_turns"] == 3 and _delayed["arrival"] == "2-4", _delayed
assert _delayed["gross_value"] == 15 and _delayed["value"] == 8.7, _delayed
assert _delayed["discount_value"] == -6.3, _delayed
# 지연분 할인 내역은 덱 적합 -> 지연 순서로 두 단계가 남는다
assert [d["kind"] for d in _delayed["discounts"]] == ["deck_fit", "delay"], _delayed
assert _delayed["discounts"][0]["value"] == 10.2, _delayed
assert _delayed["discounts"][1]["before"] == 10.2, _delayed
assert "덱 적합 할인" in _delayed["note"] and "지연 할인" in _delayed["note"]
# 스테이지가 오르면 덱이 굳어 적합 확률이 낮아진다
assert scoring.emblem_deck_fit_factor(cfg, 2) == (0.68, 0.6, 0.2)
assert scoring.emblem_deck_fit_factor(cfg, 3) == (0.6, 0.5, 0.2)
assert scoring.emblem_deck_fit_factor(cfg, 4) == (0.52, 0.4, 0.2)
# 직접 고르는 상징은 할인이 거의 없다
assert scoring.emblem_deck_fit_factor(cfg, 2, choice=True)[0] == 0.96
_r = scoring.analyze_screen_text(
    cfg, td, "4-2\n특성 나무\n무작위 상징 1개를 획득합니다.")
assert _r["candidates"][0]["value"] == 7.8, _r  # 15 x 0.52
# 챔피언 4명(4) + 턴제 조건부 경험치: 남은 기회 8턴, 턴마다 경험치 3,
# 첫 턴 충족 확률 60%가 턴마다 0.97배로, 가치는 0.98배로 낮아져 12.1
# (매 턴 받는다고 치면 24) = 16.1, 골드 기준 15보다 +1.1
assert c4["어수선한 마음"]["value"] == 16.1 and c4["어수선한 마음"]["diff"] == 1.1, c4
assert any("조건" in b["label"] for b in c4["어수선한 마음"]["breakdown"])
_xp = [b for b in c4["어수선한 마음"]["breakdown"]
       if "conditional_probability" in b][0]
assert _xp["gross_value"] == 24 and _xp["value"] == 12.1, _xp
assert _xp["conditional_probability"] == 0.6 and _xp["discount_value"] == -11.9, _xp
assert _xp["turn_based"] and _xp["remaining_turns"] == 8, _xp
assert _xp["per_turn_xp"] == 3 and _xp["expected_triggers"] == 4.3, _xp
# 늦은 라운드에서 고르면 남은 기회 턴이 줄어 가치가 더 낮아진다
assert scoring.effective_remaining_turns(cfg, 2, 1) == 8
assert scoring.effective_remaining_turns(cfg, 2, 5) == 4
assert scoring.effective_remaining_turns(cfg, 3, 2) == 6
assert scoring.effective_remaining_turns(cfg, 4, 2) == 4
_late = scoring.turn_based_conditional_xp(
    cfg, 2, 5, 3, "대기석에 챔피언이 가득 찼다면 3의 경험치를 획득합니다")
assert _late["remaining_turns"] == 4 and _late["value"] < _xp["value"], _late
# 지연 턴 파싱과 도착 라운드
assert scoring.parse_delay_turns("전투 3회 후 1개 더") == 3
assert scoring.parse_delay_turns("3턴 후 획득") == 3
assert scoring.parse_delay_turns("즉시 획득") == 0
assert scoring.detect_round("2-1 선택") == (2, 1)
# 조건 할인 계수: 조건 종류별 예상 충족 확률
assert scoring.condition_probability(cfg, "대기석이 가득 찼다면") == 0.6
assert scoring.condition_probability(cfg, "승리하면") == 0.5
assert scoring.condition_probability(cfg, "전투 종료 시") == 0.85
assert scoring.condition_probability(cfg, "즉시 획득합니다") is None
# 조건부 골드·전투 효과도 할인된다 (무조건이면 그대로)
_r = scoring.analyze_screen_text(cfg, td, "2-1\n승리하면 10골드를 획득합니다.")
assert _r["candidates"][0]["value"] == 5, _r
_r = scoring.analyze_screen_text(cfg, td, "2-1\n승리하면 팀 전체 공격력 20% 증가")
assert _r["candidates"][0]["value"] == 10, _r  # 스탯 20점 x 승리 확률 50%
_r = scoring.analyze_screen_text(cfg, td, "2-1\n팀 전체 공격력 20% 증가")
assert _r["candidates"][0]["value"] == 20, _r
# 지연 골드는 앞의 전투 횟수를 골드로 오인하지 않고, 시점 조건과
# 지연 할인을 이중으로 곱하지 않는다. 10 x 0.95^3 = 8.6.
_r = scoring.analyze_screen_text(cfg, td, "2-1\n전투 3회 후 10골드를 획득합니다.")
assert _r["candidates"][0]["value"] == 8.6, _r
assert scoring.condition_probability(cfg, "전투 3회 후 획득") is None
# 첫 상징 자체가 지연 보상이면 즉시분으로 세지 않는다.
_r = scoring.analyze_screen_text(
    cfg, td, "2-1\n전투 3회 후 무작위 상징 1개를 획득합니다.")
assert _r["candidates"][0]["value"] == 8.7, _r
assert len(_r["candidates"][0]["breakdown"]) == 1, _r
# 카드 자체는 골드(기준 15), 획득 프리즘 평균 25 - 8골드 = 17, +2 이득
assert c4["무작위 상자 II"]["tier"] == "gold" and c4["무작위 상자 II"]["avg"] == 15, c4
assert c4["무작위 상자 II"]["value"] == 17 and c4["무작위 상자 II"]["diff"] == 2, c4
assert c4["무작위 상자 II"]["meta_tier"] == "S", c4
assert [b["value"] for b in c4["무작위 상자 II"]["breakdown"]] == [25, -8]

# 판도라의 아이템 II++ (4-2 골드, 기준 30점): 대기석 변환 확률은
# 종류 수·아이템 개수·라운드 수로 계산한다. 일반 조합은 8종 안에서만,
# 뒤집개/프라이팬은 그 2종 안에서만 변환되므로 풀을 분리한다.
# 확인되는 아이템 2개 x 3라운드 = 6회, 원하는 일반 조합 1종 성공 확률은
# 1-(7/8)^6 = 55.1%. 실패 잔존 20%를 반영한 계수는 0.641,
# 변환 가치는 12 x 0.641 = 7.7점이다.
# 조합 2개 20 + 7골드 + 변환 7.7 = 34.7, 기준보다 +4.7점.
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
assert _pandora["value"] == 34.7 and _pandora["diff"] == 4.7, _pandora
assert _pandora["value_tier"] == "A" and _pandora["meta_tier"] == "S+", _pandora
_transform = [b for b in _pandora["breakdown"]
              if "대기석 변환" in b["label"]][0]
assert _transform["gross_value"] == 12 and _transform["value"] == 7.7, _transform
assert _transform["desired_probability"] == 0.5512, _transform
assert _transform["random_item_factor"] == 0.641, _transform
assert _transform["discount_value"] == -4.3, _transform
assert _transform["transform_pool"] == "standard_component", _transform
assert _transform["transform_types"] == 8, _transform
assert _transform["transform_item_count"] == 2, _transform
assert _transform["transform_rounds"] == 3, _transform
assert _transform["transform_trials"] == 6, _transform
assert [d["kind"] for d in _transform["discounts"]] == ["random_item_risk"]
assert "일반 조합 8종" in _transform["note"]
assert "뒤집개/프라이팬은 그 안에서만" in _transform["note"]
# 종류 수·아이템 개수·라운드 수 확률: 일반 8종과 특수 2종을 섞지 않는다.
_std = scoring.item_transform_probability(
    cfg, "standard_component", item_count=2, rounds=3)
assert _std["types"] == 8 and _std["trials"] == 6, _std
assert _std["probability_one"] == 0.125, _std
assert _std["probability_eventual"] == 0.5512, _std
_special = scoring.item_transform_probability(
    cfg, "special_component", item_count=1, rounds=3)
assert _special["types"] == 2 and _special["probability_one"] == 0.5, _special
assert _special["probability_eventual"] == 0.875, _special
assert scoring.bench_item_transform_factor(
    cfg, 4, item_count=2, round_num=2)[:3] == (0.641, 0.5512, 0.2)
assert scoring.bench_item_transform_factor(
    cfg, 4, item_count=1, round_num=2,
    pool="special_component")[:3] == (0.9, 0.875, 0.2)

# 이 몸 등장: 스탯은 피해 증폭 15 + 공격 속도 15 = 30점이다.
# 단위 변환으로 키우지 않고, 한 명만 받으므로 30 x 0.7 = 21점으로
# 내려간다. 처치 골드는 2명 떨어지는 평균 라운드 5-2까지
# 4-2부터 7판 x 판당 관여 5회 = 예상 관여 35회,
# 5회마다 1골드 = 7골드 x 실현 0.85 = 6.0. 합계 27, 기준보다 -3.
_body = c5["이 몸 등장"]
assert _body["value"] == 27 and _body["diff"] == -3, _body
assert _body["value_tier"] == "B" and _body["meta_tier"] == "A", _body
assert _pandora["recommended"], _pandora
_body_stat, _body_gold = _body["breakdown"]
assert _body_stat["combat_points"] == 30, _body_stat
assert _body_stat["gross_value"] == 30 and _body_stat["value"] == 21, _body_stat
assert _body_stat["scope_factor"] == 0.7, _body_stat
assert "conditional_probability" not in _body_stat, _body_stat
assert _body_gold["value"] == 6 and _body_gold["gross_value"] == 7, _body_gold
assert _body_gold["remaining_combats"] == 7, _body_gold
assert _body_gold["takedowns_per_combat"] == 5, _body_gold
assert _body_gold["expected_takedowns"] == 35, _body_gold

# U.R.F: 뒤집개 20 x 덱 적합 0.52 = 10.4.
# 스탯은 공속 20 + 마나 재생 3x8 = 44점, 변환 없이 보유자 제한
# 0.35 적용 = 15.4. 합계 25.8, 기준보다 -4.2.
_urf = c5["U.R.F"]
assert _urf["value"] == 25.8 and _urf["diff"] == -4.2, _urf
assert _urf["value_tier"] == "C" and _urf["meta_tier"] == "A", _urf
_urf_item, _urf_stat = _urf["breakdown"]
assert _urf_item["value"] == 10.4, _urf_item
assert _urf_stat["combat_points"] == 44, _urf_stat
assert _urf_stat["gross_value"] == 44 and _urf_stat["value"] == 15.4, _urf_stat
assert _urf_stat["scope_factor"] == 0.35, _urf_stat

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
        assert 0 < _e["conditional"]["probability"] <= 1, _e
assert scoring.augment_calculation_of("무작위 상자", stage=4)["variant_stage"] == 4
assert scoring.augment_calculation_of("무작위 상자 II", stage=3)["variant_stage"] == 3
# 이름만 읽혀도 등록 효과로 계산한다
_name_only = scoring.analyze_screen_text(cfg, td, "4-2\n이 몸 등장",
                                         stage=4, tier="gold")
assert _name_only["candidates"][0]["name"] == "이 몸 등장", _name_only
assert _name_only["candidates"][0]["value"] is not None, _name_only
assert _name_only["candidates"][0]["calculation"]["methods"], _name_only
print("전체 증강 데이터 테스트 통과")
