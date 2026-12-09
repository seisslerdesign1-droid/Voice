"""Prueft, ob PyTorch die AMD-Grafikkarte sieht und damit rechnen/trainieren kann."""
import json

out = {"ok": False, "cuda": False, "devices": []}
try:
    import torch

    out["torch"] = torch.__version__
    out["cuda"] = bool(torch.cuda.is_available())
    if out["cuda"]:
        for i in range(torch.cuda.device_count()):
            p = torch.cuda.get_device_properties(i)
            out["devices"].append({"index": i, "name": p.name, "mem_gb": round(p.total_memory / 1e9, 1)})
        best = max(out["devices"], key=lambda d: d["mem_gb"])
        out["best"] = best["index"]
        dev = f"cuda:{best['index']}"
        x = torch.randn(4, 1, 4096, device=dev)
        conv = torch.nn.Conv1d(1, 8, 3).to(dev)
        conv(x).sum().backward()
        torch.cuda.synchronize()
        out["ok"] = True
except Exception as e:  # noqa: BLE001
    out["error"] = repr(e)
print("RESULT:" + json.dumps(out))
