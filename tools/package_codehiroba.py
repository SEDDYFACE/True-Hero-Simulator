#!/usr/bin/env python3
"""Package a Godot 4.6 Web export for Code Hiroba.

Input: Godot Web export directory containing game.js, game.wasm, game.pck,
       game.audio.worklet.js and game.audio.position.worklet.js.
Output: game-codehiroba.html plus gzip/base64 JSON chunks for WASM and PCK.
"""
from __future__ import annotations
import argparse
import base64
import gzip
import hashlib
import json
import re
import shutil
from pathlib import Path

FORMAT = "codehiroba-godot-binary-chunk-v1"
CHUNK_CHARS = 4_500_000  # Keep each JSON close to the established Code Hiroba upload size.


def read_required(path: Path) -> bytes:
    if not path.is_file():
        raise FileNotFoundError(f"Required export file not found: {path}")
    return path.read_bytes()


def make_chunks(data: bytes, filename: str, mime_type: str, out_dir: Path) -> list[str]:
    compressed = gzip.compress(data, compresslevel=9, mtime=0)
    encoded = base64.b64encode(compressed).decode("ascii")
    parts = [encoded[i:i + CHUNK_CHARS] for i in range(0, len(encoded), CHUNK_CHARS)]
    digest = hashlib.sha256(data).hexdigest()
    stem = "game-wasm" if filename.endswith(".wasm") else "game-pck"
    names: list[str] = []
    count = len(parts)
    for index, part in enumerate(parts, start=1):
        name = f"{stem}-{index:02d}-of-{count:02d}.json"
        doc = {
            "format": FORMAT,
            "filename": filename,
            "mime_type": mime_type,
            "encoding": "base64",
            "compression": "gzip",
            "original_size": len(data),
            "compressed_size": len(compressed),
            "sha256": digest,
            "chunk_index": index,
            "chunk_count": count,
            "data": part,
        }
        (out_dir / name).write_text(json.dumps(doc, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        names.append(name)
    return names


def replace_single_script(html: str, marker: str, content: str) -> str:
    token = f"/*{marker}*/"
    if html.count(token) != 1:
        raise RuntimeError(f"Expected exactly one template marker: {token}")
    # Prevent a raw closing script sequence inside JS from closing the HTML script element.
    content = content.replace("</script>", "<\\/script>")
    return html.replace(token, content)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--web-dir", required=True, type=Path)
    ap.add_argument("--template", required=True, type=Path)
    ap.add_argument("--out-dir", required=True, type=Path)
    args = ap.parse_args()

    web = args.web_dir
    out = args.out_dir
    if out.exists():
        shutil.rmtree(out)
    out.mkdir(parents=True)

    game_js = read_required(web / "game.js").decode("utf-8")
    wasm = read_required(web / "game.wasm")
    pck = read_required(web / "game.pck")
    worklet = read_required(web / "game.audio.worklet.js").decode("utf-8")
    position_worklet = read_required(web / "game.audio.position.worklet.js").decode("utf-8")

    wasm_names = make_chunks(wasm, "game.wasm", "application/wasm", out)
    pck_names = make_chunks(pck, "game.pck", "application/octet-stream", out)

    html = args.template.read_text(encoding="utf-8")
    audio_js = (
        "window.__CODEHIROBA_GODOT_AUDIO_WORKLET_URL__ = URL.createObjectURL(new Blob(["
        + json.dumps(worklet, ensure_ascii=False)
        + "], { type: 'text/javascript' }));\n"
        + "window.__CODEHIROBA_GODOT_AUDIO_POSITION_WORKLET_URL__ = URL.createObjectURL(new Blob(["
        + json.dumps(position_worklet, ensure_ascii=False)
        + "], { type: 'text/javascript' }));"
    )
    html = replace_single_script(html, "__CODEHIROBA_AUDIO_WORKLETS__", audio_js)
    html = replace_single_script(html, "__CODEHIROBA_GODOT_ENGINE__", game_js)

    def js_array(var_name: str, names: list[str]) -> str:
        return f"const {var_name} = {json.dumps(names, ensure_ascii=False, indent=4)};"

    html = replace_single_script(html, "__CODEHIROBA_WASM_PARTS__", js_array("CODEHIROBA_WASM_PARTS", wasm_names))
    html = replace_single_script(html, "__CODEHIROBA_PCK_PARTS__", js_array("CODEHIROBA_PCK_PARTS", pck_names))
    (out / "game-codehiroba.html").write_text(html, encoding="utf-8")

    # Verify every JSON chunk is valid and under the historical 4.5M-character payload limit.
    for f in out.glob("*.json"):
        doc = json.loads(f.read_text(encoding="utf-8"))
        if doc.get("format") != FORMAT or len(doc.get("data", "")) > CHUNK_CHARS:
            raise RuntimeError(f"Chunk validation failed: {f.name}")
    print(f"Packaged {len(wasm_names)} WASM chunks and {len(pck_names)} PCK chunks into {out}")
    print(f"WASM: {len(wasm):,} bytes; PCK: {len(pck):,} bytes")


if __name__ == "__main__":
    main()
