"""Measure the wake word in your own room: python -m Isabella.Voice"""

import argparse
import sys
import threading

from .audio import AudioDeviceError, AudioRecorder
from .models import load_voice_config
from .stt import FasterWhisperSTT, STTError
from .wakeword import WakeWordDetector


def main() -> int:
    parser = argparse.ArgumentParser(description="Teste da palavra de ativação")
    parser.add_argument("--vezes", type=int, default=20)
    total = max(1, parser.parse_args().vezes)
    config = load_voice_config()
    try:
        recorder = AudioRecorder(config)
        print(f"Microfone: {recorder.device_info()['name']}")
        stt = FasterWhisperSTT(config)
        print("Carregando o reconhecimento de fala. Na primeira vez, ele é baixado...")
        stt.load()
    except (AudioDeviceError, STTError) as error:
        print(f"FALHOU: {error}")
        return 1
    detector = WakeWordDetector(config["wake_word_aliases"])
    missed: list[str] = []
    print(f'\nDiga "Isabella" {total} vezes, com uma pausa entre elas. Ctrl+C interrompe.\n')
    try:
        for attempt in range(1, total + 1):
            print(f"{attempt}/{total} fale agora... ", end="", flush=True)
            heard = stt.transcribe(recorder.capture_utterance(threading.Event())).text
            if detector.detect(heard).wake_word_detected:
                print("reconheceu")
            else:
                missed.append(heard or "(nada)")
                print(f"não reconheceu; ouvi: {heard or 'nada'}")
    except KeyboardInterrupt:
        print("\nInterrompido.")
        return 1
    hits = total - len(missed)
    print(f"\nResultado: {hits} de {total}. Limite de som usado: {recorder.current_threshold:.3f}")
    if missed:
        print("O que ela ouviu nas falhas:", "; ".join(sorted(set(missed))))
        print('Se um nome parecido se repetir, inclua-o em "wake_word_aliases", em config/voice.json.')
    return 0 if hits >= total * 0.9 else 1


if __name__ == "__main__":
    sys.exit(main())
