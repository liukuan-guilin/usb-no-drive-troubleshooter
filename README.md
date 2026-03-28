# USB No-Drive Troubleshooter

[中文说明](README.zh-CN.md) | English

This project is for a specific Windows USB problem:

- you hear the USB insertion sound
- but no new drive letter appears
- File Explorer does not open the USB drive
- Windows seems to react, but the USB storage still does not show up as a usable disk/folder

It is designed for non-technical users who need a guided troubleshooting tool, not just command-line notes.

## When This Project Applies

Use this project if your symptom looks like this:

- the USB device makes the normal connect sound
- but there is no new disk in File Explorer
- and sometimes Disk Management also does not show a normal USB volume

Do not use this project as the first choice if:

- Windows asks to format the USB drive
- files were hidden by malware
- folders became shortcuts
- file names are garbled after the files reappear

Those cases belong to the companion project:

- [usb-format-prompt-repair-tool](https://github.com/liukuan-guilin/usb-format-prompt-repair-tool)

## Symptom Routing Chart

```mermaid
flowchart TD
    A["What do you see after plugging in the USB drive?"] --> B{"Windows asks to format?"}
    B -- "Yes" --> C["Use the format-prompt repair toolkit"]
    B -- "No" --> D{"Files are hidden or replaced by shortcuts?"}
    D -- "Yes" --> E["Use the hidden-file recovery toolkit"]
    D -- "No" --> F{"You hear the connect sound but no drive letter appears?"}
    F -- "Yes" --> G["Use this USB No-Drive Troubleshooter"]
    F -- "No" --> H["Check other filesystem or hardware problems"]
```

## What This Tool Checks

The desktop tool checks:

- whether Windows sees any USB storage device at all
- whether a USB disk object exists
- whether the disk is offline
- whether partitions exist but have no drive letter
- whether `USBSTOR` has been disabled
- whether `ShellHWDetection` or `PlugPlay` is not running
- whether there are USB or disk devices with error states

## Common Root Causes

People often describe this as "the USB driver was eaten by malware", but on Windows the real cause is usually one of these:

- `USBSTOR` was disabled by malware or a bad cleanup/optimization tool
- `ShellHWDetection` stopped, so Explorer no longer reacts correctly after insertion
- `PlugPlay` or device enumeration is unhealthy, so Windows makes the connect sound but never exposes a usable disk object
- the USB disk was detected but left `Offline`
- the partition still exists but lost its drive letter
- the device, port, cable, power, or USB hub has a hardware-side problem

This tool breaks those possibilities into beginner-friendly checks and tries only the safer repair steps first.

## What The Safe Fix Button Does

The built-in safe fix action can:

- re-enable `USBSTOR` if it was disabled
- start `ShellHWDetection`
- start `PlugPlay` if needed
- bring offline USB disks back online
- enable automount
- trigger a device rescan
- refresh the storage cache

It does **not** format the USB drive.

## Desktop Tool

The main executable is:

- [dist/UsbNoDriveTroubleshooter.exe](dist/UsbNoDriveTroubleshooter.exe)

What it provides:

- a GUI instead of a terminal
- USB disk / partition / PnP device views
- diagnosis summary for beginners
- a safe repair button
- a drive-letter assignment button when a partition exists but no letter is assigned
- report export
- quick buttons for Device Manager and Disk Management

The executable requests administrator rights automatically.

If you want to rebuild it later, you can also run:

- `scripts/Build-UsbNoDriveTroubleshooter.ps1`

## How To Use

1. Open `UsbNoDriveTroubleshooter.exe`
2. Click `Refresh`
3. Read the diagnosis panel
4. If recommended, click `Try Safe Fixes`
5. Refresh again and see whether a drive letter appears
6. If a partition exists without a drive letter, select it and click `Assign Drive Letter`
7. Export a report if you need to share the diagnosis with someone else

## Troubleshooting Flow

```mermaid
flowchart TD
    A["Plug in USB drive and hear the connect sound"] --> B["Open UsbNoDriveTroubleshooter.exe"]
    B --> C["Refresh detection"]
    C --> D{"USB storage device found?"}
    D -- "No" --> E["Likely port/cable/device or driver-binding issue"]
    D -- "Yes" --> F{"USB disk object found?"}
    F -- "No" --> G["Likely USBSTOR or enumeration problem<br/>Try Safe Fixes"]
    F -- "Yes" --> H{"Partition exists?"}
    H -- "No" --> I["This is more like partition/filesystem damage"]
    H -- "Yes" --> J{"Drive letter exists?"}
    J -- "No" --> K["Assign drive letter"]
    J -- "Yes" --> L["Drive should be visible in Explorer or Disk Management"]
```
