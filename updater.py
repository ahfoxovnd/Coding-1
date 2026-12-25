"""실행 처음 패치 확인과 자동 교체.

게임 런처처럼 오버레이/OCR을 시작하기 전에 최신 릴리스를 확인한다.
- 현재 빌드는 exe 안에 내장된 build_info.BUILD_VERSION이 기준이다.
  version.txt는 표시용 기록일 뿐이라, 옛 업데이터가 version.txt만
  최신으로 잘못 적어 둔 설치본도 새 패처가 한 번 들어가면 다음부터
  실제 exe 기준으로 다시 패치를 받는다.
- Release zip은 GitHub 자산 digest(SHA-256)로 검증한 뒤에만 푼다.
- 교체는 내려받은 새 exe가 --apply-update 도우미로 실행돼 맡는다.
  본 exe 종료와 파일 잠금 해제를 기다리고, 백업 후 교체하며,
  실패하면 옛 파일로 되돌리고 옛 버전을 다시 켠다.
- 확인·다운로드·교체 결과는 update_log.txt에 매번 남긴다.
네트워크가 안 되면 기존 버전으로 실행하고 다음 실행 때 다시 시도한다.
"""
import hashlib
import json
import os
import re
import shutil
import ssl
import subprocess
import sys
import threading
import time
import traceback
import urllib.error
import urllib.request
import zipfile
from datetime import datetime

try:
    from build_info import BUILD_VERSION
except Exception:  # 개발 환경에서 build_info가 없을 때
    BUILD_VERSION = "build-dev"

REPO = "ahfoxovnd/Coding-1"
BRANCH = "tft-augment-overlay-build"
RELEASE_API = f"https://api.github.com/repos/{REPO}/releases/latest"
PATCH_DATA_URL = (f"https://raw.githubusercontent.com/{REPO}/{BRANCH}"
                  "/patch_data.json")
EXE_NAME = "TFT-Augment-Overlay.exe"
CHECK_TIMEOUT = 8
PATCH_DATA_TIMEOUT = 5
CHECK_ATTEMPTS = 3
DOWNLOAD_TIMEOUT = 120
LAST_ERROR = None
_MUTEX_HANDLE = None
_HELPER_MUTEX_HANDLE = None
_LAST_APPLY_BACKUP = None
_LOG_BASE_OVERRIDE = None
_KERNEL32_CACHE = None
MUTEX_NAME = "TFT-Augment-Overlay-single-instance"
HELPER_MUTEX_NAME = "TFT-Augment-Overlay-update-helper"
STATUS_DIR_NAME = "_update_status"
HELPER_START_TIMEOUT = 25
READY_TIMEOUT = 60
_SYNCHRONIZE = 0x00100000
_PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
_TH32CS_SNAPPROCESS = 0x2
_ERROR_ALREADY_EXISTS = 183
_ERROR_ACCESS_DENIED = 5
_WAIT_TIMEOUT = 0x102


def _win32_kernel32():
    """64비트 Windows에서 안전한 argtypes/restype가 지정된 kernel32 반환."""
    global _KERNEL32_CACHE
    if os.name != "nt":
        return None
    if _KERNEL32_CACHE is not None:
        return _KERNEL32_CACHE
    import ctypes
    from ctypes import wintypes
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL,
                                 wintypes.LPCWSTR]
    k32.CreateMutexW.restype = wintypes.HANDLE
    k32.OpenMutexW.argtypes = [wintypes.DWORD, wintypes.BOOL,
                               wintypes.LPCWSTR]
    k32.OpenMutexW.restype = wintypes.HANDLE
    k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    k32.WaitForSingleObject.restype = wintypes.DWORD
    k32.CloseHandle.argtypes = [wintypes.HANDLE]
    k32.CloseHandle.restype = wintypes.BOOL
    k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    k32.Process32FirstW.restype = wintypes.BOOL
    k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.c_void_p]
    k32.Process32NextW.restype = wintypes.BOOL
    k32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR,
        ctypes.POINTER(wintypes.DWORD)]
    k32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    _KERNEL32_CACHE = k32
    return k32


def set_log_base(base):
    """도우미 프로세스처럼 별도 경로에서 실행될 때 로그 기록 대상 폴더를 고정."""
    global _LOG_BASE_OVERRIDE
    _LOG_BASE_OVERRIDE = os.path.abspath(base) if base else None


def _log_base(base=None):
    return base or _LOG_BASE_OVERRIDE or app_dir()


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def exe_path():
    if getattr(sys, "frozen", False):
        return os.path.abspath(sys.executable)
    return os.path.join(app_dir(), EXE_NAME)


def _num(tag):
    m = re.search(r"(\d+)\s*$", str(tag or ""))
    return int(m.group(1)) if m else -1


def embedded_version():
    return str(BUILD_VERSION or "build-dev")


def current_version(base=None):
    """실제 exe의 빌드. 내장 값이 있으면 version.txt를 보지 않는다."""
    embedded = embedded_version()
    if _num(embedded) >= 0:
        return embedded
    # 개발 실행(build-dev)일 때만 옆 파일로 표시 버전을 정한다.
    try:
        with open(os.path.join(base or app_dir(), "version.txt"),
                  encoding="utf-8") as f:
            return f.read().strip() or embedded
    except OSError:
        return embedded


def log(message, base=None):
    """패치 결과를 update_log.txt에 남긴다. 실패해도 실행을 막지 않는다.

    교체 완료·재실행 완료 기록이 안 남는 일이 있어, 쓸 때마다
    flush·fsync하고 잠깐 잠겼으면 재시도한다.
    """
    path = os.path.join(_log_base(base), "update_log.txt")
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = (f"[{stamp}] current={current_version(base)} "
            f"exe={exe_path()} {message}\n")
    for attempt in range(5):
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(line)
                f.flush()
                os.fsync(f.fileno())
            return
        except Exception:
            time.sleep(0.2 * (attempt + 1))


