import sys
import time
from PyQt5.QtGui import QIcon
import xml.etree.ElementTree as ET
from xml.dom import minidom
from ctypes import Structure, c_uint8, sizeof, c_uint32, c_bool, c_float
from PyQt5.QtCore import QObject, QTimer, Qt
from PyQt5.QtWidgets import (
    QApplication, QWidget, QPushButton, QRadioButton, QVBoxLayout, QFileDialog, QMessageBox,
    QGroupBox, QLineEdit, QLabel, QComboBox, QDoubleSpinBox, QTreeWidgetItem, QListWidget,
    QHBoxLayout, QGridLayout, QTabWidget, QTreeWidget
)
from PyQt5.QtNetwork import QUdpSocket, QHostAddress

# --- 全局指令与常量定义 ---
fault_query_command = bytes([0x02, 0x54, 0x45, 0x03])
parameter_query_command = bytes([0x02, 0x52, 0x60, 0x03])
start_command = bytes([0x02, 0x79, 0x00, 0x03])
standby_command = bytes([0x02, 0x79, 0x01, 0x03])
power_commands = {
    "200W": (0x02, 0x00), "400W": (0x04, 0x00), "600W": (0x06, 0x00),
    "800W": (0x08, 0x00), "1000W": (0x10, 0x00), "1200W": (0x12, 0x00),
    "1400W": (0x14, 0x00), "1600W": (0x16, 0x00), "1800W": (0x18, 0x00),
    "2000W": (0x20, 0x00)
}


# --- 辅助函数 ---
def bytes_to_hex_string(byte_data):
    return ' '.join(f'{b:02X}' for b in byte_data)


def from_7bit_bytes(low_byte, high_byte, resolution):
    low_value = low_byte & 0x7F
    high_value = high_byte & 0x7F
    scaled_value = (high_value << 7) | low_value
    return scaled_value / resolution


def format_frequency_command(frequency_mhz):
    frequency_str = f"{frequency_mhz:06.3f}".replace('.', '')
    frequency_str = frequency_str.zfill(6)[:6]
    return bytes([0x02, 0x4E] + [ord(c) for c in frequency_str] + [0x03])


def format_power_command(power):
    xx, yy = power_commands.get(power, (0, 0))
    return bytes([0x02, 0x56, xx, yy, 0x03])


def format_power_command1(power):
    xx, yy = power_commands.get(power, (0, 0))
    return bytes([0x02, 0x6d, xx, yy, 0x03])


# --- XML配置保存与加载 ---
def save_file(file_name, widget):
    root = ET.Element("UIState")
    for child in widget.findChildren(QWidget):
        if not child.objectName(): continue
        widget_element = ET.SubElement(root, "Widget")
        widget_element.set("class", child.__class__.__name__)
        widget_element.set("name", child.objectName())
        if isinstance(child, QLineEdit):
            widget_element.set("text", child.text())
        elif isinstance(child, QDoubleSpinBox):
            widget_element.set("value", str(child.value()))
        elif isinstance(child, QRadioButton):
            if child.isChecked(): widget_element.set("checked", "true")
        elif isinstance(child, QComboBox):
            widget_element.set("currentIndex", str(child.currentIndex()))
        elif isinstance(child, QPushButton):
            widget_element.set("text", child.text())

    rough_string = ET.tostring(root, 'utf-8')
    reparsed = minidom.parseString(rough_string)
    with open(file_name, "w", encoding="utf-8") as f:
        f.write(reparsed.toprettyxml(indent="  "))


def load_file(file_name, widget):
    try:
        tree = ET.parse(file_name)
        root = tree.getroot()
        for widget_element in root.findall("Widget"):
            name = widget_element.get("name")
            child = widget.findChild(QWidget, name)
            if child:
                if isinstance(child, QLineEdit):
                    child.setText(widget_element.get("text", ""))
                elif isinstance(child, QDoubleSpinBox):
                    child.setValue(float(widget_element.get("value", "0.0")))
                elif isinstance(child, QRadioButton):
                    if widget_element.get("checked") == "true": child.setChecked(True)
                elif isinstance(child, QComboBox):
                    child.setCurrentIndex(int(widget_element.get("currentIndex", "0")))
                elif isinstance(child, QPushButton):
                    child.setText(widget_element.get("text", ""))
    except Exception as e:
        print(f"加载文件错误: {e}")


# --- C类型数据结构 ---
class UDP_Head(Structure): _pack_ = 1; _fields_ = [("HeadTag", c_uint8), ("nDataLen", c_uint32), ("MsgType", c_uint8),
                                                   ("bNeedReply", c_uint32)]


class UDP_Tail(Structure): _pack_ = 1; _fields_ = [("nCheckSum", c_uint32), ("TailTag", c_uint8)]


