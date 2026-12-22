"""See what ISABELLA understands from your hands, without changing the computer:

python -m Isabella.Gestures
"""

import sys
from time import monotonic, perf_counter

from Isabella.Core.config import PROJECT_ROOT
from Isabella.Vision.camera import CameraCapture, CameraError
from Isabella.Vision.manager import load_vision_config
from .hand import FINGERS, measure
from .machine import GestureMachine, HandPhase
from .manager import load_gesture_config
from .tracker import HandTracker, TrackerError, install_model


NAMES = {"volume": "volume", "brightness": "brilho", "monitor": "monitor"}


def main() -> int:
    import cv2

    config = load_gesture_config()
    print("Preparando o modelo de mãos...")
    path = PROJECT_ROOT / config["model_path"]
    camera = CameraCapture(load_vision_config().get("camera_device"))
    try:
        install_model(path, config["model_url"], config["model_sha256"])
        tracker = HandTracker(path, config)
        camera.configure(int(config["camera_width"]), int(config["camera_height"]), int(config["camera_fps"]))
        camera.read()
    except (TrackerError, CameraError) as error:
        print(f"FALHOU: {error}")
        return 1
    values = {"volume": 50.0, "brightness": 50.0}
    machine = GestureMachine(config, values.get)
    times: list[float] = []
    print("FUNCIONOU. Nada será alterado no computador. Tecle Q na janela para sair.")
    try:
        while True:
            image = camera.read()
            started = perf_counter()
            hands = tracker.detect(image, monotonic())
            times.append((perf_counter() - started) * 1000)
            outputs, views = machine.update(hands, monotonic())
            for output in outputs:
                if output.control in values:
                    values[output.control] = output.value
                print(f"{NAMES[output.control]}: {'todos' if output.control == 'monitor' and not output.value else output.value}")
            height, width = image.shape[:2]
            for hand in hands:
                for finger in FINGERS.values():
                    chain = [(int(hand.image[i][0] * width), int(hand.image[i][1] * height)) for i in (0, *finger)]
                    for a, b in zip(chain, chain[1:]):
                        cv2.line(image, a, b, (232, 215, 84), 2)
            image = cv2.flip(image, 1)
            for row, view in enumerate(views):
                active = view.phase in {HandPhase.ADJUSTING, HandPhase.SELECTED}
                side = "direita" if view.side == "right" else "esquerda"
                cv2.putText(image, f"{side}: {view.shape.value} / {view.phase.value} {view.value if view.value is not None else ''}", (10, 30 + 28 * row), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (90, 220, 90) if active else (230, 230, 230), 2)
            for row, hand in enumerate(hands):
                bends, gap = measure(hand)
                numbers = " ".join(f"{bend:.0f}" for bend in bends.values())
                cv2.putText(image, f"dedos {numbers} | espaco {gap:.2f}", (10, height - 40 - 24 * row), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (232, 215, 84), 1)
            recent = times[-30:]
            cv2.putText(image, f"{sum(recent) / len(recent):.0f} ms", (10, height - 12), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (230, 230, 230), 1)
            cv2.imshow("ISABELLA - teste de gestos (Q sai)", image)
            if cv2.waitKey(1) & 0xFF in {ord("q"), ord("Q"), 27}:
                break
    except (CameraError, KeyboardInterrupt):
        pass
    finally:
        camera.close()
        tracker.close()
        cv2.destroyAllWindows()
    if times:
        average = sum(times) / len(times)
        print(f"Tempo médio por imagem: {average:.0f} ms. {'Bom para 15 imagens por segundo.' if average < 60 else 'Reduza camera_fps em config/gestures.json.'}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
