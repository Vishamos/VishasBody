# ONNX GPU 백엔드 추가 기록 (2026-11-24)

> 실행 PC(웹캠 PC)에서 사용자 요청으로 다른 Claude Code 세션이 작업한 내용이다. 프로젝트 세션이 상황을 파악하도록 정리한다.
> 관련 커밋: `6450f73`(추가), `36ef7fe`(GPU 잠금·손 중복 제거), `83efbfb`(16:9 해상도), `5a1a4cd`(평균 FPS·재보정 기록), `7cbdd67`(명세 5.3·5.6), 이후 문서 갱신.
> **이후 변경: GPU(ONNX)가 기본값이 됐다(Track-12). `BodyTracker.bat` = GPU, `BodyTrackerGPU.bat`은 없어지고 `BodyTrackerCPU.bat` = MediaPipe CPU. 아래 내용은 작업 당시 기록이다.**
> 6번 충돌은 2026-11-24 프로젝트 세션이 정리했다(CLAUDE.md 규칙 3, README, 명세 01 §1.6, worklist Track-9·10).

## 1. 요약

- MediaPipe 모델(`.task`)을 ONNX로 변환해 **ONNX Runtime + DirectML(GPU, GTX 1060)** 로 실행하는 트래커를 추가했다.
- 실행 시 고른다. **기본값은 기존 MediaPipe(CPU)라서 옵션 없이 실행하면 예전과 같다.**
  | 실행 | 방식 |
  |---|---|
  | `BodyTracker.bat` | 기존: MediaPipe, CPU |
  | `BodyTrackerGPU.bat` (= `BodyTracker.bat --backend onnx`) | 새 방식: ONNX, GPU |
- 결과 객체 모양을 MediaPipe와 똑같이 맞춰서 `hand_math`·`stats`·`renderer`·`body_packet`·`root_position`은 고치지 않았다. **패킷 형식이 같아 받는 쪽(Vishamos)은 바꿀 것이 없다.**
- 사용자 지시: 이번 작업은 프로젝트 `CLAUDE.md` 규칙을 적용하지 않고 진행했다(아래 6번 "기존 규칙·문서와 충돌" 참고).

## 2. 왜 했나

- Windows용 MediaPipe는 GPU가 빌드에서 빠져 있다(`GPU processing is disabled in build flags`, 실행 PC에서 직접 확인). 그래서 MediaPipe 대신 ONNX Runtime으로 신경망만 GPU에서 돌리고, MediaPipe가 하던 전후 처리를 Python으로 다시 구현했다.
- 실행 PC 실측(640x480, 웹캠 최대 30 FPS. 카메라 자체가 30에서 막힘, 60 요청도 30으로 나옴):
  | 구성 (MediaPipe CPU) | FPS | 추론 평균 | p95 |
  |---|---|---|---|
  | full 포즈만 | 30.1 (카메라가 상한) | 20.3 ms | 24.3 ms |
  | full + 손 (손이 보일 때) | **28.4** | 31.6 ms | 45.6 ms |
  | heavy + 손 | 12.4 | 77.7 ms | 86.0 ms |
- **손이 보이면 full + 손 구성도 30 FPS(33ms 예산)를 지키지 못했다.** 병목이 카메라가 아니라 추론이다.

## 3. 바뀐 파일

| 파일 | 내용 |
|---|---|
| `src/onnx_trackers.py` (새 파일) | `OnnxPoseTracker`, `OnnxHandTracker`. MediaPipe Tasks(VIDEO 모드)와 같은 결과 모양(`pose_landmarks`, `pose_world_landmarks`, `hand_landmarks`, `hand_world_landmarks`, `handedness[k][0].category_name`) |
| `src/main.py` | `--backend {mediapipe,onnx}` 옵션(기본 mediapipe), ONNX 모델 경로 `ONNX_MODELS`, 모델이 없으면 안내 후 종료. 시작할 때 `[추론] ...` 출력 |
| `BodyTracker.bat` | 패키지 확인 목록에 `onnxruntime` 추가 (없으면 requirements 설치) |
| `BodyTrackerGPU.bat` (새 파일) | `BodyTracker.bat --backend onnx` 호출, 다른 인자도 넘김 |
| `requirements.txt` | `onnxruntime-directml==1.24.4` 추가 |
| `.gitignore` | `*.onnx` 추가 |
| `tools/convert_onnx.py` (새 파일) | `.task` → ONNX 모델 변환 (8번) |
| `test/test_onnx_geometry.py` (새 파일) | 앵커 수(2254·2016), 영역 회전·이동, 크롭↔투영 왕복, 가중 NMS, OneEuro 필터, 같은 손 판정(`same_hand`). 모델 없이 실행됨. 기존 테스트 포함 42개 통과 |
| `models/*.onnx` (git 제외) | `pose_detector`, `pose_landmarks_full`, `pose_landmarks_heavy`, `hand_detector`, `hand_landmarks` |

