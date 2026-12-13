# combined_psu_pulsestreamer_labjack_ain1.py
# Turn on the BPS330 (CH2), start the PulseStreamer 1 Hz trigger train,
# then monitor LabJack T7 AIN1 voltage at a defined step time.
#
# PSU + PulseStreamer part from psu_ch2_plot.py.
# LabJack part from labjackstatistics.py: T7, hardware interval timer,
# live plot. Saving follows psu_ch2_plot.py: save_data() runs when the
# plot window is closed or the run finishes.

import csv
import os
import time

import matplotlib.pyplot as plt
import pyvisa
from labjack import ljm
from pulsestreamer import PulseStreamer

from Burkelab_Filenaming import create_folder_and_generate_filename_csv


# --- Parameters ---
# Power supply
RESOURCE = "USB0::0x0483::0x5740::ADP3426120052::0::INSTR"
CHANNEL = 2                # PSU channel
CHANNEL3 = 3               # PSU channel 3
VOLTAGE3 = 4.5           # V, channel 3
CURRENT_LIMIT3 = 0.09      # A (90 mA), channel 3
VOLTAGE = 5.00             # V
CURRENT_LIMIT = 1.5        # A

# PulseStreamer
PB_IPADDRESS = '169.254.8.2'
CCD_CHANNEL = 0             # ccd channel
laser_channel = 1          # laser channel
PERIOD_S = 1.0            # trigger period of the camera, s
PW_ON_S = 0.5              # pulse on-time, s
PW_OFF_S = PERIOD_S - PW_ON_S
PW_ON_NS = PW_ON_S * 1e9
PW_OFF_NS = PW_OFF_S * 1e9

# Laser chop (paper: 100 Hz, 50% duty)
LASER_PERIOD_S = 0.01       # chop period, s
LASER_ON_S = 0.005          # laser on-time, s
LASER_OFF_S = LASER_PERIOD_S - LASER_ON_S
LASER_ON_NS = LASER_ON_S * 1e9
LASER_OFF_NS = LASER_OFF_S * 1e9
SEQ_DURATION_S = 2 * PERIOD_S   # sequence length (two CCD periods), s
N_LASER_CYCLES = int(SEQ_DURATION_S / LASER_PERIOD_S)   # chop cycles per sequence

# LabJack
TOTAL_TIME = 100.0        # total experiment time, s
STEP_TIME_S = 1            # time between LabJack readings, s
STEP_TIME_US = int(STEP_TIME_S * 1e6)

print(f"Total experiment time: {TOTAL_TIME:.1f} s")
print(f"Sampling interval:     {STEP_TIME_S:.3f} s")
print(f"Expected readings:     ~{int(TOTAL_TIME / STEP_TIME_S)}")


# --- Create file ---
plotname = create_folder_and_generate_filename_csv()
print(f"Data file successfully created: {plotname}")


# --- Turn on the power supply (from code 1) ---
rm = pyvisa.ResourceManager()
psu = rm.open_resource(RESOURCE)
psu.write_termination = '\n'
psu.read_termination = '\n'

psu.write(f':APPLy CH{CHANNEL},{VOLTAGE:.2f},{CURRENT_LIMIT:.3f}')
psu.write(f':OUTPut:STATe CH{CHANNEL},ON')
print(f'PSU CH{CHANNEL} on: {VOLTAGE:.2f} V, {CURRENT_LIMIT:.3f} A limit')
psu.write(f':APPLy CH{CHANNEL3},{VOLTAGE3:.2f},{CURRENT_LIMIT3:.3f}')
psu.write(f':OUTPut:STATe CH{CHANNEL3},ON')
print(f'PSU CH{CHANNEL3} on: {VOLTAGE3:.2f} V, {CURRENT_LIMIT3:.3f} A limit')


def turn_off_psu():
    """Turn the PSU outputs off and close the connection. Safe to call twice."""
    try:
        psu.write(f':OUTPut:STATe CH{CHANNEL},OFF')
    except Exception:
        pass
    try:
        psu.write(f':OUTPut:STATe CH{CHANNEL3},OFF')
    except Exception:
        pass
    try:
        psu.close()
    except Exception:
        pass


# --- Start the PulseStreamer trigger train (from code 1) ---
ps = PulseStreamer(PB_IPADDRESS)

seq = ps.createSequence()
seq.setDigital(CCD_CHANNEL, [(PW_ON_NS, 1), (PW_OFF_NS, 0),
                            (PW_ON_NS, 1), (PW_OFF_NS, 0)])
