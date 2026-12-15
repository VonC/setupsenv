# Older profile archives shipped the builder's llm-shared hook entries.
# Only patch the exact v1 launchers. Leave local hooks and dispatchers alone.
$ErrorActionPreference = 'Stop'
$hooks = Join-Path (Split-Path -Parent $PSScriptRoot) '.git\hooks'
$utf8 = New-Object Text.UTF8Encoding($false, $true)
$header = "#!/bin/sh`n# llm-shared managed sensitive hook v1`n"
$guard = @'
if [ ! -e "$python" ]; then
    echo "WARNING: sensitive commit check skipped: llm-shared Python not found. Reinstall the hooks locally." >&2
    exit 0
fi
'@
foreach ($hook in 'pre-commit', 'commit-msg') {
    $file = Join-Path $hooks "$hook.d\90-sensitive"
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { continue }
    if ((Get-Item -LiteralPath $file).Attributes -band [IO.FileAttributes]::ReparsePoint) { continue }
    $original = [IO.File]::ReadAllText($file, $utf8)
    $text = $original.Replace("`r`n", "`n")
    if (!$text.StartsWith($header)) { continue }
    $adapter = 'sensitive_' + $hook.Replace('-', '_') + '.py'
    $pattern = '^exec (?<python>''[A-Za-z]:/[^''\n]+/Scripts/python\.exe'') (?<tail>''[A-Za-z]:/[^''\n]+/tools/sensitive_history/' + [regex]::Escape($adapter) + ''' "\$@")$'
    if ($text.Substring($header.Length) -cnotmatch $pattern) { continue }
    $new = $header + 'python=' + $Matches.python + "`n" + $guard.Replace("`r`n", "`n") + "`n" +
           'exec "$python" ' + $Matches.tail + "`n"
    $temp = Join-Path (Split-Path -Parent $file) ('.90-sensitive-' + [guid]::NewGuid())
    try {
        [IO.File]::WriteAllText($temp, $new, $utf8)
        if ([IO.File]::ReadAllText($file, $utf8) -cne $original) { throw "Hook changed while reading $file" }
        [IO.File]::Replace($temp, $file, "$temp.bak")
        Write-Output "Updated $hook.d/90-sensitive"
    }
    finally {
        if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp }
    }
}