## 4. 구현 구조 (`src/onnx_trackers.py`)

- **포즈**: 검출(입력 224, 값 범위 [-1, 1], 레터박스) → SSD 앵커 2254개(stride 8/16/32/32/32) 디코딩 → 가중 NMS(IoU 0.3) → 키포인트 0→1로 회전 정사각 영역(한 변 = 거리 x 2 x 1.25) → 관절 모델(입력 256, [0, 1], 가장자리 복제) → 39점(33 + 보조 6) → 히트맵 보정(7x7, 신뢰도 0.5 이상) → 원본 좌표로 투영 → 스무딩 → 보조점 33·34로 다음 프레임 영역. 존재 점수(이미 sigmoid 적용) 0.5 미만이면 다음 프레임에 다시 검출
- **손**: 추적 중인 손이 2개보다 적으면 매 프레임 손바닥 검출(입력 192, [0, 1], 앵커 2016개, stride 8/16/16/16) → 영역(배율 2.6, 위로 0.5 이동) → 관절 모델(입력 224) → 21점 → 투영 → 스무딩 → 관절로 다음 영역(배율 2.0, 위로 0.1 이동). 새 손바닥이 추적 중인 손과 IoU 0.5 넘게 겹치면 무시
- **GPU 동시 실행 잠금**: DirectML은 세션이 달라도 두 스레드가 동시에 실행하면 `80004005 지정되지 않은 오류`로 실패한다(`main.py`의 포즈·손 병렬 실행에서 발생. ONNX Runtime이 한국어 오류 문구를 UTF-8로 읽다가 `UnicodeDecodeError`로 보임). `Model.run`이 공용 잠금으로 GPU 실행만 직렬화한다. 전후 처리는 계속 병렬
- **손 중복 제거**: 양손이 교차하면 두 추적이 한 손으로 모여 한 손이 왼손·오른손으로 번갈아 잡혔다. 관절 추론 뒤 21점 평균 거리가 손바닥 길이(손목~9번)의 25% 미만인 두 손은 같은 손으로 보고 존재 점수가 높은 쪽만 남긴다(`same_hand`). 그러면 다음 프레임에 손바닥 검출이 다시 돌아 다른 손을 찾는다. 사용자 실측으로 해결 확인. 2026-12-03 Track-28(`ed4fda4`)에서 판정식을 MediaPipe 것(점 10개 이상이 기준 거리 × 0.2 이내 + 박스 IoU > 0.2, 추적 순서 앞쪽을 남김)으로 바꿈. 팔짱 등 두 손 겹침 증상 때문. 이 교차 문제가 다시 생기지 않는지 실기기 확인 필요
- **좌우 라벨**: 손 좌우 출력(sigmoid 값) > 0.5 → `"Right"`. MediaPipe와 비교해 97~99% 일치 확인
- **월드 좌표**: 영역 회전만큼 x, y를 되돌림(검증: 회전 보정을 빼면 MediaPipe와 차이가 커짐)
- **가정한 값 (MediaPipe 공개 그래프 설정을 기억에 의존해 넣음, 원본 설정 파일과 대조 안 함)**:
  스무딩 OneEuro — 이미지 좌표 min_cutoff 0.05 / beta 80, 보조점 0.01 / 10, 월드 0.1 / 40(크기 정규화 없음), 가시성 저역 필터 alpha 0.1. 손 영역 배율·이동값. 비교 결과는 좋지만 값 자체는 미검증

## 5. 검증 결과 (실행 PC, 실제 웹캠, 같은 프레임을 두 방식에 넣어 비교)

