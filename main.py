"""TFT 증강·아이템 가치 오버레이 (PC용).

실행하면 게임 화면 위에 작은 창이 떠서, 일정 주기(기본 2.5초)로
화면을 캡처해 글자를 인식(OCR)하고 자동으로 판단합니다.
- 증강 후보 최대 3개: 스테이지·등급 기준 평균 대비 이득/손해 점수
  (+몇 점 이득, -몇 점 손해), 가치(평균 대비 %), 가치 티어, 추정 계수는 (추정) 표시,
  메타 티어(tier_data.json, 없으면 미확인), 추천 표시
- 화면에서 찾은 아이템: 가치 점수와 메타 티어

주의: 실제 TFT 화면 인식 정확도는 미확인입니다. 인식 문구가 맞는지
눈으로 확인하고, 틀리면 수동 입력으로 고치세요.
게임 메모리를 읽거나 클릭을 대신하지 않습니다. 화면 캡처만 합니다.
"""
import atexit
import faulthandler
import os
import sys
import threading
import time

_FAULT_LOG_FILE = None
_EXIT_LOGGED = False
_EXIT_REASON = "unknown"


def _install_crash_hooks(role="main"):
    """종료 원인이 반드시 로그에 남도록 예외·크래시 훅을 설치한다.

    PyInstaller --windowed 빌드에서는 콘솔이 없어 예외나 네이티브
    크래시(세그폴트/액세스 위반)가 나도 흔적 없이 꺼질 수 있다.
    faulthandler(C 레벨 크래시), sys.excepthook, threading.excepthook,
    atexit을 모두 crash_log.txt 및 update_log.txt에 연결한다.
    """
    global _FAULT_LOG_FILE
    import updater as _upd
    if _FAULT_LOG_FILE is None:
        try:
            _FAULT_LOG_FILE = open(
                _upd.crash_log_path(), "a", encoding="utf-8", buffering=1)
            _FAULT_LOG_FILE.write(
                f"\n=== session[{role}] {time.strftime('%Y-%m-%d %H:%M:%S')} "
                f"build={_upd.current_version()} pid={os.getpid()} "
                f"args={sys.argv[1:]!r} ===\n")
            _FAULT_LOG_FILE.flush()
            faulthandler.enable(file=_FAULT_LOG_FILE, all_threads=True)
        except Exception:
            _FAULT_LOG_FILE = None

    _orig_excepthook = sys.excepthook

    def _sys_hook(exc_type, exc_value, exc_tb):
        global _EXIT_REASON
        _EXIT_REASON = f"{role}.unhandled:{getattr(exc_type, '__name__', exc_type)}"
        _upd.log_exception(f"{role}.sys.excepthook",
                           exc_type, exc_value, exc_tb)
        try:
            _orig_excepthook(exc_type, exc_value, exc_tb)
        except Exception:
            pass

    sys.excepthook = _sys_hook

    if hasattr(threading, "excepthook"):
        _orig_th_hook = threading.excepthook

        def _thread_hook(args):
            tname = getattr(getattr(args, "thread", None), "name", "?")
            _upd.log_exception(
                f"{role}.threading.excepthook[{tname}]",
                args.exc_type, args.exc_value, args.exc_traceback)
            try:
                _orig_th_hook(args)
            except Exception:
                pass

        threading.excepthook = _thread_hook

    def _on_exit():
        global _EXIT_LOGGED
        if not _EXIT_LOGGED:
            _EXIT_LOGGED = True
            _upd.log(f"프로세스 종료[{role}] (atexit) pid={os.getpid()} "
                     f"reason={_EXIT_REASON}")
        if _FAULT_LOG_FILE is not None:
            try:
                _FAULT_LOG_FILE.flush()
            except Exception:
                pass

    atexit.register(_on_exit)


