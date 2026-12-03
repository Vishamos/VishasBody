# 기획 검토 (plan_review)

형식은 `visha-common:design-work` 2절. 사용자만 할 수 있는 일만 둔다. 결정은 명세 `확정(대화)`, 보류는 명세 `보류` 행에 있다.

## 사용자 할 일
- 실제 서버에서 연결 확인(Send-3 흡수): 실행 PC → 방송 PC 서버 LAN 송신 시 `[송신] VishaSynapse 등록 완료`와 Vishamos 수신. 서버를 껐다 켜면 3초 간격 재접속·등록 완료 다시 나옴 (명세 01 §3)
- 컨트롤러가 생기면: `[카메라]`·`[루트]` 로그 수신, `config.get`·`config.set`, 바꾼 뒤 `config.local.json`에 `server_url`이 남는지. `tracking_enabled` false/true로 `INFERENCE PAUSED` 표시, 받는 쪽 아바타가 굳지 않는지, 재개 뒤 검출 복구 (명세 01 §6). `root_calibrate`(VishasController-#7 구현 뒤): true → `[루트] 기준 자세 재는 중`, 3초 뒤 저장 로그와 버튼 false 복귀, 재는 중 재요청 시 처음부터, 멈춤 중 요청은 재개 뒤부터, 자리 비우면 10초 뒤 warn과 false 복귀 (§6.8)
- Track-3 확인: 트래커 창이 시작할 때 맨 앞에 오고, 다른 창을 누르면 그 뒤로 가는지 (명세 01 §2.4)
- 이전 실행 PC(방송 PC)의 `.temp/live_bench_hand.py` 삭제: 카메라 영상 미리보기 창을 띄우는 측정 스크립트(안전 규칙 1 위반), git 제외라 그 PC에만 있음
- 정지 떨림 측정(Track-1 흡수, 60 FPS·C922): 손 5초 정지 × 자세 2∼3개 → 손목 이동량 3mm 이하 양호, 5mm 초과면 스무딩 필요. **두 백엔드에서 각각**: 기본 `BodyTracker.bat`(ONNX, 손에 OneEuro 스무딩이 걸려 있음)과 `BodyTrackerCPU.bat`(MediaPipe, 손 스무딩 없음). 둘의 차이로 "지금 ONNX 스무딩으로 충분한가"도 판단. Track-2 보류를 푸는 값 (명세 01 §1.5, 차이는 §1.6 구현 현황)
- 팔짱·두 손 겹침 확인(Track-28 `ed4fda4` 반영됨): 기본(ONNX)과 `BodyTrackerCPU.bat`에서 같은 동작(팔짱, 손 포개기)을 해 보고 증상을 적기. 한쪽 손이 사라짐 → 중복 판정(Track-28로 개선 기대), 좌우가 뒤바뀜 → 좌우 판정(포즈 손목 기준) 문제라 따로 작업. CPU에서도 같으면 ONNX만의 문제가 아님. 함께: 양손을 교차해 지나갈 때 한 손이 왼손·오른손으로 번갈아 잡히던 옛 문제(판정식을 바꾸기 전 고쳤던 것)가 다시 생기지 않는지 (명세 01 §1.6)
- 60 FPS 성능 측정(Track-14 흡수): 손을 계속 보인 상태와 게임을 함께 켠 상태, 게임 FPS가 얼마나 떨어지는지 (명세 01 §1.2)
- 추가 측정(Track-16 흡수): 거리별 검출률(몸 3∼4m, 손 1.5∼2m), 점프·스쿼트 30초씩 검출률·추적 끊김 횟수, 누운 자세. 결과로 노출·OneEuro 조정 작업을 만듦
- Logi Tune 설정 유지 확인(Track-17 흡수): 저조도 보정 끔·노출 -6이 Logi Tune 종료 후·USB 재연결 후에도 남는지. 결과는 README에 적음
- Send-4 확인: `config.local.json`에서 `server_url`을 뺀 뒤 `BodyTracker.bat` 실행 → KeyError 없이 트래킹만 도는지 (명세 01 §3)
- (선택) Vishamos 인스펙터에서 `useFilter` 켬/끔으로 둔함 비교 (Vishamos-#4 반영됨)
