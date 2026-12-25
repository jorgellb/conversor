"""Muertes por falta de memoria del contenedor (D-425)."""
from __future__ import annotations

from contextlib import suppress
from pathlib import Path

# Lo que cuenta el núcleo: con cgroup v2, que es lo de hoy, y con v1.
EVENTS = (Path("/sys/fs/cgroup/memory.events"), Path("/sys/fs/cgroup/memory/memory.oom_control"))


def oom_kills() -> int:
    """Procesos de este contenedor que ha matado el núcleo por pasarse de su memoria; 0 si no se puede saber."""
    for path in EVENTS:
        with suppress(OSError, ValueError):
            for line in path.read_text(encoding="ascii").splitlines():
                key, _, value = line.partition(" ")
                if key == "oom_kill":
                    return int(value)
    return 0
