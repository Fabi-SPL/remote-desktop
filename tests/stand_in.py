"""
Starts host/server.py or host_gst/server.py with nothing real behind it.

    python tests/stand_in.py host --port 8099 --no-https
    python tests/stand_in.py host_gst --port 8099

The server file and its main() run as they are. Screen, keyboard, cursor, sound
and GStreamer are replaced, so no picture of this machine leaves it and no key
is pressed. The server listens on 127.0.0.1 only. Every input message that
reaches the keyboard part is printed as a line starting with INPUT.
"""
import asyncio
import json
import runpy
import sys
import types
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
MONITORS = [{"index": 0, "left": 0, "top": 0, "width": 320, "height": 200}]


def module(name, **members):
    m = types.ModuleType(name)
    m.__dict__.update(members)
    sys.modules[name] = m


class Keyboard:
    def __init__(self, monitors=None):
        pass

    def set_monitor(self, index):
        pass

    def handle(self, message):
        print("INPUT", json.dumps(message), flush=True)


class Cursor:
    def poll(self):
        return None


class Sound:
    def start(self, track):
        pass

    def stop(self):
        pass


def aiortc_parts():
    from aiortc import VideoStreamTrack

    class GreenScreen(VideoStreamTrack):
        frames_captured = frames_delivered = 0

        def __init__(self, monitor_index=0, fps=30):
            super().__init__()
            self.width, self.height = 320, 200
            self.mouse_x = self.mouse_y = 0.5

        def switch_monitor(self, index):
            pass

        def timing_report(self):
            return {"recv_ms_avg": 0.0, "gap_ms_avg": 0.0}

    module("encoder", ScreenCaptureTrack=GreenScreen)
    module("audio_bridge", AudioBridge=Sound)
    module("nvenc_patch", apply_nvenc_patch=lambda: False,
           install_send_pacer=lambda pc: None)


def gstreamer_parts():
    class Pipeline:
        frames_sent = 0

        def __init__(self, **kw):
            pass

        def start(self):
            print("PIPELINE started", flush=True)

        def stop(self):
            pass

    module("gst_pipeline", GstWebRTCPipeline=Pipeline,
           ensure_gst_initialized=lambda: None, shutdown_gst=lambda: None)


def main():
    host = sys.argv[1]
    module("capture", get_monitor_list=lambda: MONITORS)
    module("input_handler", InputHandler=Keyboard)
    module("cursor_capture", CursorTracker=Cursor)
    aiortc_parts() if host == "host" else gstreamer_parts()

    from aiohttp import web
    real_run = web.run_app
    web.run_app = lambda app, **kw: real_run(app, **{**kw, "host": "127.0.0.1"})

    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    server = REPO / host / "server.py"
    sys.argv = [str(server)] + sys.argv[2:]
    sys.path.insert(0, str(server.parent))
    runpy.run_path(str(server), run_name="__main__")


if __name__ == "__main__":
    main()
