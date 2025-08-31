import tkinter as tk
from tkinter import filedialog, ttk, messagebox
import csv
from math import radians, sin, cos, sqrt, atan2
from datetime import datetime, timedelta
from collections import defaultdict
import threading
import concurrent.futures

# --- 时间窗口常量 (秒) ---
TIME_VALIDITY_WINDOW_SECONDS = 1.25
# --- 新增回溯窗口常量 (秒) ---
TIME_RETROSPECTIVE_WINDOW_SECONDS = 3

# --- 全局变量，用于存储基站位置 ---
home_location = None


# --- 核心计算与解析函数 ---
def calculate_distance_bearing(lat1, lon1, lat2, lon2):
    """计算两个经纬度点之间的距离和方位角"""
    R = 6371.0
    lat1_rad, lon1_rad, lat2_rad, lon2_rad = map(radians, [lat1, lon1, lat2, lon2])
    dlon = lon2_rad - lon1_rad
    dlat = lat2_rad - lat1_rad
    a = sin(dlat / 2) ** 2 + cos(lat1_rad) * cos(lat2_rad) * sin(dlon / 2) ** 2
    c = 2 * atan2(sqrt(a), sqrt(1 - a))
    distance = R * c
    y = sin(dlon) * cos(lat2_rad)
    x = cos(lat1_rad) * sin(lat2_rad) - sin(lat1_rad) * cos(lat2_rad) * cos(dlon)
    bearing = (atan2(y, x) * 180 / 3.1415926535 + 360) % 360
    return distance, bearing


def parse_timestamp_to_dt_obj(ts_str, ms_str):
    """将时间戳字符串解析为datetime对象"""
    try:
        base_dt = datetime.strptime(ts_str, "%Y-%m-%d-%H-%M-%S")
        milliseconds = int(ms_str)
        return base_dt + timedelta(milliseconds=milliseconds)
    except (ValueError, IndexError):
        return None


def parse_timestamp_from_dt_obj(dt_obj):
    """将datetime对象格式化为日期和时间字符串"""
    if not dt_obj:
        return '', ''
    return dt_obj.strftime("%Y-%m-%d"), dt_obj.strftime("%H:%M:%S")


