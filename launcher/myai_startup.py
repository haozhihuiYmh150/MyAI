"""Shared startup dialog and GPU policy for the packaged Linux and Windows launchers."""
import argparse
import hashlib
import os
from pathlib import Path
import shutil
import sys
import tempfile


def dflash_context(free_mib, override):
    # Conservative Q8 KV limits, including room for the separate draft context.
    limit = 131072 if free_mib >= 11776 else 65536 if free_mib >= 10240 else 0
    return (override or limit) if override <= limit else 0


def recommend(total_mib, capacity, preference):
    if preference == 'mtp' or not capacity:
        return 'mtp'
    return 'dflash' if preference == 'dflash' or total_mib > 16384 else 'mtp'


def save_workspace(root, path):
    config = root / 'config'
    config.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=config, delete=False, mode='w', encoding='utf-8') as f:
        f.write(str(path) + '\n')
    os.replace(f.name, config / 'workspace')


def cpu_model():
    try:
        if os.name == 'nt':
            import winreg
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                                r'HARDWARE\DESCRIPTION\System\CentralProcessor\0') as key:
                return winreg.QueryValueEx(key, 'ProcessorNameString')[0].strip()
        with open('/proc/cpuinfo', encoding='utf-8', errors='replace') as source:
            for line in source:
                name, _, value = line.partition(':')
                if name.strip() in ('model name', 'Hardware'):
                    return value.strip()
    except OSError:
        pass
    return '未知型号'


def capacity_text(free, total):
    if not total:
        return '未检测到'
    available = f'{free / 1024:.1f}' if free is not None else '未知'
    return f'{available} / {total / 1024:.1f} GiB'


def hardware_rows(args):
    ram_free, ram_total = args.ram_free, args.ram_total
    if sys.platform.startswith('linux'):
        try:
            fields = Path('/proc/meminfo').read_text().splitlines()
            memory = {k: int(v.split()[0]) / 1024 for k, v in (line.split(':', 1) for line in fields)
                      if k in ('MemTotal', 'MemAvailable')}
            ram_free, ram_total = memory.get('MemAvailable'), memory.get('MemTotal')
        except (OSError, ValueError, IndexError):
            pass
    try:
        disk = shutil.disk_usage(args.root)
        storage = capacity_text(disk.free / 2**20, disk.total / 2**20)
    except OSError:
        storage = '未知'
    cpu = f'{cpu_model()} · {os.cpu_count() or 1} 个逻辑核'
    if args.threads:
        cpu += f' · {args.threads} 个推理线程'
    gpu = args.gpu_name or ('NVIDIA' if args.total else '未检测到可用的 NVIDIA 显卡')
    return [('CPU', cpu), ('内存', capacity_text(ram_free, ram_total)),
            ('磁盘（安装位置）', storage), ('GPU', gpu),
            ('显存', capacity_text(args.gpu_free, args.total))]


