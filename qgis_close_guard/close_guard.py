# -*- coding: utf-8 -*-
"""关闭守护（Close Guard）。

点击 QGIS 主窗口关闭按钮时接管退出流程：
1. 有未保存修改时提示「保存并退出 / 强制退出 / 取消」；
2. 确认退出后先派出独立外部进程（taskkill /F /T 清理整个进程树），
   再 os._exit 立即终止主进程。

这样完全绕开 QGIS 自身的退出序列（QSettings 保存、插件卸载），
避免「点击关闭后卡死」。
"""

import os
import subprocess

from qgis.PyQt.QtCore import QObject, QEvent, QTimer, QSettings
from qgis.PyQt.QtWidgets import QMessageBox
try:
    from qgis.PyQt.QtWidgets import QAction
except ImportError:  # PyQt6
    from qgis.PyQt.QtGui import QAction

from qgis.core import QgsProject

# ---------- PyQt5 / PyQt6 兼容 ----------
try:
    CLOSE_EVT = QEvent.Type.Close
except AttributeError:
    CLOSE_EVT = QEvent.Close

try:
    ROLE_ACCEPT = QMessageBox.ButtonRole.AcceptRole
    ROLE_DESTRUCTIVE = QMessageBox.ButtonRole.DestructiveRole
    ROLE_REJECT = QMessageBox.ButtonRole.RejectRole
except AttributeError:
    ROLE_ACCEPT = QMessageBox.AcceptRole
    ROLE_DESTRUCTIVE = QMessageBox.DestructiveRole
    ROLE_REJECT = QMessageBox.RejectRole

CFG_ORG = "Juines"
CFG_APP = "CloseGuard"
MENU_NAME = "关闭守护"


def _exec(dlg):
    """兼容 PyQt5 的 exec_() 与 PyQt6 的 exec()。"""
    try:
        return dlg.exec_()
    except AttributeError:
        return dlg.exec()


def _ask_yes_no(parent, title, text, default_no=True):
    mb = QMessageBox(parent)
    mb.setWindowTitle(title)
    mb.setText(text)
    b_yes = mb.addButton("是", ROLE_ACCEPT)
    b_no = mb.addButton("否", ROLE_REJECT)
    mb.setDefaultButton(b_no if default_no else b_yes)
    _exec(mb)
    return mb.clickedButton() is b_yes


class CloseFilter(QObject):
    """主窗口关闭事件拦截器。"""

    def __init__(self, plugin):
        super(CloseFilter, self).__init__(plugin.mw)
        self.plugin = plugin

    def eventFilter(self, obj, event):
        if obj is self.plugin.mw and event.type() == CLOSE_EVT:
            if self.plugin.bypass_close:
                return False          # 放行（走正常关闭）
            event.ignore()            # 吞掉关闭事件，由插件接管
            QTimer.singleShot(0, self.plugin.handle_close_request)
            return True
        return False


