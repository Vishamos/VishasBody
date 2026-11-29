# 작업 목록

## 현재 진행 (갱신: 2026-11-29 23:40)
- 진행 중: 없음
- 마지막 완료: Spec-5 노션 대조 반영, Spec-4 Synapse 규약 대조(참조 `c424b9e`), Spec-6 컨트롤러 연동 기획 → 명세 01 §3.6·3.7, §6
- 대기:
  - (사용자, Vishamos) Vishamos-#4 전에 인스펙터 `beta` 0 → 10으로 둔함 비교 가능
  - (사용자) Track-3 확인: 트래커 창이 시작할 때 맨 앞에 오고, 다른 창을 누르면 그 뒤로 가는지
  - (사용자) 서버를 껐다 켰을 때 `[송신] VishaSynapse 등록 완료`가 다시 나오는지
  - (사용자, 이전 실행 PC = 방송 PC) `.temp/live_bench_hand.py` 삭제: Track-8 작업 중 카메라 영상 미리보기 창을 띄운 측정 스크립트(안전 규칙 1 위반). git 제외라 그 PC에만 있음
  - (사용자) 노션 정리 (`docs/work/plan_review.md` "노션에 적을 것" 4건)
- 다음:
  1. Send-5 + Send-6 + Send-7 (모두 `synapse_sender.py`, 한 묶음으로 developer에게) → Track-18 → Doc-4
  2. Track-14 → Track-15 → Track-1(60 FPS로 측정)

## 운영 방식
- 형식과 규칙은 `visha-common:design-work` 5절. 끝난 항목은 명세 "구현 현황"에 반영하고 지운다. 명세 밖 항목은 커밋 메시지(작업 번호 포함)로만 남는다.
- 근거 기획이 없으면 `기획: 없음(AI 발견)` 또는 `기획: 없음(사용자 요청)`.
- 영역: Doc(문서), Spec(명세), Send(송신), Track(트래킹), Env(환경). 다음 번호: Doc-5, Spec-7, Send-8, Track-19, Env-4.

## Doc. 문서
- [ ] Doc-4 [P1] `docs/protocol/README.md`에 컨트롤러(41)용 절 추가: Body가 받는 `config.get`·`config.set` 키·범위·기본값, 카메라 값은 다시 켜야 적용, `tracking_enabled`, 보내는 `log` 등급. 명세 01 §6을 받는 쪽(컨트롤러) 시점으로 정리 — 기획: `[vb-Client]` / 명세: 01 §6
- [ ] Doc-3 [P2] `simple-test` 스킬의 스모크 가짜 함수 목록에 `cv2.setWindowProperty` 추가(Track-3 뒤로 빠지면 스모크가 `NULL window`로 실패, 2026-11-29 발견) — 기획: 없음(AI 발견)

## Spec. 명세
## Send. 송신
- [ ] Send-3 [P1] 새 실행 PC(RTX 4070)에서 방송 PC 서버로 LAN 송신 확인: `[송신] VishaSynapse 등록 완료`와 Vishamos 수신 — 기획: 없음(사용자 요청) / 명세: 01 §3
- [ ] Send-5 [P1] 연결 시간 값과 주소 형식 오류 처리: 재접속 3초, 등록 대기 10초, `config.local.json` 선택 키 `reconnect_sec`·`register_timeout_sec`(없거나 잘못되면 기본값), 주소 형식 오류면 오류 한 번 출력 후 송신 스레드 종료(트래킹 계속). README 설정 항목에 두 키 추가. 확인: 가짜 서버가 등록 답을 안 줄 때 10초 뒤 재접속, 잘못된 주소에서 재시도 없음 — 기획: `[vb-Client]` / 명세: 01 §3.6, §3.7
- [ ] Send-6 [P1] 컨트롤러 설정 받기: 등록된 연결에서 41의 `config.get`·`config.set` 받기, 키 검사, `config.local.json` 저장(다른 키 유지, 임시 파일 → 바꿔치기), 연결 시간 값 다음 재접속부터, `tracking_enabled`는 메인 루프에 전달, 처리 뒤 현재 설정 답. 확인: 가짜 서버(41 흉내)로 get 답, set 뒤 파일 내용·답, 잘못된 값 무시, `server_url` 미포함 — 기획: `[vb-Client]` / 명세: 01 §6.1∼6.5
- [ ] Send-7 [P1] 컨트롤러 로그 보내기: 콘솔 줄을 `log`로도 보냄(등급 매김), 등록 전 최근 20건 쌓았다가 등록 시 보냄, 주소 미포함. 확인: 가짜 서버로 등록 전 로그가 등록 뒤 순서대로 오는지, 20건 초과 시 오래된 것 버림 — 기획: `[vb-Log]` / 명세: 01 §6.6
- [ ] Send-4 [P3] `config.local.json`에 `server_url` 항목이 없으면 `KeyError`로 멈춤(`main.py`의 `config["server_url"]`). `config.get`으로 바꾸면 송신 없이 트래킹 — 기획: 없음(AI 발견) / 명세: 01 §3

## Track. 트래킹
- [ ] Track-18 [P1] 추론 멈춤/재개(`tracking_enabled`): 멈추면 추론 안 함, 빈 패킷 초당 5번, 화면에 "추론 멈춤" 글자, 재개 시 ONNX 추적 상태 초기화, 종료 요약은 추론한 프레임만. 확인: 가짜 카메라 스모크로 멈춤 중 추론 호출 0·빈 패킷 간격 약 200ms·재개 후 정상 패킷 — 기획: VishasController `[vc-simple_module]` / 명세: 01 §6.7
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
