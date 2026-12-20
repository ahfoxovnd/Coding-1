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

# 조건부·복합 효과: 설명 전체를 구성요소로 쪼개 계산한다 (2-1 프리즘)
text4 = """2-1
뻗어가는 뿌리
무작위 상징 1개를 획득합니다. 전투 3회 후 1개 더 획득합니다.
어수선한 마음
즉시 1단계 챔피언 4명을 획득합니다. 플레이어 대상 전투 종료 시 대기석에 챔피언이 가득 찼다면 3의 경험치를 획득합니다.
무작위 상자 II
무작위 프리즘 증강을 얻고 8골드를 잃습니다."""
r4 = scoring.analyze_screen_text(cfg, td, text4, stage=2, tier="prismatic")
assert r4["tier"] == "prismatic", r4  # 설명 속 '골드'에 속지 않음
c4 = {x["name"]: x for x in r4["candidates"]}
assert c4["뻗어가는 뿌리"]["value"] == 28.5 and c4["뻗어가는 뿌리"]["diff"] == 3.5, c4
# 챔피언 4명(4) + 조건부 경험치 3 x 예상 8회(24) = 28, 기준 25보다 +3
assert c4["어수선한 마음"]["value"] == 28 and c4["어수선한 마음"]["diff"] == 3, c4
assert any("조건" in b["label"] for b in c4["어수선한 마음"]["breakdown"])
# 프리즘 증강 평균 25 - 8골드 = 17 (구성요소가 따로 보여야 함)
assert c4["무작위 상자 II"]["value"] == 17 and c4["무작위 상자 II"]["diff"] == -8, c4
assert [b["value"] for b in c4["무작위 상자 II"]["breakdown"]] == [25, -8]

print("모든 테스트 통과")
