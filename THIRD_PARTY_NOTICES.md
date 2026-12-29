# Third-party notices

This program, Windhover, is licensed under the **MIT License**; the full text is in
[LICENSE](LICENSE). Copyright (c) 2026 The Windhover contributors, for this project's own code
and its logo (`src/windhover/ui/assets`: our own drawing, made by the scripts in
`tools/logo`, under the same licence; no third-party artwork).

**If you give this tool to anyone:** keep `LICENSE` and this file with it. The MIT parts
below need only their copyright and licence text kept (they are here); PySide6 / Qt (LGPL)
must stay replaceable (below).

It includes or uses the following.

## Our own regex data (`data/regex_own/`), built from RePoE-fork's export

- Files: `data/regex_own/*.json` (since v0.52.0), written by `tools/build_regex_data.py`
  (`src/windhover/regex_builder/generator.py`, our own code) from
  **RePoE-fork**'s PoE2 export (https://repoe-fork.github.io/poe2/, source
  https://github.com/repoe-fork/repoe): `mods.min.json`, `mods_by_base.min.json` and
  `base_items.min.json`. The export's version, date and checksums: `data/regex_own/source.json`.
- The regexes are ours. The mod texts, affix and base names in these files are game text
  and belong to Grinding Gear Games.
- RePoE-fork's code is MIT ("Copyright (c) 2016 brather1ng"); its LICENSE.md says the
  generated data files "are owned by Grinding Gear Games and shall not be used or published
  without being in accordance with their terms of use". So the downloaded files are never
  committed (`data_raw/`, git-ignored); none of RePoE-fork's code is used.
- RePoE-fork is contacted for this data only by the tool's `--download`, run by hand, which
  lists the addresses and asks first, and in the app by a click on Settings → Game data →
  "Update regex data", which builds the same files on the player's own PC, in the player's own
  data folder, and deletes the downloads. Research: `docs/research/own-regex-data.md`.
- The Linux Flatpak carries none of these files; the button makes them there.
- The Regex builders (our own engine, `src/windhover/regex_engine/`) read only this data.

## Cyberpunk's font and colours

