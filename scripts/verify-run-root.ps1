# Shared boundary for installer QA scripts. Caller-supplied directories are
# parents only; this helper owns and may remove exactly the child it creates.
function Assert-SundayVerificationDirectory([string]$Path) {
    $item = Get-Item -LiteralPath $Path -Force
    if ($item -isnot [IO.DirectoryInfo]) { throw "Not a directory: $Path" }
    for ($ancestor = $item; $ancestor; $ancestor = $ancestor.Parent) {
        if ($ancestor.Attributes -band [IO.FileAttributes]::ReparsePoint) {
            throw "Acceptance paths may not traverse a reparse point: $($ancestor.FullName)"
        }
    }
    return $item.FullName
}

function New-SundayVerificationRun([string]$Parent, [string]$Prefix) {
    if (-not $Parent) { $Parent = [IO.Path]::GetTempPath() }
    $base = Assert-SundayVerificationDirectory $Parent
    $id = [guid]::NewGuid().ToString('N')
    $name = "$Prefix-$id"
    $path = Join-Path $base $name
    $null = New-Item -Path $path -ItemType Directory -ErrorAction Stop
    [IO.File]::WriteAllText((Join-Path $path '.sunday-qa-owner'), $id)
    [pscustomobject]@{ Path = $path; Parent = $base; Name = $name; Id = $id }
}

function Remove-SundayVerificationRun($Run) {
    try {
        $path = Assert-SundayVerificationDirectory $Run.Path
        if ([IO.Path]::GetFullPath((Join-Path $Run.Parent $Run.Name)) -ine $path) {
            throw "Unexpected acceptance path: $path"
        }
        $marker = Get-Item -LiteralPath (Join-Path $path '.sunday-qa-owner') -Force
        if ($marker -isnot [IO.FileInfo] -or ($marker.Attributes -band [IO.FileAttributes]::ReparsePoint) -or
            [IO.File]::ReadAllText($marker.FullName) -cne $Run.Id) {
            throw "Missing acceptance ownership marker: $path"
        }
        $dirs = New-Object 'System.Collections.Generic.Stack[string]'
        $dirs.Push($path)
        while ($dirs.Count) {
            foreach ($child in Get-ChildItem -LiteralPath ($dirs.Pop()) -Force) {
                if ($child.Attributes -band [IO.FileAttributes]::ReparsePoint) {
                    throw "Acceptance output contains a reparse point: $($child.FullName)"
                }
                if ($child.PSIsContainer) { $dirs.Push($child.FullName) }
            }
        }
        Remove-Item -LiteralPath $path -Recurse -Force -ErrorAction Stop
    } catch {
        Write-Warning "Verification directory kept: $($_.Exception.Message)"
    }
}

function Get-SundayVerificationProcessTree([System.Diagnostics.Process]$RootProcess) {
    if ($RootProcess.HasExited) { return }
    $rows = @(Get-CimInstance Win32_Process -ErrorAction SilentlyContinue)
    $front = [System.Collections.Generic.Queue[object]]::new()
    $front.Enqueue([pscustomobject]@{ Id = $RootProcess.Id; Started = $RootProcess.StartTime; Process = $RootProcess })
    while ($front.Count) {
        $entry = $front.Dequeue()
        if ($entry.Process.HasExited) { continue }
        $entry.Process
        foreach ($row in $rows) {
            if ($row.ParentProcessId -ne $entry.Id -or $row.ProcessId -eq $entry.Id -or
                $null -eq $row.CreationDate -or $row.CreationDate -lt $entry.Started) { continue }
            $child = Get-Process -Id $row.ProcessId -ErrorAction SilentlyContinue
            try {
                if ($child -and [Math]::Abs(($child.StartTime - $row.CreationDate).TotalSeconds) -lt 1) {
                    $front.Enqueue([pscustomobject]@{ Id = $child.Id; Started = $child.StartTime; Process = $child })
                }
            } catch { }
        }
    }
}
