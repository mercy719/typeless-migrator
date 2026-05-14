#!/usr/bin/env python3
"""
Typeless Migrator — GUI (Flet)

A step-by-step wizard to migrate Typeless account data.
Usage: python3 gui.py
"""

import json
import os
import shutil
import sqlite3
import subprocess
import time
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime
from io import StringIO

import flet as ft

from crypto_utils import DEVICE_CACHE_PATH, get_device_id, reset_device_id
from dictionary import backup_dictionary, import_dictionary

TYPELESS_DIR = os.path.expanduser("~/Library/Application Support/Typeless")
PREF_FILE = os.path.expanduser(
    "~/Library/Preferences/now.typeless.desktop.plist"
)
BACKUP_ROOT = os.path.expanduser("~/Backups/typeless")


# ── Helpers ──────────────────────────────────────────────────


def get_account_info():
    """Read current Typeless account email and user_id."""
    try:
        with open(os.path.join(TYPELESS_DIR, "app-storage.json")) as f:
            data = json.load(f)
        ud = data.get("userData", {})
        return ud.get("email", ""), ud.get("user_id", "")
    except Exception:
        return "", ""


def check_prerequisites():
    """Check all prerequisites and return list of (name, ok, detail)."""
    results = []

    # Python packages
    for pkg, pip_name in [("requests", "requests")]:
        try:
            __import__(pkg)
            results.append((f"Python: {pip_name}", True, "已安装"))
        except ImportError:
            results.append((f"Python: {pip_name}", False, "缺失"))

    # openssl
    if shutil.which("openssl"):
        results.append(("openssl", True, "已安装"))
    else:
        results.append(("openssl", False, "缺失"))

    # sqlite3
    if shutil.which("sqlite3"):
        results.append(("sqlite3", True, "已安装"))
    else:
        results.append(("sqlite3", False, "缺失"))

    # Typeless app
    if os.path.isdir("/Applications/Typeless.app"):
        results.append(("Typeless.app", True, "已安装"))
    else:
        results.append(("Typeless.app", False, "未安装"))

    # Typeless data
    if os.path.isdir(TYPELESS_DIR):
        results.append(("Typeless 数据目录", True, "存在"))
    else:
        results.append(("Typeless 数据目录", False, "不存在"))

    return results


def do_backup_local(log_fn):
    """Backup local data. Returns (backup_dir, record_count, ogg_count, old_email, old_user_id)."""
    timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    dest = os.path.join(BACKUP_ROOT, timestamp)
    os.makedirs(dest, exist_ok=True)

    old_email, old_user_id = get_account_info()

    # Database
    db_src = os.path.join(TYPELESS_DIR, "typeless.db")
    db_dst = os.path.join(dest, "typeless.db")
    record_count = 0
    if os.path.isfile(db_src):
        log_fn("正在备份数据库...")
        subprocess.run(
            ["sqlite3", db_src, f".backup '{db_dst}'"], check=True
        )
        conn = sqlite3.connect(db_dst)
        record_count = conn.execute("SELECT COUNT(*) FROM history").fetchone()[
            0
        ]
        conn.close()
        log_fn(f"  数据库: {record_count} 条记录 ✓")
    else:
        log_fn("  数据库不存在，跳过")

    # Recordings
    rec_src = os.path.join(TYPELESS_DIR, "Recordings")
    rec_dst = os.path.join(dest, "Recordings")
    ogg_count = 0
    if os.path.isdir(rec_src):
        log_fn("正在备份录音...")
        shutil.copytree(rec_src, rec_dst)
        ogg_count = len(
            [f for f in os.listdir(rec_dst) if f.endswith(".ogg")]
        )
        log_fn(f"  录音: {ogg_count} 个文件 ✓")
    else:
        os.makedirs(rec_dst, exist_ok=True)
        log_fn("  没有录音文件，跳过")

    # Config files
    log_fn("正在备份配置文件...")
    for f in [
        "app-settings.json",
        "app-storage.json",
        "app-onboarding.json",
        "user-data.json",
    ]:
        src = os.path.join(TYPELESS_DIR, f)
        if os.path.isfile(src):
            shutil.copy2(src, os.path.join(dest, f))
    if os.path.isfile(PREF_FILE):
        shutil.copy2(PREF_FILE, os.path.join(dest, "now.typeless.desktop.plist"))
    log_fn("  配置文件 ✓")

    # Metadata
    meta = {
        "backup_time": timestamp,
        "source_email": old_email,
        "source_user_id": old_user_id,
        "record_count": record_count,
    }
    with open(os.path.join(dest, "backup-meta.json"), "w") as f:
        json.dump(meta, f, indent=2, ensure_ascii=False)

    return dest, record_count, ogg_count, old_email, old_user_id


