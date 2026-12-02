# 작업 목록

## 현재 진행 (갱신: 2026-12-02)
- 진행 중: Track-21 측정 대기 — `.temp/track21_arm_depth.py` 준비됨(가짜 카메라 확인), 사용자가 `--backend onnx`·`mediapipe` 각 1회 실행 후 `_summary.txt` 판정(FORWARD z/길이 0.5 미만 → 깊이 눌림, vis 0.65 미만 비율 높음 → 페이드). 컨트롤러 묶음 qa: 컨트롤러 연동 묶음(명세 01 §3.6·3.7·§6) 자동 테스트 85개 통과 @`5f66d95`, 반려 없음. 실기기 확인은 plan_review 사용자 할 일(컨트롤러 항목). 태그 v0.2는 실기기 확인 뒤 제안
- 마지막 완료: Send-8(`b2b27e9`)·Send-4(`b8ab1b2`), qa 전. Doc-5(plan_review 정리, 명세 01 §3.6 상한 60, §4.2 종류 31 유지, 참조 규약 `d87ca42`), Track-20 보류(명세 01 §1.8)
- 대기: Track-2 ← Track-1 정지 떨림 측정값(plan_review 사용자 할 일)
- 다음: Doc-3

## 영역
Doc(문서), Spec(명세), Send(송신), Track(트래킹), Env(환경) / 다음 번호: Doc-6, Spec-7, Send-9, Track-21, Env-4

## Doc. 문서
- [ ] Doc-3 [P2] `simple-test` 스모크 가짜 함수에 `cv2.setWindowProperty` 추가 — 기획: 없음(AI 발견) / 이슈: #10

## Send. 송신

## Track. 트래킹
- [ ] Track-21 [P1] 실험: 팔을 앞으로 뻗어도 캐릭터 팔이 앞으로 안 가고 몸 속을 지나감(사용자 2026-12-02). 어깨→손목 z·visibility를 자세 4개 × 백엔드 2개로 측정해 원인(포즈 깊이 눌림 / visibility 페이드 / ONNX 차이)을 가름 — 기획: 없음(사용자 보고) / 명세: 01 §1.8·4.6
- [ ] Track-2 [P1] 스무딩 여부와 위치 결정(One Euro, 트래커 쪽이면 1ms 미만) — 기획: `[Body-Track-Smooth]` / 명세: 01 §1.5 (보류 대기: 스무딩 여부와 위치)
- [ ] Track-10 [P2] ONNX 백엔드 가정 값(OneEuro 계수, 손 영역 배율·이동)을 MediaPipe 공개 그래프 설정과 대조 — 기획: 없음(AI 발견) / 명세: 01 §1.6

## Env. 환경
- [ ] Env-3 [P2] MSMF 카메라 열기 시간을 HW 변환 끔 전후로 재고 결정 — 기획: 없음(AI 발견) / 이슈: #8

## 올린 이슈
- 없음
