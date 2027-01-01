"""GaryCAD Print Pipeline — CLI entry point.

Usage:
    python printer/scripts/printer status
    python printer/scripts/printer files
    python printer/scripts/printer slice model.stl --material ASA -o model.gcode
    python printer/scripts/printer upload model.gcode
    python printer/scripts/printer print model.gcode
"""

import argparse
import json
import sys

from . import prusalink
from .slicer import slice_file


def main():
    parser = argparse.ArgumentParser(description="GaryCAD Print Pipeline")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="Get printer status")
    sub.add_parser("files", help="List printer files")

    slice_p = sub.add_parser("slice", help="Slice STL/3MF to gcode")
    slice_p.add_argument("input", help="Input STL or 3MF file")
    slice_p.add_argument("-o", "--output", help="Output gcode path")
    slice_p.add_argument("--material", help="Material profile (ASA, PETG, PA-CF, etc.)")

    upload_p = sub.add_parser("upload", help="Upload gcode to printer")
    upload_p.add_argument("file", help="Gcode file to upload")

    print_p = sub.add_parser("print", help="Start printing a file")
    print_p.add_argument("file", help="Gcode filename on printer")

    parser.add_argument("--host", help="PrusaLink host URL")
    parser.add_argument("--api-key", help="PrusaLink API key")

    args = parser.parse_args()

    try:
        if args.command == "status":
            result = prusalink.status(host=args.host, api_key=args.api_key)
            print(json.dumps(result, indent=2))

        elif args.command == "files":
            result = prusalink.files(host=args.host, api_key=args.api_key)
            print(json.dumps(result, indent=2))

        elif args.command == "slice":
            result = slice_file(
                args.input,
                output_path=args.output,
                material=args.material,
            )
            print(json.dumps(result, indent=2))

        elif args.command == "upload":
            result = prusalink.upload(
                args.file, host=args.host, api_key=args.api_key)
            print(json.dumps(result, indent=2))

        elif args.command == "print":
            result = prusalink.start_print(
                args.file, host=args.host, api_key=args.api_key)
            print(json.dumps(result, indent=2))

    except Exception as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
