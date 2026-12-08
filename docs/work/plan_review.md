# 기획 검토 (plan_review)

형식은 `visha-common:design-work` 2절. 사용자만 할 수 있는 일만 둔다. 결정은 명세 `확정(대화)`, 보류는 명세 `보류` 행에 있다.

## 사용자 할 일
- Track-38 CPU 라벨 측정(약 30초, 옷 상관없음): BodyTracker를 끄고 `.venv/Scripts/python -B .temp/track37_record.py --backend mediapipe --cloth cpu` 실행, 1번 자세(왼손 책상 아래, 오른손 가슴 앞)만 하고 2번 준비 화면에서 `q`. 요약 1번 자세의 "모델 라벨" 틀림이 약 100%면 ONNX와 같은 버그, 약 0%면 ONNX만 고침
- 컨트롤러가 생기면: `[카메라]`·`[루트]` 로그 수신, `config.get`·`config.set`, 바꾼 뒤 `config.local.json`에 `server_url`이 남는지. `tracking_enabled` false/true로 `INFERENCE PAUSED` 표시, 받는 쪽 아바타가 굳지 않는지, 재개 뒤 검출 복구 (명세 01 §6). `root_calibrate`(VishasController-#7 구현 뒤): true → `[루트] 기준 자세 재는 중`, 3초 뒤 저장 로그와 버튼 false 복귀, 재는 중 재요청 시 처음부터, 멈춤 중 요청은 재개 뒤부터, 자리 비우면 10초 뒤 warn과 false 복귀 (§6.8)
- Track-3 확인: 트래커 창이 시작할 때 맨 앞에 오고, 다른 창을 누르면 그 뒤로 가는지 (명세 01 §2.4)
- 이전 실행 PC(방송 PC)의 `.temp/live_bench_hand.py` 삭제: 카메라 영상 미리보기 창을 띄우는 측정 스크립트(안전 규칙 1 위반), git 제외라 그 PC에만 있음
- Track-2 눈 확인(명세 01 §1.5, 수치 재측정은 2026-12-03 완료): 받는 쪽 `useFilter`를 끈 상태에서 가만히 있을 때 아바타 손이 떨려 보이는지, 손을 휘두를 때 굼떠 보이는지. 떨리면 원본 떨림(조명) 확인 또는 설정 강화((0.1, 15): 지연 51ms) 결정
- 60 FPS 성능 측정(Track-14 흡수): 손을 계속 보인 상태와 게임을 함께 켠 상태, 게임 FPS가 얼마나 떨어지는지 (명세 01 §1.2)
- 추가 측정(Track-16 흡수): 거리별 검출률(몸 3∼4m, 손 1.5∼2m), 점프·스쿼트 30초씩 검출률·추적 끊김 횟수, 누운 자세. 결과로 노출·OneEuro 조정 작업을 만듦
- Logi Tune 설정 유지 확인(Track-17 흡수): 저조도 보정 끔·노출 -6이 Logi Tune 종료 후·USB 재연결 후에도 남는지. 결과는 README에 적음
- Send-4 확인: `config.local.json`에서 `server_url`을 뺀 뒤 `BodyTracker.bat` 실행 → KeyError 없이 트래킹만 도는지 (명세 01 §3)
- (선택) Vishamos 인스펙터에서 `useFilter` 켬/끔으로 둔함 비교 (Vishamos-#4 반영됨)
- Track-34 확인(명세 01 §5.11): 앉아서 시작해 `[루트] 기준 자세 저장 … 자리 x, z`가 평소 자리(약 +0.05, −1.0)와 비슷한지, 자리를 비우면 디버그 화면이 `IGNORED: FAR FROM SEAT`로 바뀌는지, 종료 요약에 `자리 밖으로 거른 프레임` 줄이 나오는지
- Send-10 남은 확인(명세 01 §3.8): 컨트롤러에서 `disconnect_pause_min`을 바꾸면 `config.get`에 반영되고 `config.local.json`에 저장되는지
