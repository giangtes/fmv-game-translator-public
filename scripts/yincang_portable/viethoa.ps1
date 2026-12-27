# Cai / go ban Viet hoa Yinmi (Steam appid 1647220) tu goi do scripts/yincang_portable.sh dung ra.
# package.json cua goi ghi phien ban du lieu game va MD5 cua manifest / global-metadata.dat (ban goc va ban da va).
# Dung qua CaiVietHoa.bat / GoVietHoa.bat. Ban goc cua moi file bi thay duoc sao luu vao <thu muc game>\_viethoa_backup.
param([ValidateSet('install', 'uninstall')][string]$Action = 'install', [string]$GameDir = '')
$ErrorActionPreference = 'Stop'
$here = Split-Path -Parent $MyInvocation.MyCommand.Path
$info = Get-Content (Join-Path $here 'package.json') -Raw | ConvertFrom-Json
$version = $info.version
$md5 = @{
    'manifest_original' = $info.manifest_original.ToUpper(); 'manifest_patched' = $info.manifest_patched.ToUpper()
    'meta_original' = $info.meta_original.ToUpper(); 'meta_patched' = $info.meta_patched.ToUpper()
}

function Find-Game {
    $roots = @()
    $steam = (Get-ItemProperty 'HKCU:\Software\Valve\Steam' -ErrorAction SilentlyContinue).SteamPath
    if ($steam) {
        $roots += $steam
        $vdf = Join-Path $steam 'steamapps\libraryfolders.vdf'
        if (Test-Path $vdf) {
            $roots += Select-String -Path $vdf -Pattern '"path"\s+"([^"]+)"' | ForEach-Object { $_.Matches[0].Groups[1].Value -replace '\\\\', '\' }
        }
    }
    foreach ($r in $roots) {
        $g = Join-Path $r 'steamapps\common\yincangzhentan'
        if (Test-Path (Join-Path $g 'Yinmi.exe')) { return $g }
    }
    return $null
}

function Hash($p) { (Get-FileHash -Algorithm MD5 -LiteralPath $p).Hash }

if (-not $GameDir) { $GameDir = Find-Game }
if (-not $GameDir) { $GameDir = Read-Host 'Khong tim thay game. Nhap thu muc cai game (chua Yinmi.exe)' }
if (-not (Test-Path (Join-Path $GameDir 'Yinmi.exe'))) { throw "Khong thay Yinmi.exe trong $GameDir" }
if (Get-Process -Name Yinmi -ErrorAction SilentlyContinue) { throw 'Game dang mo. Hay tat game roi chay lai.' }

$pkg = Join-Path $GameDir 'Yinmi_Data\StreamingAssets\yoo\DefaultPackage'
$meta = Join-Path $GameDir 'Yinmi_Data\il2cpp_data\Metadata\global-metadata.dat'
$backup = Join-Path $GameDir '_viethoa_backup'
Write-Host "Game: $GameDir"

if ($Action -eq 'uninstall') {
    if (-not (Test-Path $backup)) { throw 'Khong co ban sao luu; game chua duoc cai Viet hoa bang goi nay.' }
    Get-ChildItem (Join-Path $backup 'DefaultPackage') | ForEach-Object { Copy-Item $_.FullName (Join-Path $pkg $_.Name) -Force }
    Copy-Item (Join-Path $backup 'Metadata\global-metadata.dat') $meta -Force
    Write-Host 'Da go Viet hoa, game tro ve ban goc.' -ForegroundColor Green
    return
}

$current = (Get-Content (Join-Path $pkg 'DefaultPackage.version') -Raw).Trim()
if ($current -ne $version) { throw "Game tren may nay dang o phien ban du lieu $current, goi Viet hoa danh cho $version. Hay cap nhat game tren Steam cho giong may chinh (hoac nho dung lai goi)." }
$m = Hash (Join-Path $pkg "DefaultPackage_$version.bytes")
$t = Hash $meta
if ($m -notin @($md5.manifest_original, $md5.manifest_patched) -or $t -notin @($md5.meta_original, $md5.meta_patched)) {
    throw 'File game khac ban goc ma goi nay duoc dung tu. Hay "Verify integrity of game files" tren Steam roi chay lai.'
}

# sao luu ban goc mot lan, chi khi file game con la ban goc
if (-not (Test-Path $backup)) {
    if ($m -ne $md5.manifest_original -or $t -ne $md5.meta_original) { throw 'Game da bi sua ma khong co sao luu. Hay Verify integrity tren Steam roi chay lai.' }
    New-Item -ItemType Directory -Force (Join-Path $backup 'DefaultPackage'), (Join-Path $backup 'Metadata') | Out-Null
    Get-ChildItem (Join-Path $here 'files\DefaultPackage') | ForEach-Object {
        $src = Join-Path $pkg $_.Name
        if (Test-Path $src) { Copy-Item $src (Join-Path $backup 'DefaultPackage') }
    }
    Copy-Item $meta (Join-Path $backup 'Metadata')
}
$files = Get-ChildItem (Join-Path $here 'files\DefaultPackage')
$i = 0
foreach ($f in $files) {
    $i++; Write-Progress -Activity 'Dang cai Viet hoa' -Status $f.Name -PercentComplete ($i * 100 / $files.Count)
    Copy-Item $f.FullName (Join-Path $pkg $f.Name) -Force
}
Copy-Item (Join-Path $here 'files\Metadata\global-metadata.dat') $meta -Force
$bad = $files | Where-Object { (Hash $_.FullName) -ne (Hash (Join-Path $pkg $_.Name)) }
if ($bad) { throw "Chep loi: $($bad.Name -join ', ')" }
Write-Host "Da cai Viet hoa ($($files.Count + 1) file). Ban goc nam trong $backup" -ForegroundColor Green
