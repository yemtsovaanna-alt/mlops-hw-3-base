"""Build a submission ZIP from project sources, fixtures and reports."""
import argparse
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = ("*.py", "*.html", "Modelfile", "*.md", "*.yaml", "*.sql", "Makefile", "Dockerfile.domain", ".dockerignore", ".gitignore", ".env.example", "requirements*.txt",
            ".github/workflows/*.yaml", "configs/*.yaml", "data/*.json*", "tests/*.py", "tools/*.py",
            "reports/*.csv", "reports/*.json", "reports/*.jsonl", "reports/*.md")


def package(output):
    paths = sorted({path for pattern in PATTERNS for path in ROOT.glob(pattern) if path.is_file()})
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "w", ZIP_DEFLATED) as archive:
        for path in paths:
            archive.write(path, path.relative_to(ROOT))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path, nargs="?", default=ROOT / "dist/nimbusdesk.zip")
    output = parser.parse_args().output
    package(output)
    print(output)