**처리 시간 (같은 스레드에서 차례로 실행)**
| | MediaPipe CPU | ONNX GPU |
|---|---|---|
| 포즈 | 23 ms | **10 ms** |
| 손 (손이 보일 때) | 28~31 ms | **13~14 ms** |

**MediaPipe와의 일치도**
| 항목 | 결과 |
|---|---|
| 포즈 검출 | 726/726 프레임 일치 |
| 포즈 화면 좌표 차이 (상반신) | 평균 4~7 px |
| 가시성 차이 | 평균 0.001~0.007 |
| 포즈 월드 좌표 차이 | 평균 27~33 mm. 대부분 프레임마다 흔들리는 잡음(편향은 약 7~10 mm). 월드 좌표가 크롭 영역에 매우 민감해서 생기는 차이로, MediaPipe 자체 떨림(아래)과 같은 크기 |
| 손 검출 수 | 338 대 337 (다른 실행에서는 165 대 185) |
| 손 화면 좌표 차이 | 평균 2.8~4.7 px |
| 손 월드 좌표 차이 | 평균 7~10 mm |

**떨림과 지연** (STILL 10초 가만히 → MOVE 10초 팔 흔들기, 기준 = 스무딩 없는 모델 출력)
| | 정지 떨림 화면 | 정지 떨림 월드 | 움직임 지연 | 움직임 크기 비율 (화면/월드) |
|---|---|---|---|---|
| MediaPipe | 6.6 px/프레임 | 18.0 mm/프레임 | 0프레임 | 0.91 / 0.83 |
| ONNX | **4.8 px/프레임** | **8.7 mm/프레임** | 0프레임 | 0.94 / 0.81 |

- ONNX가 떨림은 더 적고 지연·추종은 같다. 단 지연은 프레임(33ms) 단위로만 쟀다.
- 이 수치는 worklist **Track-1 정지 떨림 측정**의 첫 측정값으로 쓸 수 있다(어깨·팔꿈치·손목 11~16, 프레임 간 이동량).

## 6. 기존 규칙·문서와 충돌 (프로젝트 세션이 정리할 것)

| 위치 | 현재 내용 | 충돌 |
|---|---|---|
| `CLAUDE.md` 안전 규칙 3 | "Windows용 MediaPipe에는 GPU 지원이 없다. GPU 위임을 제안하지 않는다" | MediaPipe GPU 위임은 아니지만, GPU 사용 경로가 생김 |
| `CLAUDE.md` 안전 규칙 1 | 카메라 영상을 어떤 창에도 표시하지 않음 | 작업 중 측정 스크립트 하나(`live_bench_hand.py`, `.temp`)가 카메라 영상 미리보기 창을 띄웠다(규칙을 읽기 전). 이후 측정은 글자만 있는 신호 창 사용 |
| `CLAUDE.md` 안전 규칙 8, 9 | 웹캠 사용은 사용자가, 의존성 추가는 승인 후 | 사용자 요청·승인으로 세션이 직접 웹캠 측정, `onnxruntime-directml` 설치 |
| README 7번 "GPU 사용 안 함" | "GTX 1060은 Unity + OBS가 써야 함" | 선택 옵션으로 GPU 사용 가능해짐. 기본값은 CPU 유지 |
| README 5번 파일 구성, 4번 실행 방법 | `onnx_trackers.py`, `BodyTrackerGPU.bat`, ONNX 모델 없음 | 추가 필요 |
| `docs/work/worklist.md` | 이 작업 항목 없음 | 남은 일(7번) 반영 필요 |

## 6-1. 카메라 16:9 (1024x576) 설정 추가

- 실행 PC 웹캠(RPC-20F)의 기본 640x480(4:3)은 16:9 센서의 양옆을 자른 것. 같은 자세로 모드별 화면 범위를 비교(어깨 폭/코~어깨 높이 비율):
  | 요청 | 실제 | FPS | 가로 범위 | 세로 범위 |
  |---|---|---|---|---|
  | 640x480 | 640x480 | 30 | x1.00 | x1.00 |
  | 640x360 | 640x360 | 30 | x0.97 | x0.65 (위아래 잘림) |
  | 848x480 | 800x480 | 30 | x1.06 | x0.82 |
  | **960x540** | **1024x576** | **30** | **x1.27** | **x1.02** |
  | 1280x720 | 1280x720 | 10 | - | - |
