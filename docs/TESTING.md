# 테스트 규칙

작업 단계마다 전체 테스트를 돌리면 단계 수만큼 대기 시간이 쌓인다. 이 문서는 언제 무엇을 돌리는지 정한다. 테스트의 구성과 실행 방법은 [Development](DEVELOPMENT.md)에 있다.

## 걸리는 시간 (2026-12-23, 개발 PC 기준)

| 실행 | 명령 | 시간 |
|---|---|---|
| 린트 | `ruff check .` | 몇 초 |
| Blender 없는 전체 테스트 | `pytest` (Blender가 `PATH`와 `BLENDER_BIN`에 없을 때) | 약 11초 |
| 테스트 파일 하나 (Blender) | `pytest tests/test_blender_run.py` | 1~3분 |
| Blender 포함 전체 테스트, 하나씩 | `BLENDER_BIN`을 지정하고 `pytest` | 25~28분 |
| Blender 포함 전체 테스트, 워커 4개 | `BLENDER_BIN`을 지정하고 `pytest -n 4 --dist loadfile` | 약 13분 |
| CI (`quality`, `blender` 두 작업) | 푸시하면 자동 실행 | 약 10분 |

## 규칙

### 1. 단계마다: 영향받는 테스트만

한 단계(커밋 하나가 될 변경)를 마치면 다음만 돌린다.

- `ruff check .`
- Blender 없는 전체 테스트
- 그 변경이 영향을 주는 Blender 테스트 파일

통과하면 **로컬에 커밋하고, 푸시하지 않는다.**

영향받는 테스트 파일은 고친 파일 이름만으로 정하지 않는다. 바꾼 것을 다른 테스트가 기대값으로 품고 있는지 찾아본다.

- 스키마 버전, 보고서 필드, 단계 이름과 순서, 출력 문구를 바꿨으면 그 값을 `tests/`에서 검색한다.
- 여러 명령이 함께 쓰는 코드(`scripts/blender_*.py`, `adapters/blender/`, `cli.py`)를 바꿨으면 그것을 거치는 명령의 테스트를 모두 포함한다.
- 판단이 서지 않으면 더 넓게 돌린다.

### 2. 푸시 전에: 전체 테스트 한 번

- 로컬 커밋이 몇 개 쌓였거나(3~4단계가 기준) 푸시를 요청받았을 때, Blender 포함 전체 테스트를 **한 번** 돌린다.
- 전체 테스트는 병렬로 돌린다: `pytest -n 4 --dist loadfile` (`pytest-xdist`, 개발 의존성에 들어 있다). `--dist loadfile`은 한 파일의 테스트를 한 워커에 두어 모듈 단위 픽스처가 한 번만 만들어지게 한다. 병렬에서 실패한 테스트는 그 파일만 하나씩(`-n 0`) 다시 돌려, 테스트의 문제인지 동시 실행의 문제인지 가린다.
- 통과해야 푸시한다. 실패하면 고치고, 고친 뒤 전체 테스트를 다시 통과해야 푸시한다.
- 푸시하기 전에 `git fetch`로 원격을 확인한다. 원격에 새 커밋이 있으면 그 위에 얹는다. 새 커밋이 코드나 테스트를 바꿨으면 얹은 뒤 전체 테스트를 다시 돌린다. 문서만 바꿨으면 다시 돌리지 않는다.
- 푸시한 뒤 CI 결과를 확인한다.

### 3. 전체 테스트가 도는 동안

- 작업 트리의 코드, 테스트, 스키마, 설정을 고치지 않는다. 도는 중에 바뀐 파일은 결과를 믿을 수 없게 만든다.
- 다음 단계의 조사(읽기, 검색)는 해도 된다.

### 4. CI를 전체 테스트 대신 쓰지 않는다

CI가 로컬보다 빠르지만, 로컬 전체 테스트를 건너뛰고 푸시하지 않는다. `main`은 여러 세션이 함께 쓰므로 깨진 `main`은 다른 작업을 막는다. 2026-12-23에 전체 테스트가 끝나기 전에 푸시해서 `main`의 CI가 두 번 실패했다(`b454839`, `fc3f6ee`). 두 번 모두 고친 파일이 아닌 다른 테스트 파일에 남아 있던 낡은 기대값이 원인이었다.

### 5. 보고

- 무엇을 돌렸고 무엇을 돌리지 않았는지 구분해서 말한다. "영향받는 테스트만 통과"와 "전체 테스트 통과"는 다른 말이다.
- 실패는 출력과 함께 그대로 전한다.

## 시간이 가는 곳 (2026-12-23 측정)

하나씩 돌린 전체 테스트 24분 58초(977 통과, 13 건너뜀)를 `pytest --durations=0`으로 쟀다.

| 테스트 파일 | 시간 | 비중 |
|---|---|---|
| `test_blender_face_run.py` (4개) | 338초 | 23 % |
| `test_blender_face_regions.py` (14개) | 216초 | 15 % |
| `test_blender_segmentation.py` (34개) | 166초 | 11 % |
| `test_blender_run.py` (11개) | 135초 | 9 % |
| `test_blender_pose_convert.py` (12개) | 76초 | 5 % |
| 나머지 | 약 550초 | 37 % |

