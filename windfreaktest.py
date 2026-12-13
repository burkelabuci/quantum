#import libraries
import threading
from labjack import ljm
import sys
import pandas as pd
import numpy as np
import matplotlib.pyplot as plt
from windfreak import SynthHD, synth_hd
from datetime import datetime, timedelta
import time
from datetime import datetime
import os
from main import *
#from SR830lockin_settings_achieve import query_lockin_parameters, write_parameters_to_file
from Burkelab_Filenaming import create_folder_and_generate_filename_lockin,create_folder_and_generate_filename_csv


#Parameters for the microwave:
start_frequency = 400 #in MHz
stop_frequency = 700 #in MHz

step_size = int(1) # specing between each frequency point in MHz
step_time_ms = int(1000) #in milliseconds
step_time_s = int(step_time_ms * 1e-3)
loopAmount= stop_frequency-start_frequency #how many points to sweep


#Microwave VCO initialization
synth = SynthHD("COM4")
print("\t \t Set Parameters \n \n")

synth.write("sweep_freq_low", start_frequency)

print("Starting sweeping")


synth.write("sweep_freq_high",stop_frequency)
print("Frequency high set")

synth.write("sweep_freq_step",step_size)
print("Frequency step set")

synth.write("sweep_time_step", step_time_ms)
print("Frequency time set")

synth.write("sweep_single", True)
print("Microwave single sweep started")

# Read frequency at each step
import time
num_steps = loopAmount // step_size + 1
for step in range(num_steps):
    # Wait for the device to settle at the new frequency
    time.sleep(step_time_s)

    # Query the actual frequency from the device
    # The exact attribute name depends on your API definition
    # Common possibilities: "freq", "frequency", "f", or "read_freq"
    try:
        # Try this first - adjust the attribute name if needed
        actual_freq = synth.read("freq")  # or "frequency", "f", "get_freq"
        print(f"Step {step}: Actual Frequency = {actual_freq} MHz")
    except KeyError:
        # If "freq" doesn't work, try other common names
        try:
            actual_freq = synth.read("frequency")
            print(f"Step {step}: Actual Frequency = {actual_freq} MHz")
        except KeyError:
            print(f"Step {step}: Could not read frequency - check API definition")
