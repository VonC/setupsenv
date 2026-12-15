# Package committed snapshots. Never archive a maintainer's working Git folders.
param(
    [Parameter(Mandatory)][string]$Profile,
    [Parameter(Mandatory)][string]$Archive,
    [Parameter(Mandatory)][string]$SevenZip
)
$ErrorActionPreference = 'Stop'
$source = Split-Path -Parent $PSScriptRoot
$temp = (Resolve-Path -LiteralPath ([IO.Path]::GetTempPath())).Path.TrimEnd('\')
$stage = Join-Path $temp ("senv-" + [guid]::NewGuid())
$root = Join-Path $stage 'senv'

function Invoke-BuildGit {
    & git @args
    if ($LASTEXITCODE) { throw "Git failed while preparing the archive ($LASTEXITCODE)" }
}

function New-Snapshot($path, $target, $revision, $branch, $config) {
    # Fetch only the history of the requested commit, without local refs,
    # templates, reflogs, alternates or a FETCH_HEAD containing the source path.
    Invoke-BuildGit init -q --template= -b $branch $target
    Invoke-BuildGit -C $target fetch -q --no-tags --no-write-fetch-head $path $revision
    Invoke-BuildGit -C $target -c core.logAllRefUpdates=false update-ref HEAD $revision
    Invoke-BuildGit -C $target read-tree --reset -u HEAD
    if ($config) {
        Copy-Item "$target\$config" "$target\.git\config" -Force
        # A profile can map origin to a different remote-tracking namespace.
        $fetch = Invoke-BuildGit -C $target config --get remote.origin.fetch
        if ($fetch -notmatch '^\+?refs/heads/\*:(refs/remotes/[^/]+/)\*$') {
            throw "Unexpected fetch mapping in $config"
        }
        Invoke-BuildGit -C $target -c core.logAllRefUpdates=false update-ref ($Matches[1] + $branch) $revision
    }
}

New-Item -ItemType Directory -Path $stage | Out-Null
try {
    $custom = Join-Path $root 'custom'
    $colors = Join-Path $root 'batcolors'
    $head = Invoke-BuildGit -C $source rev-parse HEAD
    $customHead = Invoke-BuildGit -C "$source\custom" rev-parse HEAD
    New-Snapshot $source $root $head master 'builds\senv_git_config.fixed'
    New-Snapshot "$source\custom" $custom $customHead master 'custom_git_config.fixed'
    New-Snapshot "$source\batcolors" $colors (Invoke-BuildGit -C $root rev-parse HEAD:batcolors) legacy
    $url = Invoke-BuildGit -C $root config -f .gitmodules submodule.batcolors.url
    Invoke-BuildGit -C $colors remote add origin $url
    Invoke-BuildGit -C $root submodule absorbgitdirs batcolors
    Copy-Item "$source\custom\version" "$custom\version"
    Set-Content "$custom\profile" -Value $Profile -Encoding Ascii

    # Start with a new archive so removed files cannot survive an update.
    $output = Join-Path $stage 'profile.exe'
    & $SevenZip a '-sfx7z.sfx' $output $root
    if ($LASTEXITCODE) { throw "7-Zip failed ($LASTEXITCODE)" }
    Copy-Item -LiteralPath $output -Destination $Archive -Force
}
finally {
    $resolved = (Resolve-Path -LiteralPath $stage).Path
    if ((Split-Path -Parent $resolved) -ne $temp -or $resolved -ne $stage) {
        throw "Unexpected staging directory $resolved"
    }
    Remove-Item -LiteralPath $resolved -Recurse -Force
}
