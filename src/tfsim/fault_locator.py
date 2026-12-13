import argparse
import numpy as np
import scipy.sparse as sp
import scipy.sparse.linalg as spla
from scipy.signal import butter, filtfilt
from .comtrade_io import read_comtrade
from .simulator import load_or_create_xml, clarke_matrix


def build_time_derivative_matrix(N: int, dt: float) -> sp.csc_matrix:
    D = np.zeros((N, N), dtype=np.float64)
    for i in range(3, N - 3):
        D[i, i - 3] = -1.0 / 60.0
        D[i, i - 2] = 3.0 / 20.0
        D[i, i - 1] = -3.0 / 4.0
        D[i, i + 1] = 3.0 / 4.0
        D[i, i + 2] = -3.0 / 20.0
        D[i, i + 3] = 1.0 / 60.0

    b0 = np.array([-147 / 60, 6.0, -15 / 2, 20 / 3, -15 / 4, 6 / 5, -1 / 6])
    b1 = np.array([-1 / 6, -77 / 60, 5 / 2, -5 / 3, 5 / 6, -1 / 4, 1 / 30])
    b2 = np.array([1 / 30, -2 / 5, -7 / 12, 4 / 3, -1 / 2, 2 / 15, -1 / 60])

    D[0, :7] = b0
    D[1, :7] = b1
    D[2, :7] = b2
    D[-1, -7:] = -b0[::-1]
    D[-2, -7:] = -b1[::-1]
    D[-3, -7:] = -b2[::-1]
    return sp.csc_matrix(D / dt)


def build_spatial_operator(N: int, dt: float, R: float, L: float, G: float, C: float) -> sp.csc_matrix:
    Dt = build_time_derivative_matrix(N, dt)
    I_N = sp.eye(N, format="csc")
    Z_N = sp.csc_matrix((N, N))
    Z_op = -(R * I_N + L * Dt)
    Y_op = -(G * I_N + C * Dt)
    return sp.bmat([[Z_N, Z_op], [Y_op, Z_N]], format="csc")


class GaussLegendreSpatialSolver:
    def __init__(self, M: sp.csc_matrix, dx: float, order: int = 4):
        self.M = M
        self.dx = dx
        self.dim = M.shape[0]
        I_sys = sp.eye(self.dim, format="csc")

        if order == 4:
            self.s = 2
            s3 = np.sqrt(3.0)
            self.b = np.array([0.5, 0.5])
            a = np.array([[0.25, 0.25 - s3 / 6.0], [0.25 + s3 / 6.0, 0.25]])
        elif order == 6:
            self.s = 3
            s15 = np.sqrt(15.0)
            self.b = np.array([5.0 / 18.0, 8.0 / 18.0, 5.0 / 18.0])
            a = np.array(
                [
                    [5.0 / 36.0, 2.0 / 9.0 - s15 / 15.0, 5.0 / 36.0 - s15 / 30.0],
                    [5.0 / 36.0 + s15 / 24.0, 2.0 / 9.0, 5.0 / 36.0 - s15 / 24.0],
                    [5.0 / 36.0 + s15 / 30.0, 2.0 / 9.0 + s15 / 15.0, 5.0 / 36.0],
                ]
            )
        else:
            raise ValueError("Spatial GL order must be 4 or 6.")

        blocks = []
        for i in range(self.s):
            row_b = []
            for j in range(self.s):
                diag = I_sys if i == j else sp.csc_matrix((self.dim, self.dim))
                row_b.append(diag - dx * a[i, j] * M)
            blocks.append(row_b)
        self.lu = spla.splu(sp.bmat(blocks, format="csc"))

    def march(self, u0: np.ndarray, num_steps: int) -> np.ndarray:
        history = np.zeros((num_steps + 1, self.dim), dtype=np.float64)
        history[0] = u0
        u = u0.copy()
        for step in range(1, num_steps + 1):
            Mu = self.M @ u
            rhs = np.tile(Mu, self.s)
            k = self.lu.solve(rhs)
            for i in range(self.s):
                u = u + self.dx * self.b[i] * k[i * self.dim : (i + 1) * self.dim]
            history[step] = u
        return history


