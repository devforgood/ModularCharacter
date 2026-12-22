# 단일 메시 의상 분할 (Phase 1: 토폴로지 기반)

[이슈 #13](https://github.com/devforgood/ModularCharacter/issues/13)의 다섯 단계 중 **Phase 1만 구현되어 있다.** 하나의 메시 오브젝트 안에 몸과 의상이 함께 들어 있을 때, 면(Face)마다 주어진 `body` / `clothing` / `accessory` 라벨을 면 인접 그래프 위에서 다듬고, 라벨 경계가 얼마나 톱니 모양인지를 정제 전후로 측정한다.

**이 단계에서 하지 않는 것:** 라벨을 스스로 만들지 않는다(AI 모델 없음). 메시를 자르거나 파츠 파일을 만들지 않는다. 정점을 옮기지 않는다. 결과물은 보고서와 라벨 파일뿐이다. 기존 `extract`(오브젝트/재질 기준 추출)는 그대로이며 이 명령과 연결되어 있지 않다.

| 단계 | 내용 | 상태 |
| --- | --- | --- |
| 1 | 메시 분석, 면 그래프, 라벨 입력, 라벨 정제, 경계 측정 | 구현됨 (이 문서) |
| 2 | 다중 시점 렌더링, SAM 2 / Grounding DINO 어댑터, 시점 증거 융합 | 미구현 |
| 3 | 경계 재구성(제약된 스무딩, 국소 분할) | 미구현 |
| 4 | Body / Clothing 메시 분리와 속성 보존 검증 | 미구현 |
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
```

Blender는 `--blender`, `BLENDER_BIN`, `PATH` 순으로 찾는다. 입력은 FBX/OBJ/GLB/glTF와 `.blend`이다. 원본 파일은 읽기만 하며, 읽은 뒤 해시가 그대로인지 확인해 `source.unchanged`에 적는다.

| 옵션 | 기본값 | 뜻 |
| --- | --- | --- |
| `--object NAME` | | 라벨이 가리키는 메시 오브젝트. 메시가 여럿이고 라벨 파일에 `object`가 없으면 필요하다. |
| `--labels FILE` | | 라벨 파일. `--vertex-group`과 함께 쓸 수 없다. |
| `--vertex-group GROUP=LABEL` | | 모든 정점이 그룹에 0.5 이상으로 들어 있는 면에 라벨을 준다. 여러 번 쓸 수 있다. |
| `--default-label` | `unknown` | `--vertex-group`에서 어떤 그룹에도 속하지 않은 면의 라벨. |
| `--solver` | `graph-cut` | `none`이면 측정만 한다. |
| `--smoothness` | 3.0 | 경계 길이를 줄이는 힘. 클수록 주어진 라벨을 덜 믿는다. |
| `--max-shift` | 2 | 경계가 움직일 수 있는 면 고리(ring) 수. |
| `--max-island-faces` | 4 | 이 수 이하의 고립된 면 무리는 주변 라벨로 바꾼다. 0이면 그대로 둔다. |
| `--weld-tolerance` | 1e-5 | 같은 자리로 보는 정점 사이 거리. |
| `--output-root` | `data/output/segmentation` | |

종료 코드: 0 분석 또는 정제 완료, 1 실패했거나 사람이 확인해야 함, 2 입력이 잘못됨.

결과는 `<output-root>/asset-<원본 해시 앞 16자리>/segmentation/`에 쓴다. 실행할 때마다 이전 결과를 지우고 새로 쓴다.

| 파일 | 내용 |
| --- | --- |
| `segmentation-report.json` | 무엇을 했고 무엇이 나왔는지 (`schemas/segmentation-report.schema.json`, 1.0) |
| `face-features.json` | 대상 오브젝트의 면별 측정값과 면 사이 연결 |
| `labels-input.json` | 받은 라벨 |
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

## 경계 지표

경계는 라벨이 다른 두 면이 공유하는 변(welded 기준)의 집합이다. 보고서의 `boundary.before` / `boundary.after`에 다음을 적는다.

- `edge_count`, `length`, `loop_count`(닫힌 경계), `open_chain_count`(메시 가장자리나 분기점에서 끝나는 경계), `branch_point_count`(경계 변이 셋 이상 만나는 정점), `end_point_count`, `short_edge_count`(중앙값의 10% 미만인 변), `edges_by_label_pair`.
- **`irregularity`(경계 불규칙성)**: 경계 변이 정확히 둘 만나는 정점에서의 **꺾임각 평균(도)**. 메시를 따라 곧게 가는 경계는 0, 정삼각형 한 줄을 지그재그로 가는 경계는 120, 정사각형 계단은 90, 변 n개짜리 원은 360/n이다.
- `irregularity_change`: `(after - before) / before`. -0.5면 절반으로 줄었다는 뜻이다.

**IoU**는 라벨별로 `두 라벨링이 모두 그 라벨인 면 / 어느 한쪽이라도 그 라벨인 면`이며, 면적으로 가중한다(`core/segmentation/labels.py`의 `label_iou`). 정답 라벨이 있어야 하므로 테스트에서만 쓰고 보고서에는 없다.

## 검토 판정

Phase 1에는 confidence 점수가 없다. `confidence`는 항상 `null`이고 지어내지 않는다. 대신 다음 사유가 하나라도 있으면 `status`가 `needs_review`, `review_required`가 참이 되고 종료 코드가 1이다.

| 사유 | 조건 |
| --- | --- |
| `no_labelled_faces` | 라벨이 붙은 면이 없다 |
| `optimization_failed` | 해법이 실패해 받은 라벨을 유지했다 |
| `unknown_area_too_large` | 정제 후 `unknown` 면적이 2%를 넘는다 |
| `too_much_inferred_without_evidence` | 증거 없이 채운 면적이 5%를 넘는다 |
| `labels_changed_too_much` | 바뀐 면적이 20%를 넘는다 |
| `boundary_branches` | 라벨 쌍이 하나뿐인데 경계가 갈라진다 |
| `non_manifold_edges` | welded 기준으로 세 면 이상이 쓰는 변이 있다 |

**이 임계값과 정제 파라미터는 모두 생성한 메시 하나에서 정한 값이며 실제 캐릭터로 보정되지 않았다.** `completed`는 라벨링이 이 검사를 통과했다는 뜻일 뿐, 라벨이 옳다는 뜻이 아니다. 파츠가 만들어지지 않으므로 이 단계에서 자동 승인되는 것은 없다.

## 측정 결과

생성한 메시(`tests/segmentation_meshes.py`)에서만 측정했다. 몸통 관 하나에 반바지·셔츠·그 둘을 잇는 한 칸 너비 끈이 **같은 표면, 같은 재질**로 붙어 있고, 옆에 떨어진 장신구가 같은 오브젝트에 들어 있다(면 920개). 정답 라벨의 의상 경계 두 고리 안팎 면을 30% 확률로 뒤집고, 안쪽에 틀린 면 5개와 `unknown` 면 6개를 넣은 라벨을 정제했다.

| 난수 시드 | 불규칙성 (전 → 후) | 변화 | 의상 IoU (전 → 후) | 끈 14면 | 장신구 8면 |
| --- | --- | --- | --- | --- | --- |
| 11 | 78.4 → 28.9 | -63% | 0.894 → 0.982 | 유지 | 유지 |
| 12 | 80.3 → 26.4 | -67% | 0.912 → 0.987 | 유지 | 유지 |
| 13 | 82.1 → 27.6 | -66% | 0.894 → 0.980 | 유지 | 유지 |

정답 라벨 자체의 불규칙성은 18.4이다. 얇은 영역 보호를 끄면 같은 입력에서 끈이 통째로 사라진다(테스트로 고정).

실제 캐릭터는 **실행 여부만** 확인했다. 서드파티 캐릭터 한 개(단일 메시 오브젝트, 면 14,566개)에서 분석과 정제가 3.5초에 끝났고, 이 오브젝트는 raw 73개, welded 63개 조각이며 welded 기준 non-manifold 변이 30개였다. 라벨로는 본 정점 그룹을 대신 넣었으므로 분할 품질에 대해서는 아무것도 말해 주지 않는다.

실행 환경: Blender 4.5.18 LTS(내장 Python 3.11), 저장소 Python 3.14, Windows. 모델·GPU는 쓰지 않았다.

## 테스트

```powershell
pytest tests/test_segmentation.py              # Blender 없이
pytest -m blender tests/test_blender_segmentation.py
```

이슈가 요구한 픽스처 가운데 Phase 1에서 다루는 것: 한 오브젝트 안의 떨어진 조각, 한 표면으로 이어진 몸/의상, 같은 재질, 고르지 않은 폴리곤 크기와 톱니 경계, 얇은 의상(끈, 늘어진 끝), UV 이음매와 여러 UV 레이어, 재질 슬롯, 리깅된 메시, 셰이프 키와 사용자 속성(재고 조사만), 낮은 폴리곤 밀도, 해법 실패. 다루지 않는 것: 겨드랑이·목처럼 실제 인체 형상의 경계, 가림과 시점 불일치, 비전 어댑터 실패, 경계 재구성 되돌리기(각각 Phase 2~3의 대상).

## 알려진 한계

- 라벨의 출처가 없다. 사람이 칠하거나 다른 도구가 만든 라벨이 있어야 한다.
- 경계는 기존 변을 따라서만 움직인다. 폴리곤이 성긴 곳에서는 곡선 경계를 만들 수 없다(Phase 3).
- 정제된 라벨로 메시를 나누는 기능이 없다(Phase 4). `extract`와 파츠 레코드의 `segmentation` 항목은 바뀌지 않았다.
- 셰이프 키, 커스텀 노멀, 스킨 웨이트는 목록만 적는다. 보존 검증은 메시를 바꾸는 단계에서 추가된다.
- 파라미터와 검토 임계값은 보정되지 않았다. 실제 캐릭터의 라벨로 측정한 적이 없다.
- 순수 Python 구현이다. 면 14,566개에서 3.5초였고, 그보다 훨씬 큰 메시의 시간은 재지 않았다.
- 명령의 출력 메시지와 보고서의 키는 저장소의 다른 명령과 같이 영어이다.
