"""Build a standalone Python archive for the asynchronous CLI."""

import argparse
import shutil
import tempfile
import zipapp
from pathlib import Path


def main(argv=None):
    parser = argparse.ArgumentParser(description="Package the asynchronous CLI as a Python zipapp.")
    parser.add_argument("output", nargs="?", type=Path, default=Path("stv.pyz"),
                        help="output archive path (default: stv.pyz)")
    args = parser.parse_args(argv)
    root = Path(__file__).resolve().parent

    try:
        package = root / "stv"
        if not (package / "__init__.py").is_file():
            raise FileNotFoundError("project package not found: %s" % package)
        with tempfile.TemporaryDirectory() as directory:
            source = Path(directory) / "source"
            source.mkdir()
            shutil.copy2(root / "verify_async.py", source / "verify_async.py")
            for path in package.rglob("*.py"):
                destination = source / path.relative_to(root)
                destination.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, destination)
            archive = Path(directory) / "stv.pyz"
            zipapp.create_archive(source, target=archive, main="verify_async:main", compressed=True)
            with archive.open("rb") as src, args.output.open("xb") as dst:
                shutil.copyfileobj(src, dst)
    except (OSError, zipapp.ZipAppError) as exc:
        parser.error("could not build zipapp: %s" % exc)

    print("Created %s" % args.output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
