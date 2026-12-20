$ErrorActionPreference = 'Stop'
$name = 'Navis Vault MCP Index Refresh'
$root = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot '../..')).Path
$python = (Get-Item -LiteralPath (Join-Path $root '.tools/mcp-venv/Scripts/pythonw.exe')).FullName
$worker = (Get-Item -LiteralPath (Join-Path $root 'backend/scripts/refresh_vault_index.py')).FullName
$user = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name
$service = New-Object -ComObject 'Schedule.Service'
$service.Connect()
$folder = $service.GetFolder('\')
$task = $service.NewTask(0)
$task.RegistrationInfo.Description = 'Check the configured private Navis Vault search index every five minutes while signed in. Refresh changed generations only.'
$task.Principal.UserId = $user
$task.Principal.LogonType = 3  # Interactive token, no stored password
$task.Principal.RunLevel = 0  # Least privilege
$task.Settings.StartWhenAvailable = $true
$task.Settings.DisallowStartIfOnBatteries = $false
$task.Settings.StopIfGoingOnBatteries = $false
$task.Settings.MultipleInstances = 2  # Ignore overlapping runs
$task.Settings.ExecutionTimeLimit = 'PT5M'
$task.Settings.WakeToRun = $false
$trigger = $task.Triggers.Create(2)  # Daily, repeating every five minutes
$trigger.StartBoundary = (Get-Date).AddMinutes(1).ToString('yyyy-MM-ddTHH:mm:ss')
$trigger.DaysInterval = 1
$trigger.Repetition.Interval = 'PT5M'
$trigger.Repetition.Duration = 'P1D'
$action = $task.Actions.Create(0)
$action.Path = $python
$action.Arguments = '-I -B "' + $worker + '"'
$action.WorkingDirectory = $root
# TASK_CREATE only. Never modify a pre-existing task.
$folder.RegisterTaskDefinition($name, $task, 2, $user, $null, 3) | Select-Object Name, State, NextRunTime
