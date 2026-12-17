"""Discord Rich Presence (feature/discord-presence; docs/discord-presence.md).

Opt-in, off by default. Talks only to the Discord app on this PC through its local named
pipe (never the internet), and only shows what the tracker already knows from Client.txt:
the play session's start, the last level-up of one of "My characters" and the current area.
Nothing here touches the game. Sent only when what would be shown changes; never on a timer.
"""
