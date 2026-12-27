import io
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

from olefile import OleFileIO  # pyright: ignore[reportMissingTypeStubs]

from src.worker.extraction.parser import office
from src.worker.extraction.runner import MAX_INPUT, extract_from_stdin, limit_resources
from src.worker.extraction.schema import Extraction
from src.worker.extraction.web import SnapshotMetadata

PROFILE = """<?xml version="1.0" encoding="UTF-8"?>
<oor:items xmlns:oor="http://openoffice.org/2001/registry">
  <item oor:path="/org.openoffice.Office.Common/Security/Scripting">
    <prop oor:name="DisableMacrosExecution" oor:op="fuse"><value>true</value></prop>
    <prop oor:name="MacroSecurityLevel" oor:op="fuse"><value>3</value></prop>
  </item>
  <item oor:path="/org.openoffice.Office.Writer/Content/Update">
    <prop oor:name="Link" oor:op="fuse"><value>2</value></prop>
    <prop oor:name="Field" oor:op="fuse"><value>false</value></prop>
  </item>
</oor:items>
"""


def extract_legacy(raw: bytes, _metadata: SnapshotMetadata) -> Extraction:
    with OleFileIO(io.BytesIO(raw)) as document:  # pyright: ignore[reportUnknownVariableType, reportUnknownArgumentType]
        if document.exists("EncryptionInfo") or document.exists("EncryptedPackage"):  # pyright: ignore[reportUnknownMemberType]
            raise ValueError("encrypted document")
        word = bool(document.exists("WordDocument"))  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
        slides = bool(document.exists("PowerPoint Document"))  # pyright: ignore[reportUnknownMemberType, reportUnknownArgumentType]
    if word == slides:
        raise ValueError("unsupported compound document")
    suffix, target, mime, load_filter, save_filter = (
        ("doc", "docx", "application/msword", "MS Word 97", "Office Open XML Text")
        if word
        else (
            "ppt",
            "pptx",
            "application/vnd.ms-powerpoint",
            "MS PowerPoint 97",
            "Impress MS PowerPoint 2007 XML",
        )
    )
    with TemporaryDirectory() as directory:
        root = Path(directory)
        profile = root / "profile"
        (profile / "user").mkdir(parents=True)
        (profile / "user" / "registrymodifications.xcu").write_text(PROFILE, encoding="utf-8")
        original = root / f"input.{suffix}"
        original.write_bytes(raw)
        subprocess.run(
            [
                "soffice",
                f"-env:UserInstallation={profile.as_uri()}",
                "--headless",
                "--nologo",
                "--nodefault",
                "--nofirststartwizard",
                "--norestore",
                f"--infilter={load_filter}",
                "--convert-to",
                f"{target}:{save_filter}",
                "--outdir",
                str(root),
                str(original),
            ],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True,
            timeout=45,
        )
        with (root / f"input.{target}").open("rb") as converted:
            payload = converted.read(MAX_INPUT + 1)
        if len(payload) > MAX_INPUT:
            raise ValueError("converted document is too large")
        evidence = office(payload)
    return evidence.model_copy(update={"extractor": "libreoffice-ooxml.v1", "mime_type": mime})


def main() -> int:
    limit_resources(memory_mib=1536, seconds=60)
    if sys.argv[1] == "check-legacy":
        return subprocess.run(
            ["soffice", "--version"],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=5,
        ).returncode
    return extract_from_stdin(extract_legacy)


if __name__ == "__main__":
    sys.exit(main())