def do_backup_dictionary(dest, log_fn):
    """Backup dictionary via API. Returns word count."""
    dict_output = os.path.join(dest, "dictionary_backup.json")
    log_fn("正在通过 API 获取词典...")
    try:
        stdout = StringIO()
        stderr = StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            backup_dictionary(dict_output)

        if os.path.isfile(dict_output):
            with open(dict_output) as f:
                data = json.load(f)
            count = len(data.get("data", {}).get("words", []))
            log_fn(f"  词典: {count} 个词 ✓")
            return count

        log_fn("  词典为空，跳过")
        return 0
    except SystemExit as e:
        log_fn(f"  词典备份失败: {e}")
        return 0
    except Exception as e:
        log_fn(f"  词典备份出错: {e}")
        return 0


def wait_for_device_id(log_fn, timeout=15):
    """Wait for Typeless to regenerate its device ID after a reset."""
    log_fn("等待 Typeless 生成新机器码...")
    for _ in range(timeout):
        if get_device_id() != "UNKNOWN":
            log_fn("  机器码已就绪 ✓")
            return True
        time.sleep(1)

    log_fn("  [WARN] 尚未检测到新机器码，词典导入可能需要稍后重试")
    return False


def log_device_reset_result(result, log_fn):
    if result["removed"]:
        log_fn(f"  机器码已重置 ({len(result['removed'])} 项) ✓")
    else:
        log_fn("  没有找到旧机器码缓存")

    for err in result["errors"]:
        log_fn(f"  [WARN] {err}")


def do_migrate(backup_dir, new_user_id, old_user_id, log_fn):
    """Migrate local data to new account. Returns records updated."""
    # Safety backup
    safety = os.path.join(
        BACKUP_ROOT,
        f"pre-migration_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}",
    )
    os.makedirs(safety, exist_ok=True)
    db_cur = os.path.join(TYPELESS_DIR, "typeless.db")
    if os.path.isfile(db_cur):
        subprocess.run(
            ["sqlite3", db_cur, f".backup '{os.path.join(safety, 'typeless.db')}'"],
            check=False,
        )
    app_storage = os.path.join(TYPELESS_DIR, "app-storage.json")
    if os.path.isfile(app_storage):
        shutil.copy2(app_storage, os.path.join(safety, "app-storage.json"))
    if os.path.isfile(DEVICE_CACHE_PATH):
        shutil.copy2(DEVICE_CACHE_PATH, os.path.join(safety, "device.cache"))
    log_fn("安全备份已创建")

    # Quit Typeless
    log_fn("正在关闭 Typeless...")
    subprocess.run(
        ["osascript", "-e", 'quit app "Typeless"'],
        capture_output=True,
    )
    time.sleep(2)
    subprocess.run(["pkill", "-x", "Typeless"], capture_output=True)
    time.sleep(1)

    # Restore database
    log_fn("正在迁移数据库...")
    backup_db = os.path.join(backup_dir, "typeless.db")
    shutil.copy2(backup_db, db_cur)
    conn = sqlite3.connect(db_cur)
    cur = conn.execute(
        "UPDATE history SET user_id = ? WHERE user_id = ?",
        (new_user_id, old_user_id),
    )
    updated = cur.rowcount
    conn.commit()
    conn.close()
    log_fn(f"  数据库: {updated} 条记录已迁移 ✓")

    # Restore recordings
    log_fn("正在迁移录音...")
    rec_backup = os.path.join(backup_dir, "Recordings")
    rec_dest = os.path.join(TYPELESS_DIR, "Recordings")
    copy_count = 0
    if os.path.isdir(rec_backup):
        os.makedirs(rec_dest, exist_ok=True)
        for fname in os.listdir(rec_backup):
            if fname.endswith(".ogg"):
                dst = os.path.join(rec_dest, fname)
                if not os.path.exists(dst):
                    shutil.copy2(os.path.join(rec_backup, fname), dst)
                    copy_count += 1
    log_fn(f"  录音: {copy_count} 个文件 ✓")

    # Restore settings
    settings = os.path.join(backup_dir, "app-settings.json")
    if os.path.isfile(settings):
        shutil.copy2(settings, os.path.join(TYPELESS_DIR, "app-settings.json"))
        log_fn("  设置已还原 ✓")

    # Reset the device identifier so the new account starts like a fresh device.
    log_fn("正在重置机器码...")
    log_device_reset_result(reset_device_id(), log_fn)

    # Restart Typeless
    if os.environ.get("TYPELESS_SKIP_APP_RESTART") == "1":
        log_fn("Typeless 重启已跳过")
    else:
        subprocess.run(["open", "-a", "Typeless"], capture_output=True)
        log_fn("Typeless 已重新启动")

    return updated