def crash_log_path(base=None):
    return os.path.join(_log_base(base), "crash_log.txt")


def log_exception(context, exc_type=None, exc_value=None, exc_tb=None,
                  base=None):
    """예외 전체 트레이스백을 crash_log.txt에, 요약 1줄을 update_log.txt에 남긴다."""
    if exc_type is None or exc_value is None:
        exc_type, exc_value, exc_tb = sys.exc_info()
    type_name = getattr(exc_type, "__name__", str(exc_type))
    detail = "".join(traceback.format_exception(
        exc_type, exc_value, exc_tb)) if exc_type else ""
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    thread_name = threading.current_thread().name
    header = (f"\n=== [{stamp}] current={current_version(base)} "
              f"pid={os.getpid()} thread={thread_name} "
              f"context={context} ===\n")
    path = crash_log_path(base)
    for attempt in range(5):
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(header + detail + "\n")
                f.flush()
                os.fsync(f.fileno())
            break
        except Exception:
            time.sleep(0.2 * (attempt + 1))
    log(f"예외 [{context}] thread={thread_name} {type_name}: {exc_value}",
        base=base)


def clean_child_env():
    """자식 exe에 넘길 환경변수에서 PyInstaller 흔적을 지운다.

    onefile exe가 다른 onefile exe(패치 도우미·교체 뒤 재실행)를
    그냥 띄우면 자식이 부모의 _MEI 임시 폴더를 자기 것으로
    착각해 물고 늘어진다. 그러면 부모 부트로더가 임시 폴더를
    못 지워 'Failed to remove temporary directory' 경고창에
    멈추고, exe 파일 잠금이 안 풀려 교체가 실패한다(실기기 확인).
    """
    env = {k: v for k, v in os.environ.items()
           if not k.startswith("_PYI_") and k != "_MEIPASS2"}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def is_update_helper_running():
    """다른 교체 도우미 뮤텍스가 이미 점유돼 있는지 확인한다."""
    if os.name != "nt":
        return False
    try:
        kernel32 = _win32_kernel32()
        handle = kernel32.OpenMutexW(_SYNCHRONIZE, False, HELPER_MUTEX_NAME)
        if not handle:
            return False
        kernel32.CloseHandle(handle)
        return True
    except Exception:
        return False


def acquire_single_instance(wait_seconds=0, name=None):
    """Windows에서 오버레이가 두 개 떠서 패치 교체를 막지 않게 한다.

    wait_seconds가 있으면 옛 프로세스가 종료하며 잠금을 놓을
    때까지 기다린다(패치 뒤 재실행용).
    """
    global _MUTEX_HANDLE, _HELPER_MUTEX_HANDLE
    if os.name != "nt":
        return True
    mutex_name = name or MUTEX_NAME
    try:
        import ctypes
        kernel32 = _win32_kernel32()
        deadline = time.time() + max(0, wait_seconds)
        while True:
            ctypes.set_last_error(0)
            handle = kernel32.CreateMutexW(None, False, mutex_name)
            err = ctypes.get_last_error()
            if not handle:
                return True
            if err != _ERROR_ALREADY_EXISTS:
                if mutex_name == HELPER_MUTEX_NAME:
                    _HELPER_MUTEX_HANDLE = handle
                else:
                    _MUTEX_HANDLE = handle
                return True
            kernel32.CloseHandle(handle)
            if time.time() >= deadline:
                return False
            time.sleep(0.5)
    except Exception:
        return True


def release_single_instance():
    """교체 도우미를 띄운 부모가 종료 전에 단일 실행 잠금을 놓는다.

    부모 부트로더가 임시 폴더 정리 경고 등에 걸려 프로세스가
    남아 있어도, 재실행된 새 버전이 '이미 실행 중'으로 조용히
    꺼지지 않게 하기 위해서다.
    """
    global _MUTEX_HANDLE
    if _MUTEX_HANDLE and os.name == "nt":
        try:
            _win32_kernel32().CloseHandle(_MUTEX_HANDLE)
        except Exception:
            pass
    _MUTEX_HANDLE = None


def wait_single_instance_released(timeout=30):
    """단일 실행 뮤텍스가 사라질 때까지 기다린다(재실행 전 확인)."""
    if os.name != "nt":
        return True
    try:
        kernel32 = _win32_kernel32()
        deadline = time.time() + max(0, timeout)
        while True:
            # OpenMutex는 소유하지 않고 존재 여부만 확인한다.
            handle = kernel32.OpenMutexW(_SYNCHRONIZE, False, MUTEX_NAME)
            if not handle:
                return True
            kernel32.CloseHandle(handle)
            if time.time() >= deadline:
                return False
            time.sleep(0.5)
    except Exception:
        return True


# ---- 상태 신호 파일 -------------------------------------------------
# 부모·도우미·재실행된 오버레이가 서로 살아 있는지 확인하는
# 유일한 통로다. 신호 없이 부모가 먼저 꺼지면 도우미가 시작조차
# 못 했을 때 아무것도 안 뜨는 상태가 된다(실기기 확인).

def _status_path(target_dir, name):
    return os.path.join(target_dir, STATUS_DIR_NAME, name)


