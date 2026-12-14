#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
自动化测试脚本：使用虚拟串口验证自动应答逻辑
"""
import pty
import os
import time
import serial
from serial_tool import SerialWorker

def test_auto_reply():
    # 使用 openpty 创建一对虚拟串口描述符
    master, slave = pty.openpty()
    slave_name = os.ttyname(slave)
    print(f"创建虚拟串口: {slave_name}")

    # 打开 slave 端作为通信串口
    ser = serial.Serial(slave_name, 115200, timeout=0.1)

    # 启动工作线程
    worker = SerialWorker(ser)
    rules = [
        {"enabled": True, "trigger": "PING", "reply": "PONG", "mode": "ASCII", "append_crlf": True, "delay_ms": 0},
        {"enabled": True, "trigger": "01 03", "reply": "01 03 02 FF FF", "mode": "HEX", "append_crlf": False, "delay_ms": 0},
    ]
    worker.update_rules(rules, auto_reply_enabled=True)
    worker.start()

    # 1. 测试 ASCII 触发与应答: 写入 "PING\r\n"
    print("测试 1: 向串口发送 'PING'")
    os.write(master, b"PING\r\n")
    time.sleep(0.1)
    res1 = os.read(master, 1024)
    print(f"收到应答 1: {res1}")
    assert b"PONG\r\n" in res1, f"预期 PONG\\r\\n，实际收到: {res1}"

    # 2. 测试 HEX 触发与应答: 写入 b"\x01\x03\x00\x01"
    print("测试 2: 向串口发送 HEX '01 03 00 01'")
    os.write(master, bytes.fromhex("01030001"))
    time.sleep(0.1)
    res2 = os.read(master, 1024)
    print(f"收到应答 2 (HEX): {res2.hex(' ')}")
    assert bytes.fromhex("010302FFFF") in res2, f"预期 01 03 02 ff ff，实际收到: {res2.hex(' ')}"

    worker.stop()
    ser.close()
    os.close(master)
    os.close(slave)
    print("\n✅ 所有自动应答测试全部通过！")

if __name__ == "__main__":
    test_auto_reply()
