# SerialTool — Python 串口调试助手

基于 **PyQt6** 与 **pyserial** 开发的跨平台串口调试工具，面向嵌入式与上位机联调场景，提供**多项目档案管理**、**异步自动应答规则引擎**以及**多组发送预设**能力。

---

## 核心功能

### 1. 串口基础收发
- 自动扫描可用串口并支持一键刷新；项目绑定的串口未接入时以离线状态保留，避免配置被静默覆盖。
- 支持常用波特率（9600 ~ 921600）与自定义正整数波特率校验，支持校验位（None / Odd / Even）与停止位（1 / 1.5 / 2）配置。
- 接收监视窗支持 **ASCII 文本** 与 **HEX 十六进制** 格式查看、毫秒级时间戳、自动滚屏、收发字节统计与一键清空。
- 接收区基于 `QPlainTextEdit` 实现，内置 `5000` 行上限与 `40ms` 批量节流刷新，高频数据流下保持流畅且完整保留特殊字符（无 HTML 转义丢失）。
- 手动发送支持常规文本与 HEX 字节发送、自动追加 `\r\n`，发送后保留输入框内容便于微调重发。

### 2. 多项目档案管理
- 支持**新建、切换、重命名、复制、删除**项目，每个项目独立保存串口参数、自动应答规则与发送预设。
- 配置自动持久化至 `serial_rules.json`（v2 Schema），采用防抖与临时文件原子替换写入，兼容 v1 纯规则数组自动备份迁移。

### 3. 自动应答规则引擎
- 支持 **ASCII（UTF-8 / GBK）** 与 **HEX 二进制**双模式匹配，更新规则时预编译字节模式，流式缓冲自动处理串口分包/粘包与同包多帧触发。
- 支持每条规则独立配置启停、是否追加 `\r\n`、备注以及 **0 ~ 10000 ms 非阻塞异步延时回复**（延时期间不阻塞串口读取，关闭串口可立即取消待发任务）。
- 支持表格内双击直接编辑并实时校验 HEX 格式，支持将当前项目规则导出/导入为 JSON 文件。

### 4. 发送配置（预设指令）
- 支持维护多组常用发送预设（含内容、HEX 开关、加换行开关、备注），一键点击行内「发送」按钮即可单次发出。
- 可直接将上方手动输入框的内容及选项一键存为预设。

---

## 目录结构

```text
serialTool/
├── README.md                  # 项目说明文档
├── requirements.txt           # Python 运行依赖
├── build_exe.bat              # Windows 一键打包脚本（PyInstaller onedir）
├── .gitignore
├── ico/
│   └── SerialTool.ico         # 程序图标
└── serial_tool/
    ├── serial_tool.py         # 主程序入口
    ├── serial_rules.json      # 多项目配置文件（运行时自动读写）
    ├── test_responder.py      # 自动化回归测试（虚拟串口 + 无头 Qt）
    └── README.md              # 子目录快速说明
```

---

## 快速开始

### 1. 安装依赖

建议使用 Python 3.10 及以上版本：

```bash
pip install -r requirements.txt
```

### 2. 启动程序

```bash
python serial_tool/serial_tool.py
```

---

## 自动化测试

在 Linux / macOS 环境下可直接运行虚拟串口与无头 Qt 回归测试（验证自动应答、异步延时、流式匹配、离线端口保护、日志上限、HEX 校验、防抖写盘及表格交互）：

```bash
python serial_tool/test_responder.py
```

---

## Windows 打包为可执行程序

### 方式一：使用仓库自带脚本（推荐）

仓库根目录提供了 [build_exe.bat](build_exe.bat)，使用 PyInstaller 以 `onedir` 模式打包：

1. 按本机环境修改脚本顶部的 `CONDA_ROOT` 与 `ENV_NAME`（确保该环境已安装 `PyQt6`、`pyserial`、`pyinstaller`）。
2. 双击或在命令行运行 `build_exe.bat`。
3. 脚本会自动将现有 `serial_rules.json` 备份到 `config_backup\`，构建完成后还原到 `dist\串口工具\serial_rules.json`。
4. 构建产物位于 `dist\串口工具\串口工具.exe`，分发时请压缩整个 `dist\串口工具\` 目录。

### 方式二：通用 PyInstaller 命令

```bash
pip install pyinstaller
pyinstaller --noconfirm --clean --onedir --windowed \
  --name "串口工具" \
  --icon "ico/SerialTool.ico" \
  --add-data "ico/SerialTool.ico;." \
  serial_tool/serial_tool.py
```

> 注：Linux / macOS 下 `--add-data` 的路径分隔符需将 `;` 替换为 `:`。

---

## 配置文件说明

- 程序会在自身所在目录自动读写 `serial_rules.json`：
  - **源码运行**：位于 `serial_tool/serial_rules.json`
  - **打包运行**：位于 `串口工具.exe` 同级目录
- 若配置文件损坏或结构无法识别，启动时会自动备份原文件为 `.bak` 后再回退至默认项目，避免数据丢失。
