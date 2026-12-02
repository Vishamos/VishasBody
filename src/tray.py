"""알림 영역 아이콘. 기준: 명세 01 §2.6∼2.9.

아이콘은 별도 스레드에서 돌고, 메인 루프와는 WindowControl의 플래그(Lock)로만 주고받는다.
OpenCV 창 처리(imshow·waitKey·destroyWindow)는 메인 루프에서만 한다. 아이콘 메뉴는 플래그만 바꾼다.
"""
import threading

import pystray
from PIL import Image, ImageDraw

TITLE = "VishasBody"
ICON_SIZE = 64
STATUS_STARTING = "시작 중"   # 모델 로딩·카메라 열기 동안의 툴팁 (명세 01 §2.14)
READY_TIMEOUT = 2.0         # 아이콘이 뜰 때까지 기다리는 최대 시간(초)


class WindowControl:
    """창 보이기 요청과 종료 요청. 아이콘 스레드가 쓰고 메인 루프가 읽는다 (C#의 lock으로 지킨 bool 필드)"""

    def __init__(self, visible=False):
        self._lock = threading.Lock()
        self._visible = visible
        self._quit = False

    @property
    def window_visible(self):
        with self._lock:
            return self._visible

    @property
    def quit_requested(self):
        with self._lock:
            return self._quit

    def set_visible(self, visible):
        with self._lock:
            self._visible = visible

    def toggle(self):
        with self._lock:
            self._visible = not self._visible

    def request_quit(self):
        with self._lock:
            self._quit = True


def draw_icon():
    # 이미지 파일 없이 코드로 그림: 파란 바탕에 흰 사람 모양(머리 + 어깨)
    image = Image.new("RGB", (ICON_SIZE, ICON_SIZE), (30, 90, 200))
    pen = ImageDraw.Draw(image)
    pen.ellipse((22, 8, 42, 28), fill="white")
    pen.ellipse((8, 34, 56, 80), fill="white")
    return image


class TrayIcon:
    def __init__(self, control, status):
        menu = pystray.Menu(
            pystray.MenuItem("창 열기/숨기기", lambda icon, item: control.toggle(), default=True),   # default = 왼쪽 클릭
            pystray.MenuItem("종료", lambda icon, item: control.request_quit()))
        self._status = status
        self._icon = pystray.Icon(TITLE, draw_icon(), self._title(status), menu)
        self._ready = threading.Event()   # 아이콘 창이 만들어져 stop·title을 불러도 되는 때 (C#의 ManualResetEvent)
        self._thread = threading.Thread(target=lambda: self._icon.run(self._setup), name="tray", daemon=True)

    def _setup(self, icon):
        # 아이콘 스레드에서 한 번 불림. setup을 주면 pystray가 아이콘을 자동으로 보이지 않으므로 직접 켬
        icon.visible = True
        self._ready.set()

    @staticmethod
    def _title(status):
        return f"{TITLE} - {status}"

    def start(self):
        self._thread.start()

    def set_status(self, status):
        # 메인 루프용. 툴팁은 상태가 바뀔 때만 갱신 (명세 01 §2.9)
        if status != self._status:
            self._status = status
            self._ready.wait(READY_TIMEOUT)   # 아이콘이 뜨기 전에 바꾸면 pystray가 실패함
            self._icon.title = self._title(status)

    def stop(self):
        # 시작 직후 실패해도 아이콘이 다 뜬 뒤에 내림 (명세 01 §2.14)
        self._ready.wait(READY_TIMEOUT)
        self._icon.stop()
        self._thread.join(timeout=1.0)
