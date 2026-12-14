#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
自动化测试脚本：使用虚拟串口与无头 Qt 验证自动应答、并发稳定性、配置保护与性能上限
"""
import json
import os
import pty
import select
import tempfile
import time
from unittest.mock import patch

import serial

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PyQt6.QtWidgets import QApplication, QMessageBox

import serial_tool
from serial_tool import MAX_LOG_LINES, PORT_ONLINE_ROLE, SerialToolWindow, SerialWorker


def _read_with_timeout(fd: int, timeout: float = 0.5, expected: bytes | None = None) -> bytes:
    """带超时的非阻塞读取，防止用例失败时永久卡死"""
    buf = bytearray()
    deadline = time.monotonic() + timeout
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        rlist, _, _ = select.select([fd], [], [], remaining)
        if not rlist:
            break
        chunk = os.read(fd, 4096)
        if not chunk:
            break
        buf.extend(chunk)
        if expected is not None and expected in buf:
            break
    return bytes(buf)


def test_auto_reply_and_concurrency():
    master, slave = pty.openpty()
    slave_name = os.ttyname(slave)
    print(f"创建虚拟串口: {slave_name}")

    ser = serial.Serial(slave_name, 115200, timeout=0.05)
    worker = SerialWorker(ser)
    try:
        rules = [
            {"enabled": True, "trigger": "PING", "reply": "PONG", "mode": "ASCII", "append_crlf": True, "delay_ms": 0},
            {"enabled": True, "trigger": "AT", "reply": "OK", "mode": "ASCII", "append_crlf": True, "delay_ms": 0},
            {"enabled": True, "trigger": "01 03", "reply": "01 03 02 FF FF", "mode": "HEX", "append_crlf": False, "delay_ms": 0},
            {"enabled": True, "trigger": "SLOW", "reply": "DONE", "mode": "ASCII", "append_crlf": True, "delay_ms": 250},
            {"enabled": True, "trigger": "VERYSLOW", "reply": "NEVER", "mode": "ASCII", "append_crlf": True, "delay_ms": 5000},
        ]
        worker.update_rules(rules, auto_reply_enabled=True)
        worker.start()

        # 1. 基础 ASCII 触发
        os.write(master, b"PING\r\n")
        res1 = _read_with_timeout(master, timeout=0.5, expected=b"PONG\r\n")
        assert b"PONG\r\n" in res1, f"预期 PONG\\r\\n，实际: {res1!r}"

        # 2. 基础 HEX 触发
        os.write(master, bytes.fromhex("01030001"))
        res2 = _read_with_timeout(master, timeout=0.5, expected=bytes.fromhex("010302FFFF"))
        assert bytes.fromhex("010302FFFF") in res2, f"预期 01 03 02 ff ff，实际: {res2.hex(' ')}"

        # 3. 多规则逆序到达不漏匹配（规则顺序 PING 在 AT 前，输入先 AT 后 PING）
        os.write(master, b"AT\r\nPING\r\n")
        res3 = _read_with_timeout(master, timeout=0.5, expected=b"PONG\r\n")
        assert b"OK\r\n" in res3 and b"PONG\r\n" in res3, f"多规则顺序匹配失败: {res3!r}"
        assert res3.index(b"OK\r\n") < res3.index(b"PONG\r\n"), f"应按流顺序先回复 OK 再回复 PONG: {res3!r}"

        # 4. 同包重复触发 + 分包拼接
        os.write(master, b"PING\r\nPING\r\nPI")
        res4 = _read_with_timeout(master, timeout=0.5, expected=b"PONG\r\nPONG\r\n")
        assert res4.count(b"PONG\r\n") == 2, f"同包重复触发失败: {res4!r}"
        os.write(master, b"NG")
        res4b = _read_with_timeout(master, timeout=0.5, expected=b"PONG\r\n")
        assert b"PONG\r\n" in res4b, f"分包拼接触发失败: {res4b!r}"

        # 5. 异步延时不阻塞串口读取：先发 250ms 延时 SLOW，紧接着发 0ms PING，PING 应立即回复
        t0 = time.monotonic()
        os.write(master, b"SLOW\r\n")
        time.sleep(0.03)
        os.write(master, b"PING\r\n")
        res5_fast = _read_with_timeout(master, timeout=0.18, expected=b"PONG\r\n")
        fast_elapsed = time.monotonic() - t0
        assert b"PONG\r\n" in res5_fast, f"延时规则阻塞了后续快速规则: {res5_fast!r}"
        assert fast_elapsed < 0.22, f"快速规则响应过慢 ({fast_elapsed:.3f}s)"
        assert b"DONE\r\n" not in res5_fast, f"延时规则过早回复: {res5_fast!r}"

        res5_slow = _read_with_timeout(master, timeout=0.5, expected=b"DONE\r\n")
        assert b"DONE\r\n" in res5_slow, f"延时规则未按期回复: {res5_slow!r}"

        # 6. 线程安全计数重置
        assert worker.rx_total > 0 and worker.tx_total > 0
        worker.reset_stats()
        assert worker.rx_total == 0 and worker.tx_total == 0

        # 7. 关闭自动应答后残留缓存不误触发
        os.write(master, b"PI")
        time.sleep(0.05)
        worker.update_rules(rules, auto_reply_enabled=False)
        worker.update_rules(rules, auto_reply_enabled=True)
        os.write(master, b"NG")
        res7 = _read_with_timeout(master, timeout=0.15)
        assert b"PONG\r\n" not in res7, f"切换规则后残留缓存误触发: {res7!r}"

        # 8. stop() 立即取消 5000ms 待发延时回复且快速退出
        os.write(master, b"VERYSLOW\r\n")
        time.sleep(0.05)
        t_stop = time.monotonic()
        worker.stop()
        stop_elapsed = time.monotonic() - t_stop
        assert stop_elapsed < 0.3, f"worker.stop() 被长延时阻塞 ({stop_elapsed:.3f}s)"
        res8 = _read_with_timeout(master, timeout=0.1)
        assert b"NEVER" not in res8, f"已取消的延时回复仍被发出: {res8!r}"
    finally:
        worker.stop()
        ser.close()
        os.close(master)
        os.close(slave)

    print("✅ 虚拟串口自动应答、异步延时、流式匹配与并发取消测试全部通过！")


def test_ui_stability_and_performance():
    app = QApplication.instance() or QApplication([])

    with tempfile.TemporaryDirectory() as tmpdir:
        cfg_path = os.path.join(tmpdir, "serial_rules.json")
        initial_cfg = {
            "schema": 2,
            "current": "距离传感器",
            "projects": {
                "默认项目": {
                    "serial": {"port": "COM1", "baudrate": 9600, "parity": "N", "stopbits": "1"},
                    "rules": [{"enabled": True, "trigger": "PING", "reply": "PONG", "mode": "ASCII", "append_crlf": True, "delay_ms": 0}],
                    "sends": [],
                },
                "距离传感器": {
                    "serial": {"port": "COM99", "baudrate": 115200, "parity": "N", "stopbits": "1"},
                    "rules": [{"enabled": True, "trigger": "01 03", "reply": "01 03 02 FF FF", "mode": "HEX", "append_crlf": False, "delay_ms": 0}],
                    "sends": [],
                },
            },
        }
        with open(cfg_path, "w", encoding="utf-8") as f:
            json.dump(initial_cfg, f, indent=2, ensure_ascii=False)
        orig_mtime = os.path.getmtime(cfg_path)

        with patch.object(serial_tool, "RULES_PATH", cfg_path), \
             patch.object(serial.tools.list_ports, "comports", return_value=[]):
            win = SerialToolWindow()
            try:
                # 1. 启动不重写合法的既有配置文件
                assert os.path.getmtime(cfg_path) == orig_mtime, "合法 v2 配置启动时不应被无故重写"

                # 2. 离线绑定端口保留，不会在保存/切换项目时被清空
                assert win.cb_ports.currentData() == "COM99"
                assert win.cb_ports.currentData(PORT_ONLINE_ROLE) is False
                assert not win.btn_toggle_port.isEnabled()
                win.switch_project("默认项目")
                assert win.cb_ports.currentData() == "COM1"
                with open(cfg_path, "r", encoding="utf-8") as f:
                    saved = json.load(f)
                assert saved["projects"]["距离传感器"]["serial"]["port"] == "COM99", "离线绑定端口被静默覆盖！"
                assert saved["projects"]["默认项目"]["serial"]["port"] == "COM1"

                # 3. 非法自定义波特率不会抛出异常
                win.cb_ports.addItem("FAKE_ONLINE", "/dev/fake")
                win.cb_ports.setItemData(win.cb_ports.count() - 1, True, PORT_ONLINE_ROLE)
                win.cb_ports.setCurrentIndex(win.cb_ports.count() - 1)
                win.cb_baudrate.setCurrentText("not_a_number")
                with patch.object(QMessageBox, "warning") as mock_warn:
                    win.open_serial_port()
                    assert mock_warn.called, "非法波特率应弹出警告而非崩溃"
                    assert win.ser is None

                # 4. HTML 特殊字符原文保留（不被吞标签、不折叠空格）
                win.clear_rx_window()
                raw_payload = "<OK> & <b>bold</b>   keep-spaces"
                win._append_log_message(raw_payload, color="#64b5f6")
                win._flush_ui_updates()
                assert raw_payload in win.txt_rx.toPlainText(), f"HTML 内容被篡改: {win.txt_rx.toPlainText()!r}"

                # 5. 日志最大行数上限生效，防止内存无限增长
                win.clear_rx_window()
                for i in range(MAX_LOG_LINES + 500):
                    win._append_log_message(f"line-{i}")
                win._flush_ui_updates()
                assert win.txt_rx.blockCount() <= MAX_LOG_LINES, f"超出最大行数限制: {win.txt_rx.blockCount()}"

                # 6. 表格内编辑非法 HEX 时拦截并回滚
                win.switch_project("距离传感器")
                with patch.object(QMessageBox, "warning") as mock_warn:
                    win.table_rules.item(0, 1).setText("ZZ GG")
                    assert mock_warn.called, "非法 HEX 编辑应给出警告"
                    assert win.rules[0]["trigger"] == "01 03", "非法 HEX 编辑未回滚原值"
                    assert win.table_rules.item(0, 1).text() == "01 03"

                # 7. 防抖写盘生效：连续修改波特率只触发定时器，不立即同步写盘
                with patch.object(win, "save_rules_to_disk", wraps=win.save_rules_to_disk) as mock_save:
                    win.cb_baudrate.setCurrentText("1")
                    win.cb_baudrate.setCurrentText("11")
                    win.cb_baudrate.setCurrentText("115200")
                    assert mock_save.call_count == 0, "高频编辑期间不应同步反复写盘"
                    assert win._save_timer.isActive()

                # 8. 发送配置表第 0 列按钮单元格参与整行选中，避免高亮断层
                win._add_empty_send()
                win.table_sends.selectRow(0)
                assert win.table_sends.item(0, 0) is not None
                assert win.table_sends.item(0, 0).isSelected(), "发送配置第 0 列未参与整行高亮"
                assert win.table_sends.item(0, 1).isSelected()

                # 9. 空文本单元格（自动应答备注、发送配置内容/备注）绝不可被误判为勾选框
                delegate = serial_tool._PlainItemDelegate
                rule_enable_idx = win.table_rules.model().index(0, 0)
                rule_note_idx = win.table_rules.model().index(0, 6)
                send_data_idx = win.table_sends.model().index(0, 1)
                send_hex_idx = win.table_sends.model().index(0, 2)
                send_crlf_idx = win.table_sends.model().index(0, 3)
                send_note_idx = win.table_sends.model().index(0, 4)
                assert delegate._is_centered_check_cell(rule_enable_idx) is True
                assert delegate._is_centered_check_cell(rule_note_idx) is False, "自动应答备注列误判为勾选框！"
                assert delegate._is_centered_check_cell(send_data_idx) is False, "发送配置空内容列误判为勾选框！"
                assert delegate._is_centered_check_cell(send_note_idx) is False, "发送配置空备注列误判为勾选框！"
                assert delegate._is_centered_check_cell(send_hex_idx) is True
                assert delegate._is_centered_check_cell(send_crlf_idx) is True

                # 10. 勾选态与未勾选态自绘视觉清晰区分（勾选为蓝底白勾，未勾选为白底灰框）
                win.show()
                app.processEvents()
                sends_img = win.table_sends.viewport().grab().toImage()
                hex_rect = win.table_sends.visualItemRect(win.table_sends.item(0, 2))   # Unchecked
                crlf_rect = win.table_sends.visualItemRect(win.table_sends.item(0, 3))  # Checked
                # 未勾选方框中心应为纯白 #ffffff
                assert sends_img.pixelColor(hex_rect.center()).name() == "#ffffff", "未勾选方框内部应为白色"
                # 勾选方框内应同时存在蓝色填充与白色对勾像素
                checked_colors = {
                    sends_img.pixelColor(x, y).name()
                    for x in range(crlf_rect.center().x() - 6, crlf_rect.center().x() + 7)
                    for y in range(crlf_rect.center().y() - 6, crlf_rect.center().y() + 7)
                }
                assert "#2563eb" in checked_colors, f"勾选框缺少蓝色填充: {checked_colors}"
                assert "#ffffff" in checked_colors, f"勾选框缺少白色对勾: {checked_colors}"
            finally:
                win.close()

    app.processEvents()
    print("✅ UI 离线端口保护、波特率校验、HTML 转义、日志行数上限、HEX 校验与防抖写盘测试全部通过！")


if __name__ == "__main__":
    test_auto_reply_and_concurrency()
    test_ui_stability_and_performance()
    print("\n🎉 全部自动化测试通过！")
