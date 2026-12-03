# 기획 검토 (plan_review)

형식은 `visha-common:design-work` 2절. 사용자만 할 수 있는 일만 둔다. 결정은 명세 `확정(대화)`, 보류는 명세 `보류` 행에 있다.

## 사용자 할 일
- 실제 서버에서 연결 확인(Send-3 흡수): 실행 PC → 방송 PC 서버 LAN 송신 시 `[송신] VishaSynapse 등록 완료`와 Vishamos 수신. 서버를 껐다 켜면 3초 간격 재접속·등록 완료 다시 나옴 (명세 01 §3)
- 컨트롤러가 생기면: `[카메라]`·`[루트]` 로그 수신, `config.get`·`config.set`, 바꾼 뒤 `config.local.json`에 `server_url`이 남는지. `tracking_enabled` false/true로 `INFERENCE PAUSED` 표시, 받는 쪽 아바타가 굳지 않는지, 재개 뒤 검출 복구 (명세 01 §6). `root_calibrate`(VishasController-#7 구현 뒤): true → `[루트] 기준 자세 재는 중`, 3초 뒤 저장 로그와 버튼 false 복귀, 재는 중 재요청 시 처음부터, 멈춤 중 요청은 재개 뒤부터, 자리 비우면 10초 뒤 warn과 false 복귀 (§6.8)
- Track-3 확인: 트래커 창이 시작할 때 맨 앞에 오고, 다른 창을 누르면 그 뒤로 가는지 (명세 01 §2.4)
- 이전 실행 PC(방송 PC)의 `.temp/live_bench_hand.py` 삭제: 카메라 영상 미리보기 창을 띄우는 측정 스크립트(안전 규칙 1 위반), git 제외라 그 PC에만 있음
- 정지 떨림 측정(Track-1 흡수, 60 FPS·C922): 손 5초 정지 × 자세 2∼3개 → 손목 이동량 3mm 이하 양호, 5mm 초과면 스무딩 필요. **두 백엔드에서 각각**: 기본 `BodyTracker.bat`(ONNX, 손에 OneEuro 스무딩이 걸려 있음)과 `BodyTrackerCPU.bat`(MediaPipe, 손 스무딩 없음). 둘의 차이로 "지금 ONNX 스무딩으로 충분한가"도 판단. Track-2 보류를 푸는 값 (명세 01 §1.5, 차이는 §1.6 구현 현황)
- 팔목 교차 원인 가르기(2026-12-03 사용자 보고: 전완 중간∼팔목 교차 때 좌우 반대 또는 잠깐 미검출. 손바닥 포개기는 잘 됨, 포개고 회전 시 한 손만 보이는 것은 가림이라 제외): 디버그 화면(`d`)에서 교차 때 몸 뼈대 팔(포즈 손목 15·16)이 서로 바뀌는지, 손이 사라질 때 몸 팔은 남는지. 종료 요약 "오검출로 버린 손 검출 N개"가 평소보다 큰지. 가능하면 `BodyTrackerCPU.bat`도. 포즈가 바뀜 → 좌우 연속성 유지 작업, 버린 손 증가 → §1.7 필터 완화 작업 (명세 01 §1.3, §1.7)
- 60 FPS 성능 측정(Track-14 흡수): 손을 계속 보인 상태와 게임을 함께 켠 상태, 게임 FPS가 얼마나 떨어지는지 (명세 01 §1.2)
- 추가 측정(Track-16 흡수): 거리별 검출률(몸 3∼4m, 손 1.5∼2m), 점프·스쿼트 30초씩 검출률·추적 끊김 횟수, 누운 자세. 결과로 노출·OneEuro 조정 작업을 만듦
- Logi Tune 설정 유지 확인(Track-17 흡수): 저조도 보정 끔·노출 -6이 Logi Tune 종료 후·USB 재연결 후에도 남는지. 결과는 README에 적음
- Send-4 확인: `config.local.json`에서 `server_url`을 뺀 뒤 `BodyTracker.bat` 실행 → KeyError 없이 트래킹만 도는지 (명세 01 §3)
- (선택) Vishamos 인스펙터에서 `useFilter` 켬/끔으로 둔함 비교 (Vishamos-#4 반영됨)