class ReceivePara(Structure): _pack_ = 1; _fields_ = [("workFre", c_uint32), ("bandWidth", c_uint32),
                                                      ("PaulsePeriod", c_float), ("PaulseWidth", c_float),
                                                      ("ReaptPeriod", c_float), ("characterNum", c_uint32),
                                                      ("characterWidth", c_float), ("preatt", c_float),
                                                      ("middleatt", c_float)]


class ReceiveSimTargPara(Structure): _pack_ = 1; _fields_ = [("starDist", c_float), ("starSpeed", c_float),
                                                             ("sigAmp", c_uint32)]


class UIParaAll(Structure): _pack_ = 1; _fields_ = [("iMode", c_uint32), ("receiveSigType1", c_uint32),
                                                    ("receiveSigType2", c_uint32), ("synchronizationMethod", c_uint32),
                                                    ("year", c_uint32), ("month", c_uint32), ("day", c_uint32),
                                                    ("hour", c_uint32), ("miniute", c_uint32), ("second", c_uint32),
                                                    ("filterBandWidth", c_uint32), ("admissionCycle", c_float),
                                                    ("doubExciPhaseDiff", c_float), ("sigMode", c_uint32),
                                                    ("buchangPaulsePeriod", c_float), ("buchangNum", c_uint32),
                                                    ("starFre", c_uint32), ("stopFre", c_uint32),
                                                    ("sweepPeriod", c_float), ("sweepBandWidth", c_uint32),
                                                    ("receivePara1", ReceivePara),
                                                    ("receiveSimTargPara1", ReceiveSimTargPara),
                                                    ("receivePara2", ReceivePara),
                                                    ("receiveSimTargPara2", ReceiveSimTargPara)]


class SystemParameters(QObject):
    def __init__(self, xml_file):
        super().__init__()
        self.params = {}
        self.load_parameters(xml_file)

    def load_parameters(self, xml_file):
        tree = ET.parse(xml_file)
        root = tree.getroot()
        for child in root:
            for param in child:
                value = param.text.strip() if param.text else ""
                self.params[param.tag] = value


