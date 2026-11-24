# PROJECT PHOENIX AI
# SAFE CHECKPOINT V2
# 2026-11-24

[CmdletBinding()]
param(
    [string]$ProjectPath = 'C:\ProjectPhoenixAI',
    [string]$BackupRoot = 'C:\PhoenixAI_SafeBackups'
)

$ErrorActionPreference = 'Stop'

$project = (Resolve-Path -LiteralPath $ProjectPath).Path

if (-not (Test-Path (Join-Path $project '.git'))) {
    throw "Repository Git non trovato."
}

$head = (& git -C $project rev-parse HEAD).Trim()
if ($LASTEXITCODE -ne 0) {
    throw "Errore lettura HEAD."
}

$branch = (& git -C $project branch --show-current).Trim()
if ($LASTEXITCODE -ne 0) {
    throw "Errore lettura branch."
}

$timestamp = Get-Date -Format 'yyyyMMdd_HHmmss_fff'
$backupFolder = Join-Path $BackupRoot $timestamp
$snapshotFolder = Join-Path $backupFolder 'ProjectSnapshot'
$zipPath = Join-Path $backupFolder "ProjectPhoenixAI_$timestamp.zip"
$reportPath = Join-Path $backupFolder 'CHECKPOINT_REPORT.txt'
$manifestPath = Join-Path $backupFolder 'FILE_MANIFEST.csv'

$root = [System.IO.Path]::GetFullPath($BackupRoot).TrimEnd('\')

if ($root -eq $project -or
    $root.StartsWith($project + '\', [System.StringComparison]::OrdinalIgnoreCase)) {
    throw "Il backup deve essere esterno al progetto."
}

if (Test-Path $backupFolder) {
    throw "Checkpoint gia esistente."
}

$tracked = @(& git -C $project ls-files)
if ($LASTEXITCODE -ne 0) {
    throw "Errore inventario file tracciati."
}

$untracked = @(& git -C $project ls-files --others --exclude-standard)
if ($LASTEXITCODE -ne 0) {
    throw "Errore inventario nuovi file."
}

$files = @(
    ($tracked + $untracked) |
        Sort-Object -Unique |
        Where-Object {
            $_ -notmatch '(?i)(^|/)(\.git|\.venv[^/]*|venv|env|__pycache__|\.pytest[^/]*|\.phoenix_checkpoints|\.release_artifacts|\.staged-second-commit-validation[^/]*)(/|$)' -and
            $_ -notmatch '(?i)(\.bak|\.tmp)(\.|$)' -and
            $_ -notmatch '(?i)\.(db|sqlite|sqlite3|pem|key|pfx|p12)$' -and
            $_ -notmatch '(?i)(^|/)\.env(\.|$)' -and
            $_ -notmatch '(?i)(^|/)mt5_credentials\.py(\.|$)' -and
            $_ -notmatch '(?i)(^|/)PHOENIX_(MT5_DIFF|COMPLETE_AUDIT|FULL_PROJECT_DUMP|MASTER_INSPECTION)\.txt$'
        }
)

if ($files.Count -eq 0) {
    throw "Inventario vuoto."
}

$status = (& git -C $project status --short --branch | Out-String).Trim()
if ($LASTEXITCODE -ne 0) {
    throw "Errore lettura stato Git."
}

New-Item -ItemType Directory -Path $snapshotFolder | Out-Null

$manifest = @(
    foreach ($relative in $files) {

        $source = Join-Path $project $relative

        if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
            throw "File mancante: $relative"
        }

        $item = Get-Item -LiteralPath $source -Force

        if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
            throw "Collegamento non consentito: $relative"
        }

        $destination = Join-Path $snapshotFolder $relative
        $destinationDir = Split-Path -Parent $destination

        if (-not (Test-Path -LiteralPath $destinationDir)) {
            New-Item -ItemType Directory -Path $destinationDir -Force | Out-Null
        }

        $sourceHash = (Get-FileHash -LiteralPath $source -Algorithm SHA256).Hash

        Copy-Item -LiteralPath $source -Destination $destination

        $copyHash = (Get-FileHash -LiteralPath $destination -Algorithm SHA256).Hash

        if ($sourceHash -ne $copyHash) {
            throw "Verifica copia fallita: $relative"
        }

        [PSCustomObject]@{
            File = $relative
            Bytes = $item.Length
            SHA256 = $copyHash
        }
    }
)

$manifest | Export-Csv -LiteralPath $manifestPath -NoTypeInformation -Encoding UTF8

Add-Type -AssemblyName System.IO.Compression.FileSystem

[System.IO.Compression.ZipFile]::CreateFromDirectory(
    $snapshotFolder,
    $zipPath,
    [System.IO.Compression.CompressionLevel]::Optimal,
    $false
)

$archive = [System.IO.Compression.ZipFile]::OpenRead($zipPath)

try {
    $entries = @{}

    foreach ($entry in $archive.Entries) {
        if ($entry.Name) {
            $entries[$entry.FullName.Replace('\','/')] = $entry
        }
    }

    if ($entries.Count -ne $manifest.Count) {
        throw "Numero file ZIP non corrispondente."
    }

    foreach ($record in $manifest) {
        $name = $record.File.Replace('\','/')

        if (-not $entries.ContainsKey($name)) {
            throw "File mancante nello ZIP: $name"
        }

        $stream = $entries[$name].Open()
        $sha = [System.Security.Cryptography.SHA256]::Create()

        try {
            $entryHash = [System.BitConverter]::ToString(
                $sha.ComputeHash($stream)
            ).Replace('-', '')
        }
        finally {
            $sha.Dispose()
            $stream.Dispose()
        }

        if ($entryHash -ne $record.SHA256) {
            throw "Integrita ZIP fallita: $name"
        }
    }
}
finally {
    $archive.Dispose()
}

$hash = (Get-FileHash -LiteralPath $zipPath -Algorithm SHA256).Hash

$report = @(
    'PROJECT PHOENIX AI - SAFE CHECKPOINT V2'
    "Data: $(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')"
    "Percorso: $project"
    "Branch: $branch"
    "Commit: $head"
    "File copiati: $($manifest.Count)"
    "Archivio ZIP: $zipPath"
    "SHA256: $hash"
    "Manifest: $manifestPath"
    'Verifica copie: PASS'
    'Verifica contenuto ZIP: PASS'
    ''
    'STATO GIT:'
    $status
    ''
    'Snapshot tecnico, non backup completo del repository.'
    'Esclusioni credenziali basate sui nomi dei file.'
    'Possibili segreti incorporati nel codice non verificati.'
    'Conservare il checkpoint in un luogo protetto.'
    'Nessun test eseguito automaticamente.'
    'Nessun commit, push o avvio MT5.'
    'Nessuna autorizzazione al trading.'
)

$report | Set-Content -LiteralPath $reportPath -Encoding UTF8

Write-Host ''
Write-Host 'SAFE CHECKPOINT V2 - PASS' -ForegroundColor Green
Write-Host "File verificati: $($manifest.Count)"
Write-Host "Archivio: $zipPath"
Write-Host "SHA256: $hash"
Write-Host "Manifest: $manifestPath"
Write-Host "Report: $reportPath"
