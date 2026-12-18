# UNTESTED SKELETON - this file has never been run (no OpenROAD-flow-scripts installation in the
# environment where this repository was prepared). It records the intended IHP SG13G2 flow settings.
# To use: copy next to an ORFS checkout, set FLOW_HOME, run `make DESIGN_CONFIG=<this file>`.
export DESIGN_NICKNAME = sdc_tile
export DESIGN_NAME     = sdc_tile
export PLATFORM        = ihp-sg13g2

# FI=0 strips the fault-injection hooks; pick CHK/WM/N/K/DW/AW with -P overrides in VERILOG_TOP_PARAMS
export VERILOG_FILES   = $(DESIGN_HOME)/src/$(DESIGN_NICKNAME)/sdc_tile.v
export VERILOG_INCLUDE_DIRS = $(DESIGN_HOME)/src/$(DESIGN_NICKNAME)
export VERILOG_TOP_PARAMS = N 4 K 4 DW 8 AW 32 CHK 2 WM 0 FI 0
export SDC_FILE        = $(DESIGN_HOME)/$(PLATFORM)/$(DESIGN_NICKNAME)/constraint.sdc
export CORE_UTILIZATION = 40
export PLACE_DENSITY    = 0.6
