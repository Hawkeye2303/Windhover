"""For tests: this system with some parts missing or replaced (src/windhover/system)."""
from windhover import system


def use(test, *missing: str, **fakes) -> None:
    """Until `test` ends: this system's parts, but none of `missing`, and `fakes` in place of
    theirs. Call it before the code under test asks for a part."""
    system.use(None)
    here = {name: part._load() for name, part in system.PARTS.items() if not part.missing}
    system.use({name: part for name, part in here.items() if name not in missing} | fakes)
    test.addCleanup(system.use, None)
