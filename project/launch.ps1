$ErrorActionPreference = 'Stop'
$pixelPython = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pixelPython)) {
    $pixelPython = (Get-Command python -ErrorAction Stop).Source
}
Push-Location -LiteralPath $PSScriptRoot
try {
    $opened = & $pixelPython -c "
import json, time, urllib.request
from pathlib import Path
from pixel_workbench import __version__
from pixel_workbench.lifecycle import live_client
from pixel_workbench.paths import RUNTIME
from pixel_workbench.web_studio import open_studio_window, studio_build_id
studio_file = RUNTIME / 'studio.json'
expected_build = studio_build_id()
if studio_file.is_file():
    try:
        info = json.loads(studio_file.read_text(encoding='utf-8'))
        url = info['url'].rstrip('/')
        with urllib.request.urlopen(url + '/health', timeout=0.6) as resp:
            data = json.loads(resp.read().decode('utf-8'))
        if data.get('ok') and data.get('version') == __version__:
            if data.get('build_id') == expected_build:
                open_studio_window(url, RUNTIME)
                print('REUSED')
            else:
                tok = info.get('token', '')
                req_st = urllib.request.Request(url + '/api/state', headers={'X-Studio-Token': tok})
                with urllib.request.urlopen(req_st, timeout=1.0) as st_resp:
                    st = json.loads(st_resp.read().decode('utf-8'))
                if st.get('unsaved_changes'):
                    open_studio_window(url, RUNTIME)
                    print('REUSED')
                else:
                    req_sd = urllib.request.Request(
                        url + '/api/shutdown',
                        data=b'{}',
                        headers={'X-Studio-Token': tok, 'Content-Type': 'application/json'},
                        method='POST',
                    )
                    try:
                        with urllib.request.urlopen(req_sd, timeout=1.5):
                            pass
                    except Exception:
                        pass
                    deadline = time.monotonic() + 4.0
                    while time.monotonic() < deadline:
                        alive = True
                        try:
                            with urllib.request.urlopen(url + '/health', timeout=0.25):
                                pass
                        except Exception:
                            alive = False
                        if not alive and live_client() is None:
                            break
                        time.sleep(0.1)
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
