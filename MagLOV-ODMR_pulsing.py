# PulseBlaster test.py
# Minghao Jiang 7/9/2024
# Reference paper:
# From reference paper: (aka "teaching paper")
# Sewani, Vikas K., Hyma H. Vallabhapurapu, Yang Yang, Hannes R. Firgau, Chris Adambukulam,
# Brett C. Johnson, Jarryd J. Pla, and Arne Laucht.
# "Coherent control of NV− centers in diamond in a quantum teaching lab." American Journal of Physics 88, no. 12 (2020): 1156-1169.
# This program produces Fig 3 on the teaching paper.
# This program will need you to hard code the laser parameters tau_ref, tau_i, and tau_delay. It is usually used as a program to test if the pulseblaster
# is working properly. If you wanna get data for T1_decay, go to the file T1_Decay.py

import numpy as np
import pandas as pd
import matplotlib.pyplot as plt

from labjack import ljm
from pulsestreamer import PulseStreamer
import keyboard
import time


# Parameters
PB_IPADDRESS= '169.254.8.2'

ps = PulseStreamer(PB_IPADDRESS)

tau_ref_s = 500e-3 # reference time in seconds ;
laser_pulse_on_s = 400e-3 # laser pulse time in seconds ;
laser_pulse_off_s = 100e-3 # laser pulse time in seconds ;
rf_pulse_s = 500e-3 # rf pulse time in seconds ;

tau_ref_ns = tau_ref_s*1e9 # reference time in seconds ; default 15e-3
laser_pulse_on_ns = laser_pulse_on_s*1e9 #
laser_pulse_off_ns = laser_pulse_off_s*1e9 #
rf_pulse_ns = rf_pulse_s*1e9 # rf pulse time in seconds ; default 15e-3
ref_channel = 0
laser_channel = 1
rf_channel = 2


# Create sequence object
seq = ps.createSequence()

# Set channel 0 as refrence (pulse duration in nanoseconds)
seq.setDigital(ref_channel,[(tau_ref_ns,0),(tau_ref_ns,1),(tau_ref_ns,0),(tau_ref_ns,1)])
#seq.setDigital(ref_channel,[(laser_pulse_off_ns,0),(laser_pulse_on_ns,1),(laser_pulse_off_ns,0),(laser_pulse_on_ns,1),(tau_ref_ns-laser_pulse_on_ns-laser_pulse_off_ns,0),(laser_pulse_off_ns,0),(laser_pulse_on_ns,1),(laser_pulse_off_ns,0),(laser_pulse_on_ns,1),(tau_ref_ns-laser_pulse_on_ns-laser_pulse_off_ns,0)])
seq.setDigital(laser_channel,[(laser_pulse_off_ns,0),(laser_pulse_on_ns,1),(laser_pulse_off_ns,0),(laser_pulse_on_ns,1),(tau_ref_ns-laser_pulse_on_ns-laser_pulse_off_ns,0),(laser_pulse_off_ns,0),(laser_pulse_on_ns,1),(laser_pulse_off_ns,0),(laser_pulse_on_ns,1),(tau_ref_ns-laser_pulse_on_ns-laser_pulse_off_ns,0)])
seq.setDigital(rf_channel, [(rf_pulse_ns,0),(rf_pulse_ns,1),(rf_pulse_ns,0),(rf_pulse_ns,1)])



# Set channel 1 as the laser pulse sequence (pulse duration in nanoseconds)
#seq.setDigital(1, [(tau_i_ns, 1), ((tau_ref_ns-tau_i_ns), 0),((tau_i_ns), 1),((tau_delay_ns),0),((tau_i_ns), 1), ((tau_ref_ns-2*tau_i_ns-tau_delay_ns), 0)])
#seq.setDigital(1, [(tau_i_ns, 1), ((tau_ref_ns-tau_i_ns), 0),(tau_i_ns, 1), ((tau_ref_ns-tau_i_ns), 0)])

ps.stream(seq)  # runs forever , but returns program
