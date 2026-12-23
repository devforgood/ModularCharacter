# 단일 메시 의상 분할 (Phase 1~4)

[이슈 #13](https://github.com/devforgood/ModularCharacter/issues/13)의 다섯 단계 중 **Phase 1, Phase 2에서 모델 실행을 뺀 부분, Phase 3, Phase 4가 구현되어 있다.** 하나의 메시 오브젝트 안에 몸과 의상이 함께 들어 있을 때,

1. 면(Face)마다 주어진 `body` / `clothing` / `accessory` 라벨을 면 인접 그래프 위에서 다듬고, 라벨 경계가 얼마나 톱니 모양인지를 정제 전후로 측정한다 (Phase 1).
2. 에셋을 여러 방향에서 렌더링하고 픽셀마다 어느 면이 보이는지 기록한 뒤, 그 렌더 위에 그려진 마스크를 면 라벨로 되돌려 여러 시점의 증거를 합친다 (Phase 2).
3. 요청하면 에셋의 복사본에서 경계를 따라 면을 잘라, 메시의 변만으로는 낼 수 없는 매끄러운 경계를 만든다 (Phase 3).
4. 요청하면 라벨마다 파츠 파일 하나씩으로 메시를 나누고, 저장한 파츠를 다시 열어 원본이 가진 것을 그대로 가졌는지 검사한 뒤 파츠 레코드를 쓴다 (Phase 4).

마스크는 사람이나 다른 도구가 그린 PNG 파일로 받거나, 이 PC에 설치한 [SAM 2](#sam-2로-마스크-만들기)에게 그리게 한다. SAM 2는 선택 사항이며 저장소와 기본 설치에는 모델도 PyTorch도 들어 있지 않다.

**하지 않는 것:** 무엇이 의상인지 스스로 알아내지 않는다. SAM 2는 가리킨 곳의 윤곽을 그릴 뿐이고, 어디가 무슨 라벨인지는 사람이 점·상자, 시드 면, 또는 낱말("boots"는 의상)로 알려 줘야 한다. 낱말을 그림 속 위치로 바꾸는 일은 로컬 Grounding DINO가 한다(역시 선택 설치). 정점을 옮기지 않는다. 분리로 열린 경계를 막거나 메우지 않고, 의상 아래의 몸을 지우지 않는다. 결과물은 보고서, 렌더, 라벨 파일, 그리고 요청했을 때 경계의 면이 잘린 `.blend` 복사본과 라벨별 파츠 파일·파츠 레코드이다. 기존 `extract`(오브젝트/재질 기준 추출)의 동작은 그대로이다. 분리한 파츠는 [조립으로 넘길 수 있다](#조립으로-넘기기).

| 단계 | 내용 | 상태 |
| --- | --- | --- |
| 1 | 메시 분석, 면 그래프, 라벨 입력, 라벨 정제, 경계 측정 | 구현됨 (이 문서) |
| 2 | 다중 시점 렌더링과 면 ID 매핑, 마스크 파일 어댑터, 시점 증거 융합 | 구현됨 (이 문서) |
| 2 | SAM 2 어댑터 (로컬 모델 추론, 선택 설치) | 구현됨 (이 문서) |
| 2 | Grounding DINO 어댑터 (낱말로 대상 찾기, 선택 설치) | 구현됨 (이 문서) |
| 3 | 경계 재구성: 경계 곡선 스무딩, 경계 면의 국소 분할, 속성 보존 검사와 되돌리기 | 구현됨 (이 문서) |
| 4 | Body / Clothing 메시 분리, 속성 보존 검증, 파츠 레코드, 조립 단계 연결 | 구현됨 (이 문서) |
| 5 | 실제 캐릭터 검증과 임계값 보정 | 미구현 |

## 명령

```powershell
# 분석만: 오브젝트마다 구성과 토폴로지를 보고한다
python -m modularcharacter segment "D:\Assets\character.fbx"

# 라벨 파일을 주고 정제한다
python -m modularcharacter segment "D:\Assets\character.fbx" --labels labels.json

# Blender에서 칠한 정점 그룹을 라벨로 쓴다
python -m modularcharacter segment "D:\Assets\character.blend" --vertex-group Cloth=clothing --default-label body

# 정제하지 않고 경계만 측정한다
python -m modularcharacter segment "D:\Assets\character.fbx" --labels labels.json --solver none

# 8방향에서 렌더링하고 픽셀-면 지도를 만든다
python -m modularcharacter segment "D:\Assets\character.fbx" --render-views

# 그 렌더 위에 그린 마스크로 라벨을 만들고 정제한다
python -m modularcharacter segment "D:\Assets\character.fbx" --masks "D:\Assets\masks"

# 몇 면만 라벨을 준 파일을 시드로, 로컬 SAM 2가 마스크를 그리게 한다
python -m modularcharacter segment "D:\Assets\character.fbx" --sam2-seeds seeds.json --unmasked-label unknown

# 라벨별 낱말을 주면 로컬 Grounding DINO가 상자를 찾고 SAM 2가 그 안에 마스크를 그린다
python -m modularcharacter segment "D:\Assets\character.fbx" --sam2-text words.json --unmasked-label unknown

# 낱말이 못 찾은 곳은 점·상자나 시드로 보탠다 (셋을 함께 줄 수 있다)
python -m modularcharacter segment "D:\Assets\character.fbx" --sam2-text words.json --sam2-prompts points.json --unmasked-label unknown

# 정제한 뒤, 복사본에서 경계를 따라 면을 자른다
python -m modularcharacter segment "D:\Assets\character.fbx" --labels labels.json --boundary-refine cut

# 라벨마다 파츠 파일로 나눈다 (경계를 잘랐으면 잘린 복사본에서)
python -m modularcharacter segment "D:\Assets\character.fbx" --labels labels.json --boundary-refine cut --separate

# extract가 만든 작업 폴더 안에서 분할해, 파츠가 그 에셋의 Pose Profile을 갖게 한다
python -m modularcharacter segment "D:\Assets\character.fbx" --job-workspace "data\output\asset-0123456789abcdef" --labels labels.json --separate
```

Blender는 `--blender`, `BLENDER_BIN`, `PATH` 순으로 찾는다. 입력은 FBX/OBJ/GLB/glTF와 `.blend`이다. 원본 파일은 읽기만 하며, 읽은 뒤 해시가 그대로인지 확인해 `source.unchanged`에 적는다.

| 옵션 | 기본값 | 뜻 |
| --- | --- | --- |
| `--object NAME` | | 라벨이 가리키는 메시 오브젝트. 메시가 여럿이고 라벨 파일에 `object`가 없으면 필요하다. |
| `--labels FILE` | | 라벨 파일. `--labels`, `--vertex-group`, `--masks` 중 하나만 쓴다. |
| `--vertex-group GROUP=LABEL` | | 모든 정점이 그룹에 0.5 이상으로 들어 있는 면에 라벨을 준다. 여러 번 쓸 수 있다. |
| `--default-label` | `unknown` | `--vertex-group`에서 어떤 그룹에도 속하지 않은 면의 라벨. |
| `--render-views` | | 렌더와 픽셀-면 지도만 만든다. `--masks`를 주면 자동으로 포함된다. |
| `--masks DIR` | | 렌더 위에 그린 마스크 PNG가 든 폴더. |
| `--views` | 8 | 방향 수. 4, 8, 10(위·아래 추가). |
| `--view-size` | 768 | 정사각 렌더의 한 변(픽셀). |
| `--render-samples` | 4 | Cycles 샘플 수. |
| `--unmasked-label` | `body` | 마스크가 있는 시점에서, 어떤 마스크에도 들지 않은 보이는 픽셀이 뜻하는 라벨. `unknown`이면 아무 말도 하지 않는다. |
| `--solver` | `graph-cut` | `none`이면 측정만 한다. |
| `--smoothness` | 3.0 | 경계 길이를 줄이는 힘. 클수록 주어진 라벨을 덜 믿는다. |
| `--max-shift` | 2 | 경계가 움직일 수 있는 면 고리(ring) 수. |
| `--max-island-faces` | 4 | 이 수 이하의 고립된 면 무리는 주변 라벨로 바꾼다. 0이면 그대로 둔다. |
| `--boundary-refine` | `none` | `cut`이면 복사본에서 경계를 따라 면을 자른다. |
| `--cut-shape-keys` | | 셰이프 키가 있는 메시도 자르도록 허용한다. |
| `--separate` | | 라벨마다 파츠 파일 하나씩으로 나누고 검사한다. |
| `--confidence-threshold` | 0.90 | 신뢰도 점수가 이보다 낮으면 검토 대상이다. 점수가 다른 검토 사유를 풀어 주지는 않는다. |
| `--weld-tolerance` | 1e-5 | 같은 자리로 보는 정점 사이 거리. |
| `--output-root` | `data/output/segmentation` | |
| `--job-workspace DIR` | | **바로 이 파일**로 `extract`가 만든 작업 폴더. 결과를 그 안의 `segmentation/`에 쓰고 파츠에 그 폴더의 Pose Profile을 싣는다. `--output-root`보다 우선한다. |

종료 코드: 0 분석·렌더링·정제 완료, 1 실패했거나 사람이 확인해야 함, 2 입력이 잘못됨.

결과는 `<output-root>/asset-<원본 해시 앞 16자리>/segmentation/`에 쓴다. 실행할 때마다 이전 결과를 지우고 새로 쓴다.

| 파일 | 내용 |
| --- | --- |
| `segmentation-report.json` | 무엇을 했고 무엇이 나왔는지 (`schemas/segmentation-report.schema.json`, 1.12) |
| `masks/` | SAM 2가 그린 마스크와 `masks.json` (SAM 2를 썼을 때만; 실행할 때마다 지워진다) |
| `intersection-baseline.json` | 분리한 파트끼리 서로 교차하는 곳 (`--separate`를 썼을 때만; [Validation](VALIDATION.md#intersections)). 입력이 포즈 변환으로 만든 사본이면 `--converted-from 원본파일`을 함께 주어 변환 전의 교차도 재게 한다 (`run`은 스스로 넘긴다) |
| `shells.json`, `shells/`, `shell-labels.json` | 껍질 목록, 껍질마다 그림 한 장, 채워 넣을 껍질 라벨 파일 (`--list-shells`를 썼을 때만; 실행할 때마다 지워진다) |
| `face-features.json` | 대상 오브젝트의 면별 측정값과 면 사이 연결 |
| `labels-input.json` | 받은 라벨. 마스크에서 만든 경우 면별 확률도 들어 있다. |
| `segmented.blend` | `--boundary-refine cut`이 적용됐을 때: 경계의 면이 잘린 에셋 복사본 |
| `labels-segmented.json` | 그 복사본의 면 순서에 맞춘 라벨과, 면마다 원본의 어느 면에서 나왔는지 |
| `parts/<part_id>.blend` | `--separate`가 통과했을 때: 한 라벨의 면만 가진 메시 오브젝트와 그 Armature |
| `parts/<part_id>.json` | 그 파츠의 레코드 (`schemas/part.schema.json`, 1.3) |
| `views/<방향>_color.png` | 렌더. 마스크는 이 그림 위에 그린다. |
| `views/<방향>_faces.npy.gz` | 픽셀마다 보이는 면 번호 (gzip으로 압축한 NumPy 배열. -1 없음, -2 다른 오브젝트. 행은 아래에서 위로) |
| `views/<방향>_depth.npy.gz` | 픽셀마다 표면의 깊이 |
| `labels-refined.json` | 정제한 라벨. 그대로 `--labels`에 다시 줄 수 있다. |

## 라벨 입력

라벨은 한 오브젝트의 면마다 하나씩이다. 면 번호는 **Blender가 그 파일을 읽었을 때의 폴리곤 순서**이다. 같은 파일을 같은 Blender로 읽으면 같지만, 다른 형식으로 다시 저장한 파일에는 맞지 않을 수 있다.

```json
{"object": "Body", "face_count": 4, "labels": ["body", "clothing", "clothing", "unknown"]}
```

```json
{"object": "Body", "faces": {"clothing": [1, 2]}, "default": "body"}
```

선택 항목 `probabilities`는 면마다 `{"body": 0.2, "clothing": 0.8}` 같은 값이나 `null`을 준다. 합이 1이 되도록 맞추며, `null`이거나 합이 0이면 **증거 없음**으로 두고 0이나 1로 채우지 않는다. `labels`와 `faces`가 없으면 확률이 가장 큰 라벨을 쓰고, 동률이면 `unknown`이다. Phase 2의 시점 융합 결과가 이 형식으로 들어올 자리이다.

`unknown`은 네 번째 종류가 아니라 "증거가 없다"는 뜻이다. 정제할 때 `unknown` 면은 이어진 면 중 가장 가까운 라벨을 받고, 그 수와 면적 비율이 `inferred_*`로 기록된다. 라벨이 하나도 없는 조각(connected component)은 `unknown`으로 남는다.

정점 그룹은 정점에 칠하는 것이라, 세 꼭짓점이 모두 의상 경계 위에 있는 몸 쪽 면은 의상으로 읽힌다. 두 라벨의 그룹에 모두 속한 면은 `unknown`으로 두고 수를 `conflicting_face_count`에 적는다.

### 껍질별 라벨 (`--list-shells`, `--shell-labels`)

캐릭터가 여러 **껍질**(다른 부분과 모서리를 공유하지 않는 표면 조각)로 이뤄져 있으면, 면이 아니라 껍질마다 라벨을 정하는 것이 가장 빠르다. 면 14,566개인 실제 캐릭터 한 개는 껍질이 63개였다.

```powershell
# 1. 껍질 목록과 그림을 만든다
python -m modularcharacter segment "D:\Assets\character.fbx" --list-shells
# 2. shell-labels.json을 작업 폴더 밖으로 복사해, 그림을 보며 껍질마다 라벨을 적는다
# 3. 그 파일로 분할한다
python -m modularcharacter segment "D:\Assets\character.fbx" --shell-labels my-shells.json --separate
```

- `shells.json`: 껍질마다 번호, 면 수, 면적 비율, 중심 위치, 면적 기준으로 가장 많이 묶인 정점 그룹(번호), 그림 파일과 그 그림의 시점.
- `shells/shell_<번호>.png`: 그 껍질이 가장 크게 보이는 시점의 렌더를 어둡게 하고 껍질만 자홍색으로 칠해, 껍질과 그 주변을 잘라낸 그림. 어느 시점에서도 보이지 않는 껍질은 그림이 없다.
- `shell-labels.json`: 모든 껍질이 `unknown`인 파일. `{"shells": {"0": "body", "3": "clothing"}}`처럼 채운다.

껍질 번호는 첫 면의 순서로 매겨지므로 **같은 파일의 같은 메시에서만** 통한다. 파일의 `face_count`, `shell_count`가 메시와 다르거나 없는 번호가 있으면 종료 코드 2로 끝난다. 이름을 적지 않았거나 `unknown`으로 둔 껍질의 면은 `unknown`으로 남는다. 몸에 의상이 한 표면으로 모델링된 껍질처럼 **두 가지를 담은 껍질은 이 방법으로 나눌 수 없다.** 그런 껍질은 `unknown`으로 두고, 나온 `labels-input.json`을 `--sam2-seeds`의 시드로 쓰거나 마스크로 보탠다.

껍질 라벨로 만든 분할은 껍질 경계가 곧 라벨 경계라서 자를 면이 없다(`components.separable_without_cutting`).

## 다중 시점 렌더링과 면 지도

`--render-views`는 에셋을 직교(orthographic) 카메라로 여러 방향에서 그린다. 캐릭터가 -Y를 보고 Z가 위라고 가정한 방향 이름이다: `front`, `back`, `left`, `right`, 네 대각선, 그리고 `--views 10`이면 `top`, `bottom`. 모든 방향이 같은 배율을 쓰므로 면이 차지하는 픽셀 수가 그 방향에서 보이는 크기에 비례한다. 렌더는 Cycles(CPU), 균일한 환경광과 카메라 옆 조명 하나, 회색 배경이다. 카메라·조명·해상도·샘플 수는 보고서의 `views`에 기록한다.

픽셀-면 지도는 렌더 엔진의 패스를 쓰지 않고 **같은 카메라로 삼각형을 직접 래스터화**해 만든다. 픽셀 중심마다 가장 앞에 있는 표면의 폴리곤 번호와 깊이를 남기므로, 가려진 면은 그 시점의 지도에 나타나지 않는다. 다른 메시 오브젝트도 함께 래스터화해 대상 오브젝트를 가리게 한다(지도에서는 -2). 같은 파일을 다시 그리면 같은 지도가 나온다(테스트로 확인).

렌더와 지도가 같은 것을 보여 주는지는 시점마다 `silhouette_mismatch`(표면이 있다/없다가 서로 다른 픽셀의 비율)로 확인한다. 생성 메시와 실제 캐릭터 한 개에서 0.3% 이하였다. 1%를 넘으면 검토 사유 `face_map_mismatch`가 붙는다.

메시 오브젝트가 여럿이면 `--object`로 라벨을 붙일 대상을 정해야 한다.

### 덜 보인 곳을 위한 추가 방향 (`--extra-views N`, 선택)

정해진 방향은 에셋의 생김새와 무관하다. `--extra-views N`(0~16, 기본 0)을 주면 그 방향들이 보여 주지 못한 표면을 가장 많이 보여 주는 방향을 최대 N개 더 그린다. 주지 않으면 전과 같다.

- 후보는 구 위에 고르게 놓은 48개 방향이다(피보나치 격자, 고정이라 같은 입력이면 같은 결과).
- 후보마다 256×256의 작은 면 지도를 만들어 어느 면이 보이는지 센다. 면은 정면에서 가려지지 않고 보일 때 차지할 픽셀 수의 절반(`min_facing` 0.5) 이상을 차지해야 보인 것으로 친다. 비스듬히 스치거나 대부분 가려진 면은 픽셀이 한두 개 걸려도 보인 것이 아니다.
- 아직 보이지 않은 면적을 가장 많이 보여 주는 후보를 하나씩 고른다. 가장 좋은 후보가 더하는 면적이 전체의 0.5%(`min_gain`)에 못 미치면 N개를 채우지 않고 멈춘다.
- 고른 방향은 `extra_01`, `extra_02`…라는 이름으로 다른 방향과 똑같이 그려지고, 모델에 주어지고, 융합에 쓰인다.

보고서의 `views.extra_views`에 요청한 수, 후보 수, 두 기준값, 멈춘 이유(`stopped`), 고른 방향과 고를 때의 이득(`gain_when_chosen`), 그리고 실제로 그린 시점에서 센 `observed_area_before` / `observed_area_after`(융합이 쓰는 최소 픽셀 수 이상으로 어느 시점엔가 보인 면적의 비율)를 남긴다. 고를 때의 이득은 작은 지도에서 센 것이라 그린 뒤의 수치와 같지 않다.

한계:

- `min_gain`과 `min_facing`은 보정하지 않은 값이다. 실제 캐릭터에서 이 옵션이 라벨 품질을 얼마나 바꾸는지는 재지 않았다(이 기기에 기준 캐릭터 파일이 없다). 확인한 것은 생성한 기둥 모양 메시에서 고정 방향이 못 본 윗면·아랫면을 추가 방향이 보여 준다는 것뿐이다.
- 모든 시점은 한 배율을 쓴다. 추가 방향이 더 넓은 그림을 요구하면 **모든 시점의 배율이 커지고** 에셋이 그림에서 작아진다. 추가 방향이 없었을 때의 배율은 `ortho_scale_without`에 남는다.
- 위나 아래에서 비스듬히 본 그림은 모델(SAM 2, Grounding DINO)이 익숙하지 않은 모습일 수 있다. 그런 시점에서 낱말 검출이 어떤지는 재지 않았다.
- 가려진 면을 드러내지는 않는다. 어느 방향에서도 다른 표면 뒤에 있는 면은 그대로 보이지 않는다.
- `--masks`와 함께 쓸 수 없다. 마스크는 시점마다 그린 것이고, 추가 방향은 그리기 전에는 알 수 없다.

## 마스크 입력

마스크는 렌더와 같은 크기의 PNG이며 라벨이 해당하는 곳이 흰색이다. 파일 이름은 `<방향>_<라벨>.png` 또는 `<방향>_<라벨>_<아무 말>.png`이다 (`front_left_clothing_jacket.png`). 같은 폴더의 `masks.json`에 `{"front_clothing.png": 0.7}`처럼 파일별 confidence(0~1)를 줄 수 있고, 없으면 1이다.

쓸 수 없는 마스크가 하나라도 있으면 실행하지 않고 종료 코드 2로 끝난다(크기가 다름, 렌더하지 않은 방향, 알 수 없는 라벨, PNG가 아님, 마스크가 없음). 조용히 빼면 "그 라벨이 없다"는 증거처럼 보이기 때문이다. 마스크 폴더는 작업 폴더의 `views/`와 `masks/` 밖에 두어야 한다. 두 폴더는 실행할 때마다 지워지므로, 그 안의 마스크를 주면 지우지 않고 종료 코드 2로 거절한다.

보고서의 `vision`에 어댑터 이름(`mask_files`), 마스크별 해시·픽셀 수·대상 오브젝트 밖에 그려진 픽셀 수를 적는다. `model`은 `null`이다.

## SAM 2로 마스크 만들기

마스크를 직접 그리는 대신 로컬에서 [SAM 2](https://github.com/facebookresearch/sam2)를 돌려 그리게 할 수 있다. 외부 서비스로 아무것도 보내지 않는다. SAM 2는 **의미를 모른다**: 프롬프트가 가리킨 곳의 윤곽을 그릴 뿐이고, 그 마스크가 `clothing`인지 `body`인지는 프롬프트에 붙인 라벨이 정한다. 그 마스크도 정답이 아니라 증거 한 조각이어서, 다른 마스크와 똑같이 시점별로 면에 옮겨 융합하고 정제하며, 판정과 신뢰도 점수도 같다.

### 설치 (선택)

PyTorch와 SAM 2는 이 저장소의 의존성이 아니다. 따로 만든 Python 환경에 설치하고, 그 환경의 Python과 체크포인트 파일의 위치만 알려 준다. 모델은 그 Python에서 별도 프로세스(`scripts/sam2_masks.py`)로 돌고, 저장소 쪽 코드는 PyTorch를 불러오지 않는다.

```powershell
python -m venv .venv-sam2
.venv-sam2\Scripts\pip install torch torchvision --index-url https://download.pytorch.org/whl/cu126   # GPU가 없으면 --index-url 없이
.venv-sam2\Scripts\pip install sam2 pillow
# 체크포인트: https://dl.fbaipublicfiles.com/segment_anything_2/092824/sam2.1_hiera_small.pt 를 models\sam2\ 에 받는다
$env:SAM2_PYTHON = "$PWD\.venv-sam2\Scripts\python.exe"
$env:SAM2_CHECKPOINT = "$PWD\models\sam2\sam2.1_hiera_small.pt"
```

`.venv-sam2/`와 `models/`는 git이 무시한다. 체크포인트는 저장소에 넣지 않는다. SAM 2의 코드와 체크포인트는 Apache 2.0으로 배포된다(SAM 2 저장소의 README 기준).

| 옵션 | 뜻 |
| --- | --- |
| `--sam2-seeds FILE` | 라벨 파일(`--labels`와 같은 형식). `unknown`이 아닌 면이 시드가 된다 |
| `--sam2-prompts FILE` | 시점별 점·상자 프롬프트 파일 |
| `--sam2-text FILE` | 라벨별 낱말 파일. Grounding DINO가 필요하다 |
| `--grounding-model DIR` | Grounding DINO 모델 폴더. 기본: 환경 변수 `GROUNDING_DINO_MODEL` |
| `--grounding-rules FILE` | 낱말별 상자 규칙 파일(아래 [상자 규칙](#상자-규칙-grounding-rules)). 주지 않으면 이 규칙은 하나도 적용되지 않는다 |
| `--grounding-threshold` | 상자가 쓰이려면 넘어야 하는 검출 점수 (기본 0.35, 보정하지 않은 값) |
| `--hair`, `--hair-model DIR` | 머리카락을 픽셀 단위로 찾는다(아래 [머리카락](#머리카락---hair-선택)). CLIPSeg 모델 폴더가 필요하다. 기본: 환경 변수 `CLIPSEG_MODEL` |
| `--sam2-python`, `--sam2-checkpoint` | 위 환경 변수 대신 직접 지정 |
| `--sam2-config` | 모델 설정 이름. 체크포인트 파일 이름이 `sam2.1_hiera_{tiny,small,base_plus,large}` 등 알려진 것이면 생략 |
| `--sam2-device` | `auto`(기본: CUDA가 있으면 CUDA), `cuda`, `cpu` |

`--sam2-text`, `--sam2-seeds`, `--sam2-prompts`는 함께 줄 수 있고, 각각이 요청한 마스크가 모두 더해진다. 낱말로 이름 붙일 수 있는 부위를 찾고, 낱말이 못 찾거나 틀린 곳(맨살, 전체에 맞아 버려진 갑옷 등)을 점이나 시드로 보태는 식이다. 같은 곳을 서로 다른 라벨로 요청하면 그 면은 시점 충돌로 남는다. 모델을 쓰는 것과 `--masks`, `--labels`, `--vertex-group`은 한 번에 하나만 쓴다. Python, 체크포인트, 모델 폴더를 찾지 못하면 아무것도 하지 않고 종료 코드 2로 끝난다.

### 시드 면 (`--sam2-seeds`)

몇 면에만 라벨을 준 라벨 파일을 준다(Blender에서 의상 한가운데와 몸 한가운데를 조금씩 칠해 내보낸 것 등). 시점마다, 그 시점에 보이는 시드 면의 픽셀을 찾아 이어진 덩어리(12픽셀 이상)마다 프롬프트 하나를 만든다: 덩어리 안에서 서로 멀리 떨어진 점 최대 4개가 "여기", 다른 라벨의 시드 위의 점 최대 4개가 "여기는 아님"이다. 시드가 보이지 않는 시점은 프롬프트 없이 넘어가고 보고서의 `views_without_prompts`에 남는다.

### 점·상자 프롬프트 (`--sam2-prompts`)

```json
{"front": [{"label": "clothing", "points": [[384, 300, 1], [384, 520, 0]], "box": [250, 200, 520, 420]}],
 "back": []}
```

좌표는 렌더 PNG의 픽셀(왼쪽 위가 0,0)이고 점의 셋째 값은 1이 "여기", 0이 "여기는 아님"이다. `points`와 `box` 가운데 하나는 있어야 하고, 상자가 없으면 "여기" 점이 하나는 있어야 한다. 렌더하지 않는 방향, 알 수 없는 라벨, 그림 밖 좌표가 있으면 종료 코드 2로 끝난다. 좌표는 렌더 크기에 묶이므로 `--render-views`로 먼저 그려 본 것과 같은 `--views`, `--view-size`로 실행해야 한다.

### 낱말 (`--sam2-text`)

```json
{"clothing": ["boots", "gloves", "belt"], "body": ["face", "hair"]}
```

라벨마다 영어 낱말(소문자와 숫자, 띄어쓰기 가능, 40자 이하)을 준다. 한 낱말은 한 라벨에만 쓴다. [Grounding DINO](https://github.com/IDEA-Research/GroundingDINO)가 시점마다 낱말에 해당하는 상자를 찾고, SAM 2가 상자마다 마스크 하나를 그린다. **낱말이 어느 라벨인지는 파일을 쓴 사람이 정한다.** 모델은 "boots"가 그림의 어디인지만 답한다.

설치는 SAM 2와 같은 환경에 `transformers`를 더하고, 모델 폴더를 받아 위치를 알려 주면 된다. 실행 중에는 아무것도 내려받지 않는다(오프라인 모드로 폴더만 읽는다).

```powershell
.venv-sam2\Scripts\pip install transformers
.venv-sam2\Scripts\python -c "from huggingface_hub import snapshot_download; snapshot_download('IDEA-Research/grounding-dino-tiny', local_dir='models/grounding-dino/grounding-dino-tiny')"
$env:GROUNDING_DINO_MODEL = "$PWD\models\grounding-dino\grounding-dino-tiny"
```

Grounding DINO의 코드와 이 모델은 Apache 2.0으로 배포된다(모델 페이지 기준).

찾은 상자 가운데 다음은 쓰지 않고 이유와 함께 보고서에 남긴다.

| `dropped` | 뜻 |
| --- | --- |
| `not_a_phrase_asked_for` | 모델이 낱말 여러 개를 한 상자에 묶어 답해서 라벨을 정할 수 없다 |
| `off_the_mesh` | 상자가 메시가 보이는 영역과 겹치지 않는다 |
| `covers_the_figure` | 상자가 메시 전체를 두른 상자의 80%보다 넓다. 캐릭터 전체에 맞은 낱말은 부위를 말해 주지 않는다 |
| `duplicate` | 같은 낱말의 더 점수 높은 상자와 70% 이상(IoU) 겹친다 |
| `too_large_for_its_part`, `outside_its_zone`, `not_the_best_of_one` | `--grounding-rules`로 준 규칙에 걸렸다(아래). 규칙 파일이 없으면 나오지 않는다 |

#### 상자 규칙 (`--grounding-rules`)

검출기는 낱말에 맞는 상자를 찾을 뿐, 그 상자가 얼굴일 수 있는 크기와 위치인지는 모른다. 손을 얼굴로, 옆모습의 벨트를 장갑으로 잡는 일이 반복된다. 규칙 파일은 **사람이** 낱말마다 "이 낱말의 상자는 이럴 수 없다"를 적는 곳이다. 무엇이 옷인지를 모델이 정하지 않는다는 원칙은 그대로다.

```json
{"schema_version": "1.0", "name": "humanoid gear",
 "query_each_phrase": false, "skin_adjacent": false,
 "phrases": {"face": {"max_box": [0.5, 0.25], "zone": [0.0, 0.3], "single": true},
             "belt": {"zone": [0.35, 0.65], "single": true}}}
```

| 항목 | 뜻 |
| --- | --- |
| `max_box` | 상자의 최대 너비와 높이. 그 시점에서 메시 전체를 두른 상자에 대한 비율 |
| `zone` | 상자 중심의 세로 위치 범위. 메시의 맨 위가 0, 맨 아래가 1. 직립 정사영 렌더라 모든 방향에서 같은 뜻이다 |
| `single` | 한 시점에서 그 낱말의 점수가 가장 높은 상자 하나만 쓴다 |
| `query_each_phrase` | 모든 낱말을 한 번에 묻는 질의에 더해 낱말을 하나씩도 묻는다. 같은 낱말의 같은 자리 상자는 점수 높은 것 하나로 합친다. 시점마다 검출 횟수가 낱말 수만큼 늘어난다 |
| `skin_adjacent` | `--skin-colour`에서, 피부색 화소가 그 시점의 피부 낱말 마스크에 닿아 있거나 피부색 화소를 따라 이어져 있을 때만 쓴다. 피부 낱말이 하나도 잡히지 않은 시점에서는 피부색 마스크가 없어진다 |

규칙에 걸린 상자는 `too_large_for_its_part`, `outside_its_zone`, `not_the_best_of_one`으로 보고서에 남는다. 규칙이 없는 낱말은 파일이 없을 때와 똑같이 판정한다. 파일에 적는 낱말은 `--sam2-text`의 낱말이어야 한다. 보고서의 `vision.model.grounding.rules`에 규칙 전체와 파일 이름, SHA-256을 적고, `texts`에 검출기에 준 글을 모두 적는다.

**이 저장소는 규칙 값을 하나도 제공하지 않는다.** 위 숫자는 형식을 보이는 예일 뿐 잰 값이 아니다. 규칙은 [정답 라벨과 채점](#정답-라벨과-채점)의 캐릭터들에서 `segment-score`로 재서 나아진 것만 쓰기로 했는데, 그 캐릭터 파일이 이 기능을 만든 컴퓨터에 없어서 아직 어느 규칙도 재지 못했다. `query_each_phrase`는 실제 검출기로 돌려 본 적이 없고, 나머지는 검출기 없이 상자와 그림을 만들어 시험했다.

마스크의 confidence는 SAM 2의 점수이다. 검출 점수는 확률이 아니어서(맞는 상자도 0.4~0.7) 섞지 않고 따로 기록한다. 따라서 **틀린 상자에 그린 마스크도 다른 마스크와 같은 무게로 센다.** 이를 걸러내는 것은 시점 사이의 불일치(`views_disagree`, 신뢰도의 `view_agreement`)와 검토뿐이다. 모든 시점에서 아무 상자도 쓰이지 않으면 실행은 `failed`로 끝난다.

### 남는 기록

SAM 2가 그린 마스크는 `masks/<방향>_<라벨>_<번호>.png`로 남고, SAM 2가 매긴 점수가 그 마스크의 confidence가 된다. 보고서의 `model`은 체크포인트 이름이고, `vision.adapter`는 `sam2`, `vision.model`에 설정 이름, 체크포인트의 파일 이름·크기·SHA-256, Python·torch·sam2·numpy 버전, 장치와 GPU 이름, 추론 시간, 프롬프트 파일의 해시(`prompt_source`; 여러 파일을 함께 주었으면 나머지는 `additional_prompt_sources`), 마스크마다 어느 파일에서 나온 요청인지(`source`)와 쓴 점·상자(낱말로 찾았으면 그 낱말과 검출 점수)가 들어간다. 낱말을 썼으면 `vision.model.grounding`에 모델 폴더 이름, `config.json`과 가중치 파일의 SHA-256, transformers 버전, 모델에 준 글, 임계값, 그리고 찾은 상자 전부(쓴 것과 버린 것)가 들어간다.

SAM 2가 실패하거나(메모리 부족, 깨진 체크포인트 등) 마스크를 하나도 내지 못하면 실행은 `failed`로 끝난다(단계 `vision`이 `failed`, 종료 코드 1). 라벨 파일은 쓰지 않는다. "마스크 없음"을 "의상 없음"으로 읽지 않기 위해서다.

## 시점 증거 융합

면마다 다음을 계산한다.

```text
P(면 = 라벨) = 그 라벨에 투표한 픽셀 / 그 면이 보이는 픽셀   (마스크가 있는 모든 시점의 합)
```

- 마스크 픽셀은 마스크의 confidence만큼 투표한다. 픽셀 수가 곧 가중치이므로, 면을 정면에서 크게 본 시점이 비스듬히 본 시점보다 많이 센다.
- **면이 보이지 않는 시점은 그 면에 대해 찬성도 반대도 하지 않는다.**
- 마스크가 있는 시점에서 어떤 마스크에도 들지 않은 보이는 픽셀은 `--unmasked-label`(기본 `body`)에 투표한다. 의상 마스크만 주는 흔한 경우를 위한 기본값이다.
- **마스크가 하나도 없는 시점은 투표하지 않는다**(`evidence.views_without_masks`). "이 시점에는 의상이 없다"고 말하려면 빈(검은) 마스크 파일을 준다.
- 모든 시점을 합쳐 4픽셀 미만으로 보이는 면은 관측되지 않은 것으로 두고 확률을 주지 않는다(`unobserved_*`).
- 가장 큰 확률이 0.5 미만이거나 둘째와의 차이가 0.2 미만이면 `unknown`으로 둔다(`undecided_*`).
- 두 시점이 각각 다른 라벨을 지지하는 면을 센다(`conflicting_*`). 면적의 2%를 넘으면 검토 사유 `views_disagree`가 붙는다.

이렇게 나온 라벨과 확률이 아래의 라벨 정제로 들어간다. 관측되지 않았거나 정해지지 않은 면은 증거 없음으로 넘어가 이웃에서 라벨을 받고, 그 양이 많으면 검토 대상이 된다.

### 껍질 투표 (`--shell-vote`, 선택)

**"이 메시의 껍질은 저마다 한 가지다"라고 사람이 말해 주는 옵션이다.** 갑옷 조각, 장화, 머리카락이 따로 만들어져 한 오브젝트로 합쳐진 캐릭터가 그렇다. 몸에 의상이 한 표면으로 모델링된 메시에는 쓰면 안 된다.

융합이 끝난 뒤 껍질마다 시점들이 준 라벨을 면적으로 센다.

| 조건 | 기본값 | 뜻 |
| --- | --- | --- |
| `min_decided_share` (`--vote-min-decided`) | 0.2 | 껍질 면적 가운데 시점들이 라벨을 정한 비율 |
| `min_agreement` (`--vote-min-agreement`) | 0.99 | 그 가운데 가장 많은 라벨의 비율 |

- 두 조건을 만족하면 **껍질의 모든 면**이 그 라벨을 받는다. 시점들이 다르게 정한 소수의 면도 바뀌고, 그 수가 `overruled_*`로 남는다.
- 만족하지 못한 껍질은 **통째로 `unknown`**이 된다(`not_enough_evidence`, `labels_disagree`). 한 가지인 것에 반쪽만 붙은 라벨은 라벨이 아니기 때문이다. 버려진 면은 `dropped_*`로 남는다. 이런 껍질은 정제에서도 채워지지 않는다.
- 결과는 `shell-labels-voted.json`(껍질 라벨 파일)으로도 쓴다. 남은 껍질을 [그림](#껍질별-라벨---list-shells---shell-labels)을 보고 채워 `--shell-labels`로 주면 분할이 완성된다.
- `--shell-evidence`와 함께 쓸 수 없다. 두 기본값은 실제 캐릭터 네 명의 정답 라벨로 정했다([투표 기준의 보정](#투표-기준의-보정)). 2026-12-22 이전에는 0.05와 0.8이었다.
- 투표가 `unknown`으로 남긴 껍질은 정제에서 채우지 않는다(`--shell-labels`로 준 파일에서 사람이 `unknown`으로 둔 껍질도 같다). 그 면은 이웃 채우기와 그래프 컷에서 고정된다.

### 껍질 단위 (`--shell-unit`)

껍질을 무엇으로 볼지 정한다. `--list-shells`, `--shell-labels`, `--shell-vote`, `--shell-evidence` 모두에 적용된다.

| 값 | 껍질 |
| --- | --- |
| `welded` (기본) | 같은 위치의 정점을 하나로 보고 이어진 조각. UV 이음매로 갈라진 표면도 하나가 된다 |
| `raw` | 면이 실제로 정점을 공유하는 조각. 따로 모델링해 맞붙여 놓은 조각(몸 위의 바디수트)은 따로 남는다 |

welded 단위에서는 따로 만든 옷이 몸과 같은 위치에 정점을 두면 몸과 한 껍질이 되어, 투표가 그 껍질 전체에 한 라벨을 준다. 실제 캐릭터 네 명에서 raw 투표는 welded 투표보다 틀린 비율이 같거나 낮았다([정답 라벨과 채점](#정답-라벨과-채점)). raw 조각이 더 많으므로 사람이 껍질마다 라벨을 적을 때는 welded가 일이 적다. 기본값은 기존 동작대로 `welded`이다. 껍질 라벨 파일에는 `unit`이 적히고(파일 형식 1.1), 다른 단위로 실행하면 종료 코드 2로 끝난다. `unit`이 없는 예전 파일은 `welded`이다.

### 껍질 증거 (`--shell-evidence`, 선택)

캐릭터는 흔히 여러 **껍질**로 이뤄진다. 껍질은 다른 부분과 모서리를 공유하지 않는 표면 조각이다(장화 한 짝, 어깨 갑옷, 망토). 카메라는 껍질의 바깥만 보고 몸에 닿는 안쪽은 보지 못하므로, 거의 모든 껍질의 일부는 어느 시점에서도 증거를 받지 못한다.

`--shell-evidence`를 주면, 융합이 끝난 뒤 다음을 모두 만족하는 껍질에서 **라벨이 정해지지 않은 면**(관측되지 않았거나 미정)에 그 껍질의 라벨을 준다.

| 조건 | 기본값 | 뜻 |
| --- | --- | --- |
| `min_observed_share` | 0.3 | 껍질 면적 가운데 어느 시점에든 보인 비율 |
| `min_decided_share` | 0.8 | 보인 면적 가운데 시점들이 라벨을 정한 비율 |
| `min_agreement` | 0.95 | 라벨이 정해진 면적 가운데 가장 많은 라벨의 비율 |

- **관측이 아니라 메시 구조에서 나온 추론이다.** 그래서 기본으로 꺼져 있고, 켜면 얼마나 라벨을 주었는지 보고서(`evidence.shells`)와 경고에 남는다. `evidence`의 다른 수치(`unobserved_*`, `undecided_*`)는 껍질 증거 이전의 값 그대로다.
- 시점들이 정한 면은 건드리지 않는다. 껍질 안에서 다수와 다른 라벨을 받은 면도 그대로 둔다.
- 몸에 의상이 한 표면으로 모델링된 껍질은 라벨이 둘이라 해당하지 않는다(`labels_disagree`). 의상 마스크만 주어 보인 부분의 일부만 라벨이 있는 껍질도 해당하지 않는다(`not_decided_enough`). 보인 부분이 전부 의상이라고 해서 나머지도 의상인 것은 아니기 때문이다.
- 껍질에서 라벨을 받은 면의 확률은 그 껍질의 일치 비율이다.
- 껍질 증거를 받은 면은 정제에서 "증거 있음"으로 들어가므로 `too_much_inferred_without_evidence`와 신뢰도의 `evidence_coverage`가 덜 걸린다. **세 기본값은 보정하지 않았고, 이 추론을 승인 판단에 써도 되는지는 정해지지 않았다.**

`evidence.shells.shells`는 면적이 큰 껍질 20개의 보인 비율·정해진 비율·일치 비율·결과를 담는다. 껍질 증거를 쓰지 않더라도 어느 껍질에 마스크가 모자란지 보는 데 쓸 수 있다.

## 메시 분석

오브젝트마다 정점·변·폴리곤 수, 재질 슬롯, UV 레이어, 색 속성, 정점 그룹, 셰이프 키, 커스텀 노멀 유무, 그 밖의 사용자 속성, Armature를 보고한다. 이 단계는 메시를 바꾸지 않으므로 이 목록은 재고 조사일 뿐이다.

토폴로지는 두 가지로 따로 센다.

- **raw**: 같은 정점 번호를 쓰는 면끼리만 이어진 것으로 본다.
- **welded**: 같은 자리에 있는 정점을 하나로 보고 센다. UV 이음매에서 갈라진 정점이 여기서 다시 이어진다.

정점을 실제로 합치지는 않는다. welded는 진단과 면 인접 관계에만 쓴다. `seam_link_count`는 welded에서만 이어지는 면 쌍의 수이다.

**오브젝트 하나가 표면 하나라고 가정하지 않는다.** `single_connected_surface`와 조각 목록(`components`, 면적 큰 순으로 20개까지)을 보고하고, 라벨이 있으면 조각마다 라벨이 하나뿐인지 본다(`components.after`). 모든 조각이 한 라벨이면 `separable_without_cutting`이 참이다. 자르지 않고 조각 단위로 나눌 수 있다는 뜻이다.

`face-features.json`에는 면마다 면적, 중심, 법선, 곡률 근사(이웃 면과의 법선 각도를 공유 변 길이로 가중 평균한 값), 재질 번호, 가장 무게가 큰 정점 그룹, 활성 UV 레이어에서의 면적, 조각 번호(raw / welded)가 들어 있고, 면 사이 연결마다 공유 변 길이와 두 법선 사이 각도, 정점까지 공유하는지 여부가 들어 있다.

## 라벨 정제

다음 에너지를 가장 작게 만드는 라벨을 찾는다.

```text
E(L) = Σ_i D_i(L_i) + smoothness × Σ_(i,j) w_ij × [L_i ≠ L_j]
```

- `D_i`: 면 i의 증거를 거스르는 비용. `-log(확률) × (면적 / 평균 면적)`. 확률이 주어지지 않은 면은 주어진 라벨을 0.8로, **경계에 닿은 면은 0.6으로** 믿는다. 톱니 모양 라벨이 틀리는 곳이 바로 경계이기 때문이다. 증거가 없는 면은 비용이 0이다.
- `w_ij`: 두 면을 가르는 비용. 공유 변 길이를 평균으로 나눈 값에, 경계가 있을 법한 곳일수록 작아지는 계수를 곱한다: 접힌 정도 `exp(-각도 / 45°)`, 곡률 차이 `exp(-차이 / 45°)`, 재질이 다르면 0.5, 확률이 다르면 `exp(-2 × 차이)`.

둘째 항은 경계 길이에 비례하므로 이를 줄이면 톱니가 펴진다. 해법은 max-flow 위의 alpha expansion이며 라벨이 둘일 때는 정확한 최솟값이다. 외부 라이브러리 없이 표준 라이브러리만 쓴다.

정제 전에 작은 섬(면 4개 이하이고 메시 면적의 1% 이하)을 가장 길게 맞닿은 라벨로 바꾼다. 메시의 한 조각 전체인 섬은 잡음이 아니라 따로 있는 물건이므로 건드리지 않는다. 경계에서 `--max-shift` 고리보다 먼 면과, 확률이 0.95 이상인 면은 바뀌지 않는다.

### 얇은 영역 보호

경계 길이만 보면 면 한 줄짜리 끈은 톱니 한 줄과 구별되지 않는다. 그래서 해법이 바꾼 면을 이어진 덩어리 단위로 살펴, 다음 중 하나에 해당하면 그 덩어리를 **원래 라벨로 되돌려 고정**하고 다시 푼다.

- 덩어리가 속했던 영역이 주변에 남아 있지 않고, 덩어리가 작은 섬보다 크다 (영역 하나가 통째로 사라짐).
- 남은 영역이 덩어리와 두 군데 이상에서 따로 맞닿는다 (덩어리가 둘을 잇고 있었음. 양 끝이 붙은 끈).
- 맞닿은 변 수에 비해 면이 많다 (기본 6배 초과. 길고 좁게 튀어나온 것. 옷깃, 늘어진 끈 끝).

되돌린 면 수는 `thin_region_faces_restored`에 기록한다. 한계: 한 칸 너비로 세 칸(면 6개) 이하만 튀어나온 짧은 돌출부는 톱니와 구별하지 못하고 깎인다.

### 실패 처리

해법이 예외를 내거나, 에너지를 높이거나, 얇은 영역 되돌리기가 여섯 번 안에 끝나지 않으면 **받은 라벨을 그대로 내보내고** `refinement.status`를 `kept_original`로, 검토 사유에 `optimization_failed`를 적는다.

## 경계 재구성 (`--boundary-refine cut`)

라벨 경계는 메시의 변을 따라가므로, 라벨이 아무리 정확해도 삼각형이 불규칙하면 지그재그가 남는다. 이 단계는 **정점을 옮기지 않고** 경계 주변의 면만 잘라 경계를 편다. 원본 파일은 건드리지 않고 복사본(`segmented.blend`)에 적용한다.

1. **경계 곡선 스무딩.** 두 라벨 사이 경계의 정점들을 공간상의 꺾은선으로 보고 Taubin 스무딩(수축 0.5, 팽창 -0.53, 10회)을 한다. 수축만 하는 Laplacian과 달리 닫힌 경계가 줄어들지 않는다. 한 정점이 움직일 수 있는 거리는 경계 변 평균 길이까지로 제한한다.
2. **고정되는 정점.** 경계가 끝나거나 갈라지는 곳, 셋째 라벨이나 `unknown`과 닿는 곳, 그리고 **얇은 것**의 정점은 움직이지 않는다. 경계 위의 두 정점을 잇는 변이 경계가 아닌데 그 두 정점이 경계를 따라 4변보다 멀리 떨어져 있으면, 그 변은 끈처럼 얇은 영역을 가로지르는 것으로 본다.
3. **절단 계획.** 정점마다 "스무딩된 경계가 어느 쪽으로 얼마나 떨어져 있는가"를 부호 있는 거리로 구하고, 부호가 바뀌는 변 위에 새 정점을 놓는다. 그 변을 가진 면을 새 정점끼리 이어 둘로 나눈다. 경계가 변 길이의 10%보다 적게 움직인 정점에서는 자르지 않고 경계가 그 정점을 그대로 지난다. 그래서 **이미 변을 따라 곧게 가는 경계에는 절단이 생기지 않는다.**
4. **계획 검사.** 다음 중 하나면 계획을 버린다(`rejected`): 라벨별 면적이 메시 면적의 2% 넘게 바뀜, 라벨 영역의 수가 바뀜(쪼개지거나 합쳐짐), 조각난 면(sliver), non-manifold 변 증가. 불규칙성이 5%도 줄지 않으면 자르지 않는다(`unchanged`).
5. **적용과 검증.** Blender에서 변과 면을 나누고 저장한 뒤, **저장된 파일을 다시 열어** 원본과 비교한다. 하나라도 어긋나면 파일을 지우고 `rolled_back`으로 보고한다.

| 검사 | 기준 |
| --- | --- |
| `names` | 정점 그룹, UV 레이어, 셰이프 키, 재질 슬롯의 이름과 순서, Armature, 커스텀 노멀 유무가 같다 |
| `counts` | 정점과 면의 수가 계획과 같다 |
| `positions` | 원본 정점은 그대로, 새 정점은 변의 두 끝을 계획한 비율로 섞은 자리 (1e-5) |
| `weights` | 모든 정점 그룹에서 위와 같다 |
| `shape_keys` | 모든 셰이프 키에서 위와 같다 |
| `uvs` | 모든 UV 레이어의 면 모서리마다, 원본 면의 그 정점 값 또는 변 두 끝 값의 혼합 |
| `custom_normals` | 커스텀 노멀이 있을 때, 면 모서리마다 같은 방식으로 기대한 노멀과 2도 이내 |
| `materials` | 모든 면의 재질 번호가 원본 면과 같다 |
| `labels` | 모든 면의 라벨이 계획과 같다 |

색 속성, 그 밖의 사용자 속성, 변에 붙은 데이터는 **검사하지 않는다**(`reconstruction.not_checked`).

**커스텀 노멀.** Blender에서 메시를 편집하면 커스텀 노멀이 넘어오지 않는다(실제 캐릭터에서 면 모서리 623곳이 최대 68도 틀어져 되돌려졌다). 그래서 절단 후 원본 값으로 다시 써넣고, 저장한 파일에서 읽어 위 기준으로 확인한다.

**셰이프 키.** 셰이프 키가 있는 메시는 `--cut-shape-keys`를 주지 않으면 자르지 않고 `skipped`(사유 `shape_keys_present`)로 남긴다. 생성 메시에서는 셰이프 키가 정확히 보간되는 것을 확인했지만, 이슈가 별도 전략과 테스트가 끝나기 전에는 기본으로 끄라고 했으므로 기본값은 꺼 둔다.

절단을 요청했는데 적용되지 않았으면(`rejected`, `skipped`, `rolled_back`, `failed`) 검토 사유 `boundary_cut_not_applied`가 붙고 종료 코드가 1이다. 정제된 라벨 파일은 그대로 남는다. 잘린 메시에는 면 속성 `mc_segment_label`(0 body, 1 clothing, 2 accessory, 3 unknown)과 `mc_source_face`, 정점 속성 `mc_plan_vertex`가 추가된다.

## 파츠 분리 (`--separate`)

최종 라벨(경계를 잘랐으면 잘린 복사본 `segmented.blend`의 라벨, 아니면 원본의 정제된 라벨)마다 파츠 파일 하나를 쓴다. 면이 하나도 없는 라벨은 파츠가 없다.

1. **분리.** 오브젝트를 복사해 그 라벨이 아닌 면을 지운다. 재질 슬롯은 쓰이지 않는 것까지 순서 그대로 두고, 정점 그룹, 셰이프 키, Armature 모디파이어, 부모 관계도 그대로 둔다. 오브젝트 이름은 `<원본 이름>.<라벨>`이다.
2. **열린 경계는 그대로 둔다.** 다른 라벨의 면과 붙어 있던 변은 파츠에서 열린 변이 된다. 막지도 메우지도 않으며, 의상 아래의 몸도 지우지 않는다. 같은 자리의 정점을 하나로 본(welded) 기준으로, 분리 때문에 열린 변(`cut_boundary_edge_count`)과 원본에서 이미 열려 있던 변(`source_boundary_edge_count`)을 따로 센다.
3. **`unknown` 면은 버리지 않는다.** 별도 파츠(`category: unknown`)로 쓰고, 그 실행 전체를 검토 대상으로 돌린다(`unknown_part`).
4. **검증.** 파츠 파일을 모두 쓴 뒤 **하나씩 다시 열어** 분리 전 메시와 비교한다. 하나라도 어긋나면 모든 파츠 파일을 지우고 `rolled_back`으로 보고한다. 파츠들의 면 수 합이 분리 전 면 수와 다를 때도 같다.
5. **파츠 레코드.** 통과하면 `extract`가 쓰는 것과 같은 형식의 레코드를 쓴다. 원본 에셋을 한 번 더 검사해 스켈레톤 지문을 채운다.

| 검사 | 통과 조건 |
| --- | --- |
| `names` | 정점 그룹, UV 레이어, 셰이프 키, 재질 슬롯의 이름과 순서, Armature, 커스텀 노멀 유무가 같다 |
| `transform` | 오브젝트의 월드 행렬이 같다 |
| `armature` | Armature의 본 이름, 부모, deform 여부, rest 행렬이 같다 |
| `faces` | 파츠의 면이 정확히 그 라벨의 면이고, 정점이 정확히 그 면들의 정점이다 (각각 한 번씩) |
| `positions` / `weights` / `shape_keys` | 정점마다 위치, 모든 정점 그룹의 가중치, 모든 셰이프 키 좌표가 같다 (1e-5) |
| `face_corners` | 면마다 모서리가 분리 전 면의 모서리와 같은 순서(감김 방향)이다 |
| `uvs` | 모든 UV 레이어의 면 모서리 좌표가 같다 |
| `custom_normals` | 커스텀 노멀이 있을 때, 면 모서리마다 분리 전 노멀과 2도 이내 |
| `colors` | 정점 또는 면 모서리 도메인의 색 속성 값이 같다 |
| `materials` | 모든 면의 재질 번호가 같다 |
| `labels` | 파츠의 모든 면이 그 라벨이다 |

그 밖의 사용자 속성과 변에 붙은 데이터는 **검사하지 않는다**(`separation.not_checked`). 면을 지우면 경계 정점에서 Blender가 계산하는 노멀이 달라져 커스텀 노멀이 틀어지므로, 분리 직후 분리 전 값으로 다시 써 넣고 저장된 파일에서 다시 읽어 검사한다.

파츠 메시에는 추적용 속성이 남는다: 면의 `mc_segment_label`(라벨 번호), `mc_source_face`(원본의 면 번호), `mc_base_face`와 정점의 `mc_base_vertex`(분리 전 메시의 번호. 경계를 자르지 않았으면 원본과 같다).

### 파츠 레코드

`parts/<part_id>.json`은 `schemas/part.schema.json`(1.3)을 따른다. `part_id`는 에셋, 오브젝트 이름, 라벨에서 정해지므로 같은 입력이면 같다. `extract`의 레코드와 다른 점:

| 필드 | 값 |
| --- | --- |
| `category` | 라벨 그대로 (`body`, `clothing`, `accessory`, `unknown`). `category_source.method`는 `segmentation` |
| `extraction` | `method: segmentation`, `object_name`, `label` |
| `geometry.cut_boundary_edge_count` | 분리 때문에 열린 변 수 (재질 분할과 같은 필드를 쓴다) |
| `segmentation.method` / `model` | 보고서의 `method`(`topology_only`, `multi_view_masks`)와 `model`(항상 null) |
| `segmentation.label`, `source_object`, `label_source` | 라벨, 라벨이 붙었던 원본 오브젝트, 라벨의 출처(`file`, `vertex_groups`, `views`) |
| `segmentation.boundary_refinement`, `base` | 경계를 잘랐는지(`cut` / `none`), 무엇에서 분리했는지(`segmented.blend` / `source`) |
| `segmentation.source_boundary_edge_count` | 분리 전부터 열려 있던 변 수 |
| `segmentation.review_required`, `review_reasons` | 보고서의 검토 사유. `unknown` 파츠에는 `unknown_label`이 더해진다 |
| `segmentation.preservation` | 검사 결과(`passed`), 수행한 검사 이름, 검사하지 않은 것 |
| `segmentation.confidence` | 그 실행 전체의 신뢰도 점수. 파츠별 점수가 아니다 |
| `file.path` | 에셋 폴더 기준 경로 (`segmentation/parts/<part_id>.blend`) |
| `pose_profile_id`, `pose_status` | `--job-workspace`를 주면 그 작업 폴더의 Pose Profile, 아니면 null |
| `compatibility` | 다른 파츠와 같이 `unknown`. 판정은 호환성 게이트가 한다 |

### 조립으로 넘기기

```powershell
# 1. 포즈를 분류·정규화하고 작업 폴더를 만든다
python -m modularcharacter extract "D:\Assets\character.fbx"
# 2. 그 작업 폴더 안에서 분할하고 분리한다
python -m modularcharacter segment "D:\Assets\character.fbx" --job-workspace "data\output\asset-0123456789abcdef" --labels labels.json --separate
# 3. 작업 폴더 대신 그 안의 segmentation 폴더를 plan에 준다
python -m modularcharacter plan "data\output\asset-0123456789abcdef\segmentation" --target "data\output\asset-0123456789abcdef"
python -m modularcharacter assemble "data\output\assemblies\<assembly_id>\assembly-plan.json"
```

- `--job-workspace`는 그 작업 폴더의 manifest에 적힌 원본 해시가 입력 파일과 같은지 확인하고, 다르면 종료 코드 2로 끝난다. `extract`가 포즈를 A 포즈로 변환했다면 조립에 쓰이는 것은 변환된 에셋이므로, 변환된 파일(`derived/<asset_id>.blend`)과 **그 에셋의** 작업 폴더를 준다.
- `plan`에 작업 폴더를 주면 지금까지와 같이 `extract`의 파츠를, 그 안의 `segmentation` 폴더를 주면 분리한 파츠를 읽는다. 두 가지가 섞이지 않는다.
- **게이트는 느슨해지지 않는다.** 분리한 파츠도 Pose Profile이 통과 상태여야 하고(이슈 #4의 기본 정책), 스켈레톤 지문이 대상과 같아야 하며, `unknown` 파츠는 `category_unknown`으로 거부된다. 여기에 더해 레코드의 `segmentation.review_required`가 참이거나 보존 검사가 통과가 아니면 `segmentation_needs_review`로 거부된다([Compatibility Gate](COMPATIBILITY.md)). `--job-workspace` 없이 분리한 파츠는 Pose Profile이 없어 `pose_unknown`으로 거부된다.
- 검토 대상이 된 분할은 사람이 확인한 뒤 `approve`로 승인을 기록할 수 있다(아래 [검토 결과 승인](#검토-결과-승인)). 승인이 없으면 계속 거부된다.
- 조립 뒤의 `validate`는 분리로 열린 경계를 `seams`에서, 몸과 의상이 겹치는 곳을 `intersections`에서 그대로 보고한다. 분리만으로는 이 검사를 통과하지 못하는 것이 정상이다.

### 한 명령으로 (`run`)

```powershell
python -m modularcharacter run "D:\Assets\character.fbx" --segment-shell-labels shell-labels.json
```

위의 세 단계와 조립·검증·내보내기를 `run`이 차례로 돌리고 보고서 하나(`run-report.json`)를 쓴다([Run](RUN.md)). 라벨 파일은 미리 만들어 둔 것을 준다(`--segment-labels`는 면별, `--segment-shell-labels`는 껍질별). 라벨 대신 낱말 파일을 주면(`--segment-words`) 로컬 모델이 껍질 투표(`--sam2-text`, `--shell-vote`, `--shell-unit raw`, `--unmasked-label unknown`)로 라벨을 정하고, 정하지 못한 껍질이 있으면 분할 단계에서 멈추고, 실행 폴더(`runs/<run_id>/`)에 채워 넣을 파일(`shell-labels-to-complete.json`, 투표 결과의 복사본)과 껍질마다 그림 한 장(`shells/`)을 남긴 뒤 라벨이 없는 껍질 번호를 알려 준다. 그 파일을 채워 `--segment-shell-labels`로 주면 된다. 같은 자리에서 다시 멈춰도 사람이 고친 파일은 덮어쓰지 않는다. 포즈가 변환된 에셋이면 변환된 복사본을 분할한다. 분할이 검토 대상이면 게이트에서 멈추고 어떤 `approve` 명령을 쓸지 알려 준다. 승인한 뒤 같은 입력으로 다시 실행하면, 추출과 분할 결과가 그대로인 한 다시 만들지 않으므로 승인이 유지된다. 경계 절단, 손으로 그린 마스크, 시드와 점 프롬프트는 `run`에서 쓸 수 없고 `segment`를 직접 실행해야 한다.

### 검토 결과 승인

```powershell
python -m modularcharacter approve "data\output\asset-0123456789abcdef" --subject segmentation --reviewer "<이름>" --note "<무엇을 보고 통과시켰는지>"
python -m modularcharacter approve "data\output\asset-0123456789abcdef" --subject pose --reviewer "<이름>"
python -m modularcharacter approve "data\output\asset-0123456789abcdef" --subject segmentation --withdraw
```

- 사람이 검토했다는 기록을 작업 폴더의 `approvals.json`에 남긴다: 누가, 언제, 메모, 받아들인 검토 사유, 그리고 판단 대상 파일(분할 보고서, 모든 파츠 파일과 파츠 레코드)의 SHA-256.
- **승인은 그 파일들에만 유효하다.** `plan`이 해시를 다시 계산해, 하나라도 달라졌으면 승인을 쓰지 않고 전처럼 거부한다. `segment`를 다시 실행하면 보고서가 새로 쓰이므로 승인도 다시 받아야 한다.
- **자동 승인은 없다.** 점수나 구간이 이 기록을 만들지 않으며 `--reviewer`가 없으면 종료 코드 2로 끝난다. 이름은 자유 입력이고 검증하지 않는다.
- **실패는 승인할 수 없다.** `needs_review`가 아닌 분할, 파츠가 만들어지지 않은 분할, 보존 검사가 하나라도 통과가 아닌 파츠, 그리고 `no_labelled_faces`·`optimization_failed`·`face_map_mismatch`·`boundary_cut_not_applied`·`separation_not_completed`·`unknown_part` 사유는 거부된다. 승인할 수 있는 것은 `non_manifold_edges`, `low_confidence`, `views_disagree`처럼 판단이 필요한 사유다.
- 승인해도 보고서와 파츠 레코드는 그대로 `needs_review`다. 계획이 어떤 승인에 기대었는지를 적고(`policy.approvals_used`, 파츠별 `approvals`), 경고를 싣고, 승인 없는 계획과 다른 `assembly_id`를 갖는다. Pose Profile이 검토 대기(`needs_review`)인 경우도 같은 명령으로 승인한다. 기본 게이트와 `--allow-unknown-pose`의 의미는 바뀌지 않았다. 자세한 규칙은 [Compatibility Gate](COMPATIBILITY.md#approvals).

### 작업 폴더의 manifest

`--job-workspace`를 주었거나 `--output-root`가 `extract` 등이 쓰는 작업 폴더의 루트(기본 `data/output`)와 같으면 결과는 그 에셋의 작업 폴더 안 `segmentation/`에 놓인다. 그 폴더에 같은 에셋의 `manifest.json`이 이미 있으면, 실행할 때마다 `stages.segmentation`(상태, 보고서 경로, 파츠 수, 파일 목록)과 `files`의 `segmentation/` 항목을 갱신한다(manifest 스키마 1.3). 다른 단계의 기록은 건드리지 않는다. manifest가 없으면 만들지 않는다.

## 경계 지표

경계는 라벨이 다른 두 면이 공유하는 변(welded 기준)의 집합이다. 보고서의 `boundary.before` / `boundary.after`에 다음을 적는다.

- `edge_count`, `length`, `loop_count`(닫힌 경계), `open_chain_count`(메시 가장자리나 분기점에서 끝나는 경계), `branch_point_count`(경계 변이 셋 이상 만나는 정점), `end_point_count`, `short_edge_count`(중앙값의 10% 미만인 변), `edges_by_label_pair`.
- **`irregularity`(경계 불규칙성)**: 경계 변이 정확히 둘 만나는 정점에서의 **꺾임각 평균(도)**. 메시를 따라 곧게 가는 경계는 0, 정삼각형 한 줄을 지그재그로 가는 경계는 120, 정사각형 계단은 90, 변 n개짜리 원은 360/n이다.
- `irregularity_change`: `(after - before) / before`. -0.5면 절반으로 줄었다는 뜻이다.

**IoU**는 라벨별로 `두 라벨링이 모두 그 라벨인 면 / 어느 한쪽이라도 그 라벨인 면`이며, 면적으로 가중한다(`core/segmentation/labels.py`의 `label_iou`). 정답 라벨이 있어야 하므로 테스트에서만 쓰고 보고서에는 없다.

## 검토 판정

다음 사유가 하나라도 있으면 `status`가 `needs_review`, `review_required`가 참이 되고 종료 코드가 1이다. [신뢰도 점수](#신뢰도-점수)는 이 사유들 위에 하나를 더할 뿐, 사유가 있는 결과를 통과시키지 않는다.

| 사유 | 조건 |
| --- | --- |
| `no_labelled_faces` | 라벨이 붙은 면이 없다 |
| `optimization_failed` | 해법이 실패해 받은 라벨을 유지했다 |
| `unknown_area_too_large` | 정제 후 `unknown` 면적이 2%를 넘는다 |
| `too_much_inferred_without_evidence` | 증거 없이 채운 면적이 5%를 넘는다 |
| `labels_changed_too_much` | 바뀐 면적이 20%를 넘는다 |
| `boundary_branches` | 라벨 쌍이 하나뿐인데 경계가 갈라진다 |
| `non_manifold_edges` | welded 기준으로 세 면 이상이 쓰는 변이 있다 |
| `views_disagree` | 시점끼리 라벨이 엇갈리는 면적이 2%를 넘는다 |
| `face_map_mismatch` | 렌더와 픽셀-면 지도의 실루엣이 1% 넘게 다른 시점이 있다 |
| `boundary_cut_not_applied` | `--boundary-refine cut`을 요청했으나 적용되지 않았다 |
| `separation_not_completed` | `--separate`를 요청했으나 파츠가 남지 않았다 (검사 실패로 되돌림, 또는 Blender 실패) |
| `unknown_part` | `unknown` 라벨의 면이 남아 따로 파츠로 쓰였다 |
| `low_confidence` | 신뢰도 점수가 `--confidence-threshold`보다 낮다 |

**이 임계값과 정제 파라미터는 모두 생성한 메시 하나에서 정한 값이며 실제 캐릭터로 보정되지 않았다.** `completed`는 라벨링이 이 검사를 통과했다는 뜻일 뿐, 라벨이 옳다는 뜻이 아니다. `--separate`로 쓴 파츠 레코드는 이 판정을 그대로 물려받고(`segmentation.review_required`, `review_reasons`), 호환성은 다른 파츠와 같이 `unknown`으로 시작한다. 이 단계가 파츠를 조립용으로 승인하는 일은 없다.

## 신뢰도 점수

라벨이 있는 실행마다 0에서 1 사이의 점수를 `confidence`에, 계산 내역을 `confidence_details`에 적는다. 점수는 아래 인자들의 **곱**이다. 그래서 가장 약한 인자보다 좋을 수 없고, 약한 인자가 여럿이면 함께 깎인다. 그 실행에 해당하지 않는 인자는 `null`로 적고 곱에서 뺀다.

| 인자 | 무엇을 보는가 | 1인 곳 → 0인 곳 |
| --- | --- | --- |
| `known_area` | 정제 후 `unknown`으로 남은 면적 비율 | 0 → 10% |
| `evidence_coverage` | 증거 없이 이웃 라벨로 채운 면적 비율 | 0 → 25% |
| `refinement_stability` | 정제가 바꾼 면적 비율 | 2% 이하 → 40% |
| `boundary_shape` | 최종 경계(잘랐으면 자른 뒤)의 불규칙성. 라벨 쌍이 하나인데 경계가 갈라지면 절반 | 30도 이하 → 90도 |
| `topology` | welded 기준 non-manifold 변이 있으면 0.5 | |
| `view_agreement` | 시점끼리 엇갈린 면적 비율 (마스크를 쓴 실행만) | 0 → 10% |
| `view_coverage` | 어느 시점에서든 보인 면적 비율 (마스크를 쓴 실행만) | |
| `probability_margin` | 면별 확률에서 1위와 2위 라벨의 차이, 면적 평균 (확률이 있을 때만) | |
| `attribute_preservation` | 잘린 복사본과 파츠의 보존 검사가 모두 통과했으면 1, 아니면 0 (검사한 파일이 있을 때만) | |

점수 구간(`band`)은 이슈 #13의 초기 제안 그대로다: 0.90 이상 `auto_approval_candidate`, 0.75 이상 `approval_after_verification`, 0.50 이상 `retry_or_review`, 그 아래 `no_auto_approval`. **구간은 승인이 아니다.** 판정은 `review_required`가 하고, 점수가 높아도 다른 검토 사유가 있으면 검토 대상이다.

**모든 수치는 생성한 메시 하나에서 정한 값이며 실제 캐릭터로 보정되지 않았다.** 그 메시에서 정답 라벨은 1.0, 면의 20%에 잡음을 넣은 톱니 라벨은 정제 후 0.88(정제가 면적의 약 7%를 바꿈)로 기본 임계값에서 검토 대상이 되고, 같은 라벨을 정제 없이 그대로 두면 0.18이다. 실제 캐릭터 한 개(본 그룹을 라벨 대신 사용)는 non-manifold 변 때문에 0.5였다. 이 점수가 실제 분할의 옳고 그름과 얼마나 맞는지는 재지 않았다.

## 측정 결과

생성한 메시(`tests/segmentation_meshes.py`)에서만 측정했다. 몸통 관 하나에 반바지·셔츠·그 둘을 잇는 한 칸 너비 끈이 **같은 표면, 같은 재질**로 붙어 있고, 옆에 떨어진 장신구가 같은 오브젝트에 들어 있다(면 920개). 정답 라벨의 의상 경계 두 고리 안팎 면을 30% 확률로 뒤집고, 안쪽에 틀린 면 5개와 `unknown` 면 6개를 넣은 라벨을 정제했다.

| 난수 시드 | 불규칙성 (전 → 후) | 변화 | 의상 IoU (전 → 후) | 끈 14면 | 장신구 8면 |
| --- | --- | --- | --- | --- | --- |
| 11 | 78.4 → 28.9 | -63% | 0.894 → 0.982 | 유지 | 유지 |
| 12 | 80.3 → 26.4 | -67% | 0.912 → 0.987 | 유지 | 유지 |
| 13 | 82.1 → 27.6 | -66% | 0.894 → 0.980 | 유지 | 유지 |

정답 라벨 자체의 불규칙성은 18.4이다. 얇은 영역 보호를 끄면 같은 입력에서 끈이 통째로 사라진다(테스트로 고정).

### 경계 절단

위 표의 정제된 라벨에 `--boundary-refine cut`을 적용한 결과이다.

| 시드 | 불규칙성 (정제 후 → 절단 후) | 받은 라벨 대비 | 나뉜 면 | 추가된 정점 | 경계가 움직인 최대 거리 |
| --- | --- | --- | --- | --- | --- |
| 11 | 28.9 → 17.1 (-41%) | -78% | 27 | 23 | 0.025 (변 평균 0.052) |
| 12 | 26.4 → 16.4 (-38%) | -80% | 29 | 27 | 0.034 (변 평균 0.053) |
| 13 | 27.6 → 16.3 (-41%) | -80% | 28 | 23 | 0.034 (변 평균 0.053) |

끈과 장신구의 면은 잘리지 않았고, 저장된 파일의 보존 검사는 모두 통과했다. 정답 라벨을 그대로 주면 절단이 계획되지 않는다. 정제하지 않은 톱니 라벨을 바로 자르려 하면 영역 수가 바뀌어 계획이 거부된다.

실제 캐릭터 한 개(면 14,566개, 커스텀 노멀 있음)에서는 150면이 나뉘고 정점 127개가 추가되어 불규칙성이 49.9 → 31.0이 되었고, 커스텀 노멀을 포함한 보존 검사를 모두 통과했다. 여기서도 라벨은 본 정점 그룹을 대신 넣은 것이므로 **의상 경계의 품질이 아니라 절단과 보존이 실제 메시에서 동작한다는 것만** 보여 준다. 잘린 결과를 눈으로 검토하지는 않았다.

### 마스크에서 라벨까지

같은 생성 메시를 8방향, 768픽셀로 그리고, 정답 라벨에서 시점별 마스크를 그려 넣었다(`tests/blender/make_view_masks.py`). **모델이 만든 마스크가 아니다.**

| 마스크 | 융합한 라벨의 의상 IoU | 정제 후 | 불규칙성 | 판정 |
| --- | --- | --- | --- | --- |
| 정답 그대로 | 1.000 (920면 모두 일치) | 1.000 | 18.4 → 18.4 | completed |
| 가장자리를 8픽셀 블록으로 흐트러뜨림 | 0.988 (20면 미정) | 0.999 (1면 틀림) | 47.3 → 18.5 (-61%) | needs_review (`views_disagree`) |
| 뒤쪽 시점 하나만 몸과 의상을 뒤바꿈 | | | | needs_review (`views_disagree`) |

### SAM 2가 그린 마스크

실제로 돌린 결과이다. GTX 1050 Ti(4 GB), Python 3.14.10, torch 2.14.1+cu126, sam2 1.1.0, Blender 4.5.18. 체크포인트는 SAM 2.1 `hiera_tiny`(SHA-256 `7402e0d8…b34be69`)와 `hiera_small`(SHA-256 `6d1aa6f3…5dc4d38`).

같은 생성 메시에 의상은 빨강, 몸은 살색 재질을 입히고(`make_segmentation_fixture.py --paint`), 면 고리 세 개(의상 둘, 몸 하나)와 끈·액세서리 일부만 시드로 주어 8방향, 768픽셀로 실행했다(`--unmasked-label unknown`, 마스크 40개).

| 체크포인트 / 장치 | 융합한 라벨 IoU (몸 / 의상 / 액세서리) | 정제 후 | 끈 14면 | 전체 시간 | 신뢰도 | 판정 |
| --- | --- | --- | --- | --- | --- | --- |
| tiny / CUDA | 1.000 / 0.986 / 1.000 | 0.985 / 0.992 / 1.000 | 8 | 19.7초 | 0.868 | needs_review (`low_confidence`) |
| small / CUDA | 1.000 / 1.000 / 1.000 | 1.000 / 1.000 / 1.000 | 14 | 17.6초 | 0.940 | completed |
| small / CPU | 위와 같음 | 위와 같음 | 14 | 42.8초 | 0.940 | completed |

이 그림은 단색 두 가지라 모델에게 가장 쉬운 경우이다. **실제 캐릭터에서의 품질을 말해 주지 않는다.**

실제 캐릭터 한 개(면 14,566개)의 앞 시점에 점·상자 프롬프트 6개를 손으로 놓아 본 결과(small, CUDA, 4방향, 추론 3.2초, 전체 23초): 가슴 갑옷과 허리띠는 SAM 점수 0.79~0.89로 윤곽이 잡혔고, 장화는 일부만, 장갑 두 개는 점수 0.28과 0.22로 실패했다. 한 시점만 프롬프트를 주었으므로 면의 70%가 증거 없이 남아 `needs_review`였다. 마스크를 눈으로 본 것이며 정답 라벨과 비교한 수치는 없다.

### 낱말로 찾은 마스크

같은 PC에서 Grounding DINO tiny(`model.safetensors` SHA-256 `1a2412ef99bd…`, transformers 5.27.1)와 SAM 2.1 small로 실제로 돌린 결과이다. **정답 라벨이 없어 수치로 품질을 재지 못했고, 아래 평가는 마스크를 렌더에 겹쳐 눈으로 본 것이다.**

실제 캐릭터 한 개(면 14,566개), 8방향 768픽셀, 낱말 `armor, boots, gloves, belt, pants`(의상)와 `face, hair`(몸):

- 상자 54개를 찾아 46개를 썼다. 버린 8개는 모두 `armor`가 캐릭터 전체에 맞은 것(`covers_the_figure`)이다. 그래서 가슴 갑옷과 어깨 갑옷은 마스크를 받지 못했다.
- 장갑, 장화, 허리띠와 하의, 머리카락은 거의 모든 시점에서 윤곽이 맞았다. SAM 점수 0.89~0.98.
- 틀린 것: 뒤 시점의 `pants` 상자가 허벅지와 엉덩이의 맨살까지 의상으로 칠했다. 옆 시점에서 손이 `face`로, 허리띠 부근이 `gloves`로 검출되었다. 뒤 시점의 머리카락은 찾지 못했다.
- 융합 결과: 라벨을 받은 면적 23%(몸 3.8%, 의상 19.3%), 시점끼리 충돌한 면적 1.1%. 정제 뒤 몸 21.5%, 의상 59.6%, 미정 18.9%. 판정은 `needs_review`(`unknown_area_too_large`, `too_much_inferred_without_evidence`, `boundary_branches`, `non_manifold_edges`, `low_confidence`), 신뢰도 0.0. 모델 추론 47초, 전체 약 100초.

낱말은 이름 붙일 수 있는 부위만 찾는다. 맨살 전체나 "갑옷이 아닌 나머지"는 찾지 못하므로, 이 결과는 검토와 보완(시드나 마스크 추가)의 출발점이지 완성된 분할이 아니다.

같은 낱말에 손으로 찍은 점·상자 7개(앞: 배와 허벅지의 맨살, 가슴 갑옷 / 뒤: 망토, 엉덩이의 맨살)를 `--sam2-prompts`로 함께 주었다. 앞의 가슴 갑옷(SAM 점수 0.85)과 배, 뒤의 망토(0.94)와 맨살(0.90)이 칠해졌고, 앞 허벅지 둘은 점수 0.72~0.81로 일부만 잡혔다. 라벨을 받은 면적 23% → 27%(몸 7.4%, 의상 19.8%), 정제 뒤 몸 23.3%, 의상 67.7%, 미정 8.9%. 판정은 여전히 `needs_review`, 신뢰도 0.0이다. 점을 두 시점에만 찍었고, 어느 시점에서도 보이지 않는 면이 26%이기 때문이다. 이것도 눈으로 본 평가이다.

같은 실행에 `--shell-evidence`를 더했다. 이 캐릭터는 껍질 63개로 이뤄져 있고, 어느 시점에서도 보이지 않는 면(면적 26%)은 모두 일부라도 보이는 껍질에 속한다. 조건을 만족한 껍질은 17개로(어느 부위인지는 확인하지 않았다), 1,488면(면적 3.4%; 관측되지 않은 면 1,182개, 미정 306개)이 껍질에서 라벨을 받았다. 43개는 보인 부분에 마스크가 모자라서(`not_decided_enough`), 3개는 너무 조금 보여서 해당하지 않았다. 판정과 신뢰도는 그대로(`needs_review`, 0.0)이다. 마스크가 껍질 대부분을 덮어야 효과가 있으므로, 지금의 마스크 품질에서는 보탬이 작다.

단색으로 칠한 생성 메시(원통 모양)에서는 통하지 않았다. `red cloth`와 `skin`이 대부분 메시 전체에 맞아 버려졌고, 정제 후 IoU는 몸 0.57, 의상 0.62였다. 검출기는 사람처럼 보이지 않는 형상에서 부위를 찾지 못한다. 그래서 낱말 경로에는 정답과 비교한 수치가 없다.

### 껍질 라벨을 기준으로 잰 모델 마스크

위의 실제 캐릭터에 `--list-shells`를 실행해(41초) 껍질 63개의 그림을 보고 껍질마다 라벨을 정했다: 피부 둘, 머리카락 셋, 눈 둘은 `body`, 나머지 56개는 `clothing`. **이 라벨은 이 문서를 쓴 쪽이 그림을 보고 정한 것이고, 에셋을 만든 사람이나 프로젝트 소유자가 확인한 정답이 아니다.** 껍질 63개가 모두 한 가지만 담고 있다고 본 것도 그림으로 판단한 것이다.

이 라벨로 분할하면 몸 15.9%, 의상 84.1%, 미정 0%이고, 껍질 63개가 모두 한 라벨이라 면을 자르지 않고 나눌 수 있다. 판정은 `needs_review`(`non_manifold_edges`, `low_confidence`), 신뢰도 0.5이다. 걸리는 것은 원본 메시의 비다양체 모서리뿐이다.

이를 기준으로 앞의 모델 실행들을 면적 기준으로 비교했다.

| 실행 | 단계 | 라벨 받은 면적 | 그중 틀린 면적 | 몸 IoU | 의상 IoU |
| --- | --- | --- | --- | --- | --- |
| 낱말만 | 융합 | 23.1% | 2.4% | 0.21 | 0.23 |
| 낱말만 | 정제 후 | 81.1% | 29.9% | 0.21 | 0.54 |
| 낱말 + 점 7개 | 융합 | 27.2% | 2.0% | 0.44 | 0.23 |
| 낱말 + 점 7개 | 정제 후 | 91.1% | 11.1% | 0.59 | 0.78 |
| 낱말 + 점 7개 + 껍질 증거 | 융합 | 30.6% | 1.8% | 0.44 | 0.27 |
| 낱말 + 점 7개 + 껍질 증거 | 정제 후 | 91.1% | 11.0% | 0.59 | 0.78 |

- **모델 마스크가 라벨을 준 곳은 98% 맞다.** 문제는 덮는 면적이 적다는 것이다.
- **틀린 라벨은 대부분 정제가 증거 없는 면을 이웃에서 채울 때 생긴다**(2% → 11~30%). 이 캐릭터처럼 껍질로 이뤄진 메시에서는 이웃 채우기보다 껍질 단위로 정하는 쪽이 맞다는 뜻이다.
- 이슈가 요구한 IoU 0.90에는 어느 실행도 미치지 못한다.

같은 낱말과 점 7개에 `--shell-vote`를 주면 달라진다. 껍질 63개 가운데 35개가 정해지고(27개는 증거 부족, 1개는 라벨 불일치), 정해진 35개에 기준과 다른 것은 없었다.

| 실행 | 라벨 받은 면적 | 그중 틀린 면적 | 몸 IoU | 의상 IoU |
| --- | --- | --- | --- | --- |
| 낱말 + 점 7개, 이웃 채우기 (정제 후) | 91.1% | 11.1% | 0.59 | 0.78 |
| 낱말 + 점 7개, 껍질 투표 | 57.4% | 0.0% | 1.00 | 0.49 |

껍질 투표는 틀린 라벨을 없애는 대신 모르는 것을 모른다고 남긴다(면적 42.6% 미정, 판정 `needs_review`). 남은 28개 껍질은 사람이 그림을 보고 채운다. 63개를 모두 보는 대신 28개만 보면 된다. 의상 IoU가 낮은 것은 틀려서가 아니라 아직 라벨이 없는 의상 껍질이 많아서이다. 기준 라벨이 껍질 단위로 만들어졌으므로 이 비교는 껍질 투표에 유리하다는 점도 감안해야 한다.

### 실제 캐릭터를 분리와 계획까지

같은 캐릭터를 `extract`로 작업 폴더를 만들고(T-포즈라 A-포즈 복사본이 만들어진다), 그 복사본을 `--job-workspace`, `--shell-labels`(위의 기준 라벨), `--separate`로 분할했다. 껍질 번호는 복사본에서도 같았다(몸 3,162면이 일치).

- 파츠 둘이 쓰였다: 몸 3,162면, 의상 11,404면. 껍질 경계에서 나뉘므로 **열린 모서리 0개**, 자른 면 0개. 두 파츠 모두 이름·변환·아마추어·면·위치·가중치·셰이프 키·면 모서리·UV·커스텀 노멀·색·재질·라벨 검사를 통과했다. 8초.
- 판정은 `needs_review`(`non_manifold_edges`, `low_confidence`), 신뢰도 0.5.
- `plan`은 두 파츠를 모두 거절했다: `pose_not_validated`(A-포즈 변환 결과가 검토 대기)와 `segmentation_needs_review`. 둘 다 설계대로다.
- `approve`를 시험하려고 두 검토에 **개발용 시험 승인**을 기록했다(검토자 이름을 "assistant (development run)"으로 적었다. 에셋을 아는 사람의 실제 승인이 아니며, 이 결과를 승인된 조립으로 볼 수 없다). 분할 승인만으로는 `pose_not_validated`가 남았고, 포즈 승인까지 기록하자 계획이 두 파츠를 모두 받았다.
- `assemble`은 성공했다: 두 파츠가 한 스켈레톤 위에 놓였고 범주 검사를 통과했다. 실제 캐릭터의 분리 파츠가 조립된 첫 실행이다.
- `validate`는 `needs_review`였다: 몸과 의상 사이에 교차하는 면 쌍 587개(몸의 면 244개로 몸 면적의 31.8 %, 의상의 면 282개로 의상 면적의 4.1 %. 골반·가슴·허벅지 뼈 쪽에 몰려 있고, 교차하는 면의 꼭짓점은 상대 표면에서 최대 5.0 cm, 키의 2.9 % 떨어져 있다. `review/intersections.blend`에 교차 면이 빨갛게 칠해진다), 열린 경계 모서리 426개와 876개(분리는 모서리를 열지 않았으므로 원본에 이미 열려 있던 것). 검증 한계값은 보정되지 않았다(이슈 #8). 검증 결과는 승인 대상이 아니다.
- `export`는 계획이 검증되지 않았다는 이유로 거부했다. 진단용으로 `--allow-unvalidated`를 주면 파일은 쓰인다: 합친 FBX 하나, 파츠 FBX 둘, 검토용 GLB. 매니페스트는 `validated: false`이고, 계획이 기댄 승인 둘을 `approvals_used`에 적는다. 두 파츠가 같은 재질의 복사본을 하나씩 가져와 텍스처 셋이 두 번씩(여섯 파일) 쓰이던 것은 내용이 같은 이미지를 한 번만 쓰도록 고쳐 세 파일이 되었다. **이 내보내기는 검증되지 않은 진단 결과이며, Unreal로 가져와 보지 않았다.**

보고서의 `non_manifold_edges`는 비다양체 모서리(용접 후 면 셋 이상이 공유하는 모서리)가 라벨에 대해 어디에 있는지 적는다. 이 캐릭터의 30개는 **모두 의상 껍질 2개 안에 있고, 서로 다른 라벨이 만나는 곳에는 하나도 없다**(`between_labels` 0). 몸 파츠에는 없다. 이 항목은 설명일 뿐 판정을 바꾸지 않는다. 그런 모서리가 있으면 여전히 전체가 검토로 간다.

### 실제 캐릭터

실제 캐릭터는 **실행 여부와 관측 범위만** 확인했다. 마스크를 준 적이 없으므로 분할 품질에 대해서는 아무것도 말해 주지 않는다.

서드파티 캐릭터 한 개(단일 메시 오브젝트, T 포즈, 면 14,566개)를 그렸을 때 모든 시점을 합쳐 4픽셀 이상 보이는 면의 수:

| 해상도 | 4방향 | 8방향 | 10방향 | 걸린 시간 |
| --- | --- | --- | --- | --- |
| 768 | 7,092 (49%) | 8,970 (62%) | 9,612 (66%) | 8방향 16초 |
| 2048 | 9,647 (66%) | 11,026 (76%) | 11,495 (79%) | 10방향 93초 |

2048픽셀 10방향에서도 2,582면(18%)은 한 픽셀도 보이지 않는다. 겹친 의상 아래, 팔 안쪽, 머리카락 안쪽 면이다. **기본 설정으로는 면의 3분의 1 이상이 증거 없이 이웃 라벨을 받게 되고, 그 면적이 5%를 넘으면 검토 대상이 된다.** 위 숫자는 면 수 기준이며 면적 기준으로는 재지 않았다.

같은 캐릭터에 본 정점 그룹 네 개(엉덩이·척추)를 `clothing` 대신으로 주고 `--boundary-refine cut --separate`를 실행했을 때: 184면이 잘려 14,750면이 되었고, body 11,622면과 clothing 3,128면 두 파츠로 나뉘었으며 각각 226개의 변이 열렸다. 커스텀 노멀을 포함한 모든 보존 검사를 통과했고 전체 10초가 걸렸다. 이 메시에는 non-manifold 변이 있어 결과는 `needs_review`였다. 노멀을 다시 써 넣는 처리를 끄고 돌리면 두 파츠에서 면 모서리 438개와 483개가 최대 61도와 96도 틀어져 검사가 실패하고 파츠가 지워졌다. **파츠를 눈으로 확인하지 않았고, 라벨이 의상이 아니므로 분할 품질에 대해서는 아무것도 말해 주지 않는다.**

정제 단계는 같은 캐릭터에서 분석과 정제가 3.5초에 끝났고, 이 오브젝트는 raw 73개, welded 63개 조각이며 welded 기준 non-manifold 변이 30개였다. 라벨로는 본 정점 그룹을 대신 넣었으므로 분할 품질에 대해서는 아무것도 말해 주지 않는다.

실행 환경: Blender 4.5.18 LTS(내장 Python 3.11), 저장소 Python 3.14, Windows. [SAM 2가 그린 마스크](#sam-2가-그린-마스크) 절을 빼면 모델·GPU는 쓰지 않았다.

### 정답 라벨과 채점

**실제 캐릭터 네 명을 정답 라벨과 비교해 잰 결과이다(2026-12-22, Blender 5.3.0, SAM 2.1 small + Grounding DINO tiny, GTX 1060 6 GB).** 앞 절들의 모델 실행은 눈으로 보거나 사람이 껍질마다 정한 라벨과 비교했지만, 여기서는 정답이 에셋을 만든 사람에게서 온다.

**정답을 만드는 법.** 몸·옷·장비를 따로 오브젝트로 만든 캐릭터가 많다. 그 오브젝트들을 메시 하나로 합치면(`tools/segmentation_truth.py`), 단일 메시 분할 문제가 되고 답은 원작자가 이미 정해 둔 셈이다. 면마다 어느 오브젝트(필요하면 어느 재질)에서 왔는지가 그 면의 정답이다. 오브젝트마다 라벨을 적은 규칙 파일은 `data/ground_truth/segmentation/<캐릭터>.json`에 있다. 규칙 파일에는 원본 파일과 압축 파일의 SHA-256, 텍스처 폴더, 제외한 오브젝트와 이유, 누가 언제 라벨을 정했는지가 들어 있다. 규칙이 없는 면이 하나라도 있으면 아무것도 쓰지 않는다. 합친 메시를 만들 때 쓴 면 속성은 저장 전에 지워서 `segment`가 정답을 볼 수 없다(테스트로 고정).

```powershell
python tools/segmentation_truth.py data/ground_truth/segmentation/black_maria.json --input <압축을 푼 폴더>\source\BlackMaria.fbx
python -m modularcharacter segment data/processed/segmentation-truth/black_maria/joined.blend `
    --sam2-text data/ground_truth/segmentation/words-v2.json --unmasked-label unknown --shell-vote --shell-unit raw
python -m modularcharacter segment-score <segmentation 폴더> --truth data/processed/segmentation-truth/black_maria/truth.json
```

`segment-score`는 `segmentation-score.json`(스키마 `segmentation-score.schema.json`)을 쓴다. 단계(`evidence` = 정제 전, `refined` = 정제 후)마다 다음을 **면적 기준으로** 적는다. 정답이 `unknown`인 면은 채점하지 않는다.

- `labelled_area_ratio`: 라벨을 받은 면적, `wrong_share_of_labelled`: 그중 틀린 비율, `accuracy`, 라벨별 precision·recall·IoU, 정답×결과 혼동 행렬.
- `boundary`: 경계 변 길이 기준 precision·recall·F. 상대 경계에서 면 `--rings`(기본 2)개 안이면 찾은 것으로 친다. 오브젝트를 합친 메시는 라벨 경계가 대부분 껍질 사이에 있어 면 그래프 위에 경계가 없으므로 `null`이 흔하다.
- `shells`: 껍질(welded)마다 전부 맞았는지, 틀린 라벨이 하나라도 있는지.

**오브젝트 하나에 몸과 옷이 섞여 있으면** 규칙에 `connected_to`로 면 번호를 적는다. 그 면과 정점으로 이어진 조각 전체에 규칙이 적용되고, 위에서부터 처음 맞는 규칙이 쓰인다. Nova의 배·등과 허벅지가 그렇다(2026-12-24에 고침. 이 절의 Nova 수치는 고친 정답으로 다시 채점한 것이다).

**정답의 한계.** 오브젝트마다 라벨을 정한 것은 이 문서를 쓴 쪽(개발 중의 assistant)이 오브젝트별 그림을 보고 한 일이고, 에셋을 만든 사람이나 프로젝트 소유자가 확인하지 않았다(`confirmed_by_owner: false`). 머리카락·눈·치아는 `body`, 무기·방패와 머리 장식 하나는 `accessory`, 나머지 옷·갑옷·신발은 `clothing`으로 했다. 오브젝트를 합친 메시는 본래 껍질로 나뉘어 있으므로, 몸에 옷이 한 표면으로 붙은 메시(Mixamo 캐릭터 여섯 명이 그렇다)보다 쉬운 문제이다. 그런 메시의 정답은 아직 없다.

| 캐릭터 | 면 | 오브젝트 | 정답 면적 (몸 / 의상 / 액세서리) | 비고 |
|---|---|---|---|---|
| BlackMaria | 27,964 | 5 | 54.7% / 45.3% / 0 | 리깅됨, 텍스처 있음 |
| Nova | 105,038 | 14 | 35.0% / 65.0% / 0 | 리깅됨, 텍스처 있음 |
| Guardian | 157,577 | 13 (+ 면 없는 1) | 17.7% / 68.0% / 14.2% | 리깅됨; 압축 파일에 망토·하의·방패 등의 텍스처가 없어 그 부분은 텍스처 없이 그려진다 |
| Spartan | 177,554 | 8 | 29.1% / 47.4% / 23.5% | 리깅됨, GLB에 텍스처 포함; 이 도구로 읽으면 보조 구(Icosphere)는 나타나지 않는다 |

**프로토콜.** 모든 캐릭터에 **같은 낱말 목록**을 쓰고 캐릭터마다 바꾸지 않았다. 8방향 768픽셀, `--unmasked-label unknown`. 세 가지를 비교했다: 이웃 채우기(껍질 투표 없이 정제), welded 껍질 투표, raw 껍질 투표(`--shell-unit raw`, 아래). 같은 입력을 다시 돌리면 같은 수치가 나왔다(BlackMaria에서 두 번 확인).

낱말 목록 v1(`words-v1.json`: 의상 12개, 몸 4개)에는 액세서리 낱말이 없었다. 그래서 Spartan의 방패·검(면적 23%)이 모두 의상으로 칠해졌다. 이는 프로토콜의 결함이다:

| 캐릭터 | 변형 | 라벨 받은 면적 | 그중 틀림 | 몸 IoU | 의상 IoU | 액세서리 IoU | 전부 맞은 껍질 | 틀린 라벨이 있는 껍질 | 신뢰도 |
|---|---|---|---|---|---|---|---|---|---|
| BlackMaria | 이웃 채우기 | 94.9% | 23.3% | 0.54 | 0.65 | — | 127/281 | 10 | 0.0 |
| BlackMaria | 투표 welded | 90.8% | 26.5% | 0.45 | 0.61 | — | 127/281 | 4 | 0.0221 |
| BlackMaria | 투표 raw | 76.4% | 14.9% | 0.43 | 0.74 | — | 127/281 | 5 | 0.0 |
| Nova | 이웃 채우기 | 84.5% | 16.0% | 0.55 | 0.66 | — | 306/1148 | 56 | 0.0 |
| Nova | 투표 welded | 44.3% | 0.3% | 0.37 | 0.48 | — | 263/1148 | 38 | 0.0 |
| Nova | 투표 raw | 44.0% | 0.3% | 0.36 | 0.48 | — | 234/1148 | 38 | 0.0 |
| Guardian | 이웃 채우기 | 67.1% | 34.0% | 0.23 | 0.45 | 0.00 | 367/850 | 18 | 0.0 |
| Guardian | 투표 welded | 39.9% | 13.8% | 0.11 | 0.44 | 0.00 | 290/850 | 2 | 0.0 |
| Guardian | 투표 raw | 40.6% | 13.6% | 0.15 | 0.44 | 0.00 | 290/850 | 2 | 0.0 |
| Spartan | 이웃 채우기 | 95.6% | 51.8% | 0.12 | 0.45 | 0.00 | 59/138 | 13 | 0.0 |
| Spartan | 투표 welded | 55.7% | 36.3% | 0.04 | 0.51 | 0.00 | 40/138 | 4 | 0.0 |
| Spartan | 투표 raw | 68.8% | 48.4% | 0.04 | 0.43 | 0.00 | 40/138 | 5 | 0.0 |

v2(`words-v2.json`)는 액세서리 낱말 다섯 개(`shield, sword, axe, weapon, bag`)를 더한 것이다. **v1의 결과를 본 뒤 고친 목록이라는 점을 감안해야 한다.** 다만 캐릭터마다 맞춘 것은 아니다:

| 캐릭터 | 변형 | 라벨 받은 면적 | 그중 틀림 | 몸 IoU | 의상 IoU | 액세서리 IoU | 전부 맞은 껍질 | 틀린 라벨이 있는 껍질 | 신뢰도 |
|---|---|---|---|---|---|---|---|---|---|
| BlackMaria | 이웃 채우기 | 94.9% | 23.5% | 0.55 | 0.65 | 0.00 | 127/281 | 10 | 0.0 |
| BlackMaria | 투표 welded | 90.8% | 26.5% | 0.45 | 0.61 | — | 127/281 | 4 | 0.0244 |
| BlackMaria | 투표 raw | 67.2% | 2.9% | 0.44 | 0.88 | — | 127/281 | 5 | 0.0 |
| Nova | 이웃 채우기 | 85.6% | 17.2% | 0.65 | 0.64 | 0.00 | 265/1148 | 78 | 0.0 |
| Nova | 투표 welded | 49.6% | 2.5% | 0.39 | 0.53 | 0.00 | 236/1148 | 48 | 0.0 |
| Nova | 투표 raw | 47.3% | 1.9% | 0.37 | 0.51 | 0.00 | 210/1148 | 49 | 0.0 |
| Guardian | 이웃 채우기 | 70.3% | 31.0% | 0.24 | 0.47 | 0.15 | 392/850 | 28 | 0.0 |
| Guardian | 투표 welded | 49.4% | 23.9% | 0.11 | 0.44 | 0.05 | 323/850 | 13 | 0.0 |
| Guardian | 투표 raw | 50.1% | 23.5% | 0.15 | 0.44 | 0.05 | 323/850 | 13 | 0.0 |
| Spartan | 이웃 채우기 | 97.6% | 33.3% | 0.07 | 0.56 | 0.78 | 60/138 | 14 | 0.0 |
| Spartan | 투표 welded | 75.5% | 37.6% | 0.04 | 0.47 | 0.46 | 42/138 | 5 | 0.0 |
| Spartan | 투표 raw | 62.3% | 24.4% | 0.04 | 0.57 | 0.46 | 42/138 | 5 | 0.0 |

틀린 비율은 정제 후 라벨을 받은 면적 가운데 정답과 다른 면적의 비율이다. 껍질 수는 welded 기준이다. 위 두 표의 투표는 그때의 기준 (0.05, 0.8)으로 돌렸다. 기본값은 그 뒤 (0.2, 0.99)로 바뀌었다([투표 기준의 보정](#투표-기준의-보정)).

- **이웃 채우기는 라벨을 많이 주는 대신 4분의 1에서 3분의 1을 틀린다**(v2: 17~33%). 증거 없는 면을 이웃에서 채우기 때문이다. 앞의 g1 측정(11~30%)과 같은 결론이다.
- **raw 껍질 투표는 네 명 모두에서 welded 투표보다 틀린 비율이 같거나 낮았다**(v2: 26.5→2.9%, 2.5→1.9%, 23.9→23.5%, 37.6→24.4%). BlackMaria는 몸·바디수트·스타킹이 같은 위치의 정점을 공유해 welded 껍질 하나(면적 63.6%)로 합쳐졌고, 그 껍질 전체가 의상으로 정해졌다. raw 조각 381개는 모두 정답 라벨이 하나뿐이었다.
- **낱말만으로는 맨살을 찾지 못한다.** 몸 IoU가 모든 실행에서 0.04~0.65이다([피부색](#피부색---skin-colour-선택)을 더하면 오른다). `bare skin`, `face`, `hand`는 몸의 일부만 찾고, 맨살 대부분은 증거 없이 남거나(raw 투표) 이웃의 의상 라벨을 받는다(이웃 채우기). Spartan은 근육이 조각된 맨몸 조각의 13%가 의상으로 정해졌다(갑옷 낱말의 상자가 몸통을 덮었다).
- **낱말 목록에 민감하다.** BlackMaria의 raw 투표는 v1에서 14.9%, v2에서 2.9%를 틀렸다. 더한 낱말은 액세서리뿐인데, Grounding DINO에 주는 글 전체가 바뀌어 다른 상자가 나왔기 때문이다. 목록 하나의 결과로 방법 전체를 판단하면 안 된다.
- **신뢰도 점수는 결과를 구별하지 못한다.** 틀린 비율이 3%든 38%든 모든 실행의 신뢰도가 0~0.02이고, 모두 `needs_review`이다. 잘못 통과하는 결과는 없지만(실패 쪽으로 닫혀 있다), 점수로 좋은 결과를 고를 수는 없다. 구간과 인자는 보정되지 않은 채이다.
- **어느 실행도 검토 없이 쓸 수 있는 수준이 아니다.** 이슈 #13이 요구한 IoU 0.90에 미치는 실행은 없다.
- 시간: 면 2.8만 개 35초, 10.5만 개 61초, 15.8만 개 78초, 17.8만 개 88초(모델 추론, 렌더, 분석, 정제 포함).

### 투표 기준의 보정

껍질 투표의 두 기준을 위의 네 캐릭터로 정했다. 이웃 채우기 실행의 `labels-input.json`(투표 전 융합 라벨)에 투표만 다시 적용하면 모델을 다시 돌리지 않고 기준을 바꿔 볼 수 있다. 옛 기준 (0.05, 0.8)에서 이 방법은 실제 실행과 같은 수치를 냈다. 낱말 v2, raw 껍질, 라벨 받은 면적 / 그중 틀린 비율:

| `min_decided_share`, `min_agreement` | BlackMaria | Nova | Guardian | Spartan |
|---|---|---|---|---|
| 0.05, 0.8 (옛 기본값) | 67.2% / 2.9% | 47.3% / 1.9% | 50.1% / 23.5% | 62.3% / 24.4% |
| 0.1, 0.99 | 60.1% / 1.8% | 34.2% / 2.2% | 39.4% / 12.4% | 46.1% / 0.4% |
| 0.2, 0.95 | 58.1% / 0.6% | 30.9% / 0.3% | 30.7% / 2.2% | 40.6% / 3.7% |
| **0.2, 0.99 (새 기본값)** | 57.3% / 0.6% | 29.2% / 0.3% | 30.6% / 2.2% | 39.1% / 0.0% |
| 0.3, 0.99 | 32.6% / 0.9% | 27.1% / 0.2% | 27.4% / 1.0% | 34.7% / 0.0% |
| 0.5, 0.8 | 22.0% / 0.6% | 14.6% / 0.2% | 5.6% / 0.0% | 17.6% / 0.0% |

(0.05~0.5 × 0.8~0.99의 20가지를 보았다.) **목표는 틀린 라벨을 적게 하는 것이다.** 투표가 남긴 껍질은 사람에게 가지만, 틀린 라벨은 아무도 모르게 지나간다. 새 기본값에서 네 명 모두 틀린 비율이 2.2% 이하이고, 대신 라벨 받는 면적이 29~57%로 줄었다.

과적합을 보려고 한 명씩 빼고, 나머지 셋에서 틀린 비율이 모두 3% 이하인 기준 가운데 라벨 면적이 가장 큰 것을 골라 뺀 한 명에 적용했다. 고친 Nova 정답으로 다시 하면 BlackMaria나 Nova를 뺐을 때는 (0.2, 0.99)가 골라졌고 0.6%, 0.3%가 틀렸다. Spartan을 빼면 (0.2, 0.95)가 골라져 3.7%, Guardian을 빼면 (0.1, 0.99)가 골라져 12.4%가 틀렸다. 즉 한도 3%가 지켜진 것은 네 번 중 두 번이다(고치기 전에는 세 번이라고 적었다). **네 명은 적은 수이고 정답은 오브젝트를 합친 메시에서 왔다.** 몸과 옷이 한 표면인 메시에서는 다시 재야 한다.

### 피부색 (`--skin-colour`, 선택)

낱말은 맨살을 거의 찾지 못한다. 그래서 캐릭터마다 **자기 피부색**을 배운다. 모델이 아니라 색 규칙이다. 2026-12-24에 방법을 바꾸었다(옛 방법은 아래).

1. **조명 없는 색으로 본다.** 시점마다 표면의 색만 그린 `<시점>_albedo.png`를 더 만든다. 조명을 받은 렌더에서는 같은 피부도 여러 색이 된다. 색은 밝기를 포함한 L\*a\*b\*로 비교한다. 색조만으로는 피부와 갈색 옷감이 나뉘지 않았다.
2. **표본**은 `--skin-phrases`(기본 `face, hand, bare skin`)의 마스크가 덮은 메시 픽셀에서 다른 라벨의 마스크가 덮은 곳을 뺀 것이다. 뒤쪽 시점(`back*`)의 `face`는 버린다. 뒤에서는 얼굴이 보이지 않으므로 잘못 잡은 것이다.
3. **가장 흔한 색을 찾는다.** 앞쪽 세 시점의 얼굴 마스크는 가운데(행 40%, 열 60%)만 쓴다. 코와 볼이 있는 곳이고, 머리카락·수염·두건은 그 둘레에 있다. 다른 낱말의 마스크는 전체를 쓴다. 마스크는 크기와 상관없이 똑같이 센다. 앞쪽 얼굴이 없으면 표본 전체에서 찾는다.
4. **퍼진 정도**(밝고 어두운 피부)는 표본 전체에서 재되, 표준편차를 L\* 8, a\* 3, b\* 3으로 제한하고 중심이 3 넘게 움직이지 못하게 한다.
5. 마할라노비스 거리 제곱이 `--skin-threshold`(기본 6.25) 안인 메시 픽셀이 시점마다 `<시점>_body_skin.png` 마스크가 된다(confidence 0.9).
6. **배운 색이 확실하면 옷 마스크보다 우선한다.** 3의 표본 가운데 60% 이상이 그 색 둘레에 있을 때(`certain`)만 그렇게 하고, 옷 마스크 파일에서 그 픽셀을 뺀다. 옷 낱말의 상자가 옆의 맨살까지 덮는 일이 잦기 때문이다. 확실하지 않으면 다른 라벨의 마스크가 덮은 픽셀은 그대로 둔다.

표본이 500픽셀 미만이면 마스크를 만들지 않는다(`too_few_samples`). 배운 색, `sample_share`, `certain`, 옷 마스크에서 뺀 픽셀 수는 보고서의 `vision.model.skin_colour`에 남는다.

**결과(2026-12-24, 낱말 v2, 실제 실행).** 투표 raw는 기본 기준 (0.2, 0.99)이고, 이웃 채우기 실행의 융합 라벨에 투표만 다시 적용한 값이다. Spartan과 Alethea는 투표까지 실제로 실행해 같은 값을 확인했다. Roman과 Alethea는 규칙과 값을 정하는 데 쓰지 않은 캐릭터이다.

| 캐릭터 | 피부색 | 채우기: 라벨 받은 면적 / 틀림 | 몸 IoU | 의상 IoU | 투표 raw: 라벨 받은 면적 / 틀림 | 몸 IoU |
|---|---|---|---|---|---|---|
| BlackMaria | 없음 | 94.9% / 23.5% | 0.55 | 0.65 | 57.3% / 0.6% | 0.36 |
| BlackMaria | 있음 | 95.7% / 5.9% | 0.85 | 0.88 | 77.9% / 0.4% | 0.73 |
| Nova | 없음 | 85.6% / 17.2% | 0.65 | 0.64 | 29.2% / 0.3% | 0.16 |
| Nova | 있음 | 87.6% / 10.5% | 0.84 | 0.69 | 33.4% / 0.4% | 0.28 |
| Guardian | 없음 | 70.3% / 31.0% | 0.24 | 0.47 | 30.6% / 2.2% | 0.06 |
| Guardian | 있음 (불확실) | 70.3% / 22.8% | 0.55 | 0.50 | 30.6% / 2.2% | 0.06 |
| Spartan | 없음 | 97.6% / 33.3% | 0.07 | 0.56 | 39.1% / 0.0% | 0.00 |
| Spartan | 있음 | 97.6% / 7.4% | 0.87 | 0.82 | 52.3% / 0.0% | 0.45 |
| **Roman** (미사용) | 없음 | 94.9% / 13.2% | 0.24 | 0.82 | 34.4% / 0.0% | 0.00 |
| **Roman** (미사용) | 있음 | 99.1% / 6.1% | 0.77 | 0.91 | 34.2% / 0.0% | 0.00 |
| **Alethea** (미사용) | 없음 | 88.4% / 24.6% | 0.46 | 0.62 | 17.9% / 2.3% | 0.19 |
| **Alethea** (미사용) | 있음 | 88.4% / 11.1% | 0.71 | 0.75 | 30.8% / 1.3% | 0.45 |

- **이웃 채우기의 틀린 비율이 여섯 명 모두에서 줄었고**, 투표의 틀린 비율은 최대 2.2%로 그대로이다(Nova만 0.3→0.4%). 임계값 4, 6.25, 9의 결과는 거의 같았다.
- **생성 캐릭터에서는 이득이 거의 없다.** 사람이 고친 라벨이 있는 세 명에게 저장된 마스크로 융합과 투표만 다시 해 보았다. 해적 둘은 틀린 비율이 거의 그대로이고(투표 전 증거에서 3.4→3.6%, 4.0→4.1%), 색이 불확실하다고 판정되었다(0.42, 0.48). Yi는 앞에서 얼굴을 하나도 찾지 못해 피부색을 배우지 않는다.
- **3번의 얼굴 가운데 규칙, 2번의 뒤쪽 제외, 6번의 60%는 이 생성 캐릭터들의 실패를 보고 넣었다.** 규칙이 없을 때는 해적의 수염과 Yi의 투구에서 거의 검은 "피부색"을 배워 옷을 몸으로 만들었다. 따라서 이 셋은 독립된 검증이 아니다. 독립된 검증은 Roman과 Alethea 두 명뿐이고, 두 명의 정답도 개발 중에 오브젝트별 그림을 보고 정했으며 저장소에 규칙 파일이 없다.
- 피부와 같은 색의 옷은 여전히 구별하지 못한다. Roman에서는 피부색으로 잡힌 픽셀의 약 12%가 칼집 같은 액세서리와 옷이었다. 사람이 아닌 피부색이나 무늬 있는 피부는 시험하지 않았다.
- **기본값은 꺼져 있다.** 생성 캐릭터에서 이득이 확인되지 않았고, 옷에 번진 피부색을 몸으로 라벨하면 [텍스처 오염 검사](TEXTURE_CONTAMINATION.md)가 그 오염을 볼 수 없게 되기 때문이다. 맨살이 많고 사람이 만든 캐릭터에는 켜는 것이 좋다.

**옛 방법과 옛 설명의 정정.** 2026-12-22의 방법은 조명 받은 렌더의 색도(Cb, Cr)만 보았고 옷 마스크를 이기지 못했다. 새 투표 기준과 함께 쓰면 최대 7.1%가 틀렸고, 그중 Nova의 오류를 "옷에 피부와 같은 색이 있기 때문"이라고 적었다. **그 설명은 틀렸다.** Nova의 정답이 잘못되어 있었다. 오브젝트 `mesh5`를 통째로 의상이라고 했지만, 그 안의 떨어진 조각 셋(958면)은 맨살인 배·등과 허벅지 앞면이다. 규칙 파일에 `connected_to`(적은 면과 이어진 면 전체를 가리킨다)를 더해 고쳤다. 조각은 색이 아니라 메시의 연결로 정했고, 맨살이라는 판단은 그림을 보고 했다. 고친 정답으로 다시 채점하면 옛 방법도 Nova에서 1.0%만 틀렸다.

### 머리카락 (`--hair`, 선택)

생성 캐릭터(해적 둘, Yi)에서 놓친 몸의 대부분은 맨살이 아니라 **머리카락**이었다. 그림을 밝게 하거나, 조명을 빼거나, 머리를 확대하거나, 낱말을 하나씩 물어도 Grounding DINO와 SAM 2는 나아지지 않았다. `bandana` 상자에서 그린 마스크가 머리카락까지 덮기 때문이다.

`--hair`는 CLIPSeg로 시점마다 머리 부분(키의 26%인 정사각형)을 본다. 조명 없는 색을 중간 밝기로 맞춘 그림을 쓴다. 낱말 22개(`hair`, `face`, `hat`, `bandana`, `helmet` …)가 픽셀마다 경쟁하고, `hair`가 0.3을 넘는 덩어리 가운데 절반 이상이 0.5를 넘는 것만 `<시점>_body_hair.png` 마스크(confidence 0.9)가 된다. 이 픽셀은 다른 라벨의 마스크에서 뺀다. 결과는 보고서의 `vision.model.hair`에 남는다.

```powershell
.venv-sam2\Scripts\python -c "from huggingface_hub import snapshot_download; snapshot_download('CIDAS/clipseg-rd64-refined', local_dir='models/clipseg-rd64-refined')"
$env:CLIPSEG_MODEL = "$PWD\models\clipseg-rd64-refined"
```

**결과(2026-12-24, 실제 실행, 이웃 채우기).** 생성 메시는 면적의 약 70%가 어느 시점에서도 안 보이는 안쪽 면이라, 보이는 픽셀로 잰 값을 함께 적는다. 생성 캐릭터의 "전"은 두 옵션 모두 없는 실행, "후"는 `--skin-colour --hair`이다. 나머지는 `--skin-colour`에 `--hair`를 더했을 때이다.

| 캐릭터 | 보이는 면에서 틀림 (전 → 후) | 보이는 몸을 찾은 비율 | 전체 면적에서 틀림 |
|---|---|---|---|
| Pirate_T (생성) | 4.2 → 2.5% | 0.22 → 0.63 | 6.5 → 7.0% |
| Pirate_t1 (생성) | 5.0 → 3.2% | 0.22 → 0.53 | 5.9 → 4.8% |
| Yi (생성, 투구) | 2.3 → 2.3% | 0.46 → 0.46 | 4.0 → 4.0% |
| BlackMaria | 5.1 → 5.1% | 1.00 → 1.00 | 5.9 → 5.3% |
| Nova | 14.4 → 14.4% | 0.99 → 0.99 | 10.5 → 10.4% |
| Guardian | 23.1 → 23.1% | 0.87 → 0.87 | 22.8 → 22.8% |
| Spartan (깃털 달린 투구) | 5.9 → 7.4% | 0.99 → 0.99 | 7.4 → 8.1% |
| Roman (투구) | 7.4 → 7.4% | 0.96 → 0.96 | 6.1 → 6.1% |
| Alethea | 12.1 → 12.1% | 0.58 → 0.58 | 11.1 → 11.1% |

- 생성 캐릭터 셋은 모두 "전부 의상"이라고만 해도 보이는 면의 4.5%, 6.3%, 2.2%만 틀린다. 몸이 작기 때문이다. 틀린 비율만 보지 말고 몸을 찾은 비율을 함께 봐야 한다.
- **Spartan은 나빠졌다.** 투구 깃털의 일부를 머리카락으로 잡는다.
- **규칙은 이 아홉 명을 보고 정했다.** 그 뒤 한 번도 쓰지 않은 일곱 개를 그림으로만 확인했다(정답 없음). 투구, 털모자, 갑옷, 머리 없는 의상 다섯에는 머리카락이 칠해지지 않았고, Saxon의 뒷머리는 맞게 찾았고, 다른 하나에서는 머리카락과 함께 털모자의 귀덮개까지 잡았다.
- 생성 캐릭터의 정답은 개발 중에 그림을 보고 고친 라벨이고, 디자인이 두 가지뿐이다.
- Yi의 정강이와 Pirate의 가슴은 여전히 놓친다. Yi의 갑옷 장갑은 `hands` 낱말 때문에 몸이 된다.
- 셀카용 MediaPipe 분할 모델(selfie multiclass)도 시험했다. 앞에서는 얼굴·목·두건을 잘 가르지만 옆과 뒤에서는 쓸 수 없고 Yi의 투구를 머리카락으로 잡아 넣지 않았다. CLIPSeg를 전신에 쓰는 것도 캐릭터마다 결과가 크게 달라 넣지 않았다.
- **기본값은 꺼져 있다.** 모델이 하나 더 필요하고(약 600 MB), 근거가 된 생성 캐릭터가 적기 때문이다. 머리카락이 보이는 생성 캐릭터에는 켜는 것이 좋다.

### 신뢰도와 실제 오류

실행마다 신뢰도 인자와 투표 전 증거의 요약(시점 충돌 면적, 미결정 면적, 보이지 않는 면적, 투표가 뒤집은 면적)을 실제 틀린 비율과 나란히 놓았다(24개 실행). **어느 것도 틀린 비율을 따라가지 않았다.** 예를 들어 Spartan은 시점 충돌이 면적의 0.01%인데 48%가 틀렸다. 모델이 모든 시점에서 일관되게 틀리면, 시점끼리 비교해서는 알 수 없다. 그래서 실행 단위 신뢰도 점수는 이 데이터로 보정할 수 없다고 판단했고, 점수는 바꾸지 않았다. 지금 판정은 실패 쪽으로 닫혀 있어, 모든 실제 실행이 `needs_review`이다. 대신 보정할 수 있는 것, 즉 투표 기준을 보정했다.

### 효과가 없어 뺀 시도: 접촉 깊이

옷이 피부에 붙어 그려진 곳은 어느 면을 보여 주는지가 반올림에 달려 있다고 보고, 다른 조각이 시점 폭의 0.1~0.3% 안쪽 뒤에 있는 픽셀을 증거에서 빼 보았다. BlackMaria의 오류는 그런 곳이 아니라 실제로 보이는 허벅지 맨살을 모델이 `pants`로 칠한 것이었다. v1 낱말·raw 투표에서 0.2%로 네 명에 돌린 결과, 틀린 비율은 14.9→15.3%, 3.6→0.5%(대신 라벨 받은 면적 44→17%), 13.6→14.7%, 48.4→48.5%로 나아진 것이 없어 코드에서 뺐다.

## 테스트

```powershell
pytest tests/test_segmentation.py tests/test_segmentation_fusion.py tests/test_segmentation_reconstruction.py tests/test_segmentation_separation.py tests/test_segmentation_confidence.py   # Blender 없이
pytest -m blender tests/test_blender_segmentation.py
pytest tests/test_sam2_adapter.py                     # 모델 없이: 프롬프트 검사, 모델 프로세스 실행과 실패 처리
pytest -m sam2 tests/test_sam2_local.py               # 실제 모델: SAM2_PYTHON, SAM2_CHECKPOINT (낱말 테스트는 GROUNDING_DINO_MODEL도), Blender가 있을 때만
```

CI에는 모델이 없다. CI에서 도는 SAM 2 경로의 테스트는 모델 프로세스 자리에 정답 라벨로 마스크를 그리는 대역을 넣어, 프롬프트가 넘어가는 것, 마스크가 면에 옮겨지는 것, 보고서, 모델 실패 처리를 확인한다. 실제 모델을 돌리는 `tests/test_sam2_local.py`는 환경 변수가 없으면 건너뛴다.

이슈가 요구한 픽스처 가운데 다루는 것: 한 오브젝트 안의 떨어진 조각, 한 표면으로 이어진 몸/의상, 같은 재질, 고르지 않은 폴리곤 크기와 톱니 경계, 얇은 의상(끈, 늘어진 끝), UV 이음매와 여러 UV 레이어, 재질 슬롯, 리깅된 메시, 셰이프 키와 사용자 속성(재고 조사만), 낮은 폴리곤 밀도, 다른 오브젝트에 의한 가림과 시점 불일치, 쓸 수 없는 마스크 입력, 해법 실패, 커스텀 노멀, 경계 절단의 되돌리기, 파츠 분리와 그 되돌리기, `unknown` 파츠, 분리한 파츠의 계획·조립(`tests/test_blender_segmentation_assembly.py`). 분리된 파츠는 도구 자신의 검사와 별개로, 면을 정점 위치로 짝지어 UV·재질·가중치·셰이프 키를 비교하는 스크립트(`tests/blender/check_part.py`)로도 확인한다. 다루지 않는 것: 겨드랑이·목처럼 실제 인체 형상의 경계, 실제 캐릭터에서 모델이 그린 마스크의 품질.

## 알려진 한계

- `--shell-vote`는 껍질이 저마다 한 가지라는 사람의 말을 믿는다. 그 말이 틀리면(한 껍질에 몸과 의상이 함께 있으면) 라벨이 일치하지 않아 미정으로 남거나, 마스크가 한쪽만 덮었을 때는 껍질 전체가 그 라벨이 된다. 도구는 이를 알아채지 못한다.
- 껍질별 라벨은 껍질로 이뤄진 메시에서만 쓸모가 있다. 한 표면으로 이어진 메시는 껍질이 하나다. 껍질 그림은 가장 크게 보이는 시점 하나만 보여 주며, 작은 껍질(눈, 장식)은 그림에서 알아보기 어려울 수 있다.
- **무엇이 의상인지는 사람이 알려 줘야 한다.** SAM 2는 프롬프트가 가리킨 곳의 윤곽만 그리고, Grounding DINO는 사람이 고른 낱말의 위치만 찾는다. 낱말로는 이름 붙일 수 있는 부위만 찾으며, 실제 캐릭터 한 개에서 맨살을 의상으로 칠하거나 손을 얼굴로 검출한 경우가 있었다. 검출 점수와 임계값(0.35), 상자를 버리는 기준(80%, 70%)은 보정하지 않았다. 낱말 경로의 품질은 정답과 비교해 잰 적이 없다.
- SAM 2의 품질은 단색으로 칠한 생성 메시에서만 수치로 쟀다. 실제 캐릭터 한 개에서는 앞 시점만 손으로 프롬프트를 주어 보았고 장갑은 실패했다. 체크포인트의 해시는 기록만 하고 알려진 값과 대조하지 않는다. `base_plus`, `large` 체크포인트는 돌려 보지 않았다(GPU 4 GB).
- 보이지 않는 면이 많다(위 표). 가려진 면을 실제로 보는 방법(부분을 숨기고 그리기, 단면 시점 등)은 없다. `--shell-evidence`는 보는 것이 아니라 껍질 구조에서 추론하는 것이고, 실제 캐릭터 한 개에서 면적 3.4%에만 라벨을 주었다. 껍질이 없는(한 표면으로 이어진) 메시에는 아무 효과가 없다.
- 방향 이름은 캐릭터가 -Y를 본다고 가정한다. 다른 방향을 보는 에셋에서도 동작하지만 이름이 실제 방향과 맞지 않는다.
- 렌더는 원본 재질 그대로 Cycles로 그린다. 텍스처 경로가 깨진 에셋은 분홍색으로 나온다.
- 면 지도는 순수 Python 루프로 삼각형을 하나씩 래스터화한다. 면 14,566개, 2048픽셀, 10방향에서 전체 93초였다.
- 조립 경로는 생성한 상자 메시 하나로만 끝까지 실행해 보았다(면 6개를 반씩 나눔). 실제 캐릭터 하나의 분리 파츠는 개발용 시험 승인으로 조립까지 갔고 검증에서 검토 대상이 되었다. 승인 기록의 검토자 이름은 검증되지 않는다. 조립된 몸과 의상 사이의 열린 경계와 겹침은 `validate`가 보고할 뿐 고치지 않으며, 검증 결과를 승인하는 절차는 없다.
- 파츠 파일은 `.blend`만 쓴다. FBX/GLB로 내보낸 파츠의 보존은 검사하지 않았다.
- 분리 검사는 색 속성 외의 사용자 속성과 변 데이터(sharp, crease, seam)를 보지 않는다. 파츠의 재질 슬롯은 쓰이지 않는 것도 남아 있다.
- 의상 아래의 몸은 그대로 남고, 분리로 열린 경계는 열려 있다. 의상과 몸 사이의 관통이나 틈은 재지 않는다.
- 경계 절단은 경계가 변 평균 길이 이내로만 움직인다. 라벨 자체가 한 줄 넘게 어긋난 곳은 고치지 못한다. 경계가 끝나거나 갈라지는 곳과 얇은 영역 둘레는 그대로 남는다.
- 절단으로 생긴 면은 n각형일 수 있고(한 변에 정점이 추가된 이웃 면), 모양이 길쭉할 수 있다. 면의 종횡비는 재지 않는다. 면적이 평균의 1만분의 1보다 작은 조각만 거부한다.
- 절단 검사는 색 속성과 그 밖의 사용자 속성을 보지 않는다. 절단된 메시의 변형(스키닝) 품질은 확인하지 않았다.
- 정제·융합 파라미터, 검토 임계값, 신뢰도 점수의 인자와 구간은 보정되지 않았다. 실제 캐릭터의 라벨이나 마스크로 측정한 적이 없다.
- 순수 Python 구현이다. 면 14,566개에서 3.5초였고, 그보다 훨씬 큰 메시의 시간은 재지 않았다.
- 명령의 출력 메시지와 보고서의 키는 저장소의 다른 명령과 같이 영어이다.