- **1024x576을 그대로 요청하면 15 FPS(YUY2)**, MJPG 지정도 무시됨. 960x540을 요청하면 드라이버가 다른 형식을 골라 1024x576 30 FPS. 두 번 재현
- `config.local.json`에 `camera_width`, `camera_height`(카메라에 요청할 해상도) 추가. `main.py`가 해상도와 30 FPS를 요청하고 `[카메라]` 줄 출력. 항목이 없으면 예전과 같음. README 4번에 설명 추가
- 실행 PC 설정: 960x540 요청, **`camera_fov_deg` 74 (재보정 완료, 2026-11-24)**. 줄자 직선 거리와 √(x²+y²+z²) 비교로 1.0m → 1.01m(+1.3%), 1.4m → 1.37m(−2.1%). 자세한 값은 명세 01 구현 현황 "5.6 (1024×576)"
- 실측 (ONNX GPU, 1024x576):
  | 실행 | 시간 | 평균 FPS | pose / hand / infer | 손 검출 (왼/오) | 손목 가시성 |
  |---|---|---|---|---|---|
  | 1차 (다른 작업 병행, 손을 내린 시간이 김) | 156.6 s | 29.4 | 14.3 / 18.5 / 14.5 ms | 22.5% / 20.6% | 0.29 / 0.37 |
  | 2차 (키보드·마우스 사용) | 28.5 s | 26.2 (FPS 계산 수정 전, 시작·종료 포함) | 12.5 / 19.4 / 12.7 ms | 80.0% / 78.7% | 0.85 / 0.88 |
  | 3차 (FPS 계산 수정 후) | 16.3 s (프레임 구간 14.8 s) | 29.9 | 13.1 / 19.8 / 13.4 ms | 74.0% / 74.9% | 0.85 / 0.89 |
- 1차의 낮은 손 검출률은 손을 쓰지 않은 사용 상황 때문이고 코드 변경으로 바뀐 것이 아니다. 손을 쓰는 2·3차는 640x480 GPU 실행(69.9% / 65.3%)보다 낮지 않아, **넓은 화면 때문에 손 검출이 나빠진 근거는 없음**(같은 동작으로 비교한 측정은 아님)

## 7. 남은 일 / 확인 안 된 것

- [x] 종료 요약의 평균 FPS를 첫~마지막 프레임 구간으로 계산(`stats.py`, 시작 준비·종료 처리 제외). 짧은 실행에서 26.2로 낮게 보이던 것이 29.9로 나옴(전체 16.3s, 프레임 구간 14.8s)
- [x] `BodyTrackerGPU.bat --debug` 실제 실행 (40.7초): 평균 FPS 28.5, pose 13.7 ms, hand 17.1 ms, infer 13.9 ms, draw 3.9 ms, 포즈 검출 100%, 손 왼 69.9% / 오 65.3%. 사용자 평가 "상당히 부드럽고 만족스러움". 30이 아니라 28.5인 것은 당시 평균 FPS가 시작 준비·종료 처리 시간을 포함했기 때문으로 보임(수정 후 같은 GPU 구성에서 29.9. 이 실행 자체를 다시 재지는 않음)
- [x] **방송 중(OBS + Vishamos.exe 실행)** 측정 (2026-11-24, ONNX GPU, 1024x576, 서버 등록·송신 중):
  | 구성 | 시간 | 평균 FPS | pose / hand / infer / draw | 손 검출 (왼/오) |
  |---|---|---|---|---|
  | GPU 한가할 때 (참고) | 16.3 s | 29.9 | 13.1 / 19.8 / 13.4 / 2.5 ms | 74.0% / 74.9% |
  | 방송 중, 손 적음 | 92.1 s | 29.8 | 17.1 / 16.7 / 17.3 / 3.2 ms | 18.4% / 11.4% |
  | **방송 중, 손 보임** | 83.8 s | **30.0** | **14.8 / 22.3 / 15.0 / 2.8 ms** | 87.5% / 89.4% |
  - 참고: MediaPipe CPU, 방송 PC + Unity (명세 01 구현 현황 1.1, 2026-11-22): pose 25~26 / hand 27~28 / infer 25~27 ms
  - 작업 관리자(그래프를 눈으로 읽음): GPU 3D 트래커 실행 중 약 40~45% → 종료 후 약 16% (트래커 몫 약 25~30%p 추정), Video Encode 12~20%, 전용 메모리 1.6~1.8 / 6.0 GB, 44°C
