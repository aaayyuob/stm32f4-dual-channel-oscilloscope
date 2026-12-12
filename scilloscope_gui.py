import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import math
import time
import threading
from collections import deque

try:
    import serial
    import serial.tools.list_ports
    SERIAL_AVAILABLE = True
except ImportError:
    SERIAL_AVAILABLE = False

SAMPLE_RATE = 1000.0  # 1 kHz sampling rate (matches TIM6 in STM32 firmware)
VREF = 3.3            # STM32F429 ADC reference voltage
ADC_MAX = 4095.0      # 12-bit ADC resolution


class DigitalOscilloscopeApp:
    def __init__(self, root):
        self.root = root
        self.root.title("STM32F429 Two-Channel Digital Oscilloscope")
        self.root.geometry("1250x750")
        self.root.configure(bg="#181c20")

        # Data buffers
        self.buffer_size = 2000
        self.ch1_data = deque([0.0] * self.buffer_size, maxlen=self.buffer_size)
        self.ch2_data = deque([0.0] * self.buffer_size, maxlen=self.buffer_size)
        self.lock = threading.Lock()

        # Runtime states
        self.is_connected = False
        self.is_simulating = False
        self.is_paused = False
        self.trigger_enabled = True
        self.last_packet_time = 0.0

        self.serial_port = None
        self.worker_thread = None
        self.stop_event = threading.Event()

        # Scale & channel variables
        self.ch1_visible = tk.BooleanVar(value=True)
        self.ch2_visible = tk.BooleanVar(value=True)
        self.math_visible = tk.BooleanVar(value=False)
        self.coupling_mode = tk.StringVar(value="DC")
        self.v_per_div = tk.DoubleVar(value=0.5)
        self.samples_per_screen = tk.IntVar(value=200)

        # Vertical offset variables
        self.ch1_offset = tk.DoubleVar(value=0.0)
        self.ch2_offset = tk.DoubleVar(value=0.0)

        # Trigger settings
        self.trig_source = tk.StringVar(value="CH1")
        self.trig_edge = tk.StringVar(value="Rising")
        self.trig_level = tk.DoubleVar(value=1.65)

        # Measurement cursors (Vertical Time X1/X2 & Horizontal Voltage Y1/Y2)
        self.cursors_enabled = tk.BooleanVar(value=False)
        self.cursor_x1_ratio = 0.25
        self.cursor_x2_ratio = 0.65
        self.cursor_y1_ratio = 0.25
        self.cursor_y2_ratio = 0.60
        self.active_cursor = None

        self._build_ui()
        self._refresh_ports()
        self._update_plot()

    def _build_ui(self):
        # --- Top Control Bar ---
        top_bar = tk.Frame(self.root, bg="#22272e", pady=7, padx=10)
        top_bar.pack(fill=tk.X)

        tk.Label(top_bar, text="COM Port:", fg="#adbac7", bg="#22272e",
                 font=("Segoe UI", 10, "bold")).pack(side=tk.LEFT, padx=(0, 5))

        self.port_combo = ttk.Combobox(top_bar, width=26, state="readonly")
        self.port_combo.pack(side=tk.LEFT, padx=3)

        self.btn_refresh = tk.Button(top_bar, text="↻", command=self._refresh_ports,
                                     bg="#373e47", fg="white", relief=tk.FLAT, width=3)
        self.btn_refresh.pack(side=tk.LEFT, padx=3)

        self.btn_connect = tk.Button(top_bar, text="Connect", command=self._toggle_connect,
                                     bg="#2ea043", fg="white", font=("Segoe UI", 9, "bold"),
                                     relief=tk.FLAT, width=11)
        self.btn_connect.pack(side=tk.LEFT, padx=6)

        self.btn_sim = tk.Button(top_bar, text="Start Simulation", command=self._toggle_simulation,
                                 bg="#1f6feb", fg="white", font=("Segoe UI", 9, "bold"),
                                 relief=tk.FLAT, width=15)
        self.btn_sim.pack(side=tk.LEFT, padx=6)

        tk.Frame(top_bar, width=2, bg="#444c56").pack(side=tk.LEFT, fill=tk.Y, padx=10)

        self.btn_pause = tk.Button(top_bar, text="Pause", command=self._toggle_pause,
                                   bg="#373e47", fg="white", font=("Segoe UI", 9, "bold"),
                                   relief=tk.FLAT, width=9)
        self.btn_pause.pack(side=tk.LEFT, padx=4)

        self.btn_trig = tk.Button(top_bar, text="Trigger: ON", command=self._toggle_trigger,
                                  bg="#d29922", fg="black", font=("Segoe UI", 9, "bold"),
                                  relief=tk.FLAT, width=11)
        self.btn_trig.pack(side=tk.LEFT, padx=4)

        self.btn_save = tk.Button(top_bar, text="Save CSV", command=self._export_csv,
                                  bg="#373e47", fg="white", font=("Segoe UI", 9),
                                  relief=tk.FLAT, width=10)
        self.btn_save.pack(side=tk.RIGHT, padx=4)

        # --- Main Workspace ---
        main_frame = tk.Frame(self.root, bg="#181c20")
        main_frame.pack(fill=tk.BOTH, expand=True, padx=10, pady=6)

        # Waveform Canvas
        self.canvas_w = 880
        self.canvas_h = 620
        self.canvas = tk.Canvas(main_frame, width=self.canvas_w, height=self.canvas_h,
                                bg="#0d1117", highlightthickness=1, highlightbackground="#30363d")
        self.canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)

        self.canvas.bind("<Button-1>", self._on_canvas_click)
        self.canvas.bind("<B1-Motion>", self._on_canvas_drag)
        self.canvas.bind("<ButtonRelease-1>", self._on_canvas_release)

        # --- Right Control & Measurement Panel ---
        side_panel = tk.Frame(main_frame, width=325, bg="#22272e", padx=10, pady=8)
        side_panel.pack(side=tk.RIGHT, fill=tk.Y, padx=(10, 0))
        side_panel.pack_propagate(False)

        # 1. Scale, Coupling & Math
        tk.Label(side_panel, text="1. SCALE, COUPLING & MATH", fg="#8b949e", bg="#22272e",
                 font=("Segoe UI", 8, "bold")).pack(anchor="w")

        v_row = tk.Frame(side_panel, bg="#22272e")
        v_row.pack(fill=tk.X, pady=1)
        tk.Label(v_row, text="V/div:", fg="#cdd9e5", bg="#22272e", width=6, anchor="w").pack(side=tk.LEFT)
        for val in [0.2, 0.5, 1.0]:
            tk.Radiobutton(v_row, text=f"{val}V", variable=self.v_per_div, value=val,
                           bg="#22272e", fg="white", selectcolor="#181c20",
                           activebackground="#22272e", font=("Segoe UI", 8)).pack(side=tk.LEFT, padx=3)

        t_row = tk.Frame(side_panel, bg="#22272e")
        t_row.pack(fill=tk.X, pady=1)
        tk.Label(t_row, text="Samples:", fg="#cdd9e5", bg="#22272e", width=7, anchor="w").pack(side=tk.LEFT)
        for smp in [100, 200, 500]:
            tk.Radiobutton(t_row, text=f"{smp}", variable=self.samples_per_screen, value=smp,
                           bg="#22272e", fg="white", selectcolor="#181c20",
                           activebackground="#22272e", font=("Segoe UI", 8)).pack(side=tk.LEFT, padx=3)

        cm_row = tk.Frame(side_panel, bg="#22272e")
        cm_row.pack(fill=tk.X, pady=2)
        tk.Label(cm_row, text="Coupling:", fg="#cdd9e5", bg="#22272e", font=("Segoe UI", 8)).pack(side=tk.LEFT)
        for mode in ["DC", "AC"]:
            tk.Radiobutton(cm_row, text=mode, variable=self.coupling_mode, value=mode,
                           bg="#22272e", fg="#79c0ff", selectcolor="#181c20",
                           activebackground="#22272e", font=("Segoe UI", 8, "bold")).pack(side=tk.LEFT, padx=2)

        tk.Checkbutton(cm_row, text="MATH (CH1-CH2)", variable=self.math_visible,
                       fg="#ff7b72", bg="#22272e", selectcolor="#181c20",
                       font=("Segoe UI", 8, "bold"), activebackground="#22272e").pack(side=tk.RIGHT)

        ttk.Separator(side_panel, orient="horizontal").pack(fill=tk.X, pady=4)

        # 2. Vertical Position (Offset)
        off_hdr = tk.Frame(side_panel, bg="#22272e")
        off_hdr.pack(fill=tk.X)
        tk.Label(off_hdr, text="2. VERTICAL POSITION (OFFSET)", fg="#8b949e", bg="#22272e",
                 font=("Segoe UI", 8, "bold")).pack(side=tk.LEFT)
        tk.Button(off_hdr, text="Reset 0V", command=self._reset_offsets, bg="#373e47", fg="white",
                  relief=tk.FLAT, font=("Segoe UI", 7), padx=5).pack(side=tk.RIGHT)

        off1_row = tk.Frame(side_panel, bg="#22272e")
        off1_row.pack(fill=tk.X)
        tk.Label(off1_row, text="CH1:", fg="#ffd700", bg="#22272e", font=("Segoe UI", 8, "bold"), width=4).pack(side=tk.LEFT)
        tk.Scale(off1_row, from_=-3.0, to=3.0, resolution=0.05, orient=tk.HORIZONTAL,
                 variable=self.ch1_offset, bg="#22272e", fg="#ffd700", highlightthickness=0,
                 troughcolor="#181c20", sliderlength=14, showvalue=True, font=("Consolas", 8)).pack(side=tk.LEFT, fill=tk.X, expand=True)

        off2_row = tk.Frame(side_panel, bg="#22272e")
        off2_row.pack(fill=tk.X)
        tk.Label(off2_row, text="CH2:", fg="#00e5ff", bg="#22272e", font=("Segoe UI", 8, "bold"), width=4).pack(side=tk.LEFT)
        tk.Scale(off2_row, from_=-3.0, to=3.0, resolution=0.05, orient=tk.HORIZONTAL,
                 variable=self.ch2_offset, bg="#22272e", fg="#00e5ff", highlightthickness=0,
                 troughcolor="#181c20", sliderlength=14, showvalue=True, font=("Consolas", 8)).pack(side=tk.LEFT, fill=tk.X, expand=True)

        ttk.Separator(side_panel, orient="horizontal").pack(fill=tk.X, pady=4)

        # 3. Trigger Settings
        tk.Label(side_panel, text="3. TRIGGER SETTINGS", fg="#8b949e", bg="#22272e",
                 font=("Segoe UI", 8, "bold")).pack(anchor="w")

        trg_sel_row = tk.Frame(side_panel, bg="#22272e")
        trg_sel_row.pack(fill=tk.X, pady=1)
        tk.Label(trg_sel_row, text="Src:", fg="#cdd9e5", bg="#22272e", font=("Segoe UI", 8)).pack(side=tk.LEFT)
        for src, col in [("CH1", "#ffd700"), ("CH2", "#00e5ff")]:
            tk.Radiobutton(trg_sel_row, text=src, variable=self.trig_source, value=src,
                           bg="#22272e", fg=col, selectcolor="#181c20",
                           activebackground="#22272e", font=("Segoe UI", 8, "bold")).pack(side=tk.LEFT, padx=2)

        tk.Label(trg_sel_row, text="Edge:", fg="#cdd9e5", bg="#22272e", font=("Segoe UI", 8)).pack(side=tk.LEFT, padx=(6, 0))
        for edg, lbl in [("Rising", "↑"), ("Falling", "↓")]:
            tk.Radiobutton(trg_sel_row, text=lbl, variable=self.trig_edge, value=edg,
                           bg="#22272e", fg="#d2a8ff", selectcolor="#181c20",
                           activebackground="#22272e", font=("Segoe UI", 9, "bold")).pack(side=tk.LEFT, padx=1)

        trg_lvl_row = tk.Frame(side_panel, bg="#22272e")
        trg_lvl_row.pack(fill=tk.X)
        tk.Label(trg_lvl_row, text="Lvl(V):", fg="#d2a8ff", bg="#22272e", font=("Segoe UI", 8, "bold"), width=5).pack(side=tk.LEFT)
        tk.Scale(trg_lvl_row, from_=0.0, to=3.3, resolution=0.05, orient=tk.HORIZONTAL,
                 variable=self.trig_level, bg="#22272e", fg="#d2a8ff", highlightthickness=0,
                 troughcolor="#181c20", sliderlength=14, showvalue=True, font=("Consolas", 8)).pack(side=tk.LEFT, fill=tk.X, expand=True)

        ttk.Separator(side_panel, orient="horizontal").pack(fill=tk.X, pady=4)

        # 4. Measurement Cursors (X1/X2 Time & Y1/Y2 Voltage)
        cur_hdr = tk.Frame(side_panel, bg="#22272e")
        cur_hdr.pack(fill=tk.X)
        tk.Checkbutton(cur_hdr, text="4. CURSORS (Drag X1/X2 & Y1/Y2)", variable=self.cursors_enabled,
                       fg="#56d364", bg="#22272e", selectcolor="#181c20",
                       font=("Segoe UI", 8, "bold"), activebackground="#22272e").pack(side=tk.LEFT)

        self.lbl_cursors = tk.Label(
            side_panel,
            text="X: Δt: -- ms | 1/Δt: -- Hz\nY: Y1:--V Y2:--V | ΔV:--V\n@X1 Wave Diff (CH1-CH2): --V",
            fg="#56d364", bg="#181c20", justify=tk.LEFT,
            font=("Consolas", 8), padx=8, pady=5
        )
        self.lbl_cursors.pack(fill=tk.X, pady=(2, 4))

        ttk.Separator(side_panel, orient="horizontal").pack(fill=tk.X, pady=4)

        # 5. Automated Channel Measurements
        stats_container = tk.Frame(side_panel, bg="#22272e")
        stats_container.pack(fill=tk.BOTH, expand=True)

        ch1_box = tk.Frame(stats_container, bg="#22272e")
        ch1_box.pack(side=tk.LEFT, fill=tk.BOTH, expand=True, padx=(0, 3))
        tk.Checkbutton(ch1_box, text="CH1 (PA5)", variable=self.ch1_visible,
                       fg="#ffd700", bg="#22272e", selectcolor="#181c20",
                       font=("Segoe UI", 9, "bold"), activebackground="#22272e").pack(anchor="w")
        self.lbl_ch1_stats = tk.Label(ch1_box, text="Vmax:+0.00V\nVmin:+0.00V\nVpp: 0.00V\nFreq:0.0Hz",
                                      fg="#ffd700", bg="#181c20", justify=tk.LEFT,
                                      font=("Consolas", 9), padx=6, pady=6)
        self.lbl_ch1_stats.pack(fill=tk.BOTH, expand=True)

        ch2_box = tk.Frame(stats_container, bg="#22272e")
        ch2_box.pack(side=tk.RIGHT, fill=tk.BOTH, expand=True, padx=(3, 0))
        tk.Checkbutton(ch2_box, text="CH2 (PC3)", variable=self.ch2_visible,
                       fg="#00e5ff", bg="#22272e", selectcolor="#181c20",
                       font=("Segoe UI", 9, "bold"), activebackground="#22272e").pack(anchor="w")
        self.lbl_ch2_stats = tk.Label(ch2_box, text="Vmax:+0.00V\nVmin:+0.00V\nVpp: 0.00V\nFreq:0.0Hz",
                                      fg="#00e5ff", bg="#181c20", justify=tk.LEFT,
                                      font=("Consolas", 9), padx=6, pady=6)
        self.lbl_ch2_stats.pack(fill=tk.BOTH, expand=True)

        # Bottom Status Bar
        self.status_var = tk.StringVar(value="Ready — Select a valid COM port or click 'Start Simulation'")
        status_bar = tk.Label(self.root, textvariable=self.status_var, bg="#161b22",
                              fg="#8b949e", anchor="w", padx=10, pady=4, font=("Segoe UI", 9))
        status_bar.pack(fill=tk.X, side=tk.BOTTOM)

    def _reset_offsets(self):
        self.ch1_offset.set(0.0)
        self.ch2_offset.set(0.0)

    def _on_canvas_click(self, event):
        if not self.cursors_enabled.get():
            return
        w = max(1, self.canvas.winfo_width())
        h = max(1, self.canvas.winfo_height())

        # Pixel distance to each of the 4 cursor lines (X1, X2 vertical; Y1, Y2 horizontal)
        distances = {
            "X1": abs(event.x - self.cursor_x1_ratio * w),
            "X2": abs(event.x - self.cursor_x2_ratio * w),
            "Y1": abs(event.y - self.cursor_y1_ratio * h),
            "Y2": abs(event.y - self.cursor_y2_ratio * h),
        }
        self.active_cursor = min(distances, key=distances.get)
        self._update_cursor_pos(event.x / w, event.y / h)

    def _on_canvas_drag(self, event):
        if not self.cursors_enabled.get() or not self.active_cursor:
            return
        w = max(1, self.canvas.winfo_width())
        h = max(1, self.canvas.winfo_height())
        self._update_cursor_pos(event.x / w, event.y / h)

    def _on_canvas_release(self, event):
        self.active_cursor = None

    def _update_cursor_pos(self, x_ratio, y_ratio):
        x_ratio = max(0.0, min(1.0, x_ratio))
        y_ratio = max(0.0, min(1.0, y_ratio))
        if self.active_cursor == "X1":
            self.cursor_x1_ratio = x_ratio
        elif self.active_cursor == "X2":
            self.cursor_x2_ratio = x_ratio
        elif self.active_cursor == "Y1":
            self.cursor_y1_ratio = y_ratio
        elif self.active_cursor == "Y2":
            self.cursor_y2_ratio = y_ratio

    def _refresh_ports(self):
        if not SERIAL_AVAILABLE:
            self.port_combo["values"] = ["pyserial missing"]
            self.port_combo.current(0)
            return
        ports = serial.tools.list_ports.comports()
        if ports:
            port_list = [f"{p.device} - {p.description}" for p in ports]
            self.port_combo["values"] = port_list
            self.port_combo.current(0)
        else:
            self.port_combo["values"] = ["No COM ports found"]
            self.port_combo.current(0)

    def _parse_sample_line(self, line):
        if "," not in line:
            return None
        parts = line.split(",")
        if len(parts) != 2:
            return None
        try:
            raw1 = int(parts[0].strip())
            raw2 = int(parts[1].strip())
            if 0 <= raw1 <= 4095 and 0 <= raw2 <= 4095:
                v1 = (raw1 / ADC_MAX) * VREF
                v2 = (raw2 / ADC_MAX) * VREF
                return v1, v2
        except ValueError:
            return None
        return None

    def _toggle_connect(self):
        if self.is_connected:
            self._stop_worker()
            return

        if not SERIAL_AVAILABLE:
            messagebox.showerror("Missing Library",
                                 "The 'pyserial' library is not installed.\nRun: py -m pip install pyserial")
            return

        selected = self.port_combo.get()
        if not selected or "No COM" in selected or "missing" in selected:
            messagebox.showwarning("Port Selection", "Please select a valid COM port first.")
            return

        port_name = selected.split(" - ")[0].strip()

        if self.is_simulating:
            self._stop_worker()

        ser = None
        try:
            self.status_var.set(f"Checking for STM32 data on {port_name}...")
            self.btn_connect.config(state=tk.DISABLED)
            self.root.update()

            ser = serial.Serial(port_name, 115200, timeout=0.1)
            ser.reset_input_buffer()

            # Verify that an STM32 board is actually streaming valid "ch1,ch2" frames
            valid_frames = 0
            deadline = time.perf_counter() + 1.2
            while time.perf_counter() < deadline and valid_frames < 2:
                raw_line = ser.readline().decode("ascii", errors="ignore").strip()
                if self._parse_sample_line(raw_line) is not None:
                    valid_frames += 1
                self.root.update()

            if valid_frames < 2:
                ser.close()
                self.btn_connect.config(state=tk.NORMAL)
                self.status_var.set("Connection aborted — No STM32 signal detected")
                messagebox.showerror(
                    "No STM32 Board Detected",
                    f"Opened {port_name}, but no valid data arrived from STM32.\n\n"
                    "Please check:\n"
                    "1. STM32F429 board and USB-to-TTL adapter are plugged in.\n"
                    "2. You selected the USB-to-TTL port (not an internal PC port).\n"
                    "3. PD5 (USART2 TX) on STM32 is wired to RXD on USB-to-TTL."
                )
                return

            self.serial_port = ser
            self.is_connected = True
            self.last_packet_time = time.perf_counter()
            self.stop_event.clear()
            self.btn_connect.config(state=tk.NORMAL, text="Disconnect", bg="#da3633")
            self.status_var.set(f"Connected to {port_name} @ 115200 bps — Receiving live STM32 data")
            self.worker_thread = threading.Thread(target=self._serial_reader_loop, args=(port_name,), daemon=True)
            self.worker_thread.start()

        except Exception as e:
            if ser and ser.is_open:
                ser.close()
            self.btn_connect.config(state=tk.NORMAL)
            self.status_var.set("Connection failed")
            messagebox.showerror("Connection Failed", f"Could not open {port_name}:\n{e}")

    def _toggle_simulation(self):
        if self.is_simulating:
            self._stop_worker()
            return

        if self.is_connected:
            self._stop_worker()

        self.is_simulating = True
        self.stop_event.clear()
        self.btn_sim.config(text="Stop Simulation", bg="#da3633")
        self.status_var.set("Simulation Active — CH1: 50 Hz Sine | CH2: 100 Hz Sine @ 1 kSa/s")
        self.worker_thread = threading.Thread(target=self._simulation_loop, daemon=True)
        self.worker_thread.start()

    def _stop_worker(self):
        self.stop_event.set()
        if self.serial_port and self.serial_port.is_open:
            try:
                self.serial_port.close()
            except Exception:
                pass
        self.is_connected = False
        self.is_simulating = False
        self.btn_connect.config(state=tk.NORMAL, text="Connect", bg="#2ea043")
        self.btn_sim.config(text="Start Simulation", bg="#1f6feb")
        self.status_var.set("Disconnected")

    def _toggle_pause(self):
        self.is_paused = not self.is_paused
        self.btn_pause.config(text="Resume" if self.is_paused else "Pause",
                              bg="#da3633" if self.is_paused else "#373e47")

    def _toggle_trigger(self):
        self.trigger_enabled = not self.trigger_enabled
        self.btn_trig.config(text="Trigger: ON" if self.trigger_enabled else "Trigger: OFF",
                             bg="#d29922" if self.trigger_enabled else "#373e47",
                             fg="black" if self.trigger_enabled else "white")

    def _serial_reader_loop(self, port_name):
        while not self.stop_event.is_set():
            try:
                raw_line = self.serial_port.readline().decode("ascii", errors="ignore").strip()
                parsed = self._parse_sample_line(raw_line)
                if parsed is not None:
                    v1, v2 = parsed
                    self.last_packet_time = time.perf_counter()
                    if not self.is_paused:
                        with self.lock:
                            self.ch1_data.append(v1)
                            self.ch2_data.append(v2)
                else:
                    if time.perf_counter() - self.last_packet_time > 1.5:
                        self.root.after(0, lambda: self.status_var.set(
                            f"Warning: Stream interrupted on {port_name} (check board/wiring)"
                        ))
            except Exception:
                if not self.stop_event.is_set():
                    self.root.after(0, self._stop_worker)
                break

    def _simulation_loop(self):
        t = 0.0
        dt = 1.0 / SAMPLE_RATE
        next_batch_time = time.perf_counter()

        while not self.stop_event.is_set():
            batch1, batch2 = [], []
            for _ in range(10):
                v1 = 1.65 + 1.35 * math.sin(2.0 * math.pi * 50.0 * t)   # 50 Hz
                v2 = 1.65 + 1.00 * math.sin(2.0 * math.pi * 100.0 * t)  # 100 Hz
                batch1.append(v1)
                batch2.append(v2)
                t += dt

            if not self.is_paused:
                with self.lock:
                    self.ch1_data.extend(batch1)
                    self.ch2_data.extend(batch2)

            next_batch_time += 0.01
            sleep_time = next_batch_time - time.perf_counter()
            if sleep_time > 0:
                time.sleep(sleep_time)

    def _measure_signal(self, samples):
        if not samples:
            return 0.0, 0.0, 0.0, 0.0
        vmax = max(samples)
        vmin = min(samples)
        vpp = vmax - vmin
        freq = 0.0

        if vpp > 0.15:
            mid = (vmax + vmin) / 2.0
            crossings = []
            for i in range(1, len(samples)):
                if samples[i - 1] < mid <= samples[i]:
                    crossings.append(i)
            if len(crossings) >= 2:
                span = crossings[-1] - crossings[0]
                if span > 0:
                    freq = ((len(crossings) - 1) * SAMPLE_RATE) / span

        return vmax, vmin, vpp, freq

    def _draw_grid(self, w, h):
        cols = 10
        rows = 8
        dx = w / cols
        dy = h / rows

        for c in range(1, cols):
            x = c * dx
            color = "#2d333b" if c == cols // 2 else "#1c2128"
            self.canvas.create_line(x, 0, x, h, fill=color)

        for r in range(1, rows):
            y = r * dy
            color = "#2d333b" if r == rows // 2 else "#1c2128"
            self.canvas.create_line(0, y, w, y, fill=color)

        v_div = self.v_per_div.get()
        t_div_ms = (self.samples_per_screen.get() / SAMPLE_RATE) * 1000.0 / cols
        coup = self.coupling_mode.get()
        self.canvas.create_text(10, 10, anchor="nw", fill="#8b949e", font=("Consolas", 9),
                                text=f"{v_div:.2f} V/div  |  {t_div_ms:.1f} ms/div  |  Coupling: {coup}  |  Fs: 1 kHz")

    def _update_plot(self):
        w = self.canvas.winfo_width()
        h = self.canvas.winfo_height()
        if w < 50:
            w, h = self.canvas_w, self.canvas_h

        self.canvas.delete("all")
        self._draw_grid(w, h)

        n_show = self.samples_per_screen.get()
        v_div = self.v_per_div.get()
        max_display_v = v_div * 8.0
        coupling = self.coupling_mode.get()
        off1 = self.ch1_offset.get()
        off2 = self.ch2_offset.get()

        with self.lock:
            buf1 = list(self.ch1_data)
            buf2 = list(self.ch2_data)

        trig_src = self.trig_source.get()
        trig_edge = self.trig_edge.get()
        trig_lvl = self.trig_level.get()
        src_buf = buf1 if trig_src == "CH1" else buf2

        start_idx = len(buf1) - n_show

        if self.trigger_enabled and len(src_buf) > n_show * 2:
            search_start = len(src_buf) - (n_show * 2)
            search_end = len(src_buf) - n_show
            for i in range(search_start + 1, search_end):
                if trig_edge == "Rising":
                    if src_buf[i - 1] < trig_lvl <= src_buf[i]:
                        start_idx = i
                        break
                else:
                    if src_buf[i - 1] > trig_lvl >= src_buf[i]:
                        start_idx = i
                        break

        raw_view1 = buf1[start_idx:start_idx + n_show]
        raw_view2 = buf2[start_idx:start_idx + n_show]

        if coupling == "AC" and raw_view1 and raw_view2:
            mean1 = sum(raw_view1) / len(raw_view1)
            mean2 = sum(raw_view2) / len(raw_view2)
            meas1 = [v - mean1 for v in raw_view1]
            meas2 = [v - mean2 for v in raw_view2]
            plot1 = [v + (max_display_v / 2.0) + off1 for v in meas1]
            plot2 = [v + (max_display_v / 2.0) + off2 for v in meas2]
            ref1_y = h - ((max_display_v / 2.0 + off1) / max_display_v) * h
            ref2_y = h - ((max_display_v / 2.0 + off2) / max_display_v) * h
        else:
            meas1 = raw_view1
            meas2 = raw_view2
            plot1 = [v + off1 for v in raw_view1]
            plot2 = [v + off2 for v in raw_view2]
            ref1_y = h - (off1 / max_display_v) * h
            ref2_y = h - (off2 / max_display_v) * h

        if 0 <= ref1_y <= h:
            self.canvas.create_text(4, ref1_y, anchor="w", text="1▶", fill="#ffd700", font=("Consolas", 8, "bold"))
        if 0 <= ref2_y <= h:
            self.canvas.create_text(4, ref2_y, anchor="w", text="2▶", fill="#00e5ff", font=("Consolas", 8, "bold"))

        if self.trigger_enabled:
            src_off = off1 if trig_src == "CH1" else off2
            if coupling == "AC" and src_buf:
                src_mean = sum(raw_view1 if trig_src == "CH1" else raw_view2) / max(1, len(raw_view1))
                disp_trig_v = (trig_lvl - src_mean) + (max_display_v / 2.0) + src_off
            else:
                disp_trig_v = trig_lvl + src_off
            trig_y = h - (disp_trig_v / max_display_v) * h
            if 0 <= trig_y <= h:
                self.canvas.create_line(0, trig_y, w, trig_y, fill="#a371f7", dash=(4, 4))
                self.canvas.create_text(w - 8, trig_y - 3, anchor="se",
                                        text=f"T:{trig_lvl:.2f}V", fill="#d2a8ff", font=("Consolas", 8))

        if self.ch1_visible.get() and len(plot1) > 1:
            pts1 = []
            for i, v in enumerate(plot1):
                x = (i / (n_show - 1)) * w
                y = h - (v / max_display_v) * h
                pts1.extend([x, y])
            self.canvas.create_line(pts1, fill="#ffd700", width=2)

        if self.ch2_visible.get() and len(plot2) > 1:
            pts2 = []
            for i, v in enumerate(plot2):
                x = (i / (n_show - 1)) * w
                y = h - (v / max_display_v) * h
                pts2.extend([x, y])
            self.canvas.create_line(pts2, fill="#00e5ff", width=2)

        if self.math_visible.get() and len(meas1) > 1 and len(meas2) > 1:
            pts_m = []
            for i, (v1, v2) in enumerate(zip(meas1, meas2)):
                diff_v = (v1 - v2) + (max_display_v / 2.0)
                x = (i / (n_show - 1)) * w
                y = h - (diff_v / max_display_v) * h
                pts_m.extend([x, y])
            self.canvas.create_line(pts_m, fill="#ff7b72", width=2)

        if self.cursors_enabled.get() and len(meas1) > 1:
            # Vertical Time Cursors (X1, X2)
            x1 = self.cursor_x1_ratio * w
            x2 = self.cursor_x2_ratio * w
            self.canvas.create_line(x1, 0, x1, h, fill="#56d364", width=1, dash=(4, 3))
            self.canvas.create_text(x1 + 4, 28, anchor="nw", text="X1", fill="#56d364", font=("Consolas", 9, "bold"))

            self.canvas.create_line(x2, 0, x2, h, fill="#56d364", width=1, dash=(4, 3))
            self.canvas.create_text(x2 + 4, 28, anchor="nw", text="X2", fill="#56d364", font=("Consolas", 9, "bold"))

            # Horizontal Voltage Cursors (Y1, Y2)
            y1 = self.cursor_y1_ratio * h
            y2 = self.cursor_y2_ratio * h
            base_v = (max_display_v / 2.0) if coupling == "AC" else 0.0
            v_y1 = ((1.0 - self.cursor_y1_ratio) * max_display_v) - base_v
            v_y2 = ((1.0 - self.cursor_y2_ratio) * max_display_v) - base_v
            dv_horiz = v_y2 - v_y1

            self.canvas.create_line(0, y1, w, y1, fill="#f0883e", width=1, dash=(5, 4))
            self.canvas.create_text(w - 8, y1 - 3, anchor="se",
                                    text=f"Y1:{v_y1:.2f}V", fill="#f0883e", font=("Consolas", 8, "bold"))

            self.canvas.create_line(0, y2, w, y2, fill="#f0883e", width=1, dash=(5, 4))
            self.canvas.create_text(w - 8, y2 - 3, anchor="se",
                                    text=f"Y2:{v_y2:.2f}V", fill="#f0883e", font=("Consolas", 8, "bold"))

            # Time & Instantaneous Wave-to-Wave Delta Calculations
            idx_1 = min(len(meas1) - 1, max(0, int(round(self.cursor_x1_ratio * (len(meas1) - 1)))))
            idx_2 = min(len(meas1) - 1, max(0, int(round(self.cursor_x2_ratio * (len(meas1) - 1)))))

            dt_ms = abs(idx_2 - idx_1) * (1000.0 / SAMPLE_RATE)
            inv_dt = (1000.0 / dt_ms) if dt_ms > 0 else 0.0
            wave_diff_at_x1 = meas1[idx_1] - meas2[idx_1]

            self.lbl_cursors.config(
                text=(
                    f"X: Δt:{dt_ms:.1f}ms | 1/Δt:{inv_dt:.1f}Hz\n"
                    f"Y: Y1:{v_y1:.2f}V Y2:{v_y2:.2f}V | ΔV:{dv_horiz:+.2f}V\n"
                    f"@X1 Wave Diff (CH1-CH2): {wave_diff_at_x1:+.2f}V"
                )
            )
        else:
            self.lbl_cursors.config(
                text="X: Δt: -- ms | 1/Δt: -- Hz\nY: Y1:--V Y2:--V | ΔV:--V\n@X1 Wave Diff (CH1-CH2): --V"
            )

        vmax1, vmin1, vpp1, f1 = self._measure_signal(meas1)
        vmax2, vmin2, vpp2, f2 = self._measure_signal(meas2)
        self.lbl_ch1_stats.config(text=f"Vmax:{vmax1:+.2f}V\nVmin:{vmin1:+.2f}V\nVpp: {vpp1:.2f}V\nFreq:{f1:.1f}Hz")
        self.lbl_ch2_stats.config(text=f"Vmax:{vmax2:+.2f}V\nVmin:{vmin2:+.2f}V\nVpp: {vpp2:.2f}V\nFreq:{f2:.1f}Hz")

        self.root.after(30, self._update_plot)

    def _export_csv(self):
        filepath = filedialog.asksaveasfilename(defaultextension=".csv",
                                                filetypes=[("CSV files", "*.csv")],
                                                title="Save Waveform Data")
        if not filepath:
            return
        with self.lock:
            b1 = list(self.ch1_data)[-self.samples_per_screen.get():]
            b2 = list(self.ch2_data)[-self.samples_per_screen.get():]
        with open(filepath, "w", encoding="utf-8") as f:
            f.write("Time_ms,CH1_V,CH2_V,MATH_CH1_minus_CH2_V\n")
            for i, (v1, v2) in enumerate(zip(b1, b2)):
                f.write(f"{i},{v1:.4f},{v2:.4f},{(v1 - v2):.4f}\n")
        messagebox.showinfo("Saved", "Waveform data has been successfully exported to CSV.")


if __name__ == "__main__":
    root = tk.Tk()
    app = DigitalOscilloscopeApp(root)
    root.mainloop()
