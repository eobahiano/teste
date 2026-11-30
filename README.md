# Skull Knife

A small first-person shooter prototype built with [Ursina](https://www.ursinaengine.org/) (Python + Panda3D).

## Run from source

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows
# source .venv/bin/activate   # Linux / macOS
pip install -r requirements.txt
python skull_knife.py
```

## Build a standalone executable

PyInstaller builds for the OS it runs on, so build on Windows to get `SkullKnife.exe`:

```bash
pyinstaller --noconfirm --onedir --name SkullKnife --collect-all ursina --collect-all panda3d skull_knife.py
```

The game is in `dist/SkullKnife/`. Run `SkullKnife.exe` from that folder.
`--onedir` is used on purpose: it starts faster than `--onefile`, which unpacks everything on every launch.

## Controls

| Key | Action |
| --- | --- |
| WASD | Move |
| Mouse | Look |
| Shift | Sprint (forward only) |
| Space | Jump |
| Left click (hold) | Fire gun / knife slash |
| Right click | Knife |
| 1 / 2 | Gun / knife |
| R | Reload |
| Esc | Quit |

## Tests

The gameplay checks (fire, headshot, knife, reload, death and respawn) run the game
logic headless under Xvfb. Install `xvfb` and run `skull_knife.py` through a test
harness that imports the module with `run_name` other than `__main__`.
