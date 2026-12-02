$ErrorActionPreference = 'Stop'
$pixelPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pixelPython)) {
    $pixelPython = (Get-Command python -ErrorAction Stop).Source
}
Push-Location -LiteralPath $PSScriptRoot
try {
    $opened = & $pixelPython -c "
import json, urllib.request
from pathlib import Path
from pixel_workbench import __version__
from pixel_workbench.paths import RUNTIME
from pixel_workbench.web_studio import open_studio_window
studio_file = RUNTIME / 'studio.json'
if studio_file.is_file():
    try:
        info = json.loads(studio_file.read_text(encoding='utf-8'))
        with urllib.request.urlopen(info['url'] + '/health', timeout=0.6) as resp:
            data = json.loads(resp.read().decode('utf-8'))
        if data.get('ok') and data.get('version') == __version__:
            open_studio_window(info['url'], RUNTIME)
            print('REUSED')
    except Exception:
        pass
"
    if ($opened -ne 'REUSED') {
        & $pixelPython -c 'from pixel_workbench.lifecycle import ensure_editor; ensure_editor()'
        if ($LASTEXITCODE -ne 0) { throw 'Pixel Loom could not start. Run setup.ps1 and check the per-user PixelLoom runtime logs.' }
    }
} finally {
    Pop-Location
}
