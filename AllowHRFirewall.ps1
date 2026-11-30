# Run this PowerShell script as Administrator to allow HR clients on the
# Private office LAN to reach the dashboard on TCP port 5000.
$ruleName = 'Attendance Dashboard HR (LAN)'
$existingRule = Get-NetFirewallRule -DisplayName $ruleName -ErrorAction SilentlyContinue

if (-not $existingRule) {
    New-NetFirewallRule `
        -DisplayName $ruleName `
        -Direction Inbound `
        -Action Allow `
        -Protocol TCP `
        -LocalPort 5000 `
        -Profile Private `
        -RemoteAddress LocalSubnet | Out-Null
    Write-Host 'Office LAN access enabled for TCP port 5000.'
} else {
    Write-Host 'The Attendance Dashboard HR firewall rule already exists.'
}

Read-Host 'Press Enter to close'
