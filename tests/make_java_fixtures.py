"""Make deterministic OSGi JAR fixtures for native Syft integration tests."""

import sys
from pathlib import Path
from zipfile import ZIP_STORED, ZipFile, ZipInfo


for path, name, version in zip(
    sys.argv[1:],
    ["org.example.bundle", "org.example.other"],
    ["1.2.3.v20261104-1430", "3.4.5"],
    strict=True,
):
    output = Path(path)
    output.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(output, "w", compression=ZIP_STORED) as archive:
        archive.writestr(
            ZipInfo("META-INF/MANIFEST.MF", (1980, 1, 1, 0, 0, 0)),
            "Manifest-Version: 1.0\r\n"
            f"Bundle-SymbolicName: {name};singleton:=true\r\n"
            f"Bundle-Version: {version}\r\n\r\n",
        )
