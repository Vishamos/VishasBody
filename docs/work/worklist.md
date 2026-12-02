# 작업 목록

## 현재 진행 (갱신: 2026-12-02 23:55)
- 진행 중: 없음. 컨트롤러 묶음 qa: 자동 테스트 85개 통과 @`5f66d95`, 반려 없음. 실기기 확인은 plan_review 사용자 할 일(컨트롤러 항목). 태그 v0.2는 실기기 확인 뒤 제안. 부수(Track-21 1회차): 팔 내림 때 왼팔 vis 0.14∼0.49라 Vishamos가 Animator 자세로 페이드
- qa: Track-22·Send-9 자동 테스트 통과 @`d39699e`(112개), 반려 없음. 명세 보완 3건 반영(5.8, 5.10a, 6.8)
- 마지막 완료: Track-23(`0191fcd`, 백그라운드 실행, qa 전·실기기 확인 전). Send-9(`4b23ef6`, 컨트롤러 확인은 VishasController-#7 구현 뒤). Track-22 구현·실기기 확인(`acc0f5d`, `RootTracker`). Track-21 6회차 판정(보류 유지, 명세 01 §1.9). Send-8(`b2b27e9`)·Send-4(`b8ab1b2`), qa 전
- 대기: Track-2 ← Track-1 정지 떨림 측정값(plan_review 사용자 할 일)
- Track-23 실기기 1차(2026-12-02): 아이콘이 늦게 뜸. 아이콘을 모델 로딩·카메라 열기 뒤에 시작해서(`main.run`). 어느 쪽이 느린지는 가설(ONNX 세션 생성 vs MSMF 열기, Env-3), 시작 단계별 시간 로그로 가름. 제안(사용자 결정 대기): 아이콘을 맨 먼저 띄우고 툴팁 `시작 중`, 단계 시간 로그. 함께 제안: pythonw 처리되지 않은 예외를 `logs/`에 남기기
- 다음: 위 제안 결정 → Track-23 나머지 실기기 확인 → qa(Track-23, 명세 01 §2.6∼2.13) → Doc-3

## 영역
Doc(문서), Spec(명세), Send(송신), Track(트래킹), Env(환경) / 다음 번호: Doc-6, Spec-7, Send-10, Track-24, Env-4

## Doc. 문서
- [ ] Doc-3 [P2] `simple-test` 스모크 가짜 함수에 `cv2.setWindowProperty` 추가 — 기획: 없음(AI 발견) / 이슈: #10

## Send. 송신

## Track. 트래킹
- [ ] Track-2 [P1] 스무딩 여부와 위치 결정(One Euro, 트래커 쪽이면 1ms 미만) — 기획: `[Body-Track-Smooth]` / 명세: 01 §1.5 (보류 대기: 스무딩 여부와 위치)
- [ ] Track-10 [P2] ONNX 백엔드 가정 값(OneEuro 계수, 손 영역 배율·이동)을 MediaPipe 공개 그래프 설정과 대조 — 기획: 없음(AI 발견) / 명세: 01 §1.6

## Env. 환경
- [ ] Env-3 [P2] MSMF 카메라 열기 시간을 HW 변환 끔 전후로 재고 결정 — 기획: 없음(AI 발견) / 이슈: #8

## 올린 이슈
- 없음