def do_import_dictionary(backup_dir, log_fn):
    """Import dictionary words via API. Returns (success, total)."""
    dict_file = os.path.join(backup_dir, "dictionary_backup.json")
    if not os.path.isfile(dict_file):
        log_fn("没有词典备份文件，跳过")
        return 0, 0

    with open(dict_file) as f:
        data = json.load(f)
    words = data.get("data", {}).get("words", [])
    if not words:
        log_fn("词典为空，跳过")
        return 0, 0

    log_fn(f"正在导入 {len(words)} 个词...")
    time.sleep(3)  # Wait for Typeless to start
    wait_for_device_id(log_fn)

    try:
        stdout = StringIO()
        stderr = StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            import_dictionary(dict_file)

        for line in stdout.getvalue().strip().split("\n"):
            if line.strip():
                log_fn(f"  {line.strip()}")

        return len(words), len(words)
    except SystemExit as e:
        log_fn(f"  部分导入失败: {e}")
        return 0, len(words)
    except Exception as e:
        log_fn(f"  导入出错: {e}")
        return 0, len(words)


# ── GUI ──────────────────────────────────────────────────────

STEP_TITLES = [
    "环境检查",
    "确认旧账号",
    "备份数据",
    "切换账号",
    "迁移数据",
    "完成",
]