#seq.setDigital(laser_channel, [(LASER_ON_NS, 1), (LASER_OFF_NS, 0)] * N_LASER_CYCLES)
# n_runs=-1 repeats the sequence forever, so the 1 Hz pulses keep coming
# for as long as the monitoring window is open.
ps.stream(seq)
print('PulseStreamer streaming 1 Hz trigger on channel 0')


def stop_streaming():
    """Stop the PulseStreamer sequence and set all outputs to 0 V."""
    try:
        ps.constant()
    except Exception:
        pass


# --- Initialize LabJack T7 (from code 2) ---
handle = ljm.openS("ANY", "ANY")

# Configure AIN1 only
names = [
    "AIN1_NEGATIVE_CH",
    "AIN1_RANGE",
    "AIN1_RESOLUTION_INDEX",
    "AIN1_SETTLING_US",
]
aValues = [199, 10.0, 0, 0]  # single-ended, +/-10 V, default resolution, auto settling

ljm.eWriteNames(handle, len(names), names, aValues)

intervalHandle = 1
ljm.startInterval(intervalHandle, STEP_TIME_US)


# --- Data arrays ---
times = []
voltages = []


def save_data():
    """Save the raw point/time/voltage data to <plotname>. CSV."""
    if not times:
        print('No data collected, nothing saved.')
        return
    base, ext = os.path.splitext(plotname)
    save_path = plotname
    with open(save_path, 'w', newline='') as f:
        writer = csv.writer(f)
        writer.writerow(['Point', 'Time (s)', 'AIN1 (V)'])
        for point, (t, v) in enumerate(zip(times, voltages), start=1):
            writer.writerow([point, t, v])
    print(f'Saved {len(times)} samples to {save_path}')


# --- Real-time plot ---
plt.ion()

fig, ax = plt.subplots(figsize=(10, 6))
(line,) = ax.plot([], [], 'b-', linewidth=1.5, label="AIN1 (V)")

ax.set_xlabel("Time (s)")
ax.set_ylabel("AIN1 (V)")
ax.grid(True, alpha=0.3, linestyle="--")
ax.set_title(
    f"Real-Time AIN1 Voltage "
    f"(Total Time = {TOTAL_TIME:.0f} s, "
    f"Step = {STEP_TIME_S:.3f} s)"
)
ax.legend(loc="upper left")


def on_close(event):
    """Window closed: stop the trigger train and turn the PSU off."""
    stop_streaming()
    turn_off_psu()


fig.canvas.mpl_connect('close_event', on_close)


# --- Start experiment ---
start_time = time.time()
print("\nStarting acquisition...\n")

try:
    while True:
        # Wait for the next defined sampling interval
        ljm.waitForNextInterval(intervalHandle)

        # Stop if the plot window was closed
        if not plt.fignum_exists(fig.number):
            print("\nPlot window closed.")
            break

        # Read AIN1 (single channel, one LabJack call)
        voltage = abs(ljm.eReadName(handle, "AIN1"))

        elapsed_time = time.time() - start_time

        # Stop at the requested total time
        if elapsed_time >= TOTAL_TIME:
            break

        times.append(elapsed_time)
        voltages.append(voltage)

        print(f"{elapsed_time:8.2f} s    {voltage:.6f} V")

        line.set_data(times, voltages)
        ax.set_xlim(0, TOTAL_TIME)

        if len(voltages) > 1:
            v_min = min(voltages)
            v_max = max(voltages)
            v_range = v_max - v_min
            if v_range == 0:
                v_range = 0.001
            ax.set_ylim(v_min - 0.1 * v_range, v_max + 0.1 * v_range)

        fig.canvas.draw()
        fig.canvas.flush_events()

except KeyboardInterrupt:
    print("\nAcquisition manually stopped.")

finally:
    # Belt and suspenders: everything off even if the window exits oddly.
    ljm.cleanInterval(intervalHandle)
    ljm.close(handle)
    turn_off_psu()
    stop_streaming()
    save_data()


# --- Finish ---
plt.ioff()
plt.show()

print("\n========================================")
print("Acquisition complete")
print("========================================")

if len(times) > 0:
    print(f"Number of readings: {len(times)}")
    print(f"First timestamp:    {times[0]:.3f} s")
    print(f"Last timestamp:     {times[-1]:.3f} s")
    print(f"Actual duration:    {times[-1]:.3f} s")