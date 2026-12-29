# Windhover as a Flatpak (Linux, experimental)

For Path of Exile 2 under Steam's Proton in an X11 session, on a 64-bit PC (x86_64).

## Build and install it for yourself

You need `flatpak`, `git`, and Flathub with its builder added for your user:

```
flatpak remote-add --user --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo
flatpak install --user flathub org.flatpak.Builder
```

Then, in the repository's folder:

```
python3 tools/generate_game_data.py --contact "your GitHub profile or e-mail"
tools/linux/build_flatpak.sh
```

The first line makes the game data ([README](../../README.md#building-from-source)). It is optional: without
it you make the data in the app instead (below). Run the second one again after an update of the
repository.

## Install the download

`Windhover-linux-x86_64.flatpak` is on the [Releases page](https://github.com/Hawkeye2303/Windhover/releases/latest):

```
flatpak install --user Windhover-linux-x86_64.flatpak
```

A newer file installs over the older one, by hand, and your data stays: it doesn't update itself.

This file has no item names and no regex data. **After installing, press both buttons once**, in the first
setup or in Settings > Game data:

- **Update everything** (about 6 minutes): the trade site's lists and the item names. Without them
  currency isn't recognised by name.
- **Update regex data** (about 17 MB, then about 10 minutes in the background): for the regex builders and
  Find upgrades.

You can click both at once: the second waits for the first. Until both are there, a line in the main window
says what is missing. Nothing is downloaded without your click.

## Using it

- **Your data** is in `~/.var/app/io.github.hawkeye2303.Windhover/data/Windhover`.
- **Client.txt** is found in Steam's own library, also when Steam is a Flatpak or a snap. Windhover may
  read only `steamapps` there. Allow a library on another drive once, with its own path:

  ```
  flatpak override --user --filesystem=/games/SteamLibrary/steamapps:ro io.github.hawkeye2303.Windhover
  ```
- **The build comparison** uses Path of Building's Flatpak, `community.pathofbuilding.PathOfBuilding`. Windhover
  may only read its folder.
- **Uninstall:** `flatpak uninstall --user io.github.hawkeye2303.Windhover`. With `--delete-data` your data goes
  too. Untick "Start at login" first if you use it.

## Make one file for others

```
tools/linux/build_flatpak.sh --bundle Windhover-linux-x86_64.flatpak
```

It is made from the last commit's files only, so nothing else in your folder gets in, and the game data
isn't in it. `--with-game-data` adds that. It belongs to Grinding Gear Games, so whether a file with it
is given to others is the maintainer's to decide.

On GitHub, Actions > Flatpak > Run workflow makes the same file on a branch or a release's tag, without the
game data. It publishes nothing: the file is kept with the run for two weeks.