def main(page: ft.Page):
    page.title = "Typeless Migrator"
    page.window.width = 720
    page.window.height = 560
    page.theme_mode = ft.ThemeMode.DARK
    page.theme = ft.Theme(
        color_scheme_seed=ft.Colors.BLUE,
        font_family="SF Pro Display, Helvetica Neue, Arial",
    )
    page.padding = 0

    # ── State ──
    current_step = 0
    backup_dir = None
    old_email = ""
    old_user_id = ""
    record_count = 0
    ogg_count = 0
    dict_count = 0

    # ── Step indicator (left sidebar) ──
    step_indicators = []
    for i, title in enumerate(STEP_TITLES):
        step_indicators.append(
            ft.Container(
                content=ft.Row(
                    [
                        ft.Container(
                            content=ft.Text(
                                str(i + 1),
                                size=13,
                                weight=ft.FontWeight.BOLD,
                                color=ft.Colors.WHITE,
                                text_align=ft.TextAlign.CENTER,
                            ),
                            width=28,
                            height=28,
                            border_radius=14,
                            bgcolor=ft.Colors.BLUE if i == 0 else ft.Colors.with_opacity(0.2, ft.Colors.WHITE),
                            alignment=ft.Alignment(0, 0),
                        ),
                        ft.Text(
                            title,
                            size=13,
                            color=ft.Colors.WHITE if i == 0 else ft.Colors.with_opacity(0.5, ft.Colors.WHITE),
                            weight=ft.FontWeight.W_500 if i == 0 else ft.FontWeight.NORMAL,
                        ),
                    ],
                    spacing=10,
                ),
                padding=ft.Padding.symmetric(horizontal=16, vertical=8),
            )
        )

    sidebar = ft.Container(
        content=ft.Column(
            [
                ft.Container(
                    content=ft.Text(
                        "Typeless\nMigrator",
                        size=20,
                        weight=ft.FontWeight.BOLD,
                        color=ft.Colors.WHITE,
                    ),
                    padding=ft.Padding.only(left=16, top=24, bottom=20),
                ),
                ft.Divider(height=1, color=ft.Colors.with_opacity(0.1, ft.Colors.WHITE)),
                ft.Container(height=8),
                *step_indicators,
            ],
            spacing=0,
        ),
        width=180,
        bgcolor=ft.Colors.with_opacity(0.3, ft.Colors.BLACK),
        border=ft.Border.only(right=ft.BorderSide(1, ft.Colors.with_opacity(0.1, ft.Colors.WHITE))),
    )

    def update_sidebar():
        for i, indicator in enumerate(step_indicators):
            row = indicator.content
            circle = row.controls[0]
            label = row.controls[1]
            if i < current_step:
                circle.bgcolor = ft.Colors.GREEN
                circle.content = ft.Icon(ft.Icons.CHECK, size=16, color=ft.Colors.WHITE)
                label.color = ft.Colors.with_opacity(0.7, ft.Colors.WHITE)
                label.weight = ft.FontWeight.NORMAL
            elif i == current_step:
                circle.bgcolor = ft.Colors.BLUE
                circle.content = ft.Text(
                    str(i + 1), size=13, weight=ft.FontWeight.BOLD,
                    color=ft.Colors.WHITE, text_align=ft.TextAlign.CENTER,
                )
                label.color = ft.Colors.WHITE
                label.weight = ft.FontWeight.W_500
            else:
                circle.bgcolor = ft.Colors.with_opacity(0.2, ft.Colors.WHITE)
                circle.content = ft.Text(
                    str(i + 1), size=13, weight=ft.FontWeight.BOLD,
                    color=ft.Colors.WHITE, text_align=ft.TextAlign.CENTER,
                )
                label.color = ft.Colors.with_opacity(0.5, ft.Colors.WHITE)
                label.weight = ft.FontWeight.NORMAL
        page.update()

    # ── Main content area ──
    content_area = ft.Container(expand=True, padding=30)
    log_list = ft.ListView(spacing=4, auto_scroll=True, expand=True)

    def log(msg):
        log_list.controls.append(
            ft.Text(msg, size=13, color=ft.Colors.with_opacity(0.85, ft.Colors.WHITE), selectable=True)
        )
        page.update()

    # ── Step builders ──

    def build_step_0():
        """Environment check."""
        checks = check_prerequisites()
        all_ok = all(ok for _, ok, _ in checks)

        rows = []
        for name, ok, detail in checks:
            rows.append(
                ft.Row(
                    [
                        ft.Icon(
                            ft.Icons.CHECK_CIRCLE if ok else ft.Icons.ERROR,
                            color=ft.Colors.GREEN if ok else ft.Colors.RED,
                            size=20,
                        ),
                        ft.Text(name, size=14, expand=True),
                        ft.Text(detail, size=13, color=ft.Colors.with_opacity(0.5, ft.Colors.WHITE)),
                    ],
                    spacing=10,
                )
            )

        def on_next(_):
            nonlocal current_step
            current_step = 1
            update_sidebar()
            show_step()

        return ft.Column(
            [
                ft.Text("环境检查", size=22, weight=ft.FontWeight.BOLD),
                ft.Container(height=8),
                ft.Text("检查运行迁移所需的依赖项", size=14, color=ft.Colors.with_opacity(0.6, ft.Colors.WHITE)),
                ft.Container(height=20),
                ft.Container(
                    content=ft.Column(rows, spacing=12),
                    padding=20,
                    border_radius=12,
                    bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.WHITE),
                ),
                ft.Container(height=20),
                ft.Row(
                    [
                        ft.Button(
                            "下一步",
                            icon=ft.Icons.ARROW_FORWARD,
                            on_click=on_next,
                            disabled=not all_ok,
                            style=ft.ButtonStyle(
                                bgcolor=ft.Colors.BLUE,
                                color=ft.Colors.WHITE,
                                padding=ft.Padding.symmetric(horizontal=24, vertical=12),
                                shape=ft.RoundedRectangleBorder(radius=8),
                            ),
                        ),
                    ],
                    alignment=ft.MainAxisAlignment.END,
                ),
            ],
            spacing=0,
            expand=True,
        )

    def build_step_1():
        """Confirm old account."""
        email, uid = get_account_info()
        has_account = bool(email and uid)

        def on_next(_):
            nonlocal current_step
            current_step = 2
            update_sidebar()
            show_step()

        def on_back(_):
            nonlocal current_step
            current_step = 0
            update_sidebar()
            show_step()

        account_info = ft.Container(
            content=ft.Column(
                [
                    ft.Row(
                        [
                            ft.Icon(ft.Icons.ACCOUNT_CIRCLE, size=48, color=ft.Colors.BLUE),
                            ft.Column(
                                [
                                    ft.Text(email or "未登录", size=16, weight=ft.FontWeight.W_600),
                                    ft.Text(
                                        f"User ID: {uid[:8]}..." if uid else "请先登录 Typeless",
                                        size=12,
                                        color=ft.Colors.with_opacity(0.5, ft.Colors.WHITE),
                                    ),
                                ],
                                spacing=4,
                            ),
                        ],
                        spacing=16,
                    ),
                ],
            ),
            padding=20,
            border_radius=12,
            bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.WHITE),
        )

        return ft.Column(
            [
                ft.Text("确认旧账号", size=22, weight=ft.FontWeight.BOLD),
                ft.Container(height=8),
                ft.Text(
                    "请确认 Typeless 当前登录的是你要迁移数据的旧账号",
                    size=14,
                    color=ft.Colors.with_opacity(0.6, ft.Colors.WHITE),
                ),
                ft.Container(height=20),
                account_info,
                ft.Container(height=8),
                ft.Text(
                    "⚠️  如果不是旧账号，请先在 Typeless 中登录旧账号",
                    size=13,
                    color=ft.Colors.AMBER,
                ) if not has_account else ft.Container(),
                ft.Container(expand=True),
                ft.Row(
                    [
                        ft.TextButton("返回", on_click=on_back),
                        ft.Button(
                            "确认，开始备份",
                            icon=ft.Icons.ARROW_FORWARD,
                            on_click=on_next,
                            disabled=not has_account,
                            style=ft.ButtonStyle(
                                bgcolor=ft.Colors.BLUE,
                                color=ft.Colors.WHITE,
                                padding=ft.Padding.symmetric(horizontal=24, vertical=12),
                                shape=ft.RoundedRectangleBorder(radius=8),
                            ),
                        ),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
            ],
            spacing=0,
            expand=True,
        )

    def build_step_2():
        """Backup data."""
        nonlocal backup_dir, old_email, old_user_id, record_count, ogg_count, dict_count
        log_list.controls.clear()

        progress = ft.ProgressBar(visible=True, color=ft.Colors.BLUE)
        next_btn = ft.Button(
            "下一步：切换账号",
            icon=ft.Icons.ARROW_FORWARD,
            disabled=True,
            style=ft.ButtonStyle(
                bgcolor=ft.Colors.BLUE,
                color=ft.Colors.WHITE,
                padding=ft.Padding.symmetric(horizontal=24, vertical=12),
                shape=ft.RoundedRectangleBorder(radius=8),
            ),
        )

        def on_next(_):
            nonlocal current_step
            current_step = 3
            update_sidebar()
            show_step()

        next_btn.on_click = on_next

        def run_backup():
            nonlocal backup_dir, old_email, old_user_id, record_count, ogg_count, dict_count
            try:
                backup_dir, record_count, ogg_count, old_email, old_user_id = do_backup_local(log)
                log("")
                dict_count = do_backup_dictionary(backup_dir, log)
                log("")
                log(f"备份完成！位置: {backup_dir}")
                progress.visible = False
                next_btn.disabled = False
                page.update()
            except Exception as e:
                log(f"备份出错: {e}")
                progress.visible = False
                page.update()

        def on_back(_):
            nonlocal current_step
            current_step = 1
            update_sidebar()
            show_step()

        page.run_thread(run_backup)

        return ft.Column(
            [
                ft.Text("备份数据", size=22, weight=ft.FontWeight.BOLD),
                ft.Container(height=8),
                ft.Text(
                    "正在备份本地数据和云端词典...",
                    size=14,
                    color=ft.Colors.with_opacity(0.6, ft.Colors.WHITE),
                ),
                ft.Container(height=12),
                progress,
                ft.Container(height=12),
                ft.Container(
                    content=log_list,
                    expand=True,
                    border_radius=12,
                    bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.WHITE),
                    padding=16,
                ),
                ft.Container(height=12),
                ft.Row(
                    [
                        ft.TextButton("返回", on_click=on_back),
                        next_btn,
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
            ],
            spacing=0,
            expand=True,
        )

    def build_step_3():
        """Switch account — manual step."""

        def on_next(_):
            nonlocal current_step
            new_email, new_uid = get_account_info()
            if not new_uid:
                dlg = ft.AlertDialog(
                    title=ft.Text("未检测到新账号"),
                    content=ft.Text("请先在 Typeless 中登录新账号"),
                )
                page.overlay.append(dlg)
                dlg.open = True
                page.update()
                return
            if new_uid == old_user_id:
                dlg = ft.AlertDialog(
                    title=ft.Text("账号未切换"),
                    content=ft.Text(f"当前仍然是旧账号 ({old_email})，请切换到新账号"),
                )
                page.overlay.append(dlg)
                dlg.open = True
                page.update()
                return
            current_step = 4
            update_sidebar()
            show_step()

        def on_back(_):
            nonlocal current_step
            current_step = 2
            update_sidebar()
            show_step()

        steps = [
            ("1", "打开 Typeless 应用"),
            ("2", "进入设置 → 登出当前账号"),
            ("3", "用新账号登录"),
            ("4", "等 Typeless 加载完成"),
        ]

        return ft.Column(
            [
                ft.Text("切换账号", size=22, weight=ft.FontWeight.BOLD),
                ft.Container(height=8),
                ft.Text(
                    "现在需要你手动在 Typeless 中切换到新账号",
                    size=14,
                    color=ft.Colors.with_opacity(0.6, ft.Colors.WHITE),
                ),
                ft.Container(height=24),
                ft.Container(
                    content=ft.Column(
                        [
                            ft.Row(
                                [
                                    ft.Container(
                                        content=ft.Text(n, size=13, weight=ft.FontWeight.BOLD, color=ft.Colors.WHITE, text_align=ft.TextAlign.CENTER),
                                        width=28, height=28, border_radius=14,
                                        bgcolor=ft.Colors.BLUE,
                                        alignment=ft.Alignment(0, 0),
                                    ),
                                    ft.Text(text, size=14),
                                ],
                                spacing=12,
                            )
                            for n, text in steps
                        ],
                        spacing=16,
                    ),
                    padding=24,
                    border_radius=12,
                    bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.WHITE),
                ),
                ft.Container(height=16),
                ft.Container(
                    content=ft.Text(
                        "提示：新账号可以用另一个邮箱，或用邮箱别名（如 name+2@gmail.com）",
                        size=12,
                        color=ft.Colors.with_opacity(0.5, ft.Colors.WHITE),
                    ),
                    padding=ft.Padding.only(left=4),
                ),
                ft.Container(expand=True),
                ft.Row(
                    [
                        ft.TextButton("返回", on_click=on_back),
                        ft.Button(
                            "已切换，开始迁移",
                            icon=ft.Icons.ARROW_FORWARD,
                            on_click=on_next,
                            style=ft.ButtonStyle(
                                bgcolor=ft.Colors.BLUE,
                                color=ft.Colors.WHITE,
                                padding=ft.Padding.symmetric(horizontal=24, vertical=12),
                                shape=ft.RoundedRectangleBorder(radius=8),
                            ),
                        ),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
            ],
            spacing=0,
            expand=True,
        )

    def build_step_4():
        """Migrate data."""
        log_list.controls.clear()

        progress = ft.ProgressBar(visible=True, color=ft.Colors.BLUE)
        next_btn = ft.Button(
            "查看结果",
            icon=ft.Icons.ARROW_FORWARD,
            disabled=True,
            style=ft.ButtonStyle(
                bgcolor=ft.Colors.GREEN,
                color=ft.Colors.WHITE,
                padding=ft.Padding.symmetric(horizontal=24, vertical=12),
                shape=ft.RoundedRectangleBorder(radius=8),
            ),
        )

        def on_next(_):
            nonlocal current_step
            current_step = 5
            update_sidebar()
            show_step()

        next_btn.on_click = on_next

        def run_migrate():
            new_email, new_user_id = get_account_info()
            log(f"旧账号: {old_email}")
            log(f"新账号: {new_email}")
            log("")

            try:
                updated = do_migrate(backup_dir, new_user_id, old_user_id, log)
                log("")
                do_import_dictionary(backup_dir, log)
                log("")
                log("迁移完成！")
                progress.visible = False
                next_btn.disabled = False
                page.update()
            except Exception as e:
                log(f"迁移出错: {e}")
                progress.visible = False
                page.update()

        page.run_thread(run_migrate)

        return ft.Column(
            [
                ft.Text("迁移数据", size=22, weight=ft.FontWeight.BOLD),
                ft.Container(height=8),
                ft.Text(
                    "正在将数据迁移到新账号...",
                    size=14,
                    color=ft.Colors.with_opacity(0.6, ft.Colors.WHITE),
                ),
                ft.Container(height=12),
                progress,
                ft.Container(height=12),
                ft.Container(
                    content=log_list,
                    expand=True,
                    border_radius=12,
                    bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.WHITE),
                    padding=16,
                ),
                ft.Container(height=12),
                ft.Row(
                    [next_btn],
                    alignment=ft.MainAxisAlignment.END,
                ),
            ],
            spacing=0,
            expand=True,
        )

    def build_step_5():
        """Done!"""
        new_email, _ = get_account_info()

        def on_open_backup(_):
            subprocess.run(["open", backup_dir], capture_output=True)

        def on_close(_):
            page.window.destroy()

        return ft.Column(
            [
                ft.Container(expand=True),
                ft.Column(
                    [
                        ft.Icon(ft.Icons.CHECK_CIRCLE, size=64, color=ft.Colors.GREEN),
                        ft.Container(height=16),
                        ft.Text("迁移完成！", size=26, weight=ft.FontWeight.BOLD, text_align=ft.TextAlign.CENTER),
                        ft.Container(height=24),
                        ft.Container(
                            content=ft.Column(
                                [
                                    ft.Row([ft.Text("旧账号", size=13, color=ft.Colors.with_opacity(0.5, ft.Colors.WHITE), width=80), ft.Text(old_email, size=13)]),
                                    ft.Row([ft.Text("新账号", size=13, color=ft.Colors.with_opacity(0.5, ft.Colors.WHITE), width=80), ft.Text(new_email, size=13)]),
                                    ft.Divider(height=1, color=ft.Colors.with_opacity(0.1, ft.Colors.WHITE)),
                                    ft.Row([ft.Text("历史记录", size=13, color=ft.Colors.with_opacity(0.5, ft.Colors.WHITE), width=80), ft.Text(f"{record_count} 条", size=13)]),
                                    ft.Row([ft.Text("录音文件", size=13, color=ft.Colors.with_opacity(0.5, ft.Colors.WHITE), width=80), ft.Text(f"{ogg_count} 个", size=13)]),
                                    ft.Row([ft.Text("词典", size=13, color=ft.Colors.with_opacity(0.5, ft.Colors.WHITE), width=80), ft.Text(f"{dict_count} 个词", size=13)]),
                                ],
                                spacing=8,
                            ),
                            padding=20,
                            border_radius=12,
                            bgcolor=ft.Colors.with_opacity(0.05, ft.Colors.WHITE),
                            width=360,
                        ),
                        ft.Container(height=8),
                        ft.Text(
                            "打开 Typeless 检查数据是否正常显示",
                            size=13,
                            color=ft.Colors.with_opacity(0.5, ft.Colors.WHITE),
                            text_align=ft.TextAlign.CENTER,
                        ),
                    ],
                    horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                ),
                ft.Container(expand=True),
                ft.Row(
                    [
                        ft.OutlinedButton(
                            "打开备份目录",
                            icon=ft.Icons.FOLDER_OPEN,
                            on_click=on_open_backup,
                            style=ft.ButtonStyle(
                                padding=ft.Padding.symmetric(horizontal=20, vertical=12),
                                shape=ft.RoundedRectangleBorder(radius=8),
                            ),
                        ),
                        ft.Button(
                            "关闭",
                            on_click=on_close,
                            style=ft.ButtonStyle(
                                bgcolor=ft.Colors.BLUE,
                                color=ft.Colors.WHITE,
                                padding=ft.Padding.symmetric(horizontal=24, vertical=12),
                                shape=ft.RoundedRectangleBorder(radius=8),
                            ),
                        ),
                    ],
                    alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                ),
            ],
            spacing=0,
            expand=True,
        )

    step_builders = [build_step_0, build_step_1, build_step_2, build_step_3, build_step_4, build_step_5]

    def show_step():
        content_area.content = step_builders[current_step]()
        page.update()

    # ── Layout ──
    page.add(
        ft.Row(
            [
                sidebar,
                content_area,
            ],
            spacing=0,
            expand=True,
        )
    )

    show_step()


if __name__ == "__main__":
    ft.run(main)
