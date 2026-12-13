# Program name labjackstatistics.py
# 7/11/2024
# Author Peter Burke
# This program measures the voltage from the labjack every t_wait seconds for num_readings times then saves to file.

 

from labjack import ljm
import sys
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
import time
from Burkelab_Filenaming import create_folder_and_generate_filename_csv


# ============================================================================
# PARAMETERS
# ============================================================================

total_time = 1000.0       # Total experiment time in seconds
step_time_s = 1        # Time between readings in seconds

step_time_us = int(step_time_s * 1e6)

print(f"Total experiment time: {total_time:.1f} s")
print(f"Sampling interval:     {step_time_s:.3f} s")
print(f"Expected readings:     ~{int(total_time / step_time_s)}")


# ============================================================================
# CREATE FILE
# ============================================================================

plotname = create_folder_and_generate_filename_csv()

print(f"Data file successfully created: {plotname}")


# ============================================================================
# INITIALIZE LABJACK
# ============================================================================

handle = ljm.openS("ANY", "ANY")

# Configure AIN0 and AIN1
names = [
    "AIN0_NEGATIVE_CH",
    "AIN0_RANGE",
    "AIN0_RESOLUTION_INDEX",
    "AIN0_SETTLING_US",

    "AIN1_NEGATIVE_CH",
    "AIN1_RANGE",
    "AIN1_RESOLUTION_INDEX",
    "AIN1_SETTLING_US"
]

aValues = [
    199, 10.0, 0, 0,      # AIN0
    199, 10.0, 0, 0       # AIN1
]

num_Frames = len(names)

ljm.eWriteNames(
    handle,
    num_Frames,
    names,
    aValues
)


# ============================================================================
# CHANNELS TO READ
# ============================================================================

numFrames = 2
read_names = ["AIN0", "AIN1"]


# ============================================================================
# START LABJACK INTERVAL TIMER
# ============================================================================

intervalHandle = 1

ljm.startInterval(
    intervalHandle,
    step_time_us
)


# ============================================================================
# DATA ARRAYS
# ============================================================================

times = []
readings = []
arduino_readings = []


# ============================================================================
# REAL-TIME PLOT
# ============================================================================

plt.ion()

fig, ax1 = plt.subplots(figsize=(10, 6))
ax2 = ax1.twinx()

# AIN0
line0, = ax1.plot(
    [],
    [],
    'b-',
    linewidth=1.5,
    label="AIN0 (Signal)"
)

# AIN1
line1, = ax2.plot(
    [],
    [],
    'r-',
    linewidth=1.5,
    label="AIN1 (Arduino)"
)


# Left axis
ax1.set_xlabel("Time (s)")
ax1.set_ylabel("Signal (V)", color="b")
ax1.tick_params(axis="y", labelcolor="b")
ax1.grid(
    True,
    alpha=0.3,
    linestyle="--"
)

# Right axis
ax2.set_ylabel("Arduino (V)", color="r")
ax2.tick_params(axis="y", labelcolor="r")


ax1.set_title(
    f"Real-Time Voltage Readings "
    f"(Total Time = {total_time:.0f} s, "
    f"Step = {step_time_s:.3f} s)"
)


# Combined legend
lines = [line0, line1]
labels = [line.get_label() for line in lines]

ax1.legend(
    lines,
    labels,
    loc="upper left"
)


# ============================================================================
# START EXPERIMENT
# ============================================================================

start_time = time.time()

print("\nStarting acquisition...\n")


