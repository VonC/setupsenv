# dwl.bat captures stdout as dwl_file. Send diagnostics to stderr.
param([string]$SetupDir, [string]$Mirror)

$ErrorActionPreference = 'Stop'
$englishName = 'FirefoxPortable_[0-9]+(?:\.[0-9]+)+_English\.paf\.exe'

function Save-Installer([string]$Url, [string]$Name, [string]$ExpectedMd5) {
    $target = Join-Path $SetupDir $name
    if (Test-Path -LiteralPath $target -PathType Leaf) { return $name }

    $partial = Join-Path $SetupDir ([IO.Path]::GetRandomFileName())
    try {
        [Console]::Error.WriteLine("Downloading $Url")
        curl.exe --fail --location --silent --show-error --connect-timeout 15 --speed-limit 1 --speed-time 60 --output $partial --url $Url
        if ($LASTEXITCODE -ne 0) { throw "Installer download failed (curl $LASTEXITCODE)." }
        $stream = [IO.File]::OpenRead($partial)
        try {
            if ($stream.ReadByte() -ne 0x4D -or $stream.ReadByte() -ne 0x5A) {
                throw 'The download did not contain a Windows executable.'
            }
        } finally { $stream.Dispose() }
        if ($ExpectedMd5 -and (Get-FileHash -LiteralPath $partial -Algorithm MD5).Hash -ne $ExpectedMd5) {
            throw 'The installer checksum differs from the PortableApps feed.'
        }
        try { [IO.File]::Move($partial, $target) }
        catch [IO.IOException] {
            if (-not [IO.File]::Exists($target)) { throw }
        }
        return $name
    } finally {
        if ([IO.File]::Exists($partial)) { [IO.File]::Delete($partial) }
    }
}

try {
    $primary = 'https://softaro.net/download-file/21759/?version=English'
    $resolved = curl.exe --head --fail --location --silent --show-error --max-time 30 --output NUL --write-out '%{url_effective}' --url $primary
    if ($LASTEXITCODE -ne 0) { throw "Softaro lookup failed (curl $LASTEXITCODE)." }
    $url = $resolved -replace '_Japanese\.paf\.exe(?=[?#]|$)', '_English.paf.exe'
    if ($url -notmatch "^https://[^?#]+/(?<name>$englishName)(?:[?#].*)?$") {
        throw 'Softaro did not resolve an English Firefox Portable installer.'
    }
    Save-Installer $url $Matches.name
    exit 0
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
}

try {
    if (-not $Mirror) { throw 'No Firefox fallback mirror configured in prgs.list.' }
    [Console]::Error.WriteLine("Checking the PortableApps release feed for mirror $Mirror")
    $feed = curl.exe --fail --location --silent --show-error --max-time 30 --url 'https://sourceforge.net/projects/portableapps/rss?path=/Mozilla%20Firefox%2C%20Portable%20Ed.'
    if ($LASTEXITCODE -ne 0) { throw "SourceForge feed lookup failed (curl $LASTEXITCODE)." }
    foreach ($item in ([xml]($feed -join "`n")).rss.channel.item) {
        # Windows PowerShell's [uri] strips the final dot from the "Portable Ed." directory.
        if ($item.link -match "^https://sourceforge\.net/projects/portableapps/files/(?<archive>[^?#]+/(?<name>$englishName))/download$") {
            $url = "$Mirror/project/portableapps/$($Matches.archive)"
            Save-Installer $url $Matches.name $item.content.hash.InnerText
            exit 0
        }
    }
    throw 'The PortableApps feed contains no English Firefox Portable installer.'
} catch {
    [Console]::Error.WriteLine($_.Exception.Message)
    exit 1
}
