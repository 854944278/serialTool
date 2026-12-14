#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Python 串口调试助手 (含自动应答功能)
功能：
1. 串口基础功能：端口自动扫描、常用/自定义波特率、连接状态管理、HEX/ASCII 收发、时间戳、RX/TX计数统计
2. 核心功能：自动应答（接收到特定数据后自动回复特定数据）
   - 支持 ASCII 文本匹配与 HEX 十六进制匹配
   - 支持追加回车换行 (CRLF)
   - 支持毫秒级延时应答
   - 支持规则随时启停、新增、删除
   - 支持规则持久化保存与导入 (JSON)
"""

import sys
import os
import time
import json
import heapq
import shutil
from collections import deque
from datetime import datetime
import threading

import serial
import serial.tools.list_ports

from PyQt6.QtCore import Qt, QEvent, QPointF, QRect, QRectF, QThread, QTimer, pyqtSignal, pyqtSlot
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QGridLayout, QGroupBox, QLabel, QComboBox, QPushButton, QCheckBox,
    QLineEdit, QSpinBox, QPlainTextEdit, QTableWidget, QTableWidgetItem,
    QHeaderView, QFileDialog, QMessageBox, QSplitter, QStatusBar,
    QAbstractItemView, QInputDialog, QTabWidget, QStyledItemDelegate, QStyleOptionViewItem, QStyle
)
from PyQt6.QtGui import (
    QFont, QTextCursor, QIcon, QColor, QPalette, QIntValidator,
    QTextCharFormat, QBrush, QPainter, QPen
)


def _app_dir() -> str:
    """取程序所在目录：打包成 exe 后为 exe 所在目录，开发态为脚本所在目录"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


# 规则配置文件固定在程序所在目录，重启后自动读取
APP_DIR = _app_dir()
RULES_PATH = os.path.join(APP_DIR, "serial_rules.json")

# 窗口图标：打包后 ico 落在 _internal（PyInstaller 6.x）；开发态退回到项目 ico 目录
_ICON_CANDIDATES = (
    os.path.join(APP_DIR, "SerialTool.ico"),
    os.path.join(getattr(sys, "_MEIPASS", APP_DIR), "SerialTool.ico"),
    os.path.join(APP_DIR, os.pardir, "ico", "SerialTool.ico"),
)
ICON_PATH = next((p for p in _ICON_CANDIDATES if os.path.isfile(p)), "")

# 行内「发送」按钮：清晰浅底与细边框，配合透明容器确保第 0 列选中高亮连续可见
_SEND_BTN_QSS = (
    "QPushButton {"
    "  background-color: #ffffff;"
    "  color: #1f2937;"
    "  border: 1px solid #cbd5e1;"
    "  border-radius: 3px;"
    "  padding: 1px 8px;"
    "}"
    "QPushButton:hover {"
    "  background-color: #eff6ff;"
    "  border-color: #60a5fa;"
    "  color: #1d4ed8;"
    "}"
    "QPushButton:pressed {"
    "  background-color: #dbeafe;"
    "  border-color: #3b82f6;"
    "}"
    "QPushButton:disabled {"
    "  background-color: #f3f4f6;"
    "  color: #9ca3af;"
    "  border-color: #e5e7eb;"
    "}"
)

# 统一表格样式：绕开 Windows 原生单元格分块高亮，实现整行平整连续的浅蓝选中态
_TABLE_QSS = (
    "QTableWidget {"
    "  background-color: #ffffff;"
    "  alternate-background-color: #fafafa;"
    "  gridline-color: #e6e9ef;"
    "  selection-background-color: #dcebff;"
    "  selection-color: #111827;"
    "  outline: 0;"
    "}"
    "QTableWidget::item {"
    "  padding: 2px 6px;"
    "  border: none;"
    "}"
    "QTableWidget::item:hover {"
    "  background-color: #f3f7ff;"
    "}"
    "QTableWidget::item:selected,"
    "QTableWidget::item:selected:active,"
    "QTableWidget::item:selected:!active {"
    "  background-color: #dcebff;"
    "  color: #111827;"
    "}"
    "QTableWidget::item:focus {"
    "  outline: none;"
    "  border: none;"
    "}"
    "QTableWidget QLineEdit {"
    "  background-color: #ffffff;"
    "  color: #111827;"
    "  border: 1px solid #3b82f6;"
    "  padding: 0 4px;"
    "  selection-background-color: #3b82f6;"
    "  selection-color: #ffffff;"
    "}"
    "QHeaderView::section {"
    "  background-color: #f5f6f8;"
    "  color: #374151;"
    "  padding: 4px 6px;"
    "  border: none;"
    "  border-right: 1px solid #e2e5ea;"
    "  border-bottom: 1px solid #d5d9e0;"
    "  font-weight: 500;"
    "}"
    "QTableCornerButton::section {"
    "  background-color: #f5f6f8;"
    "  border: none;"
    "  border-right: 1px solid #e2e5ea;"
    "  border-bottom: 1px solid #d5d9e0;"
    "}"
)

# ---------------- 多项目配置（schema 2） ----------------
STORE_SCHEMA = 2
DEFAULT_PROJECT = "默认项目"
DEFAULT_SERIAL = {"port": "", "baudrate": 115200, "parity": "N", "stopbits": "1"}

# 界面下拉框文本 <-> 存储代码（配置里只存代码，界面文字改动不影响旧配置）
PARITY_ITEMS = [("None (无校验)", "N"), ("Odd (奇校验)", "O"), ("Even (偶校验)", "E")]
STOPBITS_ITEMS = [("1", "1"), ("1.5", "1.5"), ("2", "2")]


def parity_to_code(text: str) -> str:
    t = str(text).strip()
    up = t.upper()
    if up in ("N", "O", "E"):
        return up
    for label, code in PARITY_ITEMS:
        if t == label:
            return code
    if "Odd" in t:
        return "O"
    if "Even" in t:
        return "E"
    return "N"


def code_to_parity(code: str) -> str:
    up = str(code).strip().upper()
    for label, c in PARITY_ITEMS:
        if c == up:
            return label
    return PARITY_ITEMS[0][0]


def stopbits_to_code(text: str) -> str:
    t = str(text).strip()
    return t if t in ("1", "1.5", "2") else "1"


def code_to_stopbits(code: str) -> str:
    t = str(code).strip()
    return t if t in ("1", "1.5", "2") else "1"


# 日志窗口最大行数与 UI 批量刷新 / 配置写盘防抖间隔
MAX_LOG_LINES = 5000
UI_FLUSH_INTERVAL_MS = 40
SAVE_DEBOUNCE_MS = 300

# 端口下拉框附加数据角色：标记该端口当前是否在线
PORT_ONLINE_ROLE = int(Qt.ItemDataRole.UserRole) + 1


def hex_to_bytes(hex_str: str) -> bytes:
    """将包含空白或无空格的 HEX 字符串转换为 bytes"""
    cleaned = (
        hex_str.replace(" ", "")
        .replace("\t", "")
        .replace("\r", "")
        .replace("\n", "")
        .replace("0x", "")
        .replace("0X", "")
        .replace(",", "")
    )
    if len(cleaned) % 2 != 0:
        cleaned = "0" + cleaned
    return bytes.fromhex(cleaned)


def bytes_to_hex_str(b: bytes) -> str:
    """将 bytes 格式化为可读的十六进制大写字符串，例如 'AA BB CC'"""
    return " ".join(f"{x:02X}" for x in b)


class _PlainItemDelegate(QStyledItemDelegate):
    """去掉焦点虚线框，并将真正设置了 CheckStateRole 的勾选列居中自绘与响应点击"""

    CHECK_SIZE = 16

    @staticmethod
    def _is_centered_check_cell(index) -> bool:
        # Qt 默认 QTableWidgetItem 均带 ItemIsUserCheckable 标志，必须同时存在 CheckStateRole 才是真正的勾选列
        if index.data(Qt.ItemDataRole.CheckStateRole) is None:
            return False
        flags = index.flags()
        if not (flags & Qt.ItemFlag.ItemIsUserCheckable):
            return False
        text = index.data(Qt.ItemDataRole.DisplayRole)
        return not text

    @classmethod
    def _centered_check_rect(cls, option: QStyleOptionViewItem) -> QRect:
        size = cls.CHECK_SIZE
        x = option.rect.x() + (option.rect.width() - size) // 2
        y = option.rect.y() + (option.rect.height() - size) // 2
        return QRect(x, y, size, size)

    def paint(self, painter, option, index):
        opt = QStyleOptionViewItem(option)
        self.initStyleOption(opt, index)
        opt.state &= ~QStyle.StateFlag.State_HasFocus

        if self._is_centered_check_cell(index):
            style = opt.widget.style() if opt.widget is not None else QApplication.style()
            opt.features &= ~QStyleOptionViewItem.ViewItemFeature.HasCheckIndicator
            opt.text = ""
            style.drawControl(QStyle.ControlElement.CE_ItemViewItem, opt, painter, opt.widget)

            state_val = index.data(Qt.ItemDataRole.CheckStateRole)
            is_checked = (state_val == Qt.CheckState.Checked or state_val == Qt.CheckState.Checked.value)
            is_enabled = bool(opt.state & QStyle.StateFlag.State_Enabled)
            is_hover = bool(opt.state & QStyle.StateFlag.State_MouseOver)

            rect = self._centered_check_rect(opt)
            box = QRectF(rect.x() + 0.5, rect.y() + 0.5, rect.width() - 1.0, rect.height() - 1.0)

            painter.save()
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            if is_checked:
                fill_color = QColor("#1d4ed8") if is_hover else QColor("#2563eb")
                if not is_enabled:
                    fill_color = QColor("#93c5fd")
                painter.setPen(QPen(fill_color, 1.0))
                painter.setBrush(fill_color)
                painter.drawRoundedRect(box, 3.0, 3.0)

                # 居中绘制高对比度白色对勾，不依赖各系统主题对 PE_IndicatorItemViewItemCheck 的差异实现
                check_pen = QPen(QColor("#ffffff"), 2.0)
                check_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                check_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                painter.setPen(check_pen)
                bx, by, bw, bh = box.x(), box.y(), box.width(), box.height()
                p1 = QPointF(bx + bw * 0.22, by + bh * 0.52)
                p2 = QPointF(bx + bw * 0.43, by + bh * 0.73)
                p3 = QPointF(bx + bw * 0.80, by + bh * 0.28)
                painter.drawPolyline(p1, p2, p3)
            else:
                border_color = QColor("#2563eb") if is_hover else QColor("#64748b")
                if not is_enabled:
                    border_color = QColor("#cbd5e1")
                painter.setPen(QPen(border_color, 1.3))
                painter.setBrush(QColor("#ffffff"))
                painter.drawRoundedRect(box, 3.0, 3.0)
            painter.restore()
            return

        super().paint(painter, opt, index)

    def editorEvent(self, event, model, option, index):
        if not self._is_centered_check_cell(index):
            return super().editorEvent(event, model, option, index)

        flags = index.flags()
        if not (flags & Qt.ItemFlag.ItemIsEnabled):
            return False

        etype = event.type()
        if etype in (QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick):
            if event.button() != Qt.MouseButton.LeftButton:
                return False
            opt = QStyleOptionViewItem(option)
            self.initStyleOption(opt, index)
            hit_rect = self._centered_check_rect(opt).adjusted(-4, -4, 4, 4)
            pos = event.position().toPoint() if hasattr(event, "position") else event.pos()
            if not hit_rect.contains(pos):
                return False
            if etype == QEvent.Type.MouseButtonDblClick:
                return True
        elif etype == QEvent.Type.KeyPress:
            if event.key() not in (Qt.Key.Key_Space, Qt.Key.Key_Select):
                return False
        else:
            return False

        cur = index.data(Qt.ItemDataRole.CheckStateRole)
        is_checked = (cur == Qt.CheckState.Checked or cur == Qt.CheckState.Checked.value)
        new_state = Qt.CheckState.Unchecked if is_checked else Qt.CheckState.Checked
        return model.setData(index, new_state, Qt.ItemDataRole.CheckStateRole)


