$ErrorActionPreference = "Stop"
Set-Location -LiteralPath $PSScriptRoot

python -m pip install -r .\requirements.txt
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

python -c @"
from PIL import Image, ImageDraw
sizes = [256, 128, 64, 32, 16]
imgs = []
for sz in sizes:
    img = Image.new('RGBA', (sz, sz), (255,255,255,0))
    d = ImageDraw.Draw(img)
    r = int(sz * 0.09); half = sz // 2
    gap = int(sz * 0.06); pad = int(sz * 0.08)
    d.rounded_rectangle([pad, pad, half-gap, half-gap], radius=r, fill=(231,76,60,255))
    d.rounded_rectangle([half+gap, pad, sz-pad, half-gap], radius=r, fill=(52,152,219,255))
    d.rounded_rectangle([pad, half+gap, half-gap, sz-pad], radius=r, fill=(46,204,113,255))
    d.rounded_rectangle([half+gap, half+gap, sz-pad, sz-pad], radius=r, fill=(243,156,18,255))
    imgs.append(img)
imgs[0].save('icon.ico', format='ICO', sizes=[(s,s) for s in sizes], append_images=imgs[1:])
imgs[0].save('icon.png')
print('icon.ico generated')
"@
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

python -m PyInstaller --noconfirm --windowed --onefile `
    --name ColorScrap `
    --icon .\icon.ico `
    --add-data "icon.png;." `
    .\colorscrap.py
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }

Write-Host "Built: $PSScriptRoot\dist\ColorScrap.exe"