try:

    while True:

        # ------------------------------------------------------------
        # Wait for the next defined sampling interval
        # ------------------------------------------------------------

        ljm.waitForNextInterval(intervalHandle)


        # ------------------------------------------------------------
        # Read BOTH AIN channels in ONE LabJack call
        # ------------------------------------------------------------

        values = ljm.eReadNames(
            handle,
            numFrames,
            read_names
        )

        reading_signal = abs(values[0])
        arduino_signal = abs(values[1])


        # ------------------------------------------------------------
        # Actual elapsed real time
        # ------------------------------------------------------------

        elapsed_time = time.time() - start_time


        # Stop at the requested total time
        if elapsed_time >= total_time:
            break


        # ------------------------------------------------------------
        # Store data
        # ------------------------------------------------------------

        times.append(elapsed_time)
        readings.append(reading_signal)
        arduino_readings.append(arduino_signal)


        # ------------------------------------------------------------
        # Print to terminal
        # ------------------------------------------------------------

        print(
            f"{elapsed_time:8.2f} s    "
            f"{reading_signal:.6f} V    "
            f"{arduino_signal:.6f} V"
        )


        # ------------------------------------------------------------
        # Update real-time plot
        # ------------------------------------------------------------

        line0.set_data(
            times,
            readings
        )

        line1.set_data(
            times,
            arduino_readings
        )


        # ------------------------------------------------------------
        # Update x-axis
        # ------------------------------------------------------------

        ax1.set_xlim(
            0,
            total_time
        )


        # ------------------------------------------------------------
        # Update y-axis limits
        # ------------------------------------------------------------

        if len(readings) > 1:

            signal_min = min(readings)
            signal_max = max(readings)

            signal_range = signal_max - signal_min

            if signal_range == 0:
                signal_range = 0.001

            ax1.set_ylim(
                signal_min - 0.1 * signal_range,
                signal_max + 0.1 * signal_range
            )


        if len(arduino_readings) > 1:

            arduino_min = min(arduino_readings)
            arduino_max = max(arduino_readings)

            arduino_range = arduino_max - arduino_min

            if arduino_range == 0:
                arduino_range = 0.001

            ax2.set_ylim(
                arduino_min - 0.1 * arduino_range,
                arduino_max + 0.1 * arduino_range
            )


        # ------------------------------------------------------------
        # Refresh real-time plot
        # ------------------------------------------------------------

        fig.canvas.draw()
        fig.canvas.flush_events()


except KeyboardInterrupt:

    print("\nAcquisition manually stopped.")


finally:

    # Stop LabJack interval timer
    ljm.cleanInterval(intervalHandle)


    # Close LabJack
    ljm.close(handle)


# ============================================================================
# FINISH
# ============================================================================

plt.ioff()

plt.show()


# ============================================================================
# SAVE DATA TO CSV
# ============================================================================

df = pd.DataFrame({
    "Time (s)": times,
    "Signal (V)": readings,
    "Arduino (V)": arduino_readings
})

df.to_csv(
    plotname,
    index=False
)

print("\n========================================")
print("Acquisition complete")
print("========================================")

if len(times) > 0:

    print(f"Number of readings: {len(times)}")
    print(f"First timestamp:    {times[0]:.3f} s")
    print(f"Last timestamp:     {times[-1]:.3f} s")
    print(f"Actual duration:    {times[-1]:.3f} s")

print(f"Data saved to: {plotname}")


# ============================================================================
# FINAL PLOT
# ============================================================================

fig_final, ax1_final = plt.subplots(
    figsize=(10, 6)
)

ax2_final = ax1_final.twinx()


# AIN0
line0_final, = ax1_final.plot(
    times,
    readings,
    'b-',
    linewidth=1.5,
    label="AIN0 (Signal)"
)

ax1_final.set_xlabel("Time (s)")
ax1_final.set_ylabel(
    "Signal (V)",
    color="b"
)

ax1_final.tick_params(
    axis="y",
    labelcolor="b"
)

ax1_final.grid(
    True,
    alpha=0.3,
    linestyle="--"
)


# AIN1
line1_final, = ax2_final.plot(
    times,
    arduino_readings,
    'r-',
    linewidth=1.5,
    label="AIN1 (Arduino)"
)

ax2_final.set_ylabel(
    "Arduino (V)",
    color="r"
)

ax2_final.tick_params(
    axis="y",
    labelcolor="r"
)


# Force x-axis to exactly 100 s
ax1_final.set_xlim(
    0,
    total_time
)


# Title
ax1_final.set_title(
    "Voltage vs Time - Both Channels"
)


# Combined legend
lines_final = [
    line0_final,
    line1_final
]

labels_final = [
    line.get_label()
    for line in lines_final
]

ax1_final.legend(
    lines_final,
    labels_final,
    loc="upper left"
)


plt.tight_layout()
plt.show()