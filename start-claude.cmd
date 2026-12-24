@echo off
setlocal
cd /d "%~dp0"
powershell.exe -NoLogo -NoProfile -Command "$ErrorActionPreference='Stop'; $secret=Read-Host 'Anthropic API key (hidden, paid API; synthetic data only)' -AsSecureString; if (!$secret.Length) { exit 1 }; try { $env:ANTHROPIC_API_KEY=[System.Net.NetworkCredential]::new('', $secret).Password; $env:ARIADNE_PROVIDER='claude'; $env:SOC_MODEL='on'; if (!$env:ARIADNE_CLAUDE_MODEL) { $env:ARIADNE_CLAUDE_MODEL='claude-haiku-5-5' }; Write-Host ('Claude model: '+$env:ARIADNE_CLAUDE_MODEL); & '.\start.cmd'; exit $LASTEXITCODE } finally { Remove-Item Env:\ANTHROPIC_API_KEY -ErrorAction SilentlyContinue; $secret.Dispose() }"
exit /b %errorlevel%