The Cyberpunk theme's font, in `src/windhover/ui/assets/fonts/`, is **Chakra Petch**
(https://github.com/google/fonts), Copyright 2018 The Chakra Petch Project Authors, under the SIL
Open Font License 1.1 (`OFL-ChakraPetch.txt` beside it).

The theme's bright colours are from **cyberdream.nvim**
(https://github.com/scottmckendry/cyberdream.nvim); none of its code is used. Its licence:

  > MIT License
  >
  > Copyright (c) 2023 Scott McKendry
  >
  > Permission is hereby granted, free of charge, to any person obtaining a copy
  > of this software and associated documentation files (the "Software"), to deal
  > in the Software without restriction, including without limitation the rights
  > to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
  > copies of the Software, and to permit persons to whom the Software is
  > furnished to do so, subject to the following conditions:
  >
  > The above copyright notice and this permission notice shall be included in all
  > copies or substantial portions of the Software.
  >
  > THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
  > IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
  > FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
  > AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
  > LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
  > OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
  > SOFTWARE.

## Item fingerprints (`data/item_fingerprints.json`, `data/item_marks.json`)

- `item_fingerprints.json` is made by `tools/ritual_fingerprints.py` (our own code) from item
  pictures of **RePoE-fork**'s PoE2 export (https://repoe-fork.github.io/poe2/, source
  https://github.com/repoe-fork/repoe). It holds no picture: only where each one is lighter or
  darker than its surroundings, in steps, and a coarse map of its colours. Settings -> "Update
  item data" makes more of them on the user's PC, from the same source, and keeps no picture.
- The pictures and the item names belong to Grinding Gear Games. RePoE-fork's MIT licence
  covers its code; for its generated data its LICENSE.md refers to Grinding Gear Games' terms of
  use, and it names no licence for the pictures (read 2026-12-26). So no picture is shipped or
  committed; none of RePoE-fork's code is used.
- `item_marks.json` (the corner ornaments of uniques and the digits of the stack numbers, as
  small grey grids) is made from the maintainer's own screenshots.
- Prices of uniques in the Ritual window: **poe.ninja** (https://poe.ninja), asked by the app
  itself under the rules in `src/windhover/ritual/unique_prices.py`; nothing of it is shipped.

## Path of Building Community (PoE2) (code, MIT)

- Source: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2, tag `v0.23.1`
  (commit `7d6f530cbdab20389ff8bc6ba97a37ac27f74e41`, 2026-07-28), the version the user has
  installed.
- Licence: MIT, "Copyright (c) 2016 David Gowor" (the repository's `LICENSE.md`, text below).
- `data/fixed_unique_lines.json` (2026-12-27): 12 lines of 11 uniques, picked from the item data
  of PoB 0.26.0 (`Data/Uniques`) by `tools/fixed_unique_lines.py`.
- Nothing else from PoB is bundled: the comparison runs the user's own installed PoB, whose
  folder is only read (`src/windhover/pob/`, CLAUDE.md section 5).

| Our file | Adapted from (PoB, v0.23.1) | Changed here (2026-12-07) |
|---|---|---|
| `src/windhover/pob/lua/headless.lua` | `src/HeadlessWrapper.lua` | PoB's network, updater, sub-scripts, processes and every file write switched off; `GetTime` counts real time; `print` goes to stderr; a start-up prompt raises an error instead of waiting for a key; Lua's normal garbage collector pace after start-up; `newBuild`/`loadBuildFromJSON` left out. |

```
PUC-Rio Lua interpreter embedded in Update.exe:
```

## ExileLens (code, MIT)

- Source: https://github.com/arewoz/ExileLens, commit
  `d606045ddc61cac24d76543a962b8e380e6cda92` (2026-12-07). Only its PoB engine part was
  read for reuse; its clipboard watcher, hooks, updater, telemetry and cloud parts are not
  used (audit: `docs/research/pob-headless.md` section 2).
- Licence: MIT, "Copyright (c) 2026 ExileLens contributors" (text below).

| Our file | Adapted from (ExileLens, commit d606045) | Changed here (2026-12-07) |
|---|---|---|
| `src/windhover/pob/lua_host.py` | `src/exilelens/pob/lua_host.py` | Our own names and errors; the working directory is set once for the worker process; no curl DLLs preloaded (PoB's network is off); one `call(name, text)` instead of its dispatch; values read with their length. |

```
MIT License

Copyright (c) 2026 ExileLens contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## PySide6 / Qt for Python

- Used for the whole user interface; installed into `.venv` by pip, not stored in this
  repository. Version 6.12.1 at the time of writing.
- Licence: `LGPL-3.0-only OR GPL-2.0-only OR GPL-3.0-only` (package metadata); the Qt
  modules used (QtCore, QtGui, QtWidgets, QtNetwork, QtSvg) are LGPLv3.
- Source: https://code.qt.io/ (Qt and PySide6) and https://download.qt.io/official_releases/QtForPython/.
- If the tool is ever shipped with PySide6 included: include PySide6's licence texts (in
  its package folder) and keep the Qt libraries replaceable by the user (a normal PySide6
  install is). PySide6_Addons, PySide6_Pdf and PySide6_WebEngine are installed with PySide6
  but not used; leave them out of a shipped copy.

## truststore (code, MIT)

- Bundled with the installed app, unchanged (1.0.0.2): it lets Windows check the sites'
  certificates (`src/windhover/pricing/http.py` `tls_context`). Installed by pip, not stored in
  this repository. Version 0.10.5. Source: https://github.com/sethmlarson/truststore
- Licence (MIT), from its package:

```
The MIT License (MIT)

Copyright (c) 2022 Seth Michael Larson

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
```

## pywinrt (code, MIT)

- Bundled with the installed app, unchanged (1.0.1.22): `winrt-runtime` and six
  `winrt-Windows.*` packages (Foundation, Foundation.Collections, Globalization,
  Graphics.Imaging, Media.Ocr, Storage.Streams) let the Runeshape check use Windows' own text
  recognition (`src/windhover/screen/ocr.py`). Installed by pip, not stored in this repository.
  Versions 4.2.1 (runtime) and 4!10.0.28000.3231. Source: https://github.com/pywinrt/pywinrt
- Licence (MIT), from its package:

```
MIT License

Copyright (c) Microsoft Corporation. All rights reserved.
Copyright (c) 2021-2026 David Lechner <david@pybricks.com>

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE
```

## typing_extensions (code, PSF-2.0)

- Bundled with the installed app, unchanged (1.0.1.22), as `winrt-runtime`'s own dependency.
  Installed by pip, not stored in this repository. Version 4.16.0.
  Source: https://github.com/python/typing_extensions
- Licence: the Python Software Foundation License Version 2 (its package's `LICENSE`, the
  same terms as Python's own standard library, below).

## Python

- The Python standard library, under the Python Software Foundation licence.

## Community item names (`data/currency_names.json`)

- Built from the community wiki's Cargo API (www.poe2wiki.net) and RePoE-fork's
  `base_items.json` (repoe-fork.github.io) by `tools/update_currency_names.py` / the app's
  "Update item names" button. RePoE-fork's licence was checked on 2026-12-09 (above: its
  code is MIT, its data belongs to Grinding Gear Games); the wiki's has **not been checked
  yet**: check it before shipping this file to anyone.

## Grinding Gear Games

- Item names, mod texts and other game text belong to Grinding Gear Games. This product
  isn't affiliated with or endorsed by Grinding Gear Games in any way.
