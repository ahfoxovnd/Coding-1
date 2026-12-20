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
assert c[1]["value"] == 20 and c[1]["avg"] == 12
assert c[1]["diff"] == 8 and c[1]["diff_label"] == "+8점 이득", c[1]
assert c[2]["kind"] == "item" and c[2]["value"] == 3 and c[2]["avg"] == 2
assert c[2]["diff"] == 1 and c[2]["diff_label"] == "+1점 이득", c[2]
# 손해·동일·미확인 표시
assert scoring.diff_label(-3) == "-3점 손해"
assert scoring.diff_label(0) == "0점 (기준과 같음)"
assert scoring.diff_label(None) == "기준 대비 미확인"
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

# 이름만 찾은 경우: 가치 미확인, 메타 티어 표시
r2 = scoring.analyze_screen_text(cfg, td, "3-2 골드\n계산된 패배\n금빛 운명")
assert r2["stage"] == 3 and r2["tier"] == "gold"
assert {x["name"]: x["meta_tier"] for x in r2["candidates"]} == {
    "계산된 패배": "S", "금빛 운명": "C"}
assert all(x["value"] is None for x in r2["candidates"])
assert all(x["diff"] is None for x in r2["candidates"])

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
assert _r["candidates"][0]["value"] == 10, _r
_r = scoring.analyze_screen_text(cfg, td, "2-1\n팀 전체 공격력 20% 증가")
assert _r["candidates"][0]["value"] == 20, _r
# 카드 자체는 골드(기준 15), 획득 프리즘 평균 25 - 8골드 = 17, +2 이득
assert c4["무작위 상자 II"]["tier"] == "gold" and c4["무작위 상자 II"]["avg"] == 15, c4
assert c4["무작위 상자 II"]["value"] == 17 and c4["무작위 상자 II"]["diff"] == 2, c4
assert c4["무작위 상자 II"]["meta_tier"] == "S", c4
assert [b["value"] for b in c4["무작위 상자 II"]["breakdown"]] == [25, -8]

print("모든 테스트 통과")

# 등급 구분: 이름 등록부·색상
assert scoring.augment_rarity("무작위 상자 II") == "gold"
assert scoring.augment_rarity("무작위 상자") == "silver"
assert scoring.augment_rarity("프리즘 티켓") == "prismatic"
assert scoring.augment_rarity("가지 뻗기") == "silver"
assert scoring.classify_rgb(180, 180, 185) == "silver"
assert scoring.classify_rgb(222, 173, 52) == "gold"
assert scoring.classify_rgb(150, 80, 220) == "prismatic"
assert scoring.tier_from_color_samples([(220,170,50),(200,160,60),(180,180,180)]) == "gold"
# 실버/프리즘 기준값
assert scoring.averages(cfg, 2, "silver")["money_gold"] == 10
assert scoring.averages(cfg, 2, "gold")["money_gold"] == 15
assert scoring.averages(cfg, 2, "prismatic")["money_gold"] == 25
