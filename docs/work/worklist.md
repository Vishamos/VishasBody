# 작업 목록

## 현재 진행 (갱신: 2026-11-29 22:30)
- 진행 중: 없음
- 마지막 완료: Track-13 카메라 읽기 스레드 분리 → 평균 59.7 FPS (요약 로그 `logs/tracker_summary.log` 최근 20건, Esc 종료)
- 대기:
  - (사용자, Vishamos) Vishamos-#4 전에 인스펙터 `beta` 0 → 10으로 둔함 비교 가능
  - (사용자) Track-3 확인: 트래커 창이 시작할 때 맨 앞에 오고, 다른 창을 누르면 그 뒤로 가는지
  - (사용자) 서버를 껐다 켰을 때 `[송신] VishaSynapse 등록 완료`가 다시 나오는지
  - (사용자, 이전 실행 PC = 방송 PC) `.temp/live_bench_hand.py` 삭제: Track-8 작업 중 카메라 영상 미리보기 창을 띄운 측정 스크립트(안전 규칙 1 위반). git 제외라 그 PC에만 있음
  - (사용자) 노션 정리 (`docs/work/plan_review.md` "노션에 적을 것")
- 다음 (새 세션):
  1. Spec-5 노션 대조 반영 (2026-11-29 노션 확인 결과)
  2. Spec-4 + 공통 연결 규약 차이
  3. Track-14 → Track-15 → Track-1(60 FPS로 측정)

## 운영 방식
- 형식과 규칙은 `visha-common:design-work` 5절. 끝난 항목은 명세 "구현 현황"에 반영하고 지운다. 명세 밖 항목은 커밋 메시지(작업 번호 포함)로만 남는다.
- 근거 기획이 없으면 `기획: 없음(AI 발견)` 또는 `기획: 없음(사용자 요청)`.
- 영역: Doc(문서), Spec(명세), Send(송신), Track(트래킹), Env(환경). 다음 번호: Doc-4, Spec-6, Send-5, Track-18, Env-4.

## Doc. 문서
- [ ] Doc-3 [P2] `simple-test` 스킬의 스모크 가짜 함수 목록에 `cv2.setWindowProperty` 추가(Track-3 뒤로 빠지면 스모크가 `NULL window`로 실패, 2026-11-29 발견) — 기획: 없음(AI 발견)

## Spec. 명세
- [ ] Spec-5 [P1] 노션 대조 반영 (노션 2026-11-29 21:53 판). 노션이 단순해져 태그가 `[Body-…]` → `[vb-…]`로 바뀌고 패킷 세부는 "프로토콜 문서로"로 넘겨짐
  - plan_review "노션에 적을 것" 1∼6은 패킷·받는 쪽 규칙이라 이제 기준이 저장소 → 지우고 "`[vb-Tech]`가 'CPU만 사용'으로 남음 → ONNX GPU 기본·RTX 4070으로 갱신" 1건만 남김. "결정됨"의 "노션 미반영" 표시도 정리
  - 명세 01의 `[Body-…]` 태그 25곳을 새 태그(`vb-Tech`, `vb-Track`, `vb-debug`, `vb-Client`, `vb-Log`)로 바꾸고, 노션에서 사라진 태그(`Body-Packet-*` 등)는 "프로토콜 문서로 넘김"으로 표시. CLAUDE.md "기획" 줄의 `[Body-…]` 표기도 갱신
  - `[vb-Track]` "컨트롤러가 장치 사양을 보고 프레임 선택(최대 60?)" → plan_review 보류에 추가
  - `[vb-Log]`(노션에 내용 없음)와 `logs/tracker_summary.log`의 관계는 사용자가 노션을 채우면 대조
  — 기획: 노션 `VishaSTD / VishasBody` / 명세: 01 전체
- [ ] (Spec-4에 더함) 노션 `[vs-Client-CommonConnect]`(시냅스 등록 공통 규약)와 송신 코드 차이: 재접속 3초(코드 2초), 등록 5초 이내·`client.registered` 미수신 10초 뒤 연결 단계로(코드는 접속·등록 응답 대기 3초), 관련 값은 VishasController에서 수정·git 제외 로컬 저장. 정확한 값은 VishaSynapse `docs/protocol/README.md`(11-27 `1fa8f3f` "공통 연결 동작·컨트롤러 설정")를 기준으로. 컨트롤러 연동은 새 기능이라 기획 먼저
- [ ] Spec-4 [P1] VishaSynapse 규약 대조: 명세 01이 참조한 판(`308e7bd`, 2026-11-18) 뒤로 `docs/protocol/README.md` 커밋 3개(2dc71b7, 9104e2f, 1eefccd)가 있음. Body(시그니처 31, 등록, 크기 한도)에 영향이 있는지 보고 참조 규약 해시를 갱신 — 기획: 없음(AI 발견) / 명세: 01 머리말

