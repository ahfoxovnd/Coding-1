"""빌드 번호.

배포 빌드에서는 build.ps1이 PyInstaller 실행 전에 이 파일을
실제 빌드 번호로 다시 써서 exe 안에 내장한다. 저장소의 기본값은
개발 실행용이며, 배포 exe의 최신 판정은 version.txt가 아니라
내장된 이 값을 기준으로 한다.
"""

BUILD_VERSION = "build-dev"
