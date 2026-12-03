# 기획 검토 (plan_review)

형식은 `visha-common:design-work` 2절. 사용자만 할 수 있는 일만 둔다. 결정은 명세 `확정(대화)`, 보류는 명세 `보류` 행에 있다.

## 사용자 할 일
- 실제 서버에서 연결 확인(Send-3 흡수): 실행 PC → 방송 PC 서버 LAN 송신 시 `[송신] VishaSynapse 등록 완료`와 Vishamos 수신. 서버를 껐다 켜면 3초 간격 재접속·등록 완료 다시 나옴 (명세 01 §3)
- 컨트롤러가 생기면: `[카메라]`·`[루트]` 로그 수신, `config.get`·`config.set`, 바꾼 뒤 `config.local.json`에 `server_url`이 남는지. `tracking_enabled` false/true로 `INFERENCE PAUSED` 표시, 받는 쪽 아바타가 굳지 않는지, 재개 뒤 검출 복구 (명세 01 §6). `root_calibrate`(VishasController-#7 구현 뒤): true → `[루트] 기준 자세 재는 중`, 3초 뒤 저장 로그와 버튼 false 복귀, 재는 중 재요청 시 처음부터, 멈춤 중 요청은 재개 뒤부터, 자리 비우면 10초 뒤 warn과 false 복귀 (§6.8)
- Track-3 확인: 트래커 창이 시작할 때 맨 앞에 오고, 다른 창을 누르면 그 뒤로 가는지 (명세 01 §2.4)
- 이전 실행 PC(방송 PC)의 `.temp/live_bench_hand.py` 삭제: 카메라 영상 미리보기 창을 띄우는 측정 스크립트(안전 규칙 1 위반), git 제외라 그 PC에만 있음
- Track-2 재측정(명세 01 §1.5): `.venv\Scripts\python -B .temp\track2_still_jitter.py`(ONNX)와 `--backend mediapipe`. 요약의 "보냄 손목 빠른 떨림"이 PALMS·FISTS에서 3mm 이하인지(원본과 한 번에 비교됨). DESK는 카메라가 모니터 위라 손이 화면 밖이어서 무시. 평소 실행에서 손을 휘두를 때 아바타 팔이 굼떠 보이지 않는지
- 60 FPS 성능 측정(Track-14 흡수): 손을 계속 보인 상태와 게임을 함께 켠 상태, 게임 FPS가 얼마나 떨어지는지 (명세 01 §1.2)
- 추가 측정(Track-16 흡수): 거리별 검출률(몸 3∼4m, 손 1.5∼2m), 점프·스쿼트 30초씩 검출률·추적 끊김 횟수, 누운 자세. 결과로 노출·OneEuro 조정 작업을 만듦
- Logi Tune 설정 유지 확인(Track-17 흡수): 저조도 보정 끔·노출 -6이 Logi Tune 종료 후·USB 재연결 후에도 남는지. 결과는 README에 적음
- Send-4 확인: `config.local.json`에서 `server_url`을 뺀 뒤 `BodyTracker.bat` 실행 → KeyError 없이 트래킹만 도는지 (명세 01 §3)
- (선택) Vishamos 인스펙터에서 `useFilter` 켬/끔으로 둔함 비교 (Vishamos-#4 반영됨)
