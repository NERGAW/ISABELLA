"""Test the monitors of this computer: python -m Isabella.Display"""

import sys
from time import sleep

from .manager import DisplayError, DisplayManager


def main() -> int:
    manager = DisplayManager.from_config()
    try:
        monitors = manager.monitors()
    except DisplayError as error:
        print(f"FALHOU: {error}")
        return 1
    failures = 0
    for number, info in monitors.items():
        print(f"\nMonitor {number}: {info.name}{' (principal)' if info.primary else ''}")
        try:
            original = manager.brightness(number).levels[number]
            print(f"  Brilho atual: {original}%. Este monitor vai mudar de brilho por 2 segundos.")
            try:
                manager.set_brightness(original - 40 if original >= 60 else original + 40, number)
                sleep(2)
            finally:
                manager.set_brightness(original, number)
            print("  FUNCIONOU: brilho restaurado.")
        except DisplayError as error:
            failures += 1
            print(f"  FALHOU: {error}")
    print("\nSe os números estiverem trocados, use \"monitor_order\": [2, 1] em config/display.json.")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
