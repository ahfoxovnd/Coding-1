"""TFT 증강·아이템 가치 오버레이 (PC용).

실행하면 게임 화면 위에 작은 창이 떠서, 일정 주기(기본 2.5초)로
화면을 캡처해 글자를 인식(OCR)하고 자동으로 판단합니다.
- 증강 후보 최대 3개: 스테이지·등급 기준 평균 대비 이득/손해 점수
  (+몇 점 이득, -몇 점 손해), 가치(평균 대비 %), 가치 티어(S~D, 영상 공식 추정),
  메타 티어(tier_data.json, 없으면 미확인), 추천 표시
- 화면에서 찾은 아이템: 가치 점수와 메타 티어

주의: 실제 TFT 화면 인식 정확도는 미확인입니다. 인식 문구가 맞는지
눈으로 확인하고, 틀리면 수동 입력으로 고치세요.
게임 메모리를 읽거나 클릭을 대신하지 않습니다. 화면 캡처만 합니다.
"""
import queue
import threading
import time
import tkinter as tk
from tkinter import ttk

import scoring
import updater

cfg = scoring.load_config()
tier_data = scoring.load_tier_data()
TIERS = [("실버", "silver"), ("골드", "gold"), ("프리즘", "prismatic")]
TIER_LABEL = {v: k for k, v in TIERS}
KIND_LABEL = {"money": "돈", "item": "아이템", "combat": "전투",
              "component": "조합 아이템", "completed": "완성 아이템",
              "spatula": "뒤집개/프라이팬", "artifact": "유물",
              "radiant": "찬란한 아이템"}


