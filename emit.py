import sys
import time
import socket
import os
from datetime import datetime
from PyQt5.QtGui import QIcon, QColor
import xml.etree.ElementTree as ET
from xml.dom import minidom
from ctypes import Structure, c_uint8, sizeof, c_uint32
from PyQt5.QtCore import QObject, QTimer, Qt
from PyQt5.QtWidgets import (
    QApplication, QWidget, QPushButton, QVBoxLayout, QFileDialog, QMessageBox,
    QGroupBox, QLineEdit, QLabel, QComboBox, QListWidget, QHBoxLayout, QGridLayout,
    QListWidgetItem, QSplitter
)
from PyQt5.QtNetwork import QUdpSocket, QHostAddress

# --- 全局指令定义 ---

# 故障查询指令
fault_query_command = bytes([0x02, 0x54, 0x45, 0x03])
# 参数查询指令
parameter_query_command = bytes([0x02, 0x52, 0x60, 0x03])
# 功放开机指令
start_command = bytes([0x02, 0x79, 0x00, 0x03])
# 功放关机指令
standby_command = bytes([0x02, 0x79, 0x01, 0x03])

# 功率对应的命令字典
power_commands = {
    "200W": (0x02, 0x00), "400W": (0x04, 0x00), "600W": (0x06, 0x00),
    "800W": (0x08, 0x00), "1000W": (0x10, 0x00), "1200W": (0x12, 0x00),
    "1400W": (0x14, 0x00), "1600W": (0x16, 0x00), "1800W": (0x18, 0x00),
    "2000W": (0x20, 0x00)
}


# --- 辅助函数 ---

def get_local_ips():
    """获取本机所有非环回的IPv4地址列表，优先192.168.1.x"""
    ips = []
    preferred_ips = []  # 存储优先IP

    try:
        hostname = socket.gethostname()
        addr_info = socket.getaddrinfo(hostname, None)
        for item in addr_info:
            if item[0] == socket.AF_INET:
                ip = item[4][0]
                if ip != '127.0.0.1' and ip not in ips:
                    # 优先处理192.168.1.x地址
                    if ip.startswith('192.168.1.'):
                        preferred_ips.append(ip)
                    else:
                        ips.append(ip)
    except socket.gaierror:
        # 备用方法
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip not in ips and ip not in preferred_ips:
                if ip.startswith('192.168.1.'):
                    preferred_ips.append(ip)
                else:
                    ips.append(ip)
            s.close()
        except Exception:
            pass

    # 合并列表，优先IP在前
    all_ips = preferred_ips + ips

    if not all_ips:
        all_ips.append('127.0.0.1')  # 如果找不到，则回退

    return all_ips


def bytes_to_hex_string(byte_data):
    """将字节数组转换为十六进制字符串以便显示。"""
    return ' '.join(f'{b:02X}' for b in byte_data)


def from_7bit_bytes(low_byte, high_byte, resolution):
    """从两个7位编码的字节中解码出一个14位的值。"""
    low_value = low_byte & 0x7F
    high_value = high_byte & 0x7F
    scaled_value = (high_value << 7) | low_value
    return scaled_value / resolution


def format_frequency_command(frequency_mhz):
    """格式化频率设置指令。"""
    frequency_str = f"{frequency_mhz:05.3f}".replace('.', '')
    frequency_str = frequency_str.zfill(5)[:5]
    command = bytes([0x02, 0x4E] + [ord(c) for c in frequency_str] + [0x03])
    return command


def format_power_command(power):
    """格式化功率定标指令。"""
    xx, yy = power_commands.get(power, (0, 0))
    return bytes([0x02, 0x56, xx, yy, 0x03])


def format_power_command1(power):
    """格式化功率设置指令。"""
    xx, yy = power_commands.get(power, (0, 0))
    return bytes([0x02, 0x6d, xx, yy, 0x03])


# --- XML配置保存与加载 ---

def save_file(file_name, widget):
    """将UI控件的状态保存到XML文件。"""
    root = ET.Element("TransmitterUIState")
    for child in widget.findChildren(QWidget):
        if not child.objectName():
            continue
        widget_element = ET.SubElement(root, "Widget")
        widget_element.set("class", child.__class__.__name__)
        widget_element.set("name", child.objectName())
        if isinstance(child, QLineEdit):
            widget_element.set("text", child.text())
        elif isinstance(child, QComboBox):
            widget_element.set("currentIndex", str(child.currentIndex()))

    rough_string = ET.tostring(root, 'utf-8')
    reparsed = minidom.parseString(rough_string)
    with open(file_name, "w", encoding="utf-8") as f:
        f.write(reparsed.toprettyxml(indent="  "))