class CloseGuardPlugin(object):

    def __init__(self, iface):
        self.iface = iface
        self.mw = None
        self.filter_ = None
        self.settings = QSettings(CFG_ORG, CFG_APP)
        self.bypass_close = False
        self._handling = False
        self.act_exit = None
        self.act_settings = None

    # ---------- 插件生命周期 ----------
    def initGui(self):
        self.mw = self.iface.mainWindow()
        self.filter_ = CloseFilter(self)
        self.mw.installEventFilter(self.filter_)

        self.act_exit = QAction("立即强制退出", self.mw)
        self.act_exit.triggered.connect(self.on_menu_exit)
        self.iface.addPluginToMenu(MENU_NAME, self.act_exit)

        self.act_settings = QAction("设置…", self.mw)
        self.act_settings.triggered.connect(self.show_settings)
        self.iface.addPluginToMenu(MENU_NAME, self.act_settings)

    def unload(self):
        try:
            if self.act_exit is not None:
                self.iface.removePluginMenu(MENU_NAME, self.act_exit)
            if self.act_settings is not None:
                self.iface.removePluginMenu(MENU_NAME, self.act_settings)
        except Exception:
            pass
        if self.mw is not None and self.filter_ is not None:
            self.mw.removeEventFilter(self.filter_)
            self.filter_ = None

    # ---------- 关闭接管 ----------
    def handle_close_request(self):
        if self.bypass_close or self._handling:
            return
        self._handling = True
        try:
            prompt = self.settings.value("prompt_save", True, type=bool)
            proj = QgsProject.instance()
            dirty = bool(proj is not None and proj.isDirty())

            if not (prompt and dirty):
                self.force_exit_now()
                return

            mb = QMessageBox(self.mw)
            mb.setWindowTitle("关闭 QGIS")
            mb.setText("项目有未保存的修改。")
            mb.setInformativeText(
                "「保存并退出」：先保存项目，再强制结束 QGIS；\n"
                "「强制退出」：直接结束全部相关进程，未保存内容将丢失。"
            )
            b_save = mb.addButton("保存并退出", ROLE_ACCEPT)
            b_discard = mb.addButton("强制退出", ROLE_DESTRUCTIVE)
            b_cancel = mb.addButton("取消", ROLE_REJECT)
            mb.setDefaultButton(b_save)
            _exec(mb)
            clicked = mb.clickedButton()

            if clicked is b_cancel or clicked is None:
                return
            if clicked is b_save:
                ok = False
                try:
                    ok = bool(proj.write())
                except Exception:
                    ok = False
                if not ok:
                    retry = _ask_yes_no(
                        self.mw, "关闭守护",
                        "项目保存失败（可能尚未指定保存路径）。\n"
                        "仍要强制退出吗？未保存内容将丢失。",
                    )
                    if not retry:
                        return
            self.force_exit_now()
        finally:
            if not self.bypass_close:
                self._handling = False

    def force_exit_now(self):
        """先派外部清理进程，再立即终止自身（跳过 Qt 清理与插件卸载）。"""
        self.bypass_close = True
        try:
            self.spawn_tree_kill(os.getpid(), delay=2)
        except Exception:
            pass
        os._exit(0)

    @staticmethod
    def spawn_tree_kill(pid, delay=2):
        """启动独立 PowerShell 进程：延时后 taskkill /F /T 清理进程树。

        外部进程与 QGIS 完全解耦，主进程死锁也不影响它执行。
        """
        script = (
            "Start-Sleep -Seconds {d}; "
            "taskkill.exe /F /T /PID {p} 2>$null | Out-Null"
        ).format(d=int(delay), p=int(pid))
        flags = 0x08000000 | 0x00000200  # CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(
            ["powershell.exe", "-NoProfile", "-NonInteractive",
             "-WindowStyle", "Hidden", "-Command", script],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
            creationflags=flags,
        )

    # ---------- 菜单 ----------
    def on_menu_exit(self):
        if _ask_yes_no(
            self.mw, "关闭守护",
            "立即强制结束 QGIS 及其全部子进程？\n未保存内容将丢失。",
        ):
            self.force_exit_now()

    def show_settings(self):
        from qgis.PyQt.QtWidgets import (QDialog, QVBoxLayout, QRadioButton,
                                          QLabel, QDialogButtonBox)
        try:
            ACCEPTED = QDialog.DialogCode.Accepted
            BTN_OK = QDialogButtonBox.StandardButton.Ok
            BTN_CANCEL = QDialogButtonBox.StandardButton.Cancel
        except AttributeError:
            ACCEPTED = QDialog.Accepted
            BTN_OK = QDialogButtonBox.Ok
            BTN_CANCEL = QDialogButtonBox.Cancel

        dlg = QDialog(self.mw)
        dlg.setWindowTitle("关闭守护 · 设置")
        dlg.resize(460, 220)
        lay = QVBoxLayout(dlg)
        lay.addWidget(QLabel("点击 QGIS 关闭按钮时的行为："))
        rb_prompt = QRadioButton("先提示保存项目，再强制退出（推荐）")
        rb_direct = QRadioButton("不提示，直接强制退出全部进程")
        cur = self.settings.value("prompt_save", True, type=bool)
        rb_prompt.setChecked(cur)
        rb_direct.setChecked(not cur)
        lay.addWidget(rb_prompt)
        lay.addWidget(rb_direct)
        tip = QLabel("强制退出会立即结束 qgis-ltr-bin.exe 及其全部子进程，"
                     "绕过 QGIS 自身的退出清理，未保存内容将丢失。")
        tip.setWordWrap(True)
        lay.addWidget(tip)
        bb = QDialogButtonBox(BTN_OK | BTN_CANCEL)
        bb.accepted.connect(dlg.accept)
        bb.rejected.connect(dlg.reject)
        lay.addWidget(bb)

        if _exec(dlg) == ACCEPTED:
            self.settings.setValue("prompt_save", rb_prompt.isChecked())
            self.settings.sync()
