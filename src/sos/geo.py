"""WGS84 latitude/longitude to British National Grid (OSGB36) easting/northing.

Ordnance Survey's published method: 7-parameter Helmert shift WGS84 -> OSGB36, then the
Transverse Mercator projection on the Airy 1830 ellipsoid. OS quotes the Helmert step as
accurate to a few metres, which is ample for matching overflow outlets (the live feeds give
lat/lon; the EA annual returns give BNG easting/northing).
"""
from __future__ import annotations

import numpy as np


def _to_cartesian(lat, lon, a, b):
    e2 = 1 - (b * b) / (a * a)
    nu = a / np.sqrt(1 - e2 * np.sin(lat) ** 2)
    return (nu * np.cos(lat) * np.cos(lon), nu * np.cos(lat) * np.sin(lon), (1 - e2) * nu * np.sin(lat))


def _to_latlon(x, y, z, a, b):
    e2 = 1 - (b * b) / (a * a)
    p = np.sqrt(x * x + y * y)
    lat = np.arctan2(z, p * (1 - e2))
    for _ in range(10):
        nu = a / np.sqrt(1 - e2 * np.sin(lat) ** 2)
        lat = np.arctan2(z + e2 * nu * np.sin(lat), p)
    return lat, np.arctan2(y, x)


def wgs84_to_bng(lat_deg, lon_deg):
    lat = np.radians(np.asarray(lat_deg, dtype="float64"))
    lon = np.radians(np.asarray(lon_deg, dtype="float64"))
    x, y, z = _to_cartesian(lat, lon, 6378137.000, 6356752.3141)
    tx, ty, tz, s = -446.448, 125.157, -542.060, 20.4894e-6
    rx, ry, rz = (np.radians(v / 3600) for v in (-0.1502, -0.2470, -0.8421))
    x2 = tx + (1 + s) * x - rz * y + ry * z
    y2 = ty + rz * x + (1 + s) * y - rx * z
    z2 = tz - ry * x + rx * y + (1 + s) * z
    phi, lam = _to_latlon(x2, y2, z2, 6377563.396, 6356256.909)
    return osgb36_to_bng(phi, lam)


def osgb36_to_bng(phi, lam):
    """Transverse Mercator projection (radians in, metres out) on Airy 1830."""
    a, b = 6377563.396, 6356256.909
    F0, phi0, lam0, N0, E0 = 0.9996012717, np.radians(49), np.radians(-2), -100000.0, 400000.0
    e2 = 1 - (b * b) / (a * a)
    n = (a - b) / (a + b)
    sp, cp, tp = np.sin(phi), np.cos(phi), np.tan(phi)
    nu = a * F0 / np.sqrt(1 - e2 * sp ** 2)
    rho = a * F0 * (1 - e2) / (1 - e2 * sp ** 2) ** 1.5
    eta2 = nu / rho - 1
    dp, sp_ = phi - phi0, phi + phi0
    M = b * F0 * ((1 + n + 1.25 * n**2 + 1.25 * n**3) * dp
                  - (3 * n + 3 * n**2 + 21 / 8 * n**3) * np.sin(dp) * np.cos(sp_)
                  + (15 / 8 * n**2 + 15 / 8 * n**3) * np.sin(2 * dp) * np.cos(2 * sp_)
                  - 35 / 24 * n**3 * np.sin(3 * dp) * np.cos(3 * sp_))
    I = M + N0
    II = nu / 2 * sp * cp
    III = nu / 24 * sp * cp**3 * (5 - tp**2 + 9 * eta2)
    IIIA = nu / 720 * sp * cp**5 * (61 - 58 * tp**2 + tp**4)
    IV = nu * cp
    V = nu / 6 * cp**3 * (nu / rho - tp**2)
    VI = nu / 120 * cp**5 * (5 - 18 * tp**2 + tp**4 + 14 * eta2 - 58 * tp**2 * eta2)
    dl = lam - lam0
    N = I + II * dl**2 + III * dl**4 + IIIA * dl**6
    E = E0 + IV * dl + V * dl**3 + VI * dl**5
    return E, N