def write_status(target_dir, name, data):
    try:
        path = _status_path(target_dir, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        payload = dict(data or {})
        payload.setdefault("pid", os.getpid())
        payload.setdefault("build", current_version(target_dir))
        payload.setdefault("time", datetime.now().isoformat(
            timespec="seconds"))
        tmp = path + f".tmp-{os.getpid()}"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(payload, f, ensure_ascii=False)
        os.replace(tmp, path)
        return True
    except Exception:
        return False


def read_status(target_dir, name):
    try:
        with open(_status_path(target_dir, name), encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else None
    except Exception:
        return None


def clear_status(target_dir, name):
    try:
        os.remove(_status_path(target_dir, name))
    except OSError:
        pass


def wait_status(target_dir, name, timeout, match=None, proc=None):
    """신호 파일을 기다린다. 프로세스가 먼저 죽으면 빨리 포기한다."""
    deadline = time.time() + max(0, timeout)
    dead_since = None
    while True:
        data = read_status(target_dir, name)
        if data and all(data.get(k) == v
                        for k, v in (match or {}).items()):
            return data
        if proc is not None and proc.poll() is not None:
            if dead_since is None:
                dead_since = time.time()
            elif time.time() - dead_since > 3:
                return None
        if time.time() >= deadline:
            return None
        time.sleep(0.2)


def write_ready_marker(base=None):
    """오버레이 창이 실제로 떴음을 도우미에게 알린다."""
    target = base or app_dir()
    flags = [a for a in sys.argv[1:] if a.startswith("--")]
    log(f"오버레이 실행 완료 build={current_version(target)} "
        f"flags={','.join(flags) or '-'}", base=target)
    return write_status(target, "ready.json",
                        {"build": current_version(target),
                         "flags": flags})


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1 << 20)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def verify_sha256(path, expected):
    expected = str(expected or "").strip().lower()
    if expected.startswith("sha256:"):
        expected = expected.split(":", 1)[1]
    if not re.fullmatch(r"[0-9a-f]{64}", expected):
        raise ValueError("SHA-256 검증값이 없어 패치를 거부합니다")
    actual = sha256_file(path)
    if actual != expected:
        raise ValueError(
            f"SHA-256 불일치로 패치를 거부합니다 "
            f"(기대 {expected[:12]}…, 실제 {actual[:12]}…)")
    return actual


def _friendly_error(e):
    """사용자 화면용 짧은 실패 이유. 원문은 로그에만 남긴다."""
    if isinstance(e, urllib.error.HTTPError):
        if e.code in (403, 429):
            return "요청 제한"
        return f"서버 응답 {e.code}"
    reason = getattr(e, "reason", e)
    if isinstance(reason, ssl.SSLError) or "SSL" in str(reason) \
            or "certificate" in str(reason).lower():
        return "보안 연결 실패"
    text = str(reason).lower()
    if "timed out" in text or "timeout" in text:
        return "시간 초과"
    if "getaddrinfo" in text or "name or service" in text \
            or "nodename" in text:
        return "주소 확인 실패"
    if "connection" in text or "refused" in text or "reset" in text:
        return "연결 실패"
    return "네트워크 오류"


def _get_json(url, timeout, attempts=CHECK_ATTEMPTS):
    """짧은 네트워크 흔들림으로 패치 확인이 실패하지 않게 재시도한다.

    build-45에서 확인 제한 3초·재시도 없음이라 한 번만 느려도
    '<urlopen error …>'가 그대로 화면에 떴다.
    """
    last = None
    for i in range(max(1, attempts)):
        req = urllib.request.Request(url, headers={
            "User-Agent": "TFT-Augment-Overlay",
            "Accept": "application/vnd.github+json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.load(r)
        except urllib.error.HTTPError as e:
            last = e
            if e.code not in (403, 429, 500, 502, 503, 504):
                raise
        except Exception as e:
            last = e
        if i + 1 < attempts:
            time.sleep(1 + i)
    raise last


def _latest_tag_via_redirect(timeout=CHECK_TIMEOUT):
    """API가 막혀도 최신 태그만은 릴리스 페이지 이동으로 확인한다."""
    url = f"https://github.com/{REPO}/releases/latest"
    req = urllib.request.Request(url, headers={
        "User-Agent": "TFT-Augment-Overlay"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        final = r.geturl()
    m = re.search(r"/releases/tag/([^/?#]+)", final or "")
    return m.group(1) if m else None


def check_patch_data(timeout=PATCH_DATA_TIMEOUT):
    """patch_data.json만 새것이면 원자적으로 교체. (바뀜 여부, 메시지)"""
    global LAST_ERROR
    try:
        remote = _get_json(PATCH_DATA_URL, timeout)
        if not isinstance(remote, dict) or "data_version" not in remote:
            raise ValueError("패치 데이터 형식이 올바르지 않습니다")
        remote_ver = int(remote["data_version"])
    except Exception as e:
        LAST_ERROR = (f"패치 데이터 확인 실패 ({_friendly_error(e)})"
                      " · 기존 데이터로 실행")
        log(f"{LAST_ERROR} 원문: {e!r}")
        return False, LAST_ERROR
    local_path = os.path.join(app_dir(), "patch_data.json")
    local_ver = -1
    try:
        with open(local_path, encoding="utf-8") as f:
            local_ver = int(json.load(f).get("data_version", -1))
    except Exception:
        pass
    if remote_ver <= local_ver:
        log(f"패치 데이터 최신 v{local_ver}")
        return False, None
    tmp = local_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(remote, f, ensure_ascii=False, indent=1)
    os.replace(tmp, local_path)
    msg = f"패치 데이터 v{remote_ver} 적용됨"
    log(msg)
    return True, msg


def check_release(timeout=CHECK_TIMEOUT):
    """새 Release가 있으면 정보 dict, 없으면 None.

    확인 실패는 LAST_ERROR와 update_log.txt에 남긴다. 조용히
    넘어가면 사용자는 업데이트된 줄 알고 옛 버전으로 계속 쓴다.
    """
    global LAST_ERROR
    LAST_ERROR = None
    try:
        rel = _get_json(RELEASE_API, timeout)
    except Exception as e:
        # API 확인이 실패해도 최신 태그가 현재와 같으면 실패로
        # 표시하지 않는다. 새 버전이면 SHA-256 검증값이 필요해
        # API를 한 번 더 시도하고, 그래도 안 되면 다음 실행에 맡긴다.
        try:
            tag = _latest_tag_via_redirect(timeout)
        except Exception:
            tag = None
        if tag and _num(tag) <= _num(current_version()):
            log(f"최신 버전 확인 (대체 경로) latest={tag}")
            return None
        if tag:
            try:
                rel = _get_json(RELEASE_API, timeout, attempts=2)
            except Exception as e2:
                LAST_ERROR = (f"새 패치 {tag} 확인 실패 "
                              f"({_friendly_error(e2)})"
                              " · 다음 실행 때 재시도")
                log(f"{LAST_ERROR} 원문: {e2!r}")
                return None
        else:
            LAST_ERROR = (f"패치 확인 실패 ({_friendly_error(e)})"
                          " · 기존 버전 실행, 다음 실행 때 재시도")
            log(f"{LAST_ERROR} 원문: {e!r}")
            return None
    tag = str(rel.get("tag_name", ""))
    current = current_version()
    if _num(tag) <= _num(current):
        log(f"최신 버전 확인 latest={tag or '미확인'}")
        return None
    for asset in rel.get("assets", []):
        if asset.get("name") == "TFT-Augment-Overlay.zip":
            info = {
                "tag": tag,
                "url": asset.get("browser_download_url"),
                "digest": asset.get("digest"),
                "size": asset.get("size"),
            }
            if not info["url"] or not info["digest"]:
                LAST_ERROR = "패치 파일 주소나 SHA-256이 없어 거부합니다"
                log(LAST_ERROR)
                return None
            log(f"새 패치 발견 latest={tag}")
            return info
    LAST_ERROR = "릴리스에서 패치 zip을 찾지 못했습니다"
    log(LAST_ERROR)
    return None


def _safe_extract(zip_path, extract_dir):
    os.makedirs(extract_dir, exist_ok=True)
    root = os.path.abspath(extract_dir)
    with zipfile.ZipFile(zip_path) as z:
        for member in z.infolist():
            target = os.path.abspath(os.path.join(root, member.filename))
            if target != root and not target.startswith(root + os.sep):
                raise ValueError(f"zip 경로가 올바르지 않습니다: "
                                 f"{member.filename}")
        z.extractall(root)


def _read_manifest(folder):
    try:
        with open(os.path.join(folder, "manifest.json"),
                  encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _verify_package(extract_dir, tag):
    exe = os.path.join(extract_dir, EXE_NAME)
    if not os.path.isfile(exe):
        raise ValueError("패치 zip에 실행 파일이 없습니다")
    manifest = _read_manifest(extract_dir)
    if manifest:
        if manifest.get("build") not in (None, tag):
            raise ValueError("패치 매니페스트 빌드가 릴리스와 다릅니다")
        if manifest.get("exe_sha256"):
            verify_sha256(exe, manifest["exe_sha256"])
        patch_data = os.path.join(extract_dir, "patch_data.json")
        if manifest.get("patch_data_sha256") and os.path.isfile(patch_data):
            verify_sha256(patch_data, manifest["patch_data_sha256"])
    return manifest


def download_release(release, progress=None):
    """zip을 받아 SHA-256 검증 후 풀어 둔 폴더를 돌려준다."""
    tag = release["tag"]
    staging = os.path.join(
        app_dir(), "_update", f"{tag}-{os.getpid()}")
    extract_dir = os.path.join(staging, "files")
    if os.path.isdir(staging):
        shutil.rmtree(staging, ignore_errors=True)
    os.makedirs(extract_dir, exist_ok=True)
    zip_path = os.path.join(staging, "update.zip")
    req = urllib.request.Request(release["url"], headers={
        "User-Agent": "TFT-Augment-Overlay"})
    total = int(release.get("size") or 0)
    done = 0
    log(f"패치 다운로드 시작 latest={tag}")
    with urllib.request.urlopen(req, timeout=DOWNLOAD_TIMEOUT) as r, \
            open(zip_path, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
            done += len(chunk)
            if progress and total:
                progress(min(100, int(done * 100 / total)))
    verify_sha256(zip_path, release.get("digest"))
    log(f"패치 zip SHA-256 검증 완료 latest={tag}")
    _safe_extract(zip_path, extract_dir)
    _verify_package(extract_dir, tag)
    log(f"패치 패키지 검증 완료 latest={tag}")
    return extract_dir


def launch_helper(extract_dir, tag):
    """내려받은 새 exe를 교체 도우미로 띄우고 시작 신호를 확인한다.

    배치 파일 인코딩·백신 차단을 피하고, 교체 로직도 새 버전
    코드로 실행하기 위해서다. 도우미가 시작 신호를 보내기 전에는
    부모가 종료하면 안 된다. 도우미가 시작조차 못 했는데 부모만
    꺼지면 아무것도 안 뜨고, 다시 누를 때마다 다운로드·도우미
    시작만 반복되는 루프가 된다(실기기 update_log 확인).
    신호가 없으면 취소 신호를 남기고 False를 돌려줘 부모가
    옛 버전으로 계속 실행하게 한다.
    """
    helper = os.path.join(extract_dir, EXE_NAME)
    if not getattr(sys, "frozen", False) or not os.path.isfile(helper):
        log("교체 도우미를 띄울 수 없습니다 (개발 실행이거나 exe 없음)")
        return False
    target_dir = app_dir()
    if is_update_helper_running():
        log(f"이미 교체 도우미가 실행 중이라 중복 실행 생략 latest={tag}",
            base=target_dir)
        return False
    token = f"{os.getpid()}-{int(time.time() * 1000)}"
    for name in ("helper-started.json", "cancel.json", "ready.json"):
        clear_status(target_dir, name)
    args = [helper, "--apply-update",
            "--target-dir", target_dir,
            "--extract-dir", extract_dir,
            "--tag", tag,
            "--parent-pid", str(os.getpid()),
            "--update-token", token]
    creationflags = (getattr(subprocess, "CREATE_NO_WINDOW", 0)
                     | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    proc = subprocess.Popen(args, cwd=extract_dir, env=clean_child_env(),
                            close_fds=True, creationflags=creationflags)
    log(f"교체 도우미 시작 latest={tag} helper_pid={proc.pid}",
        base=target_dir)
    started = wait_status(target_dir, "helper-started.json",
                          HELPER_START_TIMEOUT,
                          match={"token": token, "tag": tag}, proc=proc)
    if started:
        log(f"교체 도우미 시작 확인 latest={tag}", base=target_dir)
        return True
    write_status(target_dir, "cancel.json",
                 {"token": token, "tag": tag})
    log(f"교체 도우미 시작 신호 없음 latest={tag} "
        f"helper_exit={proc.poll()} · 옛 버전으로 실행", base=target_dir)
    return False


def _is_pid_alive(pid):
    """PID가 현재 살아 있는지 확인한다 (Windows/POSIX 공통)."""
    if not pid or int(pid) <= 0:
        return False
    pid = int(pid)
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = _win32_kernel32()
            ctypes.set_last_error(0)
            handle = kernel32.OpenProcess(_SYNCHRONIZE, False, pid)
            if not handle:
                return ctypes.get_last_error() == _ERROR_ACCESS_DENIED
            try:
                return kernel32.WaitForSingleObject(handle, 0) == _WAIT_TIMEOUT
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return False
    try:
        os.kill(pid, 0)
        return True
    except (OSError, ValueError):
        return False


def _wait_for_pid(pid, timeout=30):
    if not pid or int(pid) == os.getpid():
        return
    deadline = time.time() + timeout
    if os.name == "nt":
        try:
            kernel32 = _win32_kernel32()
            handle = kernel32.OpenProcess(_SYNCHRONIZE, False, int(pid))
            if handle:
                try:
                    kernel32.WaitForSingleObject(
                        handle, int(timeout * 1000))
                finally:
                    kernel32.CloseHandle(handle)
                return
        except Exception:
            pass
    while time.time() < deadline:
        if not _is_pid_alive(pid):
            return
        time.sleep(0.2)


def _process_image_name(pid):
    """Windows에서 pid의 실행 파일 이름. 확인 못 하면 None."""
    if os.name != "nt" or not pid:
        return None
    try:
        import ctypes
        from ctypes import wintypes
        kernel32 = _win32_kernel32()
        handle = kernel32.OpenProcess(
            _PROCESS_QUERY_LIMITED_INFORMATION, False, int(pid))
        if not handle:
            return None
        try:
            buf = ctypes.create_unicode_buffer(32768)
            size = wintypes.DWORD(len(buf))
            if kernel32.QueryFullProcessImageNameW(
                    handle, 0, buf, ctypes.byref(size)):
                return os.path.basename(buf.value)
        finally:
            kernel32.CloseHandle(handle)
    except Exception:
        pass
    return None


def _is_our_exe_name(name):
    return bool(name) and name.lower() == EXE_NAME.lower()


def _parent_pid(pid):
    """Windows Toolhelp 스냅샷으로 부모 pid를 찾는다."""
    if os.name != "nt" or not pid:
        return 0
    try:
        import ctypes
        from ctypes import wintypes

        class PROCESSENTRY32W(ctypes.Structure):
            _fields_ = [("dwSize", wintypes.DWORD),
                        ("cntUsage", wintypes.DWORD),
                        ("th32ProcessID", wintypes.DWORD),
                        ("th32DefaultHeapID", ctypes.POINTER(
                            ctypes.c_ulong)),
                        ("th32ModuleID", wintypes.DWORD),
                        ("cntThreads", wintypes.DWORD),
                        ("th32ParentProcessID", wintypes.DWORD),
                        ("pcPriClassBase", ctypes.c_long),
                        ("dwFlags", wintypes.DWORD),
                        ("szExeFile", wintypes.WCHAR * 260)]

        kernel32 = _win32_kernel32()
        snap = kernel32.CreateToolhelp32Snapshot(_TH32CS_SNAPPROCESS, 0)
        invalid = ctypes.c_void_p(-1).value
        if not snap or snap == invalid:
            return 0
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(entry)
            ok = kernel32.Process32FirstW(snap, ctypes.byref(entry))
            while ok:
                if entry.th32ProcessID == int(pid):
                    return int(entry.th32ParentProcessID)
                ok = kernel32.Process32NextW(snap, ctypes.byref(entry))
        finally:
            kernel32.CloseHandle(snap)
    except Exception:
        pass
    return 0


def _self_protected_pids(parent_pid=0):
    """교체 도우미 자기 자신과 자기 부트로더 PID를 보호 목록으로 반환."""
    my_pid = os.getpid()
    protected = {my_pid}
    my_parent = _parent_pid(my_pid)
    if (my_parent and my_parent != int(parent_pid or 0)
            and _is_our_exe_name(_process_image_name(my_parent))):
        protected.add(my_parent)
    return protected


def _kill_single_process(pid, protected=None, role="process", target_dir=None):
    """우리 exe 단일 PID만 강제 종료한다 (/T 트리 종료 금지).

    onefile 도우미는 부모의 자식 프로세스로 뜰 수 있어 taskkill /T를
    쓰면 도우미 자기 자신까지 함께 죽는다(build-56 실기기 장애 원인).
    """
    pid = int(pid or 0)
    protected = set(protected or _self_protected_pids())
    if not pid or pid in protected:
        if target_dir:
            log(f"단건 종료 건너뜀 role={role} pid={pid} reason=protected",
                base=target_dir)
        return False
    if os.name == "nt":
        img = _process_image_name(pid)
        if not _is_our_exe_name(img):
            if target_dir:
                log(f"단건 종료 건너뜀 role={role} pid={pid} "
                    f"reason=image_mismatch image={img!r}", base=target_dir)
            return False
        if target_dir:
            log(f"단건 강제 종료 시도 role={role} pid={pid} image={img}",
                base=target_dir)
        try:
            res = subprocess.run(
                ["taskkill", "/PID", str(pid), "/F"],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                timeout=15,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            ok = res.returncode == 0
            if target_dir:
                log(f"단건 강제 종료 결과 role={role} pid={pid} "
                    f"ok={ok} rc={res.returncode}", base=target_dir)
            return ok
        except Exception as e:
            if target_dir:
                log(f"단건 강제 종료 예외 role={role} pid={pid} err={e!r}",
                    base=target_dir)
            return False
    try:
        os.kill(pid, 9)
        return True
    except (OSError, ValueError):
        return False


def _ensure_parent_gone(parent_pid, target_dir, tag):
    """부모 종료를 기다리고, 안 끝나면 자기 자신을 제외하고 단건 종료한다."""
    parent_pid = int(parent_pid or 0)
    protected = _self_protected_pids(parent_pid)
    log(f"부모 종료 대기 시작 latest={tag} parent_pid={parent_pid} "
        f"self_pid={os.getpid()} protected={sorted(protected)}",
        base=target_dir)
    if not parent_pid:
        log(f"부모 종료 대기 생략 latest={tag} reason=no_parent_pid",
            base=target_dir)
        return
    # 부모를 종료하기 전에 부모의 부트로더 PID를 먼저 확보한다.
    bootloader = _parent_pid(parent_pid) if os.name == "nt" else 0
    _wait_for_pid(parent_pid, timeout=15)
    parent_alive = _is_pid_alive(parent_pid)
    parent_img = _process_image_name(parent_pid) if parent_alive else None
    boot_alive = _is_pid_alive(bootloader) if bootloader else False
    boot_img = _process_image_name(bootloader) if boot_alive else None
    log(f"부모 종료 대기 결과 latest={tag} parent_pid={parent_pid} "
        f"alive={parent_alive} image={parent_img!r} "
        f"bootloader={bootloader} boot_alive={boot_alive} "
        f"boot_image={boot_img!r}", base=target_dir)
    if not parent_alive and not (boot_alive and _is_our_exe_name(boot_img)):
        return
    log(f"부모 프로세스가 안 끝나 강제 종료 latest={tag} "
        f"parent_pid={parent_pid} bootloader={bootloader}", base=target_dir)
    # 1) 부모 Python 프로세스(parent_pid)만 단건 종료 (/T 절대 금지).
    if parent_alive:
        _kill_single_process(parent_pid, protected=protected,
                             role="parent", target_dir=target_dir)
        _wait_for_pid(parent_pid, timeout=5)
    # 2) 부모 부트로더가 아직 남아 있고 우리 보호 목록 밖이면 단건 종료.
    if bootloader and bootloader not in protected \
            and _is_pid_alive(bootloader):
        _kill_single_process(bootloader, protected=protected,
                             role="bootloader", target_dir=target_dir)
        _wait_for_pid(bootloader, timeout=5)
    log(f"부모 종료 후 대기 완료 latest={tag} parent_pid={parent_pid} "
        f"parent_still_alive={_is_pid_alive(parent_pid)} "
        f"boot_still_alive={_is_pid_alive(bootloader) if bootloader else False}",
        base=target_dir)


def _wait_unlocked(path, timeout=60):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with open(path, "r+b"):
                return
        except FileNotFoundError:
            return
        except OSError:
            time.sleep(0.3)
    raise TimeoutError(f"파일 잠금이 풀리지 않았습니다: {path}")


def _copy_with_retry(src, dst, attempts=100):
    last = None
    for _ in range(attempts):
        try:
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            tmp = dst + ".patch-tmp"
            shutil.copy2(src, tmp)
            os.replace(tmp, dst)
            return
        except OSError as e:
            last = e
            time.sleep(0.3)
    raise last


def _backup_files(target_dir, names):
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = os.path.join(target_dir, "_update_backup", stamp)
    os.makedirs(backup_dir, exist_ok=True)
    backed = []
    for name in names:
        src = os.path.join(target_dir, name)
        if os.path.isfile(src):
            dst = os.path.join(backup_dir, name)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            shutil.copy2(src, dst)
            backed.append(name)
    return backup_dir, backed


def _rollback(target_dir, backup_dir, backed):
    for name in backed:
        src = os.path.join(backup_dir, name)
        dst = os.path.join(target_dir, name)
        if os.path.isfile(src):
            _copy_with_retry(src, dst, attempts=10)


def apply_update_files(target_dir, extract_dir, tag):
    """검증된 패키지를 대상 폴더에 교체한다. 실패하면 롤백한다."""
    manifest = _verify_package(extract_dir, tag)
    local_manifest = _read_manifest(target_dir)
    names = [EXE_NAME, "patch_data.json", "README.md",
             "TFT-Update-Repair.bat", "manifest.json", "version.txt"]
    present = [n for n in names
               if os.path.isfile(os.path.join(extract_dir, n))]
    if EXE_NAME not in present:
        raise ValueError("패치 패키지에 실행 파일이 없습니다")
    backup_dir, backed = _backup_files(target_dir, names)
    tesseract_backup = None
    global _LAST_APPLY_BACKUP
    _LAST_APPLY_BACKUP = {"backup_dir": backup_dir, "backed": backed,
                          "names": names, "tesseract_backup": None}
    try:
        for name in present:
            if name == "version.txt":
                continue  # 성공 뒤에만 기록
            _copy_with_retry(os.path.join(extract_dir, name),
                             os.path.join(target_dir, name))
        # tesseract 구성요소가 같으면 건드리지 않는다. 매번 통째로
        # 교체하면 OCR 파일 잠금과 부분 갱신 위험만 커진다.
        new_tess = os.path.join(extract_dir, "tesseract")
        old_tess = os.path.join(target_dir, "tesseract")
        same_tess = (
            manifest.get("tesseract_sha256")
            and manifest.get("tesseract_sha256")
            == local_manifest.get("tesseract_sha256")
            and os.path.isfile(os.path.join(old_tess, "tesseract.exe")))
        if os.path.isdir(new_tess) and not same_tess:
            staging_tess = os.path.join(target_dir, "tesseract.patch-new")
            if os.path.isdir(staging_tess):
                shutil.rmtree(staging_tess)
            shutil.copytree(new_tess, staging_tess)
            if os.path.isdir(old_tess):
                tesseract_backup = os.path.join(
                    backup_dir, "tesseract")
                _LAST_APPLY_BACKUP["tesseract_backup"] = tesseract_backup
                os.replace(old_tess, tesseract_backup)
            os.replace(staging_tess, old_tess)
        if manifest.get("exe_sha256"):
            verify_sha256(os.path.join(target_dir, EXE_NAME),
                          manifest["exe_sha256"])
        state = {
            "build": tag,
            "installed_at": datetime.now().isoformat(timespec="seconds"),
            "exe": os.path.join(target_dir, EXE_NAME),
        }
        with open(os.path.join(target_dir, "update_state.json"),
                  "w", encoding="utf-8") as f:
            json.dump(state, f, ensure_ascii=False, indent=1)
        with open(os.path.join(target_dir, "version.txt"),
                  "w", encoding="utf-8") as f:
            f.write(tag + "\n")
    except Exception:
        _rollback(target_dir, backup_dir, backed)
        if tesseract_backup and os.path.isdir(tesseract_backup):
            old_tess = os.path.join(target_dir, "tesseract")
            if os.path.isdir(old_tess):
                shutil.rmtree(old_tess, ignore_errors=True)
            os.replace(tesseract_backup, old_tess)
        raise
    return manifest


def _launch_target(target_dir, flag, tag):
    exe = os.path.join(target_dir, EXE_NAME)
    return subprocess.Popen([exe, flag, tag], cwd=target_dir,
                            env=clean_child_env(), close_fds=True,
                            creationflags=getattr(
                                subprocess, "CREATE_NO_WINDOW", 0))


def _launch_and_wait_ready(target_dir, flag, tag, expect_build=None,
                           timeout=READY_TIMEOUT, progress=None):
    """대상을 켜고 오버레이 창이 실제로 떴는지 신호로 확인한다.

    켜자마자 죽거나 신호가 없으면 그 프로세스를 정리하고 False.
    교체 성공을 파일 복사만으로 판단하면 새 exe가 시작에서
    죽어도 아무것도 안 뜨는 상태가 된다.
    """
    clear_status(target_dir, "ready.json")
    wait_single_instance_released(timeout=30)
    proc = _launch_target(target_dir, flag, tag)
    log(f"재실행 시작 flag={flag} latest={tag} pid={proc.pid}",
        base=target_dir)
    match = {"build": expect_build} if expect_build else None
    ready = wait_status(target_dir, "ready.json", timeout,
                        match=match, proc=proc)
    if ready:
        log(f"재실행 완료 flag={flag} build={ready.get('build')}",
            base=target_dir)
        if progress and flag == "--patched":
            progress(100, f"패치 {tag} 완료 · 실행 중")
        return True
    log(f"재실행 신호 없음 flag={flag} latest={tag} "
        f"exit={proc.poll()}", base=target_dir)
    if proc.poll() is None:
        _kill_single_process(proc.pid, role="relaunch_timeout",
                             target_dir=target_dir)
    return False


def _relaunch_old(target_dir, tag, progress=None):
    """옛 버전을 다시 켠다. 한 번 실패하면 한 번 더 시도한다."""
    for attempt in (1, 2):
        try:
            if progress:
                progress(92, "기존 버전 다시 실행 중…")
            if _launch_and_wait_ready(target_dir, "--update-failed", tag,
                                      progress=progress):
                return True
        except Exception as e:
            log(f"옛 버전 재실행 실패({attempt}차): {e}",
                base=target_dir)
    return False


def rollback_last_apply(target_dir):
    """준비 신호 확인에 실패한 교체를 백업으로 되돌린다."""
    info = _LAST_APPLY_BACKUP or {}
    backup_dir = info.get("backup_dir")
    if not backup_dir or not os.path.isdir(backup_dir):
        raise RuntimeError("롤백할 백업이 없습니다")
    _wait_unlocked(os.path.join(target_dir, EXE_NAME), timeout=30)
    _rollback(target_dir, backup_dir, info.get("backed") or [])
    for name in info.get("names") or []:
        if name not in (info.get("backed") or []):
            try:
                os.remove(os.path.join(target_dir, name))
            except OSError:
                pass
    try:
        os.remove(os.path.join(target_dir, "update_state.json"))
    except OSError:
        pass
    tesseract_backup = info.get("tesseract_backup")
    if tesseract_backup and os.path.isdir(tesseract_backup):
        old_tess = os.path.join(target_dir, "tesseract")
        if os.path.isdir(old_tess):
            shutil.rmtree(old_tess, ignore_errors=True)
        os.replace(tesseract_backup, old_tess)


def apply_update_cli(argv, progress=None):
    try:
        return _apply_update_cli(argv, progress=progress)
    finally:
        # 도우미 뮤텍스를 놓지 않으면 같은 프로세스의 다음 교체
        # 시도(CI 테스트 포함)가 이미 실행 중으로 막힌다.
        global _HELPER_MUTEX_HANDLE
        if _HELPER_MUTEX_HANDLE and os.name == "nt":
            try:
                _win32_kernel32().CloseHandle(_HELPER_MUTEX_HANDLE)
            except Exception:
                pass
        _HELPER_MUTEX_HANDLE = None


def _apply_update_cli(argv, progress=None):
    def _progress(percent, text):
        if progress:
            try:
                progress(percent, text)
            except Exception:
                pass

    """새 exe가 교체 도우미로 실행될 때의 진입점."""
    opts = {}
    i = 0
    while i < len(argv):
        cur = argv[i]
        if cur == "--apply-update":
            i += 1
            continue
        if (cur.startswith("--") and i + 1 < len(argv)
                and not argv[i + 1].startswith("--")):
            opts[cur[2:]] = argv[i + 1]
            i += 2
        else:
            i += 1
    target_dir = opts.get("target-dir") or app_dir()
    extract_dir = opts.get("extract-dir") or ""
    tag = opts.get("tag") or "unknown"
    token = opts.get("update-token") or ""
    parent_pid = int(opts.get("parent-pid") or 0)
    set_log_base(target_dir)
    # 도우미 뮤텍스를 먼저 획득해야 중복 도우미가 실행 중인 첫 도우미의
    # helper-started.json 신호를 덮어쓰지 않는다.
    if not acquire_single_instance(wait_seconds=0,
                                   name=HELPER_MUTEX_NAME):
        log(f"다른 교체 도우미가 이미 실행 중이라 종료 (중복 차단) "
            f"latest={tag} parent_pid={parent_pid} helper_pid={os.getpid()}",
            base=target_dir)
        return 2
    write_status(target_dir, "helper-started.json",
                 {"token": token, "tag": tag, "helper_pid": os.getpid()})
    _progress(70, f"새 패치 {tag} 교체 준비 중…")
    log(f"교체 시작 latest={tag} parent_pid={parent_pid} "
        f"helper_pid={os.getpid()} token={token}", base=target_dir)
    cancel = read_status(target_dir, "cancel.json") or {}
    if token and cancel.get("token") == token:
        log(f"부모가 옛 버전 실행을 택해 교체 취소 latest={tag}",
            base=target_dir)
        return 2
    try:
        _progress(75, f"새 패치 {tag} 교체 중… (기존 프로그램 종료 대기)")
        _ensure_parent_gone(parent_pid, target_dir, tag)
        cancel = read_status(target_dir, "cancel.json") or {}
        if token and cancel.get("token") == token:
            log(f"교체 취소 신호 확인 latest={tag}", base=target_dir)
            return 2
        _wait_unlocked(os.path.join(target_dir, EXE_NAME), timeout=30)
        log(f"파일 잠금 해제 확인 latest={tag}", base=target_dir)
        _progress(85, f"새 패치 {tag} 교체 중…")
        apply_update_files(target_dir, extract_dir, tag)
        _progress(90, f"새 패치 {tag} 교체 완료 · 다시 실행 중…")
    except Exception as e:
        log(f"교체 실패, 옛 버전 유지 latest={tag}: {e}",
            base=target_dir)
        _progress(90, "패치 실패 · 기존 버전 다시 실행 중…")
        _relaunch_old(target_dir, tag, progress=_progress)
        return 1
    log(f"교체 완료 latest={tag}", base=target_dir)
    try:
        if _launch_and_wait_ready(target_dir, "--patched", tag,
                                  expect_build=tag, progress=_progress):
            log(f"패치 완료·재실행 완료 latest={tag}", base=target_dir)
            return 0
    except Exception as e:
        log(f"새 버전 재실행 실패 latest={tag}: {e}", base=target_dir)
    # 새 버전이 실제로 뜨지 않으면 옛 버전으로 되돌려 켠다.
    # 패치 실패가 실행 불가로 이어지면 안 된다.
    try:
        rollback_last_apply(target_dir)
        log(f"새 버전 실행 실패로 옛 버전 롤백 latest={tag}",
            base=target_dir)
    except Exception as e:
        log(f"롤백 실패 latest={tag}: {e}", base=target_dir)
    _progress(92, "기존 버전으로 되돌려 다시 실행 중…")
    _relaunch_old(target_dir, tag, progress=_progress)
    return 1


def cleanup_stale_updates():
    """교체 뒤 남은 _update 폴더를 지운다 (도우미 종료 뒤 호출)."""
    staging_root = os.path.join(app_dir(), "_update")
    if os.path.isdir(staging_root):
        shutil.rmtree(staging_root, ignore_errors=True)
