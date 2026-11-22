#!/usr/bin/env python3
"""SWIG Jukebox (dalla 1.14): la «voce da speaker» degli annunci.

Voci neurali gratuite che girano sul Mac senza internet: Paola (Piper) e Nicola e Sara (Kokoro), con il motore
sherpa-onnx. Il jukebox lancia questo file in un processo a parte, così un problema del motore non ferma il jukebox.

    python3 voce_neurale.py --motore DIR --controlla
    python3 voce_neurale.py --motore DIR --modello DIR --tipo vits|kokoro [--sid N] [--velocita 1.0] -f testo.txt -o voce.wav
"""
import argparse
import array
import glob
import os
import sys
import wave


def main():
    a = argparse.ArgumentParser(description="Voce da speaker dello SWIG Jukebox")
    a.add_argument("--motore", required=True, help="cartella con sherpa_onnx")
    a.add_argument("--controlla", action="store_true", help="controlla solo che il motore si carichi")
    a.add_argument("--modello", help="cartella della voce")
    a.add_argument("--tipo", choices=["vits", "kokoro"])
    a.add_argument("--sid", type=int, default=0)
    a.add_argument("--velocita", type=float, default=1.0)
    a.add_argument("--thread", type=int, default=2)
    a.add_argument("-f", dest="testo")
    a.add_argument("-o", dest="uscita")
    x = a.parse_args()

    sys.path.insert(0, os.path.abspath(x.motore))
    import sherpa_onnx as so

    if x.controlla:
        print(getattr(so, "__version__", "?"))
        return 0
    if not (x.modello and x.tipo and x.testo and x.uscita):
        a.error("servono --modello, --tipo, -f e -o")

    m = os.path.abspath(x.modello)
    tokens = os.path.join(m, "tokens.txt")
    espeak = os.path.join(m, "espeak-ng-data")
    if x.tipo == "vits":
        onnx = sorted(glob.glob(os.path.join(m, "*.onnx")))
        if not onnx:
            raise SystemExit("modello della voce non trovato in " + m)
        cfg = so.OfflineTtsModelConfig(vits=so.OfflineTtsVitsModelConfig(model=onnx[0], tokens=tokens, data_dir=espeak),
                                       num_threads=x.thread)
    else:
        onnx = sorted(glob.glob(os.path.join(m, "model*.onnx")))
        if not onnx:
            raise SystemExit("modello della voce non trovato in " + m)
        cfg = so.OfflineTtsModelConfig(kokoro=so.OfflineTtsKokoroModelConfig(model=onnx[0], voices=os.path.join(m, "voices.bin"),
                                                                            tokens=tokens, data_dir=espeak, lang="it"),
                                       num_threads=x.thread)
    tts = so.OfflineTts(so.OfflineTtsConfig(model=cfg, max_num_sentences=1))
    with open(x.testo, encoding="utf-8") as f:
        testo = f.read().strip()
    if not testo:
        raise SystemExit("testo vuoto")
    audio = tts.generate(testo, sid=x.sid, speed=x.velocita)
    campioni = array.array("h", [max(-32767, min(32767, int(v * 32767.0))) for v in audio.samples])
    if not len(campioni) or not audio.sample_rate:
        raise SystemExit("la voce non ha prodotto audio")
    tmp = x.uscita + ".parte"
    with wave.open(tmp, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(audio.sample_rate))
        w.writeframes(campioni.tobytes())
    os.replace(tmp, x.uscita)
    return 0


if __name__ == "__main__":
    sys.exit(main())