def load_file(file_name, widget):
    """从XML文件加载UI控件的状态。"""
    try:
        tree = ET.parse(file_name)
        root = tree.getroot()
        for widget_element in root.findall("Widget"):
            name = widget_element.get("name")
            child = widget.findChild(QWidget, name)
            if child:
                if isinstance(child, QLineEdit):
                    child.setText(widget_element.get("text", ""))
                elif isinstance(child, QComboBox):
                    child.setCurrentIndex(int(widget_element.get("currentIndex", "0")))
    except Exception as e:
        print(f"加载文件错误: {e}")


# --- 主窗口类 ---

class TransmitterControl(QWidget):
    def __init__(self, parent=None):
        super(TransmitterControl, self).__init__(parent)
        self.setWindowTitle("双发射机控制面板")
        self.setWindowIcon(QIcon("setting.png"))
        # 新增设备连接状态
        self.tx1_connected = False
        self.tx2_connected = False
        # 定义网络地址
        self.m_strUpperComputerIPs = get_local_ips()
        self.m_strUpperComputerIP = self.m_strUpperComputerIPs[0] if self.m_strUpperComputerIPs else '127.0.0.1'
        self.m_strSendIP1 = "192.168.1.15"
        self.m_strSendIP2 = "192.168.1.16"

        self.setup_ui()
        self.setup_network()
        self.connect_signals()
        self.apply_stylesheet()

    def apply_stylesheet(self):
        """应用全局样式表来调整UI尺寸和字体。"""
        self.setStyleSheet("""
            QWidget {
                font-size: 12pt;
            }
            QGroupBox {
                font-size: 14pt;
                font-weight: bold;
            }
            QPushButton, QLineEdit, QComboBox {
                min-height: 35px;
                padding: 5px;
            }
            QPushButton {
                min-width: 90px;
            }
            QListWidget {
                font-size: 10pt;
            }
        """)

    def setup_ui(self):
        """创建并布局所有UI控件。"""
        main_layout = QVBoxLayout(self)

        # IP地址选择
        ip_selection_layout = QHBoxLayout()
        ip_selection_layout.addWidget(QLabel("本机监听IP:"))
        self.ip_combo = QComboBox()
        self.ip_combo.addItems(self.m_strUpperComputerIPs)
        ip_selection_layout.addWidget(self.ip_combo)
        ip_selection_layout.addStretch()  # 将控件推到左侧
        main_layout.addLayout(ip_selection_layout)

        # 使用QSplitter实现可拖动布局
        splitter = QSplitter(Qt.Horizontal)
        self.tx1_group = self.create_transmitter_group(1)
        self.tx2_group = self.create_transmitter_group(2)
        splitter.addWidget(self.tx1_group)
        splitter.addWidget(self.tx2_group)

        main_layout.addWidget(splitter)

        self.resultshow = QListWidget()
        main_layout.addWidget(self.resultshow)

        config_layout = QHBoxLayout()
        self.save_button = QPushButton("保存配置")
        self.load_button = QPushButton("加载配置")
        config_layout.addWidget(self.save_button)
        config_layout.addWidget(self.load_button)
        main_layout.addLayout(config_layout)



    def create_transmitter_group(self, tx_number):
        """为单个发射机创建所有控制控件。"""
        group_box = QGroupBox(f"发射机 {tx_number} 控制")
        layout = QGridLayout()

        def get_name(base):
            return f"{base}_{tx_number}"

        # 显示IP地址
        ip = self.m_strSendIP1 if tx_number == 1 else self.m_strSendIP2
        ip_label = QLabel(f"IP地址: {ip}")
        ip_label.setStyleSheet("font-weight: bold; font-size: 10pt;")
        layout.addWidget(ip_label, 0, 0, 1, 3)

        # 连接状态
        layout.addWidget(QLabel("连接状态:"), 1, 0)
        conn_layout = QHBoxLayout()
        indicator = QLabel()
        indicator.setFixedSize(20, 20)
        indicator.setObjectName(get_name("indicator"))
        setattr(self, get_name("indicator"), indicator)
        self.set_indicator_status(tx_number, False)  # 设置初始熄灭状态
        conn_layout.addWidget(indicator)
        conn_layout.addStretch()
        btn_connect = QPushButton("连接")
        btn_connect.setObjectName(get_name("btn_connect"))
        setattr(self, get_name("btn_connect"), btn_connect)
        conn_layout.addWidget(btn_connect)
        btn_disconnect = QPushButton("断开")
        btn_disconnect.setObjectName(get_name("btn_disconnect"))
        setattr(self, get_name("btn_disconnect"), btn_disconnect)
        conn_layout.addWidget(btn_disconnect)
        layout.addLayout(conn_layout, 1, 1, 1, 2)

        # 设备状态显示
        layout.addWidget(QLabel("PTT状态:"), 2, 0)
        state_label = QLabel("未知")
        state_label.setStyleSheet("font-weight: bold; color: #333;")
        state_label.setObjectName(get_name("state_label"))
        setattr(self, get_name("state_label"), state_label)
        layout.addWidget(state_label, 2, 1, 1, 2)

        # 开关机按钮
        layout.addWidget(QLabel("PTT:"), 5, 0)
        btn_start = QPushButton("PTT开")
        btn_start.setObjectName(get_name("btn_start"))
        setattr(self, get_name("btn_start"), btn_start)
        layout.addWidget(btn_start, 5, 2)

        btn_standby = QPushButton("PTT关（待机）")
        btn_standby.setObjectName(get_name("btn_standby"))
        setattr(self, get_name("btn_standby"), btn_standby)
        layout.addWidget(btn_standby, 5, 1)

        # 频率
        layout.addWidget(QLabel("频率 (MHz):"), 3, 0)
        line_freq = QLineEdit("5.4")
        line_freq.setObjectName(get_name("line_freq"))
        setattr(self, get_name("line_freq"), line_freq)
        layout.addWidget(line_freq, 3, 1)

        btn_set_freq = QPushButton("设置")
        btn_set_freq.setObjectName(get_name("btn_set_freq"))
        setattr(self, get_name("btn_set_freq"), btn_set_freq)
        layout.addWidget(btn_set_freq, 3, 2)

        # 功率定标
        layout.addWidget(QLabel("功率定标:"), 4, 0)
        combo_cal_power = QComboBox()
        combo_cal_power.addItems(power_commands.keys())
        combo_cal_power.setObjectName(get_name("combo_cal_power"))
        setattr(self, get_name("combo_cal_power"), combo_cal_power)
        layout.addWidget(combo_cal_power, 4, 1)

        btn_cal_power = QPushButton("定标")
        btn_cal_power.setObjectName(get_name("btn_cal_power"))
        setattr(self, get_name("btn_cal_power"), btn_cal_power)
        layout.addWidget(btn_cal_power, 4, 2)

        # 功率设置
        layout.addWidget(QLabel("功率设置:"), 6, 0)
        combo_set_power = QComboBox()
        combo_set_power.addItems(power_commands.keys())
        combo_set_power.setObjectName(get_name("combo_set_power"))
        setattr(self, get_name("combo_set_power"), combo_set_power)
        layout.addWidget(combo_set_power, 6, 1)

        btn_set_power = QPushButton("设置")
        btn_set_power.setObjectName(get_name("btn_set_power"))
        setattr(self, get_name("btn_set_power"), btn_set_power)
        layout.addWidget(btn_set_power, 6, 2)

        # 查询
        layout.addWidget(QLabel("查询:"), 7, 0)
        btn_query_fault = QPushButton("查询故障")
        btn_query_fault.setObjectName(get_name("btn_query_fault"))
        setattr(self, get_name("btn_query_fault"), btn_query_fault)
        layout.addWidget(btn_query_fault, 7, 1)

        btn_query_param = QPushButton("查询参数")
        btn_query_param.setObjectName(get_name("btn_query_param"))
        setattr(self, get_name("btn_query_param"), btn_query_param)
        layout.addWidget(btn_query_param, 7, 2)

        group_box.setLayout(layout)
        return group_box

    def set_tx_controls_enabled(self, tx_number, enabled):
        """启用或禁用指定设备的功能按钮"""
        controls = [
            getattr(self, f"btn_start_{tx_number}"),
            getattr(self, f"btn_standby_{tx_number}"),
            getattr(self, f"btn_set_freq_{tx_number}"),
            getattr(self, f"btn_cal_power_{tx_number}"),
            getattr(self, f"btn_set_power_{tx_number}"),
            getattr(self, f"btn_query_fault_{tx_number}"),
            getattr(self, f"btn_query_param_{tx_number}")
        ]
        for btn in controls:
            btn.setEnabled(enabled)

    def setup_network(self):
        """初始化网络配置和UDP套接字。"""
        # 网络配置
        self.m_sPort1 = 2000  # 发射机1的目标端口
        self.m_sPort2 = 2000  # 发射机2的目标端口
        self.m_sUpperComputerPort = 1000  # 本机统一监听端口

        # 单个UDP套接字
        self.m_sockUDP = QUdpSocket(self)
        self.m_sockUDP.bind(QHostAddress(self.m_strUpperComputerIP), self.m_sUpperComputerPort)
        self.m_sockUDP.readyRead.connect(self.sltReadyRead_Unified)

        # 握手逻辑
        self.handshake_successful1 = False
        self.handshake_successful2 = False
        self.timer1 = QTimer(self)
        self.timer1.timeout.connect(lambda: self.handle_connection_retry(1))
        self.retries1 = 0
        self.timer2 = QTimer(self)
        self.timer2.timeout.connect(lambda: self.handle_connection_retry(2))
        self.retries2 = 0
        self.max_retries = 3

    def connect_signals(self):
        """连接所有UI控件的信号到槽函数。"""
        # IP选择
        self.ip_combo.currentIndexChanged.connect(self.on_ip_changed)

        # 发射机 1
        self.btn_connect_1.clicked.connect(self.connect_network1)
        self.btn_disconnect_1.clicked.connect(self.disconnect_network1)
        self.btn_start_1.clicked.connect(self.send_start_command1)
        self.btn_standby_1.clicked.connect(self.send_standby_command1)
        self.btn_set_freq_1.clicked.connect(self.send_frequency_command1)
        self.btn_cal_power_1.clicked.connect(self.send_power_calibration1)
        self.btn_set_power_1.clicked.connect(self.send_power_setting1)
        self.btn_query_fault_1.clicked.connect(self.send_fault_query1)
        self.btn_query_param_1.clicked.connect(self.send_parameter_query1)

        # 发射机 2
        self.btn_connect_2.clicked.connect(self.connect_network2)
        self.btn_disconnect_2.clicked.connect(self.disconnect_network2)
        self.btn_start_2.clicked.connect(self.send_start_command2)
        self.btn_standby_2.clicked.connect(self.send_standby_command2)
        self.btn_set_freq_2.clicked.connect(self.send_frequency_command2)
        self.btn_cal_power_2.clicked.connect(self.send_power_calibration2)
        self.btn_set_power_2.clicked.connect(self.send_power_setting2)
        self.btn_query_fault_2.clicked.connect(self.send_fault_query2)
        self.btn_query_param_2.clicked.connect(self.send_parameter_query2)

        # 配置文件
        self.save_button.clicked.connect(self.save_configuration)
        self.load_button.clicked.connect(self.load_configuration)

    # --- 网络和指令发送 ---

    def on_ip_changed(self, index):
        """当用户选择新的IP时，重新绑定Socket。"""
        new_ip = self.ip_combo.itemText(index)
        if new_ip and new_ip != self.m_strUpperComputerIP:
            self.m_strUpperComputerIP = new_ip

            # 重新绑定Socket
            self.m_sockUDP.close()
            self.m_sockUDP = QUdpSocket(self)
            bind_success = self.m_sockUDP.bind(QHostAddress(self.m_strUpperComputerIP), self.m_sUpperComputerPort)
            self.m_sockUDP.readyRead.connect(self.sltReadyRead_Unified)

            if bind_success:
                self.log(f"已切换监听IP至: {self.m_strUpperComputerIP}")
            else:
                self.log(f"错误: 无法绑定到IP {self.m_strUpperComputerIP}")
                QMessageBox.critical(self, "网络错误",
                                     f"无法绑定到IP地址 {self.m_strUpperComputerIP}。\n请检查该地址是否可用或被其他程序占用。")

    def connect_network1(self):
        self.handshake_successful1 = False
        self.set_indicator_status(1, False)
        self.retries1 = 0
        self.timer1.start(2000)
        self.handle_connection_retry(1)

    def connect_network2(self):
        self.handshake_successful2 = False
        self.set_indicator_status(2, False)
        self.retries2 = 0
        self.timer2.start(2000)
        self.handle_connection_retry(2)

    def disconnect_network1(self):
        self.timer1.stop()
        self.handshake_successful1 = False
        self.set_indicator_status(1, False)
        self.tx1_connected = False  # 更新状态
        self.set_tx_controls_enabled(1, False)  # 禁用设备1的按钮
        self.log("已手动断开发射机1的连接。")

    def disconnect_network2(self):
        self.timer2.stop()
        self.handshake_successful2 = False
        self.set_indicator_status(2, False)
        self.log("已手动断开发射机2的连接。")
        self.tx2_connected_connected = False  # 更新状态
        self.set_tx_controls_enabled(2, False)

    def handle_connection_retry(self, tx_number):
        handshake_cmd = bytes([0x02, 0x51, 0x30, 0x03])
        ip = self.m_strSendIP1 if tx_number == 1 else self.m_strSendIP2
        port = self.m_sPort1 if tx_number == 1 else self.m_sPort2

        if tx_number == 1:
            if self.retries1 < self.max_retries:
                self.m_sockUDP.writeDatagram(handshake_cmd, QHostAddress(ip), port)
                self.retries1 += 1
                self.log(f"发送握手指令到发射机1，尝试 {self.retries1}/{self.max_retries}", 'send')
            else:
                self.timer1.stop()
                self.log(f"连接发射机1失败")
                self.set_indicator_status(1, False)
        elif tx_number == 2:
            if self.retries2 < self.max_retries:
                self.m_sockUDP.writeDatagram(handshake_cmd, QHostAddress(ip), port)
                self.retries2 += 1
                self.log(f"发送握手指令到发射机2，尝试 {self.retries2}/{self.max_retries}", 'send')
            else:
                self.timer2.stop()
                self.log(f"连接发射机2失败")
                self.set_indicator_status(2, False)

    def send_command(self, tx_number, command, log_message):
        """通用指令发送函数。"""
        ip = self.m_strSendIP1 if tx_number == 1 else self.m_strSendIP2
        port = self.m_sPort1 if tx_number == 1 else self.m_sPort2
        try:
            self.m_sockUDP.writeDatagram(command, QHostAddress(ip), port)
            self.log(f"发射机{tx_number}: {log_message} - {bytes_to_hex_string(command)}", 'send')
        except Exception as e:
            self.log(f"发射机{tx_number}发送失败: {e}")

    # --- 发射机1的槽函数 ---
    def send_start_command1(self):
        self.send_command(1, start_command, "发送开机指令")
        getattr(self, "state_label_1").setText("开机")

    def send_standby_command1(self):
        self.send_command(1, standby_command, "发送待机指令")
        getattr(self, "state_label_1").setText("待机")

    def send_fault_query1(self):
        self.send_command(1, fault_query_command, "发送故障查询指令")

    def send_parameter_query1(self):
        self.send_command(1, parameter_query_command, "发送参数查询指令")

    def send_frequency_command1(self):
        try:
            freq = float(self.line_freq_1.text())
            cmd = format_frequency_command(freq)
            self.send_command(1, cmd, "发送频率设置指令")
        except ValueError:
            self.log("错误: 无效的频率输入")

    def send_power_calibration1(self):
        power = self.combo_cal_power_1.currentText()
        cmd = format_power_command(power)
        self.send_command(1, cmd, f"发送功率定标指令 ({power})")

    def send_power_setting1(self):
        power = self.combo_set_power_1.currentText()
        cmd = format_power_command1(power)
        self.send_command(1, cmd, f"发送功率设置指令 ({power})")

    # --- 发射机2的槽函数 ---
    def send_start_command2(self):
        self.send_command(2, start_command, "发送开机指令")
        getattr(self, "state_label_2").setText("开机")

    def send_standby_command2(self):
        self.send_command(2, standby_command, "发送待机指令")
        getattr(self, "state_label_2").setText("待机")

    def send_fault_query2(self):
        self.send_command(2, fault_query_command, "发送故障查询指令")

    def send_parameter_query2(self):
        self.send_command(2, parameter_query_command, "发送参数查询指令")

    def send_frequency_command2(self):
        try:
            freq = float(self.line_freq_2.text())
            cmd = format_frequency_command(freq)
            self.send_command(2, cmd, "发送频率设置指令")
        except ValueError:
            self.log("错误: 无效的频率输入")

    def send_power_calibration2(self):
        power = self.combo_cal_power_2.currentText()
        cmd = format_power_command(power)
        self.send_command(2, cmd, f"发送功率定标指令 ({power})")

    def send_power_setting2(self):
        power = self.combo_set_power_2.currentText()
        cmd = format_power_command1(power)
        self.send_command(2, cmd, f"发送功率设置指令 ({power})")

    # --- 数据接收与解析 ---

    def sltReadyRead_Unified(self):
        """统一处理所有收到的UDP数据包。"""
        while self.m_sockUDP.hasPendingDatagrams():
            data, host, port = self.m_sockUDP.readDatagram(self.m_sockUDP.pendingDatagramSize())
            sender_ip = host.toString()

            if sender_ip == self.m_strSendIP1:
                self.parse_response(1, data)
            elif sender_ip == self.m_strSendIP2:
                self.parse_response(2, data)

    def parse_response(self, tx_number, data):
        """通用响应解析函数。"""
        handshake_reply = bytes([0x02, 0x06, 0x03])

        if data == handshake_reply:
            if tx_number == 1:
                self.tx1_connected = True  # 更新状态
                self.set_tx_controls_enabled(1, True)  # 启用设备1按钮
                self.timer1.stop()
                if not self.handshake_successful1:
                    self.handshake_successful1 = True
                    self.log("发射机1连接成功！", 'receive')
                    self.set_indicator_status(1, True)
            else:  # tx_number == 2
                self.tx2_connected = True  # 更新状态
                self.set_tx_controls_enabled(2, True)  # 启用设备1按钮
                self.timer2.stop()
                if not self.handshake_successful2:
                    self.handshake_successful2 = True
                    self.log("发射机2连接成功！", 'receive')
                    self.set_indicator_status(2, True)
            return

        if len(data) >= 4 and data.startswith(b'\x02') and data.endswith(b'\x03'):
            msg_type = data[1]
            if msg_type == 0x56:  # 定标响应
                if data[2] == 0x31:
                    self.log(f"发射机{tx_number}定标成功！", 'receive')
                else:
                    self.log(f"发射机{tx_number}定标失败！接收: {bytes_to_hex_string(data)}", 'receive')
            elif msg_type == 0x50:  # 故障查询响应
                self.parse_fault_query_response(tx_number, data)
            elif msg_type == 0x55:  # 参数查询响应
                self.parse_parameter_query_response(tx_number, data)
            else:
                self.log(f"发射机{tx_number}收到未知响应: {bytes_to_hex_string(data)}", 'receive')
        else:
            self.log(f"发射机{tx_number}收到未知数据: {bytes_to_hex_string(data)}", 'receive')

    def parse_fault_query_response(self, tx_number, response):
        """解析故障查询响应包。"""
        faults = {
            0x56: "驻波比故障", 0x54: "过温故障", 0x43: "过流故障",
            0x4C: "电流不平衡故障", 0x50: "过正向功率故障", 0x57: "合成器故障"
        }
        if response == bytes([0x02, 0x50, 0x4E, 0x45, 0x03]):
            self.log(f"发射机{tx_number}: 无任何故障", 'receive')
            return

        if not (response.startswith(b'\x02') and response.endswith(b'\x03')):
            self.log(f"发射机{tx_number}: 无效的故障数据包", 'receive')
            return

        try:
            result = [f"--- 发射机{tx_number} 故障信息 ---"]
            content = response[2:-1]

            module_count = 5
            module_length = 5

            for i in range(module_count):
                start_index = i * module_length
                module_data = content[start_index: start_index + module_length]
                if not module_data: break

                module_number = module_data[0] - 0x30

                fault_messages = [faults.get(code, f"未知故障 {code:02X}") for code in module_data[1:] if code != 0x00]

                if fault_messages:
                    result.append(f"模块{module_number}: {', '.join(fault_messages)}")
                else:
                    result.append(f"模块{module_number}: 无故障")

            total_data_start = module_count * module_length
            if len(content) > total_data_start and content[total_data_start] == 0x36:
                total_faults_data = content[total_data_start + 1: total_data_start + 4]
                total_fault_messages = [faults.get(code, f"未知故障 {code:02X}") for code in total_faults_data if
                                        code != 0x00]
                if total_fault_messages:
                    result.append(f"整机: {', '.join(total_fault_messages)}")
                else:
                    result.append("整机: 无故障")

            self.log("\n".join(result), 'receive')
        except Exception as e:
            self.log(f"解析发射机{tx_number}故障失败: {e}")

    def parse_parameter_query_response(self, tx_number, data):
        """解析参数查询响应包。"""
        if not (data.startswith(b'\x02') and data.endswith(b'\x03')):
            self.log(f"发射机{tx_number}: 无效的参数数据包", 'receive')
            return

        try:
            result = [f"--- 发射机{tx_number} 参数 ---"]
            content = data[2:-1]
            module_count = 5
            module_length = 8

            for i in range(module_count):
                start_index = i * module_length
                module_data = content[start_index: start_index + module_length]
                if not module_data: break

                module_number = module_data[0] - 0x30

                forward_power = from_7bit_bytes(module_data[1], module_data[2], 1)
                reverse_power = from_7bit_bytes(module_data[3], module_data[4], 1)
                current = from_7bit_bytes(module_data[5], module_data[6], 10)
                temperature = module_data[7] & 0x7F

                result.append(
                    f"模块{module_number}: 正向={forward_power:.1f}W, 反向={reverse_power:.1f}W, 电流={current:.1f}A, 温度={temperature}°C")

            total_data_start = module_count * module_length
            if len(content) > total_data_start and content[total_data_start] == 0x36:
                total_forward_power = from_7bit_bytes(content[total_data_start + 1], content[total_data_start + 2], 1)
                total_reverse_power = from_7bit_bytes(content[total_data_start + 3], content[total_data_start + 4], 1)
                result.append(f"整机: 正向功率={total_forward_power:.1f}W, 反向功率={total_reverse_power:.1f}W")

            self.log("\n".join(result), 'receive')
        except Exception as e:
            self.log(f"解析发射机{tx_number}参数失败: {e}")

    # --- 其他辅助函数 ---

    def set_indicator_status(self, tx_number, connected):
        """设置状态指示灯的颜色。"""
        indicator = getattr(self, f"indicator_{tx_number}")
        if connected:
            # 绿色表示连接
            indicator.setStyleSheet("background-color: #4CAF50; border-radius: 10px;")
        else:
            # 灰色表示断开或未连接
            indicator.setStyleSheet("background-color: #9E9E9E; border-radius: 10px;")

    def log(self, message, direction=None):
        """在日志窗口中添加一条带时间和方向的消息。"""
        now = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

        if direction == 'send':
            prefix = f"[{now}] -> "
        elif direction == 'receive':
            prefix = f"[{now}] <- "
        else:  # Neutral/Info
            prefix = f"[{now}] -- "

        full_message = f"{prefix}{message}"

        item = QListWidgetItem(full_message)

        if direction == 'receive':
            item.setForeground(QColor("green"))

        self.resultshow.addItem(item)
        self.resultshow.scrollToBottom()

    def save_configuration(self):
        """保存当前UI状态到XML文件。"""
        options = QFileDialog.Options()
        file_name, _ = QFileDialog.getSaveFileName(self, "保存配置文件", "", "XML Files (*.xml);;All Files (*)",
                                                   options=options)
        if file_name:
            save_file(file_name, self)
            self.log(f"配置已保存到 {file_name}")

    def load_configuration(self):
        """从XML文件加载UI状态。"""
        options = QFileDialog.Options()
        file_name, _ = QFileDialog.getOpenFileName(self, "加载配置文件", "", "XML Files (*.xml);;All Files (*)",
                                                   options=options)
        if file_name:
            load_file(file_name, self)
            self.log(f"配置已从 {file_name} 加载")

    def closeEvent(self, event):
        """在关闭窗口时自动保存日志。"""
        log_filename = f"log_{datetime.now().strftime('%Y-%m-%d_%H-%M-%S')}.txt"
        log_filepath = os.path.join(os.path.dirname(os.path.abspath(__file__)), log_filename)

        try:
            with open(log_filepath, 'w', encoding='utf-8') as f:
                for i in range(self.resultshow.count()):
                    f.write(self.resultshow.item(i).text() + '\n')
            print(f"日志已保存到: {log_filepath}")
        except Exception as e:
            print(f"保存日志失败: {e}")

        event.accept()


def main():
    app = QApplication(sys.argv)
    window = TransmitterControl()
    window.resize(1100, 700)  # 增加窗口初始大小
    window.show()
    sys.exit(app.exec_())


if __name__ == '__main__':
    main()
