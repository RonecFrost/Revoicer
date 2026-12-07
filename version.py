"""Single source of truth for the Revoicer Windows release version."""
__version__ = "0.6.2"

def windows_version_resource():
    from pathlib import Path
    numbers=tuple(int(n) for n in __version__.split("."))+(0,)
    filename=f"Revoicer-v{__version__}.exe"
    return f"""VSVersionInfo(
  ffi=FixedFileInfo(filevers={numbers}, prodvers={numbers}, mask=0x3f,
    flags=0x0, OS=0x40004, fileType=0x1, subtype=0x0, date=(0, 0)),
  kids=[
    StringFileInfo([StringTable('040904B0', [
      StringStruct('FileDescription', 'Revoicer NPC Voice Library'),
      StringStruct('FileVersion', '{__version__}'),
      StringStruct('InternalName', 'Revoicer'),
      StringStruct('OriginalFilename', '{filename}'),
      StringStruct('ProductName', 'Revoicer'),
      StringStruct('ProductVersion', '{__version__}')
    ])]),
    VarFileInfo([VarStruct('Translation', [1033, 1200])])
  ]
)"""

if __name__ == "__main__":
    from pathlib import Path
    Path("windows-version.txt").write_text(windows_version_resource(),encoding="utf-8")
