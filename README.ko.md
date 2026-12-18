[English](README.md) · [简体中文](README.zh-CN.md) · **한국어**

# apk-reverse 한국어 가이드

Android 앱 개발자와 검토자가 APK 두 버전을 비교하고 분석 환경을 점검하는 데 쓸 수 있는 에이전트 스킬입니다. 본인 소유이거나 검토 권한이 있는 앱에 사용하세요.

## 설치

스킬을 프로젝트에 추가하려면 Node.js와 Python 3.11 이상을 준비하세요.

```sh
npx skills add grapefruit0205/apk-reverse --skill apk-reverse
```

아래 예제는 저장소 루트에서 실행합니다. 스킬만 설치한 경우 설치된 스킬 폴더에서 `scripts/`로 시작하는 경로를 사용하세요. 테스트와 평가 도구는 저장소에 포함됩니다.

## 환경 진단

```sh
python skills/apk-reverse/scripts/doctor.py --share
python skills/apk-reverse/scripts/doctor.py --json
```

공유할 때는 `--share`를 권장합니다. 기기 일련번호, 도구 경로, 원시 출력 없이 도구 유무와 호환성 경고를 JSON으로 보여 줍니다. 상세 진단인 `--json`에는 민감한 정보가 포함될 수 있습니다. 선택 기능에 필요한 도구가 없으면 종료 코드가 3일 수 있습니다.

| 상황 | 조치 |
| --- | --- |
| 도구를 설치했는데 찾지 못함 | 아래 예시처럼 `APKREV_TOOLS`에 실제 설치 폴더를 지정하세요. PATH의 실행 파일이 우선입니다. |
| Java 버전 경고 | `java -version`과 `javac -version`의 주 버전을 비교하고 PATH와 `JAVA_HOME`을 확인하세요. |
| Android SDK 경고 | `ANDROID_HOME`이나 `ANDROID_SDK_ROOT`를 확인하고 같은 빌드 도구 폴더의 `apksigner`와 `zipalign`을 사용하세요. |
| 기기가 여러 대임 | `adb devices`에서 상태가 `device`인 기기를 골라 `doctor.py --device SERIAL` 또는 `preflight.py --serial SERIAL`로 지정하세요. |
| 기기가 offline 또는 unauthorized임 | 연결을 다시 확인하고 본인 기기에서 USB 디버깅 승인 상태를 확인하세요. |
| 기기 연결 없이 진단하고 싶음 | `doctor.py`와 `preflight.py`를 실행하기 전에 환경 변수 `APKREV_NO_DEVICE`를 `1`로 설정하세요. |

Linux와 macOS에서는 폴더를 콜론으로 구분합니다.

```sh
export APKREV_TOOLS="$HOME/Android/Sdk/platform-tools:$HOME/Android/Sdk/build-tools"
```

Windows PowerShell에서는 세미콜론으로 구분합니다.

```powershell
$env:APKREV_TOOLS = "$env:LOCALAPPDATA\Android\Sdk\platform-tools;$env:LOCALAPPDATA\Android\Sdk\build-tools"
```

## 업데이트 전후 비교

`old.apk`와 `new.apk`를 비교하려는 파일 경로로 바꾸세요. 아래 명령은 기존 파일을 덮어쓰지 않습니다.

```sh
python skills/apk-reverse/scripts/apk_diff.py old.apk new.apk --format html --output diff.html
python skills/apk-reverse/scripts/apk_diff.py old.apk new.apk --format markdown --output diff.md
python skills/apk-reverse/scripts/apk_diff.py old.apk new.apk --format json --output diff.json
```

- 파일 내용의 SHA-256을 비교해 추가·삭제·변경 목록을 만들며 네이티브 라이브러리는 별도로 모읍니다.
- AndroidManifest.xml의 해시와 요청 권한 이름의 차이를 확인할 수 있습니다. 해시가 달라도 권한 목록은 같을 수 있습니다.
- 일반 XML은 직접 읽고 바이너리 Manifest는 Android SDK의 `aapt`를 사용합니다. 권한을 확인하지 못한 경우 JSON에 `"status": "partial"`과 `"permissions": null`이 표시됩니다. 이때 권한 변경 여부는 알 수 없습니다.
- 보고서는 앱의 서명 유효성, 설치 가능 여부, 권한의 실제 사용 여부를 판정하지 않습니다.

## 로그 공유 전 점검

```sh
python skills/apk-reverse/scripts/redact.py session.log > filtered.txt
```

보고서와 로그 필터는 토큰, 인증 헤더, 이메일 주소, 국내 휴대전화 번호, 홈 경로 등 흔한 형식을 가립니다. 필터가 모든 개인정보를 찾을 수는 없습니다. 공유할 파일에서 기기 식별자, 사내 주소, 앱 이름과 사용자 데이터가 남았는지 직접 확인하세요. 원본 로그와 APK는 공개 저장소에 올리지 마세요.

## 테스트와 평가

```sh
python -m pip install pytest tiktoken
python -m pytest -q
python check_evals.py
```

[CI 결과](https://github.com/grapefruit0205/apk-reverse/actions/workflows/ci.yml)에서 Linux, Windows, macOS의 실행 결과를 볼 수 있습니다. `skipped`는 실행하지 않은 항목이고 `xfailed`는 알려진 실패입니다.

`check_evals.py`는 평가 문항과 참조 파일을 검증합니다. 실제 응답에 대한 채점 파일이 준비되면 `python check_evals.py --results ITERATION`으로 스킬 사용 전후 점수를 집계하세요. [평가 파일 형식](tests/README.md#evaluation-checks)을 참고하세요.