- [x] 방송 쪽 영향: **Unity(Vishamos)와 바디 트래커(ONNX GPU)를 모두 켠 상태에서 찍은 OBS 화면(사용자 확인)**: 상태 표시줄 손실된 프레임 0 (0.0%, 방송 8분 29초 누적), 렌더링 60.00 / 60.00 FPS, 8208 kbps. 통계 도크의 렌더링·인코딩 지연 누락 수는 따로 보지 않았으나 렌더링이 목표 FPS를 유지
- [ ] 가정한 필터 계수·영역 배율을 MediaPipe 원본 그래프 설정과 대조
- [x] 1024x576의 `camera_fov_deg` 재보정: 74 (명세 01 구현 현황 "5.6 (1024×576)")
- [x] 명세 01 §5.3 근거(해상도별 화각), §5.6 본문(직선 거리 비교) 갱신
- [x] 넓은 화면에서 손 검출: 손을 쓰는 실행에서 74~80%로 640x480(65~70%)보다 낮지 않음 (6-1 실측표)
- 보류 (사용자 결정, 2026-11-24): heavy 관절 모델 연결. 지금은 full로 충분. 변환만 해 둠(`models/pose_landmarks_heavy.onnx`, GPU 단독 약 21 ms, 방송 중이면 30 FPS가 빠듯할 수 있음). 쓰게 되면 `main.py`의 `ONNX_MODELS`에 연결
- [ ] 다른 PC에서 쓰려면 `models/*.onnx`를 복사하거나 `tools/convert_onnx.py`로 변환 (git 제외, 변환에는 TensorFlow 환경 필요)
- 보류 (heavy와 함께): README '실행 방법'의 모델 내려받기에 heavy `.task` 추가

## 8. 모델 변환 (`tools/convert_onnx.py`)

- **전제: `models/`에 `.task`가 있어야 한다.** `pose_landmarker_full.task`, `hand_landmarker.task` 필수, `pose_landmarker_heavy.task`는 선택(없으면 건너뜀)
- 변환용 가상환경(TensorFlow + tf2onnx + onnxruntime)이 따로 필요하다. 트래커 실행 환경(`requirements.txt`)에는 넣지 않는다. 만드는 명령은 스크립트 첫 주석에 있다. 경로가 길면 TensorFlow 설치가 Windows 경로 길이 제한에 걸리므로 짧은 경로에 만든다(실행 PC: `C:/Users/baewh/.rea_gpu`, TensorFlow 2.21 + tf2onnx 1.17)
- 실행: `<가상환경>/Scripts/python -I tools/convert_onnx.py` (프로젝트 폴더에서)
- `.task`는 ZIP이고 안에 `.tflite` 두 개가 있다. full과 heavy의 `pose_detector.tflite`는 같은 파일이다.
- `pose_detector.tflite`는 희소 가중치 + `DENSIFY` 연산 38개를 써서 tf2onnx가 실패한다. TFLite로 DENSIFY 결과를 미리 계산해 상수로 넣고 연산을 지운 뒤 변환한다. **이때 XNNPACK을 끄지 않으면(`BUILTIN_WITHOUT_DEFAULT_DELEGATES`) 계산되지 않은 값이 읽혀 결과가 틀린다.**
- 변환 후 원본 TFLite와 출력을 비교한다. 최대 상대 오차 1.3e-6 ~ 1.4e-4 (FP16 가중치 반올림 수준).

## 9. `.temp/`에 있는 보조 스크립트 (git 제외, 실행 PC에만 있음)

| 파일 | 용도 |
|---|---|
| `compare_backends.py` | 같은 프레임으로 두 방식 비교 (차이, 검출 수, 시간). `--cpu`로 ONNX를 CPU 실행 |
| `still_move_test.py` | 정지 떨림 + 움직임 지연 측정 |
| `diagnose_pose_world.py` | 포즈 월드 좌표 차이 진단 (편향/잡음, 영역 배율·회전 변형) |
| `cue.py` | 측정 시작·끝 알림: 소리(PlaySound) + 글자만 있는 신호 창. `winsound.Beep`은 이 PC에서 안 들림 |
| `rea_gpu/` | 초기 분석(모델 구조 파싱, 벤치마크) 스크립트와 결과 |
