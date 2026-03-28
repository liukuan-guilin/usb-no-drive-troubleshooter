# -*- coding: utf-8 -*-
import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText


APP_TITLE = "USB插入有声音但不出盘符排查工具"
ROOT_DIR = Path(__file__).resolve().parent
DEFAULT_OUTPUT_ROOT = ROOT_DIR / "reports"


def is_admin() -> bool:
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin() -> None:
    if getattr(sys, "frozen", False):
        executable = sys.executable
        params = ""
    else:
        executable = sys.executable
        params = f'"{Path(__file__).resolve()}"'

    result = ctypes.windll.shell32.ShellExecuteW(
        None,
        "runas",
        executable,
        params,
        None,
        1,
    )
    if result <= 32:
        raise RuntimeError("无法申请管理员权限。")
    raise SystemExit(0)


def format_bytes(num: int) -> str:
    value = float(num)
    units = ["B", "KB", "MB", "GB", "TB"]
    idx = 0
    while value >= 1024 and idx < len(units) - 1:
        value /= 1024
        idx += 1
    return f"{value:.2f} {units[idx]}"


def run_powershell(script: str) -> str:
    completed = subprocess.run(
        ["powershell.exe", "-NoLogo", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=True,
    )
    return completed.stdout.strip()


def run_powershell_json(script: str):
    output = run_powershell(script)
    if not output:
        return []
    data = json.loads(output)
    if isinstance(data, list):
        return data
    return [data]


def collect_snapshot() -> dict:
    script = r"""
$usbDisks = Get-Disk |
Where-Object { $_.BusType -eq 'USB' -or $_.FriendlyName -match 'USB|Flash|Removable|UFD' } |
Select-Object Number,FriendlyName,BusType,PartitionStyle,OperationalStatus,HealthStatus,IsOffline,IsReadOnly,Size

$diskNumbers = @($usbDisks | Select-Object -ExpandProperty Number)
$usbPartitions = @()
foreach ($n in $diskNumbers) {
    $usbPartitions += Get-Partition -DiskNumber $n -ErrorAction SilentlyContinue |
        Select-Object DiskNumber,PartitionNumber,DriveLetter,Type,Size,Offset
}

$usbVolumes = @()
foreach ($part in $usbPartitions) {
    if ($part.DriveLetter) {
        $vol = Get-Volume -DriveLetter $part.DriveLetter -ErrorAction SilentlyContinue
        if ($vol) {
            $usbVolumes += [pscustomobject]@{
                DiskNumber      = $part.DiskNumber
                PartitionNumber = $part.PartitionNumber
                DriveLetter     = $vol.DriveLetter
                FileSystemLabel = $vol.FileSystemLabel
                FileSystem      = $vol.FileSystem
                HealthStatus    = $vol.HealthStatus
                Size            = $vol.Size
                SizeRemaining   = $vol.SizeRemaining
            }
        }
    }
}

$usbStorageDevices = Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue |
Where-Object {
    ($_.FriendlyName -like '*USB Mass Storage Device*') -or
    ($_.InstanceId -like 'USBSTOR*') -or
    ($_.Class -eq 'DiskDrive' -and $_.InstanceId -like 'USBSTOR*')
} |
Select-Object Class,FriendlyName,Status,Problem,InstanceId

$problemDevices = Get-PnpDevice -PresentOnly -ErrorAction SilentlyContinue |
Where-Object {
    (($_.Class -eq 'USB') -or ($_.Class -eq 'DiskDrive')) -and $_.Status -ne 'OK'
} |
Select-Object Class,FriendlyName,Status,Problem,InstanceId

$shell = Get-Service ShellHWDetection -ErrorAction SilentlyContinue | Select-Object Name,Status,StartType
$plug = Get-Service PlugPlay -ErrorAction SilentlyContinue | Select-Object Name,Status,StartType
$usbstor = Get-ItemProperty 'HKLM:\SYSTEM\CurrentControlSet\Services\USBSTOR' -ErrorAction SilentlyContinue

[pscustomobject]@{
    usb_disks = @($usbDisks)
    usb_partitions = @($usbPartitions)
    usb_volumes = @($usbVolumes)
    usb_storage_devices = @($usbStorageDevices)
    problem_devices = @($problemDevices)
    services = [pscustomobject]@{
        shell = $shell
        plugplay = $plug
        usbstor_start = if ($null -ne $usbstor) { $usbstor.Start } else { $null }
    }
} | ConvertTo-Json -Depth 6 -Compress
"""
    data = run_powershell_json(script)
    return data[0] if data else {}


def analyze_snapshot(snapshot: dict):
    findings = []
    actions = []

    usb_disks = snapshot.get("usb_disks", [])
    usb_partitions = snapshot.get("usb_partitions", [])
    usb_volumes = snapshot.get("usb_volumes", [])
    usb_storage_devices = snapshot.get("usb_storage_devices", [])
    problem_devices = snapshot.get("problem_devices", [])
    services = snapshot.get("services", {}) or {}
    shell = services.get("shell") or {}
    plugplay = services.get("plugplay") or {}
    usbstor_start = services.get("usbstor_start")

    if usbstor_start == 4:
        findings.append("USBSTOR 被禁用了，Windows 可能不会正常挂载 USB 存储设备。")
        actions.append("点击“尝试安全修复”可重新启用 USBSTOR。")

    if shell and shell.get("Status") != "Running":
        findings.append("Shell Hardware Detection 没有运行，可能导致插入U盘后资源管理器没有反应。")
        actions.append("点击“尝试安全修复”可启动 Shell Hardware Detection。")

    if plugplay and plugplay.get("Status") != "Running":
        findings.append("Plug and Play 服务异常，这会影响设备枚举。")
        actions.append("先尝试“尝试安全修复”，如果无效再重启电脑。")

    if not usb_storage_devices and not usb_disks:
        findings.append("Windows 当前没有识别到 USB 存储设备对象。")
        actions.append("先换 USB 口、换线、换电脑测试；如果仍然没有，可能是设备硬件或驱动绑定问题。")

    if usb_storage_devices and not usb_disks:
        findings.append("系统能看到 USB Mass Storage 设备，但还没有形成磁盘对象。")
        actions.append("这更像驱动绑定/枚举问题，先尝试“尝试安全修复”。")

    offline_usb = [d for d in usb_disks if d.get("IsOffline")]
    if offline_usb:
        findings.append("存在处于 Offline 状态的 USB 磁盘。")
        actions.append("“尝试安全修复”会把 Offline 的 USB 磁盘拉回 Online。")

    no_letter_parts = [p for p in usb_partitions if not p.get("DriveLetter")]
    if usb_disks and no_letter_parts:
        findings.append("检测到 USB 分区存在，但没有盘符。")
        actions.append("选中一个没有盘符的分区后，点击“分配盘符”。")

    if usb_disks and not usb_partitions:
        findings.append("USB 磁盘存在，但没有检测到可用分区。")
        actions.append("这更像分区/文件系统问题，不是单纯驱动丢失。")

    if usb_volumes:
        letters = ", ".join(v["DriveLetter"] + ":" for v in usb_volumes if v.get("DriveLetter"))
        findings.append(f"当前已经检测到可用卷：{letters}")
        actions.append("如果资源管理器里仍看不到，先尝试刷新/重开资源管理器，或打开磁盘管理查看。")

    if problem_devices:
        names = []
        for item in problem_devices[:5]:
            friendly = item.get("FriendlyName") or item.get("InstanceId") or "Unknown device"
            problem = item.get("Problem")
            names.append(f"{friendly} (Problem={problem})")
        findings.append("检测到状态异常的 USB/磁盘设备：" + "；".join(names))
        actions.append("先尝试“尝试安全修复”，仍不行时打开设备管理器查看黄色感叹号设备。")

    if not findings:
        findings.append("当前没有发现明显的 USB 驱动/挂载异常。")
        actions.append("如果问题是偶发的，先重插一次，再点“刷新检测”。")

    return findings, actions


def try_safe_fixes(log):
    steps = [
        ("启用 USBSTOR", r"Set-ItemProperty -Path 'HKLM:\SYSTEM\CurrentControlSet\Services\USBSTOR' -Name Start -Value 3"),
        ("启动 ShellHWDetection", r"$svc=Get-Service ShellHWDetection -ErrorAction SilentlyContinue; if($svc -and $svc.Status -ne 'Running'){ Start-Service ShellHWDetection }"),
        ("启动 PlugPlay", r"$svc=Get-Service PlugPlay -ErrorAction SilentlyContinue; if($svc -and $svc.Status -ne 'Running'){ Start-Service PlugPlay }"),
        ("把离线 USB 磁盘置为在线", r"Get-Disk | Where-Object { ($_.BusType -eq 'USB' -or $_.FriendlyName -match 'USB|Flash|Removable|UFD') -and $_.IsOffline } | ForEach-Object { Set-Disk -Number $_.Number -IsOffline $false }"),
        ("刷新存储缓存", r"Update-HostStorageCache"),
    ]

    for title, command in steps:
        log(f"[修复] {title}")
        try:
            run_powershell(command)
        except Exception as exc:
            log(f"[警告] {title} 失败：{exc}")

    external_steps = [
        ("启用自动挂载", ["mountvol", "/E"]),
        ("扫描即插即用设备", ["pnputil", "/scan-devices"]),
    ]

    for title, command in external_steps:
        log(f"[修复] {title}")
        try:
            completed = subprocess.run(
                command,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                check=True,
            )
            if completed.stdout.strip():
                log(completed.stdout.strip())
        except Exception as exc:
            log(f"[警告] {title} 失败：{exc}")


def assign_drive_letter(disk_number: int, partition_number: int):
    script = (
        f"Add-PartitionAccessPath -DiskNumber {disk_number} "
        f"-PartitionNumber {partition_number} -AssignDriveLetter"
    )
    run_powershell(script)


def open_tool(target: str):
    os.startfile(target)


class App:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(APP_TITLE)
        self.root.geometry("1080x780")
        self.root.minsize(980, 720)
        self.queue = queue.Queue()
        self.snapshot = {}
        self.current_output_root = tk.StringVar(value=str(DEFAULT_OUTPUT_ROOT))
        self.status_var = tk.StringVar(value="就绪")
        self._build_ui()
        self.refresh_all()
        self.root.after(150, self._poll_queue)

    def _build_ui(self):
        main = ttk.Frame(self.root, padding=12)
        main.pack(fill="both", expand=True)

        ttk.Label(
            main,
            text="USB插入有声音但不出盘符排查工具",
            font=("Microsoft YaHei UI", 18, "bold"),
        ).pack(anchor="w")

        ttk.Label(
            main,
            text="适用于：插入U盘有提示音，但资源管理器里没有新盘符、没有自动弹出U盘文件夹、或者看起来像系统根本没认出来。",
            wraplength=1020,
        ).pack(anchor="w", pady=(6, 12))

        top_actions = ttk.Frame(main)
        top_actions.pack(fill="x")
        ttk.Button(top_actions, text="刷新检测", command=self.refresh_all).pack(side="left")
        ttk.Button(top_actions, text="尝试安全修复", command=self.run_safe_fixes).pack(side="left", padx=(8, 0))
        ttk.Button(top_actions, text="分配盘符", command=self.assign_selected_partition).pack(side="left", padx=(8, 0))
        ttk.Button(top_actions, text="导出诊断报告", command=self.export_report).pack(side="left", padx=(8, 0))
        ttk.Button(top_actions, text="打开设备管理器", command=lambda: open_tool("devmgmt.msc")).pack(side="left", padx=(8, 0))
        ttk.Button(top_actions, text="打开磁盘管理", command=lambda: open_tool("diskmgmt.msc")).pack(side="left", padx=(8, 0))

        path_row = ttk.Frame(main)
        path_row.pack(fill="x", pady=(12, 0))
        ttk.Label(path_row, text="报告目录：").pack(side="left")
        ttk.Entry(path_row, textvariable=self.current_output_root).pack(side="left", fill="x", expand=True, padx=(6, 6))
        ttk.Button(path_row, text="选择目录", command=self.choose_output_root).pack(side="left")

        upper = ttk.Panedwindow(main, orient="horizontal")
        upper.pack(fill="both", expand=True, pady=(12, 0))

        left = ttk.Frame(upper)
        right = ttk.Frame(upper)
        upper.add(left, weight=1)
        upper.add(right, weight=1)

        disk_box = ttk.LabelFrame(left, text="USB 磁盘", padding=8)
        disk_box.pack(fill="both", expand=True)
        self.disk_tree = ttk.Treeview(
            disk_box,
            columns=("num", "name", "size", "status", "offline"),
            show="headings",
            height=7,
        )
        for key, text, width in [
            ("num", "Disk", 60),
            ("name", "设备名称", 320),
            ("size", "容量", 120),
            ("status", "状态", 120),
            ("offline", "Offline", 80),
        ]:
            self.disk_tree.heading(key, text=text)
            self.disk_tree.column(key, width=width, anchor="center" if key != "name" else "w")
        self.disk_tree.pack(fill="both", expand=True)

        part_box = ttk.LabelFrame(left, text="USB 分区 / 盘符", padding=8)
        part_box.pack(fill="both", expand=True, pady=(12, 0))
        self.partition_tree = ttk.Treeview(
            part_box,
            columns=("disk", "part", "letter", "type", "size"),
            show="headings",
            height=7,
        )
        for key, text, width in [
            ("disk", "Disk", 60),
            ("part", "分区", 60),
            ("letter", "盘符", 70),
            ("type", "类型", 140),
            ("size", "大小", 130),
        ]:
            self.partition_tree.heading(key, text=text)
            self.partition_tree.column(key, width=width, anchor="center")
        self.partition_tree.pack(fill="both", expand=True)

        pnp_box = ttk.LabelFrame(right, text="USB 存储枚举 / 异常设备", padding=8)
        pnp_box.pack(fill="both", expand=True)
        self.pnp_tree = ttk.Treeview(
            pnp_box,
            columns=("class", "name", "status", "problem"),
            show="headings",
            height=8,
        )
        for key, text, width in [
            ("class", "类", 90),
            ("name", "设备", 320),
            ("status", "状态", 90),
            ("problem", "Problem", 80),
        ]:
            self.pnp_tree.heading(key, text=text)
            self.pnp_tree.column(key, width=width, anchor="center" if key != "name" else "w")
        self.pnp_tree.pack(fill="both", expand=True)

        diag_box = ttk.LabelFrame(right, text="诊断结论", padding=8)
        diag_box.pack(fill="both", expand=True, pady=(12, 0))
        self.diag_text = ScrolledText(diag_box, height=10, font=("Microsoft YaHei UI", 10))
        self.diag_text.pack(fill="both", expand=True)
        self.diag_text.configure(state="disabled")

        bottom = ttk.LabelFrame(main, text="运行日志", padding=8)
        bottom.pack(fill="both", expand=True, pady=(12, 0))
        self.log_text = ScrolledText(bottom, height=10, font=("Consolas", 10))
        self.log_text.pack(fill="both", expand=True)
        self.log_text.configure(state="disabled")

        status_row = ttk.Frame(main)
        status_row.pack(fill="x", pady=(10, 0))
        self.progress = ttk.Progressbar(status_row, mode="indeterminate")
        self.progress.pack(fill="x")
        ttk.Label(status_row, textvariable=self.status_var).pack(anchor="w", pady=(6, 0))

    def append_log(self, text: str):
        self.log_text.configure(state="normal")
        self.log_text.insert("end", text + "\n")
        self.log_text.see("end")
        self.log_text.configure(state="disabled")

    def set_diag_text(self, text: str):
        self.diag_text.configure(state="normal")
        self.diag_text.delete("1.0", "end")
        self.diag_text.insert("end", text)
        self.diag_text.configure(state="disabled")

    def choose_output_root(self):
        path = filedialog.askdirectory(initialdir=self.current_output_root.get() or str(ROOT_DIR))
        if path:
            self.current_output_root.set(path)

    def refresh_all(self):
        self.append_log("正在刷新检测...")
        try:
            self.snapshot = collect_snapshot()
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"读取系统状态失败：\n{exc}")
            return

        for tree in (self.disk_tree, self.partition_tree, self.pnp_tree):
            for item in tree.get_children():
                tree.delete(item)

        for disk in self.snapshot.get("usb_disks", []):
            self.disk_tree.insert(
                "",
                "end",
                values=(
                    disk["Number"],
                    disk["FriendlyName"],
                    format_bytes(int(disk["Size"])),
                    disk["OperationalStatus"],
                    "Yes" if disk.get("IsOffline") else "No",
                ),
            )

        for part in self.snapshot.get("usb_partitions", []):
            self.partition_tree.insert(
                "",
                "end",
                values=(
                    part["DiskNumber"],
                    part["PartitionNumber"],
                    (part.get("DriveLetter") or ""),
                    part.get("Type", ""),
                    format_bytes(int(part["Size"])),
                ),
            )

        pnp_rows = list(self.snapshot.get("usb_storage_devices", [])) + list(self.snapshot.get("problem_devices", []))
        seen = set()
        for item in pnp_rows:
            key = item.get("InstanceId")
            if key in seen:
                continue
            seen.add(key)
            self.pnp_tree.insert(
                "",
                "end",
                values=(
                    item.get("Class", ""),
                    item.get("FriendlyName") or item.get("InstanceId") or "",
                    item.get("Status", ""),
                    item.get("Problem", ""),
                ),
            )

        findings, actions = analyze_snapshot(self.snapshot)
        text_lines = ["发现："]
        text_lines.extend([f"- {x}" for x in findings])
        text_lines.append("")
        text_lines.append("建议：")
        text_lines.extend([f"- {x}" for x in actions])
        self.set_diag_text("\n".join(text_lines))
        self.status_var.set("已完成刷新")

    def run_safe_fixes(self):
        confirm = messagebox.askyesno(
            APP_TITLE,
            "将执行安全修复动作：启用 USBSTOR、启动关键服务、启用 automount、扫描设备、刷新存储缓存。\n\n继续吗？",
        )
        if not confirm:
            return

        self.progress.start(10)
        self.status_var.set("正在执行安全修复...")

        def worker():
            try:
                self.queue.put(("log", "开始执行安全修复..."))
                try_safe_fixes(lambda msg: self.queue.put(("log", msg)))
                self.queue.put(("done_fix", "安全修复已执行完成，正在重新刷新检测。"))
            except Exception as exc:
                self.queue.put(("error", str(exc)))

        threading.Thread(target=worker, daemon=True).start()

    def assign_selected_partition(self):
        selection = self.partition_tree.selection()
        if not selection:
            messagebox.showwarning(APP_TITLE, "请先选中一个没有盘符的分区。")
            return
        values = self.partition_tree.item(selection[0], "values")
        disk_number = int(values[0])
        partition_number = int(values[1])
        letter = values[2]
        if letter:
            messagebox.showinfo(APP_TITLE, f"这个分区已经有盘符：{letter}:")
            return

        confirm = messagebox.askyesno(
            APP_TITLE,
            f"要给 Disk {disk_number} / Partition {partition_number} 自动分配盘符吗？",
        )
        if not confirm:
            return
        try:
            assign_drive_letter(disk_number, partition_number)
            self.append_log(f"已为 Disk {disk_number} / Partition {partition_number} 请求分配盘符。")
            self.refresh_all()
        except Exception as exc:
            messagebox.showerror(APP_TITLE, f"分配盘符失败：\n{exc}")

    def export_report(self):
        out_root = Path(self.current_output_root.get()).expanduser()
        out_root.mkdir(parents=True, exist_ok=True)
        report_dir = out_root / f"usb-no-drive-report-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
        report_dir.mkdir(parents=True, exist_ok=True)

        snapshot_path = report_dir / "snapshot.json"
        snapshot_path.write_text(json.dumps(self.snapshot, ensure_ascii=False, indent=2), encoding="utf-8")
        diagnosis_path = report_dir / "diagnosis.txt"
        diagnosis_path.write_text(self.diag_text.get("1.0", "end").strip(), encoding="utf-8")

        messagebox.showinfo(APP_TITLE, f"诊断报告已导出到：\n{report_dir}")
        self.append_log(f"已导出诊断报告：{report_dir}")

    def _poll_queue(self):
        while True:
            try:
                kind, payload = self.queue.get_nowait()
            except queue.Empty:
                break

            if kind == "log":
                self.append_log(payload)
            elif kind == "done_fix":
                self.progress.stop()
                self.status_var.set("安全修复完成")
                self.append_log(payload)
                self.refresh_all()
                messagebox.showinfo(APP_TITLE, payload)
            elif kind == "error":
                self.progress.stop()
                self.status_var.set("修复失败")
                self.append_log("错误：" + payload)
                messagebox.showerror(APP_TITLE, payload)

        self.root.after(150, self._poll_queue)


def main():
    if not is_admin():
        relaunch_as_admin()
    DEFAULT_OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    root = tk.Tk()
    style = ttk.Style(root)
    if "vista" in style.theme_names():
        style.theme_use("vista")
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
