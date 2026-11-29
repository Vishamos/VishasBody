"""카메라 읽기 스레드: cap.read()(MJPG 해제 포함)를 메인 루프와 겹쳐 돌린다.

메인 루프가 추론·그리기를 하는 동안 다음 프레임을 미리 읽어 두므로,
한 바퀴 시간이 "읽기 + 처리"의 합이 아니라 둘 중 큰 쪽이 된다 (2026-11-29, 1280x720 60 FPS에서 합이 예산을 넘음).
최신 프레임 하나만 보관하고, 메인 루프가 못 가져간 프레임은 덮어쓴다(실시간이라 밀린 프레임은 버림).
C#으로 치면 백그라운드 Task가 lock 안에서 최신 프레임 변수를 덮어쓰고 Monitor.PulseAll로 깨우는 구조.
"""
import threading
import time


class CameraReader:
    def __init__(self, cap):
        self.cap = cap
        self._cond = threading.Condition()   # 잠금 + 새 프레임 알림
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, name="camera", daemon=True)
        self._frame = None
        self._frame_time = 0.0    # 프레임을 다 읽은 시각 (time.time())
        self._seq = 0             # 지금까지 읽은 프레임 수 = 최신 프레임 번호
        self._running = True
        self.read_sec_sum = 0.0   # cap.read() 시간 합 (해제 포함). 스레드 종료 뒤에 읽음

    def start(self):
        self._thread.start()
        return self

    def _run(self):
        while not self._stop.is_set() and self.cap.isOpened():
            t = time.perf_counter()
            ok, frame = self.cap.read()
            if not ok:
                break
            with self._cond:
                self.read_sec_sum += time.perf_counter() - t
                self._frame, self._frame_time = frame, time.time()
                self._seq += 1
                self._cond.notify_all()
        with self._cond:
            self._running = False
            self._cond.notify_all()

    def next_frame(self, last_seq):
        """last_seq보다 새 프레임이 올 때까지 기다린다. (번호, 프레임, 읽은 시각), 카메라가 끝났으면 None."""
        with self._cond:
            self._cond.wait_for(lambda: self._seq > last_seq or not self._running)
            if self._seq <= last_seq:
                return None
            return self._seq, self._frame, self._frame_time

    @property
    def frames(self):
        return self._seq

    def stop(self, timeout=1.0):
        # 종료 이벤트 -> join. cap.read()가 막혀 있으면 timeout 뒤 넘어가고, 호출한 쪽이 cap.release()로 끊음
        self._stop.set()
        self._thread.join(timeout)
