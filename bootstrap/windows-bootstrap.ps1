# windows-bootstrap.ps1 — install Windows-side prerequisites for the terminal-stack
# Idempotent: re-run safely. Each install runs only if winget reports the package not installed.
# Pass -WhatIf to dry-run.
# See ../INSTALL.md § Scripted for context.

[CmdletBinding(SupportsShouldProcess)]
param(
    # The clone to run from. install.ps1 passes it; the default is what the
    # script used to derive inline further down, so a direct `.\windows-bootstrap.ps1`
    # still works. It was previously read but never assigned, and
    # `Join-Path -Path $null` is terminating -- the whole install died here.
    [string]$SourceDir = (Split-Path -Parent $PSScriptRoot),
    [switch]$IncludeOptional
)

$ErrorActionPreference = 'Stop'

# Config store + app catalog + wizard prompts (Save-TsConfig, $TsWingetIds,
# Read-TsChoice, Read-TsMulti, Read-TsLeader/Theme/Terminals/Apps, etc.).
. (Join-Path $PSScriptRoot '_config.ps1')

# Packages that didn't install, reported together at the end. A Write-Warning
# mid-run scrolls past and gets missed — a WezTerm nightly failure did exactly
# that in the field, and the install looked clean.
$script:TsFailedPackages = @()

function Install-WingetPackage {
    param([Parameter(Mandatory)][string]$Id, [string]$Because)
    if (-not $PSCmdlet.ShouldProcess($Id, 'winget install')) { return $true }
    Write-Host "==> winget install $Id"
    $out = & winget install --id $Id --exact --silent --accept-source-agreements --accept-package-agreements 2>&1
    $out | Select-Object -Last 3
    if ($LASTEXITCODE -eq 0 -or $LASTEXITCODE -eq -1978335189) {
        # -1978335189 = APPINSTALLER_CLI_ERROR_UPDATE_NOT_APPLICABLE (already at latest)
        return $true
    }
    $reason = if ($out -match 'hash does not match') { 'installer hash mismatch (stale manifest)' }
              else { "winget exit code $LASTEXITCODE" }
    Write-Warning "winget install $Id failed: $reason"
    $script:TsFailedPackages += [pscustomobject]@{ Id = $Id; Reason = $reason; Because = $Because }
    return $false
}

# Install-TsTerminals lives in bootstrap/_config.ps1 (dot-sourced above) so
# `tstack config wizard` can call it too; it uses Install-WingetPackage when that is
# in scope, so this script keeps its end-of-run failure report. Nightly's winget
# manifest pins a hash its moving URL outgrows, so a failed winget nightly falls
# back to upstream's GitHub installer, and a failed channel switch puts the
# removed channel back: docs/decisions.md § "Why the WezTerm channel is a question".

function Test-WingetAvailable {
    try {
        & winget --version | Out-Null
        return $true
    } catch {
        return $false
    }
}

# Preflight
if (-not (Test-WingetAvailable)) {
    throw "winget not available. Install App Installer from the Microsoft Store, then re-run."
}

if ($PSVersionTable.PSVersion.Major -lt 7) {
    Write-Warning "Running under PowerShell $($PSVersionTable.PSVersion). PowerShell 7+ is recommended. Continuing anyway."
}

Write-Host '==> Terminal stack Windows bootstrap'
Write-Host '    Detected: ' -NoNewline
Write-Host "PowerShell $($PSVersionTable.PSVersion); user $env:USERNAME"

# ── Wizard ──────────────────────────────────────────────────────────────────────
# Every answer is collected first and shown for review before anything is
# installed or written, so a mis-typed choice costs a keystroke instead of a
# re-run. Env vars (TS_LEADER / TS_THEME / TS_WEZTERM / TS_WEZ_MUX /
# TS_WEZ_RESTORE / TS_APPS / TS_CC_TTS / WORKSPACE_DIR) still skip their prompt
# individually.
# The questionnaire, its review and its edit loop are all tstack/wizard/, shared
# with the bash bootstraps. Show-TsWizardReview lived here and is gone with them:
# a second review is a second place for "edit" to behave differently from the
# other three installers, which is how the PowerShell one ended up with a
# `switch` whose `continue` bound to the switch rather than the loop.

