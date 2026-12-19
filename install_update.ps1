# Executed from the one-file bundle using Windows PowerShell 5.1.
$ErrorActionPreference = 'Stop'
$target = $env:CS1_TARGET
$stage = $env:CS1_STAGE
$candidate = [IO.Path]::Combine($stage, 'update.exe')
$backup = [IO.Path]::Combine($stage, 'previous.exe')
$ready = [IO.Path]::Combine($stage, 'ready')
$editor = [Diagnostics.Process]::GetProcessById([int]$env:CS1_PID)

function Test-EditorFile([string]$path, [string]$hash) {
    $stream = [IO.File]::OpenRead($path)
    $sha = [Security.Cryptography.SHA256]::Create()
    try {
        return [BitConverter]::ToString($sha.ComputeHash($stream)).Replace('-', '') -eq $hash
    } finally {
        $sha.Dispose()
        $stream.Dispose()
    }
}

$version = [Diagnostics.FileVersionInfo]::GetVersionInfo($candidate)
if ($version.ProductName -cne 'Cold Steel I Inventory Editor' -or
    $version.ProductVersion -cne $env:CS1_VERSION -or
    !(Test-EditorFile $candidate $env:CS1_NEW_HASH)) { exit 1 }
[IO.File]::WriteAllText($ready, 'ready')
if ([Console]::ReadLine() -cne 'install') { exit 2 }

$installed = $false
try {
    if (!$editor.WaitForExit(30000)) { throw 'Editor is still open.' }
    # The outer PyInstaller process can hold the EXE until it finishes cleanup.
    $deadline = [DateTime]::UtcNow.AddSeconds(15)
    while ($true) {
        if (!(Test-EditorFile $target $env:CS1_CURRENT_HASH) -or
            !(Test-EditorFile $candidate $env:CS1_NEW_HASH)) { throw 'File changed.' }
        try {
            [IO.File]::Replace($candidate, $target, $backup)
            break
        } catch [IO.IOException], [UnauthorizedAccessException] {
            if ([IO.File]::Exists($backup) -or [DateTime]::UtcNow -ge $deadline) { throw }
            [Threading.Thread]::Sleep(250)
        }
    }
    $installed = $true
    # A concurrent write between the preflight hashes and Replace must not be
    # discarded. Verify what was actually displaced before starting the new EXE.
    if (!(Test-EditorFile $backup $env:CS1_CURRENT_HASH)) { throw 'Unexpected replacement.' }
    $start = [Diagnostics.ProcessStartInfo]::new($target)
    $start.UseShellExecute = $false
    $start.WorkingDirectory = [IO.Path]::GetDirectoryName($target)
    $eventName = 'Local\CS1-Ready-' + [Guid]::NewGuid().ToString('N')
    $started = [Threading.EventWaitHandle]::new($false, 'ManualReset', $eventName)
    $start.EnvironmentVariables['CS1_READY_EVENT'] = $eventName
    # Keep the verified file read-only for other processes until Windows loads it.
    $launchLock = [IO.File]::OpenRead($target)
    try {
        if (!(Test-EditorFile $target $env:CS1_NEW_HASH)) { throw 'Installed file changed.' }
        $next = [Diagnostics.Process]::Start($start)
    } finally {
        $launchLock.Dispose()
    }
    $deadline = [DateTime]::UtcNow.AddSeconds(60)
    while (!$started.WaitOne(250)) {
        if ($next.HasExited -or [DateTime]::UtcNow -ge $deadline) { throw 'Startup failed.' }
    }
} catch {
    try {
        if ([IO.File]::Exists($backup)) {
            if (![IO.File]::Exists($target)) {
                [IO.File]::Move($backup, $target)
            } elseif ($installed -and (!$next -or $next.HasExited) -and (Test-EditorFile $target $env:CS1_NEW_HASH)) {
                [IO.File]::Replace($backup, $target, $candidate)
            }
        }
    } catch {
        # Preserve the backup for manual recovery if Windows blocks rollback.
    }
    $message = 'Update failed. Close other copies of the editor and try again.'
    if ($env:CS1_LANGUAGE -eq 'ru') {
        $message = 'Обновление не удалось. Закройте другие копии редактора и повторите попытку.'
    }
    if ([IO.File]::Exists($backup)) { $message += [Environment]::NewLine + $backup }
    try {
        if (![IO.File]::Exists($backup)) {
            # Rollback also uses Replace. A writer may have changed the target
            # after its hash check, leaving their version in the candidate path.
            if ([IO.File]::Exists($candidate) -and (Test-EditorFile $candidate $env:CS1_NEW_HASH)) {
                [IO.File]::Delete($candidate)
            }
            [IO.File]::Delete($ready)
            if (![IO.File]::Exists($candidate)) { [IO.Directory]::Delete($stage) }
        }
    } catch {
        # A locked download must not suppress the recovery message.
    }
    if ([IO.File]::Exists($candidate)) { $message += [Environment]::NewLine + $candidate }
    Add-Type -AssemblyName System.Windows.Forms
    [void][Windows.Forms.MessageBox]::Show($message, 'Cold Steel I Inventory Editor')
    exit 1
}
# The previous binary is expendable only after a successful restart.
[IO.File]::Delete($backup)
[IO.File]::Delete($ready)
[IO.Directory]::Delete($stage)
