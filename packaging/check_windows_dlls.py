#!/usr/bin/env python3
"""
check_windows_dlls.py -- verify the staged files of the Windows installer.

Usage: check_windows_dlls.py <staging folder> [system DLL name ...]

Checks for lammps-gui.exe, every DLL in <staging folder>/bin and every Qt plugin
in <staging folder>/qt6plugins that

  - each DLL it needs is either in <staging folder>/bin or in the list of
    system DLLs (names with or without the .dll suffix, in any case), and
  - each function it imports is exported by the bundled version of that DLL.

The second check catches DLLs from a different version than the one that was
used for compiling.  On Windows those cause an "Entry Point Not Found" error,
and that error names the file importing the function, not the outdated DLL.
Other bundled programs (ffmpeg.exe, gzip.exe) are standalone and not checked.

Prints all problems and exits with status 1 if there are any.  Used by
build_windows_cross_nsis.sh.  Needs only the Python standard library.
"""

import struct
import sys
from pathlib import Path

# liblammps.dll is loaded at run time and thus not in the import table of lammps-gui.exe
REQUIRED = ("lammps-gui.exe", "liblammps.dll")

DIR_EXPORT, DIR_IMPORT, DIR_DELAY_IMPORT = 0, 1, 13


class PEFile:
    """Imported and exported symbols of a 64-bit Windows executable or DLL.

    Symbols are strings, or integers if they are identified by ordinal."""

    def __init__(self, path):
        self.data = path.read_bytes()
        header = self.unpack("<I", 0x3C)[0]
        if self.data[:2] != b"MZ" or self.data[header:header + 4] != b"PE\0\0":
            raise ValueError("not a Windows executable or DLL")
        num_sections, opt_size = self.unpack("<2xH12xH", header + 4)
        optional = header + 24
        if self.unpack("<H", optional)[0] != 0x20B:
            raise ValueError("not a 64-bit Windows executable or DLL")

        # (virtual address, size in file, offset in file)
        self.sections = [self.unpack("<12xI2I", optional + opt_size + 40 * i)
                         for i in range(num_sections)]
        num_dirs = self.unpack("<I", optional + 108)[0]
        self.dirs = [self.unpack("<I", optional + 112 + 8 * i)[0] for i in range(num_dirs)]

        self.exports = self.read_exports()
        self.imports = {}
        # import descriptors: name table, 2 unused, DLL name, address table
        self.read_imports(DIR_IMPORT, 20, "<I8xI", (0, 1))
        # delay import descriptors: attributes, DLL name, 2 unused, name table
        self.read_imports(DIR_DELAY_IMPORT, 32, "<4xI8xI", (1, 0))

    def unpack(self, fmt, offset):
        return struct.unpack_from(fmt, self.data, offset)

    def offset(self, rva):
        """Convert address in memory to offset in file"""
        for start, size, pos in self.sections:
            if start <= rva < start + size:
                return rva - start + pos
        raise ValueError(f"invalid address {rva:#x}")

    def string(self, rva):
        start = self.offset(rva)
        return self.data[start:self.data.index(b"\0", start)].decode("latin-1")

    def directory(self, index):
        return self.dirs[index] if index < len(self.dirs) else 0

    def read_exports(self):
        rva = self.directory(DIR_EXPORT)
        if not rva:
            return set()
        base, num_funcs, num_names, funcs, names = self.unpack("<16x5I", self.offset(rva))
        symbols = set()
        if num_funcs:
            table = self.unpack(f"<{num_funcs}I", self.offset(funcs))
            symbols.update(base + i for i, address in enumerate(table) if address)
        if num_names:
            table = self.unpack(f"<{num_names}I", self.offset(names))
            symbols.update(self.string(name) for name in table)
        return symbols

    def read_imports(self, index, size, fmt, order):
        rva = self.directory(index)
        if not rva:
            return
        pos = self.offset(rva)
        while True:
            fields = self.unpack(fmt, pos)
            names, dll = fields[order[0]], fields[order[1]]
            if not dll:
                return
            symbols = self.imports.setdefault(self.string(dll).lower(), set())
            entry = self.offset(names)
            while value := self.unpack("<Q", entry)[0]:
                # highest bit set: import by ordinal, otherwise address of hint and name
                symbols.add(value & 0xFFFF if value >> 63 else self.string(value + 2))
                entry += 8
            pos += size


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__.strip())
    stage = Path(sys.argv[1])
    system = {name.lower().removesuffix(".dll") for name in sys.argv[2:]}

    paths = sorted(stage.glob("bin/lammps-gui.exe")) + sorted(stage.glob("bin/*.dll"))
    paths += sorted(stage.glob("qt6plugins/*/*.dll"))
    bundled = {p.name.lower(): p for p in paths if p.parent.name == "bin"}

    problems = [f"{name} is missing" for name in REQUIRED if name not in bundled]
    files = {}
    for path in paths:
        try:
            files[path] = PEFile(path)
        except (ValueError, struct.error) as err:
            problems.append(f"{path.relative_to(stage)}: cannot read file: {err}")

    checked = 0
    for path, pefile in files.items():
        name = path.relative_to(stage)
        for dll, symbols in sorted(pefile.imports.items()):
            if dll not in bundled:
                if dll.removesuffix(".dll") not in system:
                    problems.append(f"{name} needs {dll}, which is missing")
                continue
            if bundled[dll] not in files:
                continue    # unreadable, already reported
            checked += len(symbols)
            missing = sorted(map(str, symbols - files[bundled[dll]].exports))
            if missing:
                problems.append(f"{name} needs {len(missing)} function(s) missing from the "
                                f"bundled {dll}, for example {missing[0]}")

    for problem in problems:
        print(f"ERROR: {problem}", file=sys.stderr)
    print(f"Checked {len(files)} files with {checked} imports from bundled DLLs: "
          f"{len(problems)} problem(s) found")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