# The questionnaire is tstack/wizard/, shared with the bash bootstraps. It runs
# its own review and edit loop, so the one that used to be here is gone with the
# prompts -- keeping a second one would be a second place for "edit" to behave
# differently from the other three installers.
#
# Exit 3 is "the user quit at the review".
# Windows always has a GUI to configure, so the terminal question is always
# asked here -- unlike the POSIX bootstraps, which skip it on a headless host.
$askTerminals = $true
$pythonExe  = Get-TsPython
if (-not $pythonExe) {
    throw 'Python 3.10+ is required to run the install questionnaire. winget install Python.Python.3.13'
}
# Invoke-TsWizard in _config.ps1 is the ONE runner; this file used to carry a
# hand-inlined copy of it, which is how it came to reference a $SourceDir that
# nothing assigned. -ExitCode is what lets this caller keep telling "quit"
# (rc 3) apart from "failed", which a bare $null return cannot express.
$wizardRc = 0
$wizard = Invoke-TsWizard -SourceDir $SourceDir -AskTerminals:$askTerminals -ExitCode ([ref]$wizardRc)
# `exit 3`, not `return`: this script runs under `& $bootstrap` from install.ps1,
# and a bare return left $LASTEXITCODE unset, so the installer carried on into
# the profile sync after "nothing was installed or changed". exit from a script
# invoked with & ends only the script and sets $LASTEXITCODE for the caller.
if ($wizardRc -eq 3) { Write-Host '==> quit - nothing was installed or changed.'; exit 3 }
if (-not $wizard) { throw "The install questionnaire failed (exit $wizardRc)." }

# The workspace root is NOT a wizard question -- it has no bash twin, and
# Read-TsWorkspaceDir stayed in _config.ps1 when the prompts moved. Asked here so
# the answer exists; reading it off $wizard would have been $null, and
# Save-TsWorkspaceOverride would have persisted an empty WORKSPACE_DIR.
$wizardWorkspace = Read-TsWorkspaceDir

$leaderChord  = $wizard.Leader
$themeMode    = $wizard.Theme
$selectedApps = @($wizard.Apps)
$ccTtsChoice  = $wizard.CcTts
$ccTts        = Set-CcTtsWizardChoice -Choice $ccTtsChoice -Message $wizard.CcTtsMessage -Daemon $wizard.CcTtsDaemon
Write-Host ''
Write-Host "==> Config: leader=$leaderChord theme=$themeMode terminals=$(if ($wizard.Terminals) { $wizard.Terminals -join ',' } else { 'none' }) wez-mux=$($wizard.WezMux) wez-restore=$($wizard.WezRestore) cc-tts=$ccTtsChoice headroom=$($wizard.Headroom) caveman=$($wizard.Caveman) agentmemory=$($wizard.Agentmemory)"

# Every Save-TsConfig below uses this one set. It was three hand-copied 300-char
# lines, which is how -TmuxPrefix and -AtuinEnabled came to be missing from all
# three: the wizard asks for both and Windows threw both answers away.
$saveArgs = @{
    LeaderChord        = $leaderChord
    ThemeMode          = $themeMode
    Apps               = $selectedApps
    WeztermMux         = $wizard.WezMux
    WeztermRestore     = $wizard.WezRestore
    CcTts              = $ccTts
    HeadroomEnabled    = $wizard.Headroom
    HeadroomCursorMode = $wizard.HeadroomCursor
    CavemanEnabled     = $wizard.Caveman
    StarshipPreset     = $wizard.StarshipPreset
    HerdrConfig        = $wizard.Herdr
}
# MemoryBackend and its DERIVED AgentmemoryEnabled are deliberately NOT in that
# splat. Save-TsConfig writes keys and nothing else; only Set-TsMemoryBackend
# also rewrites headroom's COMPOSE_FILE, and that file is what carries the
# `--memory` flag the overlay exists for. Splatting them here saved the setting
# and left the overlay unselected -- a proxy that looks wired and remembers
# nothing. Save-TsConfig carries a stored value forward on the strength of
# $PSBoundParameters.ContainsKey, so the later @saveArgs calls preserve what this
# writes rather than reverting it.
Set-TsMemoryBackend $wizard.MemoryBackend
# Added only when the wizard actually produced one. Save-TsConfig carries a
# stored value forward on the strength of $PSBoundParameters.ContainsKey, so
# passing an empty string here would RESET the prefix a WSL side had configured
# -- and AtuinEnabled is [ValidateSet('on','off')], which an empty string fails.
if ($wizard.Tmux)  { $saveArgs.TmuxPrefix   = $wizard.Tmux }
if ($wizard.Atuin) { $saveArgs.AtuinEnabled = $wizard.Atuin }
# SSH server choices. Each only when the wizard produced it, for the reason above:
# an empty string fails the ValidateSet and would reset a saved value.
foreach ($pair in @(@('SshServer','SshServer'), @('SshTargets','SshTargets'),
        @('SshWindowsPort','SshWindowsPort'), @('SshWslPort','SshWslPort'),
        @('SshPasswordAuth','SshPasswordAuth'), @('SshScope','SshScope'),
        @('SshAgentBridge','SshAgentBridge'))) {
    if ($wizard.($pair[0])) { $saveArgs[$pair[1]] = $wizard.($pair[0]) }
}

