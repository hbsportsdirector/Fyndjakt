# Lägger in Fyndjakt i Windows schemaläggare: hel körning varje kväll 21:00 och snabbkörning tre gånger om dagen (08:00, 13:00, 18:00).
# Kör en gång, som vanlig användare:
#   powershell -ExecutionPolicy Bypass -File tools\installera_schema.ps1
# Ta bort igen:
#   Unregister-ScheduledTask -TaskName "Fyndjakt kväll","Fyndjakt snabb" -Confirm:$false
$rot = Split-Path -Parent $PSScriptRoot
$skript = Join-Path $rot "tools\kor_hemma.ps1"
$ps = "$env:SystemRoot\System32\WindowsPowerShell\v1.0\powershell.exe"
$inst = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -ExecutionTimeLimit (New-TimeSpan -Hours 4) -StartWhenAvailable -DontStopOnIdleEnd

$kvall = New-ScheduledTaskAction -Execute $ps -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$skript`"" -WorkingDirectory $rot
Register-ScheduledTask -TaskName "Fyndjakt kväll" -Action $kvall -Trigger (New-ScheduledTaskTrigger -Daily -At 21:00) -Settings $inst -Description "Fyndjakt: hela nattjakten, körs hemma" -Force | Out-Null

# Den gamla timuppgiften (varje timme) tas bort om den finns kvar från en tidigare installation.
Unregister-ScheduledTask -TaskName "Fyndjakt timme" -Confirm:$false -ErrorAction SilentlyContinue

$snabb = New-ScheduledTaskAction -Execute $ps -Argument "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$skript`" -Snabb" -WorkingDirectory $rot
$utl = @("08:00","13:00","18:00") | ForEach-Object { New-ScheduledTaskTrigger -Daily -At $_ }
Register-ScheduledTask -TaskName "Fyndjakt snabb" -Action $snabb -Trigger $utl -Settings $inst -Description "Fyndjakt: Tradera och Myrorna tre gånger om dagen (08, 13, 18)" -Force | Out-Null

Write-Host "Klart. Två uppgifter finns nu i Schemaläggaren: 'Fyndjakt kväll' (21:00) och 'Fyndjakt snabb' (08:00, 13:00, 18:00)."
Write-Host "Prova direkt:  Start-ScheduledTask -TaskName 'Fyndjakt snabb'   – och läs data\hemma.log."
