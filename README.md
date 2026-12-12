# STM32F4 Dual-Channel Digital Oscilloscope

A real-time two-channel digital oscilloscope built with bare-metal C on the **STM32F429I-DISC1** microcontroller and a **Python (Tkinter)** desktop GUI. The system samples two analog channels simultaneously at **1 kHz** and streams calibrated voltage frames over UART to a PC for live waveform visualization and cursor measurements.

## Key Features
- **Simultaneous Dual-ADC Sampling:** Uses `ADC1` (`PA5`) and `ADC2` (`PC3`) triggered concurrently by `TIM6` at **1000 Hz** (`1 ms` period) to eliminate inter-channel phase skew.
- **Bare-Metal Register-Level Firmware:** Written in pure C without HAL overhead, transmitting `ch1,ch2` ASCII frames at **115200 bps** via `USART2_TX` (`PD5`).
- **Interactive Python Desktop GUI:**
  - Real-time dual-channel plotting (`CH1` & `CH2`) with `DC` / `AC` coupling and vertical offset sliders.
  - Rising/Falling edge trigger (`Trigger: ON/OFF`) for stable waveform locking.
  - Real-time differential math channel (`MATH = CH1 - CH2`).
  - **4 Draggable Measurement Cursors:** Vertical cursors (`X1`, `X2`) for $\Delta t$, frequency ($1/\Delta t$), and instantaneous channel difference, plus horizontal cursors (`Y1`, `Y2`) for $\Delta V$.
  - **CSV Export:** Allows saving captured waveform samples (`Time_ms`, `CH1_V`, `CH2_V`, `MATH`) to a CSV file.

## Repository Structure
```text
stm32f4-dual-channel-oscilloscope/
├── firmware/
│   └── main.c                      # Bare-metal C firmware for STM32F429I-DISC1
├── software/
│   ├── oscilloscope_gui.py         # Python Tkinter real-time oscilloscope GUI
│   └── requirements.txt            # Python dependency (pyserial)
├── docs/
│   ├── hardware-setup.png          # 2D hardware wiring & parallel test setup
│   ├── flowchart.png               # Firmware & GUI execution flowchart
│   └── benchtop-oscilloscope.png   # Reference capture from DE LORENZO oscilloscope
└── README.md
```

## Hardware Setup & Wiring
To validate accuracy, the signal generator output (`0V – 3.3V`) is split in parallel into both STM32 analog inputs (`PA5` and `PC3`) and a reference benchtop oscilloscope (`Probe IN`), with a unified common ground (`GND`).

![System Hardware Wiring](docs/hardware-setup.png)

| Function | STM32 Pin | Peripheral | Connection |
| :--- | :---: | :---: | :--- |
| **Channel 1 Input** | `PA5` | `ADC1_IN5` | Signal Generator Output (`0V – 3.3V`) |
| **Channel 2 Input** | `PC3` | `ADC2_IN13` | Parallel Split from Signal Input (`0V – 3.3V`) |
| **UART TX** | `PD5` | `USART2_TX` | Connected to USB-to-TTL (`CH340`) `RXD` |
| **Common Ground** | `GND` | `Ground` | Shared across Signal Generator, Oscilloscope, STM32, and CH340 |

## Software Architecture & Flowchart
![System Software Flowchart](docs/flowchart.png)

## Experimental Results & Validation
The custom STM32F429 oscilloscope was tested in parallel against a **DE LORENZO DL OSC2CH100D** (`100 MHz`) benchtop digital storage oscilloscope using a `~51 Hz` sine wave:

| Metric | Benchtop Oscilloscope | STM32F429 + Python GUI | Accuracy / Observation |
| :--- | :---: | :---: | :--- |
| **Measured Frequency** | `51.06 Hz` (`Period: 19.58 ms`) | `50.80 Hz` | **>99.5% match** (verified `1 kHz` `TIM6` sampling) |
| **Peak-to-Peak ($V_{pp}$)** | `2.72 V` (`1.69 V RMS`) | `3.06 V – 3.11 V` | `~0.34 V` max offset due to USB `VDDA` diode drop |

### Amplitude Offset Explanation (`~0.3 V`)
The Python GUI converts 12-bit ADC readings (`0–4095`) assuming a nominal reference voltage of `VREF = 3.30 V`. When powering the **STM32F429I-DISC1** via USB, the onboard Schottky protection diode reduces the actual analog supply (`VDDA`) to approximately **`2.95 V – 3.00 V`**. Scaling the measured voltage by the actual supply ratio (`3.06 V × 2.95 / 3.30 ≈ 2.73 V`) matches the reference oscilloscope reading (`2.72 V`).

### GUI & Benchtop Oscilloscope Captures
| Python Desktop Oscilloscope GUI | DE LORENZO Reference Oscilloscope |
| :---: | :---: |
| ![Python Oscilloscope GUI](docs/gui-preview.png) | ![DE LORENZO Reference Oscilloscope](docs/benchtop-oscilloscope.png) |

## How to Run
1. **Flash the Firmware:** Open `firmware/main.c` in **STM32CubeIDE**, build the project, and flash it to the `STM32F429I-DISC1` board.
2. **Install Python Dependencies:**
   ```bash
   pip install -r software/requirements.txt
   ```
3. **Launch the Oscilloscope GUI:**
   ```bash
   python software/oscilloscope_gui.py
   ```
4. **Connect:** Select the `USB-SERIAL CH340` COM port from the top bar and click **Connect**.

## Limitations & Future Improvements
- **Sampling Bandwidth:** The `1 kHz` (`1000 Sa/s`) sampling rate accurately reconstructs low-frequency signals up to `~150 Hz` within the Nyquist limit ($f_{\max} < f_s / 2$).
- **Future Upgrades:** Implementing `DMA` transfers with `TIM6` to reach `100+ kSa/s`, and reading the internal `VREFINT` channel to automatically calibrate `VDDA` voltage drops in firmware.
