"""Published parameters (B&C data sheets, read 2026-12-29) and a lumped motor for the BEM's cones.

Cone depth and dust-cap radius are not published: they are assumptions, tested in `robust.py`."""
from dataclasses import dataclass
import numpy as np

RHO = 1.21


@dataclass(frozen=True)
class Driver:
    name: str; re: float; le: float; bl: float; mms: float; fs: float; qms: float; sd: float  # SI
    xmax: float; dish: float; cap: float; band: tuple; outer: float                         # mm, mm, mm, Hz, mm

    @property
    def a(self):
        return np.sqrt(self.sd / np.pi) * 1e3

    def zm(self, f):
        """Mechanical impedance without the front air load, which the BEM supplies (free piston in a baffle removed)."""
        w = 2 * np.pi * f
        m = self.mms - 8 / 3 * RHO * (self.a * 1e-3) ** 3
        return 2 * np.pi * self.fs * self.mms / self.qms + 1j * w * m + self.mms * (2 * np.pi * self.fs) ** 2 / (1j * w)

    def velocity(self, f, zr, volts=2.83):
        """RMS cone velocity at `volts`, and the velocity per newton of a force made inside the driver."""
        ze = self.re + 2j * np.pi * f * self.le
        z = self.zm(f) + self.bl**2 / ze + zr
        return self.bl * volts / ze / z, 1 / z


D8 = Driver("B&C 8NSM64", 5.7, .6e-3, 22., 19e-3, 245, 9.3, 220e-4, 2.0, 34, 32, (300, 1400), 420)
D6 = Driver("B&C 6NSM51", 5.4, .15e-3, 13.9, 13.5e-3, 280, 5.4, 143e-4, 2.8, 28, 26, (400, 2200), 340)
DRIVERS = {"8": D8, "6": D6}