# Required packages (always installed; not part of the picker). Terminal
# emulators are NOT here — they are a wizard choice, see Read-TsTerminals.
$requiredPackages = @(
    'Starship.Starship',                # Shell prompt
    'twpayne.chezmoi'                   # Dotfile manager (used to apply this repo)
)
foreach ($pkg in $requiredPackages) { Install-WingetPackage -Id $pkg -Because 'required' | Out-Null }
# The Nerd Font comes from upstream's latest release, not winget, whose
# DEVCOM.JetBrainsMonoNerdFont was stuck at 3.3.0 (Install-TsNerdFont).
if ($PSCmdlet.ShouldProcess('JetBrainsMono Nerd Font', 'install per user')) { Install-TsNerdFont }

Install-TsTerminals -Selected $wizard.Terminals

# Selected toggleable apps (catalog id -> winget id). Uses Install-WingetPackage
# rather than Install-TsApps so a failure lands in the end-of-run report — which
# is also why the two non-winget routes below are repeated here rather than
# delegated: skip either one and the tools it owns are silently never installed.
foreach ($id in $selectedApps) {
    if (Test-TsAppIsAi $id) { continue }      # not winget packages; handled below
    if (Test-TsAppIsPy $id) { continue }      # PyPI, not winget; handled below
    if (Test-TsAppIsHerdr $id) { continue }   # herdr.dev's own installer; handled below
    # herdr-app: herdr.dev's app installer, below. orca/t3code are winget ids.
    if ((Test-TsAppIsDesktop $id) -and -not $script:TsWingetIds.ContainsKey($id)) { continue }
    if ($script:TsWingetIds.ContainsKey($id)) {
        Install-WingetPackage -Id $script:TsWingetIds[$id] -Because $id | Out-Null
    } else {
        Write-Host "==> ${id}: no Windows package available; skipped"
    }
}
# Python tools before the agent CLIs: `python` and `uv` are winget entries above,
# and Install-TsPyTool prefers uv. Refresh PATH so one installed moments ago is
# visible to this process.
if (@($selectedApps | Where-Object { Test-TsAppIsPy $_ }).Count) {
    Update-TsSessionPath
    foreach ($id in $selectedApps) { if (Test-TsAppIsPy $id) { Install-TsPyTool $id } }
}
foreach ($id in $selectedApps) { if (Test-TsAppIsAi $id) { Install-TsAiCli $id } }
foreach ($id in $selectedApps) { if (Test-TsAppIsHerdr $id) { Install-TsHerdr } }
foreach ($id in $selectedApps) { if (Test-TsAppIsDesktop $id) { Install-TsDesktopApp $id } }
Update-TsSessionPath
Show-TsInstalledApps $selectedApps