def dialog(root, initial, mode, capacity, reason, rows):
    import tkinter as tk
    from tkinter import filedialog, ttk

    try:
        window = tk.Tk()
    except tk.TclError:
        return mode
    window.title('启动 MyAI')
    window.resizable(True, False)
    window.columnconfigure(0, weight=1)
    body = ttk.Frame(window, padding=22)
    body.grid(row=1, column=0, sticky='ew')
    body.columnconfigure(0, weight=1)
    workspace = tk.StringVar(value=str(initial))
    choice = tk.StringVar(value=mode)
    error = tk.StringVar()
    result = None

    def browse():
        folder = filedialog.askdirectory(parent=window, initialdir=initial if initial.is_dir() else root)
        if folder:
            workspace.set(folder)
            error.set('')

    def launch():
        nonlocal result
        value = workspace.get().strip()
        if not value or '\n' in value or '\r' in value:
            error.set('请选择工作区。')
            return
        try:
            path = root / Path(value).expanduser()
            if path == root / 'workspace':
                path.mkdir(exist_ok=True)
            if not path.is_dir():
                error.set('目录不存在，请重新选择。')
                return
            save_workspace(root, path)
        except (OSError, RuntimeError, ValueError):
            error.set('无法保存工作区，请检查目录和写入权限。')
            return
        result = choice.get()
        window.destroy()

    hardware = ttk.LabelFrame(window, text='本机配置  ·  容量为可用 / 总量', padding=(12, 8))
    hardware.grid(row=0, column=0, sticky='ew', padx=22, pady=(16, 0))
    hardware.columnconfigure(1, weight=1)
    for i, (name, value) in enumerate(rows):
        ttk.Label(hardware, text=name).grid(row=i, column=0, sticky='w', padx=(0, 14), pady=3)
        ttk.Label(hardware, text=value, wraplength=400).grid(row=i, column=1, sticky='w', pady=3)

    ttk.Label(body, text='工作区').grid(row=0, column=0, sticky='w')
    ttk.Entry(body, textvariable=workspace, width=52).grid(row=1, column=0, sticky='ew', pady=8)
    ttk.Button(body, text='浏览…', command=browse).grid(row=1, column=1, padx=(8, 0))
    ttk.Label(body, text='本次运行模式').grid(row=2, column=0, sticky='w', pady=(12, 6))
    for row, (key, label) in enumerate([('mtp', '标准 · MTP（优先保留上下文）'),
                                        ('dflash', '加速 · DFlash（优先生成速度）')], 3):
        button = ttk.Radiobutton(body, text=label + ('  ·  推荐' if key == mode else ''),
                                 variable=choice, value=key)
        button.grid(row=row, column=0, columnspan=2, sticky='w', pady=3)
        if key == 'dflash' and not capacity:
            button.state(['disabled'])
    note = reason or f'DFlash 上下文：{capacity:,} tokens'
    ttk.Label(body, text=note).grid(row=5, column=0, columnspan=2, sticky='w', pady=8)
    ttk.Label(body, textvariable=error, foreground='#b3261e').grid(row=6, column=0, sticky='w')
    ttk.Button(body, text='启动', command=launch).grid(row=6, column=1)
    window.bind('<Return>', lambda _: launch())
    window.bind('<Escape>', lambda _: window.destroy())
    window.mainloop()
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('root', type=Path)
    parser.add_argument('workspace', type=Path)
    parser.add_argument('draft', type=Path)
    parser.add_argument('digest')
    parser.add_argument('total', type=int)
    parser.add_argument('free', type=int)
    parser.add_argument('context', type=int)
    parser.add_argument('interactive', type=int)
    parser.add_argument('--gpu-name', default='')
    parser.add_argument('--gpu-free', type=int)
    parser.add_argument('--threads', type=int)
    parser.add_argument('--ram-total', type=int)
    parser.add_argument('--ram-free', type=int)
    args = parser.parse_args()
    capacity = dflash_context(args.free, args.context)
    reason = ''
    if args.free < 10240:
        reason = 'DFlash 需要可用的 NVIDIA GPU 和至少 10 GiB 空闲显存。'
    elif not capacity:
        reason = '当前上下文设置超过 DFlash 的显存预算。'
    elif not args.draft.is_file():
        reason = '未找到可选的 DFlash 模型，请将它放在主模型旁。'
    else:
        try:
            with args.draft.open('rb') as f:
                if hashlib.file_digest(f, 'sha256').hexdigest() != args.digest:
                    reason = 'DFlash 模型校验失败。'
        except OSError:
            reason = '无法读取 DFlash 模型。'
    if reason:
        capacity = 0
    mode = recommend(args.total, capacity, os.getenv('MYAI_SPEC_MODE', 'auto'))
    if args.interactive:
        try:
            mode = dialog(args.root, args.workspace, mode, capacity, reason, hardware_rows(args))
        except ImportError:
            pass
    if mode is None:
        return 10
    print(capacity if mode == 'dflash' else 0)
    return 0


if __name__ == '__main__':
    sys.exit(main())
