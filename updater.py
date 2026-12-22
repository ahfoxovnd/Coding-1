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
import time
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
    """패치 결과를 update_log.txt에 남긴다. 실패해도 실행을 막지 않는다."""
    try:
        path = os.path.join(base or app_dir(), "update_log.txt")
        stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"[{stamp}] current={current_version(base)} "
                    f"exe={exe_path()} {message}\n")
    except Exception:
        pass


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


def acquire_single_instance(wait_seconds=0):
    """Windows에서 오버레이가 두 개 떠서 패치 교체를 막지 않게 한다.

    wait_seconds가 있으면 옛 프로세스가 종료하며 잠금을 놓을
    때까지 기다린다(패치 뒤 재실행용).
    """
    global _MUTEX_HANDLE
    if os.name != "nt":
        return True
    try:
        import ctypes
        kernel32 = ctypes.windll.kernel32
        deadline = time.time() + max(0, wait_seconds)
        while True:
            handle = kernel32.CreateMutexW(
                None, False, "TFT-Augment-Overlay-single-instance")
            if not handle:
                return True
            # ERROR_ALREADY_EXISTS = 183
            if kernel32.GetLastError() != 183:
                _MUTEX_HANDLE = handle
                return True
            kernel32.CloseHandle(handle)
            if time.time() >= deadline:
                return False
            time.sleep(0.5)
    except Exception:
        return True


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
    """내려받은 새 exe를 교체 도우미로 띄운다.

    배치 파일 인코딩·백신 차단을 피하고, 교체 로직도 새 버전
    코드로 실행하기 위해서다. 호출한 쪽은 True면 바로 종료해야
    도우미가 잠금 해제를 기다렸다가 교체할 수 있다.
    """
    helper = os.path.join(extract_dir, EXE_NAME)
    if not getattr(sys, "frozen", False) or not os.path.isfile(helper):
        log("교체 도우미를 띄울 수 없습니다 (개발 실행이거나 exe 없음)")
        return False
    args = [helper, "--apply-update",
            "--target-dir", app_dir(),
            "--extract-dir", extract_dir,
            "--tag", tag,
            "--parent-pid", str(os.getpid())]
    subprocess.Popen(args, cwd=extract_dir, env=clean_child_env(),
                     close_fds=True,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    log(f"교체 도우미 시작 latest={tag}")
    return True


def _wait_for_pid(pid, timeout=30):
    if not pid or pid == os.getpid():
        return
    deadline = time.time() + timeout
    if os.name == "nt":
        try:
            import ctypes
            kernel32 = ctypes.windll.kernel32
            # SYNCHRONIZE = 0x00100000
            handle = kernel32.OpenProcess(0x00100000, False, int(pid))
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
        try:
            os.kill(int(pid), 0)
        except (OSError, ValueError):
            return
        time.sleep(0.2)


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
    subprocess.Popen([exe, flag, tag], cwd=target_dir,
                     env=clean_child_env(), close_fds=True,
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def apply_update_cli(argv):
    """새 exe가 교체 도우미로 실행될 때의 진입점."""
    opts = {}
    i = 0
    while i < len(argv):
        if argv[i].startswith("--") and i + 1 < len(argv):
            opts[argv[i][2:]] = argv[i + 1]
            i += 2
        else:
            i += 1
    target_dir = opts.get("target-dir") or app_dir()
    extract_dir = opts.get("extract-dir") or ""
    tag = opts.get("tag") or "unknown"
    parent_pid = int(opts.get("parent-pid") or 0)
    log(f"교체 시작 latest={tag}", base=target_dir)
    try:
        _wait_for_pid(parent_pid)
        _wait_unlocked(os.path.join(target_dir, EXE_NAME))
        apply_update_files(target_dir, extract_dir, tag)
    except Exception as e:
        log(f"교체 실패, 옛 버전 유지 latest={tag}: {e}",
            base=target_dir)
        try:
            _launch_target(target_dir, "--update-failed", tag)
        except Exception as launch_error:
            log(f"옛 버전 재실행 실패: {launch_error}", base=target_dir)
        return 1
    log(f"교체 성공 latest={tag}", base=target_dir)
    _launch_target(target_dir, "--patched", tag)
    return 0


def cleanup_stale_updates():
    """교체 뒤 남은 _update 폴더를 지운다 (도우미 종료 뒤 호출)."""
    staging_root = os.path.join(app_dir(), "_update")
    if os.path.isdir(staging_root):
        shutil.rmtree(staging_root, ignore_errors=True)