def ocr_screen():
    """화면 중앙 영역 캡처 + OCR. 패키지가 없으면 안내 문자열 반환."""
    try:
        import mss
        from PIL import Image
    except ImportError:
        return None, "mss, Pillow 설치 필요: pip install -r requirements.txt"
    try:
        import pytesseract
    except ImportError:
        return None, "pytesseract와 Tesseract OCR 프로그램 설치 필요"
    # exe 옆에 동봉된 Tesseract 우선, 없으면 Windows 기본 설치 경로
    import os
    import sys
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    for cand in (os.path.join(exe_dir, "tesseract", "tesseract.exe"),
                 r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                 r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"):
        if os.path.exists(cand):
            pytesseract.pytesseract.tesseract_cmd = cand
            tessdata = os.path.join(os.path.dirname(cand), "tessdata")
            if os.path.isdir(tessdata):
                os.environ.setdefault("TESSDATA_PREFIX", tessdata)
            break
    region = cfg.get("scan_region", {})
    with mss.mss() as sct:
        mon = sct.monitors[1]
        box = {
            "left": mon["left"] + int(mon["width"] * region.get("left", 0)),
            "top": mon["top"] + int(mon["height"] * region.get("top", 0)),
            "width": int(mon["width"] * (region.get("right", 1)
                                         - region.get("left", 0))),
            "height": int(mon["height"] * (region.get("bottom", 1)
                                           - region.get("top", 0))),
        }
        shot = sct.grab(box)
        img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    # 작은 글자 인식률을 위해 1.5배 확대 + 회색조
    img = img.resize((int(img.width * 1.5), int(img.height * 1.5)))
    img = img.convert("L")
    # 설치 스크립트가 받아 둔 한국어 데이터가 있으면 그 폴더를 사용
    local_tessdata = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "tessdata")
    config = ""
    if os.path.exists(os.path.join(local_tessdata, "kor.traineddata")):
        config = f'--tessdata-dir "{local_tessdata}"'
    try:
        text = pytesseract.image_to_string(img, lang="kor+eng", config=config)
    except Exception as e:  # Tesseract 실행 파일 없음 등
        return None, f"OCR 실패: {e}"
    return text, None


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("TFT 증강·아이템 가치")
        self.attributes("-topmost", True)
        # 투명도를 조금 높여 게임에 거슬리지 않게 하되 글자는 읽히게 유지
        self.attributes("-alpha", 0.87)
        # 팝업은 오른쪽 위에 작게 띄운다 (게임 중앙·왼쪽 특성 패널을 가리지 않게)
        _w, _h = 300, 420
        _x = max(0, self.winfo_screenwidth() - _w - 16)
        self.geometry(f"{_w}x{_h}+{_x}+40")
        self._collapsed = False
        self._expanded_geometry = f"{_w}x{_h}+{_x}+40"
        self._pack_infos = []
        self.stage = tk.IntVar(value=2)
        self.tier = tk.StringVar(value="silver")
        self.auto = tk.BooleanVar(value=bool(cfg.get("auto_scan", True)))
        self.interval = float(cfg.get("scan_interval_sec", 2.5))
        self._queue = queue.Queue()
        self._scanning = False
        self._last_text = ""
        self._build()
        self.refresh()
        self.after(300, self._tick)
        self.after(200, self._poll_queue)
        threading.Thread(target=self._check_updates, daemon=True).start()

    def _build(self):
        # 접기/펼치기 머리글: 접으면 이 줄만 남겨 팝업을 최소화해 둔다.
        header = ttk.Frame(self, padding=(8, 4))
        header.pack(fill="x")
        ttk.Label(header, text="TFT 증강 가치", font=("", 10, "bold")).pack(side="left")
        self.toggle_btn = ttk.Button(header, text="접기 −", width=8,
                                     command=self.toggle_collapse)
        self.toggle_btn.pack(side="right")

        top = ttk.Frame(self, padding=8)
        top.pack(fill="x")
        basis = tier_data.get("patch_basis", "?")
        ttk.Label(top, text=f"패치 {cfg.get('patch', '?')} · 영상 공식 + "
                            f"메타 티어 {basis} 기준").pack(anchor="w")
        row = ttk.Frame(top)
        row.pack(fill="x", pady=4)
        ttk.Label(row, text="스테이지").pack(side="left")
        for s in (2, 3, 4):
            ttk.Radiobutton(row, text=str(s), value=s, variable=self.stage,
                            command=self.refresh).pack(side="left")
        row2 = ttk.Frame(top)
        row2.pack(fill="x")
        ttk.Label(row2, text="등급").pack(side="left")
        for label, value in TIERS:
            ttk.Radiobutton(row2, text=label, value=value, variable=self.tier,
                            command=self.refresh).pack(side="left")
        self.avg_label = ttk.Label(top, font=("", 12, "bold"))
        self.avg_label.pack(anchor="w", pady=6)

        ctl = ttk.Frame(self, padding=(8, 0))
        ctl.pack(fill="x")
        ttk.Checkbutton(ctl, text=f"자동 인식 ({self.interval:g}초마다)",
                        variable=self.auto).pack(side="left")
        ttk.Button(ctl, text="지금 인식", command=self.scan_now).pack(side="right")
        self.status = ttk.Label(self, text="자동 인식 대기 중…",
                                foreground="gray")
        self.status.pack(anchor="w", padx=8, pady=2)

        self.result = tk.Text(self, height=11, wrap="word",
                              font=("", 10))
        self.result.pack(fill="both", expand=True, padx=8, pady=6)

        manual = ttk.LabelFrame(
            self, text="수동 입력 (돈 골드 / 아이템 점수 / 전투 점수)", padding=6)
        manual.pack(fill="x", padx=8, pady=4)
        self.manual_kind = tk.StringVar(value="money")
        for label, value in [("돈", "money"), ("아이템", "item"),
                             ("전투", "combat")]:
            ttk.Radiobutton(manual, text=label, value=value,
                            variable=self.manual_kind).pack(side="left")
        self.manual_value = ttk.Entry(manual, width=8)
        self.manual_value.pack(side="left", padx=4)
        ttk.Button(manual, text="판단", command=self.manual).pack(side="left")
        footer = ttk.Label(self, text="패치 수치·티어는 patch_data.json 하나만 바꾸면 반영됨 · 자동 업데이트 켜짐",
                           foreground="gray")
        footer.pack(anchor="w", padx=8)
        # 접을 때 숨길 본문 위젯들 (머리글만 남김)
        self._body_widgets = [top, ctl, self.status, self.result, manual, footer]

    def toggle_collapse(self):
        """팝업을 머리글만 남기고 접거나, 원래 크기로 다시 펼친다."""
        if not self._collapsed:
            self._expanded_geometry = self.geometry()
            self._pack_infos = [(w, w.pack_info()) for w in self._body_widgets]
            for w, _info in self._pack_infos:
                w.pack_forget()
            x = self.winfo_x()
            y = self.winfo_y()
            self.geometry(f"{self.winfo_width()}x36+{x}+{y}")
            self.toggle_btn.config(text="펼치기 +")
            self._collapsed = True
        else:
            for w, info in self._pack_infos:
                info = {k: v for k, v in info.items() if k != "in"}
                w.pack(**info)
            self.geometry(self._expanded_geometry)
            self.toggle_btn.config(text="접기 −")
            self._collapsed = False

    def _check_updates(self):
        """켤 때 패치 데이터와 새 버전을 확인한다 (실패하면 조용히 넘어감)."""
        global cfg, tier_data
        try:
            changed, msg = updater.check_patch_data()
            if changed:
                cfg = scoring.load_config()
                tier_data = scoring.load_tier_data()
                self.after(0, lambda: (self.refresh(),
                                       self.status.config(text=msg)))
            tag, url = updater.check_release()
            if tag and url:
                self.after(0, lambda: self.status.config(
                    text=f"새 버전 {tag} 받는 중…"))
                if updater.download_and_apply(tag, url):
                    self.after(0, self.destroy)
        except Exception:
            pass

    def refresh(self):
        a = scoring.averages(cfg, self.stage.get(), self.tier.get())
        self.avg_label.config(
            text=f"평균: 돈 {a['money_gold']}골드 · 아이템 {a['item_points']}점 "
                 f"· 전투 {a['combat_points']}점")

    def show(self, lines):
        self.result.delete("1.0", "end")
        self.result.insert("end", "\n".join(lines))

    # ---- 자동 인식 ----
    def _tick(self):
        if self.auto.get() and not self._scanning:
            self._start_scan()
        self.after(int(self.interval * 1000), self._tick)

    def scan_now(self):
        if not self._scanning:
            self._start_scan()

    def _start_scan(self):
        self._scanning = True
        stage, tier = self.stage.get(), self.tier.get()

        def work():
            text, err = ocr_screen()
            self._queue.put((text, err, stage, tier))

        threading.Thread(target=work, daemon=True).start()

    def _poll_queue(self):
        try:
            while True:
                text, err, stage, tier = self._queue.get_nowait()
                self._scanning = False
                self._handle_scan(text, err, stage, tier)
        except queue.Empty:
            pass
        self.after(200, self._poll_queue)

    def _handle_scan(self, text, err, stage, tier):
        now = time.strftime("%H:%M:%S")
        if err:
            self.status.config(text=f"{now} 인식 불가 — 수동 입력 사용")
            if err != self._last_text:
                self._last_text = err
                self.show([err, "수동 입력으로 판단하세요."])
            return
        result = scoring.analyze_screen_text(cfg, tier_data, text,
                                             stage=stage, tier=tier)
        # 화면에서 스테이지·등급을 읽었으면 표시도 맞춘다
        if result["stage"] != self.stage.get():
            self.stage.set(result["stage"])
        if result["tier"] != self.tier.get():
            self.tier.set(result["tier"])
        self.refresh()

        if not result["candidates"] and not result["items"]:
            self.status.config(
                text=f"{now} 후보·아이템을 못 찾음 (증강 선택/아이템 설명이 "
                     f"뜨면 자동 표시, 인식 정확도 미확인)")
            return
        self.status.config(text=f"{now} 자동 인식 완료 (정확도 미확인, 문구 확인 필요)")

        lines = [f"[{result['stage']}스테이지 · "
                 f"{TIER_LABEL.get(result['tier'], result['tier'])}]"]
        for i, c in enumerate(result["candidates"], 1):
            mark = " ★추천" if c["recommended"] else ""
            name = c["name"] or "이름 미확인"
            meta = c["meta_tier"] or "미확인"
            if c["value"] is None:
                lines.append(f"후보 {i}{mark} {name} — 메타 티어 {meta} · "
                             f"가치 수치 미확인")
            else:
                lines.append(
                    f"후보 {i}{mark} {name} — 기준 {c['avg']}점보다 "
                    f"{c['diff_label']} (가치 {c['value']}점 = 평균의 "
                    f"{c['ratio']*100:.0f}%) · 가치 티어 {c['value_tier']} · "
                    f"메타 티어 {meta} · {c['verdict']}")
            for comp in c.get("breakdown", []):
                sign = "+" if comp["value"] >= 0 else ""
                lines.append(f"  · {comp['label']}: {sign}{comp['value']}점")
            for note in c.get("notes", []):
                lines.append(f"  ※ {note}")
            lines.append(f"  인식 문구: {c['raw']}")
        if result["items"]:
            lines.append("")
            lines.append("[아이템]")
            for it in result["items"]:
                lines.append(
                    f"{it['name']} ({KIND_LABEL.get(it['kind'], it['kind'])}) "
                    f"— 가치 {it['points']}점 · 메타 티어 "
                    f"{it['meta_tier'] or '미확인'}")
        lines.append("")
        lines.append("가치 티어=영상 공식 추정, 메타 티어=tier_data.json"
                     f"({tier_data.get('patch_basis', '?')} 기준).")
        body = "\n".join(lines)
        if body != self._last_text:  # 같은 화면이면 다시 그리지 않음
            self._last_text = body
            self.show(lines)

    def manual(self):
        try:
            value = float(self.manual_value.get())
        except ValueError:
            self.show(["숫자를 입력하세요."])
            return
        kind = self.manual_kind.get()
        if kind == "money":
            r = scoring.score_money(cfg, self.stage.get(), self.tier.get(),
                                    gold=value)
        elif kind == "item":
            r = scoring.score_items(cfg, self.tier.get(), component=value)
        else:
            r = scoring.score_combat(cfg, self.tier.get(), ad=value)
        self.show([f"기준 {r['avg']}점보다 {r['diff_label']} "
                   f"(가치 {r['value']}점 = 평균의 {r['ratio']*100:.0f}%) "
                   f"· 가치 티어 {scoring.value_tier(cfg, r['ratio'])} "
                   f"({scoring.verdict(r['ratio'])})"])


if __name__ == "__main__":
    App().mainloop()