- 테스트 두 개(`test_blender_face_run.py`의 155초와 142초)가 전체의 20 %다.
- 픽스처 준비는 178초(12 %)다. 시간은 대부분 테스트 본체, 곧 Blender를 실제로 돌리는 데 든다.
- 워커 4개(4코어 PC, `--dist loadfile`)로는 12분 46초가 걸렸고 결과는 같았다(977 통과, 13 건너뜀). 가장 긴 파일 하나가 한 워커를 차지하므로 그 아래로는 줄지 않는다.

### 2026-12-28 측정과 그룹 재배치

Blender 테스트만(376 통과, 15 건너뜀) 워커 4개로 돌리고 테스트별 시간을 쟀다(`--junitxml`). 워커 4개가 서로 느리게 하므로 숫자는 하나씩 돌릴 때보다 크다. 서로 비교하는 데만 쓴다.

| 그룹 | 재배치 전 | 재배치 후 | 가장 긴 파일 (재배치 후) |
|---|---|---|---|
| face | 892초 (파일 2개) | 892초 (파일 3개) | `test_blender_face_regions.py` 387초 |
| segmentation | 462초 | 677초 | `test_blender_segmentation.py` 322초 |
| pipeline | 861초 | 646초 | `test_blender_run.py` 366초 |
| rig | 1070초 | 1070초 | `test_blender_assembly.py` 184초 |
| texture (새 그룹) | — | 766초 | `test_blender_texture_contamination.py` 299초 |
| assets | 1731초 | 965초 | `test_blender_comfyui_nodes.py` 426초 |

- 누락은 없었다. Blender를 쓰는 테스트는 모두 `blender` 표시가 있고 정확히 한 그룹에 들어간다.
- 문제는 균형이었다. assets 그룹이 다른 그룹의 두 배였고, 긴 테스트 둘(277초, 189초)이 `test_blender_face_run.py` 한 파일에 있어 한 워커에서 차례로 돌았다. `test_blender_run.py`(581초)도 한 워커를 차지했다.
- 고친 것:
  - `test_blender_face_run.py`의 두 번째 긴 테스트와 짧은 테스트 하나를 `test_blender_face_run_again.py`로 옮겼다. face 그룹은 긴 파일이 셋이므로 CI에서 워커 3개로 돌린다.
  - `test_blender_run.py`에서 분할 단계 테스트 네 개(215초)를 `test_blender_run_segmentation.py`로 옮겼다. 이름 때문에 가장 짧던 segmentation 그룹에 들어간다.
  - 텍스처·머티리얼·오염 테스트 파일 여섯 개를 assets에서 떼어 `blender_texture` 그룹으로 만들었다.
- 테스트 본문과 기대값은 바꾸지 않았다. 옮긴 파일은 원래 파일의 픽스처와 도우미를 가져다 쓴다. 모듈 범위 픽스처는 파일마다 한 번씩 다시 만들어진다.

## CI 실행 방식

CI의 Blender 테스트는 기능별 6개 matrix 작업으로 분리하고, 각 작업 안에서 pytest-xdist 워커로 병렬 실행한다. 워커는 face 그룹이 3개, 나머지가 2개다.

```bash
pytest -m "blender and blender_face" -n 3 --dist loadfile
```

- 테스트 모듈은 face, segmentation, pipeline, rig, texture, assets 그룹으로 자동 분류한다. 분류는 파일 이름으로 하므로, 새 테스트 파일의 이름이 그룹을 정한다. `tests/conftest.py`의 수집 훅이 기존 `blender` 표시 테스트에 그룹 표시를 추가하므로 테스트 본문이나 기대값은 바꾸지 않는다.
- 각 matrix 작업은 자기 그룹만 실행한다. 한 그룹이 실패해도 나머지 그룹은 계속 실행한다.
- 각 작업 안에서는 `--dist loadfile`로 같은 파일의 테스트를 한 워커에 배정한다.
- 워커 2개는 GitHub 호스티드 러너의 CPU/메모리 부담을 고려한 보수적인 시작값이다. CI 실행 시간과 메모리 사용량을 확인한 뒤 조정한다.
- Quality 작업은 Blender가 없는 환경에서 빠른 테스트와 린트를 계속 수행한다. Blender 작업은 Blender 표시 테스트만 수행한다.
- matrix는 최대 6개 Blender 러너를 동시에 사용한다. CI 실제 실행 시간과 러너 사용량을 확인한 뒤 그룹 수와 워커 수를 조정한다.

## 더 줄일 수 있는 일 (아직 하지 않음)

- 긴 테스트 자체를 줄인다. `test_one_command_repairs_a_face_and_a_person_accepts_it`(277초)와 `test_irises_of_another_colour_…`(189초)는 파일을 나눈 뒤에도 각각 한 워커를 그만큼 차지한다.
- `test_blender_face_regions.py`(387초)와 `test_blender_comfyui_nodes.py`(426초)는 이제 자기 그룹에서 가장 긴 파일이다. 모듈 범위 픽스처를 함께 쓰는 테스트끼리 묶어 나눌 수 있다.
- rig 그룹(1070초)은 파일이 11개라 워커를 3개로 늘리면 줄어든다. 러너의 CPU와 메모리를 확인한 뒤 정한다.
