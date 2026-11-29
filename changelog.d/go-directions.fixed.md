- `mud_go` with a direction (`s`, `south`) walks that exit; a short target no longer matches part of a room
  name, which made `mud_go("s")` in "Forest Edge" report a false arrival. Names match exactly first, then as a
  substring of 3 or more characters.
