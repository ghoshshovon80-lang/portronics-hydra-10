# Read-only snapshot of the Hydra 10 receiver's USB/HID/driver state.
# Writes only to .\diagnostics\. Never touches the device.
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$outDir = Join-Path $root 'diagnostics'
New-Item -ItemType Directory -Force -Path $outDir | Out-Null
$stamp = Get-Date -Format 'yyyyMMdd_HHmmss'

$usbIds = Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -like 'USB\VID_3554&PID_FA09*' }
$hidIds = Get-PnpDevice -PresentOnly | Where-Object { $_.InstanceId -like 'HID\VID_3554&PID_FA09*' }

$devices = @()
foreach ($d in @($usbIds + $hidIds)) {
    $props = @{}
    Get-PnpDeviceProperty -InstanceId $d.InstanceId -ErrorAction SilentlyContinue | ForEach-Object {
        $val = $_.Data
        if ($val -is [byte[]]) { $val = ($val | ForEach-Object { $_.ToString('X2') }) -join '' }
        $props[$_.KeyName] = $val
    }
    $devices += [pscustomobject]@{
        InstanceId = $d.InstanceId
        Class      = $d.Class
        Status     = $d.Status
        Friendly   = $d.FriendlyName
        Properties = $props
    }
}

# Signed-driver records for the receiver's USB composite device.
$drivers = Get-CimInstance Win32_PnPSignedDriver |
    Where-Object { $_.DeviceID -like 'USB\VID_3554&PID_FA09*' } |
    Select-Object DeviceID, DeviceName, DriverVersion, DriverDate, DriverProviderName,
                  InfName, IsSigned, Signer, Manufacturer

# Full USB tree for context (identifies hubs/ports and the sibling mouse receiver).
$usbTree = Get-PnpDevice -PresentOnly |
    Where-Object { $_.InstanceId -like 'USB\*' -or $_.InstanceId -like 'HID\*' } |
    Select-Object Class, Status, FriendlyName, InstanceId

$snapshot = [pscustomobject]@{
    CapturedAt        = (Get-Date).ToString('o')
    Computer          = $env:COMPUTERNAME
    OS                = (Get-CimInstance Win32_OperatingSystem | Select-Object Caption, Version, BuildNumber)
    ReceiverPresent   = [bool]$usbIds
    ReceiverDevices   = $devices
    SignedDrivers     = $drivers
    UsbHidTree        = $usbTree
}

$jsonPath = Join-Path $outDir "hardware_snapshot_$stamp.json"
$snapshot | ConvertTo-Json -Depth 8 | Set-Content -Path $jsonPath -Encoding UTF8

# Registry export = configuration snapshot. NOT firmware.
$regPath = Join-Path $outDir "registry_$stamp.reg"
reg export "HKLM\SYSTEM\CurrentControlSet\Enum\USB\VID_3554&PID_FA09" $regPath /y | Out-Null
reg export "HKLM\SYSTEM\CurrentControlSet\Enum\HID\VID_3554&PID_FA09&MI_00" (Join-Path $outDir "registry_mi00_$stamp.reg") /y | Out-Null
reg export "HKLM\SYSTEM\CurrentControlSet\Enum\HID\VID_3554&PID_FA09&MI_01&Col01" (Join-Path $outDir "registry_ff02_$stamp.reg") /y | Out-Null
reg export "HKLM\SYSTEM\CurrentControlSet\Enum\HID\VID_3554&PID_FA09&MI_01&Col06" (Join-Path $outDir "registry_ff04_$stamp.reg") /y | Out-Null

$hash = Get-FileHash -Algorithm SHA256 -Path $jsonPath
"Snapshot: $jsonPath"
"SHA256  : $($hash.Hash)"
"Devices : $($devices.Count) receiver-related nodes; $($drivers.Count) signed-driver records"
