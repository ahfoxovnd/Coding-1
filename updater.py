"""자동 업데이트: 켤 때 GitHub Release 새 버전을 확인해 스스로 받아 바꾼다.

- 프로그램 버전: exe 옆 version.txt (빌드 때 워크플로가 기록, 없으면 build-2)
- 새 버전이면 Release zip을 받아 풀고, 도우미 배치 파일이 이 프로그램을
  종료한 뒤 exe·tesseract를 덮어쓰고 다시 실행한다. 사용자는 zip을 다시
  받을 필요가 없다.
- 패치 수치·티어 데이터(patch_data.json)는 브랜치에서 따로 확인해,
  data_version이 더 크면 exe 옆 파일만 교체한다 (exe 재빌드 불필요).
네트워크가 안 되면 조용히 넘어간다.
"""
import json
import os
import re
import subprocess
import sys
import urllib.request
import zipfile

REPO = "ahfoxovnd/Coding-1"
BRANCH = "tft-augment-overlay-build"
RELEASE_API = f"https://api.github.com/repos/{REPO}/releases/latest"
PATCH_DATA_URL = (f"https://raw.githubusercontent.com/{REPO}/{BRANCH}"
                  "/patch_data.json")
DEFAULT_VERSION = "build-2"
TIMEOUT = 15


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def current_version():
    try:
        with open(os.path.join(app_dir(), "version.txt"),
                  encoding="utf-8") as f:
            return f.read().strip() or DEFAULT_VERSION
    except OSError:
        return DEFAULT_VERSION


def _num(tag):
    m = re.search(r"(\d+)\s*$", str(tag or ""))
    return int(m.group(1)) if m else -1


def _get_json(url):
    req = urllib.request.Request(url, headers={
        "User-Agent": "TFT-Augment-Overlay",
        "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:
        return json.load(r)


LAST_ERROR = None


def check_patch_data():
    """patch_data.json만 새것이면 exe 옆 파일 교체. (바뀜 여부, 메시지)"""
    global LAST_ERROR
    try:
        remote = _get_json(PATCH_DATA_URL)
    except Exception as e:
        LAST_ERROR = f"패치 데이터 확인 실패: {e}"
        return False, None
    local_path = os.path.join(app_dir(), "patch_data.json")
    local_ver = -1
    try:
        with open(local_path, encoding="utf-8") as f:
            local_ver = int(json.load(f).get("data_version", -1))
    except Exception:
        pass
    if int(remote.get("data_version", -1)) <= local_ver:
        return False, None
    tmp = local_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(remote, f, ensure_ascii=False, indent=1)
    os.replace(tmp, local_path)
    return True, f"패치 데이터 v{remote['data_version']} 적용됨"


def check_release():
    """새 Release가 있으면 (태그, zip 주소), 없으면 (None, None).

    확인 자체가 실패하면 LAST_ERROR에 이유를 남긴다. 조용히 넘어가면
    사용자는 업데이트된 줄 알고 옛 버전으로 계속 쓰게 된다.
    """
    global LAST_ERROR
    try:
        rel = _get_json(RELEASE_API)
    except Exception as e:
        LAST_ERROR = f"업데이트 확인 실패: {e}"
        return None, None
    tag = rel.get("tag_name", "")
    if _num(tag) <= _num(current_version()):
        return None, None
    for asset in rel.get("assets", []):
        if asset.get("name", "").endswith(".zip"):
            return tag, asset["browser_download_url"]
    return None, None


def apply_bat_lines(tag, extract, base, exe_name, staging):
    """교체 도우미 배치 내용.

    옛 방식(xcopy 한 번, 결과 무시, version.txt 무조건 기록)은 exe가
    아직 잠겨 있으면 교체만 실패하고 버전만 새것으로 올라가, 다음
    실행부터는 업데이트 확인이 새 버전으로 착각해 영영 옛 exe로
    돌았다. robocopy 재시도로 잠금 해제를 기다리고, 교체가 성공한
    뒤에만 version.txt를 쓰며, 실패하면 옛 버전을 다시 켜고
    update_log.txt에 남겨 다음 실행에서 다시 시도하게 한다.
    """
    log = os.path.join(base, "update_log.txt")
    return [
        "@echo off",
        f'echo [%date% %time%] {tag} 교체 시작> "{log}"',
        "timeout /t 2 /nobreak >nul",
        # version.txt는 교체 성공 뒤에만 쓴다 (zip 안 것은 제외)
        f'robocopy "{extract}" "{base}" /e /xf version.txt '
        f'/r:15 /w:1 /njh /njs /ndl /nfl >> "{log}" 2>&1',
        "if errorlevel 8 goto fail",
        f'echo {tag}> "{os.path.join(base, "version.txt")}"',
        f'echo [%date% %time%] {tag} 교체 성공>> "{log}"',
        "goto start",
        ":fail",
        f'echo [%date% %time%] {tag} 교체 실패, 옛 버전 유지>> "{log}"',
        ":start",
        f'start "" "{os.path.join(base, exe_name)}"',
        f'rmdir /s /q "{staging}"',
    ]


def download_and_apply(tag, url):
    """zip을 받아 풀고 도우미 배치로 교체·재실행한다. 성공 시 True.

    호출한 쪽은 이 함수가 True를 반환하면 프로그램을 종료해야 한다
    (실행 중인 exe는 덮어쓸 수 없어 도우미가 종료를 기다린다).
    """
    base = app_dir()
    staging = os.path.join(base, "_update")
    os.makedirs(staging, exist_ok=True)
    zip_path = os.path.join(staging, "update.zip")
    req = urllib.request.Request(url, headers={
        "User-Agent": "TFT-Augment-Overlay"})
    with urllib.request.urlopen(req, timeout=120) as r, \
            open(zip_path, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            f.write(chunk)
    extract = os.path.join(staging, "files")
    with zipfile.ZipFile(zip_path) as z:
        z.extractall(extract)
    exe_name = os.path.basename(sys.executable) \
        if getattr(sys, "frozen", False) else "TFT-Augment-Overlay.exe"
    bat = os.path.join(staging, "apply_update.bat")
    lines = apply_bat_lines(tag, extract, base, exe_name, staging)
    with open(bat, "w", encoding="cp949", errors="replace") as f:
        f.write("\r\n".join(lines) + "\r\n")
    subprocess.Popen(["cmd", "/c", bat],
                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    return True