def _apply_table_palette(table):
    """统一表格整行选中高亮、交替行底色与表头样式（跨 Windows/Linux 一致）"""
    pal = table.palette()
    pal.setColor(QPalette.ColorRole.Highlight, QColor("#dcebff"))
    pal.setColor(QPalette.ColorRole.HighlightedText, QColor("#111827"))
    table.setPalette(pal)
    table.setStyleSheet(_TABLE_QSS)
    table.setAlternatingRowColors(True)
    table.horizontalHeader().setHighlightSections(False)
    table.verticalHeader().setHighlightSections(False)


class SerialWorker(QThread):
    """串口后台监听与处理线程"""
    received_signal = pyqtSignal(bytes)
    sent_signal = pyqtSignal(bytes)
    replied_signal = pyqtSignal(str, str)  # 触发内容, 应答内容
    error_signal = pyqtSignal(str)
    stats_signal = pyqtSignal(int, int)    # rx_count, tx_count

    MAX_RX_BUFFER = 4096
    MAX_PENDING_REPLIES = 1000

    def __init__(self, ser_instance):
        super().__init__()
        self.ser = ser_instance
        self.is_running = True
        self._stop_event = threading.Event()
        self._state_lock = threading.Lock()
        self._write_lock = threading.Lock()

        # 异步延时应答调度（单调度线程 + 最小堆），避免阻塞串口读取
        self._delay_cond = threading.Condition()
        self._delay_heap = []  # (due_monotonic, seq, send_bytes, trigger, reply)
        self._delay_seq = 0
        self._delay_thread = None

        # 规则列表与自动回复总开关
        self.rules = []
        self._compiled_rules = []
        self.auto_reply_enabled = True
        self._reset_buffer_flag = False

        self.rx_total = 0
        self.tx_total = 0
        self.rx_buffer = bytearray()

    @staticmethod
    def _compile_rules(rules: list) -> list:
        """在规则更新时预编译匹配字节与回复字节，避免每次收包重复编解码"""
        compiled = []
        for rule in rules:
            if not isinstance(rule, dict) or not rule.get("enabled", True):
                continue
            mode = str(rule.get("mode", "ASCII")).strip().upper()
            trigger = str(rule.get("trigger", "")).strip()
            reply = str(rule.get("reply", ""))
            append_crlf = bool(rule.get("append_crlf", False))
            try:
                delay_ms = max(0, int(rule.get("delay_ms", 0)))
            except (TypeError, ValueError):
                delay_ms = 0

            if not trigger:
                continue

            patterns = []
            send_bytes = b""

            if mode == "ASCII":
                t_utf8 = trigger.encode("utf-8")
                if t_utf8:
                    patterns.append(t_utf8)
                t_gbk = trigger.encode("gbk", errors="ignore")
                if t_gbk and t_gbk != t_utf8:
                    patterns.append(t_gbk)
                reply_text = reply + ("\r\n" if append_crlf else "")
                send_bytes = reply_text.encode("utf-8", errors="replace")
            elif mode == "HEX":
                try:
                    t_bytes = hex_to_bytes(trigger)
                    r_bytes = hex_to_bytes(reply) if reply.strip() else b""
                except Exception:
                    continue
                if t_bytes:
                    patterns.append(t_bytes)
                send_bytes = r_bytes + (b"\r\n" if append_crlf else b"")

            if patterns and send_bytes:
                compiled.append({
                    "trigger": trigger,
                    "reply": reply,
                    "patterns": patterns,
                    "send_bytes": send_bytes,
                    "delay_ms": delay_ms,
                })
        return compiled

    def update_rules(self, rules: list, auto_reply_enabled: bool):
        copied = [dict(r) for r in rules]
        compiled = self._compile_rules(copied)
        enabled = bool(auto_reply_enabled)
        with self._state_lock:
            self.rules = copied
            self._compiled_rules = compiled
            self.auto_reply_enabled = enabled
            self._reset_buffer_flag = True
        if not enabled:
            with self._delay_cond:
                self._delay_heap.clear()
                self._delay_cond.notify_all()

    def reset_stats(self):
        """线程安全地重置收发字节计数"""
        with self._state_lock:
            self.rx_total = 0
            self.tx_total = 0
            rx_t, tx_t = self.rx_total, self.tx_total
        self.stats_signal.emit(rx_t, tx_t)

    def _write_bytes(self, data_bytes: bytes, err_prefix: str) -> tuple:
        """线程安全地写入串口并累加发送计数，信号发送留在锁外"""
        with self._write_lock:
            if not (self.ser and self.ser.is_open) or self._stop_event.is_set():
                return False, 0, 0
            try:
                self.ser.write(data_bytes)
            except Exception as e:
                if not self._stop_event.is_set():
                    self.error_signal.emit(f"{err_prefix}: {e}")
                return False, 0, 0
        with self._state_lock:
            self.tx_total += len(data_bytes)
            rx_t, tx_t = self.rx_total, self.tx_total
        return True, rx_t, tx_t

    def send_data(self, data_bytes: bytes) -> bool:
        """主线程或其他线程调用此方法发送字节"""
        ok, rx_t, tx_t = self._write_bytes(data_bytes, "发送异常")
        if ok:
            self.sent_signal.emit(data_bytes)
            self.stats_signal.emit(rx_t, tx_t)
        return ok

    def _send_auto_reply(self, send_bytes: bytes, trigger: str, reply: str):
        ok, rx_t, tx_t = self._write_bytes(send_bytes, "自动回复失败")
        if ok:
            self.sent_signal.emit(send_bytes)
            self.replied_signal.emit(trigger, reply)
            self.stats_signal.emit(rx_t, tx_t)

    def _ensure_delay_thread(self):
        if self._delay_thread is None or not self._delay_thread.is_alive():
            self._delay_thread = threading.Thread(
                target=self._delay_worker_loop,
                name="SerialAutoReplyDelay",
                daemon=True,
            )
            self._delay_thread.start()

    def _schedule_delayed_reply(self, delay_ms: int, send_bytes: bytes, trigger: str, reply: str):
        if self._stop_event.is_set():
            return
        due = time.monotonic() + delay_ms / 1000.0
        with self._delay_cond:
            if self._stop_event.is_set():
                return
            if len(self._delay_heap) >= self.MAX_PENDING_REPLIES:
                heapq.heappop(self._delay_heap)
            self._delay_seq += 1
            heapq.heappush(self._delay_heap, (due, self._delay_seq, send_bytes, trigger, reply))
            self._ensure_delay_thread()
            self._delay_cond.notify_all()

    def _delay_worker_loop(self):
        while True:
            with self._delay_cond:
                while not self._stop_event.is_set() and not self._delay_heap:
                    self._delay_cond.wait()
                if self._stop_event.is_set():
                    self._delay_heap.clear()
                    return
                remaining = self._delay_heap[0][0] - time.monotonic()
                if remaining > 0:
                    self._delay_cond.wait(timeout=remaining)
                    continue
                _, _, send_bytes, trigger, reply = heapq.heappop(self._delay_heap)

            if self._stop_event.is_set():
                return
            with self._state_lock:
                enabled = self.auto_reply_enabled
            if enabled:
                self._send_auto_reply(send_bytes, trigger, reply)

    def run(self):
        while self.is_running and not self._stop_event.is_set():
            if not self.ser or not self.ser.is_open:
                break
            try:
                waiting = self.ser.in_waiting
                chunk = self.ser.read(waiting if waiting > 0 else 1)
                if chunk:
                    # 顺带取走紧随到达缓冲区的剩余字节，降低分片与信号频次
                    extra = self.ser.in_waiting
                    if extra > 0:
                        chunk += self.ser.read(extra)
                    with self._state_lock:
                        self.rx_total += len(chunk)
                        rx_t, tx_t = self.rx_total, self.tx_total
                    self.received_signal.emit(chunk)
                    self.stats_signal.emit(rx_t, tx_t)

                    # 执行自动应答判断
                    self._handle_auto_reply(chunk)
                elif self.ser.timeout == 0:
                    # 兜底：若外部以非阻塞模式构造 Serial，避免忙等占满 CPU
                    time.sleep(0.01)
            except Exception as e:
                if self.is_running and not self._stop_event.is_set():
                    self.error_signal.emit(f"串口读取异常: {e}")
                break

    def _handle_auto_reply(self, chunk: bytes):
        with self._state_lock:
            if self._reset_buffer_flag:
                self.rx_buffer.clear()
                self._reset_buffer_flag = False
            if not self.auto_reply_enabled or not self._compiled_rules:
                return
            compiled_rules = self._compiled_rules

        # 累积接收流，解决串口分包断粘包问题
        self.rx_buffer.extend(chunk)
        if len(self.rx_buffer) > self.MAX_RX_BUFFER:
            del self.rx_buffer[:-self.MAX_RX_BUFFER]

        # 按字节流中最早出现的位置依次命中，避免靠后规则截断掉前面的待匹配数据，并支持同包多次触发
        while True:
            best_pos = -1
            best_len = 0
            best_rule = None

            for rule in compiled_rules:
                for pat in rule["patterns"]:
                    pos = self.rx_buffer.find(pat)
                    if pos != -1 and (best_pos == -1 or pos < best_pos):
                        best_pos = pos
                        best_len = len(pat)
                        best_rule = rule

            if best_rule is None:
                break

            del self.rx_buffer[:best_pos + best_len]

            if best_rule["delay_ms"] > 0:
                self._schedule_delayed_reply(
                    best_rule["delay_ms"],
                    best_rule["send_bytes"],
                    best_rule["trigger"],
                    best_rule["reply"],
                )
            else:
                self._send_auto_reply(
                    best_rule["send_bytes"],
                    best_rule["trigger"],
                    best_rule["reply"],
                )

    def stop(self):
        self.is_running = False
        self._stop_event.set()
        with self._delay_cond:
            self._delay_heap.clear()
            self._delay_cond.notify_all()
        if self.ser and self.ser.is_open:
            try:
                if hasattr(self.ser, "cancel_read"):
                    self.ser.cancel_read()
            except Exception:
                pass
        if self._delay_thread and self._delay_thread.is_alive():
            self._delay_thread.join(timeout=1.0)
        self.wait(1000)


class SerialToolWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Python 串口调试助手 - [具备自动应答功能]")
        if ICON_PATH:
            self.setWindowIcon(QIcon(ICON_PATH))
        self.resize(1000, 720)

        self.ser = None
        self.worker = None

        # 规则列表：[{"enabled": True, "trigger": "PING", "reply": "PONG", "mode": "ASCII", "append_crlf": True, "delay_ms": 0}]
        self.rules = []
        # 发送配置（预设内容）：[{"data": "PING", "hex": False, "append_crlf": True}]
        # 只用于手动发送，界面点「发送」或双击该行才发出，不做自动/循环发送
        self.sends = []
        self._rules_path = RULES_PATH
        # 重建界面/切换项目期间抑制写盘，避免无意义的半成品状态落盘
        self._suppress_save = False
        # 多项目存储：{"schema":2,"current":"项目名","projects":{名称:{"serial":{...},"rules":[...]}}}
        self._store = {"schema": STORE_SCHEMA, "current": DEFAULT_PROJECT, "projects": {}}

        # 日志/统计批量刷新与配置防抖写盘
        self._pending_logs = deque(maxlen=MAX_LOG_LINES)
        self._log_formats = {}
        self._pending_stats = None
        self._ui_flush_timer = QTimer(self)
        self._ui_flush_timer.setInterval(UI_FLUSH_INTERVAL_MS)
        self._ui_flush_timer.timeout.connect(self._flush_ui_updates)

        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(SAVE_DEBOUNCE_MS)
        self._save_timer.timeout.connect(self.save_rules_to_disk)

        self._init_ui()
        self.refresh_port_list()
        self.load_rules_on_startup()

    def _init_ui(self):
        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        main_layout = QHBoxLayout(main_widget)

        # ----------------- 左侧控制面板 -----------------
        left_panel = QWidget()
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_panel.setFixedWidth(320)

        # 0. 项目（测试环境档案：串口参数 + 独立应答规则）
        project_group = QGroupBox("项目")
        project_layout = QVBoxLayout()

        self.cb_projects = QComboBox()
        self.cb_projects.currentIndexChanged.connect(self._on_project_changed)
        project_layout.addWidget(self.cb_projects)

        self.lbl_project_summary = QLabel("串口: -")
        self.lbl_project_summary.setStyleSheet("color: #888;")
        project_layout.addWidget(self.lbl_project_summary)

        project_btn_grid = QGridLayout()
        self.btn_new_project = QPushButton("新建")
        self.btn_new_project.clicked.connect(self.create_project)
        self.btn_rename_project = QPushButton("重命名")
        self.btn_rename_project.clicked.connect(self.rename_project)
        self.btn_copy_project = QPushButton("复制")
        self.btn_copy_project.clicked.connect(self.duplicate_project)
        self.btn_del_project = QPushButton("删除")
        self.btn_del_project.clicked.connect(self.delete_project)
        project_btn_grid.addWidget(self.btn_new_project, 0, 0)
        project_btn_grid.addWidget(self.btn_rename_project, 0, 1)
        project_btn_grid.addWidget(self.btn_copy_project, 1, 0)
        project_btn_grid.addWidget(self.btn_del_project, 1, 1)
        project_layout.addLayout(project_btn_grid)

        project_group.setLayout(project_layout)
        left_layout.addWidget(project_group)

        # 1. 串口基础配置组
        serial_group = QGroupBox("串口配置")
        serial_grid = QGridLayout()

        serial_grid.addWidget(QLabel("串口号:"), 0, 0)
        self.cb_ports = QComboBox()
        self.cb_ports.currentIndexChanged.connect(self._on_serial_cfg_changed)
        serial_grid.addWidget(self.cb_ports, 0, 1)

        self.btn_refresh = QPushButton("刷新")
        self.btn_refresh.clicked.connect(self.refresh_port_list)
        serial_grid.addWidget(self.btn_refresh, 0, 2)

        serial_grid.addWidget(QLabel("波特率:"), 1, 0)
        self.cb_baudrate = QComboBox()
        self.cb_baudrate.setEditable(True)
        self.cb_baudrate.lineEdit().setValidator(QIntValidator(1, 20000000, self))
        self.cb_baudrate.addItems(["9600", "19200", "38400", "57600", "115200", "230400", "460800", "921600"])
        self.cb_baudrate.setCurrentText("115200")
        self.cb_baudrate.currentTextChanged.connect(self._on_serial_cfg_changed)
        serial_grid.addWidget(self.cb_baudrate, 1, 1, 1, 2)

        serial_grid.addWidget(QLabel("校验位:"), 2, 0)
        self.cb_parity = QComboBox()
        self.cb_parity.addItems([label for label, _ in PARITY_ITEMS])
        self.cb_parity.currentTextChanged.connect(self._on_serial_cfg_changed)
        serial_grid.addWidget(self.cb_parity, 2, 1, 1, 2)

        serial_grid.addWidget(QLabel("停止位:"), 3, 0)
        self.cb_stopbits = QComboBox()
        self.cb_stopbits.addItems([label for label, _ in STOPBITS_ITEMS])
        self.cb_stopbits.currentTextChanged.connect(self._on_serial_cfg_changed)
        serial_grid.addWidget(self.cb_stopbits, 3, 1, 1, 2)

        self.btn_toggle_port = QPushButton("打开串口")
        self.btn_toggle_port.setStyleSheet("font-weight: bold; height: 32px; background-color: #2e7d32; color: white;")
        self.btn_toggle_port.clicked.connect(self.toggle_serial_port)
        serial_grid.addWidget(self.btn_toggle_port, 4, 0, 1, 3)

        serial_group.setLayout(serial_grid)
        left_layout.addWidget(serial_group)

        # 2. 接收控制
        rx_ctrl_group = QGroupBox("接收选项")
        rx_ctrl_layout = QVBoxLayout()
        self.chk_rx_timestamp = QCheckBox("显示时间戳")
        self.chk_rx_timestamp.setChecked(True)
        self.chk_rx_hex = QCheckBox("HEX 格式显示")
        self.chk_rx_autoscroll = QCheckBox("自动滚屏")
        self.chk_rx_autoscroll.setChecked(True)
        self.chk_auto_reply = QCheckBox("启用自动应答")
        self.chk_auto_reply.setChecked(True)
        self.chk_auto_reply.stateChanged.connect(self._sync_rules_to_worker)

        rx_ctrl_layout.addWidget(self.chk_rx_timestamp)
        rx_ctrl_layout.addWidget(self.chk_rx_hex)
        rx_ctrl_layout.addWidget(self.chk_rx_autoscroll)
        rx_ctrl_layout.addWidget(self.chk_auto_reply)

        self.btn_clear_rx = QPushButton("清空接收日志")
        self.btn_clear_rx.clicked.connect(self.clear_rx_window)
        rx_ctrl_layout.addWidget(self.btn_clear_rx)

        rx_ctrl_group.setLayout(rx_ctrl_layout)
        left_layout.addWidget(rx_ctrl_group)

        # 3. 统计计数信息
        stats_group = QGroupBox("收发统计")
        stats_layout = QVBoxLayout()
        self.lbl_stats = QLabel("RX: 0 Bytes | TX: 0 Bytes")
        self.btn_clear_stats = QPushButton("清空计数")
        self.btn_clear_stats.clicked.connect(self.clear_stats)
        stats_layout.addWidget(self.lbl_stats)
        stats_layout.addWidget(self.btn_clear_stats)
        stats_group.setLayout(stats_layout)
        left_layout.addWidget(stats_group)

        left_layout.addStretch()

        # ----------------- 右侧主交互区域 -----------------
        right_panel = QWidget()
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(0, 0, 0, 0)

        # 垂直切分：上方是收发日志和手动发送，下方是自动应答规则表
        splitter = QSplitter(Qt.Orientation.Vertical)

        # 上半部分：接收与手动发送
        top_box = QWidget()
        top_layout = QVBoxLayout(top_box)
        top_layout.setContentsMargins(0, 0, 0, 0)

        # 接收窗口（使用 QPlainTextEdit + 最大行数上限，避免富文本膨胀卡顿与 HTML 注入）
        self.txt_rx = QPlainTextEdit()
        self.txt_rx.setReadOnly(True)
        self.txt_rx.setUndoRedoEnabled(False)
        self.txt_rx.setMaximumBlockCount(MAX_LOG_LINES)
        self.txt_rx.setFont(QFont("Monospace", 9))
        self.txt_rx.setStyleSheet("background-color: #1e1e1e; color: #d4d4d4;")
        top_layout.addWidget(QLabel("数据接收监视窗口:"))
        top_layout.addWidget(self.txt_rx)

        # 手动发送区域
        tx_box = QGroupBox("手动发送")
        tx_layout = QHBoxLayout(tx_box)
        self.txt_tx = QLineEdit()
        self.txt_tx.setPlaceholderText("在此输入待发送内容，回车发送（发送后内容保留）...")
        self.txt_tx.returnPressed.connect(self.send_manual_data)

        self.chk_tx_crlf = QCheckBox("加\\r\\n")
        self.chk_tx_crlf.setChecked(True)
        self.chk_tx_hex = QCheckBox("HEX发送")

        self.btn_send = QPushButton("发送")
        self.btn_send.setEnabled(False)
        self.btn_send.setStyleSheet("font-weight: bold; width: 70px;")
        self.btn_send.clicked.connect(self.send_manual_data)

        tx_layout.addWidget(self.txt_tx)
        tx_layout.addWidget(self.chk_tx_crlf)
        tx_layout.addWidget(self.chk_tx_hex)
        tx_layout.addWidget(self.btn_send)
        top_layout.addWidget(tx_box)

        # 下半部分：Tab1 自动应答规则 / Tab2 发送配置（预设内容，仅手动发送）
        bottom_tabs = QTabWidget()

        # ---- Tab1: 自动应答规则管理 ----
        rules_tab = QWidget()
        bottom_layout = QVBoxLayout(rules_tab)
        bottom_layout.setContentsMargins(6, 6, 6, 6)

        # 规则添加控制栏
        add_rule_layout = QHBoxLayout()
        add_rule_layout.addWidget(QLabel("收到:"))
        self.rule_trigger_edit = QLineEdit()
        self.rule_trigger_edit.setPlaceholderText("例如 PING 或 01 03")
        add_rule_layout.addWidget(self.rule_trigger_edit, 2)

        add_rule_layout.addWidget(QLabel("回复:"))
        self.rule_reply_edit = QLineEdit()
        self.rule_reply_edit.setPlaceholderText("例如 PONG 或 01 03 02 00")
        add_rule_layout.addWidget(self.rule_reply_edit, 3)

        self.rule_mode_combo = QComboBox()
        self.rule_mode_combo.addItems(["ASCII", "HEX"])
        add_rule_layout.addWidget(self.rule_mode_combo)

        self.rule_crlf_chk = QCheckBox("加换行")
        self.rule_crlf_chk.setChecked(True)
        add_rule_layout.addWidget(self.rule_crlf_chk)

        add_rule_layout.addWidget(QLabel("延时(ms):"))
        self.rule_delay_spin = QSpinBox()
        self.rule_delay_spin.setRange(0, 10000)
        self.rule_delay_spin.setValue(0)
        add_rule_layout.addWidget(self.rule_delay_spin)

        self.btn_add_rule = QPushButton("添加规则")
        self.btn_add_rule.clicked.connect(self.add_rule_from_ui)
        add_rule_layout.addWidget(self.btn_add_rule)

        bottom_layout.addLayout(add_rule_layout)

        # 规则表格
        self.table_rules = QTableWidget()
        self.table_rules.setColumnCount(7)
        self.table_rules.setHorizontalHeaderLabels(["启用", "触发条件", "应答内容", "格式", "加换行", "延时(ms)", "备注"])
        self.table_rules.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Interactive)
        self.table_rules.horizontalHeader().setStretchLastSection(True)
        self.table_rules.setColumnWidth(0, 52)
        self.table_rules.setColumnWidth(3, 64)
        self.table_rules.setColumnWidth(4, 64)
        self.table_rules.setColumnWidth(5, 74)
        self.table_rules.verticalHeader().setDefaultSectionSize(30)
        self.table_rules.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        # 正常文本编辑：只有双击 / F2 才进编辑框；单击只选中行，不会看起来像在输入
        self.table_rules.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.table_rules.itemChanged.connect(self._on_table_item_changed)
        self.table_rules.setItemDelegate(_PlainItemDelegate(self.table_rules))
        _apply_table_palette(self.table_rules)
        bottom_layout.addWidget(self.table_rules)

        # 规则操作快捷按钮
        rule_btn_layout = QHBoxLayout()
        self.btn_del_rule = QPushButton("删除选中规则")
        self.btn_del_rule.clicked.connect(self.delete_selected_rule)
        self.btn_clear_all_rules = QPushButton("清空所有规则")
        self.btn_clear_all_rules.clicked.connect(self.clear_all_rules)
        rule_btn_layout.addWidget(self.btn_del_rule)
        rule_btn_layout.addWidget(self.btn_clear_all_rules)
        rule_btn_layout.addStretch()

        self.btn_save_rules = QPushButton("导出规则配置")
        self.btn_save_rules.clicked.connect(self.export_rules_json)
        self.btn_load_rules = QPushButton("导入规则配置")
        self.btn_load_rules.clicked.connect(self.import_rules_json)
        rule_btn_layout.addWidget(self.btn_save_rules)
        rule_btn_layout.addWidget(self.btn_load_rules)

        bottom_layout.addLayout(rule_btn_layout)
        bottom_tabs.addTab(rules_tab, "自动应答规则")

        # ---- Tab2: 发送配置（多组预设内容，只能点「发送」按钮发出） ----
        send_tab = QWidget()
        send_layout = QVBoxLayout(send_tab)
        send_layout.setContentsMargins(6, 6, 6, 6)

        send_hint = QLabel("点该行「发送」按钮才发出；内容与备注直接双击单元格编辑（光标可定位）。不自动/循环发送。")
        send_hint.setStyleSheet("color: #888;")
        send_layout.addWidget(send_hint)

        send_tool_layout = QHBoxLayout()
        self.btn_send_add_input = QPushButton("添加当前输入")
        self.btn_send_add_input.setToolTip("把上方「手动发送」输入框的内容连同 HEX / 加换行 勾选状态存为一条预设")
        self.btn_send_add_input.clicked.connect(self._add_send_from_input)
        self.btn_send_add_empty = QPushButton("新增空行")
        self.btn_send_add_empty.clicked.connect(self._add_empty_send)
        self.btn_send_del = QPushButton("删除选中")
        self.btn_send_del.clicked.connect(self._delete_selected_send)
        self.btn_send_clear = QPushButton("清空列表")
        self.btn_send_clear.clicked.connect(self._clear_sends)
        send_tool_layout.addWidget(self.btn_send_add_input)
        send_tool_layout.addWidget(self.btn_send_add_empty)
        send_tool_layout.addWidget(self.btn_send_del)
        send_tool_layout.addWidget(self.btn_send_clear)
        send_tool_layout.addStretch()
        send_layout.addLayout(send_tool_layout)

        self.table_sends = QTableWidget()
        self.table_sends.setColumnCount(5)
        self.table_sends.setHorizontalHeaderLabels(["发送", "内容", "HEX", "加换行", "备注"])
        send_header = self.table_sends.horizontalHeader()
        send_header.setSectionResizeMode(0, QHeaderView.ResizeMode.Fixed)
        send_header.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        send_header.setSectionResizeMode(2, QHeaderView.ResizeMode.Fixed)
        send_header.setSectionResizeMode(3, QHeaderView.ResizeMode.Fixed)
        send_header.setSectionResizeMode(4, QHeaderView.ResizeMode.Interactive)
        self.table_sends.setColumnWidth(0, 64)
        self.table_sends.setColumnWidth(2, 60)
        self.table_sends.setColumnWidth(3, 64)
        self.table_sends.setColumnWidth(4, 160)
        self.table_sends.verticalHeader().setDefaultSectionSize(30)
        self.table_sends.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        # 正常文本编辑：只有双击 / F2 才进编辑框；单击只选中行，不会看起来像在输入
        self.table_sends.setEditTriggers(
            QAbstractItemView.EditTrigger.DoubleClicked
            | QAbstractItemView.EditTrigger.EditKeyPressed
        )
        self.table_sends.itemChanged.connect(self._on_send_item_changed)
        self.table_sends.setItemDelegate(_PlainItemDelegate(self.table_sends))
        _apply_table_palette(self.table_sends)
        send_layout.addWidget(self.table_sends)
        bottom_tabs.addTab(send_tab, "发送配置")

        splitter.addWidget(top_box)
        splitter.addWidget(bottom_tabs)
        splitter.setStretchFactor(0, 6)
        splitter.setStretchFactor(1, 4)

        right_layout.addWidget(splitter)

        main_layout.addWidget(left_panel)
        main_layout.addWidget(right_panel)

        # 底部状态栏
        self.status_bar = QStatusBar()
        self.setStatusBar(self.status_bar)
        self.status_bar.showMessage("就绪 - 请选择串口并点击打开")

    # ---------------- 规则持久化（程序目录 serial_rules.json） ----------------
    def _default_sample_rules(self) -> list:
        """预置常用的样例规则（首次运行时写入配置文件）"""
        return [
            {"enabled": True, "trigger": "PING", "reply": "PONG", "mode": "ASCII", "append_crlf": True, "delay_ms": 10},
            {"enabled": True, "trigger": "AT", "reply": "OK", "mode": "ASCII", "append_crlf": True, "delay_ms": 20},
            {"enabled": False, "trigger": "01 03 00 00", "reply": "01 03 02 00 64 B9 AF", "mode": "HEX", "append_crlf": False, "delay_ms": 0}
        ]

    # ---------------- 多项目 / 配置持久化 ----------------
    @staticmethod
    def _normalize_serial(cfg) -> dict:
        """把配置里的串口字段规整成标准字典（缺失/非法一律回默认值）"""
        out = dict(DEFAULT_SERIAL)
        if not isinstance(cfg, dict):
            return out
        port = cfg.get("port")
        if isinstance(port, str):
            out["port"] = port.strip()
        try:
            baud = int(str(cfg.get("baudrate", out["baudrate"])).strip())
            if baud > 0:
                out["baudrate"] = baud
        except (TypeError, ValueError):
            pass
        out["parity"] = parity_to_code(cfg.get("parity", out["parity"]))
        out["stopbits"] = stopbits_to_code(cfg.get("stopbits", out["stopbits"]))
        return out

    @staticmethod
    def _normalize_sends(data) -> list:
        """把配置里的发送预设规整为标准列表（非 list 或非法项一律丢弃）"""
        out = []
        if not isinstance(data, list):
            return out
        for item in data:
            if not isinstance(item, dict):
                continue
            text = item.get("data")
            if not isinstance(text, str):
                continue
            out.append({
                "data": text,
                "hex": bool(item.get("hex", False)),
                "append_crlf": bool(item.get("append_crlf", True)),
                "note": str(item.get("note", "") or ""),
            })
        return out

    def _coerce_store(self, data) -> tuple:
        """把任意已解析内容规整为 v2 store；返回 (store, 是否由旧版纯数组迁移)"""
        if isinstance(data, dict) and isinstance(data.get("projects"), dict):
            projects = {}
            for name, proj in data["projects"].items():
                if not isinstance(name, str) or not name.strip() or not isinstance(proj, dict):
                    continue
                rules = proj.get("rules")
                projects[name] = {
                    "serial": self._normalize_serial(proj.get("serial")),
                    "rules": [r for r in rules if isinstance(r, dict)] if isinstance(rules, list) else [],
                    "sends": self._normalize_sends(proj.get("sends")),
                }
            if projects:
                cur = data.get("current")
                if not isinstance(cur, str) or cur not in projects:
                    cur = next(iter(projects))
                return {"schema": STORE_SCHEMA, "current": cur, "projects": projects}, False

        if isinstance(data, list):
            # v1：纯规则数组 -> 迁移为单个"默认项目"，规则原样保留
            rules = [r for r in data if isinstance(r, dict)]
            return {
                "schema": STORE_SCHEMA,
                "current": DEFAULT_PROJECT,
                "projects": {DEFAULT_PROJECT: {"serial": self._capture_serial(), "rules": rules, "sends": []}},
            }, True

        return {
            "schema": STORE_SCHEMA,
            "current": DEFAULT_PROJECT,
            "projects": {DEFAULT_PROJECT: {
                "serial": self._capture_serial(),
                "rules": self._default_sample_rules(),
                "sends": [],
            }},
        }, False

    def _backup_v1_file(self):
        """旧版纯数组格式迁移前，原样备份一份 .v1.bak"""
        backup = self._rules_path + ".v1.bak"
        try:
            if os.path.exists(self._rules_path):
                shutil.copy2(self._rules_path, backup)
            self._append_log_message(
                f"--- 旧版规则文件已迁移为多项目格式，原文件备份为 {os.path.basename(backup)} ---",
                color="#ffb74d"
            )
        except Exception:
            pass

    def load_rules_on_startup(self):
        """启动时读取 serial_rules.json：v2 多项目格式，兼容 v1 纯数组并自动迁移"""
        self._suppress_save = True
        needs_save = False
        try:
            data = None
            existed = os.path.exists(self._rules_path)
            if existed:
                try:
                    with open(self._rules_path, "r", encoding="utf-8") as f:
                        data = json.load(f)
                except Exception as e:
                    backup_path = self._rules_path + ".bak"
                    try:
                        os.replace(self._rules_path, backup_path)
                        msg = f"配置文件解析失败({e})，已备份为 {os.path.basename(backup_path)}"
                    except Exception:
                        msg = f"配置文件解析失败({e})"
                    self._append_log_message(f"--- [警告] {msg}，改用默认项目 ---", color="#e57373")
                    data = None
                    needs_save = True
            else:
                needs_save = True

            self._store, migrated = self._coerce_store(data)
            if migrated:
                self._backup_v1_file()
                needs_save = True
            elif existed and data is not None and not (
                isinstance(data, dict) and isinstance(data.get("projects"), dict)
            ):
                # 合法 JSON 但结构不认识，原样备份，避免被默认项目覆盖丢失
                needs_save = True
                backup_path = self._rules_path + ".bak"
                try:
                    shutil.copy2(self._rules_path, backup_path)
                    self._append_log_message(
                        f"--- [警告] 配置文件结构无法识别，已备份为 {os.path.basename(backup_path)}，改用默认项目 ---",
                        color="#e57373"
                    )
                except Exception:
                    pass

            cur = self._store["current"]
            proj = self._store["projects"][cur]
            self.rules = proj.get("rules") or []
            self.sends = proj.get("sends") or []
            port_ok = self._apply_serial(proj.get("serial") or {})
            self._update_project_ui()

            bound = (proj.get("serial") or {}).get("port") or ""
            if bound and not port_ok:
                tip = f"项目「{cur}」绑定的 {bound} 当前未检测到，请手动选择端口"
            elif existed:
                tip = f"已载入项目「{cur}」: {self._rules_path} (共 {len(self.rules)} 条规则)"
            else:
                tip = f"未找到配置文件，已新建项目「{cur}」并生成: {self._rules_path}"
            self.status_bar.showMessage(tip, 6000)
            self._append_log_message(f"--- {tip} ---", color="#4caf50" if existed else "#ff9800")
        finally:
            self._refresh_rules_table()
            self._refresh_sends_table()
            self._suppress_save = False
        self._flush_ui_updates()
        if needs_save:
            self.save_rules_to_disk()

    def _commit_current_project_to_store(self):
        """把界面上当前项目的最新状态同步回内存中的 self._store"""
        cur = self._store.get("current") or DEFAULT_PROJECT
        projects = self._store.setdefault("projects", {})
        proj = projects.setdefault(cur, {"serial": dict(DEFAULT_SERIAL), "rules": [], "sends": []})
        proj["serial"] = self._capture_serial()
        proj["rules"] = self.rules
        proj["sends"] = self.sends
        self._store["schema"] = STORE_SCHEMA
        self._store["current"] = cur

    def _schedule_save(self):
        """防抖落盘，避免高频编辑（如输入波特率、逐单元格修改）反复写文件"""
        if getattr(self, "_suppress_save", False):
            return
        self._save_timer.start()

    def save_rules_to_disk(self) -> bool:
        """把当前项目的串口参数与规则并入 store，再原子写入 serial_rules.json"""
        if getattr(self, "_suppress_save", False):
            return False
        if self._save_timer.isActive():
            self._save_timer.stop()
        try:
            self._commit_current_project_to_store()

            tmp_path = self._rules_path + ".tmp"
            with open(tmp_path, "w", encoding="utf-8") as f:
                json.dump(self._store, f, indent=2, ensure_ascii=False)
            os.replace(tmp_path, self._rules_path)
            return True
        except Exception as e:
            self.status_bar.showMessage(f"配置保存失败: {e}", 5000)
            return False

    # ---------------- 项目切换与管理 ----------------
    def _is_selected_port_online(self) -> bool:
        return bool(self.cb_ports.currentData()) and (self.cb_ports.currentData(PORT_ONLINE_ROLE) is not False)

    def _update_port_button_state(self):
        if self.ser and self.ser.is_open:
            self.btn_toggle_port.setEnabled(True)
        else:
            self.btn_toggle_port.setEnabled(self._is_selected_port_online())

    def _capture_serial(self) -> dict:
        """抓取界面当前串口设置（端口 + 波特率 + 校验位 + 停止位）"""
        try:
            baud = int(self.cb_baudrate.currentText().strip())
            if baud <= 0:
                baud = DEFAULT_SERIAL["baudrate"]
        except (TypeError, ValueError):
            baud = DEFAULT_SERIAL["baudrate"]
        return {
            "port": self.cb_ports.currentData() or "",
            "baudrate": baud,
            "parity": parity_to_code(self.cb_parity.currentText()),
            "stopbits": stopbits_to_code(self.cb_stopbits.currentText()),
        }

    def _apply_serial(self, cfg) -> bool:
        """把配置回填到串口控件（只回填，不打开串口）；返回绑定端口是否存在于当前在线列表"""
        cfg = self._normalize_serial(cfg)
        # 清理其他项目遗留的离线占位项，避免下拉框堆积无效端口
        for i in range(self.cb_ports.count() - 1, -1, -1):
            if self.cb_ports.itemData(i, PORT_ONLINE_ROLE) is False and self.cb_ports.itemData(i):
                self.cb_ports.removeItem(i)

        port_ok = True
        target_port = cfg["port"]
        if target_port:
            idx = self.cb_ports.findData(target_port)
            if idx >= 0 and self.cb_ports.itemData(idx, PORT_ONLINE_ROLE) is not False:
                self.cb_ports.setCurrentIndex(idx)
            else:
                # 以离线占位项保留原绑定端口，防止后续保存覆盖掉项目绑定的串口号
                port_ok = False
                if self.cb_ports.count() == 1 and not self.cb_ports.itemData(0):
                    self.cb_ports.clear()
                self.cb_ports.addItem(f"{target_port} (未检测到)", target_port)
                new_idx = self.cb_ports.count() - 1
                self.cb_ports.setItemData(new_idx, False, PORT_ONLINE_ROLE)
                self.cb_ports.setCurrentIndex(new_idx)
        elif self.cb_ports.count() == 0:
            self.cb_ports.addItem("无可用串口", "")
            self.cb_ports.setItemData(0, False, PORT_ONLINE_ROLE)

        self.cb_baudrate.setCurrentText(str(cfg["baudrate"]))
        self.cb_parity.setCurrentText(code_to_parity(cfg["parity"]))
        self.cb_stopbits.setCurrentText(code_to_stopbits(cfg["stopbits"]))
        self._update_port_button_state()
        return port_ok

    def _update_project_summary(self):
        port = self.cb_ports.currentData() or "未选择"
        if port != "未选择" and not self._is_selected_port_online():
            port = f"{port} (未检测到)"
        baud = self.cb_baudrate.currentText().strip() or "-"
        parity = parity_to_code(self.cb_parity.currentText())
        stop = stopbits_to_code(self.cb_stopbits.currentText())
        self.lbl_project_summary.setText(f"串口: {port} · {baud} · 8{parity}{stop}")

    def _update_project_ui(self):
        """刷新项目下拉框、窗口标题与串口摘要"""
        names = list(self._store.get("projects", {}).keys())
        cur = self._store.get("current") or (names[0] if names else "")

        prev_suppress = self._suppress_save
        self._suppress_save = True
        try:
            self.cb_projects.clear()
            self.cb_projects.addItems(names)
            if cur:
                self.cb_projects.setCurrentText(cur)
        finally:
            self._suppress_save = prev_suppress

        self.setWindowTitle(f"Python 串口调试助手 - [{cur}]" if cur else "Python 串口调试助手")
        self._update_project_summary()
        self.btn_del_project.setEnabled(len(names) > 1)

    def _on_serial_cfg_changed(self, *_):
        """端口/波特率/校验位/停止位变化 -> 更新摘要并防抖写回当前项目"""
        self._update_port_button_state()
        self._update_project_summary()
        self._schedule_save()

    def _on_project_changed(self, index: int):
        if getattr(self, "_suppress_save", False):
            return
        name = self.cb_projects.currentText().strip()
        if name:
            self.switch_project(name)

    def switch_project(self, name: str):
        """切换项目：先保存当前项目，串口已开则断开，再回填新项目参数与规则（不自动打开）"""
        if not name or name == self._store.get("current"):
            return
        if name not in self._store.get("projects", {}):
            return

        self._commit_current_project_to_store()

        was_open = bool(self.ser and self.ser.is_open)
        if was_open:
            self.close_serial_port()

        self._store["current"] = name
        proj = self._store["projects"][name]
        self.rules = proj.get("rules") or []
        self.sends = proj.get("sends") or []

        self._suppress_save = True
        try:
            port_ok = self._apply_serial(proj.get("serial") or {})
            self._refresh_rules_table()
            self._refresh_sends_table()
            self._update_project_ui()
        finally:
            self._suppress_save = False

        self.save_rules_to_disk()

        bound = (proj.get("serial") or {}).get("port") or ""
        tip = f"已切换到项目「{name}」"
        if was_open:
            tip += "，串口已断开"
        if bound and not port_ok:
            tip += f"；未检测到 {bound}，请手动选择端口"
        self.status_bar.showMessage(tip, 8000)
        self._append_log_message(f"--- {tip} ---", color="#29b6f6")

    def _ask_project_name(self, title: str, default: str = "") -> str:
        name, ok = QInputDialog.getText(self, title, "项目名称:", text=default)
        if not ok:
            return ""
        name = (name or "").strip()
        if not name:
            QMessageBox.warning(self, "提示", "项目名称不能为空")
            return ""
        if name in self._store.get("projects", {}):
            QMessageBox.warning(self, "提示", f"项目「{name}」已存在")
            return ""
        return name

    def create_project(self):
        name = self._ask_project_name("新建项目")
        if not name:
            return
        self._commit_current_project_to_store()
        self._store["projects"][name] = {
            "serial": self._capture_serial(),
            "rules": self._default_sample_rules(),
            "sends": [],
        }
        self._suppress_save = True
        try:
            self.cb_projects.addItem(name)
        finally:
            self._suppress_save = False
        self.switch_project(name)

    def rename_project(self):
        old = self._store.get("current")
        if not old:
            return
        new, ok = QInputDialog.getText(self, "重命名项目", "新名称:", text=old)
        if not ok:
            return
        new = (new or "").strip()
        if not new or new == old:
            return
        if new in self._store["projects"]:
            QMessageBox.warning(self, "提示", f"项目「{new}」已存在")
            return

        self._commit_current_project_to_store()
        projects = self._store["projects"]
        projects[new] = projects.pop(old)
        self._store["current"] = new
        self.rules = projects[new].get("rules") or []
        self.sends = projects[new].get("sends") or []
        self._update_project_ui()
        self.save_rules_to_disk()
        self.status_bar.showMessage(f"项目已重命名为「{new}」", 5000)

    def duplicate_project(self):
        old = self._store.get("current")
        if not old:
            return
        name = self._ask_project_name("复制项目", f"{old}_副本")
        if not name:
            return

        self._commit_current_project_to_store()
        base = self._store["projects"][old]
        self._store["projects"][name] = {
            "serial": dict(base.get("serial") or {}),
            "rules": [dict(r) for r in (base.get("rules") or [])],
            "sends": [dict(s) for s in (base.get("sends") or [])],
        }
        self._suppress_save = True
        try:
            self.cb_projects.addItem(name)
        finally:
            self._suppress_save = False
        self.switch_project(name)

    def delete_project(self):
        cur = self._store.get("current")
        projects = self._store.get("projects", {})
        if not cur or len(projects) <= 1:
            QMessageBox.information(self, "提示", "至少需要保留一个项目")
            return

        reply = QMessageBox.question(
            self, "确认删除",
            f"确定删除项目「{cur}」及其全部应答规则吗？此操作不可撤销。",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return

        if self.ser and self.ser.is_open:
            self.close_serial_port()

        projects.pop(cur, None)
        new_cur = next(iter(projects))
        self._store["current"] = new_cur
        self.rules = projects[new_cur].get("rules") or []
        self.sends = projects[new_cur].get("sends") or []

        self._suppress_save = True
        try:
            self._apply_serial(projects[new_cur].get("serial") or {})
            self._refresh_rules_table()
            self._refresh_sends_table()
            self._update_project_ui()
        finally:
            self._suppress_save = False

        self.save_rules_to_disk()
        self.status_bar.showMessage(f"已删除项目「{cur}」，当前项目「{new_cur}」", 6000)

    def _bound_port_of_current_project(self) -> str:
        """当前项目绑定的串口号（未绑定返回空串）"""
        cur = self._store.get("current")
        proj = self._store.get("projects", {}).get(cur) if cur else None
        if isinstance(proj, dict):
            return (proj.get("serial") or {}).get("port") or ""
        return ""

    def refresh_port_list(self):
        """扫描当前系统的可用串口设备，尽量保住当前选择/项目绑定的端口"""
        keep = self.cb_ports.currentData() or self._bound_port_of_current_project()
        self._suppress_save = True
        try:
            self.cb_ports.clear()
            ports = serial.tools.list_ports.comports()
            for p in ports:
                self.cb_ports.addItem(f"{p.device} ({p.description})", p.device)
                self.cb_ports.setItemData(self.cb_ports.count() - 1, True, PORT_ONLINE_ROLE)

            if keep:
                idx = self.cb_ports.findData(keep)
                if idx >= 0:
                    self.cb_ports.setCurrentIndex(idx)
                else:
                    self.cb_ports.addItem(f"{keep} (未检测到)", keep)
                    new_idx = self.cb_ports.count() - 1
                    self.cb_ports.setItemData(new_idx, False, PORT_ONLINE_ROLE)
                    self.cb_ports.setCurrentIndex(new_idx)
            elif not ports:
                self.cb_ports.addItem("无可用串口", "")
                self.cb_ports.setItemData(0, False, PORT_ONLINE_ROLE)
        finally:
            self._suppress_save = False
        self._update_port_button_state()
        self._update_project_summary()

    def toggle_serial_port(self):
        """打开/关闭串口"""
        if self.ser and self.ser.is_open:
            self.close_serial_port()
        else:
            self.open_serial_port()

    def open_serial_port(self):
        port_dev = self.cb_ports.currentData()
        if not port_dev:
            QMessageBox.warning(self, "警告", "请选择有效的串口设备！")
            return
        if self.cb_ports.currentData(PORT_ONLINE_ROLE) is False:
            QMessageBox.warning(self, "警告", f"串口 {port_dev} 当前未检测到，请检查连接后点击刷新！")
            return

        try:
            baudrate = int(self.cb_baudrate.currentText().strip())
            if baudrate <= 0:
                raise ValueError("波特率必须大于 0")
        except ValueError:
            QMessageBox.warning(self, "警告", "请输入有效的正整数波特率！")
            return

        # 校验位（配置存代码 N/O/E，界面显示中文标签）
        parity = {
            "O": serial.PARITY_ODD,
            "E": serial.PARITY_EVEN,
        }.get(parity_to_code(self.cb_parity.currentText()), serial.PARITY_NONE)

        # 停止位
        stopbits = {
            "1.5": serial.STOPBITS_ONE_POINT_FIVE,
            "2": serial.STOPBITS_TWO,
        }.get(stopbits_to_code(self.cb_stopbits.currentText()), serial.STOPBITS_ONE)

        ser = None
        worker = None
        try:
            ser = serial.Serial(
                port=port_dev,
                baudrate=baudrate,
                parity=parity,
                stopbits=stopbits,
                timeout=0.05
            )
            # 创建后台工作线程
            worker = SerialWorker(ser)
            worker.received_signal.connect(self.on_data_received)
            worker.sent_signal.connect(self.on_data_sent)
            worker.replied_signal.connect(self.on_auto_replied)
            worker.error_signal.connect(self.on_serial_error)
            worker.stats_signal.connect(self.on_stats_updated)

            self.ser = ser
            self.worker = worker
            self._sync_rules_to_worker(save_immediately=False)
            self.worker.start()

            # UI 状态变更
            self.btn_toggle_port.setText("关闭串口")
            self.btn_toggle_port.setStyleSheet("font-weight: bold; height: 32px; background-color: #c62828; color: white;")
            self.cb_ports.setEnabled(False)
            self.cb_baudrate.setEnabled(False)
            self.cb_parity.setEnabled(False)
            self.cb_stopbits.setEnabled(False)
            self.btn_refresh.setEnabled(False)
            self.btn_send.setEnabled(True)
            self._update_send_buttons_state()
            self._update_port_button_state()

            self.status_bar.showMessage(f"已连接: {port_dev} @ {baudrate} bps")
            self._append_log_message(f"--- 串口已成功打开: {port_dev}, 波特率: {baudrate} ---", color="#4caf50")
        except Exception as e:
            if worker is not None:
                worker.stop()
            if ser is not None and ser.is_open:
                try:
                    ser.close()
                except Exception:
                    pass
            self.worker = None
            self.ser = None
            QMessageBox.critical(self, "错误", f"无法打开串口 {port_dev}:\n{str(e)}")

    def close_serial_port(self):
        if self.worker:
            self.worker.stop()
            self.worker = None

        if self.ser:
            if self.ser.is_open:
                try:
                    self.ser.close()
                except Exception:
                    pass
            self.ser = None

        self.btn_toggle_port.setText("打开串口")
        self.btn_toggle_port.setStyleSheet("font-weight: bold; height: 32px; background-color: #2e7d32; color: white;")
        self.cb_ports.setEnabled(True)
        self.cb_baudrate.setEnabled(True)
        self.cb_parity.setEnabled(True)
        self.cb_stopbits.setEnabled(True)
        self.btn_refresh.setEnabled(True)
        self.btn_send.setEnabled(False)
        self._update_send_buttons_state()
        self._update_port_button_state()

        self.status_bar.showMessage("串口已断开")
        self._append_log_message("--- 串口已关闭 ---", color="#ff9800")

    @pyqtSlot(bytes)
    def on_data_received(self, data: bytes):
        """接收到对端发来的数据"""
        prefix = ""
        if self.chk_rx_timestamp.isChecked():
            prefix = datetime.now().strftime("[%H:%M:%S.%f]")[:-3] + " [RX] "

        if self.chk_rx_hex.isChecked():
            content = bytes_to_hex_str(data)
        else:
            content = data.decode("utf-8", errors="replace")

        self._append_log_message(f"{prefix}{content}", color="#64b5f6")

    @pyqtSlot(bytes)
    def on_data_sent(self, data: bytes):
        pass

    @pyqtSlot(str, str)
    def on_auto_replied(self, trigger: str, reply: str):
        """命中自动应答规则时的醒目提示"""
        ts = datetime.now().strftime("[%H:%M:%S.%f]")[:-3]
        info = f"{ts} [🤖 自动应答] 命中: \"{trigger}\" -> 自动回复: \"{reply}\""
        self._append_log_message(info, color="#aed581")

    @pyqtSlot(str)
    def on_serial_error(self, err_msg: str):
        self._append_log_message(f"[错误] {err_msg}", color="#e57373")
        self.close_serial_port()

    @pyqtSlot(int, int)
    def on_stats_updated(self, rx_bytes: int, tx_bytes: int):
        self._pending_stats = (rx_bytes, tx_bytes)
        if not self._ui_flush_timer.isActive():
            self._ui_flush_timer.start()

    def _build_payload(self, text: str, is_hex: bool, append_crlf: bool):
        """把文本转成待发送字节；内容为空返回 None，HEX 非法时提示并返回 None"""
        text = (text or "").strip()
        if not text:
            return None
        if is_hex:
            try:
                data = hex_to_bytes(text)
            except Exception as e:
                QMessageBox.warning(self, "HEX格式错误", f"HEX输入有误，示例: 'AA 01 FF'\n{e}")
                return None
            return data + (b"\r\n" if append_crlf else b"")
        return (text + ("\r\n" if append_crlf else "")).encode("utf-8", errors="replace")

    def _do_send(self, data: bytes, is_hex: bool) -> bool:
        """统一发送出口：手动输入与发送配置预设共用；单次发送，不做自动/循环发送"""
        if not self.ser or not self.ser.is_open or not self.worker:
            self.status_bar.showMessage("串口未打开，无法发送", 3000)
            return False
        if not data:
            return False
        if not self.worker.send_data(data):
            return False
        ts = datetime.now().strftime("[%H:%M:%S.%f]")[:-3] if self.chk_rx_timestamp.isChecked() else ""
        if is_hex:
            display_text = bytes_to_hex_str(data)
        else:
            display_text = data.decode("utf-8", errors="replace").rstrip("\r\n")
        self._append_log_message(f"{ts} [TX] {display_text}", color="#ffb74d")
        return True

    def send_manual_data(self):
        """执行手动发送；发送后保留输入框内容，方便反复发送不同数据"""
        is_hex = self.chk_tx_hex.isChecked()
        data = self._build_payload(self.txt_tx.text(), is_hex, self.chk_tx_crlf.isChecked())
        if not data:
            return
        if self._do_send(data, is_hex):
            # 不清空输入框，仅把光标移到末尾，方便直接改动再发
            self.txt_tx.setCursorPosition(len(self.txt_tx.text()))

    # ---------------- 发送配置（多组预设内容，手动发送） ----------------
    def _refresh_sends_table(self):
        """按 self.sends 重建表格：第 0 列放发送按钮，其余列内容/HEX/加换行可编辑"""
        self.table_sends.blockSignals(True)
        self.table_sends.setRowCount(len(self.sends))
        self._send_buttons = []
        for row, preset in enumerate(self.sends):
            # 第 0 列放入不可编辑但可选中的 item，确保整行高亮覆盖到按钮列而不是从第 2 列才开始
            btn_cell_item = QTableWidgetItem()
            btn_cell_item.setFlags(Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            self.table_sends.setItem(row, 0, btn_cell_item)

            btn = QPushButton("发送")
            btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            btn.setStyleSheet(_SEND_BTN_QSS)
            btn.clicked.connect(lambda _checked=False, r=row: self._on_send_btn_clicked(r))
            self._send_buttons.append(btn)
            # 透明容器承载按钮，使第 0 列的整行选中底色在按钮四周完整透出
            holder = QWidget()
            holder.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
            holder.setStyleSheet("background: transparent;")
            holder_layout = QHBoxLayout(holder)
            holder_layout.setContentsMargins(6, 3, 6, 3)
            holder_layout.addWidget(btn)
            self.table_sends.setCellWidget(row, 0, holder)

            self.table_sends.setItem(row, 1, QTableWidgetItem(preset.get("data", "")))

            hex_item = QTableWidgetItem("")
            hex_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            hex_item.setCheckState(Qt.CheckState.Checked if preset.get("hex") else Qt.CheckState.Unchecked)
            self.table_sends.setItem(row, 2, hex_item)

            crlf_item = QTableWidgetItem("")
            crlf_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            crlf_item.setCheckState(
                Qt.CheckState.Checked if preset.get("append_crlf", True) else Qt.CheckState.Unchecked
            )
            self.table_sends.setItem(row, 3, crlf_item)

            self.table_sends.setItem(row, 4, QTableWidgetItem(preset.get("note", "")))
        self.table_sends.blockSignals(False)
        self._update_send_buttons_state()

    def _update_send_buttons_state(self):
        """串口未打开时禁用各行的发送按钮"""
        enabled = bool(self.ser and self.ser.is_open)
        for btn in getattr(self, "_send_buttons", []):
            btn.setEnabled(enabled)

    def _on_send_item_changed(self, item):
        """预设表格内容/勾选改动 -> 实时写回 self.sends 并落盘"""
        row, col = item.row(), item.column()
        if not (0 <= row < len(self.sends)):
            return
        preset = self.sends[row]
        if col == 1:
            preset["data"] = item.text()
        elif col == 2:
            preset["hex"] = (item.checkState() == Qt.CheckState.Checked)
        elif col == 3:
            preset["append_crlf"] = (item.checkState() == Qt.CheckState.Checked)
        elif col == 4:
            preset["note"] = item.text()
        else:
            return
        self._schedule_save()

    def _add_send_from_input(self):
        """把上方手动输入框的内容存为一条预设（HEX / 加换行按当前勾选状态）"""
        text = self.txt_tx.text().strip()
        if not text:
            QMessageBox.information(self, "提示", "上方「手动发送」输入框为空，请先输入内容")
            return
        is_hex = self.chk_tx_hex.isChecked()
        if is_hex:
            try:
                hex_to_bytes(text)
            except Exception as e:
                QMessageBox.warning(self, "HEX格式错误", f"当前内容不是合法 HEX：\n{e}")
                return
        self.sends.append({
            "data": text,
            "hex": is_hex,
            "append_crlf": self.chk_tx_crlf.isChecked(),
            "note": "",
        })
        self._refresh_sends_table()
        self.save_rules_to_disk()
        self.status_bar.showMessage(f"已添加第 {len(self.sends)} 条发送预设", 4000)

    def _add_empty_send(self):
        self.sends.append({"data": "", "hex": False, "append_crlf": True, "note": ""})
        self._refresh_sends_table()
        self.save_rules_to_disk()
        row = len(self.sends) - 1
        self.table_sends.setCurrentCell(row, 1)
        self.table_sends.editItem(self.table_sends.item(row, 1))

    def _delete_selected_send(self):
        rows = sorted({idx.row() for idx in self.table_sends.selectedIndexes()}, reverse=True)
        if not rows and self.table_sends.currentRow() >= 0:
            rows = [self.table_sends.currentRow()]
        if not rows:
            QMessageBox.information(self, "提示", "请先在「发送配置」表格中选择要删除的行")
            return
        for row in rows:
            if 0 <= row < len(self.sends):
                del self.sends[row]
        self._refresh_sends_table()
        self.save_rules_to_disk()
        self.status_bar.showMessage(f"已删除 {len(rows)} 条发送预设", 4000)

    def _clear_sends(self):
        if not self.sends:
            return
        reply = QMessageBox.question(
            self, "确认",
            f"确定清空当前项目的 {len(self.sends)} 条发送预设吗？",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            self.sends.clear()
            self._refresh_sends_table()
            self.save_rules_to_disk()

    def _on_send_btn_clicked(self, row: int):
        """点击行内「发送」按钮时同步选中该行并发送预设"""
        if 0 <= row < self.table_sends.rowCount():
            self.table_sends.selectRow(row)
        self._send_preset(row)

    def _send_preset(self, row: int):
        """发送指定行的预设内容（仅此一次）"""
        if not (0 <= row < len(self.sends)):
            return
        preset = self.sends[row]
        is_hex = bool(preset.get("hex"))
        data = self._build_payload(preset.get("data", ""), is_hex, bool(preset.get("append_crlf", True)))
        if not data:
            if not str(preset.get("data", "")).strip():
                self.status_bar.showMessage(f"第 {row + 1} 条预设内容为空，未发送", 3000)
            return
        if self._do_send(data, is_hex):
            note = str(preset.get("note", "")).strip()
            label = f"第 {row + 1} 条" + (f"（{note}）" if note else "")
            self.status_bar.showMessage(f"已发送{label}", 3000)

    def _get_log_format(self, color: str) -> QTextCharFormat:
        fmt = self._log_formats.get(color)
        if fmt is None:
            fmt = QTextCharFormat()
            fmt.setForeground(QColor(color))
            self._log_formats[color] = fmt
        return fmt

    def _append_log_message(self, message: str, color: str = "#d4d4d4"):
        self._pending_logs.append((message, color))
        if not self._ui_flush_timer.isActive():
            self._ui_flush_timer.start()

    def _flush_ui_updates(self):
        if self._pending_logs:
            doc = self.txt_rx.document()
            cursor = QTextCursor(doc)
            cursor.movePosition(QTextCursor.MoveOperation.End)
            is_empty = doc.isEmpty()

            cursor.beginEditBlock()
            while self._pending_logs:
                msg, color = self._pending_logs.popleft()
                if is_empty:
                    is_empty = False
                else:
                    cursor.insertBlock()
                cursor.setCharFormat(self._get_log_format(color))
                cursor.insertText(msg)
            cursor.endEditBlock()

            if self.chk_rx_autoscroll.isChecked():
                sb = self.txt_rx.verticalScrollBar()
                sb.setValue(sb.maximum())

        if self._pending_stats is not None:
            rx_bytes, tx_bytes = self._pending_stats
            self._pending_stats = None
            self.lbl_stats.setText(f"RX: {rx_bytes} Bytes | TX: {tx_bytes} Bytes")

        if not self._pending_logs and self._pending_stats is None:
            self._ui_flush_timer.stop()

    def clear_rx_window(self):
        self._pending_logs.clear()
        self.txt_rx.clear()

    def clear_stats(self):
        self._pending_stats = None
        if self.worker:
            self.worker.reset_stats()
        self.lbl_stats.setText("RX: 0 Bytes | TX: 0 Bytes")

    # ---------------- 自动应答规则管理逻辑 ----------------
    def _sync_rules_to_worker(self, *_args, save_immediately: bool = False):
        if self.worker:
            self.worker.update_rules(self.rules, self.chk_auto_reply.isChecked())
        # 实时落盘（高频修改走防抖，关键操作可立即落盘）
        if save_immediately:
            self.save_rules_to_disk()
        else:
            self._schedule_save()

    @staticmethod
    def _validate_rule_hex(rule: dict) -> tuple:
        """校验单条 HEX 规则的触发与应答字段，返回 (trigger_ok, reply_ok, err_msg)"""
        if str(rule.get("mode", "ASCII")).upper() != "HEX":
            return True, True, ""
        trigger_ok = True
        reply_ok = True
        errs = []
        trigger = str(rule.get("trigger", "")).strip()
        reply = str(rule.get("reply", "")).strip()
        if trigger:
            try:
                hex_to_bytes(trigger)
            except Exception as e:
                trigger_ok = False
                errs.append(f"触发 HEX 非法: {e}")
        if reply:
            try:
                hex_to_bytes(reply)
            except Exception as e:
                reply_ok = False
                errs.append(f"应答 HEX 非法: {e}")
        return trigger_ok, reply_ok, "；".join(errs)

    def _apply_rule_row_validation_style(self, row: int, rule: dict):
        """对非法 HEX 单元格标红并挂提示，合法则恢复默认样式"""
        trigger_ok, reply_ok, err_msg = self._validate_rule_hex(rule)
        err_brush = QBrush(QColor("#ffebee"))
        clear_brush = QBrush()
        prev_block = self.table_rules.blockSignals(True)
        try:
            t_item = self.table_rules.item(row, 1)
            if t_item is not None:
                t_item.setBackground(clear_brush if trigger_ok else err_brush)
                t_item.setToolTip("" if trigger_ok else err_msg)
            r_item = self.table_rules.item(row, 2)
            if r_item is not None:
                r_item.setBackground(clear_brush if reply_ok else err_brush)
                r_item.setToolTip("" if reply_ok else err_msg)
        finally:
            self.table_rules.blockSignals(prev_block)
        return trigger_ok and reply_ok, err_msg

    def _refresh_rules_table(self):
        self.table_rules.blockSignals(True)
        self.table_rules.setRowCount(len(self.rules))

        for row, rule in enumerate(self.rules):
            chk_item = QTableWidgetItem()
            chk_item.setFlags(Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled | Qt.ItemFlag.ItemIsSelectable)
            chk_item.setCheckState(Qt.CheckState.Checked if rule.get("enabled", True) else Qt.CheckState.Unchecked)
            self.table_rules.setItem(row, 0, chk_item)

            self.table_rules.setItem(row, 1, QTableWidgetItem(rule.get("trigger", "")))
            self.table_rules.setItem(row, 2, QTableWidgetItem(rule.get("reply", "")))
            self.table_rules.setItem(row, 3, QTableWidgetItem(rule.get("mode", "ASCII")))
            self.table_rules.setItem(row, 4, QTableWidgetItem("是" if rule.get("append_crlf", False) else "否"))
            self.table_rules.setItem(row, 5, QTableWidgetItem(str(rule.get("delay_ms", 0))))
            self.table_rules.setItem(row, 6, QTableWidgetItem(rule.get("note", "")))
            self._apply_rule_row_validation_style(row, rule)

        self.table_rules.blockSignals(False)
        self._sync_rules_to_worker(save_immediately=True)

    def _on_table_item_changed(self, item):
        """监听表格任意单元格修改，实时同步到 self.rules 并推送到后台线程立即生效"""
        row = item.row()
        col = item.column()
        if not (0 <= row < len(self.rules)):
            return

        rule = self.rules[row]

        if col == 0:
            rule["enabled"] = (item.checkState() == Qt.CheckState.Checked)
        elif col == 1:
            new_trigger = item.text().strip()
            if str(rule.get("mode", "ASCII")).upper() == "HEX" and new_trigger:
                try:
                    hex_to_bytes(new_trigger)
                except Exception as e:
                    QMessageBox.warning(self, "HEX格式校验失败", f"触发条件不是合法十六进制 (如 AA BB 01):\n{e}")
                    self.table_rules.blockSignals(True)
                    item.setText(rule.get("trigger", ""))
                    self.table_rules.blockSignals(False)
                    return
            rule["trigger"] = new_trigger
        elif col == 2:
            new_reply = item.text()
            if str(rule.get("mode", "ASCII")).upper() == "HEX" and new_reply.strip():
                try:
                    hex_to_bytes(new_reply)
                except Exception as e:
                    QMessageBox.warning(self, "HEX格式校验失败", f"应答内容不是合法十六进制 (如 01 03 02 FF):\n{e}")
                    self.table_rules.blockSignals(True)
                    item.setText(rule.get("reply", ""))
                    self.table_rules.blockSignals(False)
                    return
            rule["reply"] = new_reply
        elif col == 3:
            val = item.text().strip().upper()
            rule["mode"] = "HEX" if val in ["HEX", "H", "16"] else "ASCII"
            self.table_rules.blockSignals(True)
            item.setText(rule["mode"])
            self.table_rules.blockSignals(False)
        elif col == 4:
            val = item.text().strip().lower()
            rule["append_crlf"] = val in ["是", "y", "yes", "true", "1"]
            self.table_rules.blockSignals(True)
            item.setText("是" if rule["append_crlf"] else "否")
            self.table_rules.blockSignals(False)
        elif col == 5:
            try:
                rule["delay_ms"] = max(0, int(item.text().strip()))
            except ValueError:
                rule["delay_ms"] = 0
            self.table_rules.blockSignals(True)
            item.setText(str(rule["delay_ms"]))
            self.table_rules.blockSignals(False)
        elif col == 6:
            rule["note"] = item.text()

        ok, err_msg = self._apply_rule_row_validation_style(row, rule)
        self._sync_rules_to_worker(save_immediately=False)
        if not ok:
            self.status_bar.showMessage(f"第 {row + 1} 行 HEX 格式有误（暂不会生效）: {err_msg}", 5000)
        else:
            self.status_bar.showMessage(f"第 {row + 1} 行规则已修改并实时生效！", 3000)

    def add_rule_from_ui(self):
        trigger = self.rule_trigger_edit.text().strip()
        reply = self.rule_reply_edit.text()
        mode = self.rule_mode_combo.currentText()
        append_crlf = self.rule_crlf_chk.isChecked()
        delay_ms = self.rule_delay_spin.value()

        if not trigger:
            QMessageBox.warning(self, "提示", "触发内容不能为空！")
            return

        if mode == "HEX":
            try:
                hex_to_bytes(trigger)
                hex_to_bytes(reply)
            except Exception as e:
                QMessageBox.warning(self, "HEX格式校验失败", f"请确保触发与应答内容均为合法十六进制字符 (如 AA BB 01):\n{e}")
                return

        new_rule = {
            "enabled": True,
            "trigger": trigger,
            "reply": reply,
            "mode": mode,
            "append_crlf": append_crlf,
            "delay_ms": delay_ms,
            "note": ""
        }
        self.rules.append(new_rule)
        self._refresh_rules_table()

        self.rule_trigger_edit.clear()
        self.rule_reply_edit.clear()

    def delete_selected_rule(self):
        selected_rows = sorted(set(index.row() for index in self.table_rules.selectedIndexes()), reverse=True)
        if not selected_rows:
            QMessageBox.information(self, "提示", "请先在表格中选择要删除的规则行")
            return
        for row in selected_rows:
            del self.rules[row]
        self._refresh_rules_table()

    def clear_all_rules(self):
        if not self.rules:
            return
        reply = QMessageBox.question(self, "确认", "确定清空全部自动应答规则吗？", QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        if reply == QMessageBox.StandardButton.Yes:
            self.rules.clear()
            self._refresh_rules_table()

    def export_rules_json(self):
        """导出当前项目的规则数组（不含串口参数），默认文件名 <项目名>.json"""
        cur = self._store.get("current") or DEFAULT_PROJECT
        default_path = os.path.join(APP_DIR, f"{cur}.json")
        path, _ = QFileDialog.getSaveFileName(self, f"导出项目「{cur}」规则", default_path, "JSON Files (*.json)")
        if not path:
            return
        if os.path.abspath(path) == os.path.abspath(self._rules_path):
            QMessageBox.warning(
                self, "路径不可用",
                f"{os.path.basename(self._rules_path)} 是多项目主配置文件，不能作为规则导出目标，请另选文件名。"
            )
            return
        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(self.rules, f, indent=2, ensure_ascii=False)
            QMessageBox.information(self, "导出成功", f"项目「{cur}」的 {len(self.rules)} 条规则已保存至:\n{path}")
        except Exception as e:
            QMessageBox.critical(self, "导出失败", str(e))

    def import_rules_json(self):
        """把规则数组导入到当前项目（覆盖该项目现有规则）"""
        cur = self._store.get("current") or DEFAULT_PROJECT
        path, _ = QFileDialog.getOpenFileName(self, f"导入规则到项目「{cur}」", APP_DIR, "JSON Files (*.json)")
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, list):
                QMessageBox.warning(self, "文件格式错误", "导入的 JSON 必须为规则数组")
                return
            self.rules = [r for r in data if isinstance(r, dict)]
            self._refresh_rules_table()  # 内部会把导入结果实时落盘到当前项目
            QMessageBox.information(
                self, "导入成功",
                f"已向项目「{cur}」导入 {len(self.rules)} 条应答规则（原规则已被替换）"
            )
        except Exception as e:
            QMessageBox.critical(self, "导入失败", str(e))

    def closeEvent(self, event):
        """窗口关闭时落盘未保存配置并安全释放串口连接"""
        if self._save_timer.isActive():
            self.save_rules_to_disk()
        if self._ui_flush_timer.isActive():
            self._ui_flush_timer.stop()
        self.close_serial_port()
        event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    window = SerialToolWindow()
    window.show()
    sys.exit(app.exec())
