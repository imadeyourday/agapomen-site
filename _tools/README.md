# Tools

`light_door.py`: on December 21, 2026 the Agapomen mark gained light in its doorway, so "let us love" (1 John 4:7) opens onto light. Only the door and its anti-aliased rim changed; every other pixel of the original mark is identical. The script reports "changed elsewhere 0". The smaller sizes are LANCZOS downscales of the 1254 px mark, as before. Reasoning: [bible-textual-archive `reader/research/2026-12-21-logo.md`](https://github.com/imadeyourday/bible-textual-archive/blob/main/reader/research/2026-12-21-logo.md).

```sh
python3 _tools/light_door.py original.png assets/agapomen-doorway.png
```