# --- 主窗口类 ---
class ControlPanel(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("全功能控制面板")
        self.setWindowIcon(QIcon("setting.png"))
        self.m_strUIPara = UIParaAll()
        self.waveform_data = {f"波形{i + 1}": [] for i in range(5)}

        self.setup_ui()
        self.setup_network()
        self.connect_signals()

    def setup_ui(self):
        """创建并布局所有UI控件。"""
        main_layout = QVBoxLayout(self)
        tabs = QTabWidget()

        # 创建各个功能的页面
        global_receiver_page = QWidget()
        transmitter_page = QWidget()
        waveform_page = QWidget()

        # 将页面添加到选项卡
        tabs.addTab(global_receiver_page, "全局与接收机")
        tabs.addTab(transmitter_page, "发射机")
        tabs.addTab(waveform_page, "波形参数")

        # --- 布局每个页面 ---
        self.layout_global_receiver_page(global_receiver_page)
        self.layout_transmitter_page(transmitter_page)
        self.layout_waveform_page(waveform_page)

        main_layout.addWidget(tabs)

        # --- 日志显示区域 ---
        self.resultshow = QListWidget()
        main_layout.addWidget(self.resultshow)

        # --- 配置文件操作 ---
        config_layout = QHBoxLayout()
        self.pushButton_23 = QPushButton("保存配置")
        self.pushButton_24 = QPushButton("加载配置")
        config_layout.addWidget(self.pushButton_23)
        config_layout.addWidget(self.pushButton_24)
        main_layout.addLayout(config_layout)

    def layout_global_receiver_page(self, page):
        """布局全局和接收机控制页面。"""
        layout = QHBoxLayout(page)

        # --- 左侧：全局设置 ---
        global_group = QGroupBox("全局设置")
        global_layout = QGridLayout()

        # 工作模式
        mode_group = QGroupBox("工作模式")
        mode_layout = QVBoxLayout()
        self.radioButton_12 = QRadioButton("单路激励")
        self.radioButton_15 = QRadioButton("双路激励")
        self.radioButton_16 = QRadioButton("单路接收")
        self.radioButton_17 = QRadioButton("双路接收")  # 假设这是第四个模式
        self.radioButton_12.setChecked(True)
        mode_layout.addWidget(self.radioButton_12)
        mode_layout.addWidget(self.radioButton_15)
        mode_layout.addWidget(self.radioButton_16)
        mode_layout.addWidget(self.radioButton_17)
        mode_group.setLayout(mode_layout)
        global_layout.addWidget(mode_group, 0, 0, 2, 1)

        # 信号类型
        sig_group = QGroupBox("信号类型")
        sig_layout = QVBoxLayout()
        self.radioButton_13 = QRadioButton("单载频")
        self.radioButton_19 = QRadioButton("线性调频")
        self.radioButton_20 = QRadioButton("相位编码")
        self.radioButton_21 = QRadioButton("频率编码")  # 假设这是第四个
        self.radioButton_13.setChecked(True)
        sig_layout.addWidget(self.radioButton_13)
        sig_layout.addWidget(self.radioButton_19)
        sig_layout.addWidget(self.radioButton_20)
        sig_layout.addWidget(self.radioButton_21)
        sig_group.setLayout(sig_layout)
        global_layout.addWidget(sig_group, 0, 1, 2, 1)

        # 其他全局参数
        global_layout.addWidget(QLabel("录取周期:"), 2, 0)
        self.cycle_ad = QLineEdit("0")
        global_layout.addWidget(self.cycle_ad, 2, 1)
        global_layout.addWidget(QLabel("双路激励相位差:"), 3, 0)
        self.cycle_ad_2 = QLineEdit("0")
        global_layout.addWidget(self.cycle_ad_2, 3, 1)

        # 扫频参数
        sweep_group = QGroupBox("扫频参数")
        sweep_layout = QGridLayout()
        sweep_layout.addWidget(QLabel("起始频率:"), 0, 0)
        self.lineEdit_7 = QLineEdit("0")
        sweep_layout.addWidget(self.lineEdit_7, 0, 1)
        sweep_layout.addWidget(QLabel("终止频率:"), 1, 0)
        self.lineEdit_8 = QLineEdit("0")
        sweep_layout.addWidget(self.lineEdit_8, 1, 1)
        sweep_layout.addWidget(QLabel("扫频周期:"), 2, 0)
        self.sweep_cycle = QLineEdit("0")
        sweep_layout.addWidget(self.sweep_cycle, 2, 1)
        sweep_layout.addWidget(QLabel("扫频带宽:"), 3, 0)
        self.sweep_bandwidth = QLineEdit("0")
        sweep_layout.addWidget(self.sweep_bandwidth, 3, 1)
        sweep_group.setLayout(sweep_layout)
        global_layout.addWidget(sweep_group, 4, 0, 1, 2)

        # 全局操作按钮
        self.pushButton_2 = QPushButton("补偿周期")
        self.pushButton_13 = QPushButton("探测周期")
        self.pushButton_17 = QPushButton("扫频启动")
        self.pushButton_3 = QPushButton("退出程序")
        global_layout.addWidget(self.pushButton_2, 5, 0)
        global_layout.addWidget(self.pushButton_13, 5, 1)
        global_layout.addWidget(self.pushButton_17, 6, 0)
        global_layout.addWidget(self.pushButton_3, 6, 1)

        global_group.setLayout(global_layout)
        layout.addWidget(global_group)

        # --- 右侧：接收机控制 ---
        receiver_group = QGroupBox("接收机控制")
        receiver_layout = QHBoxLayout()

        # 接收机1
        rx1_group = self.create_receiver_group(1)
        # 接收机2
        rx2_group = self.create_receiver_group(2)

        receiver_layout.addWidget(rx1_group)
        receiver_layout.addWidget(rx2_group)
        receiver_group.setLayout(receiver_layout)
        layout.addWidget(receiver_group)

    def create_receiver_group(self, number):
        """为单个接收机创建UI控件组。"""
        group = QGroupBox(f"接收机 {number}")
        layout = QGridLayout()

        # 控件命名和创建
        def create_widget(widget_type, name_base, default_text="0"):
            name = f"{name_base}_{number}" if number > 1 else name_base
            if widget_type == QLineEdit:
                widget = QLineEdit(default_text)
            elif widget_type == QPushButton:
                widget = QPushButton(default_text)
            else:
                widget = QLineEdit(default_text)  # 默认
            widget.setObjectName(name)
            setattr(self, name, widget)
            return widget

        # 连接按钮
        btn_connect = create_widget(QPushButton, "pushButton_4" if number == 1 else "pushButton_6", "连接")
        layout.addWidget(btn_connect, 0, 0, 1, 2)

        # 参数
        layout.addWidget(QLabel("工作频率:"), 1, 0);
        layout.addWidget(create_widget(QLineEdit, "freq1" if number == 1 else "freq1_3"), 1, 1)
        layout.addWidget(QLabel("带宽:"), 2, 0);
        layout.addWidget(create_widget(QLineEdit, "lfm_bandwidth" if number == 1 else "lfm_bandwidth_2"), 2, 1)
        layout.addWidget(QLabel("脉冲周期:"), 3, 0);
        layout.addWidget(create_widget(QLineEdit, "cycle" if number == 1 else "cycle_4"), 3, 1)
        layout.addWidget(QLabel("脉冲宽度:"), 4, 0);
        layout.addWidget(create_widget(QLineEdit, "lfm_bandwidth_3" if number == 1 else "lfm_bandwidth_4"), 4, 1)
        layout.addWidget(QLabel("重复周期:"), 5, 0);
        layout.addWidget(create_widget(QLineEdit, "RepPer_1" if number == 1 else "RepPer_2"), 5, 1)
        layout.addWidget(QLabel("码元数量:"), 6, 0);
        layout.addWidget(create_widget(QLineEdit, "freq1_10" if number == 1 else "freq1_12"), 6, 1)
        layout.addWidget(QLabel("码元宽度:"), 7, 0);
        layout.addWidget(create_widget(QLineEdit, "freq1_11" if number == 1 else "freq1_13"), 7, 1)
        layout.addWidget(QLabel("前置衰减:"), 8, 0);
        layout.addWidget(create_widget(QLineEdit, "freq1_7" if number == 1 else "freq1_8"), 8, 1)
        layout.addWidget(QLabel("中频衰减:"), 9, 0);
        layout.addWidget(create_widget(QLineEdit, "freq1_6" if number == 1 else "freq1_9"), 9, 1)

        # 仿真目标
        sim_group = QGroupBox("仿真目标")
        sim_layout = QGridLayout()
        sim_layout.addWidget(QLabel("起始距离:"), 0, 0);
        sim_layout.addWidget(create_widget(QLineEdit, "doubleSpinBox" if number == 1 else "range_3"), 0, 1)
        sim_layout.addWidget(QLabel("起始速度:"), 1, 0);
        sim_layout.addWidget(create_widget(QLineEdit, "volicity_2" if number == 1 else "volicity_3"), 1, 1)
        sim_layout.addWidget(QLabel("信号幅度:"), 2, 0);
        sim_layout.addWidget(create_widget(QLineEdit, "amp1_2" if number == 1 else "amp1_3"), 2, 1)
        sim_group.setLayout(sim_layout)
        layout.addWidget(sim_group, 10, 0, 1, 2)

        group.setLayout(layout)
        return group

    def layout_transmitter_page(self, page):
        """布局发射机控制页面。"""
        layout = QHBoxLayout(page)
        tx1_group = self.create_transmitter_group(1)
        tx2_group = self.create_transmitter_group(2)
        layout.addWidget(tx1_group)
        layout.addWidget(tx2_group)

    def create_transmitter_group(self, number):
        """为单个发射机创建UI控件组。"""
        group = QGroupBox(f"发射机 {number} 控制")
        layout = QGridLayout()

        # 控件命名和创建
        def create_tx_widget(widget_type, name_base, default_text=None):
            name = f"{name_base}_{number}"
            if widget_type == QPushButton:
                widget = QPushButton(default_text)
            elif widget_type == QLineEdit:
                widget = QLineEdit(default_text or "100.0")
            elif widget_type == QComboBox:
                widget = QComboBox()
                widget.addItems(power_commands.keys())
            else:
                widget = QWidget()
            widget.setObjectName(name)
            setattr(self, name, widget)
            return widget

        layout.addWidget(create_tx_widget(QPushButton, "pushButton_9" if number == 1 else "pushButton_10", "连接"), 0,
                         0, 1, 2)
        layout.addWidget(create_tx_widget(QPushButton, "pushButton" if number == 1 else "pushButton_11", "开机"), 1, 0)
        layout.addWidget(create_tx_widget(QPushButton, "pushButton_5" if number == 1 else "pushButton_12", "待机"), 1,
                         1)

        layout.addWidget(QLabel("频率:"), 2, 0, Qt.AlignRight);
        layout.addWidget(create_tx_widget(QLineEdit, "freq1_20" if number == 1 else "freq1_21"), 2, 1)
        layout.addWidget(create_tx_widget(QPushButton, "pushButton_16" if number == 1 else "pushButton_18", "设置"), 2,
                         2)

        layout.addWidget(QLabel("功率定标:"), 3, 0, Qt.AlignRight);
        layout.addWidget(create_tx_widget(QComboBox, "comboBox_18" if number == 1 else "comboBox_20"), 3, 1)
        layout.addWidget(create_tx_widget(QPushButton, "pushButton_20" if number == 1 else "pushButton_22", "定标"), 3,
                         2)

        layout.addWidget(QLabel("功率设置:"), 4, 0, Qt.AlignRight);
        layout.addWidget(create_tx_widget(QComboBox, "comboBox_19" if number == 1 else "comboBox_21"), 4, 1)
        layout.addWidget(create_tx_widget(QPushButton, "pushButton_19" if number == 1 else "pushButton_21", "设置"), 4,
                         2)

        layout.addWidget(create_tx_widget(QPushButton, "pushButton_7" if number == 1 else "pushButton_14", "查询故障"),
                         5, 0)
        layout.addWidget(create_tx_widget(QPushButton, "pushButton_8" if number == 1 else "pushButton_15", "查询参数"),
                         5, 1)

        group.setLayout(layout)
        return group

    def layout_waveform_page(self, page):
        """布局波形参数页面。"""
        layout = QVBoxLayout(page)

        load_layout = QHBoxLayout()
        self.comboBox = QComboBox()
        self.comboBox.addItems([f"波形{i + 1}" for i in range(5)])
        self.buttonLoad = QPushButton("加载XML波形文件")
        load_layout.addWidget(self.comboBox)
        load_layout.addWidget(self.buttonLoad)

        self.treeWidget = QTreeWidget()
        self.treeWidget.setColumnCount(2)
        self.treeWidget.setHeaderLabels(["参数", "值"])

        layout.addLayout(load_layout)
        layout.addWidget(self.treeWidget)

    def setup_network(self):
        """初始化网络配置和UDP套接字。"""
        # 网络配置
        self.m_strReceiveIP1 = "192.168.1.52";
        self.m_nPort1 = 6054
        self.m_strReceiveIP2 = "192.168.1.53";
        self.m_nPort2 = 6053
        self.m_strUpperComputerIP = "192.168.0.103"
        self.m_nUpperComputerPort1 = 6052;
        self.m_nUpperComputerPort2 = 6051
        self.m_strSendIP1 = "192.168.1.15";
        self.m_sPort1 = 2000
        self.m_strSendIP2 = "192.168.1.16";
        self.m_sPort2 = 2000
        self.m_sUpperComputerPort1 = 1000;
        self.m_sUpperComputerPort2 = 1001

        # UDP 套接字
        self.m_sockUDP1 = QUdpSocket(self);
        self.m_sockUDP1.bind(QHostAddress(self.m_strUpperComputerIP), self.m_nUpperComputerPort1)
        self.m_sockUDP2 = QUdpSocket(self);
        self.m_sockUDP2.bind(QHostAddress(self.m_strUpperComputerIP), self.m_nUpperComputerPort2)
        self.m_sockUDP3 = QUdpSocket(self);
        self.m_sockUDP3.bind(QHostAddress(self.m_strUpperComputerIP), self.m_sUpperComputerPort1)
        self.m_sockUDP4 = QUdpSocket(self);
        self.m_sockUDP4.bind(QHostAddress(self.m_strUpperComputerIP), self.m_sUpperComputerPort2)

        # 握手逻辑
        self.handshake_successful1, self.handshake_successful2 = False, False
        self.retries1, self.retries2, self.max_retries = 0, 0, 3
        self.timer1 = QTimer(self);
        self.timer2 = QTimer(self)

    def connect_signals(self):
        """连接所有UI控件的信号到槽函数。"""
        # 全局操作
        self.pushButton_2.clicked.connect(self.buchang)
        self.pushButton_3.clicked.connect(self.tuichu)
        self.pushButton_13.clicked.connect(self.tance)
        self.pushButton_17.clicked.connect(self.saopin)
        self.pushButton_23.clicked.connect(self.save_configuration)
        self.pushButton_24.clicked.connect(self.load_configuration)

        # 接收机
        self.pushButton_4.clicked.connect(self.lianjie1)
        self.pushButton_6.clicked.connect(self.lianjie2)

        # 发射机
        self.pushButton_9.clicked.connect(self.connect_network1)
        self.pushButton_10.clicked.connect(self.connect_network2)
        self.pushButton.clicked.connect(self.send_start_commands1)
        self.pushButton_5.clicked.connect(self.send_standby_commands1)
        self.pushButton_11.clicked.connect(self.send_start_commands2)
        self.pushButton_12.clicked.connect(self.send_standby_commands2)
        self.pushButton_16.clicked.connect(self.send_frequency_command1)
        self.pushButton_18.clicked.connect(self.send_frequency_command2)
        self.pushButton_20.clicked.connect(self.send_power_command1)
        self.pushButton_19.clicked.connect(self.send_power_set1)
        self.pushButton_22.clicked.connect(self.send_power_command2)
        self.pushButton_21.clicked.connect(self.send_power_set2)
        self.pushButton_7.clicked.connect(self.send_fault_query1)
        self.pushButton_8.clicked.connect(self.send_parameter_query1)
        self.pushButton_14.clicked.connect(self.send_fault_query2)
        self.pushButton_15.clicked.connect(self.send_parameter_query2)

        # 波形参数
        self.buttonLoad.clicked.connect(self.load_xml_file)
        self.comboBox.currentIndexChanged.connect(self.on_combobox_changed)

        # Socket 信号
        self.m_sockUDP1.readyRead.connect(self.sltReadyRead1)
        self.m_sockUDP2.readyRead.connect(self.sltReadyRead2)
        self.m_sockUDP3.readyRead.connect(self.sltReadyRead3)
        self.m_sockUDP4.readyRead.connect(self.sltReadyRead4)

    # --- 槽函数和业务逻辑 ---

    def updateUIData(self):
        """从UI更新m_strUIPara结构体。"""
        try:
            # 工作模式
            if self.radioButton_12.isChecked():
                self.m_strUIPara.iMode = 1
            elif self.radioButton_15.isChecked():
                self.m_strUIPara.iMode = 2
            elif self.radioButton_16.isChecked():
                self.m_strUIPara.iMode = 3
            else:
                self.m_strUIPara.iMode = 4

            # 信号类型
            if self.radioButton_13.isChecked():
                self.m_strUIPara.receiveSigType1 = self.m_strUIPara.receiveSigType2 = 1
            elif self.radioButton_19.isChecked():
                self.m_strUIPara.receiveSigType1 = self.m_strUIPara.receiveSigType2 = 2
            elif self.radioButton_20.isChecked():
                self.m_strUIPara.receiveSigType1 = self.m_strUIPara.receiveSigType2 = 3
            else:
                self.m_strUIPara.receiveSigType1 = self.m_strUIPara.receiveSigType2 = 4

            # 其他参数
            self.m_strUIPara.admissionCycle = float(self.cycle_ad.text())
            self.m_strUIPara.doubExciPhaseDiff = float(self.cycle_ad_2.text())
            self.m_strUIPara.starFre = int(self.lineEdit_7.text())
            self.m_strUIPara.stopFre = int(self.lineEdit_8.text())
            self.m_strUIPara.sweepPeriod = float(self.sweep_cycle.text())
            self.m_strUIPara.sweepBandWidth = int(self.sweep_bandwidth.text())

            # 接收机1
            self.m_strUIPara.receivePara1.workFre = int(self.freq1.text())
            self.m_strUIPara.receivePara1.bandWidth = int(self.lfm_bandwidth.text())
            self.m_strUIPara.receivePara1.PaulsePeriod = float(self.cycle.text())
            self.m_strUIPara.receivePara1.PaulseWidth = float(self.lfm_bandwidth_3.text())
            self.m_strUIPara.receivePara1.ReaptPeriod = float(self.RepPer_1.text())
            self.m_strUIPara.receivePara1.characterNum = int(self.freq1_10.text())
            self.m_strUIPara.receivePara1.characterWidth = float(self.freq1_11.text()) / 1000
            self.m_strUIPara.receivePara1.preatt = float(self.freq1_7.text())
            self.m_strUIPara.receivePara1.middleatt = float(self.freq1_6.text())
            self.m_strUIPara.receiveSimTargPara1.starDist = float(self.doubleSpinBox.text())
            self.m_strUIPara.receiveSimTargPara1.starSpeed = float(self.volicity_2.text())
            self.m_strUIPara.receiveSimTargPara1.sigAmp = int(self.amp1_2.text())

            # 接收机2
            self.m_strUIPara.receivePara2.workFre = int(self.freq1_3.text())
            self.m_strUIPara.receivePara2.bandWidth = int(self.lfm_bandwidth_2.text())
            self.m_strUIPara.receivePara2.PaulsePeriod = float(self.cycle_4.text())
            self.m_strUIPara.receivePara2.PaulseWidth = float(self.lfm_bandwidth_4.text())
            self.m_strUIPara.receivePara2.ReaptPeriod = float(self.RepPer_2.text())
            self.m_strUIPara.receivePara2.characterNum = int(self.freq1_12.text())
            self.m_strUIPara.receivePara2.characterWidth = float(self.freq1_13.text()) / 1000
            self.m_strUIPara.receivePara2.preatt = float(self.freq1_8.text())
            self.m_strUIPara.receivePara2.middleatt = float(self.freq1_9.text())
            self.m_strUIPara.receiveSimTargPara2.starDist = float(self.range_3.text())
            self.m_strUIPara.receiveSimTargPara2.starSpeed = float(self.volicity_3.text())
            self.m_strUIPara.receiveSimTargPara2.sigAmp = int(self.amp1_3.text())
        except (ValueError, AttributeError) as e:
            self.log(f"更新数据错误: 无效输入或UI元素缺失 - {e}")

    def sendDataByUdp(self, data, length, cmd, IP, port):
        """构造并发送UDP包。"""
        struHead = UDP_Head(HeadTag=0x55, nDataLen=length, MsgType=cmd, bNeedReply=True)
        struTail = UDP_Tail(nCheckSum=0, TailTag=0xAA)
        sendByteData = bytearray(struHead) + bytearray(data) + bytearray(struTail)

        if IP == self.m_strReceiveIP1:
            self.m_sockUDP1.writeDatagram(sendByteData, QHostAddress(IP), port)
        else:
            self.m_sockUDP2.writeDatagram(sendByteData, QHostAddress(IP), port)

    def buchang(self):
        if self.pushButton_2.text() == "补偿周期":
            self.updateUIData();
            byteTemp = bytes(self.m_strUIPara)
            self.sendDataByUdp(byteTemp, len(byteTemp), 8, self.m_strReceiveIP1, self.m_nPort1)
            self.sendDataByUdp(byteTemp, len(byteTemp), 8, self.m_strReceiveIP2, self.m_nPort2)
            self.pushButton_2.setText("停止补偿")
        else:
            self.sendDataByUdp(bytearray(), 0, 0xB, self.m_strReceiveIP1, self.m_nPort1)
            self.sendDataByUdp(bytearray(), 0, 0xB, self.m_strReceiveIP2, self.m_nPort2)
            self.pushButton_2.setText("补偿周期")

    def tance(self):
        if self.pushButton_13.text() == "探测周期":
            self.updateUIData();
            byteTemp = bytes(self.m_strUIPara)
            self.sendDataByUdp(byteTemp, len(byteTemp), 0x9, self.m_strReceiveIP1, self.m_nPort1)
            self.sendDataByUdp(byteTemp, len(byteTemp), 0x9, self.m_strReceiveIP2, self.m_nPort2)
            self.pushButton_13.setText("停止探测")
        else:
            self.sendDataByUdp(bytearray(), 0, 0xC, self.m_strReceiveIP1, self.m_nPort1)
            self.sendDataByUdp(bytearray(), 0, 0xC, self.m_strReceiveIP2, self.m_nPort2)
            self.pushButton_13.setText("探测周期")

    def saopin(self):
        if self.pushButton_17.text() == "扫频启动":
            self.updateUIData();
            byteTemp = bytes(self.m_strUIPara)
            self.sendDataByUdp(byteTemp, len(byteTemp), 0xA, self.m_strReceiveIP1, self.m_nPort1)
            self.sendDataByUdp(byteTemp, len(byteTemp), 0xA, self.m_strReceiveIP2, self.m_nPort2)
            self.pushButton_17.setText("停止扫频")
        else:
            self.sendDataByUdp(bytearray(), 0, 0xD, self.m_strReceiveIP1, self.m_nPort1)
            self.sendDataByUdp(bytearray(), 0, 0xD, self.m_strReceiveIP2, self.m_nPort2)
            self.pushButton_17.setText("扫频启动")

    def lianjie1(self):
        self.sendDataByUdp(bytearray(), 0, 6, self.m_strReceiveIP1, self.m_nPort1)

    def lianjie2(self):
        self.sendDataByUdp(bytearray(), 0, 7, self.m_strReceiveIP2, self.m_nPort2)

    def connect_network1(self):
        self.start_handshake(1)

    def connect_network2(self):
        self.start_handshake(2)

    def start_handshake(self, number):
        if number == 1:
            self.handshake_successful1 = False;
            self.retries1 = 0
            self.timer1.timeout.connect(lambda: self.handle_connection_retry(1))
            self.timer1.start(2000);
            self.handle_connection_retry(1)
        else:
            self.handshake_successful2 = False;
            self.retries2 = 0
            self.timer2.timeout.connect(lambda: self.handle_connection_retry(2))
            self.timer2.start(2000);
            self.handle_connection_retry(2)

    def handle_connection_retry(self, number):
        cmd = bytes([0x02, 0x51, 0x30, 0x03])
        if number == 1:
            if self.retries1 < self.max_retries:
                self.m_sockUDP3.writeDatagram(cmd, QHostAddress(self.m_strSendIP1), self.m_sPort1)
                self.retries1 += 1
            else:
                self.timer1.stop()
        else:
            if self.retries2 < self.max_retries:
                self.m_sockUDP4.writeDatagram(cmd, QHostAddress(self.m_strSendIP2), self.m_sPort2)
                self.retries2 += 1
            else:
                self.timer2.stop()

    def send_command(self, number, command, log_msg):
        sock = self.m_sockUDP3 if number == 1 else self.m_sockUDP4
        ip = self.m_strSendIP1 if number == 1 else self.m_strSendIP2
        port = self.m_sPort1 if number == 1 else self.m_sPort2
        sock.writeDatagram(command, QHostAddress(ip), port)
        self.log(f"发射机{number}: {log_msg} - {bytes_to_hex_string(command)}")

    def send_start_commands1(self):
        self.send_command(1, start_command, "发送开机指令")

    def send_standby_commands1(self):
        self.send_command(1, standby_command, "发送待机指令")

    def send_fault_query1(self):
        self.send_command(1, fault_query_command, "发送故障查询指令")

    def send_parameter_query1(self):
        self.send_command(1, parameter_query_command, "发送参数查询指令")

    def send_start_commands2(self):
        self.send_command(2, start_command, "发送开机指令")

    def send_standby_commands2(self):
        self.send_command(2, standby_command, "发送待机指令")

    def send_fault_query2(self):
        self.send_command(2, fault_query_command, "发送故障查询指令")

    def send_parameter_query2(self):
        self.send_command(2, parameter_query_command, "发送参数查询指令")

    def send_frequency_command1(self):
        self.send_command(1, format_frequency_command(float(self.freq1_20_1.text())), "发送频率设置指令")

    def send_frequency_command2(self):
        self.send_command(2, format_frequency_command(float(self.freq1_21_2.text())), "发送频率设置指令")

    def send_power_command1(self):
        self.send_command(1, format_power_command(self.comboBox_18_1.currentText()), "发送功率定标指令")

    def send_power_set1(self):
        self.send_command(1, format_power_command1(self.comboBox_19_1.currentText()), "发送功率设置指令")

    def send_power_command2(self):
        self.send_command(2, format_power_command(self.comboBox_20_2.currentText()), "发送功率定标指令")

    def send_power_set2(self):
        self.send_command(2, format_power_command1(self.comboBox_21_2.currentText()), "发送功率设置指令")

    def sltReadyRead1(self):
        self.handle_receiver_read(self.m_sockUDP1, 1)

    def sltReadyRead2(self):
        self.handle_receiver_read(self.m_sockUDP2, 2)

    def sltReadyRead3(self):
        self.handle_transmitter_read(self.m_sockUDP3, 1)

    def sltReadyRead4(self):
        self.handle_transmitter_read(self.m_sockUDP4, 2)

    def handle_receiver_read(self, sock, number):
        while sock.hasPendingDatagrams():
            data, _, _ = sock.readDatagram(sock.pendingDatagramSize())
            head = UDP_Head.from_buffer_copy(data[:sizeof(UDP_Head)])
            messages = {6: "连接成功", 7: "连接成功", 8: "补偿周期下发成功", 9: "探测周期下发成功",
                        0xA: "扫频启动下发成功", 0xB: "停止补偿下发成功", 0xC: "停止探测下发成功",
                        0xD: "停止扫频下发成功"}
            if head.MsgType in messages: self.log(f"接收机{number}: {messages[head.MsgType]}")

    def handle_transmitter_read(self, sock, number):
        while sock.hasPendingDatagrams():
            data, _, _ = sock.readDatagram(sock.pendingDatagramSize())
            if data == bytes([0x02, 0x06, 0x03]):
                if number == 1:
                    self.timer1.stop(); self.handshake_successful1 = True
                else:
                    self.timer2.stop(); self.handshake_successful2 = True
                self.log(f"发射机{number}连接成功！")
            elif data.startswith(b'\x02') and data.endswith(b'\x03'):
                if data[1] == 0x56:
                    self.log(f"发射机{number}定标成功！" if data[2] == 0x31 else f"发射机{number}定标失败！")
                elif data[1] == 0x50:
                    self.parse_fault_query_response(number, data)
                elif data[1] == 0x55:
                    self.parse_parameter_query_response(number, data)

    def parse_fault_query_response(self, number, response):
        self.log(f"发射机{number}故障信息: {bytes_to_hex_string(response)}")

    def parse_parameter_query_response(self, number, data):
        self.log(f"发射机{number}参数信息: {bytes_to_hex_string(data)}")

    def log(self, message):
        self.resultshow.addItem(message)
        self.resultshow.scrollToBottom()

    def tuichu(self):
        self.close()

    def save_configuration(self):
        name, _ = QFileDialog.getSaveFileName(self, "保存配置文件", "", "XML Files (*.xml)")
        if name: save_file(name, self); self.log(f"配置已保存到 {name}")

    def load_configuration(self):
        name, _ = QFileDialog.getOpenFileName(self, "加载配置文件", "", "XML Files (*.xml)")
        if name: load_file(name, self); self.log(f"配置已从 {name} 加载")

    def load_xml_file(self):
        name, _ = QFileDialog.getOpenFileName(self, "加载XML波形文件", "", "XML Files (*.xml)")
        if name:
            self.waveform_data[self.comboBox.currentText()] = SystemParameters(name)
            self.on_combobox_changed(0)

    def on_combobox_changed(self, index):
        params = self.waveform_data[self.comboBox.currentText()]
        self.treeWidget.clear()
        if isinstance(params, SystemParameters):
            for k, v in params.params.items():
                self.treeWidget.addTopLevelItem(QTreeWidgetItem([k, str(v)]))


def main():
    app = QApplication(sys.argv)
    window = ControlPanel()
    window.resize(1000, 800)
    window.show()
    sys.exit(app.exec_())


if __name__ == '__main__':
    main()
