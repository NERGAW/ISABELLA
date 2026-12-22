"""Minimal ISABELLA bootstrap shared by GUI and CLI modes."""

import argparse

from Isabella.Runtime import ApplicationRuntime


def main() -> None:
    parser = argparse.ArgumentParser(description="I.S.A.B.E.L.L.A. local assistant")
    parser.add_argument("--cli", action="store_true", help="use the terminal interface")
    parser.add_argument("--control-center", action="store_true", help="open the engineering control center")
    parser.add_argument("--minimized", action="store_true", help="start in the notification area")
    args = parser.parse_args()
    if args.cli and args.control_center:
        parser.error("--control-center requires GUI mode")
    instance = None
    if not args.cli:
        from PySide6.QtWidgets import QApplication
        from Isabella.Interface.single_instance import SingleInstance
        application = QApplication.instance() or QApplication([])
        instance = SingleInstance()
        if not instance.acquire():
            print("A ISABELLA já está aberta.")
            return
    runtime = ApplicationRuntime.from_config(mode="cli" if args.cli else "gui", minimized=args.minimized)
    try:
        if not runtime.start():
            raise SystemExit(1)
        if instance:
            instance.activated.connect(runtime.show_window)
        if args.control_center:
            runtime.open_control_center()
        raise SystemExit(runtime.wait())
    finally:
        runtime.shutdown()
        if instance:
            instance.release()


if __name__ == "__main__":
    main()
