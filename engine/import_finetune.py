#!/usr/bin/env python3
"""Import a Colab VieNeu-TTS v3 Turbo fine-tune .zip package into Moodle's local speech engine.

Usage:
    python3 engine/import_finetune.py ~/Downloads/teacher_20261120_104905_728186.zip \
        --name GiangVien --description "Giọng giảng viên (Fine-tuned)"
"""
import argparse
import subprocess
import sys
from pathlib import Path

CONTAINER_SCRIPT = r'''
import json, os, pathlib, struct, sys, zipfile
import numpy as np

zip_path = pathlib.Path(sys.argv[1])
voice_override = sys.argv[2]
desc_override = sys.argv[3]
use_ref_codes = sys.argv[4] == "1"

snaps = sorted(pathlib.Path("/models/hub/models--pnnbao-ump--VieNeu-TTS-v3-Turbo/snapshots").glob("*"))
if not snaps:
    raise RuntimeError("Base model snapshot not found in /models/hub.")
snap = snaps[0]

with zipfile.ZipFile(zip_path) as z:
    names = z.namelist()
    roots = {n.split("/")[0] for n in names if "/" in n}
    prefix = ( sorted(roots)[0] + "/" ) if len(roots) == 1 else ""
    run_name = prefix.rstrip("/") or zip_path.stem

    ft_dir = pathlib.Path("/models/finetuned") / run_name
    onnx_dir = ft_dir / "onnx_update"
    onnx_dir.mkdir(parents=True, exist_ok=True)

    adapter_cfg = json.loads(z.read(prefix + "adapter/adapter_config.json"))
    a_raw = z.read(prefix + "adapter/adapter_model.safetensors")
    voices_raw = z.read(prefix + "merged/voices_v3_turbo.json") if (prefix + "merged/voices_v3_turbo.json") in names else b'{"presets":{}}'
    voices_json = json.loads(voices_raw)
    ref_bytes = z.read(prefix + "reference.wav") if (prefix + "reference.wav") in names else None
    extra_bytes = z.read(prefix + "adapter/extra_trainable.safetensors") if (prefix + "adapter/extra_trainable.safetensors") in names else None

for fn in ("config.json", "speaker_encoder.onnx", "denoiser.onnx"):
    dst = ft_dir / fn
    dst.unlink(missing_ok=True)
    os.link((snap / fn).resolve(), dst)

for fn in ("config.json", "tokenizer.json", "vieneu_acoustic_cached.onnx", "vieneu_decode_step.onnx", "vieneu_prefill.onnx"):
    dst = onnx_dir / fn
    dst.unlink(missing_ok=True)
    os.link((snap / "onnx_update" / fn).resolve(), dst)

def parse_safetensors(raw):
    hlen = struct.unpack("<Q", raw[:8])[0]
    header = json.loads(raw[8:8+hlen])
    base = 8 + hlen
    out = {}
    for k, info in header.items():
        if k == "__metadata__":
            continue
        s, e = info["data_offsets"]
        if info["dtype"] == "F32":
            arr = np.frombuffer(raw[base+s:base+e], dtype=np.float32).reshape(info["shape"])
        elif info["dtype"] == "BF16":
            u16 = np.frombuffer(raw[base+s:base+e], dtype=np.uint16)
            arr = (u16.astype(np.uint32) << 16).view(np.float32).reshape(info["shape"])
        else:
            raise ValueError(f"Unsupported dtype: {info['dtype']}")
        out[k] = arr
    return out

# Optional unfrozen xvec_proj update in vieneu_v3_heads.npz
heads_dst = onnx_dir / "vieneu_v3_heads.npz"
heads_dst.unlink(missing_ok=True)
if extra_bytes:
    extra = parse_safetensors(extra_bytes)
    base_heads = dict(np.load((snap / "onnx_update/vieneu_v3_heads.npz").resolve()))
    mapping = {
        "xvec_proj.0.weight": "xvec_w",
        "xvec_proj.0.bias": "xvec_b",
        "xvec_proj.1.weight": "xvec_ln_w",
        "xvec_proj.1.bias": "xvec_ln_b",
    }
    for src_k, dst_k in mapping.items():
        if src_k in extra:
            base_heads[dst_k] = extra[src_k].astype(np.float32)
    np.savez(heads_dst, **base_heads)
    print("Updated vieneu_v3_heads.npz with unfrozen xvec_proj weights")
else:
    os.link((snap / "onnx_update/vieneu_v3_heads.npz").resolve(), heads_dst)

adapter = parse_safetensors(a_raw)
scale = float(adapter_cfg["lora_alpha"]) / float(adapter_cfg["r"])
data = bytearray((snap / "onnx_update/vieneu_backbone_shared.data").resolve().read_bytes())
offset = 82944
projs = [
    ("self_attn.q_proj", (768, 768)),
    ("self_attn.k_proj", (256, 768)),
    ("self_attn.v_proj", (256, 768)),
    ("self_attn.o_proj", (768, 768)),
    ("mlp.gate_proj", (3072, 768)),
    ("mlp.up_proj", (3072, 768)),
    ("mlp.down_proj", (768, 3072)),
]
for layer in range(12):
    for proj_name, (out_f, in_f) in projs:
        nbytes = out_f * in_f * 4
        w_onnx = np.frombuffer(data[offset:offset+nbytes], dtype=np.float32).reshape(in_f, out_f).copy()
        prefix_k = f"base_model.model.semantic_backbone.layers.{layer}.{proj_name}"
        lA = adapter[f"{prefix_k}.lora_A.weight"]
        lB = adapter[f"{prefix_k}.lora_B.weight"]
        w_new = (w_onnx + (lA.T @ lB.T) * scale).astype(np.float32)
        data[offset:offset+nbytes] = w_new.tobytes()
        offset += nbytes

assert offset == len(data)
(onnx_dir / "vieneu_backbone_shared.data").write_bytes(data)

from vieneu import Vieneu
tts = Vieneu(mode="v3turbo", backend="onnx", backbone_repo=str(ft_dir), onnx_dir=str(onnx_dir))

presets = voices_json.get("presets", {})
vname = voice_override or voices_json.get("default_voice") or next(iter(presets), "GiangVien")
vinfo = presets.get(vname) or next(iter(presets.values()), {})

if ref_bytes and (use_ref_codes or not vinfo.get("speaker_emb")):
    ref_tmp = ft_dir / "reference.wav"
    ref_tmp.write_bytes(ref_bytes)
    spk, codes = tts.encode_reference(str(ref_tmp), denoise=True)
    vinfo["speaker_emb"] = [round(float(x), 6) for x in spk.reshape(-1)]
    if use_ref_codes:
        vinfo["codes"] = [[int(x) for x in row] for row in codes]

if desc_override or not vinfo.get("description"):
    vinfo["description"] = desc_override or "Giọng giảng viên (Fine-tuned)"
vinfo["featured"] = 1

out_voices = {"presets": {vname: vinfo}, "default_voice": vname}
(ft_dir / "voices_v3_turbo.json").write_text(json.dumps(out_voices, ensure_ascii=False), encoding="utf-8")
print(f"Successfully imported fine-tuned voice '{vname}' into {ft_dir}")
'''


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('zip_file', help='Path to Colab fine-tune .zip output')
    ap.add_argument('--name', default='', help='Override voice ID in Moodle (default: from zip, e.g. GiangVien)')
    ap.add_argument('--description', default='Giọng giảng viên (Fine-tuned)', help='Label description shown in Moodle')
    ap.add_argument('--with-ref-codes', action='store_true', default=True,
                    help='Also include reference.wav codec frames for stronger voice timbre anchoring (default: True)')
    ap.add_argument('--no-ref-codes', dest='with_ref_codes', action='store_false',
                    help='Use speaker embedding + LoRA weights only without reference codes')
    ap.add_argument('--container', default='microlearning-demo-speech-1', help='Docker speech container name')
    args = ap.parse_args()

    zpath = Path(args.zip_file).expanduser().resolve()
    if not zpath.is_file():
        sys.exit(f'File not found: {zpath}')

    print(f'1. Copying {zpath.name} to container {args.container}...')
    subprocess.run(['docker', 'cp', str(zpath), f'{args.container}:/tmp/import_ft.zip'], check=True)
    try:
        print('2. Converting LoRA weights to CPU ONNX and registering voice...')
        subprocess.run([
            'docker', 'exec', args.container, 'python', '-c', CONTAINER_SCRIPT,
            '/tmp/import_ft.zip', args.name, args.description, '1' if args.with_ref_codes else '0'
        ], check=True)
    finally:
        subprocess.run(['docker', 'exec', args.container, 'rm', '-f', '/tmp/import_ft.zip'], check=False)

    print(f'3. Restarting {args.container}...')
    subprocess.run(['docker', 'restart', args.container], check=True)
    print('Done! Open Moodle narration page to use the fine-tuned voice.')


if __name__ == '__main__':
    main()
