# Security policy

## Reporting a vulnerability

Please report security problems **privately**, not in a public issue:

1. Open the [Security tab](https://github.com/Hawkeye2303/Windhover/security) of this
   repository.
2. Choose **Report a vulnerability** (GitHub's private vulnerability reporting; it will be
   turned on for this repository).
3. Describe the problem, the Windhover version (About shows it), and the steps to reproduce
   it.

Only the maintainers can read the report. You will get an answer there, and a fix is
published as a signed release on this repository's
[Releases page](https://github.com/Hawkeye2303/Windhover/releases); the report can be made
public once players have had time to update.

## What counts

Anything that could hurt a player's account or PC, for example:

- **The updater's trust chain:** a way to make an installed copy accept an installer that
  wasn't signed with the release key, to skip or fool the signature or SHA-256 check, to
  point the update check at another host, or to run anything from a download before it has
  been checked.
- **The browser helper:** the optional extension or its native messaging host passing on
  anything other than the strict listing format, being started or used by another
  extension or page, reading cookies or account data, or sending anything to the network.
- **Breaking the game's rules without the player knowing:** any way the app could send input
  to the game without the player's own key press, send more than one action per press, read
  the clipboard or the screen more often than once per key press, or touch the game's
  process, memory, files or network traffic (see [docs/rules.md](docs/rules.md)).
- **The player's PC and data:** running code or writing files outside the app's own folders,
  registry entries other than the ones the app lists, local data (runs, settings, saved
  builds) leaking off the PC, or requests to hosts other than the ones "What this tool reads"
  names.

Not a security problem: game data that's out of date, a wrong price, or a crash without
any of the above. Please use a normal issue for those.

## Supported versions

Only the latest release gets fixes. Installed copies update themselves from About → Check
for updates.