## Send. 송신
- [ ] Send-3 [P1] 새 실행 PC(RTX 4070)에서 방송 PC 서버로 LAN 송신 확인: `[송신] VishaSynapse 등록 완료`와 Vishamos 수신 — 기획: 없음(사용자 요청) / 명세: 01 §3
- [ ] Send-4 [P3] `config.local.json`에 `server_url` 항목이 없으면 `KeyError`로 멈춤(`main.py`의 `config["server_url"]`). `config.get`으로 바꾸면 송신 없이 트래킹 — 기획: 없음(AI 발견) / 명세: 01 §3

## Track. 트래킹
- [ ] Track-17 [P2] Logi Tune 설정(저조도 보정 끔, 노출 -6)이 Logi Tune 종료 후·USB 재연결 후에도 유지되는지 확인해 README에 적음 — 기획: 없음(사용자 요청)
- [ ] Track-14 [P1] 60 FPS 성능 측정: 손을 계속 보인 상태와 게임을 함께 켠 상태. 게임 FPS가 얼마나 떨어지는지도 봄 — 기획: 없음(사용자 요청) / 명세: 01 §1.2
- [ ] Track-15 [P1] C922 1280×720 화각 보정: `camera_fov_deg` 78(스펙 임시값)을 명세 01 §5.6 방법(줄자 직선 거리와 √(x²+y²+z²))으로 다시 맞춤 — 기획: `[Body-Packet-Root]` / 명세: 01 §5.6
- [ ] Track-16 [P2] 추가 측정: 거리별 검출률(추정 몸 3∼4m, 손 1.5∼2m), 점프·스쿼트 30초씩 검출률과 추적 끊김 횟수, 누운 자세(카메라 높게, 몸 옆). 결과로 노출·OneEuro 조정 — 기획: 없음(사용자 요청)
- [ ] Track-1 [P1] (60 FPS·C922로 측정) 정지 떨림 측정: 손 5초 정지 × 자세 2∼3개(책상 위, 들어 올림) → 손목 이동량 3mm 이하 양호, 5mm 초과면 스무딩 필요. 측정 모드 추가가 필요하면 별도 제안 — 기획: `[Body-Track-Smooth]` / 명세: 01 §1.5
- [ ] Track-2 [P1] 스무딩 위치 결정 (One Euro Filter, 트래커 쪽이면 1ms 미만) — 기획: `[Body-Track-Smooth]` / 명세: 01 §1.5 (보류 대기: 스무딩 여부와 위치). Unity 쪽 이중 필터(beta 0, 약 160ms 지연) 끄기 제안: Vishamos-#4
- [ ] Track-7 [P2] (재발 시) 손 오탐지: 가까이 앉아 팔을 내렸는데 오른손이 화면 우측 하단∼중앙에 검출됨(2026-11-23). 얼굴을 화면 중앙에 오게 카메라를 조정하니 줄어듦. 재발하면 짝지은 포즈 손목 visibility < 0.5이거나 손목끼리 너무 멀면(어깨너비 절반 등) 손을 버리는 안 — 기획: `[Body-Track-Hand]` / 명세: 01 §1.3
- [ ] Track-10 [P2] ONNX 백엔드의 가정한 값(OneEuro 계수, 손 영역 배율·이동)을 MediaPipe 공개 그래프 설정과 대조. 지금 값은 기억에 의존해 넣음(비교 결과는 양호) — 기획: 없음(AI 발견) / 명세: 01 §1.6

## Env. 환경
- [ ] Env-2 [P1] `requirements.txt` opencv 정리: mediapipe 1.2.0은 `opencv-contrib-python`(5.1.0.95)을 요구하고 `opencv-python`과 같은 `cv2` 폴더를 써서 서로 덮어씀. 실제로 불리는 것은 contrib → `opencv-python` 줄 삭제 권장. 실행 PC(RTX 4070) 확인: contrib 5.1.0.95 + opencv-python 5.0.0.93 둘 다 설치, `cv2` 5.1.0(contrib)이 불림 — 기획: 없음(AI 발견)
- [ ] Env-3 [P2] MSMF 카메라 열기가 오래 걸림(수 초 이상). `OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0` 전후로 열기 시간과 프레임당 읽기 비용을 재고 결정(측정 스크립트는 화면 없이 숫자만) — 기획: 없음(AI 발견)

## 올린 이슈