def parse_full_timestamp(date_str, time_str):
    """将日期和时间字符串组合为完整的datetime对象"""
    try:
        return datetime.strptime(f"{date_str} {time_str}", "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def parse_log_file(file_path):
    """
    负责解析单个日志文件，并返回一个完整的、已去重的记录列表。
    """
    global home_location
    home_location = None
    grouped_messages = defaultdict(list)
    file_lines = None
    for encoding in ['utf-8', 'gbk', 'latin-1']:
        try:
            with open(file_path, 'r', encoding=encoding) as f:
                file_lines = f.readlines()
            break
        except UnicodeDecodeError:
            return []

    if file_lines is None:
        return []

    for line in file_lines:
        line = line.strip()
        if line.startswith('#HOME'):
            try:
                parts = line.strip().split()
                home_lon, home_lat = float(parts[1]), float(parts[2])
                home_location = (home_lat, home_lon)
            except (ValueError, IndexError):
                continue
        parts = line.split(',')
        if len(parts) < 3:
            continue
        line_type = parts[0]
        target_id = None
        if line_type in ['$AP2', '$AV', '$ID', '$SP']:
            target_id = parts[1]
        elif line_type == '$AIS':
            target_id = parts[2]
        if target_id:
            grouped_messages[target_id].append(line)

    if not home_location:
        return []

    final_records = []
    for target_id, messages in grouped_messages.items():
        sorted_messages = []
        for msg in messages:
            parts = msg.split(',')
            line_type = parts[0]
            timestamp_obj = None
            try:
                if line_type in ['$AP2', '$AV', '$ID', '$SP']:
                    timestamp_obj = parse_timestamp_to_dt_obj(parts[2], parts[3])
                elif line_type == '$AIS':
                    timestamp_obj = parse_timestamp_to_dt_obj(parts[3], parts[4])
                if timestamp_obj:
                    sorted_messages.append({'ts': timestamp_obj, 'msg': msg})
            except (ValueError, IndexError):
                continue
        sorted_messages.sort(key=lambda x: x['ts'])
        if not sorted_messages:
            continue
        first_msg_type = sorted_messages[0]['msg'].split(',')[0]
        if first_msg_type in ['$AP2', '$AV', '$ID']:
            all_positions = [{'ts': item['ts'], 'lat': float(item['msg'].split(',')[6]),
                              'lon': float(item['msg'].split(',')[5])} for item in sorted_messages if
                             item['msg'].startswith('$AP2')]
            all_velocities = [{'ts': item['ts'], 'speed': float(item['msg'].split(',')[5]),
                               'dir': float(item['msg'].split(',')[6])} for item in sorted_messages if
                              item['msg'].startswith('$AV')]
            all_ids = [{'ts': item['ts'], 'flight_number': item['msg'].split(',')[5]} for item in sorted_messages if
                       item['msg'].startswith('$ID')]
            if all_positions and all_velocities:
                fused_snapshots = []

                pos_ptr, vel_ptr = 0, 0
                while pos_ptr < len(all_positions) and vel_ptr < len(all_velocities):
                    pos = all_positions[pos_ptr]
                    vel = all_velocities[vel_ptr]

                    time_diff = abs(pos['ts'] - vel['ts'])

                    if time_diff <= timedelta(seconds=TIME_VALIDITY_WINDOW_SECONDS):
                        record_ts = max(pos['ts'], vel['ts'])
                        date, time = parse_timestamp_from_dt_obj(record_ts)
                        dist, bear = calculate_distance_bearing(home_location[0], home_location[1], pos['lat'],
                                                                pos['lon'])
                        flight_number = None
                        if all_ids:
                            latest_id_before_record = max(
                                [id_item for id_item in all_ids if id_item['ts'] <= record_ts],
                                key=lambda x: x['ts'], default=None)
                            if latest_id_before_record:
                                flight_number = latest_id_before_record['flight_number']
                        display_id = f"{flight_number}({target_id})" if flight_number else target_id
                        fused_snapshots.append(
                            {"ID": display_id, "类型": "飞机", "日期": date, "时间": time,
                             "距离(km)": round(dist, 2), "方位(°)": round(bear, 2), "速度(kts)": vel['speed'],
                             "方向(°)": vel['dir']})

                        pos_ptr += 1
                        vel_ptr += 1
                    elif pos['ts'] < vel['ts']:
                        pos_ptr += 1
                    else:
                        vel_ptr += 1

                if fused_snapshots:
                    unique_snapshots = {(r['日期'], r['时间'], r['距离(km)'], r['方位(°)']): r for r in
                                        fused_snapshots}.values()
                    final_records.extend(list(unique_snapshots))
        else:
            static_info = {}
            for item in sorted_messages:
                msg = item['msg']
                ts = item['ts']
                parts = msg.split(',')
                if not ts:
                    continue
                line_type = parts[0]
                try:
                    if line_type == '$AIS':
                        msg_type = int(parts[1])
                        if msg_type == 5:
                            static_info['ShipName'] = parts[9].strip().replace('@', '')
                        elif msg_type == 24:
                            static_info['ShipName'] = parts[7].strip().replace('@', '')
                except(ValueError, IndexError):
                    continue
            for item in sorted_messages:
                msg = item['msg']
                ts = item['ts']
                parts = msg.split(',')
                if not ts:
                    continue
                line_type = parts[0]
                record = None
                try:
                    if line_type == '$SP':
                        lat, lon = float(parts[6]), float(parts[5])
                        speed_kts = float(parts[8]) * 1.94384
                        direction = float(parts[10]) if parts[9] == '1' else 0.0
                        dist, bear = calculate_distance_bearing(home_location[0], home_location[1], lat, lon)
                        date, time = parse_timestamp_from_dt_obj(ts)
                        record = {"ID": target_id, "类型": "地面", "日期": date, "时间": time,
                                  "距离(km)": round(dist, 2), "方位(°)": round(bear, 2),
                                  "速度(kts)": round(speed_kts, 2), "方向(°)": direction}
                    elif line_type == '$AIS':
                        msg_type = int(parts[1])
                        if msg_type in [1, 2, 3, 18]:
                            lat, lon = float(parts[7]), float(parts[6])
                            speed_kts = float(parts[8])
                            direction = float(parts[9])
                            dist, bear = calculate_distance_bearing(home_location[0], home_location[1], lat, lon)
                            date, time = parse_timestamp_from_dt_obj(ts)
                            display_id = f"{static_info.get('ShipName')}({target_id})" if static_info.get(
                                'ShipName') else target_id
                            record = {"ID": display_id, "类型": "航船", "日期": date, "时间": time,
                                      "距离(km)": round(dist, 2), "方位(°)": round(bear, 2),
                                      "速度(kts)": speed_kts, "方向(°)": direction}
                except (ValueError, IndexError):
                    continue
                if record:
                    final_records.append(record)
    return final_records


# --- 图形界面应用类 (已修正布局) ---
class App:
    def __init__(self, root):
        self.root = root
        self.root.title("FST数据处理工具")
        self.root.geometry("1200x700")
        self.full_data = []
        self.current_display_data = []
        self.total_records = 0
        self.all_ids = []

        self.record_queue = []
        self.record_queue_lock = threading.Lock()
        self.loading_finished = False

        self.executor = None

        top_frame = tk.Frame(root, padx=10, pady=10)
        top_frame.pack(fill="x")

        top_frame.grid_columnconfigure(0, weight=1)
        top_frame.grid_columnconfigure(1, weight=0)
        top_frame.grid_rowconfigure(0, weight=1)

        filter_labelframe = ttk.LabelFrame(top_frame, text="数据筛选")
        filter_labelframe.grid(row=0, column=0, sticky="nsew")

        self.filter_vars = {
            'id': tk.BooleanVar(value=True),
            'type': tk.BooleanVar(value=True),
            'time_range': tk.BooleanVar(value=True),
            'dist': tk.BooleanVar(value=True),
            'bear': tk.BooleanVar(value=True),
            'speed': tk.BooleanVar(value=True)
        }

        self.widgets = {
            'id': ['id_filter_entry', 'id_suggestions_listbox'],
            'type': 'type_filter_combo',
            'time_range': ['start_time_entry', 'end_time_entry'],
            'dist': 'dist_entry',
            'bear': 'bear_entry',
            'speed': 'speed_entry'
        }

        # --- 布局修正: 将建议列表放在新的一行 ---
        tk.Checkbutton(filter_labelframe, variable=self.filter_vars['id'],
                       command=lambda: self.toggle_widgets('id')).grid(row=0, column=0, padx=5, pady=5, sticky="w")
        tk.Label(filter_labelframe, text="目标ID/名称:").grid(row=0, column=1, padx=(0, 5), pady=5, sticky="w")
        self.id_filter_entry = tk.Entry(filter_labelframe, state="normal")
        self.id_filter_entry.grid(row=0, column=2, padx=(0, 20), pady=5, sticky="ew")
        self.id_filter_entry.bind("<KeyRelease>", self._update_id_suggestions)

        self.id_suggestions_listbox = tk.Listbox(filter_labelframe, exportselection=False, height=5, state="disabled")
        self.id_suggestions_listbox.grid(row=1, column=2, padx=(0, 20), pady=0, sticky="ew")
        self.id_suggestions_listbox.bind("<<ListboxSelect>>", self._select_id_from_listbox)
        self.id_suggestions_listbox.grid_remove()

        tk.Checkbutton(filter_labelframe, variable=self.filter_vars['type'],
                       command=lambda: self.toggle_widgets('type')).grid(row=0, column=3, padx=5, pady=5, sticky="w")
        tk.Label(filter_labelframe, text="目标类型:").grid(row=0, column=4, padx=(0, 5), pady=5, sticky="w")
        self.type_filter_combo = ttk.Combobox(filter_labelframe, values=['(所有类型)', '飞机', '航船'],
                                              state="readonly")
        self.type_filter_combo.set('(所有类型)')
        self.type_filter_combo.grid(row=0, column=5, padx=5, pady=5, sticky="ew")

        # --- 布局修正: 将后续控件的行号整体后移 ---
        tk.Checkbutton(filter_labelframe, variable=self.filter_vars['time_range'],
                       command=lambda: self.toggle_widgets('time_range')).grid(row=2, column=0, padx=5, pady=5,
                                                                               sticky="w")
        tk.Label(filter_labelframe, text="起始时间 (HH:MM:SS):").grid(row=2, column=1, padx=(0, 5), pady=5, sticky="w")
        self.start_time_entry = tk.Entry(filter_labelframe, state="normal")
        self.start_time_entry.grid(row=2, column=2, padx=(0, 20), pady=5, sticky="ew")

        tk.Label(filter_labelframe, text="结束时间 (HH:MM:SS):").grid(row=2, column=3, padx=10, pady=5, sticky="w",
                                                                      columnspan=2)
        self.end_time_entry = tk.Entry(filter_labelframe, state="normal")
        self.end_time_entry.grid(row=2, column=5, padx=5, pady=5, sticky="ew")

        tk.Checkbutton(filter_labelframe, variable=self.filter_vars['dist'],
                       command=lambda: self.toggle_widgets('dist')).grid(row=3, column=0, padx=5, pady=5, sticky="w")
        tk.Label(filter_labelframe, text="距离 (km, e.g., 50-100):").grid(row=3, column=1, padx=(0, 5), pady=5,
                                                                          sticky="w")
        self.dist_entry = tk.Entry(filter_labelframe, state="normal")
        self.dist_entry.grid(row=3, column=2, padx=(0, 20), pady=5, sticky="ew")

        tk.Checkbutton(filter_labelframe, variable=self.filter_vars['bear'],
                       command=lambda: self.toggle_widgets('bear')).grid(row=3, column=3, padx=5, pady=5, sticky="w")
        tk.Label(filter_labelframe, text="方位 (°, e.g., 90-180):").grid(row=3, column=4, padx=(0, 5), pady=5,
                                                                         sticky="w")
        self.bear_entry = tk.Entry(filter_labelframe, state="normal")
        self.bear_entry.grid(row=3, column=5, padx=5, pady=5, sticky="ew")

        tk.Checkbutton(filter_labelframe, variable=self.filter_vars['speed'],
                       command=lambda: self.toggle_widgets('speed')).grid(row=4, column=0, padx=5, pady=5, sticky="w")
        tk.Label(filter_labelframe, text="速度 (kts, e.g., >200):").grid(row=4, column=1, padx=(0, 5), pady=5,
                                                                         sticky="w")
        self.speed_entry = tk.Entry(filter_labelframe, state="normal")
        self.speed_entry.grid(row=4, column=2, padx=(0, 20), pady=5, sticky="ew")

        filter_labelframe.grid_columnconfigure(2, weight=1)
        filter_labelframe.grid_columnconfigure(5, weight=1)

        filter_labelframe.grid_rowconfigure(0, weight=1)
        filter_labelframe.grid_rowconfigure(1, weight=1)
        filter_labelframe.grid_rowconfigure(2, weight=1)
        filter_labelframe.grid_rowconfigure(3, weight=1)
        filter_labelframe.grid_rowconfigure(4, weight=1)

        process_labelframe = ttk.LabelFrame(top_frame, text="数据处理")
        process_labelframe.grid(row=0, column=1, sticky="nsew", padx=(20, 0))

        self.select_button = tk.Button(process_labelframe, text="选择日志文件", command=self.select_files, width=20)
        self.select_button.grid(row=0, column=0, padx=10, pady=10, sticky="ew")
        self.filter_button = tk.Button(process_labelframe, text="应用筛选", command=self.apply_filters,
                                       state="disabled", width=20)
        self.filter_button.grid(row=1, column=0, padx=10, pady=10, sticky="ew")
        self.save_button = tk.Button(process_labelframe, text="保存为表格 (.csv)", command=self.save_to_csv,
                                     state="disabled", width=20)
        self.save_button.grid(row=2, column=0, padx=10, pady=10, sticky="ew")

        self.status_label = tk.Label(process_labelframe, text="", fg="blue", justify="left")
        self.status_label.grid(row=3, column=0, padx=10, pady=(5, 0), sticky="ew")

        process_labelframe.grid_columnconfigure(0, weight=1)
        process_labelframe.grid_rowconfigure(3, weight=1)

        tree_frame = tk.Frame(root, padx=10, pady=10)
        tree_frame.pack(fill="both", expand=True)
        self.columns = ("ID", "类型", "日期", "时间", "距离(km)", "方位(°)", "速度(kts)", "方向(°)")
        self.tree = ttk.Treeview(tree_frame, columns=self.columns, show="headings")
        for col in self.columns:
            self.tree.heading(col, text=col)
            self.tree.column(col, width=120, anchor="center")
        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=self.tree.yview)
        hsb = ttk.Scrollbar(tree_frame, orient="horizontal", command=self.tree.xview)
        self.tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        vsb.pack(side="right", fill="y")
        hsb.pack(side="bottom", fill="x")
        self.tree.pack(fill="both", expand=True)
        self.tree.tag_configure('retrospective', foreground='royalblue')

    def _get_full_records_with_timestamps(self, data):
        """将数据中的日期和时间字符串转换为datetime对象，并添加到记录中"""
        new_data = []
        for row in data:
            row_copy = row.copy()
            row_copy['timestamp'] = parse_full_timestamp(row['日期'], row['时间'])
            new_data.append(row_copy)
        return new_data

    def _find_latest_record(self, data, target_ids):
        """从数据中找到每个目标ID的最新记录"""
        latest_records = {}
        for record in data:
            if record['ID'] in target_ids:
                if record['ID'] not in latest_records or record['timestamp'] > latest_records[record['ID']][
                    'timestamp']:
                    latest_records[record['ID']] = record
        return list(latest_records.values())

    def _get_target_ids_from_records(self, data):
        """从记录列表中提取所有目标ID"""
        return {record['ID'] for record in data}

    def _update_id_suggestions(self, event):
        """根据输入框内容更新建议列表"""
        input_text = self.id_filter_entry.get().strip().upper()
        if not input_text:
            self.id_suggestions_listbox.grid_remove()
            return

        self.id_suggestions_listbox.delete(0, tk.END)
        matching_ids = [uid for uid in self.all_ids if input_text in uid.upper()]

        if matching_ids:
            self.id_suggestions_listbox.grid()
            for uid in matching_ids:
                self.id_suggestions_listbox.insert(tk.END, uid)
            self.id_suggestions_listbox.config(state="normal")
        else:
            self.id_suggestions_listbox.grid_remove()

    def _select_id_from_listbox(self, event):
        """从建议列表中选择一个ID，并填入输入框"""
        if self.id_suggestions_listbox.curselection():
            selected_id = self.id_suggestions_listbox.get(self.id_suggestions_listbox.curselection())
            self.id_filter_entry.delete(0, tk.END)
            self.id_filter_entry.insert(0, selected_id)
            self.id_suggestions_listbox.grid_remove()

    def toggle_widgets(self, var_name):
        """根据复选框状态启用或禁用相关组件"""
        widget_names = self.widgets[var_name]
        if not isinstance(widget_names, list):
            widget_names = [widget_names]

        is_checked = self.filter_vars[var_name].get()

        for name in widget_names:
            widget = getattr(self, name)
            if name == 'id_filter_entry':
                widget.config(state="normal" if is_checked else "disabled")
            elif name == 'id_suggestions_listbox':
                widget.config(state="normal" if is_checked else "disabled")
            elif isinstance(widget, ttk.Combobox):
                widget.config(state="readonly" if is_checked else "disabled")
            else:
                widget.config(state="normal" if is_checked else "disabled")

    def select_files(self):
        file_paths = filedialog.askopenfilenames(title="请选择一个或多个日志文件",
                                                 filetypes=(("日志文件", "*.a3h *.txt"), ("所有文件", "*.*")))
        if not file_paths:
            return

        self.select_button.config(state="disabled")
        self.filter_button.config(state="disabled")
        self.save_button.config(state="disabled")
        for i in self.tree.get_children(): self.tree.delete(i)

        self.status_label.config(text="正在加载文件...")
        self.root.title("FST数据处理工具 - 正在加载...")
        self.root.update_idletasks()

        self.full_data = []
        self.current_display_data = []
        self.total_records = 0
        self.record_queue = []
        self.loading_finished = False
        self.all_ids = []

        # --- 创建线程池 ---
        self.executor = concurrent.futures.ThreadPoolExecutor(max_workers=4)  # 通常设置为CPU核心数

        # --- 将文件解析任务提交给线程池 ---
        future_to_file = {self.executor.submit(parse_log_file, file_path): file_path for file_path in file_paths}

        # --- 在主线程中定期检查任务完成情况 ---
        self.root.after(100, self._check_futures, future_to_file)

    def _check_futures(self, future_to_file):
        """主线程中检查后台线程任务是否完成"""
        completed_futures = [future for future in future_to_file if future.done()]

        for future in completed_futures:
            try:
                records = future.result()
                if records:
                    with self.record_queue_lock:
                        self.record_queue.extend(records)
                self._update_file_status(future_to_file[future])
            except Exception as e:
                self.root.after(0, lambda: messagebox.showerror("加载错误", f"在加载文件时发生错误：{e}"))

            # 从待处理任务中移除已完成的任务
            del future_to_file[future]

        if future_to_file:
            self.root.after(100, self._check_futures, future_to_file)
        else:
            self.loading_finished = True
            # 关闭线程池
            self.executor.shutdown(wait=True)
            self._process_record_queue()

    def _update_file_status(self, file_path):
        """在主线程中更新当前正在加载的文件名"""
        self.status_label.config(text=f"正在处理文件: {file_path}")
        self.root.update_idletasks()

    def _process_record_queue(self):
        """主线程中执行，定时从队列中取出记录并批量更新GUI"""
        new_records = []
        with self.record_queue_lock:
            if self.record_queue:
                new_records.extend(self.record_queue)
                self.record_queue.clear()

        if new_records:
            for record in new_records:
                self.full_data.append(record)
                self.tree.insert("", "end", values=[record.get(col, "") for col in self.columns])
            self.total_records = len(self.full_data)
            # print(f"已加载 {self.total_records} 条记录...")
            self.status_label.config(text=f"已加载 {self.total_records} 条记录...")

        if not self.loading_finished:
            self.root.after(100, self._process_record_queue)
        else:
            self._loading_complete_gui_update()

    def _loading_complete_gui_update(self):
        """主线程中执行，加载完成后进行最终更新"""
        # 最终去重和排序
        unique_records = {tuple(sorted(r.items())): r for r in self.full_data}.values()
        self.full_data = sorted(list(unique_records), key=lambda x: (x['日期'], x['时间']))

        # 重新填充表格以显示去重和排序后的数据
        self.display_data_in_table(self.full_data)

        if self.full_data:
            self.filter_button.config(state="normal")
            self.save_button.config(state="normal")

            self.all_ids = sorted(list(set(record['ID'] for record in self.full_data)))
            self.id_filter_entry.config(state="normal")

            self.type_filter_combo['values'] = ['(所有类型)', '飞机', '航船', '地面']
            self.type_filter_combo.set('(所有类型)')

            messagebox.showinfo("成功", f"数据加载完成，共找到 {len(self.full_data)} 条有效轨迹点。")
        else:
            messagebox.showinfo("提示", "未能在所选文件中找到任何有效的目标数据。")
            self.id_filter_entry.config(state="disabled")

        self.select_button.config(state="normal")
        self.status_label.config(text=f"加载完成，共 {len(self.full_data)} 条记录。")
        self.root.title("FST数据处理工具")

    def apply_filters(self):
        filtered_data = self.full_data

        # --- 优化点: 使用新的输入框进行筛选 ---
        if self.filter_vars['id'].get():
            selected_id = self.id_filter_entry.get().strip()
            if selected_id:
                filtered_data = [row for row in filtered_data if row.get("ID") == selected_id]

        if self.filter_vars['type'].get():
            selected_type = self.type_filter_combo.get()
            if selected_type and selected_type != '(所有类型)':
                filtered_data = [row for row in filtered_data if row.get("类型") == selected_type]

        if self.filter_vars['time_range'].get():
            start_time_str = self.start_time_entry.get().strip()
            end_time_str = self.end_time_entry.get().strip()

            try:
                # 如果起止时间都为空，则不进行时间筛选
                if not start_time_str and not end_time_str:
                    for row in filtered_data:
                        row['is_retrospective'] = False
                else:
                    start_time_obj = datetime.strptime(start_time_str, "%H:%M:%S").time() if start_time_str else None
                    end_time_obj = datetime.strptime(end_time_str, "%H:%M:%S").time() if end_time_str else None

                    # 获取带有完整时间戳的记录，以便进行精确比较
                    full_data_with_ts = self._get_full_records_with_timestamps(filtered_data)

                    # 第一步：主要筛选，找出主时间段内的记录
                    main_filtered_data = []
                    for record in full_data_with_ts:
                        if self._is_time_in_range(record, start_time_obj, end_time_obj):
                            record['is_retrospective'] = False
                            main_filtered_data.append(record)

                    # 提取主要筛选结果中的所有目标ID
                    main_target_ids = self._get_target_ids_from_records(main_filtered_data)

                    # 第二步：回溯筛选，找出主时间段内未出现的目标
                    retrospective_filtered_data = []

                    if self.full_data:
                        # 确保有日期来构建完整的datetime对象
                        base_date_str = self.full_data[0]['日期']

                        start_datetime = parse_full_timestamp(base_date_str, start_time_str) if start_time_str else None
                        end_datetime = parse_full_timestamp(base_date_str, end_time_str) if end_time_str else None

                        # 定义回溯窗口
                        if start_datetime and end_datetime:
                            retrospective_start_time = start_datetime - timedelta(
                                seconds=TIME_RETROSPECTIVE_WINDOW_SECONDS)
                            retrospective_end_time = end_datetime
                        elif start_datetime:
                            retrospective_start_time = start_datetime - timedelta(
                                seconds=TIME_RETROSPECTIVE_WINDOW_SECONDS)
                            retrospective_end_time = start_datetime
                        elif end_datetime:
                            retrospective_start_time = end_datetime - timedelta(
                                seconds=TIME_RETROSPECTIVE_WINDOW_SECONDS)
                            retrospective_end_time = end_datetime
                        else:
                            retrospective_start_time = None
                            retrospective_end_time = None

                        if retrospective_start_time and retrospective_end_time:
                            for record in full_data_with_ts:
                                # 检查目标ID是否在主要筛选结果中
                                if record['ID'] not in main_target_ids:
                                    if retrospective_start_time <= record['timestamp'] < retrospective_end_time:
                                        record['is_retrospective'] = True
                                        retrospective_filtered_data.append(record)

                    # 对回溯数据进行精简，每个ID只保留最新的一条
                    retrospective_latest_records = self._find_latest_record(retrospective_filtered_data,
                                                                            self._get_target_ids_from_records(
                                                                                retrospective_filtered_data))

                    # 合并主要筛选结果和回溯结果
                    filtered_data = main_filtered_data + retrospective_latest_records

            except ValueError:
                messagebox.showerror("输入错误", "时间格式不正确。请使用 HH:MM:SS 格式。")
                return

        def filter_by_range(data, key, entry):
            entry_str = entry.get().strip()
            if not entry_str:
                return data
            try:
                if '-' in entry_str:
                    low, high = map(float, entry_str.split('-'))
                    return [row for row in data if row.get(key) is not None and low <= row[key] <= high]
                elif '>' in entry_str:
                    val = float(entry_str.replace('>', '').strip())
                    return [row for row in data if row.get(key) is not None and row[key] > val]
                elif '<' in entry_str:
                    val = float(entry_str.replace('<', '').strip())
                    return [row for row in data if row.get(key) is not None and row[key] < val]
                else:
                    val = float(entry_str)
                    return [row for row in data if row.get(key) is not None and abs(row[key] - val) < 1e-6]
            except (ValueError, KeyError):
                messagebox.showerror("输入错误", f"'{key}' 的筛选条件格式不正确。");
                return data

        if self.filter_vars['dist'].get():
            filtered_data = filter_by_range(filtered_data, "距离(km)", self.dist_entry)
        if self.filter_vars['bear'].get():
            filtered_data = filter_by_range(filtered_data, "方位(°)", self.bear_entry)
        if self.filter_vars['speed'].get():
            filtered_data = filter_by_range(filtered_data, "速度(kts)", self.speed_entry)

        self.display_data_in_table(filtered_data)

    def _is_time_in_range(self, row, start_time_obj, end_time_obj):
        """私有方法：检查记录的时间是否在指定范围内"""
        try:
            record_time_str = row['时间']
            record_time_obj = datetime.strptime(record_time_str, "%H:%M:%S").time()
            if start_time_obj and end_time_obj:
                if start_time_obj <= end_time_obj:
                    return start_time_obj <= record_time_obj <= end_time_obj
                else:
                    return record_time_obj >= start_time_obj or record_time_obj <= end_time_obj
            elif start_time_obj:
                return record_time_obj >= start_time_obj
            elif end_time_obj:
                return record_time_obj <= end_time_obj
            return True
        except ValueError:
            return False

    def display_data_in_table(self, data):
        for i in self.tree.get_children():
            self.tree.delete(i)

        self.current_display_data = data
        for row in data:
            tags = ()
            if row.get('is_retrospective', False):
                tags = ('retrospective',)
            self.tree.insert("", "end", values=[row.get(col, "") for col in self.columns], tags=tags)

        if not data and self.full_data:
            messagebox.showinfo("无结果", "没有满足筛选条件的数据。")

    def save_to_csv(self):
        if not self.current_display_data:
            messagebox.showwarning("无数据", "表格中没有数据可以保存。")
            return
        file_path = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV (逗号分隔)", "*.csv")],
                                                 title="将数据保存为 CSV 文件")
        if not file_path:
            return
        try:
            with open(file_path, 'w', newline='', encoding='utf-8-sig') as f:
                writer = csv.DictWriter(f, fieldnames=self.columns)
                writer.writeheader()
                writer.writerows(self.current_display_data)
            messagebox.showinfo("成功", f"数据已成功保存到:\n{file_path}")
        except Exception as e:
            messagebox.showerror("保存失败", f"无法保存文件。\n错误: {e}")


if __name__ == "__main__":
    root = tk.Tk()
    app = App(root)
    root.mainloop()