def locate_fault_from_comtrade(cfg_xml: str, left_cfg: str, right_cfg: str = None, dx: float = 0.5, order: int = 4,
                               verbose: bool = True):
    """Two-sided spatial marching locator.

    COMTRADE currents are positive INTO the line at both terminals (simulator convention).
    The telegrapher equations use a current positive in +x, so the right terminal current is negated."""
    net_cfg = load_or_create_xml(cfg_xml)
    length_km = net_cfg["length_km"]
    s1 = net_cfg["seq1"]

    if right_cfg is None:
        rec = read_comtrade(left_cfg)
        fs = rec["fs_hz"]
        V_L, I_L = rec["data"][0:3], rec["data"][3:6]
        V_R, I_R = rec["data"][6:9], rec["data"][9:12]
    else:
        rec_l = read_comtrade(left_cfg)
        rec_r = read_comtrade(right_cfg)
        fs = rec_l["fs_hz"]
        V_L, I_L = rec_l["data"][0:3], rec_l["data"][3:6]
        V_R, I_R = rec_r["data"][0:3], rec_r["data"][3:6]

    I_R = -I_R  # into-line polarity to +x polarity
    dt = 1.0 / fs
    N = V_L.shape[1]

    # Zero-phase low-pass filter to prevent loss-induced high-frequency noise growth
    # Revision 10: 1.5 kHz instead of 3.5 kHz. The marching in space uses the sampled signal, and its time discretization error grows with the
    # frequency. The earlier cutoff gave location errors up to 0.2 km depending on the sampling rate. With 1.5 kHz they are below 0.02 km for 6 to 51 kHz.
    cutoff = min(1500.0, 0.35 * fs)
    b, a = butter(4, cutoff / (0.5 * fs), btype="low")
    V_L_f = filtfilt(b, a, V_L, axis=1)
    I_L_f = filtfilt(b, a, I_L, axis=1)
    V_R_f = filtfilt(b, a, V_R, axis=1)
    I_R_f = filtfilt(b, a, I_R, axis=1)

    T = clarke_matrix()
    _, VL_a, VL_b = T @ V_L_f
    _, IL_a, IL_b = T @ I_L_f
    _, VR_a, VR_b = T @ V_R_f
    _, IR_a, IR_b = T @ I_R_f

    num_steps = int(round(length_km / dx))
    x_grid = np.linspace(0.0, length_km, num_steps + 1)

    M = build_spatial_operator(N, dt, s1["R"], s1["L"], s1["G"], s1["C"])
    solver_left = GaussLegendreSpatialSolver(M, dx=+dx, order=order)
    solver_right = GaussLegendreSpatialSolver(M, dx=-dx, order=order)

    V_grid_La = solver_left.march(np.concatenate([VL_a, IL_a]), num_steps)[:, :N]
    V_grid_Ra = solver_right.march(np.concatenate([VR_a, IR_a]), num_steps)[::-1, :N]

    V_grid_Lb = solver_left.march(np.concatenate([VL_b, IL_b]), num_steps)[:, :N]
    V_grid_Rb = solver_right.march(np.concatenate([VR_b, IR_b]), num_steps)[::-1, :N]

    trim = max(5, int(0.002 * fs))
    m_a = np.linalg.norm(V_grid_La[:, trim:-trim] - V_grid_Ra[:, trim:-trim], axis=1)
    m_b = np.linalg.norm(V_grid_Lb[:, trim:-trim] - V_grid_Rb[:, trim:-trim], axis=1)
    total_mismatch = np.sqrt(m_a**2 + m_b**2)

    k = int(np.argmin(total_mismatch))
    est_xf = x_grid[k]
    if 0 < k < len(x_grid) - 1:  # parabolic refinement between grid points
        y0, y1, y2 = total_mismatch[k - 1], total_mismatch[k], total_mismatch[k + 1]
        den = y0 - 2.0 * y1 + y2
        if den > 0:
            est_xf += 0.5 * dx * (y0 - y2) / den
    if verbose:
        print(f"Estimated Fault Location (GL{order} + Clarke): {est_xf:.3f} km (from Left terminal)")
    return x_grid, total_mismatch, est_xf


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Two-Sided GL4/GL6 Spatial Fault Locator using COMTRADE files")
    parser.add_argument("--xml", type=str, default="network_config.xml", help="Network XML configuration")
    parser.add_argument("--left", type=str, required=True, help="Left terminal .cfg (or combined dual-end .cfg)")
    parser.add_argument("--right", type=str, default=None, help="Right terminal .cfg (omit if using combined file)")
    parser.add_argument("--dx", type=float, default=0.5, help="Spatial step size in km (default: 0.5 km)")
    parser.add_argument("--order", type=int, default=4, choices=[4, 6], help="Spatial Gauss-Legendre order (4 or 6)")
    args = parser.parse_args()

    locate_fault_from_comtrade(args.xml, args.left, args.right, dx=args.dx, order=args.order)
