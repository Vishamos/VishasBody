# 작업 목록

## 현재 진행 (갱신: 2026-12-02 21:40)
- 진행 중: 없음. 컨트롤러 묶음 qa: 자동 테스트 85개 통과 @`5f66d95`, 반려 없음. 실기기 확인은 plan_review 사용자 할 일(컨트롤러 항목). 태그 v0.2는 실기기 확인 뒤 제안. 부수(Track-21 1회차): 팔 내림 때 왼팔 vis 0.14∼0.49라 Vishamos가 Animator 자세로 페이드
- 마지막 완료: Track-22 기획(명세 01 §5.8∼5.10, 6.8, 7회차 측정: 팔 앞 흔들림은 4cm로 해결, 고개 숙임 루트 +12cm는 골반 추측 탓). Track-21 6회차 판정(보류 유지, 명세 01 §1.9). Send-8(`b2b27e9`)·Send-4(`b8ab1b2`), qa 전
- 대기: Track-2 ← Track-1 정지 떨림 측정값(plan_review 사용자 할 일)
- 다음: Track-22 → Send-9 → Doc-3

## 영역
Doc(문서), Spec(명세), Send(송신), Track(트래킹), Env(환경) / 다음 번호: Doc-6, Spec-7, Send-10, Track-23, Env-4

## Doc. 문서
- [ ] Doc-3 [P2] `simple-test` 스모크 가짜 함수에 `cv2.setWindowProperty` 추가 — 기획: 없음(AI 발견) / 이슈: #10

## Send. 송신
- [ ] Send-9 [P1] 컨트롤러 키 `root_calibrate`(기준 자세 다시 재기) — 기획: 없음(사용자 요청) / 명세: 01 §6.8 / 이슈: VishasController-#7

## Track. 트래킹
- [ ] Track-22 [P1] 앉은 자세 루트 = 어깨 중점 − 기준 오프셋(시작 3초 중앙값) — 기획: 없음(Track-21에서 발견) / 명세: 01 §5.8∼5.10
- [ ] Track-2 [P1] 스무딩 여부와 위치 결정(One Euro, 트래커 쪽이면 1ms 미만) — 기획: `[Body-Track-Smooth]` / 명세: 01 §1.5 (보류 대기: 스무딩 여부와 위치)
- [ ] Track-10 [P2] ONNX 백엔드 가정 값(OneEuro 계수, 손 영역 배율·이동)을 MediaPipe 공개 그래프 설정과 대조 — 기획: 없음(AI 발견) / 명세: 01 §1.6

## Env. 환경
- [ ] Env-3 [P2] MSMF 카메라 열기 시간을 HW 변환 끔 전후로 재고 결정 — 기획: 없음(AI 발견) / 이슈: #8

## 올린 이슈
- 없음
