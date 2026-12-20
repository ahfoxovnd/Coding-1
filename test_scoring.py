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

print("ALL TESTS PASSED")
