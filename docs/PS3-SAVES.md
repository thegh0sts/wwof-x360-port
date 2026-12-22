# Wanted: Weapons of Fate: PS3 saves -> the port (22 Dec 2026)

A PS3 save (user's RPCS3 file, BLES00504-LIST-0: PARAM.SFO + SAVE1.DAT, stored decrypted) converts without touching its data.
- **SAVE1.DAT** = 16-byte big-endian header (0x12345678, payload size, 0xAABBCCDD, 0x11335577) + payload + zero padding to
  204800 bytes. The payload is **the port's save0.sav format exactly**: strip the header, cut at the size.
- Format (Diesel, little-endian on both): u32 version 2, u32 offset of the string pool, u32 0; tagged values (DEE1B9AA
  int / table count, E0FF5CB4 string, 4FC6E284 bool, 8A24BCB1 float); string pool (u32 count, z-strings); second block with
  progress / profile_info / zone; u32 offset of that block, 266B84F2.
- Port path: `Documents\wwof\B13EBABEBABEBABE\575207DA\00000001\save0.sav\save0.sav` and
  `...\Headers\00000001\save0.sav.header` (328 bytes; display name UTF-16BE at offset 8, 256 bytes: PARAM.SFO's
  "SUB_TITLE: DETAIL"). The game has **one save slot** (SaveManager.SAVE_FILE = /saves/save0.sav): an import replaces it.
- PS3-only data: challenge `reach_70` and counter `gamer_score`; ChallengeManager:load only reads the challenges it knows, so
  they're ignored. Save version 3.0 and profile version 5.0 on both. A retail console's save would need decrypting first.
- Launcher "Restore" isn't the way to import it: it replaces the achievements folder too.
- Status: converted file sent to the user (wwof-ps3-save-converted.zip); not yet loaded in the game. An "Import PS3 save"
  button is simple (no compression, unlike Bourne).