# Save the chosen config to %LOCALAPPDATA%\terminal-stack\config.json — read by
# sync-windows.ps1 (and the WSL hook's mirror) to render the Windows .tmpl files.
if ($PSCmdlet.ShouldProcess('terminal-stack config.json', 'save config')) {
    Save-TsConfig @saveArgs | Out-Null
    Export-CcTtsJson
    Write-Host "==> Saved config to $(Get-TsConfigPath)"
    if ($wizard.CcTts -eq 'on') {
        $installerArgs = if ($wizard.CcTtsDaemon -eq 'on') { @() } `
            else { @('-NoStart', '-NoAutostart') }
        if (Invoke-TsCcTtsDaemonInstaller $installerArgs) {
            $ccTts.daemon.enabled = ($wizard.CcTtsDaemon -eq 'on')
            Save-TsConfig @saveArgs | Out-Null
            Export-CcTtsJson
        } else {
            Write-Warning 'TTS executable build failed; voice hooks were not enabled.'
            $ccTts.enabled = $false
            $ccTts.daemon.enabled = $false
            Save-TsConfig @saveArgs | Out-Null
            Export-CcTtsJson
        }
    }
}

if (-not $WhatIfPreference) {
    # One implementation on every platform: tstack/commands/agents.py, run
    # through the same entry point the `tstack agents` shim uses.
    $agentsEntry = Join-Path $SourceDir 'tstack\main.py'
    $agentsPython = $pythonExe
    if ($agentsPython -and (Test-Path -LiteralPath $agentsEntry)) {
        # The SERVICES half, BEFORE the agent wiring. `bootstrap` needs no engine
        # and no network: it seeds services\stacks\*\.env and generates
        # HEADROOM_PROXY_TOKEN, without which headroom's compose does not parse
        # and every `agents headroom` step below reports "proxy token
        # unavailable". `up` pulls gigabytes, so it runs only when asked.
        Invoke-TsServicesWizard -SourceDir $SourceDir -Services $wizard.Services `
            -Python $agentsPython -Entry $agentsEntry
        if ($wizard.Headroom -eq 'on') { & $agentsPython $agentsEntry agents headroom on $wizard.HeadroomCursor | Out-Host }
        if ($wizard.Caveman -eq 'on') { & $agentsPython $agentsEntry agents caveman on | Out-Host }
        if ($wizard.Agentmemory -eq 'on') { & $agentsPython $agentsEntry agents agentmemory on | Out-Host }
        # SSH server: keys are picked here, interactively, and the Windows half is
        # applied with one UAC prompt. Not piped: it asks questions. Never fatal.
        if ($wizard.SshServer -eq 'on') {
            & $agentsPython $agentsEntry ssh setup --from-wizard
            if ($LASTEXITCODE -ne 0) { Write-Warning 'SSH setup did not finish; re-run: tstack ssh setup' }
        }
    } else {
        Write-Warning 'python3 not found; skipped the coding-agent wiring. Re-run: tstack config agents <tool> repair'
    }
}

# Git include — stack aliases + delta config. The included file lands at
# %USERPROFILE%\.config\git\terminal-stack.gitconfig via sync-windows.ps1
# (which runs after this bootstrap); git silently skips missing includes,
# so ordering is safe. Forward slashes: git accepts them on Windows and they
# survive .gitconfig escaping.
$gitInclude = ($env:USERPROFILE -replace '\\', '/') + '/.config/git/terminal-stack.gitconfig'
$existingIncludes = & git config --global --get-all include.path 2>$null
if ($existingIncludes -match 'terminal-stack\.gitconfig') {
    Write-Host '==> git include.path already set'
} elseif ($PSCmdlet.ShouldProcess($gitInclude, 'git config --global --add include.path')) {
    Write-Host "==> Adding git include.path -> $gitInclude"
    & git config --global --add include.path $gitInclude
}

# Persist the workspace answer ONLY when it differs from the autodetect
# (Get-TsWorkspace in $PROFILE covers the detected case). Save-TsWorkspaceOverride
# lives in _config.ps1 so `tstack config wizard` persists the answer the same way.
if ($PSCmdlet.ShouldProcess('Documents\PowerShell\profile.local.ps1', "persist WORKSPACE_DIR=$wizardWorkspace")) {
    Save-TsWorkspaceOverride $wizardWorkspace
}

Write-Host ''
if ($script:TsFailedPackages.Count) {
    Write-Host "==> $($script:TsFailedPackages.Count) package(s) did not install:"
    foreach ($f in $script:TsFailedPackages) {
        Write-Host ("    {0}  ({1}) — {2}" -f $f.Id, $f.Because, $f.Reason)
        Write-Host ("      retry: winget install --id {0} --exact" -f $f.Id)
    }
    Write-Host '    Everything else was configured; re-run this bootstrap once they install.'
    Write-Host ''
}
Write-Host '==> Windows bootstrap done.'
Write-Host '    Next: run bootstrap\wsl-bootstrap.sh inside WSL Ubuntu, then chezmoi apply.'
Write-Host '    See INSTALL.md § Scripted for the full sequence.'
