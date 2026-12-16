"""Text recognition on a picture file, for checking a build (1.0.1.22, docs/remnant-ocr.md).

    <APP_NAME>.exe --ocr-check <picture> --out <file>

Reads the picture FILE given (never the screen), runs it through `screen.ocr` exactly as the
Runeshape check does with its captured picture (the left part only), finds the panel with
the shipped reward data, and writes one JSON object to <file> (the windowed exe has no
console; without --out it is printed): the version, whether it runs frozen, whether the
English recogniser is installed, the lines read with their boxes, and the panel's rows.
tests/test_ocr_frozen.py runs it on the built exe. Exit code 0 when a panel was found,
1 when none, 2 when the text recognition can't run, 3 a wrong call. Never the network,
never the game.
"""
import json
import sys
import time

from . import APP_VERSION
from .config.paths import FROZEN

EXIT = {"panel": 0, "no panel": 1, "unavailable": 2, "usage": 3}


def check(path: str) -> dict:
    from PySide6.QtGui import QImage
    from .pricing.exchange_ids import ExchangeIds
    from .runeshape.panel import find_panel
    from .runeshape.rewards import Catalogue, Settings
    from .screen import ocr
    report = {"version": APP_VERSION, "frozen": FROZEN, "english": ocr.english_available()}
    image = QImage(path)
    if image.isNull():
        raise ValueError(f"not a picture: {path}")
    settings = Settings.load()
    width = int(image.width() * settings.capture["width"])
    height = int(image.height() * settings.capture["height"])
    part = image.copy(0, 0, width, height).convertToFormat(QImage.Format.Format_ARGB32)
    data = bytes(part.constBits())[: width * height * 4]
    started = time.perf_counter()
    try:
        lines = ocr.recognize(data, width, height)
    except ocr.OcrUnavailable as exc:
        report.update(result="unavailable", detail=str(exc))
        return report
    report["ocr_ms"] = round((time.perf_counter() - started) * 1000, 1)
    report["lines"] = [{"text": l.text, "box": [round(l.x), round(l.y), round(l.w), round(l.h)]}
                       for l in lines]
    panel = find_panel(lines, Catalogue.build(ExchangeIds.from_file().by_name, settings))
    if panel is None:
        report["result"] = "no panel"
    else:
        report["result"] = "panel"
        report["rows"] = [{"text": r.line.text,
                           "reward": r.reading.name if r.reading else None,
                           "quantity": r.reading.quantity if r.reading else None,
                           "level": r.reading.level if r.reading else None}
                          for r in panel.rows]
    return report


def main(args: list[str]) -> int:
    out = None
    if "--out" in args:
        i = args.index("--out")
        out = args[i + 1] if i + 1 < len(args) else None
        args = args[:i] + args[i + 2:]
    try:
        if not args:
            raise ValueError("no picture given")
        report = check(args[0])
        code = EXIT[report["result"]]
    except ValueError as exc:
        report, code = {"result": "usage", "detail": str(exc)}, 3
    text = json.dumps(report, ensure_ascii=False)
    if out:
        with open(out, "w", encoding="utf-8") as f:
            f.write(text)
    elif sys.stdout is not None:
        print(text)
    return code


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
