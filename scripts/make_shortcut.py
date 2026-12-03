"""Draw the app icons (scripts/eqa.ico, eqa-stop.ico) and put the start and stop shortcuts on the Desktop.

Run once with the venv Python (needs Pillow, already installed): python scripts/make_shortcut.py
"""
import os
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parent.parent
START_ICON = ROOT / 'scripts' / 'eqa.ico'
STOP_ICON = ROOT / 'scripts' / 'eqa-stop.ico'
START_NAME = 'EQA 전시 큐레이터'
STOP_NAME = 'EQA 끄기'


def tile(s):
    img = Image.new('RGBA', (s, s), (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle([0, 0, s - 1, s - 1], radius=s * 0.22, fill='#1f2328')
    return img


def draw_start(size):
    """A picture frame on a dark tile: gallery wall, frame, a small painting."""
    s = size * 4   # draw large, then shrink for smooth edges
    img = tile(s)
    d = ImageDraw.Draw(img)
    fx0, fy0, fx1, fy1 = s * 0.2, s * 0.22, s * 0.8, s * 0.78
    d.rectangle([fx0, fy0, fx1, fy1], fill='#e9e2d0')
    m = s * 0.055
    d.rectangle([fx0 + m, fy0 + m, fx1 - m, fy1 - m], fill='#2f3a45')
    d.polygon([(fx0 + m, fy1 - m), (s * 0.46, s * 0.5), (s * 0.58, s * 0.62), (s * 0.66, s * 0.54),
               (fx1 - m, fy1 - m)], fill='#c8553d')
    d.ellipse([s * 0.6, s * 0.3, s * 0.71, s * 0.41], fill='#f2c14e')
    return img.resize((size, size), Image.LANCZOS)


def draw_stop(size):
    """The same dark tile with a stop square in the painting's red."""
    s = size * 4
    img = tile(s)
    ImageDraw.Draw(img).rounded_rectangle([s * 0.28, s * 0.28, s * 0.72, s * 0.72], radius=s * 0.06,
                                          fill='#c8553d')
    return img.resize((size, size), Image.LANCZOS)


def shortcut(name, args, icon, description):
    link = Path.home() / 'Desktop' / f'{name}.lnk'
    ps = (
        '$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:EQA_LINK);'
        '$s.TargetPath = $env:EQA_TARGET; $s.Arguments = $env:EQA_ARGS;'
        '$s.WorkingDirectory = $env:EQA_CWD; $s.IconLocation = $env:EQA_ICON;'
        '$s.Description = $env:EQA_DESC; $s.Save()')
    env = {'EQA_LINK': str(link), 'EQA_TARGET': str(ROOT / '.venv' / 'Scripts' / 'pythonw.exe'),
           'EQA_ARGS': args, 'EQA_CWD': str(ROOT), 'EQA_ICON': f'{icon},0', 'EQA_DESC': description}
    subprocess.run(['powershell', '-NoProfile', '-Command', ps], check=True, env={**os.environ, **env})
    print('shortcut:', link)


def main():
    sizes = [(n, n) for n in (16, 24, 32, 48, 64, 128, 256)]
    draw_start(256).save(START_ICON, format='ICO', sizes=sizes)
    draw_stop(256).save(STOP_ICON, format='ICO', sizes=sizes)
    script = f'"{ROOT / "scripts" / "launch.pyw"}"'
    shortcut(START_NAME, script, START_ICON, 'EQA 전시 큐레이터 열기')
    shortcut(STOP_NAME, f'{script} --stop', STOP_ICON, 'EQA 서버 끄기')


if __name__ == '__main__':
    main()
