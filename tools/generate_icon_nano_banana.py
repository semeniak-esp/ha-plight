"""Generate the P-Light icon artwork with Nano Banana (Google Gemini image model).

Needs a Gemini API key from Google AI Studio in the GEMINI_API_KEY environment
variable. No extra packages (standard library only).

    read -rs GEMINI_API_KEY && export GEMINI_API_KEY
    python3 tools/generate_icon_nano_banana.py            # 3 candidates
    python3 tools/generate_icon_nano_banana.py --count 1 --model gemini-2.5-flash-image

Writes tools/icon_candidates/candidate_N.png on a plain white background.
Turn the chosen one into the integration's brand icons with:

    python tools/finish_icon.py tools/icon_candidates/candidate_N.png custom_components/plight/brand

Images from Gemini carry Google's SynthID watermark (invisible).
"""

from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import sys
import urllib.error
import urllib.request

PROMPT = """\
A flat vector app icon of a small home aquarium lit by an LED lamp, for a smart-home app.

Subject: a rounded rectangular glass fish tank seen straight from the front, filling most
of the square. Across the top sits a slim dark slate-grey LED lamp bar on two short legs,
slightly wider than the tank. On the underside of the bar are exactly four round LEDs,
evenly spaced, glowing red, green, blue and white from left to right, each with a soft halo.
Soft cone-shaped beams of warm light fall from the lamp into the water.

Inside the tank: clear water in a gradient from light cyan at the top to deep ocean blue at
the bottom, a band of pale golden sand, three or four tall green aquatic plant leaves on the
left and a smaller plant on the right, one friendly orange goldfish swimming in the middle
facing right, and a few small air bubbles.

Style: modern flat illustration like a Material Design product icon. Bold simple shapes,
smooth gradients, a medium steel-blue outline around the tank, no fine detail, so it is
still clear at 64 pixels. Centered, symmetrical, front view, the tank and lamp filling the
frame with only a thin margin.

Background: plain solid pure white (#FFFFFF) everywhere outside the tank and lamp, with no
shadow, no floor, no gradient and no border, so it can be cut out cleanly.

No text, no letters, no logos, no watermark text, no frame around the image.
"""

API = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"


def generate(model: str, key: str) -> bytes:
    body = {
        "contents": [{"parts": [{"text": PROMPT}]}],
        "generationConfig": {
            "responseModalities": ["IMAGE"],
            "imageConfig": {"aspectRatio": "1:1"},
        },
    }
    req = urllib.request.Request(
        API.format(model=model),
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "x-goog-api-key": key},
    )
    try:
        with urllib.request.urlopen(req, timeout=180) as resp:
            data = json.load(resp)
    except urllib.error.HTTPError as err:
        sys.exit(f"Gemini API error {err.code}: {err.read().decode(errors='replace')[:800]}")
    for cand in data.get("candidates", []):
        for part in cand.get("content", {}).get("parts", []):
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                return base64.b64decode(inline["data"])
    sys.exit(f"No image in the response: {json.dumps(data)[:800]}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--model", default="gemini-3-pro-image",
                    help="gemini-3-pro-image (Nano Banana Pro, default), "
                         "gemini-3.1-flash-image (Nano Banana 2) or gemini-2.5-flash-image")
    ap.add_argument("--count", type=int, default=3, help="how many candidates to generate")
    ap.add_argument("--out", type=Path, default=Path(__file__).parent / "icon_candidates")
    args = ap.parse_args()

    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        sys.exit("Set GEMINI_API_KEY first:  read -rs GEMINI_API_KEY && export GEMINI_API_KEY")

    args.out.mkdir(parents=True, exist_ok=True)
    for i in range(1, args.count + 1):
        print(f"Generating candidate {i}/{args.count} with {args.model} ...", flush=True)
        path = args.out / f"candidate_{i}.png"
        path.write_bytes(generate(args.model, key))
        print(f"  saved {path}")


if __name__ == "__main__":
    main()
