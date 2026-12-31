"""The acoustic-probes library: what every study shares.

    paths       where the tool, its data and the runs live
    midnet      lumped network round the horn's two-port: driver, chamber, duct, crossover
    midsystem   the mid-entry system: throat terminations, scoring, packaging, the design search
    midruns     the mid-entry runs: row files, the first pass's designs, row helpers
    portcost    what ports in the wall cost the compression driver
    cdterm      a lumped compression driver as the throat's termination
    portnl      amplitude-dependent loss of a sharp-edged port
    mockup      3D assembly, viewer and clearance check
    charts      chart and page primitives of the reports
    new_study   scaffold for a new study folder

Studies import this package and never each other; see studies/README.md.
"""
