# 기획 검토 (plan_review)

형식은 `visha-common:design-work` 2절. 사용자만 할 수 있는 일만 둔다. 결정은 명세 `확정(대화)`, 보류는 명세 `보류` 행에 있다.

## 사용자 할 일
- 실제 서버에서 연결 확인(Send-3 흡수): 실행 PC → 방송 PC 서버 LAN 송신 시 `[송신] VishaSynapse 등록 완료`와 Vishamos 수신. 서버를 껐다 켜면 3초 간격 재접속·등록 완료 다시 나옴 (명세 01 §3)
- 컨트롤러가 생기면: `[카메라]`·`[루트]` 로그 수신, `config.get`·`config.set`, 바꾼 뒤 `config.local.json`에 `server_url`이 남는지. `tracking_enabled` false/true로 `INFERENCE PAUSED` 표시, 받는 쪽 아바타가 굳지 않는지, 재개 뒤 검출 복구 (명세 01 §6). `root_calibrate`(VishasController-#7 구현 뒤): true → `[루트] 기준 자세 재는 중`, 3초 뒤 저장 로그와 버튼 false 복귀, 재는 중 재요청 시 처음부터, 멈춤 중 요청은 재개 뒤부터, 자리 비우면 10초 뒤 warn과 false 복귀 (§6.8)
- Track-3 확인: 트래커 창이 시작할 때 맨 앞에 오고, 다른 창을 누르면 그 뒤로 가는지 (명세 01 §2.4)
- 이전 실행 PC(방송 PC)의 `.temp/live_bench_hand.py` 삭제: 카메라 영상 미리보기 창을 띄우는 측정 스크립트(안전 규칙 1 위반), git 제외라 그 PC에만 있음
- 정지 떨림 측정(Track-1 흡수, 60 FPS·C922): 손 5초 정지 × 자세 2∼3개 → 손목 이동량 3mm 이하 양호, 5mm 초과면 스무딩 필요. Track-2 보류를 푸는 값 (명세 01 §1.5)
- 60 FPS 성능 측정(Track-14 흡수): 손을 계속 보인 상태와 게임을 함께 켠 상태, 게임 FPS가 얼마나 떨어지는지 (명세 01 §1.2)
- 추가 측정(Track-16 흡수): 거리별 검출률(몸 3∼4m, 손 1.5∼2m), 점프·스쿼트 30초씩 검출률·추적 끊김 횟수, 누운 자세. 결과로 노출·OneEuro 조정 작업을 만듦
- Logi Tune 설정 유지 확인(Track-17 흡수): 저조도 보정 끔·노출 -6이 Logi Tune 종료 후·USB 재연결 후에도 남는지. 결과는 README에 적음
- Send-4 확인: `config.local.json`에서 `server_url`을 뺀 뒤 `BodyTracker.bat` 실행 → KeyError 없이 트래킹만 도는지 (명세 01 §3)
- Track-23 확인(백그라운드 실행, 명세 01 §2.6∼2.13): (1) `BodyTracker.bat` → 콘솔 닫히고 알림 영역(^ 안일 수 있음)에 아이콘, 창 없음 (2) 왼쪽 클릭 열기/숨기기, 열 때 맨 앞, 간단/디버그·거울 유지 (3) q·Esc·X는 숨기기만, QUIT·메뉴 종료 뒤 `logs/tracker_summary.log`에 요약 (4) 툴팁 연결 중 → 연결됨, 서버 끄면 연결 중 (5) 다시 실행하면 메시지 상자 (6) 창 숨긴 상태 `[요약]` FPS·frame 시간이 이전과 같거나 나은지 (7) `--console`이 예전과 같은지
- Env-3 측정: `BodyTracker.bat` 1∼2회 실행·종료(`[시작]`에 카메라 열기/해상도/FPS/카메라 조회가 나뉨). 가능하면 **cmd**에서 `set OPENCV_VIDEOIO_MSMF_ENABLE_HW_TRANSFORMS=0` 뒤 같은 창에서 1회 더(`[카메라] 요청` 줄에 `HW 변환 0`이 찍히는지 확인)
- (선택) Vishamos 인스펙터에서 `useFilter` 켬/끔으로 둔함 비교 (Vishamos-#4 반영됨)