# 교체 도우미로 실행된 새 exe는 오버레이를 띄우지 않고 교체만 한다.
# Tk·점수 모듈을 불러오기 전에 갈라야 도우미가 가볍고 안전하다.
if "--apply-update" in sys.argv:
    import updater as _updater

    if "--target-dir" in sys.argv:
        _td_idx = sys.argv.index("--target-dir")
        if _td_idx + 1 < len(sys.argv):
            _updater.set_log_base(sys.argv[_td_idx + 1])
    _install_crash_hooks("helper")

    def _run_helper_with_progress():
        """교체 도우미 진행 창.

        진행률은 다운로드만이 아니라 검증·교체·재실행까지 전체
        과정 기준이다. 교체와 재실행 확인이 끝나기 전에는 100%가
        되지 않고, 100%가 되면 오버레이가 이미 켜진 상태다.
        """
        import queue as _queue
        import threading as _threading
        import tkinter as _tk
        from tkinter import ttk as _ttk
        _updater.log(f"도우미 진행 창 생성 시작 pid={os.getpid()}")
        root = _tk.Tk()
        _updater.log(f"도우미 진행 창 생성 완료 pid={os.getpid()}")
        root.title("TFT 증강 가치 패치")
        root.attributes("-topmost", True)
        root.configure(bg="#0b1220")
        root.resizable(False, False)
        _w, _h = 380, 150
        _x = max(0, (root.winfo_screenwidth() - _w) // 2)
        _y = max(0, (root.winfo_screenheight() - _h) // 3)
        root.geometry(f"{_w}x{_h}+{_x}+{_y}")
        status = _tk.Label(root, text="패치 교체 준비 중… 70%",
                           bg="#0b1220", fg="#e8eefc",
                           font=("Malgun Gothic", 11, "bold"), anchor="w")
        status.pack(fill="x", padx=16, pady=(16, 4))
        detail = _tk.Label(root, text="교체가 끝나면 바로 실행됩니다",
                           bg="#0b1220", fg="#9fb0cc",
                           font=("Malgun Gothic", 8), anchor="w")
        detail.pack(fill="x", padx=16)
        bar = _ttk.Progressbar(root, orient="horizontal",
                               mode="determinate", maximum=100, value=70)
        bar.pack(fill="x", padx=16, pady=14)
        result = {}
        ui_q = _queue.Queue()

        def _report_cb(exc, val, tb):
            _updater.log_exception("helper.callback", exc, val, tb)

        root.report_callback_exception = _report_cb

        def progress(percent, text):
            ui_q.put(("progress", percent, text))

        def poll():
            try:
                while True:
                    msg = ui_q.get_nowait()
                    if msg[0] == "progress":
                        bar.config(value=msg[1])
                        status.config(text=f"{msg[2]} {msg[1]}%")
                    elif msg[0] == "done":
                        delay = 0 if msg[1] == 2 else (600 if msg[1] == 0 else 1200)
                        root.after(delay, root.destroy)
                        return
            except _queue.Empty:
                pass
            root.after(50, poll)

        def work():
            _updater.log(f"도우미 작업 스레드 진입 pid={os.getpid()}")
            try:
                result["rc"] = _updater.apply_update_cli(
                    sys.argv[1:], progress=progress)
            except BaseException:
                _updater.log_exception("helper.work")
                result["rc"] = 1
            ui_q.put(("done", result.get("rc", 1)))

        root.after(50, poll)
        root.after(60, lambda: _threading.Thread(
            target=work, daemon=True, name="update-helper").start())
        _updater.log(f"도우미 메인루프 진입 pid={os.getpid()}")
        root.mainloop()
        _updater.log(f"도우미 메인루프 반환 pid={os.getpid()} rc={result.get('rc')}")
        return result.get("rc", 1)

    try:
        _hrc = _run_helper_with_progress()
        _EXIT_REASON = f"helper_rc:{_hrc}"
        raise SystemExit(_hrc)
    except SystemExit:
        raise
    except Exception:
        # 진행 창을 못 띄워도 오류를 기록한 뒤 교체 자체는 진행한다.
        _updater.log_exception("helper.gui")
        _hrc = _updater.apply_update_cli(sys.argv[1:])
        _EXIT_REASON = f"helper_headless_rc:{_hrc}"
        raise SystemExit(_hrc)

import queue

# OCR 모듈은 함수 안이 아니라 모듈 맨 위에서 불러온다.
# 함수 안 지역 import만 있으면 PyInstaller 수집에서 빠질 수 있어
# 실기기에서 'mss, Pillow 설치 필요' 오류가 났다(build-47/48).
# 실패해도 창은 뜨게 하고, 실제 예외를 그대로 화면·로그에 남긴다.
try:
    import mss
    import pytesseract
    from PIL import Image, ImageFilter, ImageOps, ImageStat
    _OCR_IMPORT_ERROR = None
except Exception as _ocr_exc:  # 번들 누락·DLL 오류 등
    mss = None
    pytesseract = None
    Image = ImageFilter = ImageOps = ImageStat = None
    _OCR_IMPORT_ERROR = _ocr_exc

try:
    # 화면 배율(125%·150%)에서도 캡처 좌표와 배지 좌표가 어긋나지 않게
    # 프로세스를 DPI 인식 상태로 만든다 (Windows 전용, 실패해도 무시).
    import ctypes as _ctypes
    _ctypes.windll.shcore.SetProcessDpiAwareness(2)
except Exception:
    pass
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

# ---- 디자인 색상 (TFT 카드 느낌의 다크 네이비 + 골드) ----
# 계산식·수치는 건드리지 않고 겉모습만 꾸미는 값들이다.
UI_BG = "#0b1220"        # 팝업 바탕
UI_PANEL = "#111a2e"     # 안쪽 패널
UI_TEXT = "#e8eefc"      # 기본 글자
UI_MUTED = "#9fb0cc"     # 흐린 글자
UI_GOLD = "#c8aa6e"      # 골드 강조선
UI_GOLD_BRIGHT = "#ffd166"  # 추천 표시
UI_GREEN = "#4ade80"     # 이득
UI_RED = "#f87171"       # 손해 (마이너스 표시)
UI_FONT = "Malgun Gothic"
POPUP_WIDTH = 312        # 오른쪽 증강 카드를 가리지 않는 선에서 조금 키운 크기
POPUP_HEIGHT = 408
POPUP_COLLAPSED_HEIGHT = 40


class PatchWindow(tk.Tk):
    """실행 처음 패치 확인 창. 오버레이/OCR보다 먼저 뜬다."""

    def __init__(self):
        super().__init__()
        self.title("TFT 증강 가치 패치 확인")
        self.attributes("-topmost", True)
        self.configure(bg=UI_BG)
        self.resizable(False, False)
        w, h = 380, 150
        x = max(0, (self.winfo_screenwidth() - w) // 2)
        y = max(0, (self.winfo_screenheight() - h) // 3)
        self.geometry(f"{w}x{h}+{x}+{y}")
        self.status = tk.Label(
            self, text=f"현재 {updater.current_version()} · 패치 확인 중…",
            bg=UI_BG, fg=UI_TEXT, font=(UI_FONT, 11, "bold"),
            anchor="w")
        self.status.pack(fill="x", padx=16, pady=(16, 4))
        self.detail = tk.Label(
            self, text=updater.exe_path(), bg=UI_BG, fg=UI_MUTED,
            font=(UI_FONT, 8), anchor="w", wraplength=348,
            justify="left")
        self.detail.pack(fill="x", padx=16)
        self.progress = ttk.Progressbar(
            self, orient="horizontal", mode="determinate", maximum=100)
        self.progress.pack(fill="x", padx=16, pady=14)
        self.result = None
        self.should_exit = False
        self._ui_queue = queue.Queue()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(50, self._poll_ui_queue)
        self.after(60, lambda: threading.Thread(
            target=self._work_safe, daemon=True, name="patch-check").start())

    def report_callback_exception(self, exc, val, tb):
        updater.log_exception("PatchWindow.callback", exc, val, tb)

    def _on_close(self):
        self.result = self.result or "패치 확인 창 닫음"
        self.should_exit = False
        self.destroy()

    def _poll_ui_queue(self):
        try:
            while True:
                item = self._ui_queue.get_nowait()
                if item[0] == "set":
                    self.status.config(text=item[1])
                    if item[2] is not None:
                        self.progress.config(value=item[2])
                elif item[0] == "finish":
                    self.result = item[1]
                    self.should_exit = item[2]
                    self.destroy()
                    return
        except queue.Empty:
            pass
        self.after(50, self._poll_ui_queue)

    def _set(self, text, percent=None):
        self._ui_queue.put(("set", text, percent))

    def _finish(self, result, should_exit=False):
        self._ui_queue.put(("finish", result, should_exit))

    def _work_safe(self):
        try:
            self._work()
        except BaseException as e:
            updater.log_exception("PatchWindow.work")
            self._finish(f"패치 확인 중 오류, 기존 버전 실행: {e}")

    def _work(self):
        # 확인은 짧게 끊는다. 네트워크가 느리면 기존 버전으로
        # 바로 실행하고, 실패 이유는 화면과 로그에 남긴다.
        release = updater.check_release(timeout=updater.CHECK_TIMEOUT)
        if release:
            tag = release["tag"]
            if updater.is_update_helper_running():
                msg = f"패치 {tag} 교체가 이미 진행 중입니다 · 잠시 후 다시 실행하세요"
                updater.log(msg)
                self._finish(msg)
                return
            # 진행률은 전체 과정 기준이다. 다운로드는 0~60%까지만
            # 차지하고, 검증·교체·재실행이 끝나야 100%가 된다.
            self._set(f"새 패치 {tag} 다운로드 중… 0%", 0)
            try:
                extract_dir = updater.download_release(
                    release,
                    progress=lambda p: self._set(
                        f"새 패치 {tag} 다운로드 중… {p * 60 // 100}%",
                        p * 60 // 100))
                self._set(f"새 패치 {tag} 검증 완료 · 교체 준비 중… 65%",
                          65)
                self._set(f"새 패치 {tag} 교체 도우미 시작 확인 중… 68%",
                          68)
                if updater.launch_helper(extract_dir, tag):
                    self._finish(f"패치 {tag} 교체 후 다시 실행합니다",
                                 should_exit=True)
                    return
                raise RuntimeError("교체 도우미를 띄우지 못했습니다")
            except Exception as e:
                msg = f"패치 실패, 기존 버전 실행: {e}"
                updater.log(msg)
                self._finish(msg)
                return
        release_error = updater.LAST_ERROR
        changed, msg = updater.check_patch_data(
            timeout=updater.PATCH_DATA_TIMEOUT)
        if changed:
            global cfg, tier_data
            cfg = scoring.load_config()
            tier_data = scoring.load_tier_data()
            self._finish(msg)
        elif release_error:
            self._finish(release_error)
        elif msg:
            self._finish(msg)
        else:
            self._finish(f"최신 버전 {updater.current_version()}")


def run_startup_patch():
    """패치 확인을 먼저 끝낸다. (종료해야 하는지, 상태 문구)"""
    if "--update-failed" in sys.argv:
        tag = sys.argv[sys.argv.index("--update-failed") + 1] \
            if sys.argv.index("--update-failed") + 1 < len(sys.argv) \
            else ""
        msg = f"패치 {tag} 실패, 기존 버전 실행 (다음 실행 때 재시도)"
        updater.log(msg)
        return False, msg
    if "--patched" in sys.argv:
        tag = sys.argv[sys.argv.index("--patched") + 1] \
            if sys.argv.index("--patched") + 1 < len(sys.argv) else ""
        msg = f"패치 {tag} 적용됨"
        updater.log(msg)
        threading.Timer(3, updater.cleanup_stale_updates).start()
        return False, msg
    if "--skip-update" in sys.argv:
        return False, "패치 확인 건너뜀"
    window = PatchWindow()
    window.mainloop()
    return window.should_exit, window.result or "패치 확인 완료"


def _num(value):
    return f"{value:g}"


def _short_component(comp):
    """구성요소 이름을 팝업에 들어갈 짧은 말로 줄인다."""
    label = str(comp.get("label", "")).split(" · ")[0]
    if "상징" in label:
        if comp.get("delay_turns"):
            return f"{comp['delay_turns']}턴 후 상징"
        return "즉시 상징" if "즉시" in label else "상징"
    if "스탯" in label:
        return "스탯"
    if "챔피언" in label:
        return "챔피언"
    if "프리즘 증강" in label:
        return "프리즘 증강"
    if "골드 손실" in label or "골드 획득" in label:
        return "골드"
    if "대기석 변환" in label:
        return "대기석 변환"
    if "처치 골드" in label:
        return "처치 골드"
    if "아이템 칸 소모" in label:
        return "아이템 칸 소모"
    if "상징 고점" in label:
        return "상징 고점·왕관 추가"
    if "뒤집개" in label:
        return "뒤집개"
    if "프라이팬" in label:
        return "프라이팬"
    return label.replace("조합 아이템", "조합").replace("(평균값)", "").strip()


def _component_line(breakdown):
    parts = []
    for comp in breakdown:
        label = _short_component(comp)
        value = comp.get("value")
        if value is None:
            parts.append(f"{label} 미확인" if not parts
                         else f"+ {label} 미확인")
        elif not parts:
            parts.append(f"{label} {_num(value)}")
        elif value < 0:
            parts.append(f"- {_num(abs(value))}{label}")
        else:
            parts.append(f"+ {label} {_num(value)}")
    return " ".join(parts)


def _discount_lines(breakdown):
    """계산식을 간단히 한 줄씩 적는다. 추정 계수는 (추정)으로 남긴다."""
    lines = []
    for comp in breakdown:
        for line in comp.get("short_notes", []):
            if line not in lines:
                lines.append(line)
    return lines

def ocr_screen():
    """화면 중앙 영역 캡처 + OCR.

    반환: (글자, 오류, 색상표본, 카드별글자, 진단정보)
    진단정보에는 캡처한 모니터 크기·평균 밝기가 들어간다. 평균이
    0에 가까우면 전체화면이라 캡처가 검게 나온 것이고, 모니터
    크기가 게임 화면과 다르면 엉뚱한 모니터를 잡은 것이다.
    """
    debug = {}
    if _OCR_IMPORT_ERROR is not None:
        # 사용자에게 pip 설치를 시키지 않는다. 번들 결함이면
        # 실제 예외가 보여야 다음 빌드에서 고칠 수 있다.
        return None, f"OCR 모듈 번들 오류: {_OCR_IMPORT_ERROR!r}", [], [], debug
    # exe 옆에 동봉된 Tesseract 우선, 없으면 Windows 기본 설치 경로
    import os
    import sys
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    tess_cmd = None
    for cand in (os.path.join(exe_dir, "tesseract", "tesseract.exe"),
                 r"C:\Program Files\Tesseract-OCR\tesseract.exe",
                 r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe"):
        if os.path.exists(cand):
            tess_cmd = cand
            pytesseract.pytesseract.tesseract_cmd = cand
            tessdata = os.path.join(os.path.dirname(cand), "tessdata")
            if os.path.isdir(tessdata):
                # 옛 환경변수가 남아 있으면 엉뚱한 언어 데이터를
                # 보므로 동봉 폴더로 강제한다.
                os.environ["TESSDATA_PREFIX"] = tessdata
            debug["tessdata"] = tessdata
            debug["kor_traineddata"] = os.path.isfile(
                os.path.join(tessdata, "kor.traineddata"))
            break
    debug["tesseract"] = tess_cmd or "못 찾음"
    region = cfg.get("scan_region", {})
    round_orig = None
    try:
        with mss.mss() as sct:
            # 게임이 주 모니터가 아닌 큰 모니터에 떠 있어도 잡히게
            # 가장 큰 모니터를 캡처한다.
            monitors = sct.monitors[1:] or sct.monitors[:1]
            mon = max(monitors, key=lambda m: m["width"] * m["height"])
            debug["monitor"] = (f"{mon['width']}x{mon['height']}"
                                f"+{mon['left']}+{mon['top']}")
            debug["monitors"] = max(0, len(sct.monitors) - 1)
            box = {
                "left": mon["left"] + int(mon["width"] * region.get("left", 0)),
                "top": mon["top"] + int(mon["height"] * region.get("top", 0)),
                "width": max(1, int(mon["width"] * (region.get("right", 1)
                                                    - region.get("left", 0)))),
                "height": max(1, int(mon["height"] * (region.get("bottom", 1)
                                                      - region.get("top", 0)))),
            }
            shot = sct.grab(box)
            orig = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
            # 라운드 표기(2-1 등)는 scan_region 위쪽(y=0.0~0.09)에 있어
            # orig에서 자르면 음수 좌표(검은 영역)가 되므로 모니터에서
            # 별도로 캡처한다.
            r_left = mon["left"] + int(mon["width"] * 0.42)
            r_top = mon["top"]
            r_width = max(1, int(mon["width"] * 0.16))
            r_height = max(1, int(mon["height"] * 0.09))
            r_shot = sct.grab({
                "left": r_left, "top": r_top,
                "width": r_width, "height": r_height,
            })
            round_orig = Image.frombytes(
                "RGB", r_shot.size, r_shot.bgra, "raw", "BGRX")
    except Exception as e:
        updater.log_exception("ocr_screen.capture")
        return None, f"화면 캡처 실패: {e}", [], [], debug
    debug["capture"] = f"{orig.width}x{orig.height}"
    debug["mean_brightness"] = round(
        ImageStat.Stat(orig.convert("L")).mean[0], 1)
    # 인식이 안 될 때 눈으로 볼 수 있게 마지막 캡처를 남긴다.
    try:
        thumb = orig.copy()
        thumb.thumbnail((960, 960))
        thumb.save(os.path.join(exe_dir, "ocr_debug.jpg"), quality=70)
    except Exception:
        pass
    # 설치 스크립트가 받아 둔 한국어 데이터가 있으면 그 폴더를 사용
    local_tessdata = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "tessdata")
    config = ""
    if os.path.exists(os.path.join(local_tessdata, "kor.traineddata")):
        config = f'--tessdata-dir "{local_tessdata}"'

    def read(img, psm):
        return pytesseract.image_to_string(
            img, lang="kor+eng",
            config=(config + f" --psm {psm}").strip())

    def variants(gray):
        """카드 글자(어두운 바탕·흰 글자·점무늬 배경)용 전처리 변형들.

        점무늬 배경은 이진화하면 잡티가 돼 글자를 뭉갠다. 중간값
        필터로 점을 지운 뒤, 밝은 글자만 남기는 방식과 바탕을
        뒤집는 방식을 함께 읽어 어느 하나라도 제목을 잡게 한다.
        """
        smooth = gray.filter(ImageFilter.MedianFilter(3))
        bright_only = ImageOps.invert(
            smooth.point(lambda p: 255 if p > 170 else 0))
        inverted = ImageOps.invert(smooth).point(
            lambda p: 255 if p > 140 else 0)
        plain_inverted = ImageOps.invert(smooth)
        return bright_only, inverted, plain_inverted

    try:
        # 인식 속도: 예전에는 전체 화면 1회 + 머리글 3회 + 카드마다
        # 8회로 한 번 스캔에 테서랙트 실행이 최대 28회였고, 2.5초
        # 주기 표시와 달리 실제 인식은 그보다 훨씬 오래 걸렸다.
        # 지금은 카드 3장과 머리글을 병렬로 읽고, 변형·위치 이동은
        # 앞 단계에서 못 읽었을 때만 추가로 읽는다. 전체 화면 OCR은
        # 카드 영역에서 아무것도 못 읽었을 때만 fallback으로 쓴다.
        import time as _time
        from concurrent.futures import ThreadPoolExecutor
        _scan_started = _time.time()
        _pass_count = [0]

        def counted_read(img, psm):
            _pass_count[0] += 1
            return read(img, psm)

        extra = []
        card_texts = []
        _rl, _rt = region.get("left", 0), region.get("top", 0)
        _rw = region.get("right", 1) - _rl
        _rh = region.get("bottom", 1) - _rt

        def crop_ratio(x0, y0, x1, y1):
            px0 = max(0, min(orig.width, int(orig.width * (x0 - _rl) / _rw)))
            py0 = max(0, min(orig.height, int(orig.height * (y0 - _rt) / _rh)))
            px1 = max(0, min(orig.width, int(orig.width * (x1 - _rl) / _rw)))
            py1 = max(0, min(orig.height, int(orig.height * (y1 - _rt) / _rh)))
            if px1 <= px0 or py1 <= py0:
                return None
            return orig.crop((px0, py0, px1, py1))

        # Pillow Image는 멀티스레드 동시 crop이 보장되지 않으므로,
        # 스레드 풀에 넘기기 전에 메인 OCR 스레드에서 모든 영역을
        # 독립된 그레이스케일 이미지로 미리 잘라 둔다.
        orig.load()
        header_gray = crop_ratio(0.35, 0.30, 0.65, 0.40)
        header_gray = header_gray.convert("L") if header_gray else None
        round_gray = round_orig.convert("L") if round_orig is not None else None
        card_jobs = []
        for cx in (0.275, 0.500, 0.725):
            body_crop = crop_ratio(cx - 0.105, 0.34, cx + 0.105, 0.74)
            body_gray = body_crop.convert("L") if body_crop else None
            title_grays = []
            for _dx in (0.0, -0.02, 0.02):
                tc = crop_ratio(cx + _dx - 0.12, 0.42,
                                cx + _dx + 0.12, 0.54)
                if tc:
                    title_grays.append(tc.convert("L"))
            card_jobs.append((body_gray, title_grays))

        def read_header():
            if header_gray is None:
                return []
            header = header_gray.resize(
                (header_gray.width * 2, header_gray.height * 2),
                Image.LANCZOS)
            lines = []
            for variant in variants(header):
                t = counted_read(variant, 6).strip()
                if t and t not in lines:
                    lines.append(t)
                if lines:
                    break
            return lines

        def read_card(job):
            body_gray, title_grays = job
            card_lines = []
            if body_gray is not None:
                crop = body_gray.resize(
                    (body_gray.width * 2, body_gray.height * 2),
                    Image.LANCZOS)
                for variant in variants(crop)[:2]:
                    t = counted_read(variant, 6).strip()
                    if t and t not in card_lines:
                        card_lines.append(t)
                    if card_lines and len("".join(card_lines)) >= 20:
                        break
            # 제목 띠: 가운데 위치 한 변형부터 읽고, 못 읽었을 때만
            # 좌우로 옮긴 위치와 다른 변형을 추가로 읽는다. 셋째
            # 카드 제목이 반복해서 안 읽히는 경우를 위한 fallback이다.
            title_lines = []
            for title_gray in title_grays:
                title_crop = title_gray.resize(
                    (title_gray.width * 3, title_gray.height * 3),
                    Image.LANCZOS)
                for variant in variants(title_crop)[:2]:
                    t = counted_read(variant, 7).strip()
                    if t and t not in title_lines:
                        title_lines.append(t)
                    if title_lines:
                        break
                if title_lines:
                    break
            return "\n".join(title_lines + card_lines)

        def read_round():
            if round_gray is None:
                return ""
            strip = round_gray.resize(
                (round_gray.width * 2, round_gray.height * 2),
                Image.LANCZOS)
            return counted_read(variants(strip)[0], 6).strip()

        with ThreadPoolExecutor(max_workers=5) as _pool:
            _header_future = _pool.submit(read_header)
            _round_future = _pool.submit(read_round)
            _card_futures = [_pool.submit(read_card, job)
                             for job in card_jobs]
            header_lines = _header_future.result()
            round_line = _round_future.result()
            card_texts = [f.result() for f in _card_futures]
        if round_line:
            extra.append(round_line)
        if header_lines:
            extra.append("\n".join(header_lines))
        for card_text in card_texts:
            if card_text.strip():
                extra.append(card_text.strip())
        if extra:
            text = "\n".join(extra)
        else:
            img = orig.resize((int(orig.width * 1.5),
                               int(orig.height * 1.5)),
                              Image.LANCZOS).convert("L")
            text = counted_read(img, 6)
        debug["ocr_passes"] = _pass_count[0]
        debug["scan_seconds"] = round(_time.time() - _scan_started, 2)
    except Exception as e:  # Tesseract 실행 파일 없음 등
        return None, f"OCR 실패: {e}", [], [], debug
    # 카드 테두리·아이콘 색상 표본 (등급 판정 보조: 실버 회색/골드 노랑/프리즘 보라 등)
    samples = []
    try:
        for cx in (0.275, 0.500, 0.725):
            for fx, fy in ((cx - 0.075, 0.32), (cx + 0.075, 0.32),
                           (cx, 0.285), (cx - 0.06, 0.70), (cx + 0.06, 0.70)):
                samples.append(orig.getpixel(
                    (min(orig.width - 1,
                         int(orig.width * (fx - _rl) / _rw)),
                     min(orig.height - 1,
                         int(orig.height * (fy - _rt) / _rh)))))
    except Exception:
        samples = []
    return text, None, samples, card_texts, debug


class BadgeOverlay(tk.Toplevel):
    """증강 카드 하단에 붙는 점수 배지 (투명 전체화면 캔버스).

    테두리는 그대로 두고, 배경은 검은색에 투명도를 줘서
    (stipple 점무늬로 약 50%만 칠해) 뒤 화면이 가려지지 않게 한다.
    글자는 겹쳐 그리지 않고 한 번만 그려 또렷하게 보이게 한다.
    추천 배지는 ★추천·점수·가치·메타까지 글자 전체를 금색으로,
    그 외 배지는 이득 초록·손해 빨강으로 표시한다.
    클릭은 게임으로 통과시키고, 후보가 없으면 숨긴다.
    """

    CARD_CENTERS = (0.275, 0.500, 0.725)  # 카드 중심 x (화면 너비 비율)
    BADGE_TOP = 0.832                      # 배지 위쪽 y (화면 높이 비율, 카드 아래로 조금 내림)
    TRANSPARENT = "#ff00ff"

    def __init__(self, master):
        super().__init__(master)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        try:
            self.attributes("-transparentcolor", self.TRANSPARENT)
        except tk.TclError:
            pass
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        self.geometry(f"{sw}x{sh}+0+0")
        self.canvas = tk.Canvas(self, width=sw, height=sh,
                                bg=self.TRANSPARENT, highlightthickness=0)
        self.canvas.pack(fill="both", expand=True)
        self._click_through()
        self._last_badge_sig = None
        self.withdraw()

    def _click_through(self):
        """Windows에서 배지가 마우스 클릭을 가로채지 않게 한다."""
        if os.name != "nt":
            return
        try:
            import ctypes
            from ctypes import wintypes
            user32 = ctypes.windll.user32
            user32.GetParent.argtypes = [wintypes.HWND]
            user32.GetParent.restype = wintypes.HWND
            user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
            user32.GetWindowLongW.restype = wintypes.LONG
            user32.SetWindowLongW.argtypes = [
                wintypes.HWND, ctypes.c_int, wintypes.LONG]
            user32.SetWindowLongW.restype = wintypes.LONG
            hwnd = user32.GetParent(wintypes.HWND(self.winfo_id()))
            if not hwnd:
                hwnd = wintypes.HWND(self.winfo_id())
            if hwnd:
                style = user32.GetWindowLongW(hwnd, -20)
                user32.SetWindowLongW(
                    hwnd, -20, style | 0x80000 | 0x20)  # LAYERED | TRANSPARENT
        except Exception as e:
            updater.log(f"배지 클릭 통과 설정 실패(무시): {e!r}")

    def _rounded_rect(self, x0, y0, x1, y1, r, **kw):
        """둥근 사각형 배지 배경/테두리를 그린다."""
        pts = [x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r,
               x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
               x0, y1, x0, y1 - r, x0, y0 + r, x0, y0]
        return self.canvas.create_polygon(pts, smooth=True, **kw)

    def show_candidates(self, candidates):
        c = self.canvas
        if not candidates:
            self._last_badge_sig = None
            c.delete("all")
            self.withdraw()
            return
        # 같은 후보를 스캔마다 다시 그리면 투명 캔버스에 옛 글자가
        # 겹쳐 남는다(실기기 피냐타 배지 겹침). 바뀔 때만 다시 그린다.
        _sig = tuple((cand.get("name"), cand.get("slot"),
                      cand.get("value"), cand.get("diff"),
                      cand.get("recommended"))
                     for cand in candidates[:3])
        if _sig == self._last_badge_sig:
            try:
                self.deiconify()
                self.lift()
            except tk.TclError as e:
                updater.log(f"배지 창 표시 오류(무시): {e}")
            return
        self._last_badge_sig = _sig
        # 투명 창은 지운 영역이 다시 칠해지지 않아 잔상이 남으므로
        # 숨겼다가 다시 띄워 전체를 새로 그리게 한다.
        try:
            self.withdraw()
        except tk.TclError:
            pass
        c.delete("all")
        # 카드 자리(slot)를 아는 후보는 1~2개만 읽혀도 그 자리에
        # 배지를 붙인다. 자리를 모르거나 이름 미확인인 후보 하나
        # 때문에 아는 카드 배지까지 전부 숨기지 않는다. 자리를
        # 모르는 후보는 3장이 다 확인될 때만 순서대로 붙인다.
        displayable = [(i, c) for i, c in enumerate(candidates[:3])
                       if c.get("slot") is not None
                       or (len(candidates) == 3 and c.get("name"))]
        if not displayable:
            self.withdraw()
            return
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        bh = max(36, int(sh * 0.042))
        centers = cfg.get("badge_center_xs") or self.CARD_CENTERS
        top = int(sh * float(cfg.get("badge_top_y", self.BADGE_TOP)))
        for i, cand in displayable:
            slot = cand.get("slot")
            cx = int(sw * centers[slot if slot is not None else i])
            rec = bool(cand.get("recommended"))
            # 배지에는 증강 이름 없이 점수와 티어만 표시한다.
            # 이름은 오른쪽 팝업에서 확인한다.
            # 문구는 scoring.badge_text가 숫자 diff에서 직접 만든다.
            # diff_label에 '점'을 또 붙이면 '+6.1점점'이 되기 때문이다.
            sub = scoring.badge_text(cand)
            if cand.get("value") is None:
                color = "#c9d4e8"
            else:
                # 배지에는 '이득/손해' 글자 없이 + 또는 - 부호만 표시한다.
                # 마이너스(손해)는 빨간색으로 표시한다.
                color = (UI_GREEN if (cand.get("diff") or 0) > 0
                         else UI_RED)
            if rec:
                # ★추천만 금색이 아니라 점수·가치·메타까지 한 줄 전체를 금색으로
                color = UI_GOLD_BRIGHT
            # 테두리는 그대로 두고, 배경은 검은색에 투명도를 준다.
            # Tk 캔버스는 반투명 채우기를 직접 지원하지 않으므로
            # stipple 점무늬(gray50, 약 50%)로 칠해 뒤 화면이 비쳐 보이게 한다.
            bw = int(sw * 0.175)  # 카드 너비에 맞추고 배지끼리 겹치지 않게
            x0, x1 = cx - bw // 2, cx + bw // 2
            y0, y1 = top, top + bh
            border = UI_GOLD_BRIGHT if rec else "#8ea2c9"
            radius = max(8, bh // 3)
            # 그림자: 살짝 아래로 비껴 그린 옅은 점무늬로 배지가 떠 보이게
            self._rounded_rect(x0, y0 + 3, x1, y1 + 3, radius,
                               fill="#000000", stipple="gray25", outline="")
            # 테두리는 그대로 두고, 배경은 검은색에 투명도를 준다.
            self._rounded_rect(x0, y0, x1, y1, radius,
                               fill="#000000", stipple="gray50",
                               outline=border, width=3 if rec else 2)
            # 안쪽 얇은 선을 한 겹 더 둘러 카드 테두리처럼 보이게 한다.
            self._rounded_rect(x0 + 3, y0 + 3, x1 - 3, y1 - 3,
                               max(6, radius - 3), fill="",
                               outline=UI_GOLD if rec else "#3d4f73",
                               width=1)
            # 글자는 겹쳐 그리지 않고 한 번만 그린다. 배지 너비를
            # 넘으면 글자 크기를 줄여 안에 들어가게 한다.
            font_size = max(12, int(sh * 0.0155))
            while font_size > 10:
                item = c.create_text(cx, top + bh * 0.52, text=sub,
                                     fill=color,
                                     font=(UI_FONT, font_size, "bold"))
                box = c.bbox(item)
                if box and box[2] - box[0] <= bw - 16:
                    break
                c.delete(item)
                font_size -= 1
            else:
                c.create_text(cx, top + bh * 0.52, text=sub, fill=color,
                              font=(UI_FONT, font_size, "bold"))
        try:
            self.deiconify()
            self.lift()
        except tk.TclError as e:
            updater.log(f"배지 창 표시 오류(무시): {e}")

    def hide(self):
        self._last_badge_sig = None
        self.canvas.delete("all")
        try:
            self.withdraw()
        except tk.TclError:
            pass


class App(tk.Tk):
    def __init__(self, startup_status=None):
        self._startup_status = startup_status or "패치 확인 완료"
        super().__init__()
        self.title("TFT 증강·아이템 가치")
        # 오른쪽 위 창은 Windows 제목 표시줄·테두리 없는 프레임리스로
        # 띄워, 창이 하나 더 떠 있는 느낌 없이 카드 하단 배지와 같은
        # 어두운 반투명 배지처럼 보이게 한다. 닫기·이동은 머리글
        # 안의 ✕ 버튼과 드래그로 한다.
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        # 투명도를 조금 높여 게임에 거슬리지 않게 하되 글자는 읽히게 유지
        self.attributes("-alpha", 0.87)
        # 배지와 같은 밝은 테두리를 창 둘레에 둘러 경계를 보이게 한다.
        self.configure(highlightthickness=2,
                       highlightbackground="#8ea2c9",
                       highlightcolor="#8ea2c9")
        self._drag_offset = None
        # 팝업은 오른쪽 위에 띄우되, 오른쪽 증강 카드를 가리지 않는
        # 선에서 312x408로 조금 키운다.
        _w, _h = POPUP_WIDTH, POPUP_HEIGHT
        _x = max(0, self.winfo_screenwidth() - _w - 16)
        self.geometry(f"{_w}x{_h}+{_x}+40")
        self.minsize(_w, POPUP_COLLAPSED_HEIGHT)
        self.maxsize(_w, _h)
        self.resizable(False, False)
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
        self._last_candidates = []
        self._stable_sig = None
        self._pending_sig = None
        self._pending_count = 0
        self._miss_count = 0
        self.configure(bg=UI_BG)
        self._apply_theme()
        self._build()
        self.badges = BadgeOverlay(self)
        # 평상시에는 머리글만 남기고 접어 둔다. 증강 선택 화면에서
        # '펼치기 +'를 누르면 최신 인식 결과까지 그대로 펼쳐진다.
        self.update_idletasks()
        self.toggle_collapse()
        try:
            self.deiconify()
            self.lift()
        except tk.TclError as e:
            updater.log(f"메인 창 표시 오류(무시): {e}")
        self.refresh()
        self.protocol("WM_DELETE_WINDOW", self._on_wm_close)
        self.after(300, self._tick)
        self.after(200, self._poll_queue)
        # 창이 실제로 떴음을 교체 도우미에게 알린다. 신호가 없으면
        # 도우미가 옛 버전으로 롤백해 다시 켠다.
        updater.write_ready_marker()

    def report_callback_exception(self, exc, val, tb):
        updater.log_exception("App.callback", exc, val, tb)
        try:
            self.state_label.config(text="오류(로그 확인)")
        except Exception:
            pass

    def _on_wm_close(self):
        global _EXIT_REASON
        _EXIT_REASON = "WM_DELETE_WINDOW"
        self.destroy()

    def destroy(self):
        global _EXIT_REASON
        if _EXIT_REASON == "unknown":
            _EXIT_REASON = "App.destroy"
        updater.log(f"오버레이 창 닫힘 reason={_EXIT_REASON}")
        super().destroy()

    def _apply_theme(self):
        """팝업을 TFT 카드 느낌의 다크 네이비 + 골드 테마로 꾸민다."""
        style = ttk.Style(self)
        try:
            style.theme_use("clam")  # 색상 지정이 잘 먹히는 기본 테마
        except tk.TclError:
            pass
        style.configure(".", background=UI_BG, foreground=UI_TEXT,
                        font=(UI_FONT, 10), bordercolor="#2a3a5c",
                        focuscolor=UI_GOLD)
        style.configure("TFrame", background=UI_BG)
        style.configure("TLabel", background=UI_BG, foreground=UI_TEXT)
        style.configure("Muted.TLabel", foreground=UI_MUTED, font=(UI_FONT, 9))
        style.configure("Title.TLabel", foreground=UI_TEXT,
                        font=(UI_FONT, 11, "bold"))
        style.configure("Gold.TLabel", foreground=UI_GOLD_BRIGHT,
                        font=(UI_FONT, 11, "bold"))
        style.configure("TRadiobutton", background=UI_BG, foreground=UI_TEXT,
                        indicatorcolor=UI_PANEL)
        style.map("TRadiobutton",
                  background=[("active", UI_PANEL)],
                  foreground=[("selected", UI_GOLD_BRIGHT)])
        style.configure("TCheckbutton", background=UI_BG, foreground=UI_TEXT,
                        indicatorcolor=UI_PANEL)
        style.map("TCheckbutton", background=[("active", UI_PANEL)])
        style.configure("TButton", background=UI_PANEL, foreground=UI_TEXT,
                        bordercolor=UI_GOLD, padding=(4, 1))
        style.map("TButton",
                  background=[("active", "#1b2a4a"), ("pressed", "#24365e")],
                  foreground=[("active", UI_GOLD_BRIGHT)])
        style.configure("TLabelframe", background=UI_BG,
                        bordercolor="#2a3a5c")
        style.configure("TLabelframe.Label", background=UI_BG,
                        foreground=UI_MUTED, font=(UI_FONT, 9))
        style.configure("TEntry", fieldbackground=UI_PANEL,
                        foreground=UI_TEXT, insertcolor=UI_TEXT,
                        bordercolor="#2a3a5c")
        style.configure("Gold.TSeparator", background=UI_GOLD)

    def _build(self):
        # 접기/펼치기 머리글: 접으면 이 줄만 남겨 팝업을 최소화해 둔다.
        # 접기/펼치기 버튼은 머리글 오른쪽 끝에 둔다.
        header = ttk.Frame(self, padding=(8, 4, 4, 2))
        header.pack(fill="x")
        header.columnconfigure(0, weight=1)
        # 접힌 상태에서도 버전과 인식 상태를 볼 수 있게 머리글에 둔다.
        # 버전이 안 보이면 업데이트가 됐는지 확인할 방법이 없고,
        # 오류가 접힌 본문에만 있으면 인식이 왜 안 되는지 알 수 없다.
        title_label = ttk.Label(
            header,
            text=f"◆ TFT 증강 가치 {updater.current_version()}",
            style="Title.TLabel")
        title_label.grid(row=0, column=0, sticky="w")
        self.state_label = ttk.Label(header, text=self._startup_status[:12],
                                     style="Muted.TLabel")
        self.state_label.grid(row=0, column=1, sticky="e", padx=(4, 2))
        self.toggle_btn = ttk.Button(header, text="접기", width=6,
                                     command=self.toggle_collapse)
        self.toggle_btn.grid(row=0, column=2, sticky="e")
        # 프레임리스라 Windows 닫기 버튼이 없으므로 머리글 안에 둔다.
        self.close_btn = ttk.Button(header, text="✕", width=3,
                                    command=self.destroy)
        self.close_btn.grid(row=0, column=3, sticky="e", padx=(2, 0))
        # 제목 표시줄이 없으므로 머리글을 잡고 끌어 창을 옮긴다.
        # 버튼은 각자 클릭을 받으므로 드래그 대상에서 뺀다.
        for widget in (header, title_label, self.state_label):
            widget.bind("<ButtonPress-1>", self._drag_start)
            widget.bind("<B1-Motion>", self._drag_move)
        # 머리글 아래 골드 구분선 (접힌 상태에서도 그대로 남는다)
        ttk.Separator(self, style="Gold.TSeparator").pack(fill="x", padx=8)

        top = ttk.Frame(self, padding=(8, 4, 8, 2))
        top.pack(fill="x")
        basis = tier_data.get("patch_basis", "?")
        ttk.Label(top, text=f"패치 {cfg.get('patch', '?')} · 영상 공식 + "
                            f"메타 티어 {basis} 기준").pack(anchor="w")
        row = ttk.Frame(top)
        row.pack(fill="x", pady=2)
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
        self.avg_label = ttk.Label(top, style="Gold.TLabel")
        self.avg_label.pack(anchor="w", pady=2)

        ctl = ttk.Frame(self, padding=(8, 0))
        ctl.pack(fill="x")
        ttk.Checkbutton(ctl, text=f"자동 인식 ({self.interval:g}초 간격 시작)",
                        variable=self.auto).pack(side="left")
        ttk.Button(ctl, text="지금 인식", command=self.scan_now).pack(side="right")
        self.status = ttk.Label(self, text=self._startup_status,
                                style="Muted.TLabel")
        self.status.pack(anchor="w", padx=8, pady=1)

        self.result = tk.Text(self, height=8, wrap="word",
                              font=(UI_FONT, 10), bg=UI_PANEL, fg=UI_TEXT,
                              insertbackground=UI_TEXT, relief="flat",
                              highlightthickness=1,
                              highlightbackground="#2a3a5c",
                              highlightcolor=UI_GOLD, padx=6, pady=4)
        # 결과 글자 색상: 추천 후보는 이름·점수·가치·메타 줄까지 전부 금색,
        # 그 외 후보의 이득 줄은 초록, 마이너스(손해) 줄은 빨강
        self.result.tag_configure("rec", foreground=UI_GOLD_BRIGHT,
                                  font=(UI_FONT, 10, "bold"))
        self.result.tag_configure("gain", foreground=UI_GREEN)
        self.result.tag_configure("loss", foreground=UI_RED)
        self.result.tag_configure("dim", foreground=UI_MUTED,
                                  font=(UI_FONT, 10))
        self.result.tag_configure("calc", foreground="#f59e0b",
                                  font=(UI_FONT, 10))
        self.result.pack(fill="both", expand=True, padx=6, pady=4)

        manual = ttk.LabelFrame(
            self, text="수동 입력", padding=4)
        manual.pack(fill="x", padx=6, pady=2)
        self.manual_kind = tk.StringVar(value="money")
        for label, value in [("돈", "money"), ("아이템", "item"),
                             ("전투", "combat")]:
            ttk.Radiobutton(manual, text=label, value=value,
                            variable=self.manual_kind).pack(side="left")
        self.manual_value = ttk.Entry(manual, width=6)
        self.manual_value.pack(side="left", padx=4)
        ttk.Button(manual, text="판단", command=self.manual).pack(side="left")
        footer = ttk.Label(self, text=f"실행 파일: {updater.exe_path()}",
                           style="Muted.TLabel")
        footer.pack(anchor="w", padx=6, pady=(0, 2))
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
            self.geometry(
                f"{POPUP_WIDTH}x{POPUP_COLLAPSED_HEIGHT}+{x}+{y}")
            self.toggle_btn.config(text="펼치기")
            self._collapsed = True
            # 팝업을 접어도 카드 하단 배지는 계속 보이게 둔다.
        else:
            for w, info in self._pack_infos:
                info = {k: v for k, v in info.items() if k != "in"}
                w.pack(**info)
            # 접힌 채 드래그로 옮겼으면 펼칠 때도 그 자리를 유지한다.
            self.geometry(
                f"{POPUP_WIDTH}x{POPUP_HEIGHT}"
                f"+{self.winfo_x()}+{self.winfo_y()}")
            self.toggle_btn.config(text="접기")
            self._collapsed = False
            if hasattr(self, "badges") and getattr(self, "_last_candidates", None):
                self.badges.show_candidates(self._last_candidates)

    def _drag_start(self, event):
        """머리글을 잡은 지점을 기억해 드래그 이동을 시작한다."""
        self._drag_offset = (event.x_root - self.winfo_x(),
                             event.y_root - self.winfo_y())

    def _drag_move(self, event):
        """머리글 드래그로 프레임리스 창을 옮긴다 (화면 밖 이탈 방지)."""
        if not self._drag_offset:
            return
        x = event.x_root - self._drag_offset[0]
        y = event.y_root - self._drag_offset[1]
        # 머리글 일부는 화면 안에 남겨 다시 잡을 수 있게 한다.
        x = max(-POPUP_WIDTH + 60,
                min(x, self.winfo_screenwidth() - 60))
        y = max(0, min(y, self.winfo_screenheight()
                       - POPUP_COLLAPSED_HEIGHT))
        self.geometry(f"+{x}+{y}")

    def refresh(self):
        a = scoring.averages(cfg, self.stage.get(), self.tier.get())
        self.avg_label.config(
            text=f"평균: 돈 {a['money_gold']}골드 · 아이템 {a['item_points']}점 "
                 f"· 전투 {a['combat_points']}점")

    def show(self, lines):
        self.result.delete("1.0", "end")
        rec_value_next = False
        for i, line in enumerate(lines):
            # 글자 내용은 그대로 두고 줄 종류에 따라 색상만 입힌다.
            # 추천 후보는 ★추천 이름 줄만이 아니라, 바로 다음 줄의
            # 점수·가치·메타까지 전부 금색으로 표시한다.
            if "★추천" in line:
                tag = "rec"
                rec_value_next = True
            elif rec_value_next and line.strip():
                tag = "rec"
                rec_value_next = False
            elif "(추정)" in line or line.startswith(
                    ("조건 확률:", "덱 적합 할인:", "지연 할인:",
                     "턴 계산:", "한 명 적용:")):
                tag = "calc"
            elif "점 이득" in line:
                tag = "gain"
            elif "점 손해" in line:
                tag = "loss"
            elif line.startswith(("  ※", "  인식 문구", "가치 티어=")):
                tag = "dim"
            else:
                tag = None
            self.result.insert("end", line + ("\n" if i < len(lines) - 1
                                              else ""), tag or ())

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
            try:
                text, err, samples, card_texts, debug = ocr_screen()
            except Exception as e:
                updater.log_exception("App.ocr_worker")
                text, err, samples, card_texts, debug = (
                    None, f"OCR 스레드 오류: {e}", [], [], {})
            self._queue.put(("scan", text, err, stage, tier, samples,
                             card_texts, debug))

        threading.Thread(target=work, daemon=True, name="ocr-worker").start()

    def _poll_queue(self):
        try:
            while True:
                item = self._queue.get_nowait()
                if item[0] == "status":
                    self.status.config(text=item[1])
                    self.state_label.config(text=item[1][:12])
                    continue
                if item[0] == "quit_for_update":
                    # 교체 배치가 기다리고 있다. 메인 스레드에서
                    # 확실히 종료해 exe 잠금을 푼다.
                    global _EXIT_REASON
                    _EXIT_REASON = "quit_for_update"
                    self.destroy()
                    return
                (_tag, text, err, stage, tier, samples,
                 card_texts, debug) = item
                self._scanning = False
                self._handle_scan(text, err, stage, tier, samples,
                                  card_texts, debug)
        except queue.Empty:
            pass
        self.after(200, self._poll_queue)

    def _write_ocr_debug(self, text, err, card_texts, debug, result=None):
        """인식이 안 될 때 원인을 볼 수 있게 마지막 OCR 결과를 남긴다.

        exe 옆 ocr_debug.txt(글자·판정)와 ocr_debug.jpg(캡처 화면)를
        보면 업데이트 여부, 캡처가 검은지, 제목을 읽었는지를 한 번에
        확인할 수 있다.
        """
        try:
            import os
            import sys
            lines = [
                f"time={time.strftime('%Y-%m-%d %H:%M:%S')}",
                f"version={updater.current_version()}",
                f"err={err}",
            ]
            for k, v in (debug or {}).items():
                lines.append(f"{k}={v}")
            if result is not None:
                lines.append(f"choice_screen={result.get('choice_screen')}")
                lines.append("candidates=" + ",".join(
                    str(c.get("name")) for c in result.get("candidates", [])))
                lines.append(f"slot_names={result.get('slot_names')}")
            if result is not None:
                lines.append("candidates_detail=" + ";".join(
                    f"{c.get('name')}/{c.get('tier')}/slot{c.get('slot')}"
                    f"/{c.get('value')}"
                    for c in result.get("candidates", [])))
            lines.append("--- card_texts ---")
            lines.append("\n===\n".join(card_texts or []))
            lines.append("--- full ---")
            lines.append(text or "")
            _dir = os.path.dirname(os.path.abspath(sys.executable))
            with open(os.path.join(_dir, "ocr_debug.txt"), "w",
                      encoding="utf-8") as f:
                f.write("\n".join(lines))
            # 선택 화면인데 3장이 다 안 잡힌 순간은 다음 스캔에
            # 덮이지 않게 이력 파일에 따로 쌓는다.
            _cands = (result or {}).get("candidates", [])
            if result is not None and result.get("choice_screen") and (
                    len(_cands) != 3
                    or any(not c.get("name") for c in _cands)):
                with open(os.path.join(
                        _dir, "ocr_debug_history.txt"), "a",
                        encoding="utf-8") as f:
                    f.write("\n".join(lines) + "\n=====\n")
        except Exception:
            pass

    def _handle_scan(self, text, err, stage, tier, samples=None,
                     card_texts=None, debug=None):
        now = time.strftime("%H:%M:%S")
        if err:
            self._write_ocr_debug(text, err, card_texts, debug)
            self.state_label.config(text="OCR 오류")
            self._miss_count += 1
            if self._miss_count >= 2:
                self.badges.hide()
                self._last_candidates = []
                self._stable_sig = None
            self.status.config(text=f"{now} 인식 불가 — 수동 입력 사용")
            if err != self._last_text:
                self._last_text = err
                self.show([err, "수동 입력으로 판단하세요."])
            return
        result = scoring.analyze_screen_text(
            cfg, tier_data, text, stage=stage, tier=tier,
            color_samples=samples, require_choice_screen=True,
            card_texts=card_texts)
        self._write_ocr_debug(text, err, card_texts, debug, result)
        if result["candidates"]:
            self.state_label.config(
                text=f"후보 {len(result['candidates'])}개 인식")
        elif (debug or {}).get("mean_brightness", 99) < 8:
            self.state_label.config(text="화면 검음(전체화면?)")
        else:
            self.state_label.config(text="후보 못 찾음")
        # 화면에서 스테이지·등급을 읽었으면 표시도 맞춘다
        if result["stage"] != self.stage.get():
            self.stage.set(result["stage"])
        if result["tier"] != self.tier.get():
            self.tier.set(result["tier"])
        self.refresh()
        # 점수 흔들림 방지: 같은 후보 구성이 2회 연속 읽힐 때만
        # 표시를 바꾼다. OCR이 한 번 흔들려도 점수가 바뀌지 않는다.
        _sig = (result["stage"], result["tier"], tuple(
            c.get("name") for c in result["candidates"]))
        _complete = (len(result["candidates"]) == 3 and all(
            c.get("name") and c.get("slot") is not None
            for c in result["candidates"]))
        if result["candidates"] and _sig != self._stable_sig:
            if self._stable_sig is None or _complete:
                # 3장 전부 이름·자리가 확정되면 기다리지 않고 바로
                # 표시한다. 부분 인식일 때만 2회 연속 확인으로 흔들림을 막는다.
                # 첫 인식은 바로 표시한다. OCR이 두 읽기를 번갈아
                # 내놓으면 2회 연속 조건을 영영 못 채워 아무것도
                # 안 뜨는 일이 있었다.
                self._stable_sig = _sig
                self._pending_sig = None
                self._pending_count = 0
            else:
                if _sig == self._pending_sig:
                    self._pending_count += 1
                else:
                    self._pending_sig = _sig
                    self._pending_count = 1
                if self._pending_count < 2:
                    return
                self._stable_sig = _sig
                self._pending_sig = None
                self._pending_count = 0
        if result["candidates"]:
            self._miss_count = 0

        if not result["candidates"] and not result["items"]:
            self._miss_count += 1
            if self._miss_count >= 2:
                self.badges.hide()
                self._last_candidates = []
                self._stable_sig = None
                self._pending_sig = None
                self._pending_count = 0
            self.status.config(
                text=f"{now} 후보·아이템을 못 찾음 (증강 선택/아이템 설명이 "
                     f"뜨면 자동 표시, 인식 정확도 미확인)")
            return
        self.status.config(
            text=f"{now} 후보 {len(result['candidates'])}개 인식 "
                 f"(정확도 미확인, 문구 확인 필요)")
        if (result["candidates"] and self._collapsed and any(
                c.get("slot") is None for c in result["candidates"])
                and len(result["candidates"]) != 3):
            # 배지를 붙일 자리를 모르면 접힌 팝업으로는 아무것도
            # 안 보이므로 팝업을 펼쳐 결과를 보여준다.
            self.toggle_collapse()
        # 카드 하단 배지는 팝업 접힘 여부와 관계없이 계속 표시한다.
        self._last_candidates = result["candidates"]
        self.badges.show_candidates(result["candidates"])

        avg = scoring.averages(cfg, result["stage"], result["tier"])["money_gold"]
        round_no = result.get("round") or 1
        lines = [f"{result['stage']}-{round_no} · "
                 f"{TIER_LABEL.get(result['tier'], result['tier'])} 증강 · "
                 f"기준 {_num(avg)}점"]
        for c in result["candidates"]:
            lines.append("")
            mark = "★추천 " if c["recommended"] else ""
            name = c["name"] or "이름 미확인"
            meta = c["meta_tier"] or "B(추정)"
            lines.append(
                f"{mark}{name} ({TIER_LABEL.get(c.get('tier'), '?')})")
            if c["value"] is None:
                confirmed = c.get("confirmed_value")
                lines.append(
                    f"가치 미확인 (확인분 {_num(confirmed or 0)}점) · "
                    f"메타 {meta}")
                breakdown = c.get("breakdown", [])
                if breakdown:
                    lines.append(_component_line(breakdown))
                    lines.extend(_discount_lines(breakdown))
                continue
            est = "(추정)" if c.get("estimated") else ""
            lines.append(
                f"가치 {_num(c['value'])}점{est} · {c['diff_label']} · "
                f"가치 {c['value_tier'] or 'B(추정)'} · 메타 {meta}")
            breakdown = c.get("breakdown", [])
            if breakdown:
                lines.append(_component_line(breakdown))
                lines.extend(_discount_lines(breakdown))
        if result["items"]:
            lines.append("")
            for it in result["items"]:
                lines.append(
                    f"{it['name']} · 가치 {_num(it['points'])}점 · "
                    f"메타 {it['meta_tier'] or 'B(추정)'}")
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
        self.show([f"가치 {_num(r['value'])}점 · {r['diff_label']} · "
                   f"가치 {scoring.value_tier(cfg, r['ratio']) or 'B(추정)'}"])


def _self_test_ocr():
    """빌드 검증용: OCR 모듈 번들과 동봉 tesseract를 확인한다.

    build.ps1이 exe를 이 옵션으로 실행해 종료 코드로 판정한다.
    번들이 빠진 exe는 릴리스로 나가지 못하게 막는 장치다.
    """
    import os
    if _OCR_IMPORT_ERROR is not None:
        print(f"self-test FAIL import: {_OCR_IMPORT_ERROR!r}")
        return 2
    print(f"self-test import ok mss={getattr(mss, '__version__', '?')} "
          f"Pillow={Image.__name__} pytesseract ok")
    exe_dir = os.path.dirname(os.path.abspath(sys.executable))
    tess = os.path.join(exe_dir, "tesseract", "tesseract.exe")
    if os.path.isdir(os.path.join(exe_dir, "tesseract")):
        kor = os.path.join(exe_dir, "tesseract", "tessdata",
                           "kor.traineddata")
        if not (os.path.isfile(tess) and os.path.isfile(kor)):
            print("self-test FAIL bundled tesseract/kor missing")
            return 3
        print("self-test bundled tesseract ok")
    return 0


def _self_test_e2e_parent(extract_dir, tag):
    """CI E2E 검증 전용: 부모가 종료하지 않는 실제 onefile 트리 재현."""
    if not updater.acquire_single_instance(wait_seconds=10):
        print("e2e parent FAIL: could not acquire single instance")
        return 4
    updater.log(f"E2E 부모 시작 pid={os.getpid()} tag={tag} "
                f"extract={extract_dir}")
    if _FAULT_LOG_FILE is not None:
        faulthandler.dump_traceback_later(10, repeat=True, file=_FAULT_LOG_FILE)
    ok = updater.launch_helper(extract_dir, tag)
    faulthandler.cancel_dump_traceback_later()
    if not ok:
        updater.log("E2E 부모 FAIL: launch_helper returned False")
        return 5
    updater.log(f"E2E 부모 대기 유지 (종료 거부 시뮬레이션) pid={os.getpid()}")
    time.sleep(120)
    updater.log(f"E2E 부모 시간 초과로 자연 종료 pid={os.getpid()}")
    return 6


if __name__ == "__main__":
    if "--self-test-ocr" in sys.argv:
        raise SystemExit(_self_test_ocr())
    if "--self-test-e2e-parent" in sys.argv:
        _ei = sys.argv.index("--self-test-e2e-parent")
        if _ei + 2 >= len(sys.argv):
            raise SystemExit(4)
        _install_crash_hooks("e2e-parent")
        raise SystemExit(_self_test_e2e_parent(
            sys.argv[_ei + 1], sys.argv[_ei + 2]))
    _install_crash_hooks("main")
    updater.log(f"오버레이 시작 pid={os.getpid()} "
                f"args={' '.join(sys.argv[1:]) or '-'}")
    try:
        # 패치 도우미가 다시 켠 경우 옛 프로세스가 아직 종료 중일 수
        # 있어 단일 실행 잠금을 잠깐 기다린다. 안 기다리면 새 버전이
        # '이미 실행 중'으로 조용히 꺼진다.
        _wait = 30 if ("--patched" in sys.argv
                       or "--update-failed" in sys.argv) else 0
        if not updater.acquire_single_instance(wait_seconds=_wait):
            _EXIT_REASON = "single_instance_exists"
            updater.log("이미 실행 중이라 두 번째 실행을 종료합니다")
            raise SystemExit(0)
        _should_exit, _startup_status = run_startup_patch()
        if _should_exit:
            _EXIT_REASON = "handoff_to_update_helper"
            updater.log("교체 도우미 인계를 위해 부모 종료")
            # 부트로더 정리가 늦어져도 재실행된 새 버전이 단일 실행
            # 잠금에 막히지 않게 먼저 놓는다.
            updater.release_single_instance()
            raise SystemExit(0)
        _app = App(_startup_status)
        updater.log(f"오버레이 메인루프 진입 status={_startup_status!r}")
        _app.mainloop()
        if _EXIT_REASON == "unknown":
            _EXIT_REASON = "mainloop_returned"
        updater.log(f"오버레이 메인루프 반환 reason={_EXIT_REASON}")
    except SystemExit as _se:
        if _EXIT_REASON == "unknown":
            _EXIT_REASON = f"SystemExit:{_se.code!r}"
        updater.log(f"오버레이 SystemExit code={_se.code!r} "
                    f"reason={_EXIT_REASON}")
        raise
    except BaseException:
        _EXIT_REASON = "unhandled_main_exception"
        updater.log_exception("main")
        raise
    finally:
        if _FAULT_LOG_FILE is not None:
            try:
                _FAULT_LOG_FILE.flush()
            except Exception:
                pass
