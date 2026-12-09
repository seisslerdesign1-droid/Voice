"""Medianer Grundton (Hz) einer Sprachaufnahme, per FCPE. Ausgabe: MEDIAN:<hz>"""
import sys

import librosa
import numpy as np
import torch
from torchfcpe import spawn_bundled_infer_model

device = "cuda" if torch.cuda.is_available() else "cpu"
wav, sr = librosa.load(sys.argv[1], sr=16000, mono=True)
model = spawn_bundled_infer_model(device=device)
f0 = model.infer(torch.from_numpy(wav).float()[None, :, None].to(device), sr=sr,
                 f0_min=50, f0_max=1100).squeeze().cpu().numpy()
voiced = f0[f0 > 0]
if voiced.size == 0:
    print("MEDIAN:0")
else:
    print(f"MEDIAN:{float(np.median(voiced)):.1f}")
