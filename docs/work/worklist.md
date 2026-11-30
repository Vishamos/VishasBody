# 작업 목록

## 현재 진행 (갱신: 2026-11-30 10:30)
- 진행 중: 컨트롤러 연동 묶음 — Track-18 (Developer)
- 마지막 완료: Send-5∼7 `47ddd91`, worklist 새 형식 정리(#4)
- 대기: Track-2 ← Track-1 정지 떨림 측정값(plan_review 사용자 할 일)
- 다음: Doc-4 (컨트롤러 연동 묶음 끝나면 qa)

## 영역
Doc(문서), Spec(명세), Send(송신), Track(트래킹), Env(환경) / 다음 번호: Doc-5, Spec-7, Send-9, Track-19, Env-4

## Doc. 문서
- [ ] Doc-4 [P1] `docs/protocol/README.md`에 컨트롤러(41)용 절 추가(받는 설정 키·범위·기본값, 보내는 `log` 등급) — 기획: `[vb-Client]` / 명세: 01 §6
- [ ] Doc-3 [P2] `simple-test` 스모크 가짜 함수에 `cv2.setWindowProperty` 추가 — 기획: 없음(AI 발견) / 이슈: #10

## Send. 송신
- [ ] Send-8 [P2] 등록 답이 JSON 객체가 아니면 등록 실패로 보고 재접속 — 기획: 없음(AI 발견) / 명세: 01 §3.6 / 이슈: #6
- [ ] Send-4 [P2] `server_url`이 없으면 멈추지 않고 송신 없이 트래킹 — 기획: 없음(AI 발견) / 명세: 01 §3 / 이슈: #5

## Track. 트래킹
- [ ] Track-18 [P1] 추론 멈춤/재개(`tracking_enabled`), 멈출 때 빈 패킷 1번 — 기획: VishasController `[vc-simple_module]` / 명세: 01 §6.7
- [ ] Track-2 [P1] 스무딩 여부와 위치 결정(One Euro, 트래커 쪽이면 1ms 미만) — 기획: `[Body-Track-Smooth]` / 명세: 01 §1.5 (보류 대기: 스무딩 여부와 위치)
- [ ] Track-7 [P2] (재발 시) 포즈 손목과 먼 손 검출 버리기 — 기획: `[Body-Track-Hand]` / 명세: 01 §1.3 / 이슈: #9
- [ ] Track-10 [P2] ONNX 백엔드 가정 값(OneEuro 계수, 손 영역 배율·이동)을 MediaPipe 공개 그래프 설정과 대조 — 기획: 없음(AI 발견) / 명세: 01 §1.6

## Env. 환경
- [ ] Env-2 [P1] `requirements.txt`에서 `opencv-python` 줄 삭제(의존성 변경, 사용자 승인 필요) — 기획: 없음(AI 발견) / 이슈: #7
- [ ] Env-3 [P2] MSMF 카메라 열기 시간을 HW 변환 끔 전후로 재고 결정 — 기획: 없음(AI 발견) / 이슈: #8

## 올린 이슈
- 없음
