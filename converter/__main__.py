import argparse
import os
import sys

from dotenv import load_dotenv

from .core import DEFAULT_INPUT, DEFAULT_OUTPUT, convert_batch, remove_outputs


def main():
    load_dotenv()
    parser = argparse.ArgumentParser(prog="python -m converter",
                                     description="Convert documents, images, audio, video and code to Markdown.")
    parser.add_argument("paths", nargs="*", default=[DEFAULT_INPUT], help="files or folders (default: data/)")
    parser.add_argument("--out", default=DEFAULT_OUTPUT, help="output folder (default: data/markdown)")
    parser.add_argument("--provider", choices=["api", "local"], default=os.getenv("TRANSCRIBE_PROVIDER", "api"),
                        help="audio/video transcription: api = Groq (falls back to local), local = faster-whisper")
    parser.add_argument("--workers", type=int, default=4, help="parallel workers for documents (default: 4)")
    parser.add_argument("--force", action="store_true", help="reconvert files even if unchanged")
    parser.add_argument("--reset", action="store_true", help="delete the Markdown of the given files/folders (no conversion)")
    parser.add_argument("--reset-all", action="store_true", help="delete all converted Markdown (no conversion)")
    args = parser.parse_args()

    if args.reset or args.reset_all:
        if args.reset and not args.reset_all and args.paths == [DEFAULT_INPUT]:
            parser.error("--reset needs the files/folders to reset (or use --reset-all)")
        removed = remove_outputs(None if args.reset_all else args.paths, args.out)
        print(f"Removed {len(removed)} Markdown file(s).")
        return

    _, _, failed = convert_batch(args.paths, args.out, args.provider, args.workers, args.force)
    sys.exit(1 if failed else 0)


if __name__ == "__main__":
    main()
