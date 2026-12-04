# Editions of the game

The discs the port supports, read by the installer (which disc is this? is it supported?) and the launcher (which
languages does the installed game have?) through `installer/editions.py` (from the 007: Quantum of Solace port).
Nothing from the game is kept here: hashes and media IDs only.

| Folder | Edition | Media ID | Region | Languages | Notes |
| --- | --- | --- | --- | --- | --- |
| `intl` | North American / PAL disc | 5C431162 | 00FF00FF (North America and PAL) | English, German, French, Spanish, Italian | The disc the port was made with |

Each folder holds:

- `disc.json`: the disc's name, media ID, region and languages. The installer accepts only a listed disc; the
  launcher offers its languages as the game language (`--user_language`: 1 English, 3 German, 4 French, 5 Spanish,
  6 Italian).
- `xex.sha256`: the SHA-256 of the disc's `default.xex` (`sha256sum default.xex`). The port's hooks name game code
  by address, so a disc is supported only with this exact executable.

Languages (4 Dec 2026): the executable picks one of these five from the console language (code at 0x823E1A50;
anything else, Japanese included, is English). The voices are English on every disc (one set of Bink cutscenes;
the German release had English speech and German text); the text of the other four is in the bundles and is still
to be checked in game (`user_language = 3` in wwof.toml should show German menus). Take a language out of
`disc.json` if its text turns out to be missing.

A disc from another region (the German USK release, for one: no blood, no headshots) has its own executable: it
needs its own folder here, and its addresses checked against this one's (see the 007 port's `editions/README.md`).
