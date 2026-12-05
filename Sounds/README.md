# Sounds

Menu sound packs, one folder each. Choose one with **F4 → Sounds → Sound pack**.
Arcadia's built-in packs (Classic Arcade, 8-Bit, Laser Blaster, Pinball Bells)
are made by its own synthesizer and need nothing in this folder.

`scripts/fetch_sounds.py` (run by `install.sh`) adds two free CC0 packs here:

| Folder | Pack | Source |
|---|---|---|
| `kenney-interface/` | Interface Sounds by Kenney | opengameart.org/content/interface-sounds |
| `retro-512/` | The Essential Retro Video Game Sound Effects Collection by Juhani Junkala (menu, coin, bleep, power-up, error and laser sounds) | opengameart.org/content/512-sound-effects-8-bit-style |

## Your own sounds

Make a folder (e.g. `Sounds/my-sounds/`) and put `.wav` or `.ogg` files in it:

- Name them after the menu action they're for: `up`, `down`, `left`, `right`,
  `select`, `back`, `launch`, `favorite`, `coin`, `denied`, `type`
  (e.g. `select.wav`), **or**
- add a `pack.toml` that maps actions to files:

  ```toml
  name = "My Sounds"
  [events]
  up = "blip.wav"
  select = "zap.ogg"
  ```

Actions the pack doesn't cover use the Classic Arcade sound. Every file in every
folder can also be picked for a single action in F4 → Sounds. Nothing in this
folder is uploaded to git.
