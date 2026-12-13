import pyvisa
import time

# --- Parameters ---
RESOURCE = "USB0::0x0483::0x5740::ADP3426120052::0::INSTR"
CHANNEL = 2
VOLTAGE = 5.00        # V
CURRENT_LIMIT = 1.5  # A

# --- Connect ---
rm = pyvisa.ResourceManager()
psu = rm.open_resource(RESOURCE)
psu.write_termination = '\n'
psu.read_termination = '\n'

# --- Set voltage/current limit and turn the channel on ---
#psu.write(f':APPLy CH{CHANNEL},{VOLTAGE:.2f},{CURRENT_LIMIT:.3f}')
#psu.write(f':OUTPut:STATe CH{CHANNEL},ON')



# --- turn the channel off ---
psu.write(f':OUTPut:STATe CH{CHANNEL},OFF')
